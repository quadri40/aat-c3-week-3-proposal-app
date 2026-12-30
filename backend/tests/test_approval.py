import io
from datetime import date, timedelta

import pytest
from pypdf import PdfReader
from sqlalchemy import text

from app import content, pdf
from app.config import get_settings
from app.models import User
from app.schemas import fingerprint
from app.worker import run_once
from tests.conftest import GOOD_DRAFT, INTAKE


@pytest.fixture
def draft(sign_in, provider):
    """A generated proposal in review, with its owner's client."""

    def make(intake=INTAKE, checked=True):
        provider(GOOD_DRAFT)
        sales = sign_in("sales")
        p = sales.post("/api/proposals", json={"intake": intake}).json()
        assert sales.post(url(p, "generate"), json={"version": p["version"]}).status_code == 202
        run_once()
        p = sales.get(url(p)).json()
        return sales, check_all(sales, p) if checked else p

    return make


def url(p, action=""):
    return f"/api/proposals/{p['id']}" + (f"/{action}" if action else "")


def act(client, p, action, **body):
    return client.post(url(p, action), json={"version": p["version"], **body})


def check(client, p, key, checked=True):
    body = {"version": p["version"], "checked": checked}
    return client.put(url(p, f"sections/{key}/check"), json=body)


def check_all(client, p):
    for key in content.CONFIRMED:
        r = check(client, p, key)
        assert r.status_code == 200, r.text
        p = r.json()
    return p


def body_of(p, key):
    return next(s["body"] for s in p["content"]["sections"] if s["key"] == key)


def tables_of(p, key):
    return next(s["tables"] for s in p["content"]["sections"] if s["key"] == key)


def submitted(draft):
    sales, p = draft()
    r = act(sales, p, "submit")
    assert r.status_code == 200, r.text
    return sales, r.json()


def decide(client, p, decision, comment=""):
    return act(client, p, "decision", submission_id=p["submission"]["id"], decision=decision, comment=comment)


# Editing


def test_editing_one_section_leaves_the_rest_alone(draft):
    sales, p = draft()
    r = sales.put(url(p, "sections/project_scope"), json={"version": p["version"], "body": "New *scope*."})
    after = r.json()
    assert body_of(after, "project_scope") == "New *scope*."
    assert set(after["checks"]) == {"recommended_approach", "client_needs"}
    assert after["content"]["number"] == 2
    before = {s["key"]: s for s in p["content"]["sections"] if s["key"] != "project_scope"}
    assert before == {s["key"]: s for s in after["content"]["sections"] if s["key"] != "project_scope"}


@pytest.mark.parametrize("key", ["pricing", "timeline", "nonsense"])
def test_price_and_timeline_only_change_through_the_details(draft, key):
    sales, p = draft()
    r = sales.put(url(p, f"sections/{key}"), json={"version": p["version"], "body": "$1"})
    assert r.status_code == 422


def test_stale_edit_is_refused(draft):
    sales, p = draft()
    r = sales.put(url(p, "sections/project_scope"), json={"version": p["version"] - 1, "body": "x"})
    assert r.json()["error"]["code"] == "STALE_VERSION"


def test_new_price_reaches_the_draft_without_the_ai(draft):
    sales, p = draft()
    intake = p["intake"] | {"price_items": [{"description": "Build", "amount": "20,000"}]}
    after = sales.put(url(p, "intake"), json={"version": p["version"], "intake": intake}).json()
    assert tables_of(after, "pricing")[0]["total"] == ["Total", "$20,000"]
    assert not after["content"]["may_be_outdated"]


def test_rewrite_changes_one_section_and_hides_price_and_names(draft, provider):
    sales, p = draft()
    fake = provider({"body": "Shorter scope for [[COMPANY_NAME]].\n\n**Not included**\n\n- The ERP"})
    r = act(sales, p, "sections/project_scope/rewrite", request="Shorter please, for Dana Reyes")
    assert r.status_code == 202 and r.json()["status"] == "GENERATING"
    run_once()
    after = sales.get(url(p)).json()
    assert after["status"] == "IN_REVIEW"
    assert body_of(after, "project_scope").startswith("Shorter scope for Acme Robotics Ltd.")
    assert body_of(after, "introduction") == body_of(p, "introduction")
    assert "Shorter please, for [[CLIENT_NAME]]" in fake.prompts[0]
    for private in ("Dana", "Acme", "15000", "Discovery", "6 weeks"):
        assert private not in fake.prompts[0]


def test_failed_rewrite_keeps_the_draft(draft, provider):
    sales, p = draft()
    provider({"body": "Only $5!"}, {"body": "Only $5!"})
    act(sales, p, "sections/project_scope/rewrite", request="Add a price")
    run_once()
    after = sales.get(url(p)).json()
    assert after["status"] == "IN_REVIEW" and after["failure"]["code"] == "LLM_OUTPUT_INVALID"
    assert after["content"]["sections"] == p["content"]["sections"]


# Submitting


def test_missing_information_blocks_submission_until_written(draft):
    sales, p = draft(INTAKE | {"price_items": [], "estimated_pricing": ""})
    r = act(sales, p, "submit")
    assert r.status_code == 422 and "Pricing" in r.json()["error"]["message"]
    intake = p["intake"] | {"estimated_pricing": "Between $9,000 and $12,000"}
    p = sales.put(url(p, "intake"), json={"version": p["version"], "intake": intake}).json()
    assert act(sales, p, "submit").status_code == 200


def test_outdated_draft_needs_confirming(draft):
    sales, p = draft()
    intake = p["intake"] | {"client_needs_summary": "Something else entirely."}
    p = sales.put(url(p, "intake"), json={"version": p["version"], "intake": intake}).json()
    assert act(sales, p, "submit").json()["error"]["code"] == "DRAFT_MAY_BE_OUTDATED"
    assert act(sales, p, "submit", confirm_outdated=True).status_code == 200


def test_download_has_the_exact_text_and_nothing_active(draft, sign_in):
    sales, p = draft(INTAKE | {"estimated_pricing": "₦1,850,000 or £900 *net* <script>x</script>"})
    hostile = "Safe **bold** ![x](http://127.0.0.1:1/a.png) <img src='file:///etc/passwd'>\nNot included"
    p = sales.put(url(p, "sections/project_scope"), json={"version": p["version"], "body": hostile}).json()
    p = check_all(sales, p)
    p = act(sales, p, "submit").json()
    r = sales.get(url(p, f"submissions/{p['submission']['id']}/pdf"))
    assert r.headers["content-type"] == "application/pdf"
    words = " ".join(page.extract_text() for page in PdfReader(io.BytesIO(r.content)).pages)
    words = " ".join(words.split())
    for expected in (
        "Acme Robotics Ltd",
        "₦1,850,000 or £900 *net* <script>x</script>",
        "6 weeks, starting in January",
        "Weeks 1-2 Discovery An agreed process map",
        "Total $18,500",
        "On signing 50% $9,250",
        "This offer, including its prices, is open until",
    ):
        assert expected in words
    assert "root:" not in words
    for path in ("", "/pdf"):
        locked = url(p, f"submissions/{p['submission']['id']}{path}")
        assert sign_in("approver").get(locked).status_code == 200
        assert sign_in("sales2").get(locked).status_code == 404


def test_no_pdf_is_kept(draft, db):
    submitted(draft)
    columns = "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public'"
    assert db.scalar(text(columns + " AND data_type = 'bytea' AND table_name <> 'source_files'")) == 0


def test_approver_reads_the_locked_version(draft, sign_in):
    _, p = submitted(draft)
    shown = sign_in("approver").get(url(p, f"submissions/{p['submission']['id']}")).json()
    assert shown["sections"][:-1] == p["content"]["sections"][:-1]
    ends = date.today() + timedelta(days=30)
    assert f"open until {ends.day} {ends:%B %Y}" in shown["sections"][-1]["body"]
    assert shown["company_name"] == "Acme Robotics Ltd" and shown["salesperson_name"] == "Sam Sales"


def test_locked_version_that_was_tampered_with_is_not_shown(draft, db):
    sales, p = submitted(draft)
    db.execute(text("UPDATE submissions SET company_name = 'Someone Else'"))
    db.commit()
    for path in ("", "/pdf"):
        r = sales.get(url(p, f"submissions/{p['submission']['id']}{path}"))
        assert r.json()["error"]["code"] == "DOCUMENT_CHANGED"


def test_changing_the_pdf_layout_means_a_new_template_version():
    section = {"key": "a", "title": "T", "body": "- **b**", "origin": "ai"}
    table = {"title": "P", "columns": ["Item", "Price"], "rows": [["<b>", "$1"]], "total": ["Total", "$1"]}
    entered = section | {"origin": "entered", "tables": [table]}
    layout = pdf.to_html([section, entered], "C", "S", "D")
    assert "<b>" not in layout
    # Changed the layout? Raise TEMPLATE_VERSION, then record the new pair here.
    assert (pdf.TEMPLATE_VERSION, fingerprint(layout)[:16]) == ("2", "679435b1f576e428")


def test_pdf_failure_submits_nothing(draft, monkeypatch):
    from app.config import get_settings

    sales, p = draft()
    monkeypatch.setattr(get_settings(), "pdf_timeout_seconds", 0.01)
    r = act(sales, p, "submit")
    assert r.json()["error"]["code"] == "PDF_FAILED"
    assert sales.get(url(p)).json()["status"] == "IN_REVIEW"


# Deciding


def test_submitted_proposal_is_locked_until_withdrawn(draft):
    sales, p = submitted(draft)
    edit = {"version": p["version"], "body": "sneaky"}
    assert sales.put(url(p, "sections/project_scope"), json=edit).status_code == 409
    assert sales.put(url(p, "intake"), json={"version": p["version"], "intake": INTAKE}).status_code == 409
    p = act(sales, p, "withdraw").json()
    assert p["status"] == "IN_REVIEW" and p["submission"] is None


def test_approve(draft, sign_in):
    _, p = submitted(draft)
    approver = sign_in("approver")
    assert approver.get("/api/proposals").json()["items"][0]["id"] == p["id"]
    assert approver.get(url(p)).json()["actions"] == ["decide"]
    after = decide(approver, p, "approve").json()
    assert after["status"] == "APPROVED" and after["submission"]["decided_by"] == "approver"


def test_reject_needs_a_comment_and_returns_to_review(draft, sign_in):
    sales, p = submitted(draft)
    approver = sign_in("approver")
    assert decide(approver, p, "reject", "  ").json()["error"]["code"] == "COMMENT_REQUIRED"
    assert decide(approver, p, "reject", "Fix the scope").status_code == 200
    after = sales.get(url(p)).json()
    assert after["status"] == "IN_REVIEW" and after["submission"]["comment"] == "Fix the scope"
    assert approver.get(url(p)).json()["outline"] is True


@pytest.mark.parametrize(("who", "status"), [("sales", 403), ("sales2", 403), ("admin", 403)])
def test_only_approvers_decide(draft, sign_in, who, status):
    _, p = submitted(draft)
    assert decide(sign_in(who), p, "approve").status_code == status


def test_nobody_approves_their_own_proposal(draft, sign_in, db):
    """Even if the salesperson is later made an approver."""
    _, p = submitted(draft)
    db.execute(
        text(
            "UPDATE user_roles SET role = 'APPROVER' "
            "WHERE user_id = (SELECT id FROM users WHERE email = 'sales@test.example')"
        )
    )
    db.commit()
    owner = sign_in("sales")
    assert owner.get(url(p)).json()["actions"] == []
    assert decide(owner, p, "approve").json()["error"]["code"] == "SELF_APPROVAL"


def test_approver_cannot_open_drafts_or_decide_twice(draft, sign_in):
    sales, p = draft()
    approver = sign_in("approver")
    assert approver.get(url(p)).status_code == 404
    p = act(sales, p, "submit").json()
    assert decide(approver, p, "approve").status_code == 200
    assert decide(approver, p, "reject", "late").json()["error"]["code"] == "STALE_VERSION"


def test_editing_after_approval_cancels_it(draft, sign_in):
    sales, p = submitted(draft)
    p = decide(sign_in("approver"), p, "approve").json()
    p = sales.get(url(p)).json()
    p = sales.put(url(p, "sections/project_scope"), json={"version": p["version"], "body": "Changed"}).json()
    assert p["status"] == "IN_REVIEW" and p["submission"] is None
    assert act(sales, p, "send").status_code == 409


def test_audit_log_ties_the_approval_to_the_text_and_holds_no_client_details(draft, sign_in, db):
    _, p = submitted(draft)
    decide(sign_in("approver"), p, "approve")
    rows = db.execute(text("SELECT event, actor_id, details FROM audit_log ORDER BY id")).all()
    asked, approved = (next(r for r in rows if r.event == f"approval.{e}") for e in ("requested", "approved"))
    assert asked.details["document_hash"] == approved.details["document_hash"]
    assert approved.details["template_version"] == pdf.TEMPLATE_VERSION
    assert db.get(User, approved.actor_id).name == "approver"
    everything = str(rows)
    assert not any(private in everything for private in ("Dana", "Acme", "15000"))


# The address clients write to


def test_nothing_is_submitted_without_a_contact_address(draft, monkeypatch):
    monkeypatch.setattr(get_settings(), "email_contact", None)
    sales, p = draft()
    assert p["blockers"] == [content.NO_CONTACT]
    assert "sales@test.example" not in body_of(p, "next_steps")
    r = act(sales, p, "submit")
    assert r.status_code == 422 and r.json()["error"]["code"] == "PROPOSAL_INCOMPLETE"


def test_next_steps_must_show_the_current_contact_address(draft, monkeypatch):
    sales, p = draft()
    monkeypatch.setattr(get_settings(), "email_contact", "new@koya.example")
    p = sales.get(url(p)).json()
    assert len(p["blockers"]) == 1 and "new@koya.example" in p["blockers"][0]
    assert act(sales, p, "submit").status_code == 422
    body = body_of(p, "next_steps").replace("hello@koya.example", "New@Koya.example")
    p = sales.put(url(p, "sections/next_steps"), json={"version": p["version"], "body": body}).json()
    assert p["blockers"] == []
    p = act(sales, p, "submit").json()
    assert p["submission"]["contact_email"] == "new@koya.example"


def test_approver_sees_where_replies_go(draft, sign_in):
    _, p = submitted(draft)
    assert sign_in("approver").get(url(p)).json()["submission"]["contact_email"] == "hello@koya.example"
