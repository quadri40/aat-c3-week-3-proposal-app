import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Protocol

import anthropic

from app.config import get_settings
from app.errors import AppError


@dataclass(frozen=True)
class Completion:
    text: str
    # None when the text is complete; otherwise why it can't be used.
    unusable: str | None
    model: str
    input_tokens: int
    output_tokens: int


class Provider(Protocol):
    name: str

    def complete(
        self, *, model: str, effort: str, system: str, user: str, schema: dict[str, Any]
    ) -> Completion: ...


def provider_error(code: str, message: str, *, retryable: bool) -> AppError:
    return AppError(code, message, status=502, stage="generation", retryable=retryable)


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str, timeout: float, max_tokens: int):
        self._client = anthropic.Anthropic(api_key=api_key, timeout=timeout, max_retries=1)
        self._max_tokens = max_tokens

    def complete(
        self, *, model: str, effort: str, system: str, user: str, schema: dict[str, Any]
    ) -> Completion:
        try:
            response = self._client.messages.create(
                model=model,
                max_tokens=self._max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_config={
                    "effort": effort,
                    "format": {"type": "json_schema", "schema": schema},
                },
            )
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
            raise provider_error(
                "LLM_AUTH_FAILED", "The AI provider rejected our credentials. Tell an admin.", retryable=False
            ) from exc
        except anthropic.RateLimitError as exc:
            raise provider_error(
                "LLM_RATE_LIMITED", "The AI provider is busy. Try again in a minute.", retryable=True
            ) from exc
        except anthropic.APITimeoutError as exc:
            raise provider_error(
                "LLM_TIMEOUT", "The AI provider took too long to answer. Try again.", retryable=True
            ) from exc
        except anthropic.APIConnectionError as exc:
            raise provider_error(
                "LLM_UNREACHABLE", "We couldn't reach the AI provider. Try again.", retryable=True
            ) from exc
        except anthropic.APIStatusError as exc:
            retryable = exc.status_code >= 500
            raise provider_error(
                "LLM_PROVIDER_ERROR",
                "The AI provider had a problem. Try again."
                if retryable
                else "The AI provider rejected this request. Tell an admin.",
                retryable=retryable,
            ) from exc
        text = next((b.text for b in reversed(response.content) if b.type == "text"), "")
        stop = response.stop_reason
        return Completion(
            text=text,
            unusable=None if stop == "end_turn" else str(stop),
            model=response.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )


class SimulatedProvider:
    """Canned drafts for development and tests without an API key. Blocked in production."""

    name = "simulated"

    def complete(
        self, *, model: str, effort: str, system: str, user: str, schema: dict[str, Any]
    ) -> Completion:
        def source(tag: str) -> str:
            found = re.search(rf"<{tag}>\n(.*?)\n</{tag}>", user, re.S)
            return found.group(1) if found else ""

        wanted = schema.get("properties", {})
        if "body" in wanted:
            body = {"body": f"[Simulated rewrite] {source('current_section')}\n\n[[COMPANY_NAME]]"}
        elif "date_of_call" in wanted:
            body = self._extract(source("call_notes"), wanted)
        else:
            body = self._draft(source)
        return Completion(
            text=json.dumps(body), unusable=None, model="simulated", input_tokens=0, output_tokens=0
        )

    @staticmethod
    def _extract(notes: str, wanted: dict[str, Any]) -> dict[str, Any]:
        """Reads only lines such as "Pricing: $5,000"."""
        labels = {
            "project_scope": "scope",
            "goals_and_objectives": "goals",
            "recommended_services": "services",
            "proposed_timeline": "timeline",
            "estimated_pricing": "pricing",
        }
        found: dict[str, Any] = dict.fromkeys(wanted, "") | {"open_questions": []}
        found["client_needs_summary"] = notes.strip().split("\n")[0]
        for field, label in labels.items():
            line = re.search(rf"^{label}:[ \t]*(.+)$", notes, re.I | re.M)
            found[field] = line.group(1).strip() if line else ""
        return found

    @staticmethod
    def _draft(source: Callable[[str], str]) -> dict[str, Any]:
        goals = source("goals_and_objectives")
        return {
            "introduction": "[Simulated draft] Thank you for speaking with us, [[CLIENT_NAME]]. "
            f"This proposal is for [[COMPANY_NAME]].\n\n{source('client_needs_summary')}\n\n"
            + (goals or "[MISSING: Goals and objectives]"),
            "project_scope": source("project_scope"),
            "recommended_approach": "[Simulated draft] We suggest starting with a short discovery phase, "
            "then building in small steps with regular reviews.",
            "deliverables": source("recommended_services"),
            "missing_information": [],
        }


@lru_cache
def _anthropic(api_key: str, timeout: float, max_tokens: int) -> AnthropicProvider:
    return AnthropicProvider(api_key, timeout, max_tokens)


def get_provider(name: str) -> Provider:
    settings = get_settings()
    if settings.simulate_llm:
        return SimulatedProvider()
    if name == "anthropic" and settings.anthropic_api_key:
        return _anthropic(
            settings.anthropic_api_key.get_secret_value(),
            settings.llm_timeout_seconds,
            settings.llm_max_output_tokens,
        )
    raise provider_error(
        "LLM_NOT_CONFIGURED",
        "AI generation isn't set up yet. An admin needs to add an API key.",
        retryable=False,
    )
