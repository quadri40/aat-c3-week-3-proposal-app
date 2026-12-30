"""Turns a proposal into what one particular user sees."""

from dataclasses import asdict, dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import content, lifecycle
from app.config import get_settings
from app.errors import not_found
from app.models import Delivery, DeliveryState, Proposal, Role, Status, Submission, SubmissionState, User
from app.schemas import (
    CheckOut,
    ContentOut,
    DeliveryOut,
    Intake,
    OutcomeOut,
    ProposalOut,
    ProposalOutline,
    SubmissionOut,
)
from app.services import files
from app.services.access import decided_version, latest_content, latest_submission, owns, reads_all


def link_active(delivery: Delivery) -> bool:
    return (
        delivery.state != DeliveryState.FAILED
        and delivery.link_revoked_at is None
        and delivery.link_expires_at > datetime.now(UTC)
    )


def actions(user: User, proposal: Proposal, submission: Submission | None) -> list[str]:
    status = Status(proposal.status)
    if not owns(user, proposal):
        involved = submission and user.id in (proposal.owner_id, submission.submitted_by)
        can_decide = Role.APPROVER in user.roles and status == Status.PENDING_APPROVAL and not involved
        return ["decide"] if can_decide else []
    rules = {
        "edit_details": status in lifecycle.DETAILS_EDITABLE,
        "extract": Status.EXTRACTING in lifecycle.ALLOWED[status],
        "edit_files": status in files.EDITABLE,
        "generate": Status.GENERATING in lifecycle.ALLOWED[status],
        "edit_sections": status in lifecycle.SECTIONS_EDITABLE,
        "submit": status == Status.IN_REVIEW,
        "withdraw": status == Status.PENDING_APPROVAL or status in lifecycle.REOPENED_BY_EDITING,
        "send": status in (Status.APPROVED, Status.DELIVERY_FAILED),
        "resolve": status == Status.DELIVERY_UNCERTAIN,
        "revise": status == Status.SENT,
        "record_outcome": status == Status.SENT,
    }
    return [name for name, allowed in rules.items() if allowed]


def _submission(submission: Submission, names: dict) -> SubmissionOut:
    return SubmissionOut(
        id=submission.id,
        state=submission.state,
        recipient_email=submission.recipient_email,
        contact_email=submission.contact_email,
        submitted_at=submission.created_at,
        decided_by=names.get(submission.decided_by) if submission.decided_by else None,
        decided_at=submission.decided_at,
        comment=submission.comment,
        valid_until=submission.valid_until,
    )


@dataclass(frozen=True)
class Outline:
    """What someone may know of a proposal its owner is working on."""

    status: str
    client_name: str
    company_name: str
    updated_at: datetime


def outline(user: User, proposal: Proposal, version: Submission | None) -> Outline:
    if Role.MANAGER in user.roles:
        names = Intake.model_validate(proposal.intake)
        return Outline(proposal.status, names.client_name, names.company_name, proposal.updated_at)
    if version is None or version.decided_at is None:
        raise not_found()
    # An approver knows it went back, and the version they decided on. What happens to it since is private.
    return Outline(Status.IN_REVIEW, version.recipient_name, version.company_name, version.decided_at)


def _outline(db: Session, user: User, proposal: Proposal) -> ProposalOutline:
    version = decided_version(db, user, proposal)
    known = outline(user, proposal, version)
    people = [proposal.owner_id, version.decided_by if version else None]
    names = dict(db.execute(select(User.id, User.name).where(User.id.in_(p for p in people if p))).all())
    return ProposalOutline(
        id=proposal.id,
        # Counting an approver's changes would tell them how the work is going.
        version=proposal.version if Role.MANAGER in user.roles else 0,
        owner_name=names[proposal.owner_id],
        revision=proposal.revision,
        submission=_submission(version, names) if version else None,
        **asdict(known),
    )


def present(db: Session, user: User, proposal: Proposal) -> ProposalOut | ProposalOutline:
    if not reads_all(user, proposal):
        return _outline(db, user, proposal)
    intake = Intake.model_validate(proposal.intake)
    latest = latest_content(db, proposal.id)
    submission = latest_submission(db, proposal.id)
    deliveries = db.execute(
        select(Delivery, Submission.recipient_email)
        .join(Submission, Submission.id == Delivery.submission_id)
        .where(Delivery.proposal_id == proposal.id)
        .order_by(Delivery.created_at.desc())
    ).all()
    people = [proposal.owner_id, submission.decided_by if submission else None]
    names = dict(db.execute(select(User.id, User.name).where(User.id.in_(p for p in people if p))).all())
    # A withdrawn or cancelled request is history, not something to act on.
    shown = submission if submission and submission.state not in _HIDDEN else None
    return ProposalOut(
        id=proposal.id,
        status=proposal.status,
        version=proposal.version,
        intake=intake,
        failure=proposal.failure,
        extraction=proposal.extraction if owns(user, proposal) else None,
        content=ContentOut(
            number=latest.number,
            sections=latest.sections["items"],
            missing_information=latest.missing_information,
            provider=latest.provider,
            model=latest.model,
            used_fallback=latest.used_fallback,
            created_at=latest.created_at,
            sources=latest.sources.get("items", []),
            search_limited=latest.sources.get("limited", False),
            may_be_outdated=latest.source_hash != content.source_fingerprint(intake),
        )
        if latest
        else None,
        owner_name=names[proposal.owner_id],
        own=owns(user, proposal),
        revision=proposal.revision,
        actions=actions(user, proposal, submission),
        blockers=content.blockers(latest.sections["items"], proposal.checks, get_settings().email_contact)
        if latest
        else [],
        checks={
            key: CheckOut(name=check["by"], at=check["at"])
            for key, check in content.confirmed(latest.sections["items"], proposal.checks).items()
        }
        if latest
        else {},
        outcome=OutcomeOut(outcome=proposal.outcome, reason=proposal.outcome_reason, at=proposal.outcome_at)
        if proposal.outcome
        else None,
        submission=_submission(shown, names) if shown else None,
        deliveries=[
            DeliveryOut(
                id=d.id,
                state=d.state,
                provider=d.provider,
                recipient_email=email,
                created_at=d.created_at,
                accepted_at=d.accepted_at,
                error_code=d.error_code,
                last_event=d.last_event,
                last_event_at=d.last_event_at,
                link_active=link_active(d),
                link_expires_at=d.link_expires_at,
                link_revoked_at=d.link_revoked_at,
            )
            for d, email in deliveries
        ],
        created_at=proposal.created_at,
        updated_at=proposal.updated_at,
    )


_HIDDEN = (SubmissionState.WITHDRAWN, SubmissionState.CANCELLED)


def saved(db: Session, user: User, proposal: Proposal) -> ProposalOut | ProposalOutline:
    """Commit, then show the result."""
    db.commit()
    db.refresh(proposal)
    return present(db, user, proposal)
