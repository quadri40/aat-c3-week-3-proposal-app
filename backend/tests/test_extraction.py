import pytest
from sqlalchemy import select, text

from app import worker
from app.llm.providers import ProviderError
from app.models import AuditEntry
from tests.conftest import GOOD_DRAFT, INTAKE

KNOWN = {k: INTAKE[k] for k in ("client_name", "client_email", "company_name", "salesperson_name")}
NOTES = """Call with Dana Reyes, 20 December 2026. Acme Robotics loses 12 hours a week to manual invoicing.
Wants the ERP linked to the bank feed. We said about six weeks from January, and
$18,500 fixed price."""
FOUND = {
    "date_of_call": "2026-12-20",
    "client_needs_summary": "[[COMPANY_SHORT_NAME]] loses 12 hours a week to manual invoicing.",
    "project_scope": "Link the ERP to the bank feed.",
    "goals_and_objectives": "",
    "recommended_services": "",
    "proposed_timeline": "about six weeks from January",
    "estimated_pricing": "$18,500 fixed price",
    "open_questions": [],
}


def drain():
    while worker.run_once():
        pass


@pytest.fixture
def start(sign_in):
    def make(**intake):
        sales = sign_in("sales")
        return sales, sales.post("/api/proposals", json={"intake": KNOWN | intake}).json()

    return make


def extract(sales, p, notes=NOTES):
    r = sales.post(f"/api/proposals/{p['id']}/extract", json={"version": p["version"], "notes": notes})
    assert r.status_code == 202, r.text
    assert r.json()["status"] == "EXTRACTING"
    drain()
    return sales.get(f"/api/proposals/{p['id']}").json()


def test_fills_empty_fields_and_waits_for_a_person(start, provider):
    sales, p = start()
    fake = provider(FOUND)
    done = extract(sales, p)
    assert done["status"] == "AWAITING_VERIFICATION"
    assert done["extraction"]["quotes"] == {
        "proposed_timeline": "about six weeks from January",
        "estimated_pricing": "$18,500 fixed price",
    }
    assert done["intake"]["estimated_pricing"] == "" and done["intake"]["price_items"] == []
    assert done["intake"]["date_of_call"] == "2026-12-20"
    assert done["intake"]["client_needs_summary"].startswith("Acme Robotics loses")
    assert "date_of_call" in done["extraction"]["filled"]
    assert "Dana" not in fake.prompts[0] and "Acme" not in fake.prompts[0]


def test_never_overwrites_what_was_typed(start, provider):
    rows = [{"description": "Build", "amount": "20000"}]
    sales, p = start(project_scope="A phone app.", price_items=rows, client_needs_summary="x " * 9)
    found = FOUND | {"client_needs_summary": " X " * 9}
    fake = provider(found)
    done = extract(sales, p)
    assert done["intake"]["project_scope"] == "A phone app." and done["intake"]["price_items"] == rows
    # The same words with different spacing or capitals aren't a disagreement.
    assert done["extraction"]["conflicts"] == [
        {"field": "project_scope", "suggested": "Link the ERP to the bank feed."}
    ]
    assert "20000" not in fake.prompts[0]


@pytest.mark.parametrize(
    ("use", "scope"), [("form", "A phone app."), ("notes", "Link the ERP to the bank feed.")]
)
def test_disagreements_are_settled_before_generating(start, provider, use, scope):
    sales, p = start(project_scope="A phone app.")
    provider(FOUND, GOOD_DRAFT)
    done = extract(sales, p)
    url = f"/api/proposals/{p['id']}"
    r = sales.post(f"{url}/generate", json={"version": done["version"]})
    assert r.json()["error"]["code"] == "CONFLICTS_OPEN"
    done = sales.post(f"{url}/conflicts/project_scope", json={"version": done["version"], "use": use}).json()
    assert done["intake"]["project_scope"] == scope and done["extraction"]["conflicts"] == []
    assert sales.post(f"{url}/generate", json={"version": done["version"]}).status_code == 202
    drain()
    after = sales.get(url).json()
    assert after["status"] == "IN_REVIEW"
    # The exact words stay beside the price rows, which still need filling in.
    left = after["extraction"]
    assert left["quotes"]["estimated_pricing"] == "$18,500 fixed price"
    assert not (left["filled"] or left["conflicts"] or left["questions"])


def test_typing_a_new_value_settles_the_disagreement(start, provider):
    sales, p = start(project_scope="A phone app.")
    provider(FOUND)
    done = extract(sales, p)
    intake = done["intake"] | {"project_scope": "Mine", "date_of_call": "2026-12-19"}
    r = sales.put(f"/api/proposals/{p['id']}/intake", json={"version": done["version"], "intake": intake})
    report = r.json()["extraction"]
    assert report["conflicts"] == [] and "date_of_call" not in report["filled"]
    assert "client_needs_summary" in report["filled"]


@pytest.mark.parametrize(
    "wrong",
    [
        {"estimated_pricing": "$18,000 fixed price"},
        {"proposed_timeline": "6 weeks"},
        {"client_needs_summary": "They lose 30 hours a week."},
        {"date_of_call": "2025-12-20"},
        {"date_of_call": "20 December"},
        {"project_scope": "See [this](http://x.example)"},
        {"client_needs_summary": "[[SOMEONE_ELSE]] is unhappy."},
    ],
)
def test_invented_or_changed_details_are_sent_back(start, provider, wrong):
    sales, p = start()
    fake = provider(FOUND | wrong, FOUND)
    assert extract(sales, p)["status"] == "AWAITING_VERIFICATION"
    assert "previous answer was rejected" in fake.prompts[1]


@pytest.mark.parametrize(
    ("steps", "code"),
    [
        ([ProviderError("LLM_TIMEOUT", "slow", retryable=True)] * 2, "LLM_TIMEOUT"),
        (["nonsense", "nonsense"], "LLM_OUTPUT_INVALID"),
        ([dict.fromkeys(FOUND, "") | {"open_questions": []}], "NOTHING_EXTRACTED"),
    ],
)
def test_failure_goes_back_to_the_form_with_notes_kept(start, provider, steps, code):
    sales, p = start(project_scope="Typed by hand")
    provider(*steps)
    done = extract(sales, p)
    assert (done["status"], done["failure"]["code"]) == ("DRAFT", code)
    assert done["intake"] == p["intake"]
    assert sales.get(f"/api/proposals/{p['id']}/call-notes").json()["notes"] == NOTES


def test_names_must_be_known_first(sign_in):
    sales = sign_in("sales")
    p = sales.post("/api/proposals", json={"intake": {}}).json()
    r = sales.post(f"/api/proposals/{p['id']}/extract", json={"version": p["version"], "notes": NOTES})
    assert r.json()["error"]["code"] == "INTAKE_INCOMPLETE"


def test_notes_are_private_and_only_read_before_the_first_draft(start, provider, sign_in):
    sales, p = start(client_needs_summary="Needs invoicing help")
    provider(FOUND, GOOD_DRAFT)
    done = extract(sales, p)
    url = f"/api/proposals/{p['id']}"
    for who in ("sales2", "approver", "admin"):
        assert sign_in(who).get(f"{url}/call-notes").status_code in (403, 404)
    for conflict in done["extraction"]["conflicts"]:
        done = sales.post(
            f"{url}/conflicts/{conflict['field']}", json={"version": done["version"], "use": "form"}
        ).json()
    sales.post(f"{url}/generate", json={"version": done["version"]})
    drain()
    now = sales.get(url).json()
    r = sales.post(f"{url}/extract", json={"version": now["version"], "notes": NOTES})
    assert r.json()["error"]["code"] == "PROPOSAL_LOCKED"


def test_audit_log_names_fields_but_not_their_values(start, provider, db):
    sales, p = start(project_scope="A phone app.")
    provider(FOUND)
    extract(sales, p)
    entry = db.scalar(select(AuditEntry).where(AuditEntry.event == "extraction.succeeded"))
    assert entry.details["conflicts"] == ["project_scope"]
    assert entry.details["quoted"] == ["estimated_pricing", "proposed_timeline"]
    assert "18,500" not in str(entry.details)


def test_interrupted_run_returns_to_the_form(start, db):
    sales, p = start()
    sales.post(f"/api/proposals/{p['id']}/extract", json={"version": p["version"], "notes": NOTES})
    db.execute(
        text("UPDATE jobs SET attempts = 2, status = 'RUNNING', locked_until = now() - interval '1 s'")
    )
    db.commit()
    drain()
    assert sales.get(f"/api/proposals/{p['id']}").json()["failure"]["code"] == "WORKER_INTERRUPTED"


def test_simulated_mode_covers_every_step(start, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "simulate_llm", True)
    sales, p = start()
    url = f"/api/proposals/{p['id']}"
    done = extract(sales, p, "Acme needs help with invoicing.\nPricing: $5,000\nServices: Integration build")
    assert done["extraction"]["quotes"]["estimated_pricing"] == "$5,000"
    sales.post(f"{url}/generate", json={"version": done["version"]})
    drain()
    done = sales.get(url).json()
    r = sales.post(
        f"{url}/sections/introduction/rewrite", json={"version": done["version"], "request": "Shorter"}
    )
    assert r.status_code == 202
    drain()
    done = sales.get(url).json()
    assert done["failure"] is None and "[Simulated rewrite]" in done["content"]["sections"][0]["body"]
