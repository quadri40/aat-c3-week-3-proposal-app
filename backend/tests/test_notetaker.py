import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlalchemy import select, update

from app import worker
from app.config import Settings, get_settings
from app.main import app
from app.models import AuditEntry, Job, Proposal, User
from app.services.webhooks import sign
from tests.test_extraction import FOUND, NOTES

KEY = b"0123456789abcdef0123456789abcdef"
SECRET = "whsec_MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="
EVENT = {"salesperson_email": "Sales@test.example", "transcript": NOTES, "company_name": "Acme Robotics Ltd"}


@pytest.fixture(autouse=True)
def secret(monkeypatch, users):
    monkeypatch.setattr(get_settings(), "notes_webhook_secret", SecretStr(SECRET))


def post(event=EVENT, event_id="evt_1", key=KEY, at=None, changed=None):
    body = event if isinstance(event, bytes) else json.dumps(event).encode()
    stamp = str(int(at or time.time()))
    headers = {
        "webhook-id": event_id,
        "webhook-timestamp": stamp,
        "webhook-signature": sign(key, body, event_id, stamp),
    }
    return TestClient(app).post("/api/public/webhooks/call-notes", content=changed or body, headers=headers)


def test_a_transcript_becomes_a_draft_that_waits_for_its_salesperson(sign_in, provider, db):
    fake = provider(FOUND)
    r = post()
    assert (r.status_code, r.json()) == (202, {"created": True})
    while worker.run_once():
        pass
    assert fake.prompts == []  # Nothing goes to an AI until we know which names to hide.

    sales = sign_in("sales")
    (item,) = sales.get("/api/proposals").json()["items"]
    url = f"/api/proposals/{item['id']}"
    draft = sales.get(url).json()
    assert draft["status"] == "DRAFT" and draft["intake"]["company_name"] == "Acme Robotics Ltd"
    assert draft["intake"]["salesperson_name"] == "sales"
    assert sales.get(f"{url}/call-notes").json()["notes"] == NOTES
    early = sales.post(f"{url}/extract", json={"version": draft["version"], "notes": NOTES})
    assert early.json()["error"]["code"] == "INTAKE_INCOMPLETE"
    assert sign_in("sales2").get(url).status_code == 404

    intake = draft["intake"] | {"client_name": "Dana Reyes", "client_email": "dana@acme.example"}
    draft = sales.put(f"{url}/intake", json={"version": draft["version"], "intake": intake}).json()
    assert sales.post(f"{url}/extract", json={"version": draft["version"], "notes": NOTES}).status_code == 202
    assert worker.run_once()
    assert sales.get(url).json()["status"] == "AWAITING_VERIFICATION"
    assert "Dana" not in fake.prompts[0]
    notice = db.scalar(select(Job).where(Job.kind == "notify"))
    assert notice.payload == {"about": "received"}
    received = db.scalar(select(AuditEntry).where(AuditEntry.event == "proposal.received"))
    assert received.actor_id is None and "Acme" not in str(received.details)


def test_the_same_event_makes_one_draft(db):
    with ThreadPoolExecutor(4) as pool:
        replies = [r.json()["created"] for r in pool.map(lambda _: post(), range(4))]
    assert sorted(replies) == [False, False, False, True]
    assert len(db.scalars(select(Proposal)).all()) == 1


def test_forged_changed_or_old_requests_are_refused(db, monkeypatch):
    refused = [
        post(key=b"another key, another key, another key"),
        post(changed=json.dumps(EVENT | {"company_name": "Evil"}).encode()),
        post(at=time.time() - 600),
        post(event_id=""),
        TestClient(app).post("/api/public/webhooks/call-notes", json=EVENT),
    ]
    monkeypatch.setattr(get_settings(), "notes_webhook_secret", None)
    refused.append(post())
    assert [r.status_code for r in refused] == [401] * 6
    assert db.scalar(select(Proposal)) is None


@pytest.mark.parametrize(
    "event",
    [
        b"not json",
        b"[]",
        {"transcript": NOTES},
        EVENT | {"transcript": "short"},
        EVENT | {"transcript": "a" * 100_001},
        EVENT | {"date_of_call": "yesterday"},
        EVENT | {"company_name": "two\nlines"},
    ],
)
def test_unusable_events_say_why_without_repeating_client_details(event):
    r = post(event)
    assert r.status_code == 422
    assert r.json()["error"]["fields"]
    assert "Acme" not in r.text and "two" not in r.text


def test_too_large(db):
    assert post(b"x" * 600_001).status_code == 413


@pytest.mark.parametrize("who", ["approver@test.example", "nobody@test.example"])
def test_an_unknown_salesperson_can_be_fixed_and_sent_again(who, db):
    event = EVENT | {"salesperson_email": who}
    assert post(event).json()["error"]["code"] == "SALESPERSON_NOT_FOUND"
    db.execute(update(User).where(User.email == "sales2@test.example").values(email="spare@test.example"))
    if who.startswith("nobody"):
        db.execute(update(User).where(User.email == "spare@test.example").values(email=who))
        db.commit()
        assert post(event).json() == {"created": True}


def test_a_weak_secret_stops_the_app_from_starting():
    for weak in ("whsec_c2hvcnQ=", "not base64!"):
        with pytest.raises(ValidationError, match="NOTES_WEBHOOK_SECRET"):
            Settings(notes_webhook_secret=weak, _env_file=None)
    assert Settings(notes_webhook_secret="", _env_file=None).notes_webhook_secret is None
