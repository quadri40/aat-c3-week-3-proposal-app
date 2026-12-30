"""Managers: who gets which roles, and exactly what they and approvers may read."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app import grant as server
from app.config import get_settings
from app.models import AuditEntry, Role
from app.worker import run_once
from tests.conftest import GOOD_DRAFT, INTAKE
from tests.test_approval import act, body_of, decide, draft, submitted, url  # noqa: F401
from tests.test_delivery import resend  # noqa: F401
from tests.test_roles import COMBINATIONS, give  # noqa: F401

REQUESTS = "/api/manager/role-requests"


@pytest.fixture
def ask(sign_in, users):
    """The admin ticks these roles for someone."""

    def make(who, *roles, active=True, admin="admin"):
        body = {"name": who, "roles": roles, "is_active": active}
        return sign_in(admin).put(f"/api/admin/people/{users[who].id}", json=body)

    return make


def answer(manager, decision="confirm", reason=""):
    [request] = manager.get(REQUESTS).json()
    return manager.post(f"{REQUESTS}/{request['id']}/decision", json={"decision": decision, "reason": reason})


def events(db):
    return [e.event for e in db.scalars(select(AuditEntry).order_by(AuditEntry.id)) if e.event[:4] == "role"]


# Granting roles


@pytest.mark.parametrize("role", ["APPROVER", "MANAGER"])
def test_an_admin_asks_and_a_manager_confirms(ask, sign_in, db, role):
    sales = sign_in("sales")
    seen = ask("sales", "SALESPERSON", role).json()
    assert seen["roles"] == ["SALESPERSON"]
    assert [(r["role"], r["state"]) for r in seen["requests"]] == [(role, "PENDING")]
    assert sales.get("/api/auth/me").json()["roles"] == ["SALESPERSON"]

    manager = sign_in("manager")
    [request] = manager.get(REQUESTS).json()
    assert (request["person_name"], request["requested_by"]) == ("sales", "admin")
    assert answer(manager).json() == []
    assert sales.get("/api/auth/me").status_code == 401  # Signs in again, with the new role.
    assert sign_in("sales").get("/api/auth/me").json()["roles"] == ["SALESPERSON", role]
    assert events(db) == ["role.requested", "role.confirmed"]


def test_a_new_account_waits_for_its_controlled_roles(sign_in):
    admin = sign_in("admin")
    body = {"email": "new@test.example", "name": "New", "roles": ["APPROVER"]}
    person = admin.post("/api/admin/people", json=body).json()["person"]
    assert person["roles"] == [] and person["requests"][0]["role"] == "APPROVER"
    answer(sign_in("manager"))
    [now] = [p for p in admin.get("/api/admin/people").json() if p["id"] == person["id"]]
    assert now["roles"] == ["APPROVER"] and now["requests"] == []


def test_nobody_is_both_people(ask, give, sign_in):  # noqa: F811
    give("admin", Role.ADMIN, Role.MANAGER)
    ask("sales", "SALESPERSON", "APPROVER")
    both = sign_in("admin")
    assert both.get(REQUESTS).json()[0]["can_decide"] is False
    assert answer(both).json()["error"]["code"] == "OWN_REQUEST"
    answer(sign_in("manager"))

    give("sales2", Role.SALESPERSON, Role.MANAGER)
    ask("sales2", "SALESPERSON", "MANAGER", "APPROVER")
    own = sign_in("sales2")
    assert own.get(REQUESTS).json()[0]["can_decide"] is False
    assert answer(own).json()["error"]["code"] == "OWN_REQUEST"


def test_the_database_insists_on_two_people(db, users):
    row = "INSERT INTO role_requests (id, user_id, role, state, requested_by, decided_by, expires_at) "
    for decided_by in ("admin", "sales"):
        with pytest.raises(IntegrityError):
            db.execute(
                text(row + "VALUES (gen_random_uuid(), :u, 'APPROVER', 'CONFIRMED', :a, :d, now())"),
                {"u": users["sales"].id, "a": users["admin"].id, "d": users[decided_by].id},
            )
        db.rollback()


def test_asking_needs_a_manager_who_can_answer(ask, give, db):  # noqa: F811
    give("manager", Role.SALESPERSON)
    r = ask("sales", "SALESPERSON", "APPROVER")
    assert r.status_code == 409 and r.json()["error"]["code"] == "NO_MANAGER"
    give("admin", Role.ADMIN, Role.MANAGER)
    assert ask("sales", "SALESPERSON", "APPROVER").json()["error"]["code"] == "NO_MANAGER"
    assert events(db) == []


def test_declining_needs_a_reason_and_the_admin_sees_it(ask, sign_in):
    ask("sales", "SALESPERSON", "APPROVER")
    manager = sign_in("manager")
    assert answer(manager, "decline", " ").json()["error"]["code"] == "REASON_REQUIRED"
    assert answer(manager, "decline", "Not trained yet").status_code == 200
    [seen] = [p for p in sign_in("admin").get("/api/admin/people").json() if p["name"] == "sales"]
    [request] = seen["requests"]
    assert (request["state"], request["decided_by"], request["reason"]) == (
        "DECLINED",
        "manager",
        "Not trained yet",
    )
    assert seen["roles"] == ["SALESPERSON"]
    again = ask("sales", "SALESPERSON", "APPROVER").json()["requests"]
    assert [r["state"] for r in again] == ["PENDING"]


def test_requests_run_out_after_a_week(ask, sign_in, db):
    ask("sales", "SALESPERSON", "APPROVER")
    ends = db.scalar(text("SELECT expires_at FROM role_requests"))
    assert timedelta(days=6, hours=23) < ends - datetime.now(UTC) <= timedelta(days=7)
    manager = sign_in("manager")
    [request] = manager.get(REQUESTS).json()
    db.execute(text("UPDATE role_requests SET expires_at = now()"))
    db.commit()
    assert manager.get(REQUESTS).json() == []
    late = manager.post(f"{REQUESTS}/{request['id']}/decision", json={"decision": "confirm"})
    assert late.json()["error"]["code"] == "REQUEST_CLOSED"
    assert ask("sales", "SALESPERSON", "APPROVER").json()["requests"][0]["state"] == "PENDING"


def test_unticking_or_turning_off_takes_the_request_back(ask, sign_in, db):
    ask("sales", "SALESPERSON", "APPROVER")
    ask("sales", "SALESPERSON", "APPROVER")  # Saving again doesn't ask twice.
    assert ask("sales", "SALESPERSON").json()["requests"] == []
    ask("sales", "SALESPERSON", "MANAGER")
    assert ask("sales", "SALESPERSON", "MANAGER", active=False).json()["requests"] == []
    assert sign_in("manager").get(REQUESTS).json() == []
    assert events(db) == ["role.requested", "role.request_cancelled"] * 2


def test_an_admin_alone_takes_a_role_away_at_once(ask, sign_in):
    approver = sign_in("approver")
    assert ask("approver", "SALESPERSON").json()["roles"] == ["SALESPERSON"]
    assert approver.get("/api/auth/me").status_code == 401
    # Getting it back takes two people again.
    assert ask("approver", "SALESPERSON", "APPROVER").json()["roles"] == ["SALESPERSON"]


def test_people_are_told_about_roles(ask, sign_in, resend, monkeypatch):  # noqa: F811
    listed = ", ".join(f"{who}@test.example" for who in ("admin", "manager", "sales", "approver"))
    monkeypatch.setattr(get_settings(), "email_allowlist", listed)

    def told():
        while run_once():
            pass
        sent = [json.loads(r.content) for r in resend.requests]
        resend.requests.clear()
        return [(m["to"], m["subject"]) for m in sent]

    ask("sales", "SALESPERSON", "APPROVER")
    assert told() == [(["manager@test.example"], "A role is waiting for a manager to confirm")]
    answer(sign_in("manager"))
    assert told() == [(["admin@test.example"], "A role you asked for was confirmed")]
    ask("sales", "SALESPERSON")
    assert told() == [(["manager@test.example"], "Someone no longer has a role")]


# The server command


def test_the_first_manager_comes_from_the_server(ask, give, db, users, sign_in):  # noqa: F811
    give("manager", Role.SALESPERSON)
    ask("sales", "SALESPERSON", active=False)
    db.rollback()
    person = server.grant(db, " Sales@test.example", Role.MANAGER, "Ola", "First manager")
    assert person.roles == ["SALESPERSON", "MANAGER"] and person.is_active
    entry = db.scalar(select(AuditEntry).where(AuditEntry.event == "role.granted_on_server"))
    assert entry.details == {
        "user_id": str(users["sales"].id),
        "role": "MANAGER",
        "by": "Ola",
        "reason": "First manager",
    }
    assert sign_in("sales").get(REQUESTS).status_code == 200
    assert server.grant(db, "nobody@test.example", Role.ADMIN, "Ola", "x") is None


def test_the_server_command_settles_a_waiting_request(ask, db, sign_in):
    ask("sales", "SALESPERSON", "APPROVER")
    db.rollback()
    server.grant(db, "sales@test.example", Role.APPROVER, "Ola", "Nobody to confirm")
    assert sign_in("manager").get(REQUESTS).json() == []


def test_the_server_command_needs_a_name_and_a_reason(monkeypatch):
    for words in (["--by", "Ola"], ["--by", " ", "--reason", "x"], ["--reason", "x"]):
        monkeypatch.setattr("sys.argv", ["grant", "sales@test.example", "manager", *words])
        with pytest.raises(SystemExit) as stopped:
            server.main()
        assert stopped.value.code == 2


# Reading

SECRET_SCOPE = "Reworked in private."
SECRET_NAME = "Renamed In Private Ltd"


@pytest.fixture
def stages(draft, sign_in, provider):  # noqa: F811
    """One proposal at each stage, decided on by `approver` where that matters."""
    sales, never = draft()
    approver = sign_in("approver")

    def made():
        while run_once():  # Notices about the one before would run ahead of the next draft.
            pass
        provider(GOOD_DRAFT)
        return submitted(draft)[1]

    waiting = made()
    rejected = made()
    decide(approver, rejected, "reject", "Fix the scope")
    p = sales.get(url(rejected)).json()
    p = sales.put(
        url(p, "sections/project_scope"), json={"version": p["version"], "body": SECRET_SCOPE}
    ).json()
    renamed = p["intake"] | {"company_name": SECRET_NAME}
    sales.put(url(p, "intake"), json={"version": p["version"], "intake": renamed})
    return {"draft": never, "waiting": waiting, "rejected": rejected}


def test_what_each_combination_reads_at_each_stage(stages, give, sign_in):  # noqa: F811
    # `approver` made the decision, so every combination is tried on that account.
    person = sign_in("approver")
    for roles in COMBINATIONS:
        give("approver", *roles)
        approves, manages = Role.APPROVER in roles, Role.MANAGER in roles
        expected = {
            "draft": "outline" if manages else None,
            "waiting": "all" if approves or manages else None,
            "rejected": "outline" if approves or manages else None,
        }
        listed = {i["id"]: i["outline"] for i in person.get("/api/proposals").json()["items"]}
        assert listed == {stages[n]["id"]: k == "outline" for n, k in expected.items() if k}, roles

        for name, p in stages.items():
            at, whole = (roles, name), expected[name] == "all"
            r = person.get(url(p))
            got = None if r.status_code == 404 else "outline" if r.json()["outline"] else "all"
            assert got == expected[name], at
            assert (person.get(url(p, "history")).status_code == 200) is (manages or whole), at
            assert (person.get(url(p, "accesses")).status_code == 200) is whole, at
            assert person.get(url(p, "call-notes")).status_code in (403, 404), at
            assert person.get(url(p, "files")).status_code in (403, 404), at
            if name != "draft":
                version = person.get(url(p, f"submissions/{p['submission']['id']}"))
                assert (version.status_code == 200) is (approves or manages), at


def test_an_outline_holds_nothing_of_the_draft(stages, sign_in):
    manager = sign_in("manager")
    seen = manager.get(url(stages["draft"])).json()
    assert seen == {
        "outline": True,
        "id": stages["draft"]["id"],
        "status": "IN_REVIEW",
        "version": seen["version"],
        "company_name": INTAKE["company_name"],
        "client_name": INTAKE["client_name"],
        "owner_name": "sales",
        "revision": 1,
        "updated_at": seen["updated_at"],
        "submission": None,
    }
    [row] = [i for i in manager.get("/api/proposals").json()["items"] if i["id"] == stages["draft"]["id"]]
    assert (row["value"], row["valid_until"]) == (None, None)


def test_a_rejected_proposal_shows_the_decided_version_only(stages, sign_in):
    p = stages["rejected"]
    for who, company in (("approver", INTAKE["company_name"]), ("manager", SECRET_NAME)):
        person = sign_in(who)
        seen = person.get(url(p))
        assert SECRET_SCOPE not in seen.text
        assert seen.json()["company_name"] == company
        assert seen.json()["submission"]["comment"] == "Fix the scope"
        version = person.get(url(p, f"submissions/{p['submission']['id']}"))
        assert body_of(p, "project_scope") in [s["body"] for s in version.json()["sections"]]
        assert SECRET_SCOPE not in version.text and version.json()["company_name"] == INTAKE["company_name"]
        assert person.get(url(p, f"submissions/{p['submission']['id']}/pdf")).status_code == 200
    # Neither the new name nor what happens to the draft reaches the approver, not even by searching.
    approver = sign_in("approver")
    assert SECRET_NAME not in approver.get("/api/proposals").text
    assert approver.get("/api/proposals", params={"q": "Private Ltd"}).json()["items"] == []
    found = approver.get("/api/proposals", params={"q": "acme"}).json()["items"]
    assert p["id"] in {i["id"] for i in found}
    assert len(sign_in("manager").get("/api/proposals", params={"q": "Private Ltd"}).json()["items"]) == 1


def test_another_approver_does_not_see_what_they_did_not_decide(stages, give, sign_in):  # noqa: F811
    give("sales2", Role.APPROVER)
    other, p = sign_in("sales2"), stages["rejected"]
    assert other.get(url(p)).status_code == 404
    assert other.get(url(p, f"submissions/{p['submission']['id']}")).status_code == 404
    assert [i["id"] for i in other.get("/api/proposals").json()["items"]] == [stages["waiting"]["id"]]


def test_a_later_version_that_was_taken_back_stays_private(stages, sign_in):
    sales, p = sign_in("sales"), stages["rejected"]
    now = sales.get(url(p)).json()
    body = {"version": now["version"], "body": f"{SECRET_SCOPE}\n\n**Not included**\n\n- The ERP"}
    now = sales.put(url(p, "sections/project_scope"), json=body).json()
    checked = {"version": now["version"], "checked": True}
    now = sales.put(url(p, "sections/project_scope/check"), json=checked).json()
    second = sales.post(url(p, "submit"), json={"version": now["version"], "confirm_outdated": True}).json()
    assert second["status"] == "PENDING_APPROVAL"
    act(sales, second, "withdraw")
    for who in ("approver", "manager"):
        person = sign_in(who)
        assert person.get(url(p)).json()["submission"]["id"] == p["submission"]["id"]
        assert person.get(url(p, f"submissions/{second['submission']['id']}")).status_code == 404


def test_an_approval_that_editing_cancelled_is_still_shown(draft, sign_in):  # noqa: F811
    sales, p = submitted(draft)
    approver = sign_in("approver")
    decide(approver, p, "approve")
    now = sales.get(url(p)).json()
    sales.put(url(p, "sections/project_scope"), json={"version": now["version"], "body": SECRET_SCOPE})
    seen = approver.get(url(p))
    assert seen.json()["submission"]["state"] == "CANCELLED" and SECRET_SCOPE not in seen.text


def test_a_manager_changes_and_decides_nothing(stages, sign_in):
    manager = sign_in("manager")
    p = stages["waiting"]
    assert manager.get(url(p)).json()["actions"] == []
    assert decide(manager, p, "approve").status_code == 403
    for name in stages:
        for action in ("generate", "submit", "withdraw", "send", "revise"):
            assert act(manager, stages[name], action).status_code == 404
    assert manager.post("/api/proposals", json={"intake": INTAKE}).status_code == 403
    assert manager.get("/api/admin/people").status_code == 403


def test_deciding_answers_with_the_outline(draft, sign_in):  # noqa: F811
    _, p = submitted(draft)
    after = decide(sign_in("approver"), p, "reject", "Fix the scope").json()
    assert after["outline"] is True and after["submission"]["state"] == "REJECTED"
