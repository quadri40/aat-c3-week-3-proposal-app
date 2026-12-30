"""Outcomes, what needs attention, the numbers, and finding a proposal."""

from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import select, text

from app.models import AuditEntry, Delivery, Proposal, Status, Submission, SubmissionState
from app.services.overview import one_working_day_after
from tests.conftest import INTAKE
from tests.test_approval import act, draft, submitted, url  # noqa: F401

TODAY = datetime.now(UTC).date()


@pytest.fixture
def make(db, users):
    """Saves a proposal in any state, without walking through every step."""

    def build(
        status, *, owner="sales", ends=None, revision_of=None, revision=1, event=None, state=None, **more
    ):
        columns = {k: more.pop(k) for k in ("outcome", "failure") if k in more}
        proposal = Proposal(
            owner_id=users[owner].id,
            status=status,
            intake=INTAKE | more,
            revision_of=revision_of,
            revision=revision,
            **columns,
        )
        db.add(proposal)
        db.flush()
        if state:
            content = db.scalar(
                text(
                    "INSERT INTO proposal_contents (id, proposal_id, number, sections, missing_information, "
                    "content_hash, source_hash, provider, model, prompt_version) VALUES "
                    "(gen_random_uuid(), :p, 1, '{\"items\": []}', '[]', '', '', '', '', '') RETURNING id"
                ),
                {"p": proposal.id},
            )
            asked = Submission(
                proposal_id=proposal.id,
                state=state,
                content_id=content,
                document_date=TODAY,
                document_hash="",
                template_version="",
                recipient_email="",
                recipient_name="",
                company_name="",
                salesperson_name="",
                submitted_by=users[owner].id,
                valid_until=ends,
            )
            db.add(asked)
            db.flush()
        if status == Status.SENT:
            now = datetime.now(UTC)
            db.add(
                Delivery(
                    proposal_id=proposal.id,
                    submission_id=asked.id,
                    number=1,
                    provider="simulated",
                    state="ACCEPTED",
                    accepted_at=now,
                    last_event=event,
                    link_expires_at=now + timedelta(days=30),
                    created_by=users[owner].id,
                )
            )
        db.commit()
        return proposal.id

    def sent(days_left=20, **more):
        ends = TODAY + timedelta(days=days_left)
        return build(Status.SENT, state=SubmissionState.APPROVED, ends=ends, **more)

    build.sent = sent
    return build


def dashboard(client):
    r = client.get("/api/proposals/dashboard")
    assert r.status_code == 200, r.text
    return r.json()


def reasons(client):
    return [item["reason"] for item in dashboard(client)["attention"]]


def record(client, proposal_id, outcome, reason=""):
    version = client.get(f"/api/proposals/{proposal_id}").json()["version"]
    body = {"version": version, "outcome": outcome, "reason": reason}
    return client.put(f"/api/proposals/{proposal_id}/outcome", json=body)


# Outcomes


def test_outcome_is_recorded_corrected_and_cleared(make, sign_in, db):
    sales, sent = sign_in("sales"), make.sent()
    assert record(sales, sent, "LOST").json()["error"]["code"] == "REASON_REQUIRED"
    lost = record(sales, sent, "LOST", "Dana chose Rival Ltd").json()
    assert lost["status"] == "SENT" and lost["outcome"]["reason"] == "Dana chose Rival Ltd"
    assert record(sales, sent, "WON").json()["outcome"]["outcome"] == "WON"
    assert record(sales, sent, None).json()["outcome"] is None
    entries = db.scalars(select(AuditEntry).where(AuditEntry.event == "outcome.recorded")).all()
    assert [e.details["outcome"] for e in entries] == ["LOST", "WON", None]
    assert "Rival" not in str([e.details for e in entries])


def test_only_the_owner_of_a_sent_proposal_records_it(make, sign_in):
    sent, open_ = make.sent(), make(Status.IN_REVIEW)
    assert record(sign_in("approver"), sent, "WON").status_code == 404
    assert record(sign_in("sales"), open_, "WON").json()["error"]["code"] == "PROPOSAL_LOCKED"
    for who in ("sales2", "admin"):
        body = {"version": 1, "outcome": "WON"}
        assert sign_in(who).put(f"/api/proposals/{sent}/outcome", json=body).status_code == 404


def test_outcome_belongs_on_the_latest_version_sent(make, sign_in):
    first = make.sent()
    second = make.sent(revision_of=first, revision=2)
    sales = sign_in("sales")
    assert "later revision" in record(sales, first, "WON").json()["error"]["message"]
    assert record(sales, second, "WON").status_code == 200


# Needs attention


def test_most_urgent_first(make, sign_in):
    make.sent(-1)
    make.sent(3)
    make(Status.APPROVED, state=SubmissionState.APPROVED, ends=TODAY)
    make(Status.APPROVED, state=SubmissionState.APPROVED, ends=TODAY - timedelta(days=1))
    make(Status.AWAITING_VERIFICATION)
    make(Status.DRAFT, failure={"code": "x"})
    make(Status.GENERATION_FAILED)
    make(Status.IN_REVIEW, state=SubmissionState.REJECTED)
    make.sent(event="bounced")
    make(Status.DELIVERY_UNCERTAIN)
    make(Status.DELIVERY_FAILED)
    # None of these need anything.
    make(Status.DRAFT), make(Status.IN_REVIEW), make(Status.PENDING_APPROVAL), make.sent(8)
    (
        make.sent(-1, outcome="WON"),
        make.sent(2, outcome="NO_DECISION"),
        make(Status.GENERATION_FAILED, owner="sales2"),
    )
    assert reasons(sign_in("sales")) == [
        "delivery_failed",
        "delivery_uncertain",
        "bounced",
        "changes_requested",
        "generation_failed",
        "notes_failed",
        "check_details",
        "ready_to_send",
        "expired_unsent",
        "expiring",
        "expired",
    ]


@pytest.mark.parametrize(
    ("days", "reason"), [(8, []), (7, ["expiring"]), (0, ["expiring"]), (-1, ["expired"])]
)
def test_expiry_boundaries(make, sign_in, days, reason):
    make.sent(days)
    assert reasons(sign_in("sales")) == reason


def test_a_replaced_version_needs_nothing(make, sign_in):
    first = make.sent(-1, event="bounced")
    make.sent(20, revision_of=first, revision=2)
    assert reasons(sign_in("sales")) == []


def test_approver_sees_the_longest_wait_first(make, sign_in, db):
    ids = [make(Status.PENDING_APPROVAL, state=SubmissionState.PENDING) for _ in range(3)]
    db.execute(
        text("UPDATE submissions SET created_at = now() - interval '9 days' WHERE proposal_id = :p"),
        {"p": ids[2]},
    )
    db.execute(
        text("UPDATE submissions SET created_at = now() - interval '1 minute' WHERE proposal_id = :p"),
        {"p": ids[1]},
    )
    db.commit()
    shown = dashboard(sign_in("approver"))
    assert [UUID(i["proposal_id"]) for i in shown["attention"]] == [ids[2], ids[1], ids[0]]
    assert [i["reason"] for i in shown["attention"]] == [
        "approval_overdue",
        "approval_waiting",
        "approval_waiting",
    ]
    assert shown["approvals"]["waiting"] == 3 and shown["sales"] is None


@pytest.mark.parametrize(
    ("start", "due"),
    [
        ("2026-12-28T10:00", "2026-12-29T10:00"),  # Monday
        ("2026-12-25T10:00", "2026-12-28T10:00"),  # Friday
        ("2026-12-26T10:00", "2026-12-29T00:00"),  # Saturday
        ("2026-12-27T23:59", "2026-12-29T00:00"),  # Sunday
    ],
)
def test_weekends_do_not_count(start, due):
    assert one_working_day_after(datetime.fromisoformat(start)) == datetime.fromisoformat(due)


# Numbers


def test_open_value_by_currency(make, sign_in):
    make.sent()
    make.sent(price_items=[{"description": "x", "amount": "1.50"}])
    make.sent(currency="GBP")
    make.sent(price_items=[])  # A range.
    make.sent(-1), make.sent(outcome="WON"), make.sent(outcome="NO_DECISION"), make.sent(owner="sales2")
    first = make.sent(currency="EUR")
    make.sent(revision_of=first, revision=2, currency="EUR")  # Counted once.
    numbers = dashboard(sign_in("sales"))["sales"]
    assert [(v["text"], v["count"]) for v in numbers["open_values"]] == [
        ("$18,501.50", 2),
        ("£18,500", 1),
        ("€18,500", 1),
    ]
    assert numbers["open_without_value"] == 1


def test_win_rate_counts_and_times(make, sign_in, db):
    (
        make.sent(outcome="WON"),
        make.sent(outcome="WON"),
        make.sent(outcome="LOST"),
        make.sent(outcome="NO_DECISION"),
    )
    replaced = make.sent(outcome="LOST")
    make.sent(revision_of=replaced, revision=2, outcome="WON")
    db.execute(text("UPDATE proposals SET created_at = now() - interval '5 hours'"))
    db.commit()
    numbers = dashboard(sign_in("sales"))["sales"]
    assert (numbers["won"], numbers["lost"]) == (3, 1)
    assert numbers["hours_to_send"] == pytest.approx(5, abs=0.1)


def test_no_numbers_without_data(sign_in):
    assert dashboard(sign_in("sales"))["sales"] == {
        "open_values": [],
        "open_without_value": 0,
        "won": 0,
        "lost": 0,
        "hours_to_send": None,
    }
    assert dashboard(sign_in("approver"))["approvals"] == {"waiting": 0, "hours_to_decide": None}


def test_admins_see_no_proposals_and_no_numbers(make, sign_in):
    make.sent(-1)
    assert dashboard(sign_in("admin")) == {"attention": [], "sales": None, "approvals": None}


# Finding


def found(client, **query):
    return [i["company_name"] for i in client.get("/api/proposals", params=query).json()["items"]]


def test_search_and_filters(make, sign_in):
    make(Status.IN_REVIEW, company_name="100% Fresh", client_name="Bo")
    make.sent(company_name="Open Ltd")
    make.sent(company_name="Quiet Ltd", outcome="NO_DECISION")
    make.sent(company_name="Won Ltd", outcome="WON")
    make.sent(company_name="Lost Ltd", outcome="LOST")
    make.sent(company_name="Private Ltd", owner="sales2")
    sales = sign_in("sales")
    assert len(found(sales)) == 5
    assert found(sales, view="active") == ["100% Fresh"]
    assert set(found(sales, view="sent")) == {"Open Ltd", "Quiet Ltd"}
    assert found(sales, view="won") == ["Won Ltd"] and found(sales, view="lost") == ["Lost Ltd"]
    assert found(sales, q=" wON ") == ["Won Ltd"] and found(sales, q="bo") == ["100% Fresh"]
    assert found(sales, q="%") == ["100% Fresh"]  # Not a wildcard.
    assert found(sales, q="private") == []
    assert sales.get("/api/proposals", params={"view": "nope"}).status_code == 422


def test_rows_show_value_end_date_and_owner(draft, sign_in):  # noqa: F811
    sales, p = draft()
    [row] = sales.get("/api/proposals").json()["items"]
    assert (row["value"], row["valid_until"], row["owner_name"]) == ("$18,500", None, "sales")
    act(sales, p, "submit")
    [row] = sales.get("/api/proposals").json()["items"]
    assert date.fromisoformat(row["valid_until"]) == TODAY + timedelta(days=30)
