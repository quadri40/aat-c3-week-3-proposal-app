import json

import httpx2
import openai
import pytest
from sqlalchemy import select, text, update

from app import worker
from app.content import DraftOutput
from app.llm import gateway
from app.llm.providers import OpenAIProvider, ProviderError
from app.models import AiUsage, AuditEntry, ModelSetting, ProviderHealth
from tests.conftest import GOOD_DRAFT, INTAKE, FakeProvider, spend
from tests.test_proposals import create, generate, reload

DOWN = ProviderError("LLM_UNREACHABLE", "Main one is down.", retryable=True)
SLOW = ProviderError("LLM_TIMEOUT", "Main one is slow.", retryable=True, maybe_billed=True)
BAD_KEY = ProviderError("LLM_AUTH_FAILED", "Bad key.", retryable=False)


class FakeOpenAI(FakeProvider):
    name = "openai"
    model = "gpt-6.2-sol"


@pytest.fixture
def pair(monkeypatch):
    """Both providers. Give the steps for each."""
    monkeypatch.setattr(gateway, "_WAIT_SECONDS", 0)

    def install(main: list, backup: list) -> tuple[FakeProvider, FakeProvider]:
        fakes = {"anthropic": FakeProvider(*main), "openai": FakeOpenAI(*backup)}
        monkeypatch.setattr(gateway, "get_provider", lambda name: fakes[name])
        monkeypatch.setattr(gateway, "configured", lambda name: True)
        return fakes["anthropic"], fakes["openai"]

    return install


@pytest.fixture
def draft(sign_in):
    client = sign_in("sales")

    def make():
        proposal = create(client)
        assert generate(client, proposal).status_code == 202
        assert worker.run_once()
        return reload(client, proposal)

    return make


@pytest.mark.parametrize(
    ("steps", "tries"), [([DOWN, DOWN], 2), ([SLOW], 1), ([BAD_KEY], 1), (["junk", DOWN, DOWN], 3)]
)
def test_the_backup_takes_over(pair, draft, db, steps, tries):
    main, backup = pair(steps, [GOOD_DRAFT])
    done = draft()
    assert (done["status"], done["failure"]) == ("IN_REVIEW", None)
    assert (done["content"]["provider"], done["content"]["model"]) == ("openai", "gpt-6.2-sol")
    assert done["content"]["used_fallback"] is True
    assert (len(main.prompts), len(backup.prompts)) == (tries, 1)
    # Hidden from the second provider just as from the first.
    for secret in ("Dana", "Reyes", "Acme", "18,500"):
        assert secret not in backup.prompts[0]
    entry = db.scalar(select(AuditEntry).where(AuditEntry.event == "generation.succeeded"))
    assert entry.details["fallback_reason"] == steps[-1].code


def test_the_backup_must_pass_the_same_checks(pair, draft):
    pair([DOWN, DOWN], [GOOD_DRAFT | {"project_scope": "Build for $9,999"}, GOOD_DRAFT])
    assert draft()["content"]["used_fallback"] is True


def test_an_answer_that_fails_our_checks_does_not_switch(pair, draft):
    _, backup = pair(["junk", "junk"], [GOOD_DRAFT])
    assert draft()["failure"]["code"] == "LLM_OUTPUT_INVALID"
    assert backup.prompts == []


def test_both_down_reports_the_first_problem_and_keeps_the_details(pair, draft):
    pair([BAD_KEY], [DOWN, DOWN])
    failed = draft()
    assert (failed["status"], failed["failure"]["code"]) == ("GENERATION_FAILED", "LLM_AUTH_FAILED")
    assert failed["intake"] == INTAKE


def test_a_provider_that_keeps_failing_is_left_alone_then_tried_again(pair, draft, db):
    main, _ = pair([SLOW] * 3 + [GOOD_DRAFT], [GOOD_DRAFT] * 4)
    for _ in range(3):
        assert draft()["content"]["used_fallback"] is True
    assert draft()["content"]["used_fallback"] is True
    assert len(main.prompts) == 3  # The fourth draft didn't wait for it.

    db.execute(update(ProviderHealth).values(paused_until=text("now() - interval '1 second'")))
    db.commit()
    assert draft()["content"]["used_fallback"] is False
    assert db.scalar(select(ProviderHealth)) is None


def test_one_more_failure_after_a_pause_pauses_again(pair, draft, db):
    main, _ = pair([SLOW] * 4, [GOOD_DRAFT] * 5)
    for _ in range(3):
        draft()
    db.execute(update(ProviderHealth).values(paused_until=text("now() - interval '1 second'")))
    db.commit()
    draft()
    draft()
    assert len(main.prompts) == 4


def test_without_a_backup_a_provider_is_never_left_alone(sign_in, provider, draft):
    fake = provider(*[SLOW] * 8, GOOD_DRAFT)  # No OpenAI key in tests, so no backup.
    for _ in range(4):
        assert draft()["failure"]["code"] == "LLM_TIMEOUT"
    assert draft()["status"] == "IN_REVIEW"
    assert len(fake.prompts) == 9


def test_the_limit_also_stops_the_backup(pair, draft, db):
    _, backup = pair([SLOW], [GOOD_DRAFT])
    with spend(db, "2.95"):
        failed = draft()
    assert failed["failure"]["code"] == "LLM_TIMEOUT"  # What went wrong first.
    assert backup.prompts == []


def test_nothing_new_starts_close_to_the_end_of_the_lease(pair, draft, monkeypatch):
    monkeypatch.setattr(gateway, "_NO_NEW_CALLS_AFTER", -1)
    main, backup = pair([DOWN, DOWN], [GOOD_DRAFT])
    assert draft()["failure"]["code"] == "LLM_UNREACHABLE"
    assert (len(main.prompts), backup.prompts) == (1, [])


def test_the_backup_is_priced_as_itself(pair, draft, db):
    pair([DOWN, DOWN], [GOOD_DRAFT])
    draft()
    row = db.scalar(select(AiUsage))
    assert (row.provider, row.model, float(row.cost_usd)) == ("openai", "gpt-6.2-sol", 0.007)


def test_a_rewrite_can_use_the_backup_and_the_draft_stays_marked(pair, draft, sign_in):
    main, _ = pair([GOOD_DRAFT, DOWN, DOWN], [{"body": "Better words. Not included: the ERP."}])
    done = draft()
    assert done["content"]["used_fallback"] is False
    sales = sign_in("sales")

    def rewrite(current):
        url = f"/api/proposals/{current['id']}/sections/project_scope/rewrite"
        assert sales.post(url, json={"version": current["version"], "request": "Shorter"}).status_code == 202
        assert worker.run_once()
        return reload(sales, current)

    done = rewrite(done)
    assert done["content"]["used_fallback"] is True
    main.steps = [{"body": "Even better words."}]
    assert rewrite(done)["content"]["used_fallback"] is True  # Other parts may still be the backup's.


def test_every_task_has_a_backup_with_another_provider(db):
    rows = db.scalars(select(ModelSetting)).all()
    assert {r.task for r in rows} == {"extraction", "generation", "regeneration"}
    assert all(r.provider == "anthropic" and r.fallback_model.startswith("gpt-") for r in rows)


# The real OpenAI SDK against a fake server: no key, no network, no cost.


def call(handler):
    made = OpenAIProvider("test-key", timeout=5, max_tokens=8000)
    assert made._client.max_retries == 0
    made._client = openai.OpenAI(
        api_key="test-key",
        max_retries=0,
        http_client=openai.DefaultHttpxClient(transport=httpx2.MockTransport(handler)),
    )
    return made.complete(
        model="gpt-6.2-sol",
        effort="medium",
        system="rules",
        user="hi",
        schema=DraftOutput.model_json_schema(),
    )


def reply(status="completed", content=None, **more):
    part = content or {"type": "output_text", "text": "{}", "annotations": []}
    return {
        "id": "resp_1",
        "object": "response",
        "created_at": 1,
        "model": "gpt-6.2-sol",
        "status": status,
        "output": [
            {"id": "rs_1", "type": "reasoning", "summary": []},
            {"id": "m_1", "type": "message", "role": "assistant", "status": "completed", "content": [part]},
        ],
        "usage": {"input_tokens": 11, "output_tokens": 7, "total_tokens": 18},
        "parallel_tool_calls": False,
        "tool_choice": "auto",
        "tools": [],
    } | more


def test_openai_request_and_reply():
    sent = {}

    def handler(request):
        sent.update(json.loads(request.content), path=request.url.path)
        return httpx2.Response(200, json=reply())

    result = call(handler)
    assert (result.text, result.unusable, result.input_tokens, result.output_tokens) == ("{}", None, 11, 7)
    assert (sent["path"], sent["store"], sent["instructions"]) == ("/v1/responses", False, "rules")
    assert sent["max_output_tokens"] == 8000 and sent["reasoning"] == {"effort": "medium"}
    form = sent["text"]["format"]
    assert (form["type"], form["strict"]) == ("json_schema", True)
    assert form["schema"]["additionalProperties"] is False
    assert set(form["schema"]["required"]) == set(form["schema"]["properties"])


@pytest.mark.parametrize(
    ("body", "unusable"),
    [
        (reply("incomplete", incomplete_details={"reason": "max_output_tokens"}), "max_output_tokens"),
        (reply("incomplete", incomplete_details={"reason": "content_filter"}), "content_filter"),
        (reply(content={"type": "refusal", "refusal": "No."}), "refusal"),
    ],
)
def test_openai_unfinished_replies_are_flagged(body, unusable):
    assert call(lambda _: httpx2.Response(200, json=body)).unusable == unusable


def problem(status, kind="x"):
    return httpx2.Response(status, json={"error": {"message": "secret", "type": kind, "code": None}})


@pytest.mark.parametrize(
    ("answer", "code", "retryable", "maybe_billed"),
    [
        (problem(401), "LLM_AUTH_FAILED", False, False),
        (problem(400), "LLM_PROVIDER_ERROR", False, False),
        (problem(429), "LLM_RATE_LIMITED", True, False),
        (problem(429, "insufficient_quota"), "LLM_OUT_OF_CREDIT", False, False),
        (problem(503), "LLM_PROVIDER_ERROR", True, False),
        (httpx2.Response(200, json=reply("failed")), "LLM_PROVIDER_ERROR", True, True),
        (httpx2.Response(200, html="<h1>Down for maintenance</h1>"), "LLM_PROVIDER_ERROR", True, True),
        (httpx2.ReadTimeout("x"), "LLM_TIMEOUT", True, True),
        (httpx2.ConnectError("x"), "LLM_UNREACHABLE", True, False),
    ],
)
def test_openai_errors(answer, code, retryable, maybe_billed):
    def handler(request):
        if isinstance(answer, Exception):
            raise answer
        return answer

    with pytest.raises(ProviderError) as caught:
        call(handler)
    error = caught.value
    assert (error.code, error.retryable, error.maybe_billed) == (code, retryable, maybe_billed)
    assert "secret" not in error.message
