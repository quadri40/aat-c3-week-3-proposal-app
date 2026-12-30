"""Turns a proposal into what one particular user sees."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import content, lifecycle
from app.config import get_settings
from app.models import Delivery, DeliveryState, Proposal, Role, Status, Submission, SubmissionState, User
from app.schemas import CheckOut, ContentOut, DeliveryOut, Intake, OutcomeOut, ProposalOut, SubmissionOut
from app.services import files
from app.services.access import latest_content, latest_submission, owns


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


def present(db: Session, user: User, proposal: Proposal) -> ProposalOut:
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
        submission=SubmissionOut(
            id=shown.id,
            state=shown.state,
            recipient_email=shown.recipient_email,
            contact_email=shown.contact_email,
            submitted_at=shown.created_at,
            decided_by=names.get(shown.decided_by) if shown.decided_by else None,
            decided_at=shown.decided_at,
            comment=shown.comment,
            valid_until=shown.valid_until,
        )
        if shown
        else None,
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


def saved(db: Session, user: User, proposal: Proposal) -> ProposalOut:
    """Commit, then show the result."""
    db.commit()
    db.refresh(proposal)
    return present(db, user, proposal)
