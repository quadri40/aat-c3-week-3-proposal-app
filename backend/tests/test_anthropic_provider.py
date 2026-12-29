"""Runs the real SDK against a fake HTTP server: no key, no network, no cost."""

import json

import anthropic
import httpx2
import pytest

from app.content import DraftOutput
from app.errors import AppError
from app.llm.providers import AnthropicProvider


def provider(handler) -> AnthropicProvider:
    made = AnthropicProvider("test-key", timeout=5, max_tokens=8000)
    made._client = anthropic.Anthropic(
        api_key="test-key",
        max_retries=0,
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler)),
    )
    return made


def call(handler):
    return provider(handler).complete(
        model="claude-opus-5-6",
        effort="medium",
        system="rules",
        user="hello",
        schema=DraftOutput.model_json_schema(),
    )


def reply(stop_reason="end_turn", content=None):
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-6",
        "content": content
        if content is not None
        else [{"type": "thinking", "thinking": "", "signature": "x"}, {"type": "text", "text": "{}"}],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 11, "output_tokens": 7},
    }


def test_request_and_reply():
    sent = {}

    def handler(request):
        sent.update(json.loads(request.content))
        return httpx2.Response(200, json=reply())

    result = call(handler)
    assert (result.text, result.unusable, result.input_tokens, result.output_tokens) == ("{}", None, 11, 7)
    assert sent["output_config"]["effort"] == "medium"
    schema = sent["output_config"]["format"]["schema"]
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"])


@pytest.mark.parametrize("stop", ["refusal", "max_tokens", "schema_enforcement_failed"])
def test_unfinished_replies_are_flagged(stop):
    assert call(lambda _: httpx2.Response(200, json=reply(stop, []))).unusable == stop


@pytest.mark.parametrize(
    ("status", "code", "retryable", "maybe_billed"),
    [
        (401, "LLM_AUTH_FAILED", False, False),
        (400, "LLM_PROVIDER_ERROR", False, False),
        (429, "LLM_RATE_LIMITED", True, False),
        (529, "LLM_PROVIDER_ERROR", True, False),
        (504, "LLM_PROVIDER_ERROR", True, True),
    ],
)
def test_http_errors(status, code, retryable, maybe_billed):
    body = {"type": "error", "error": {"type": "x", "message": "secret detail"}}
    with pytest.raises(AppError) as caught:
        call(lambda _: httpx2.Response(status, json=body, headers={"retry-after": "3"}))
    assert (caught.value.code, caught.value.retryable) == (code, retryable)
    assert caught.value.maybe_billed is maybe_billed
    assert caught.value.wait == (3 if retryable else caught.value.wait)
    assert "secret" not in caught.value.message


@pytest.mark.parametrize(
    ("error", "code", "maybe_billed"),
    [
        (httpx2.ReadTimeout, "LLM_TIMEOUT", True),
        (httpx2.ConnectTimeout, "LLM_TIMEOUT", False),
        (httpx2.ReadError, "LLM_UNREACHABLE", True),
        (httpx2.RemoteProtocolError, "LLM_UNREACHABLE", True),
        (httpx2.ConnectError, "LLM_UNREACHABLE", False),
    ],
)
def test_network_errors(error, code, maybe_billed):
    def handler(request):
        raise error("x", request=request)

    with pytest.raises(AppError) as caught:
        call(handler)
    assert (caught.value.code, caught.value.maybe_billed) == (code, maybe_billed)


def test_the_sdk_never_retries_on_its_own():
    # A hidden second attempt would be missing from the spending limits.
    assert AnthropicProvider("test-key", timeout=5, max_tokens=8000)._client.max_retries == 0
