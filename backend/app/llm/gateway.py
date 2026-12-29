"""The single route to any model. It masks, validates, retries once and restores."""

import json
import logging
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Generic, TypeVar

from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import AppError
from app.llm.catalog import CATALOG
from app.llm.providers import Completion, Provider, ProviderError, get_provider
from app.masking import Masker
from app.models import AiUsage, ModelSetting

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)
MAX_ATTEMPTS = 2
# Tries per attempt when the provider itself fails.
MAX_CALLS = 2
_WAIT_SECONDS = 1.0
_LONGEST_WAIT = 10.0


@dataclass(frozen=True)
class Request(Generic[T]):
    task: str
    system: str
    # (tag, raw text). Raw on purpose: the gateway masks it, so callers can't forget to.
    documents: list[tuple[str, str]]
    instruction: str
    schema: type[T]
    # Receives the still-masked output and masked source text; returns problems to fix.
    check: Callable[[T, str], list[str]]


@dataclass(frozen=True)
class Result(Generic[T]):
    output: T
    provider: str
    model: str
    attempts: int


def check_budget(db: Session) -> None:
    settings = get_settings()
    spent = select(func.coalesce(func.sum(AiUsage.cost_usd), 0))
    today = db.scalar(spent.where(AiUsage.at >= func.date_trunc("day", func.now()))) or Decimal(0)
    total = db.scalar(spent) or Decimal(0)
    if today >= settings.ai_daily_cap_usd or total >= settings.ai_total_cap_usd:
        raise AppError(
            "AI_BUDGET_REACHED",
            "The AI spending limit has been reached. Your work is saved. Ask an admin about the limit.",
            status=429,
            stage="generation",
        )


def _defuse(text: str, tags: list[str]) -> str:
    """Stop source text from opening or closing the tags we wrap it in."""
    return re.sub(rf"<(?=\s*/?\s*(?:{'|'.join(tags)})\b)", "\u2039", text, flags=re.I)


def _parse(schema: type[T], completion: Completion) -> tuple[T | None, list[str]]:
    if completion.unusable:
        return None, [f"The previous answer was incomplete ({completion.unusable})"]
    try:
        return schema.model_validate_json(completion.text), []
    except ValidationError as exc:
        return None, [
            f"{'.'.join(str(part) for part in error['loc']) or 'answer'}: {error['msg']}"
            for error in exc.errors(include_input=False, include_url=False)[:5]
        ]


def _record_usage(
    db: Session,
    proposal_id: uuid.UUID,
    request: Request,
    provider: Provider,
    model: str,
    completion: Completion,
    outcome: str,
) -> None:
    info = CATALOG.get(model)
    simulated = provider.name == "simulated"
    db.add(
        AiUsage(
            proposal_id=proposal_id,
            task=request.task,
            provider=provider.name,
            model=completion.model,
            input_tokens=completion.input_tokens,
            output_tokens=completion.output_tokens,
            cost_usd=info.cost(completion.input_tokens, completion.output_tokens)
            if info and not simulated
            else Decimal(0),
            outcome=outcome,
        )
    )
    # Committed at once: money is spent even if the rest of the job fails.
    db.commit()


def _estimate(request: Request, model: str, user: str) -> Completion:
    """The most a call with no answer could have cost. English is at least twice as cheap per byte."""
    sent = request.system + user + json.dumps(request.schema.model_json_schema())
    return Completion("", "unknown", model, len(sent.encode()) // 2, get_settings().llm_max_output_tokens)


def _complete(
    db: Session,
    proposal_id: uuid.UUID,
    request: Request,
    provider: Provider,
    model: str,
    effort: str,
    user: str,
) -> Completion:
    """One answer, with a second try if the provider fails. Calls that may have been charged are counted."""
    for tries_left in reversed(range(MAX_CALLS)):
        try:
            return provider.complete(
                model=model,
                effort=effort,
                system=request.system,
                user=user,
                schema=request.schema.model_json_schema(),
            )
        except ProviderError as error:
            log.warning("model call failed", extra={"code": error.code, "maybe_billed": error.maybe_billed})
            if error.maybe_billed:
                estimate = _estimate(request, model, user)
                _record_usage(db, proposal_id, request, provider, model, estimate, "unknown")
            if not error.retryable or not tries_left:
                raise
            try:
                check_budget(db)
            except AppError:
                raise error from None  # What went wrong is more useful than why we didn't retry.
            db.commit()
            time.sleep(min(error.wait or _WAIT_SECONDS, _LONGEST_WAIT))
    raise AssertionError("unreachable")


def run(
    db: Session,
    request: Request[T],
    masker: Masker,
    proposal_id: uuid.UUID,
    provider: Provider | None = None,
) -> Result[T]:
    setting = db.get(ModelSetting, request.task)
    if setting is None or setting.model not in CATALOG:
        raise AppError(
            "MODEL_NOT_CONFIGURED",
            "No AI model is set for this step. Tell an admin.",
            status=500,
            stage="generation",
        )
    provider_name, model, effort = setting.provider, setting.model, setting.effort
    provider = provider or get_provider(provider_name)

    masked = [(tag, masker.mask(text)) for tag, text in request.documents if text.strip()]
    source = "\n".join(text for _, text in masked)
    tags = [tag for tag, _ in masked]
    prompt = "\n\n".join(
        [f"<{tag}>\n{_defuse(text, tags)}\n</{tag}>" for tag, text in masked] + [request.instruction]
    )

    problems: list[str] = []
    for attempt in range(1, MAX_ATTEMPTS + 1):
        check_budget(db)
        db.commit()  # Don't hold a transaction open during a slow network call.
        user = prompt
        if problems:
            user += "\n\nYour previous answer was rejected. Fix these problems:\n- " + "\n- ".join(problems)
        completion = _complete(db, proposal_id, request, provider, model, effort, user)
        output, problems = _parse(request.schema, completion)
        if output is not None:
            text = "\n".join(_strings(output.model_dump()))
            problems = masker.problems(text) + request.check(output, source)
        _record_usage(db, proposal_id, request, provider, model, completion, "rejected" if problems else "ok")
        if output is not None and not problems:
            return Result(
                output=request.schema.model_validate(masker.restore(output.model_dump())),
                provider=provider.name,
                model=completion.model,
                attempts=attempt,
            )
        # Problems describe masked output, so they are safe to log.
        log.warning("model output rejected", extra={"attempt": attempt, "problems": problems})
    raise AppError(
        "LLM_OUTPUT_INVALID",
        "The AI draft failed our checks twice, so we didn't use it. Your details are saved. Try again.",
        status=502,
        stage="generation",
        retryable=True,
    )


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for item in value.values() for s in _strings(item)]
    if isinstance(value, list):
        return [s for item in value for s in _strings(item)]
    return []
