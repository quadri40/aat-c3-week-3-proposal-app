"""Reads call notes and fills in the form. A person checks the result before it is used."""

import uuid

from sqlalchemy.orm import Session, undefer

from app import extracting, lifecycle
from app.errors import AppError
from app.llm import gateway
from app.models import Job, Proposal, Status, User
from app.schemas import CallNotesOut, Identity, Intake, ProposalOut
from app.services import jobs
from app.services.access import get_visible, lock_for_worker, lock_own, owns, require_details, wrong_state
from app.services.present import saved
from app.services.proposals import ask_model


def notes(db: Session, user: User, proposal_id: uuid.UUID) -> CallNotesOut:
    proposal = get_visible(db, user, proposal_id)
    if not owns(user, proposal):  # Private remarks: approvers don't see them.
        raise AppError("FORBIDDEN", "Only the salesperson can see the call notes.", status=403)
    return CallNotesOut(notes=proposal.call_notes)


def request(db: Session, user: User, proposal_id: uuid.UUID, version: int, text: str) -> ProposalOut:
    proposal = lock_own(db, user, proposal_id, version)
    if Status.EXTRACTING not in lifecycle.ALLOWED[Status(proposal.status)]:
        raise wrong_state(proposal, "Call notes can only be read before the first draft.")
    # Names are hidden before any text leaves, so we have to know them first.
    require_details(
        proposal, Identity, "Fill these in and save before reading the notes.", "Fill this in first."
    )
    gateway.check_budget(db)
    proposal.call_notes = text
    proposal.failure = None
    lifecycle.transition(db, proposal, Status.EXTRACTING, "extraction.requested", actor_id=user.id)
    jobs.enqueue(db, jobs.EXTRACT, proposal.id, user.id)
    return saved(db, user, proposal)


def extract(db: Session, job: Job) -> None:
    proposal = db.get(
        Proposal, job.proposal_id, options=[undefer(Proposal.call_notes)], populate_existing=True
    )
    if proposal is None or proposal.status != Status.EXTRACTING:
        db.rollback()
        return
    intake = Intake.model_validate(proposal.intake)
    result = ask_model(
        db,
        proposal,
        intake,
        gateway.Request(
            task="extraction",
            system=extracting.PROMPT,
            documents=extracting.documents(intake, proposal.call_notes),
            instruction=extracting.instruction(intake),
            schema=extracting.Extracted,
            check=extracting.check,
        ),
    )
    after, report = extracting.merge(intake, result.output)
    if not any(report.values()):
        raise AppError(
            "NOTHING_EXTRACTED",
            "We didn't find anything new for the form in these notes. Check them, or fill it in yourself.",
            status=422,
            stage="extraction",
        )
    owned = jobs.still_ours(db, job.id, job.lock_token)
    proposal = lock_for_worker(db, job.proposal_id) if owned else None
    if owned is None or proposal is None:
        db.rollback()
        return
    proposal.intake = after.model_dump(mode="json")
    proposal.extraction = report
    lifecycle.transition(
        db,
        proposal,
        Status.AWAITING_VERIFICATION,
        "extraction.succeeded",
        actor_id=job.actor_id,
        details={
            "filled": report["filled"],
            "quoted": sorted(report["quotes"]),
            "conflicts": [c["field"] for c in report["conflicts"]],
            "provider": result.provider,
            "model": result.model,
            "prompt_version": extracting.PROMPT_VERSION,
            "attempts": result.attempts,
            "fallback_reason": result.fallback_reason,
        },
    )
    jobs.finish(owned)
    db.commit()


def extraction_failed(db: Session, job: Job, error: AppError) -> None:
    """The form is untouched, so go back to it and say what happened."""
    owned = jobs.still_ours(db, job.id, job.lock_token)
    if owned is None:
        db.rollback()
        return
    jobs.finish(owned, error.code)
    proposal = lock_for_worker(db, job.proposal_id)
    if proposal is not None and proposal.status == Status.EXTRACTING:
        proposal.failure = error.envelope()["error"] | {"proposal_id": str(proposal.id)}
        lifecycle.transition(
            db,
            proposal,
            Status.DRAFT,
            "extraction.failed",
            actor_id=job.actor_id,
            details={"code": error.code},
        )
    db.commit()


def resolve(
    db: Session, user: User, proposal_id: uuid.UUID, version: int, field: str, use: str
) -> ProposalOut:
    """Settle one difference between the form and the notes."""
    proposal = lock_own(db, user, proposal_id, version)
    report = proposal.extraction or {}
    conflict = next((c for c in report.get("conflicts", []) if c["field"] == field), None)
    if proposal.status != Status.AWAITING_VERIFICATION or conflict is None:
        raise wrong_state(proposal, "This was already settled.")
    if use == "notes":
        value = conflict["suggested"]
        proposal.intake = Intake.model_validate(proposal.intake | {field: value}).model_dump(mode="json")
    proposal.extraction = extracting.settle(report, {field})
    lifecycle.touch(proposal)
    lifecycle.record(
        db,
        "extraction.conflict_resolved",
        proposal_id=proposal.id,
        actor_id=user.id,
        details={"field": field, "used": use},
    )
    return saved(db, user, proposal)
