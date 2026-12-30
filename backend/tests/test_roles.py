"""One person can hold several roles. Seeing a proposal through one role must never count as owning it."""

from itertools import combinations

import pytest
from sqlalchemy import select, text

from app.models import AuditEntry, Role, User
from tests.conftest import INTAKE
from tests.test_approval import act, check, decide, draft, submitted, url  # noqa: F401


@pytest.fixture
def give(db, users):
    def make(who, *roles):
        user = db.get(User, users[who].id)
        user.roles = roles
        db.commit()

    return make


@pytest.fixture
def both(give, sign_in):
    """Someone who sells and approves."""
    give("sales2", Role.SALESPERSON, Role.APPROVER)
    return sign_in("sales2")


def test_an_approver_who_also_sells_can_only_read_and_decide_on_others(draft, both, db):  # noqa: F811
    _, p = submitted(draft)
    seen = both.get(url(p)).json()
    assert seen["actions"] == ["decide"] and seen["own"] is False and seen["extraction"] is None
    before = db.execute(text("SELECT version, status, owner_id FROM proposals")).one()

    version = {"version": p["version"]}
    refused = [
        both.put(url(p, "intake"), json=version | {"intake": INTAKE}),
        both.put(url(p, "sections/project_scope"), json=version | {"body": "Mine now"}),
        check(both, p, "project_scope"),
        both.put(url(p, "outcome"), json=version | {"outcome": "WON", "reason": ""}),
        *(act(both, p, action) for action in ("generate", "submit", "withdraw", "send", "revise")),
        act(both, p, "extract", notes="Some notes from the call, long enough."),
        act(both, p, "sections/project_scope/rewrite", request="Shorter"),
        act(both, p, "resolve-delivery", outcome="sent"),
        act(both, p, f"deliveries/{p['id']}/revoke-link"),
        both.get(url(p, "files")),
        both.post(url(p, "files"), content=b"text", headers={"X-File-Name": "a.txt"}),
        both.delete(url(p, f"files/{p['id']}")),
    ]
    assert [(r.request.url.path, r.text) for r in refused if r.status_code != 404] == []
    assert both.get(url(p, "call-notes")).status_code == 403
    db.rollback()
    assert db.execute(text("SELECT version, status, owner_id FROM proposals")).one() == before

    assert decide(both, p, "approve").json()["status"] == "APPROVED"


def test_others_drafts_stay_private_from_someone_who_sells_and_approves(draft, both):  # noqa: F811
    _, p = draft()
    assert both.get(url(p)).status_code == 404
    assert both.get("/api/proposals").json()["items"] == []


def test_nobody_decides_on_their_own_whatever_their_roles(draft, give, db):  # noqa: F811
    give("sales", *Role)
    sales, p = submitted(draft)
    assert p["own"] is True and p["actions"] == ["withdraw"]
    assert decide(sales, p, "approve").json()["error"]["code"] == "SELF_APPROVAL"
    assert sales.get("/api/proposals/dashboard").json()["approvals"]["waiting"] == 0


def test_home_page_has_a_part_for_each_role_and_counts_only_own_sales(draft, both):  # noqa: F811
    _, theirs = submitted(draft)
    mine = both.post("/api/proposals", json={"intake": INTAKE}).json()
    assert {i["id"] for i in both.get("/api/proposals").json()["items"]} == {theirs["id"], mine["id"]}
    seen = both.get("/api/proposals/dashboard").json()
    assert [(i["proposal_id"], i["reason"]) for i in seen["attention"]] == [
        (theirs["id"], "approval_waiting")
    ]
    assert seen["approvals"]["waiting"] == 1
    assert seen["sales"]["open_values"] == [] and seen["sales"]["hours_to_send"] is None


COMBINATIONS = [c for size in range(1, len(Role) + 1) for c in combinations(Role, size)]


@pytest.mark.parametrize("roles", COMBINATIONS, ids="+".join)
def test_each_combination_can_do_exactly_what_its_roles_can(draft, give, sign_in, roles):  # noqa: F811
    _, p = submitted(draft)
    give("sales2", *roles)
    person = sign_in("sales2")
    assert person.get("/api/auth/me").json()["roles"] == list(roles)
    sells, approves, manages, runs = (role in roles for role in Role)
    assert (person.get("/api/admin/people").status_code == 200) is runs
    assert (person.get("/api/library").status_code == 200) is runs
    assert (person.get("/api/manager/role-requests").status_code == 200) is manages
    assert (person.get(url(p)).status_code == 200) is (approves or manages)
    assert (person.get(url(p, "history")).status_code == 200) is (approves or manages)
    assert (person.post("/api/proposals", json={"intake": INTAKE}).status_code == 201) is sells
    assert (decide(person, p, "approve").status_code == 200) is approves


def test_someone_with_proposals_can_gain_roles_but_not_stop_selling(sign_in, users, db):
    sign_in("sales").post("/api/proposals", json={"intake": INTAKE})
    admin, path = sign_in("admin"), f"/api/admin/people/{users['sales'].id}"
    body = {"name": "sales", "state": "ACTIVE"}
    more = admin.put(path, json=body | {"roles": ["ADMIN", "SALESPERSON"]})
    assert more.json()["roles"] == ["SALESPERSON", "ADMIN"]
    entry = db.scalar(select(AuditEntry).where(AuditEntry.event == "people.changed"))
    assert entry.details["changed"] == ["roles"]
    assert entry.details["roles"] == ["SALESPERSON", "ADMIN"]
    fewer = admin.put(path, json=body | {"roles": ["ADMIN"]})
    assert fewer.json()["error"]["code"] == "HAS_PROPOSALS"


def test_saving_the_same_roles_in_another_order_signs_nobody_out(give, sign_in, users):
    give("sales", Role.SALESPERSON, Role.APPROVER)
    sales = sign_in("sales")
    body = {"name": "sales", "state": "ACTIVE", "roles": ["APPROVER", "SALESPERSON"]}
    assert sign_in("admin").put(f"/api/admin/people/{users['sales'].id}", json=body).status_code == 200
    assert sales.get("/api/auth/me").status_code == 200
