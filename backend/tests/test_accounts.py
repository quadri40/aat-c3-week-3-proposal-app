"""Suspending someone is always possible and immediate. Turning them off waits until nothing is left open."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.config import get_settings
from app.main import app
from app.models import AuditEntry, Role
from tests.conftest import INTAKE
from tests.test_approval import act, draft, url  # noqa: F401
from tests.test_delivery import approved, resend, send, work  # noqa: F401
from tests.test_manager import ask  # noqa: F401
from tests.test_roles import give  # noqa: F401
from tests.test_transfers import code, move  # noqa: F401


def attention(manager):
    items = manager.get("/api/proposals/dashboard").json()["attention"]
    return [(i["reason"], i["proposal_id"]) for i in items]


@pytest.fixture
def sent(approved, resend):  # noqa: F811
    """The salesperson, the sent proposal, and the page its client opens."""
    sales, p = approved
    p = send(sales, p)
    token = json.loads(resend.client_emails[-1].content)["text"].split("/p/")[1].split()[0]
    return sales, p, f"/api/public/proposals/{token}"


def test_suspending_locks_out_at_once_and_leaves_client_links(sent, ask, sign_in, users, db):  # noqa: F811
    sales, p, page = sent
    r = ask("sales", "SALESPERSON", state="SUSPENDED")
    assert r.status_code == 200 and r.json()["state"] == "SUSPENDED"
    assert sales.get("/api/auth/me").status_code == 401
    login = {"email": "sales@test.example", "password": "correct horse battery"}
    assert sales.post("/api/auth/login", json=login).status_code == 401
    assert TestClient(app).get(page).status_code == 200
    entry = db.scalar(select(AuditEntry).where(AuditEntry.event == "people.changed"))
    assert entry.actor_id == users["admin"].id
    assert (entry.details["changed"], entry.details["state"]) == (["state"], "SUSPENDED")

    # Turning it back on brings back the account, but not the old session.
    assert ask("sales", "SALESPERSON").json()["state"] == "ACTIVE"
    assert sales.get("/api/auth/me").status_code == 401
    assert sign_in("sales").get(url(p)).json()["own"] is True


@pytest.mark.parametrize("settle", ["move", "revoke", "expire"])
def test_a_live_link_holds_up_turning_off(sent, ask, move, sign_in, db, settle):  # noqa: F811
    _, p, _ = sent
    refused = ask("sales", "SALESPERSON", state="OFF")
    assert code(refused) == "HAS_PROPOSALS" and "suspend" in refused.json()["error"]["message"]
    assert code(ask("sales", "ADMIN")) == "HAS_PROPOSALS"
    ask("sales", "SALESPERSON", state="SUSPENDED")
    refused = ask("sales", "SALESPERSON", state="OFF")
    assert code(refused) == "HAS_PROPOSALS" and "suspend" not in refused.json()["error"]["message"]

    manager = sign_in("manager")
    assert attention(manager) == [("owner_away", p["id"])]
    if settle == "move":
        assert move(p, "sales2").status_code == 200
    elif settle == "revoke":
        link = f"deliveries/{p['deliveries'][0]['id']}/revoke-link"
        assert act(manager, manager.get(url(p)).json(), link).status_code == 200
    else:
        db.execute(text("UPDATE deliveries SET link_expires_at = now()"))
        db.commit()
    assert attention(manager) == []
    assert ask("sales", "SALESPERSON", state="OFF").json()["state"] == "OFF"


def test_a_draft_holds_it_up_too(draft, ask, move, sign_in):  # noqa: F811
    _, p = draft()
    assert code(ask("sales", "SALESPERSON", state="OFF")) == "HAS_PROPOSALS"
    assert code(ask("sales", "ADMIN")) == "HAS_PROPOSALS"
    assert attention(sign_in("manager")) == []  # Its owner is still working.
    move(p, "sales2")
    assert ask("sales", "SALESPERSON", state="OFF").status_code == 200


def test_finished_proposals_hold_nothing_up_and_managers_keep_them(sent, ask, sign_in):  # noqa: F811
    sales, p, _ = sent
    act(sales, p, f"deliveries/{p['deliveries'][0]['id']}/revoke-link")
    assert ask("sales", "ADMIN").json()["roles"] == ["ADMIN"]
    assert sign_in("sales").get(url(p)).status_code == 404
    manager = sign_in("manager")
    assert manager.get(url(p)).status_code == 200 and attention(manager) == []


def test_the_last_manager_can_only_be_suspended(ask, give):  # noqa: F811
    assert code(ask("manager", "MANAGER", state="OFF")) == "LAST_MANAGER"
    assert code(ask("manager", "ADMIN")) == "LAST_MANAGER"
    assert ask("manager", "MANAGER", state="SUSPENDED").status_code == 200
    # Suspending first is no way around it, and a suspended manager doesn't count as another one.
    assert code(ask("manager", "MANAGER", state="OFF")) == "LAST_MANAGER"
    assert code(ask("manager", "ADMIN", state="SUSPENDED")) == "LAST_MANAGER"
    give("sales2", Role.MANAGER)
    assert ask("manager", "MANAGER", state="OFF").status_code == 200
    assert code(ask("sales2", "MANAGER", state="OFF")) == "LAST_MANAGER"


def test_two_admins_suspending_each_other_leaves_one(give, sign_in, users):  # noqa: F811
    give("sales2", Role.ADMIN)
    admins = {who: sign_in(who) for who in ("admin", "sales2")}

    def suspend(who, other):
        body = {"name": other, "roles": ["ADMIN"], "state": "SUSPENDED"}
        return admins[who].put(f"/api/admin/people/{users[other].id}", json=body).status_code

    with ThreadPoolExecutor(2) as pool:
        first, second = pool.submit(suspend, "admin", "sales2"), pool.submit(suspend, "sales2", "admin")
        codes = sorted([first.result(), second.result()])
    assert codes[0] == 200 and codes[1] in (401, 403)


def test_managers_hear_of_a_suspension_only_when_work_is_left(draft, ask, resend, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "email_allowlist", "manager@test.example")

    def told():
        work()
        sent = [json.loads(r.content) for r in resend.requests]
        resend.requests.clear()
        return [(m["to"], m["subject"], m["text"]) for m in sent]

    draft()
    ask("sales2", "SALESPERSON", state="SUSPENDED")
    assert told() == []
    ask("sales", "SALESPERSON", state="SUSPENDED")
    [(to, subject, words)] = told()
    assert to == ["manager@test.example"]
    assert subject == "A suspended account has proposals that need a new owner"
    assert "sales" in words and INTAKE["company_name"] not in words
    ask("sales", "SALESPERSON", state="SUSPENDED")  # Saving again doesn't tell them twice.
    assert told() == []


def test_a_manager_who_also_approves_sees_both_reasons(draft, ask, give, sign_in):  # noqa: F811
    sales, p = draft()
    act(sales, p, "submit")
    ask("sales", "SALESPERSON", state="SUSPENDED")
    give("manager", Role.MANAGER, Role.APPROVER)
    assert attention(sign_in("manager")) == [("owner_away", p["id"]), ("approval_waiting", p["id"])]


def test_accounts_turned_off_before_with_work_left_become_suspended(draft, users, db):  # noqa: F811
    draft()
    ids = {"a": users["sales"].id, "b": users["sales2"].id}
    db.rollback()
    config = Config("alembic.ini")
    command.downgrade(config, "0009")
    try:
        db.execute(text("UPDATE users SET is_active = false WHERE id IN (:a, :b)"), ids)
        db.commit()
    finally:
        command.upgrade(config, "head")
    rows = dict(db.execute(text("SELECT name, is_suspended FROM users WHERE NOT is_active")).all())
    assert rows == {"sales": True, "sales2": False}
