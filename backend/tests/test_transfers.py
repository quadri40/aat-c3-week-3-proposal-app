"""Moving a proposal to another salesperson, and who may still approve it afterwards."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.config import get_settings
from app.main import app
from app.models import AuditEntry, Role
from tests.conftest import INTAKE
from tests.test_approval import act, check_all, decide, draft, submitted, url  # noqa: F401
from tests.test_delivery import approved, resend, send, work  # noqa: F401
from tests.test_roles import give  # noqa: F401


@pytest.fixture
def move(sign_in, users):
    def make(p, to, by="manager", version=None):
        manager = sign_in(by)
        version = version or manager.get(url(p)).json().get("version", 1)
        body = {"version": version, "to": str(users[to].id)}
        return manager.post(f"/api/manager/proposals/{p['id']}/transfer", json=body)

    return make


def code(r):
    return r.json()["error"]["code"]


def test_a_draft_moves_with_its_notes_and_files(draft, move, sign_in, users, db):  # noqa: F811
    sales, p = draft()
    db.execute(text("UPDATE proposals SET call_notes = 'They want it by May.'"))
    db.commit()
    sales.post(url(p, "files"), content=b"Their brief", headers={"X-File-Name": "brief.txt"})
    seen = move(p, "sales2")
    assert seen.status_code == 200, seen.text
    assert seen.json()["outline"] is True and seen.json()["owner_name"] == "sales2"

    new = sign_in("sales2")
    now = new.get(url(p)).json()
    assert now["own"] is True and "edit_details" in now["actions"]
    assert new.get(url(p, "call-notes")).json()["notes"] == "They want it by May."
    assert [f["name"] for f in new.get(url(p, "files")).json()["items"]] == ["brief.txt"]
    assert sales.get(url(p)).status_code == 404
    assert sales.get(url(p, "call-notes")).status_code == 404
    assert sales.get("/api/proposals").json()["items"] == []

    entry = db.scalar(select(AuditEntry).where(AuditEntry.event == "proposal.transferred"))
    assert entry.actor_id == users["manager"].id
    assert entry.details == {"from": str(users["sales"].id), "to": str(users["sales2"].id)}
    top = new.get(url(p, "history")).json()[0]
    assert (top["moved_from"], top["moved_to"], top["actor_name"]) == ("sales", "sales2", "manager")


def test_only_managers_move_and_only_to_an_active_salesperson(draft, move, give, sign_in, users, db):  # noqa: F811
    _, p = draft()
    for who in ("sales", "sales2", "approver", "admin"):
        assert move(p, "sales2", by=who).status_code == 403
        assert sign_in(who).get(f"/api/manager/proposals/{p['id']}/new-owners").status_code == 403
    assert code(move(p, "approver")) == "NOT_A_SALESPERSON"
    assert code(move(p, "sales")) == "SAME_OWNER"
    assert code(move(p, "sales2", version=999)) == "STALE_VERSION"
    offered = sign_in("manager").get(f"/api/manager/proposals/{p['id']}/new-owners").json()
    assert [who["name"] for who in offered] == ["sales2"]
    db.execute(text("UPDATE users SET is_active = false WHERE id = :i"), {"i": users["sales2"].id})
    db.commit()
    assert code(move(p, "sales2")) == "NOT_A_SALESPERSON"
    assert sign_in("manager").get(f"/api/manager/proposals/{p['id']}/new-owners").json() == []
    assert db.scalar(text("SELECT count(*) FROM proposal_transfers")) == 0


def test_an_old_page_cannot_save_over_a_move(draft, move, sign_in):  # noqa: F811
    _, p = draft()
    move(p, "sales2")
    move(p, "sales")
    stale = sign_in("sales").put(url(p, "intake"), json={"version": p["version"], "intake": INTAKE})
    assert code(stale) == "STALE_VERSION"


def test_a_waiting_request_stays_open_and_keeps_its_submitter(draft, move, sign_in):  # noqa: F811
    _, p = submitted(draft)
    after = move(p, "sales2").json()
    assert after["status"] == "PENDING_APPROVAL" and after["owner_name"] == "sales2"
    assert after["submission"]["id"] == p["submission"]["id"]
    assert after["submission"]["submitted_by"] == "sales"
    done = decide(sign_in("approver"), after, "approve").json()
    assert done["status"] == "APPROVED"
    assert "send" in sign_in("sales2").get(url(p)).json()["actions"]


def test_past_owners_never_approve_it(draft, move, give, sign_in):  # noqa: F811
    # sales owned a draft, sales2 owned and submitted it, and it ends up with someone else.
    _, p = draft()
    move(p, "sales2")
    second = sign_in("sales2")
    assert act(second, second.get(url(p)).json(), "submit").status_code == 200
    give("admin", Role.SALESPERSON)
    now = move(p, "admin").json()
    for who in ("sales", "sales2", "admin"):
        give(who, Role.SALESPERSON, Role.APPROVER)
        person = sign_in(who)
        assert "decide" not in person.get(url(p)).json()["actions"]
        assert person.get("/api/proposals/dashboard").json()["approvals"]["waiting"] == 0
        assert code(decide(person, now, "approve")) == "SELF_APPROVAL"
        assert code(decide(person, now, "reject", "No")) == "SELF_APPROVAL"
    assert decide(sign_in("approver"), now, "approve").status_code == 200


def test_all_revisions_move_and_a_part_in_one_counts_for_all(
    approved,  # noqa: F811
    move,
    give,  # noqa: F811
    sign_in,
    db,
):
    sales, p = approved
    first = send(sales, p)
    second = act(sales, first, "revise").json()
    assert second["revision"] == 2
    # Moving the later one takes the first with it.
    assert move(second, "sales2").status_code == 200
    new = sign_in("sales2")
    for each in (first, second):
        assert new.get(url(each)).json()["own"] is True
        assert sales.get(url(each)).status_code == 404
        assert new.get(url(each, "history")).json()[0]["event"] == "proposal.transferred"
    assert db.scalar(text("SELECT count(*) FROM proposal_transfers")) == 1

    # The past owner never touched the text of this revision since, but it is still the same offer.
    now = act(new, check_all(new, new.get(url(second)).json()), "submit", confirm_outdated=True).json()
    assert now["status"] == "PENDING_APPROVAL"
    give("sales", Role.APPROVER)
    assert code(decide(sign_in("sales"), now, "approve")) == "SELF_APPROVAL"
    # And a revision made after the move belongs to the new owner.
    decide(sign_in("approver"), now, "approve")
    sent = send(new, new.get(url(second)).json())
    third = act(new, sent, "revise").json()
    assert third["revision"] == 3 and third["own"] is True


def test_a_manager_may_take_one_over(draft, move, give, sign_in):  # noqa: F811
    give("manager", Role.SALESPERSON, Role.MANAGER)
    _, p = draft()
    mine = move(p, "manager").json()
    assert mine["outline"] is False and mine["own"] is True
    assert sign_in("manager").get(url(p, "history")).json()[0]["event"] == "proposal.transferred"
    # And give it away again, after which it is only an outline.
    assert move(p, "sales2").json()["outline"] is True


def test_client_links_keep_working_and_a_manager_can_turn_them_off(
    approved,  # noqa: F811
    move,
    sign_in,
    resend,  # noqa: F811
):
    sales, p = approved
    client = TestClient(app)
    sent = send(sales, p)
    email = json.loads(resend.client_emails[-1].content)
    token = email["text"].split("/p/")[1].split()[0]
    page = f"/api/public/proposals/{token}"
    before = client.get(page).json()
    after = move(p, "sales2").json()
    assert client.get(page).json() == before

    manager = sign_in("manager")
    assert after["actions"] == ["revoke_link"]
    link = f"deliveries/{sent['deliveries'][0]['id']}/revoke-link"
    for who in ("sales", "approver", "admin"):
        assert act(sign_in(who), after, link).status_code == 404
    done = act(manager, after, link)
    assert done.status_code == 200 and done.json()["deliveries"][0]["link_active"] is False
    assert client.get(page).status_code == 404
    top = manager.get(url(p, "history")).json()[0]
    assert (top["event"], top["actor_name"]) == ("link.revoked", "manager")


def test_with_no_eligible_approver_it_is_submitted_with_a_warning(draft, move, give, sign_in):  # noqa: F811
    give("approver", Role.SALESPERSON, Role.APPROVER)
    owner, p = draft()
    assert owner.get(url(p)).json()["no_approver"] is False
    assert move(p, "approver").status_code == 200
    owner = sign_in("approver")
    now = owner.get(url(p)).json()
    assert now["no_approver"] is True
    now = act(owner, now, "submit").json()
    assert now["status"] == "PENDING_APPROVAL" and now["no_approver"] is True

    manager = sign_in("manager")
    [item] = manager.get("/api/proposals/dashboard").json()["attention"]
    assert (item["reason"], item["proposal_id"]) == ("no_approver", p["id"])
    assert manager.get(url(p)).json()["no_approver"] is True
    give("sales2", Role.APPROVER)
    assert manager.get("/api/proposals/dashboard").json()["attention"] == []
    assert owner.get(url(p)).json()["no_approver"] is False
    assert decide(sign_in("sales2"), now, "approve").status_code == 200


def test_who_is_emailed(draft, move, give, sign_in, resend, monkeypatch):  # noqa: F811
    names = ("sales", "sales2", "approver", "manager", "admin")
    monkeypatch.setattr(
        get_settings(),
        "email_allowlist",
        ", ".join([INTAKE["client_email"], *(f"{n}@test.example" for n in names)]),
    )

    def told():
        work()
        sent = [json.loads(r.content) for r in resend.requests]
        resend.requests.clear()
        assert not any(INTAKE["company_name"] in m["text"] for m in sent)
        return sorted((m["to"][0].split("@")[0], m["subject"]) for m in sent)

    stuck = "A proposal is waiting, and nobody can approve it"
    given, taken = (
        "A manager moved a proposal to you",
        "A manager moved one of your proposals to someone else",
    )

    _, p = submitted(draft)
    assert told() == [("approver", "A proposal is waiting for approval")]
    assert move(p, "sales2").status_code == 200
    assert told() == [("sales", taken), ("sales2", given)]
    # Moving it to the only approver leaves nobody to decide.
    give("approver", Role.SALESPERSON, Role.APPROVER)
    assert move(p, "approver").status_code == 200
    assert told() == [("approver", given), ("manager", stuck), ("sales2", taken)]
    # A past owner who approves isn't asked to.
    give("sales", Role.APPROVER)
    owner = sign_in("approver")
    act(owner, owner.get(url(p)).json(), "withdraw")
    act(owner, owner.get(url(p)).json(), "submit")
    assert told() == [("manager", stuck)]


def test_moving_and_revising_at_once_leaves_one_owner(approved, move, sign_in, users, db):  # noqa: F811
    """They lock the same rows, so this also shows they don't block each other for good."""
    sales, p = approved
    sent = send(sales, p)
    second = act(sales, sent, "revise").json()
    # The first is still SENT, so revising it again and moving the second touch the same two rows.
    manager = sign_in("manager")
    body = {"version": manager.get(url(second)).json()["version"], "to": str(users["sales2"].id)}
    with ThreadPoolExecutor(2) as pool:
        moved = pool.submit(manager.post, f"/api/manager/proposals/{second['id']}/transfer", json=body)
        revised = pool.submit(act, sales, sent, "revise")
        assert moved.result().status_code == 200
        assert revised.result().status_code in (201, 404, 409)
    db.rollback()
    assert db.execute(text("SELECT DISTINCT owner_id FROM proposals")).all() == [(users["sales2"].id,)]


def test_a_link_can_be_turned_off_after_a_later_attempt_failed(approved, sign_in, db):  # noqa: F811
    sales, p = approved
    send(sales, p)
    db.execute(text("UPDATE proposals SET status = 'DELIVERY_FAILED'"))
    db.commit()
    for who in ("sales", "manager"):
        assert "revoke_link" in sign_in(who).get(url(p)).json()["actions"]
