"""Confirming what the AI suggested, optional parts, the old layout, and offers that run out."""

import json

import pytest
from sqlalchemy import select, text

from app import content
from app.models import AuditEntry, ProposalContent
from app.schemas import fingerprint
from app.worker import run_once
from tests.conftest import GOOD_DRAFT, INTAKE
from tests.test_approval import act, body_of, check, check_all, decide, draft, submitted, url  # noqa: F401


def edit(client, p, key, body):
    return client.put(url(p, f"sections/{key}"), json={"version": p["version"], "body": body})


def test_every_suggestion_must_be_checked(draft, sign_in):  # noqa: F811
    sales, p = draft(checked=False)
    assert len(p["blockers"]) == 3 and p["checks"] == {}
    assert act(sales, p, "submit").status_code == 422
    p = check_all(sales, p)
    assert p["blockers"] == [] and p["checks"]["project_scope"]["name"] == "sales"
    p = act(sales, p, "submit").json()
    assert sign_in("approver").get(url(p)).json()["checks"].keys() == set(content.CONFIRMED)


def test_a_check_only_covers_the_text_it_was_given_for(draft, provider):  # noqa: F811
    sales, p = draft()
    before = body_of(p, "client_needs")
    p = edit(sales, p, "client_needs", "Just your time.").json()
    assert "client_needs" not in p["checks"] and "project_scope" in p["checks"]
    assert p["blockers"] == ["What we need from you needs your check."]
    # Back to the very words that were checked.
    assert "client_needs" in edit(sales, p, "client_needs", before).json()["checks"]

    provider({"body": "Start small."})
    p = sales.get(url(p)).json()
    act(sales, p, "sections/recommended_approach/rewrite", request="Shorter")
    run_once()
    assert "recommended_approach" not in sales.get(url(p)).json()["checks"]


def test_a_check_can_be_taken_back_and_is_logged_without_the_text(draft, db):  # noqa: F811
    sales, p = draft()
    p = check(sales, p, "project_scope", False).json()
    assert "project_scope" not in p["checks"]
    events = db.scalars(select(AuditEntry).where(AuditEntry.event.like("content.section_%checked"))).all()
    assert [e.event for e in events][-1] == "content.section_unchecked" and len(events) == 4
    assert "ERP" not in str([e.details for e in events])


def test_only_the_owner_checks_and_only_what_was_suggested(draft, sign_in):  # noqa: F811
    sales, p = draft(checked=False)
    for who in ("sales2", "approver", "admin"):
        assert check(sign_in(who), p, "project_scope").status_code == 404
    assert check(sales, p, "pricing").status_code == 422
    stale = p | {"version": p["version"] - 1}
    assert check(sales, stale, "project_scope").json()["error"]["code"] == "STALE_VERSION"


@pytest.mark.parametrize(
    ("key", "body", "problem"),
    [
        ("project_scope", "Everything.", "not included"),
        ("deliverables", "- A build", "done when"),
    ],
)
def test_exclusions_and_finish_lines_cannot_be_dropped(draft, key, body, problem):  # noqa: F811
    sales, p = draft()
    p = edit(sales, p, key, body).json()
    assert any(problem in blocker for blocker in p["blockers"])


def test_success_measures_can_be_left_out(draft):  # noqa: F811
    sales, p = draft()
    assert edit(sales, p, "introduction", " ").json()["error"]["code"] == "SECTION_EMPTY"
    p = edit(sales, p, "success_measures", "").json()
    assert p["blockers"] == []
    p = act(sales, p, "submit").json()
    shown = sales.get(url(p, f"submissions/{p['submission']['id']}")).json()
    assert "success_measures" not in [s["key"] for s in shown["sections"]]


def make_old(db):
    """A draft as it was saved before this layout existed."""
    db.execute(
        text(
            "UPDATE proposals SET intake = intake - array['milestones','price_items','payments','currency',"
            "'support_items','valid_days'] || '{\"estimated_pricing\": \"$9,000\"}'"
        )
    )
    for row in db.scalars(select(ProposalContent)):
        kept = [
            {k: v for k, v in s.items() if k != "tables"}
            for s in row.sections["items"]
            if s["key"] not in ("client_needs", "success_measures")
        ]
        row.sections = {"items": kept}
        row.content_hash = fingerprint(kept)
    db.commit()


def test_old_drafts_open_but_need_generating_again(draft, provider, db):  # noqa: F811
    sales, p = draft()
    make_old(db)
    p = sales.get(url(p)).json()
    assert p["intake"]["estimated_pricing"] == "$9,000" and p["intake"]["price_items"] == []
    assert len(p["blockers"]) == 1 and "old layout" in p["blockers"][0]
    assert not p["content"]["may_be_outdated"]
    # Saving without a change isn't an edit, though the saved form has fewer fields.
    same = sales.put(url(p, "intake"), json={"version": p["version"], "intake": p["intake"]}).json()
    assert same["version"] == p["version"]
    r = act(sales, p, "sections/client_needs/rewrite", request="Write it")
    assert r.status_code == 409

    intake = INTAKE | {"estimated_pricing": p["intake"]["estimated_pricing"]}
    p = sales.put(url(p, "intake"), json={"version": p["version"], "intake": intake}).json()
    provider(GOOD_DRAFT)
    act(sales, p, "generate")
    run_once()
    p = check_all(sales, sales.get(url(p)).json())
    assert act(sales, p, "submit").status_code == 200


def test_documents_locked_before_offers_had_end_dates_still_open(draft, db):  # noqa: F811
    from app.models import Submission
    from app.services import documents

    sales, p = submitted(draft)
    make_old(db)
    asked = db.scalar(select(Submission))
    asked.valid_until = None
    row = db.get(ProposalContent, asked.content_id)
    # The fingerprint exactly as the earlier version worked it out.
    asked.document_hash = fingerprint(
        {
            "company_name": asked.company_name,
            "salesperson_name": asked.salesperson_name,
            "document_date": asked.document_date.isoformat(),
            "sections": row.sections["items"],
        }
    )
    db.commit()
    assert documents.load(db, asked).sections == row.sections["items"]
    assert sales.get(url(p, f"submissions/{asked.id}")).status_code == 200


def test_an_offer_that_ran_out_is_not_sent_and_can_be_renewed(draft, sign_in, db):  # noqa: F811
    sales, p = submitted(draft)
    p = decide(sign_in("approver"), p, "approve").json()
    db.execute(text("UPDATE submissions SET valid_until = current_date - 1"))
    db.commit()
    assert act(sales, p, "send").json()["error"]["code"] == "OFFER_EXPIRED"
    p = act(sales, sales.get(url(p)).json(), "withdraw").json()
    assert p["status"] == "IN_REVIEW" and p["submission"] is None and p["blockers"] == []
    renewed = act(sales, p, "submit").json()
    assert renewed["submission"]["valid_until"] > p["updated_at"][:10]


def test_offer_length_is_limited_to_the_life_of_the_link(sign_in):
    sales = sign_in("sales")
    for days in (0, 31):
        r = sales.post("/api/proposals", json={"intake": INTAKE | {"valid_days": days}})
        assert r.status_code == 422


def test_client_page_shows_tables_but_not_who_checked(draft):  # noqa: F811
    sales, p = submitted(draft)
    shown = sales.get(url(p, f"submissions/{p['submission']['id']}")).json()
    pricing = next(s for s in shown["sections"] if s["key"] == "pricing")
    assert pricing["tables"][0]["total"] == ["Total", "$18,500"]
    assert "hash" not in json.dumps(shown) and "checks" not in shown
