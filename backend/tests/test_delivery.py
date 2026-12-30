import base64
import hashlib
import hmac
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import httpx2
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import text

from app import links, mail
from app.config import get_settings
from app.main import app
from app.services.housekeeping import tidy
from app.services.tracking import short_ip
from app.worker import run_once
from tests.test_approval import INTAKE, act, decide, draft, submitted, url  # noqa: F401

SECRET = base64.b64encode(b"webhook-test-secret").decode()
OK = httpx2.Response(200, json={"id": "email-1"})


class Resend:
    """Plays the provider. Each step is a response or an exception; the last one repeats."""

    def __init__(self):
        self.steps = [OK]
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        step = self.steps.pop(0) if len(self.steps) > 1 else self.steps[0]
        if isinstance(step, BaseException):
            raise step
        return step

    @property
    def client_emails(self):
        return [r for r in self.requests if r.headers["idempotency-key"].startswith("delivery-")]


@pytest.fixture
def resend(monkeypatch):
    fake = Resend()
    settings = get_settings()
    monkeypatch.setattr(settings, "email_mode", "resend")
    monkeypatch.setattr(settings, "resend_api_key", SecretStr("test"))
    monkeypatch.setattr(settings, "resend_webhook_secret", SecretStr(f"whsec_{SECRET}"))
    monkeypatch.setattr(settings, "email_allowlist", "dana@acme.example, SALES@test.example")
    monkeypatch.setattr(mail, "get_mailer", lambda: mail.ResendMailer(httpx2.MockTransport(fake)))
    return fake


@pytest.fixture
def approved(draft, sign_in, resend):  # noqa: F811
    sales, p = submitted(draft)
    decide(sign_in("approver"), p, "approve")
    work()
    resend.requests.clear()
    return sales, sales.get(url(p)).json()


def work(db=None):
    """Run every waiting job, optionally as if the retry delays had passed."""
    if db:
        db.execute(text("UPDATE jobs SET run_after = now()"))
        db.commit()
    while run_once():
        pass


def send(sales, p):
    r = act(sales, p, "send")
    assert r.status_code == 202, r.text
    work()
    return sales.get(url(p)).json()


def hook(kind, p=None, *, at=None, event_id="evt-1", secret=SECRET, age=0, email_id="email-1"):
    at = at or datetime.now(UTC)
    data = {"email_id": email_id}
    if p:
        data["tags"] = {"delivery_id": p["deliveries"][0]["id"]}
    body = json.dumps({"type": f"email.{kind}", "created_at": at.isoformat(), "data": data}).encode()
    stamp = str(int(time.time()) - age)
    signed = f"{event_id}.{stamp}.".encode() + body
    signature = base64.b64encode(hmac.new(base64.b64decode(secret), signed, hashlib.sha256).digest()).decode()
    headers = {"svix-id": event_id, "svix-timestamp": stamp, "svix-signature": f"v1,wrong v1,{signature}"}
    return TestClient(app).post("/api/public/webhooks/resend", content=body, headers=headers)


def error(status, name):
    return httpx2.Response(status, json={"name": name, "message": "dana@acme.example is bad"})


def test_send_once_with_a_working_private_link(approved, resend):
    sales, p = approved
    after = send(sales, p)
    assert after["status"] == "SENT" and after["deliveries"][0]["state"] == "ACCEPTED"
    [request] = resend.client_emails
    sent = json.loads(request.content)
    assert sent["to"] == ["dana@acme.example"] and sent["reply_to"] == "hello@koya.example"
    token = sent["text"].split("/p/")[1].split()[0]
    client = TestClient(app)
    page = client.get(f"/api/public/proposals/{token}").json()
    assert page["company_name"] == "Acme Robotics Ltd"
    locked = sales.get(url(p, f"submissions/{p['submission']['id']}")).json()
    assert [(s["body"], s["tables"]) for s in page["sections"]] == [
        (s["body"], s["tables"]) for s in locked["sections"]
    ]
    assert "Sam Sales" not in json.dumps([s for s in page["sections"] if s["key"] == "project_scope"])
    ends = date.fromisoformat(p["submission"]["valid_until"])
    assert f"open until {ends.day} {ends:%B %Y}" in sent["text"]
    assert "origin" not in json.dumps(page) and "claude" not in json.dumps(page)
    file = client.get(f"/api/public/proposals/{token}/pdf")
    assert file.content.startswith(b"%PDF-") and "attachment" in file.headers["content-disposition"]
    assert act(sales, after, "send").status_code == 409


def test_unapproved_proposals_are_never_sent(draft, resend):  # noqa: F811
    sales, p = draft()
    assert act(sales, p, "send").status_code == 409
    p = act(sales, p, "submit").json()
    assert act(sales, p, "send").status_code == 409
    work()
    assert resend.client_emails == []


def test_address_off_the_list_is_refused_before_approval(draft, resend):  # noqa: F811
    sales, p = draft(INTAKE | {"client_email": "stranger@else.example"})
    assert act(sales, p, "submit").json()["error"]["code"] == "RECIPIENT_NOT_ALLOWED"


def test_unanswered_send_is_retried_with_the_same_email(approved, resend, db):
    sales, p = approved
    resend.steps = [httpx2.ReadTimeout("slow"), error(500, "application_error"), OK]
    assert send(sales, p)["status"] == "DELIVERING"
    work(db)
    work(db)
    assert sales.get(url(p)).json()["status"] == "SENT"
    first, *rest = resend.client_emails
    assert len(rest) == 2
    for again in rest:
        assert again.headers["idempotency-key"] == first.headers["idempotency-key"]
        assert again.content == first.content


@pytest.mark.parametrize(
    ("steps", "status"),
    [
        ([error(422, "invalid_parameter")], "DELIVERY_FAILED"),
        ([error(429, "daily_quota_exceeded")], "DELIVERY_FAILED"),
        # The refusal says nothing about the first try, which may have arrived.
        ([httpx2.ReadTimeout("slow"), error(422, "invalid_parameter")], "DELIVERY_UNCERTAIN"),
        ([httpx2.ReadTimeout("slow"), error(409, "invalid_idempotent_request")], "DELIVERY_UNCERTAIN"),
    ],
)
def test_giving_up(approved, resend, db, steps, status):
    sales, p = approved
    resend.steps = steps
    send(sales, p)
    work(db)
    after = sales.get(url(p)).json()
    assert after["status"] == status
    assert "acme" not in json.dumps(after["failure"])


@pytest.mark.parametrize(
    ("step", "status"),
    [(httpx2.ReadTimeout("slow"), "DELIVERY_UNCERTAIN"), (httpx2.ConnectError("no"), "DELIVERY_FAILED")],
)
def test_retries_stop_before_the_provider_forgets_the_key(approved, resend, db, step, status):
    sales, p = approved
    resend.steps = [step]
    send(sales, p)
    db.execute(text("UPDATE deliveries SET first_attempt_at = now() - interval '23.5 hours'"))
    calls = len(resend.client_emails)
    work(db)
    assert sales.get(url(p)).json()["status"] == status
    assert len(resend.client_emails) == calls


def test_worker_dying_mid_send_counts_as_maybe_sent(approved, resend, db):
    sales, p = approved
    act(sales, p, "send")
    resend.steps = [KeyboardInterrupt(), OK]
    with pytest.raises(KeyboardInterrupt):
        work()
    assert db.scalar(text("SELECT maybe_sent FROM deliveries"))
    db.execute(text("UPDATE jobs SET locked_until = now() - interval '1 second' WHERE status = 'RUNNING'"))
    work(db)
    assert sales.get(url(p)).json()["status"] == "SENT"
    assert len({r.headers["idempotency-key"] for r in resend.client_emails}) == 1


def test_failed_send_can_be_tried_again(approved, resend):
    sales, p = approved
    resend.steps = [error(422, "invalid_parameter")]
    p = send(sales, p)
    resend.steps = [OK]
    p = send(sales, p)
    assert p["status"] == "SENT" and [d["state"] for d in p["deliveries"]] == ["ACCEPTED", "FAILED"]


@pytest.mark.parametrize(("outcome", "emails"), [("sent", 0), ("resend", 1)])
def test_person_settles_an_uncertain_send(approved, resend, db, outcome, emails):
    sales, p = approved
    resend.steps = [httpx2.ReadTimeout("slow"), error(409, "invalid_idempotent_request")]
    send(sales, p)
    work(db)
    p = sales.get(url(p)).json()
    resend.steps, resend.requests = [OK], []
    assert act(sales, p, "resolve-delivery", outcome=outcome).status_code == 200
    work()
    assert sales.get(url(p)).json()["status"] == "SENT"
    assert len(resend.client_emails) == emails


# Webhooks


def test_forged_old_or_unsigned_webhooks_are_refused(approved, resend):
    sales, p = approved
    p = send(sales, p)
    assert hook("bounced", p, secret=base64.b64encode(b"other").decode()).status_code == 401
    assert hook("bounced", p, age=600).status_code == 401
    assert TestClient(app).post("/api/public/webhooks/resend", content=b"{}").status_code == 401
    assert sales.get(url(p)).json()["deliveries"][0]["last_event"] is None


def test_webhooks_apply_once_and_in_time_order(approved, resend, db):
    sales, p = approved
    p = send(sales, p)
    now = datetime.now(UTC)
    assert hook("bounced", p, at=now, event_id="b").status_code == 204
    assert hook("bounced", p, at=now, event_id="b").status_code == 204
    assert hook("sent", at=now - timedelta(minutes=1), event_id="a").status_code == 204
    assert sales.get(url(p)).json()["deliveries"][0]["last_event"] == "bounced"
    assert db.scalar(text("SELECT count(*) FROM jobs WHERE payload->>'about' = 'bounced'")) == 1
    resend.requests.clear()
    work()
    assert json.loads(resend.requests[0].content)["to"] == ["sales@test.example"]


def test_webhook_settles_a_send_we_never_heard_back_from(approved, resend, db):
    sales, p = approved
    resend.steps = [httpx2.ReadTimeout("slow")]
    p = send(sales, p)
    assert hook("delivered", p).status_code == 204
    assert sales.get(url(p)).json()["status"] == "SENT"
    calls = len(resend.client_emails)
    work(db)
    assert len(resend.client_emails) == calls


def test_unknown_events_are_accepted_and_ignored(approved, resend):
    assert hook("opened").status_code == 204
    assert hook("delivered", event_id="x", email_id="someone-elses").status_code == 204


# The client's link


def test_link_can_expire_or_be_revoked_and_cannot_be_guessed(approved, resend, sign_in, db):
    sales, p = approved
    p = send(sales, p)
    d = p["deliveries"][0]["id"]
    good = links.token(UUID(d))
    client = TestClient(app)
    path = "/api/public/proposals/"
    assert client.get(path + good).status_code == 200
    for bad in (good[:-1] + ("0" if good[-1] != "0" else "1"), d.replace("-", ""), "é" * 96, "x"):
        assert client.get(path + bad).status_code == 404
    db.execute(text("UPDATE deliveries SET link_expires_at = now() - interval '1 second'"))
    db.commit()
    assert client.get(path + good).status_code == 410
    db.execute(text("UPDATE deliveries SET link_expires_at = now() + interval '1 day'"))
    db.commit()
    assert act(sign_in("sales2"), p, f"deliveries/{d}/revoke-link").status_code == 404
    assert act(sales, p, f"deliveries/{d}/revoke-link").status_code == 200
    assert client.get(path + good + "/pdf").status_code == 404


def test_visits_are_logged_briefly_and_deleted_later(approved, resend, db, caplog):
    sales, p = approved
    p = send(sales, p)
    token = links.token(UUID(p["deliveries"][0]["id"]))
    agent = {"User-Agent": "Mozilla/5.0 (iPhone) AppleWebKit Version/18 Mobile Safari/604"}
    with caplog.at_level("INFO"):
        for _ in range(3):
            TestClient(app).get(f"/api/public/proposals/{token}", headers=agent)
    assert token not in str([r.__dict__ for r in caplog.records if r.name == "api"])
    [visit] = sales.get(url(p, "accesses")).json()
    assert (visit["kind"], visit["browser"]) == ("page", "Safari, mobile")
    db.execute(text("UPDATE link_accesses SET at = now() - interval '91 days'"))
    tidy(db)
    assert sales.get(url(p, "accesses")).json() == []


def test_downloads_are_limited_per_link(approved, resend, monkeypatch):
    sales, p = approved
    p = send(sales, p)
    monkeypatch.setattr(get_settings(), "link_downloads_per_window", 3)
    monkeypatch.setattr("app.pdf.render", lambda *_: time.sleep(0.05) or b"%PDF-")
    path = "/api/public/proposals/" + links.token(UUID(p["deliveries"][0]["id"]))
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda _: TestClient(app).get(path + "/pdf").status_code, range(8)))
    assert sorted(codes) == [200] * 3 + [429] * 5
    assert TestClient(app).get(path).status_code == 200


def test_ip_addresses_are_shortened():
    assert short_ip("203.0.113.77") == "203.0.113.0/24"
    assert short_ip("2001:db8:1:2:3::4") == "2001:db8:1::/48"
    assert short_ip("::ffff:203.0.113.77") == "203.0.113.0/24"
    assert short_ip("testclient") == "unknown"


def test_sent_proposal_is_final_and_revised_as_a_new_one(approved, resend):
    sales, p = approved
    p = send(sales, p)
    edit = {"version": p["version"], "body": "x"}
    assert sales.put(url(p, "sections/project_scope"), json=edit).status_code == 409
    new = act(sales, p, "revise").json()
    assert new["id"] != p["id"] and new["revision"] == 2 and new["status"] == "IN_REVIEW"
    assert new["submission"] is None and new["deliveries"] == []
    assert act(sales, p, "revise").json()["id"] == new["id"]
    assert act(sales, new, "send").status_code == 409


def test_staff_notices_name_no_client(draft, resend, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "email_allowlist", "dana@acme.example,approver@test.example")
    submitted(draft)
    work()
    [notice] = [json.loads(r.content) for r in resend.requests]
    assert notice["to"] == ["approver@test.example"]
    assert "Acme" not in json.dumps(notice) and "Dana" not in json.dumps(notice)


@pytest.fixture
def broken_log(db):
    """A database that refuses new audit entries, and a way to repair it."""
    db.execute(
        text(
            "CREATE FUNCTION log_is_full() RETURNS trigger LANGUAGE plpgsql AS "
            "$$ BEGIN RAISE EXCEPTION 'log is full'; END $$"
        )
    )

    def repair():
        db.rollback()
        db.execute(text("DROP TRIGGER IF EXISTS log_is_full ON audit_log"))
        db.commit()

    def break_it():
        db.execute(
            text(
                "CREATE TRIGGER log_is_full BEFORE INSERT ON audit_log "
                "FOR EACH ROW EXECUTE FUNCTION log_is_full()"
            )
        )
        db.commit()
        return repair

    yield break_it
    repair()
    db.execute(text("DROP FUNCTION log_is_full()"))
    db.commit()


def test_nothing_is_approved_without_a_log_entry(draft, resend, sign_in, broken_log):  # noqa: F811
    sales, p = submitted(draft)
    approver = sign_in("approver")
    repair = broken_log()
    r = decide(approver, p, "approve")
    assert (r.status_code, r.json()["error"]["code"]) == (500, "INTERNAL_ERROR")
    assert r.json()["error"]["correlation_id"].startswith("req_")
    assert sales.get(url(p)).json()["status"] == "PENDING_APPROVAL"
    repair()
    assert decide(approver, p, "approve").json()["status"] == "APPROVED"


def test_log_failure_after_the_email_went_out_never_sends_a_second_one(approved, resend, db, broken_log):
    sales, p = approved
    act(sales, p, "send")
    repair = broken_log()
    work()
    assert len(resend.client_emails) == 1
    assert sales.get(url(p)).json()["status"] == "DELIVERING"  # Not "failed", which invites a resend.
    repair()
    work(db)
    assert sales.get(url(p)).json()["status"] == "SENT"
    # The provider treats a repeat with the same key as the same email.
    assert len({r.headers["idempotency-key"] for r in resend.client_emails}) == 1


def test_replies_go_to_the_address_that_was_approved(approved, resend, monkeypatch):
    """A later change of the setting, or of the owner, never alters an email that may be on its way."""
    sales, p = approved
    monkeypatch.setattr(get_settings(), "email_contact", "new@koya.example")
    send(sales, p)
    [request] = resend.client_emails
    assert json.loads(request.content)["reply_to"] == "hello@koya.example"
    assert "sales@test.example" not in request.content.decode()


def test_submissions_from_before_the_contact_address_must_be_submitted_again(approved, resend, db):
    sales, p = approved
    db.execute(text("UPDATE submissions SET contact_email = NULL"))
    db.commit()
    r = act(sales, p, "send")
    assert r.status_code == 409 and r.json()["error"]["code"] == "CONTACT_MISSING"
    assert resend.client_emails == []
    p = act(sales, p, "withdraw").json()
    assert act(sales, p, "submit").json()["submission"]["contact_email"] == "hello@koya.example"
