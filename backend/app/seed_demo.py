"""Add sample proposals to try the app with: python -m app.seed_demo

Made-up clients, and simulated AI and email whatever the settings say, so it costs nothing and sends nothing.
Everything is one transaction. A running worker never sees the jobs, and a failure leaves nothing behind.
"""

import sys
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import content
from app.config import get_settings
from app.db import engine
from app.models import Job, JobStatus, Proposal, Role, Status, User
from app.schemas import DecisionIn, Intake, OutcomeIn, ProposalOut
from app.services import approvals, delivery, jobs, outcomes, proposals, sections


def _client(
    name: str, email: str, company: str, needs: str, scope: str, goals: str, services: str, **offer: object
) -> dict:
    return {
        "client_name": name,
        "client_email": email,
        "company_name": company,
        "client_needs_summary": needs,
        "project_scope": scope,
        "goals_and_objectives": goals,
        "recommended_services": services,
        "payments": [{"percent": 40, "trigger": "On signing"}, {"percent": 60, "trigger": "On handover"}],
        **offer,
    }


def _prices(*rows: tuple[str, str]) -> list[dict]:
    return [{"description": description, "amount": amount} for description, amount in rows]


def _milestones(*rows: tuple[str, str, str]) -> list[dict]:
    return [{"period": period, "name": name, "outcome": outcome} for period, name, outcome in rows]


# How far each one gets, the client, and the outcome with its reason if there is one.
SAMPLES: list[tuple[Status, dict, tuple[str, str] | None]] = [
    (
        Status.SENT,
        _client(
            "Alex Stone",
            "alex@brightside.example",
            "Brightside Media",
            "Analysts copy numbers from three ad platforms into a report by hand every week.",
            "A weekly report that builds itself from the three ad platforms.",
            "Give analysts their Mondays back\nReports the client can trust",
            "Data pipeline, report template",
            currency="GBP",
            price_items=_prices(("Data pipeline", "5200"), ("Report template", "2000")),
            milestones=_milestones(("Weeks 1–3", "Build", "The first weekly report")),
        ),
        ("WON", ""),
    ),
    (
        Status.SENT,
        _client(
            "Jordan Ellis",
            "jordan@summit-legal.example",
            "Summit Legal LLP",
            "Lawyers spend hours looking for clauses in past contracts.",
            "Search across the firm's past contracts, with access limited by team.",
            "Find precedents faster",
            "Document search tool, access controls by team",
            currency="USD",
            price_items=_prices(("Document search tool", "34000"), ("Access controls", "8000")),
            milestones=_milestones(("Weeks 1–10", "Build", "Lawyers can search past contracts")),
        ),
        ("LOST", "Chose a cheaper supplier"),
    ),
    (
        Status.SENT,
        _client(
            "Amara Osei",
            "amara@greenfield-schools.example",
            "Greenfield Schools Trust",
            "Parents email requests to 15 schools and nobody confirms they arrived.",
            "One request form for all 15 schools, with automatic confirmation.",
            "Every parent gets a confirmation\nRequests stop getting lost",
            "Request form, routing rules, staff training",
            currency="GBP",
            price_items=_prices(("Request form and routing", "27400"), ("Staff training", "4000")),
            support_items=_prices(("Support, each month", "650")),
            estimated_pricing="Prices exclude VAT.",
            milestones=_milestones(
                ("Weeks 1–4", "Pilot", "Two schools using the form"),
                ("Weeks 5–12", "Rollout", "All 15 schools using it"),
            ),
        ),
        None,
    ),
    (
        Status.SENT,
        _client(
            "Lee Park",
            "lee@harbor-logistics.example",
            "Harbor Logistics",
            "Drivers phone in delivery updates, and customers are told late.",
            "A pilot that sends customers delivery updates from the drivers' app.",
            "Customers know when their delivery will arrive",
            "Delivery update pilot",
            currency="USD",
            price_items=_prices(("Pilot", "18500")),
            valid_days=5,
            milestones=_milestones(("Weeks 1–4", "Pilot", "One depot sending updates")),
        ),
        None,
    ),
    (
        # The simulated mailer refuses addresses that start with "fail-".
        Status.DELIVERY_FAILED,
        _client(
            "Sofia Lindqvist",
            "fail-sofia@polar-gear.example",
            "Polar Gear AB",
            "Three people track returns in spreadsheets, and customers keep asking where theirs is.",
            "A returns portal with label printing. Refunds are not part of it.",
            "Less manual work\nCustomers know where their return is",
            "Returns portal, label printing, status emails",
            currency="EUR",
            price_items=_prices(("Returns portal", "19000"), ("Label printing", "5000")),
            milestones=_milestones(("Weeks 1–8", "Build", "Customers can print a label")),
        ),
        None,
    ),
    (
        Status.APPROVED,
        _client(
            "Priya Nair",
            "priya@northwind-clinics.example",
            "Northwind Clinics",
            "Reception phones every patient with a reminder, and appointments are still missed.",
            "Automatic text reminders with a link to reschedule.",
            "Fewer missed appointments\nLess phone work for reception",
            "Reminder service, rescheduling page",
            currency="USD",
            price_items=_prices(("Reminder service", "6500"), ("Rescheduling page", "2500")),
            valid_days=14,
            milestones=_milestones(("Weeks 1–5", "Build", "Reminders go out by themselves")),
        ),
        None,
    ),
    (
        Status.PENDING_APPROVAL,
        _client(
            "Tunde Bakare",
            "tunde@lagoon-foods.example",
            "Lagoon Foods",
            "Three new restaurants are opening, and two people can't screen 400 applications a month.",
            "Applicant screening with a shortlist for managers to review.",
            "Shortlists ready within 2 days\nMore consistent screening",
            "Screening workflow, manager dashboard",
            currency="NGN",
            price_items=_prices(("Screening workflow", "4500000"), ("Manager dashboard", "2000000")),
            milestones=_milestones(
                ("Weeks 1–4", "Phase 1", "The first shortlist"),
                ("Weeks 5–7", "Phase 2", "All managers using it"),
            ),
        ),
        None,
    ),
    (
        Status.IN_REVIEW,
        _client(
            "Dana Reyes",
            "dana@acme-robotics.example",
            "Acme Robotics Ltd",
            "Finance staff retype supplier invoices from email. It takes 12 hours a week.",
            "Read invoices from a shared inbox and post them to the ERP after a person confirms them.",
            "Free up finance time\nStop late payments",
            "Workflow build, ERP integration, staff training",
            currency="GBP",
            price_items=_prices(
                ("Workflow build", "12000"), ("ERP integration", "5000"), ("Training", "1500")
            ),
            support_items=_prices(("Support, each month", "450")),
            milestones=_milestones(
                ("Weeks 1–2", "Discovery", "An agreed process map"),
                ("Weeks 3–6", "Build and test", "Invoices post to the ERP"),
            ),
        ),
        None,
    ),
]


def _run(db: Session, kind: str, proposal_id: uuid.UUID) -> None:
    """Do the worker's part here, instead of leaving it to one that may use real AI."""
    job = db.scalars(
        select(Job).where(Job.proposal_id == proposal_id, Job.kind == kind, Job.status == JobStatus.QUEUED)
    ).one()
    job.status = JobStatus.RUNNING
    job.attempts += 1
    job.lock_token = uuid.uuid4()
    db.commit()
    {jobs.GENERATE: proposals.generate, jobs.DELIVER: delivery.deliver}[kind](db, job)


def _add(
    db: Session, sales: User, approver: User, target: Status, intake: Intake, outcome: tuple[str, str] | None
) -> ProposalOut:
    made = proposals.create(db, sales, intake)
    made = proposals.request_generation(db, sales, made.id, made.version)
    _run(db, jobs.GENERATE, made.id)
    made = proposals.get(db, sales, made.id)
    if target == Status.IN_REVIEW:
        return made
    for key in content.CONFIRMED:
        made = sections.check(db, sales, made.id, made.version, key, True)
    made = approvals.submit(db, sales, made.id, made.version, False)
    if target == Status.PENDING_APPROVAL:
        return made
    decision = DecisionIn(version=made.version, submission_id=made.submission.id, decision="approve")
    made = approvals.decide(db, approver, made.id, decision)
    if target == Status.APPROVED:
        return made
    delivery.send(db, sales, made.id, made.version)
    _run(db, jobs.DELIVER, made.id)
    made = proposals.get(db, sales, made.id)
    if outcome:
        body = OutcomeIn(version=made.version, outcome=outcome[0], reason=outcome[1])
        made = outcomes.record(db, sales, made.id, body)
    return made


def add_samples(db: Session) -> list[ProposalOut]:
    """Empty when they are already there."""
    users = {
        role: db.scalar(select(User).where(User.email == email))
        for role, email in (
            (Role.SALESPERSON, "sales@demo.example"),
            (Role.APPROVER, "approver@demo.example"),
        )
    }
    sales, approver = users[Role.SALESPERSON], users[Role.APPROVER]
    if sales is None or approver is None:
        sys.exit("Create the demo accounts first: python -m app.seed")
    emails = [client["client_email"] for _, client, _ in SAMPLES]
    if db.scalar(select(Proposal.id).where(Proposal.intake["client_email"].astext.in_(emails)).limit(1)):
        return []
    call = (datetime.now(UTC) - timedelta(days=3)).date()
    made = []
    for target, client, outcome in SAMPLES:
        intake = Intake(salesperson_name=sales.name, date_of_call=call, **client)
        proposal = _add(db, sales, approver, target, intake, outcome)
        if proposal.status != target:
            raise RuntimeError(f"{client['company_name']} ended as {proposal.status}, not {target}")
        made.append(proposal)
    # These would only email the demo accounts about work that is already done.
    ids = [proposal.id for proposal in made]
    db.execute(delete(Job).where(Job.proposal_id.in_(ids), Job.kind == jobs.NOTIFY))
    db.commit()
    return made


def main() -> None:
    settings = get_settings()
    if settings.environment == "production":
        sys.exit("Sample proposals are for development only.")
    # For this process only. The API and the worker keep their own settings.
    before = settings.simulate_llm, settings.email_mode, settings.email_contact
    settings.simulate_llm, settings.email_mode = True, "simulated"
    settings.email_contact = settings.email_contact or "hello@koya.example"
    try:
        # Every commit below is only a savepoint until the last line of this block.
        with (
            engine.begin() as connection,
            Session(connection, expire_on_commit=False, join_transaction_mode="create_savepoint") as db,
        ):
            made = add_samples(db)
    finally:
        settings.simulate_llm, settings.email_mode, settings.email_contact = before
    for proposal in made:
        print(f"created {proposal.intake.company_name} ({proposal.status})")
    if not made:
        print("The sample proposals are already there.")


if __name__ == "__main__":
    main()
