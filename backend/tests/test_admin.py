import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.llm.providers import Completion
from app.main import app
from app.models import AuditEntry, ModelSetting, ProviderHealth
from app.services import ai_settings
from tests.conftest import GOOD_DRAFT, INTAKE
from tests.test_proposals import drafted

CHOICE = {
    "model": "claude-sonnet-5-6",
    "effort": "low",
    "fallback_model": "gpt-6.3-astra",
    "fallback_effort": "high",
}


@pytest.fixture
def admin(sign_in):
    return sign_in("admin")


@pytest.fixture
def with_keys(monkeypatch, db):
    monkeypatch.setattr(ai_settings, "configured", lambda name: name == "anthropic")
    before = [
        {c.name: getattr(row, c.name) for c in ModelSetting.__table__.columns}
        for row in db.scalars(select(ModelSetting))
    ]
    yield
    db.rollback()
    for row in before:
        db.merge(ModelSetting(**row))
    db.commit()


@pytest.mark.parametrize("who", ["sales", "approver", None])
def test_only_admins_get_in(sign_in, users, who):
    client = sign_in(who) if who else TestClient(app, headers={"X-Requested-With": "test"})
    person = f"/api/admin/people/{users['sales2'].id}"
    new = {"email": "new@test.example", "name": "New", "roles": ["ADMIN"]}
    calls = [
        client.get("/api/admin/ai"),
        client.put("/api/admin/ai/generation", json=CHOICE),
        client.get("/api/admin/people"),
        client.post("/api/admin/people", json=new),
        client.put(person, json={"name": "x", "roles": ["ADMIN"], "is_active": True}),
        client.post(f"{person}/password"),
    ]
    assert {r.status_code for r in calls} == {403 if who else 401}


def test_changing_a_model_takes_effect_on_the_next_draft(admin, with_keys, sign_in, provider, db):
    shown = admin.put("/api/admin/ai/generation", json=CHOICE)
    assert shown.status_code == 200, shown.text
    task = next(t for t in shown.json()["tasks"] if t["task"] == "generation")
    assert CHOICE.items() <= task.items()
    seen = []

    def answer():
        seen.append(1)
        return Completion("{}", "max_tokens", "claude-sonnet-5-6", 1, 1)

    done, fake = drafted(sign_in("sales"), provider, answer, GOOD_DRAFT)
    assert done["status"] == "IN_REVIEW" and seen
    entry = db.scalar(select(AuditEntry).where(AuditEntry.event == "settings.model_changed"))
    assert entry.details["before"]["model"] == "claude-opus-5-6"
    assert entry.details["after"] == CHOICE


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"model": "made-up"}, "model"),
        ({"effort": "extreme"}, "effort"),
        ({"model": "gpt-6.2-sol", "fallback_model": "claude-opus-5-6"}, "model"),  # No key for it.
        ({"fallback_model": "claude-opus-5-6"}, "fallback_model"),  # The same provider.
        ({"fallback_effort": None}, "fallback_effort"),
        ({"fallback_model": None}, "fallback_model"),
    ],
)
def test_unusable_choices_are_refused(admin, with_keys, change, field, db):
    r = admin.put("/api/admin/ai/generation", json=CHOICE | change)
    assert r.status_code == 422
    assert r.json()["error"]["fields"][0]["field"] == field
    assert db.get(ModelSetting, "generation").model == "claude-opus-5-6"


def test_the_backup_can_be_turned_off(admin, with_keys):
    off = CHOICE | {"fallback_model": None, "fallback_effort": None}
    assert admin.put("/api/admin/ai/extraction", json=off).status_code == 200
    assert admin.put("/api/admin/ai/nothing", json=off).status_code == 404


def test_settings_show_spending_and_trouble(admin, db):
    db.execute(
        text(
            "INSERT INTO ai_usage (task, provider, model, input_tokens, output_tokens, cost_usd, outcome) "
            "VALUES ('t', 'p', 'm', 0, 0, 1.25, 'ok'), ('t', 'p', 'm', 0, 0, 0.5, 'unknown')"
        )
    )
    db.add(ProviderHealth(provider="anthropic", failures=2, last_error="LLM_TIMEOUT"))
    db.commit()
    seen = admin.get("/api/admin/ai").json()
    assert seen["spend"]["today_usd"] == seen["spend"]["total_usd"] == 1.75
    assert seen["spend"]["estimated_usd"] == 0.5
    trouble = {p["name"]: p for p in seen["providers"]}
    assert (trouble["anthropic"]["failures"], trouble["anthropic"]["paused_until"]) == (2, None)
    assert trouble["openai"]["failures"] == 0
    assert "key" not in str(seen).replace("has_key", "")


def add(admin, **details):
    body = {"email": "New@Test.example", "name": "New Person", "roles": ["SALESPERSON"]} | details
    return admin.post("/api/admin/people", json=body)


def login(email, password):
    client = TestClient(app, headers={"X-Requested-With": "test"})
    return client, client.post("/api/auth/login", json={"email": email, "password": password})


def test_a_new_person_can_sign_in_with_the_password_shown_once(admin, db):
    made = add(admin).json()
    assert made["person"]["email"] == "new@test.example" and len(made["password"]) >= 20
    assert login("new@test.example", made["password"])[1].status_code == 200
    assert add(admin).json()["error"]["code"] == "EMAIL_TAKEN"
    assert "password" not in admin.get("/api/admin/people").text
    stored = " ".join(str(e.details) for e in db.scalars(select(AuditEntry)))
    assert made["password"] not in stored and "new@test.example" not in stored


def test_bad_accounts_are_refused(admin):
    for wrong in ({"email": "nope"}, {"roles": ["OWNER"]}, {"roles": []}, {"name": " "}):
        assert add(admin, **wrong).status_code == 422


def test_turning_off_an_account_signs_the_person_out_at_once(admin, sign_in, users):
    sales = sign_in("sales")
    url = f"/api/admin/people/{users['sales'].id}"
    off = admin.put(url, json={"name": "sales", "roles": ["SALESPERSON"], "is_active": False})
    assert off.json()["is_active"] is False
    assert sales.get("/api/proposals").status_code == 401
    # Turning it back on doesn't bring the old session back.
    admin.put(url, json={"name": "sales", "roles": ["SALESPERSON"], "is_active": True})
    assert sales.get("/api/proposals").status_code == 401


def test_a_new_password_replaces_the_old_one_and_its_sessions(admin, sign_in, users):
    sales = sign_in("sales")
    new = admin.post(f"/api/admin/people/{users['sales'].id}/password").json()["password"]
    assert sales.get("/api/auth/me").status_code == 401
    assert login("sales@test.example", "correct horse battery")[1].status_code == 401
    assert login("sales@test.example", new)[1].status_code == 200


def test_admins_cannot_lock_themselves_out(admin, users):
    url = f"/api/admin/people/{users['admin'].id}"
    r = admin.put(url, json={"name": "admin", "roles": ["SALESPERSON"], "is_active": True})
    assert r.json()["error"]["code"] == "OWN_ACCOUNT"
    assert admin.post(f"{url}/password").json()["error"]["code"] == "OWN_ACCOUNT"


def test_nobody_stops_being_a_salesperson_while_the_person_has_proposals(admin, sign_in, users):
    body = {"name": "sales", "roles": ["APPROVER"], "is_active": True}
    sign_in("sales").post("/api/proposals", json={"intake": INTAKE})
    r = admin.put(f"/api/admin/people/{users['sales'].id}", json=body)
    assert r.json()["error"]["code"] == "HAS_PROPOSALS"
    other = admin.put(f"/api/admin/people/{users['sales2'].id}", json=body | {"name": "sales2"})
    assert other.json()["roles"] == ["APPROVER"]
