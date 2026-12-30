import json
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Protocol

import anthropic
import httpx2
import openai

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


class ProviderError(AppError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool,
        maybe_billed: bool = False,
        wait: float | None = None,
    ):
        super().__init__(code, message, status=502, stage="generation", retryable=retryable)
        # The request may have been processed, and charged for, without us getting the answer.
        self.maybe_billed = maybe_billed
        # Seconds the provider asked us to wait before trying again.
        self.wait = wait


# These fail before anything is sent, so they can't cost anything.
_NEVER_SENT = (httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.PoolTimeout)


def _wait(exc: Any) -> float | None:
    try:
        return float(exc.response.headers["retry-after"])
    except (KeyError, ValueError):
        return None


def _unreadable() -> ProviderError:
    """A success status without a usable answer, such as a proxy's error page."""
    return ProviderError(
        "LLM_PROVIDER_ERROR",
        "The AI provider had a problem. Try again.",
        retryable=True,
        maybe_billed=True,
    )


@contextmanager
def _translated(sdk: Any) -> Iterator[None]:
    """Turn a provider's errors into ours. Both SDKs use the same names for them."""
    try:
        yield
    except (sdk.AuthenticationError, sdk.PermissionDeniedError) as exc:
        raise ProviderError(
            "LLM_AUTH_FAILED", "The AI provider rejected our credentials. Tell an admin.", retryable=False
        ) from exc
    except sdk.RateLimitError as exc:
        if "insufficient_quota" in (getattr(exc, "code", None), getattr(exc, "type", None)):
            raise ProviderError(
                "LLM_OUT_OF_CREDIT",
                "Our account with the AI provider has run out of credit. Tell an admin.",
                retryable=False,
            ) from exc
        raise ProviderError(
            "LLM_RATE_LIMITED",
            "The AI provider is busy. Try again in a minute.",
            retryable=True,
            wait=_wait(exc),
        ) from exc
    except sdk.APITimeoutError as exc:
        raise ProviderError(
            "LLM_TIMEOUT",
            "The AI provider took too long to answer. Try again.",
            retryable=True,
            maybe_billed=not isinstance(exc.__cause__, _NEVER_SENT),
        ) from exc
    except sdk.APIConnectionError as exc:
        raise ProviderError(
            "LLM_UNREACHABLE",
            "We couldn't reach the AI provider. Try again.",
            retryable=True,
            maybe_billed=not isinstance(exc.__cause__, _NEVER_SENT),
        ) from exc
    except sdk.APIStatusError as exc:
        retryable = exc.status_code >= 500 or exc.status_code in (408, 409)
        raise ProviderError(
            "LLM_PROVIDER_ERROR",
            "The AI provider had a problem. Try again."
            if retryable
            else "The AI provider rejected this request. Tell an admin.",
            retryable=retryable,
            # A timeout on their side. Other errors are clear answers that nothing was written.
            maybe_billed=exc.status_code in (408, 504),
            wait=_wait(exc),
        ) from exc
    except (sdk.APIError, AttributeError, TypeError) as exc:
        raise _unreadable() from exc


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str, timeout: float, max_tokens: int):
        # The gateway retries instead, so that every attempt is counted.
        self._client = anthropic.Anthropic(api_key=api_key, timeout=timeout, max_retries=0)
        self._max_tokens = max_tokens

    def complete(
        self, *, model: str, effort: str, system: str, user: str, schema: dict[str, Any]
    ) -> Completion:
        with _translated(anthropic):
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
            text = next((b.text for b in reversed(response.content) if b.type == "text"), "")
            stop = response.stop_reason
            return Completion(
                text=text,
                unusable=None if stop == "end_turn" else str(stop),
                model=response.model,
                input_tokens=response.usage.input_tokens,
                output_tokens=response.usage.output_tokens,
            )


class OpenAIProvider:
    name = "openai"

    def __init__(self, api_key: str, timeout: float, max_tokens: int):
        self._client = openai.OpenAI(api_key=api_key, timeout=timeout, max_retries=0)
        self._max_tokens = max_tokens

    def complete(
        self, *, model: str, effort: str, system: str, user: str, schema: dict[str, Any]
    ) -> Completion:
        with _translated(openai):
            response = self._client.responses.create(
                model=model,
                max_output_tokens=self._max_tokens,
                instructions=system,
                input=[{"role": "user", "content": user}],
                reasoning={"effort": effort},
                # Don't keep the answer on their side for later requests.
                store=False,
                text={"format": {"type": "json_schema", "name": "answer", "schema": schema, "strict": True}},
            )
            if response.status == "failed":
                raise _unreadable()
            return Completion(
                text=response.output_text,
                unusable=self._unusable(response),
                model=response.model,
                input_tokens=response.usage.input_tokens,
                output_tokens=response.usage.output_tokens,
            )

    @staticmethod
    def _unusable(response: Any) -> str | None:
        if response.status != "completed":
            details = response.incomplete_details
            return (details.reason if details else None) or str(response.status)
        # A refusal still counts as completed, so look for one.
        parts = [part for item in response.output if item.type == "message" for part in item.content]
        return "refusal" if any(part.type == "refusal" for part in parts) else None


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
            "not_included": ["[Simulated draft] Anything outside the scope above"],
            "deliverables": [
                {"name": name.strip(), "description": "", "done_when": "you have tried it and agree it works"}
                for name in re.split(r"[,;\n]", source("recommended_services"))
                if name.strip()
            ],
            "needed_from_client": [
                "[Simulated draft] One person who can answer questions and make decisions"
            ],
            "assumptions": ["[Simulated draft] The systems involved stay as they are during the work"],
            "success_measures": [line for line in goals.splitlines() if line.strip()],
            "missing_information": [],
        }


_PROVIDERS: dict[str, type[AnthropicProvider] | type[OpenAIProvider]] = {
    "anthropic": AnthropicProvider,
    "openai": OpenAIProvider,
}


@lru_cache
def _client(name: str, api_key: str, timeout: float, max_tokens: int) -> Provider:
    return _PROVIDERS[name](api_key, timeout, max_tokens)


def _key(name: str) -> str:
    settings = get_settings()
    secret = {"anthropic": settings.anthropic_api_key, "openai": settings.openai_api_key}.get(name)
    return secret.get_secret_value() if secret else ""


def configured(name: str) -> bool:
    return get_settings().simulate_llm or bool(_key(name))


def get_provider(name: str) -> Provider:
    settings = get_settings()
    if settings.simulate_llm:
        return SimulatedProvider()
    if key := _key(name):
        return _client(name, key, settings.llm_timeout_seconds, settings.llm_max_output_tokens)
    raise ProviderError(
        "LLM_NOT_CONFIGURED",
        "AI generation isn't set up yet. An admin needs to add an API key.",
        retryable=False,
    )
