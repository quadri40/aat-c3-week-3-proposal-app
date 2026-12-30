import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app import content, lifecycle, mail, pdf
from app.config import get_settings
from app.errors import AppError, stale_version
from app.models import Proposal, Role, Status, Submission, SubmissionState, User
from app.schemas import DecisionIn, ProposalOut, ProposalOutline
from app.services import documents, jobs, proposals
from app.services.access import (
    get_own,
    latest_content,
    latest_submission,
    lock_own,
    lock_readable,
    wrong_state,
)
from app.services.involvement import had_a_part, without_approver
from app.services.present import saved


def reopen(db: Session, proposal: Proposal, user: User) -> None:
    """Editing after approval cancels the approval. Does nothing in any other status."""
    if Status(proposal.status) not in lifecycle.REOPENED_BY_EDITING:
        return
    submission = latest_submission(db, proposal.id)
    if submission:
        submission.state = SubmissionState.CANCELLED
    lifecycle.transition(
        db,
        proposal,
        Status.IN_REVIEW,
        "approval.cancelled",
        actor_id=user.id,
        details={"submission_id": str(submission.id) if submission else None},
    )


def submit(
    db: Session, user: User, proposal_id: uuid.UUID, version: int, confirm_outdated: bool
) -> ProposalOut:
    proposal = get_own(db, user, proposal_id)
    if proposal.version != version:
        raise stale_version(str(proposal_id))
    latest = latest_content(db, proposal_id)
    if proposal.status != Status.IN_REVIEW or latest is None:
        raise wrong_state(proposal, "Only a proposal in review can be submitted.")
    intake = proposals.ready_intake(proposal)
    sections = latest.sections["items"]
    contact = get_settings().email_contact
    if problems := content.blockers(sections, proposal.checks, contact):
        raise AppError(
            "PROPOSAL_INCOMPLETE",
            "Finish these before submitting: " + " ".join(problems),
            status=422,
            stage="approval",
            proposal_id=str(proposal_id),
        )
    if latest.source_hash != content.source_fingerprint(intake) and not confirm_outdated:
        raise AppError(
            "DRAFT_MAY_BE_OUTDATED",
            "The details changed after this draft was written. Check that the text still matches them.",
            status=409,
            stage="approval",
            proposal_id=str(proposal_id),
        )
    mail.check_recipient(intake.client_email, str(proposal_id))
    today = datetime.now(UTC).date()
    valid_until = today + timedelta(days=intake.valid_days)
    document = documents.Document(
        company_name=intake.company_name,
        salesperson_name=intake.salesperson_name,
        document_date=today,
        sections=content.for_document(sections, valid_until),
    )
    db.commit()  # Don't hold a transaction open during the trial below.
    document.pdf()  # A trial, thrown away: problems should surface here, not when the client downloads.

    # Anything that changed meanwhile also changed the version, so this never locks text nobody tried.
    proposal = lock_own(db, user, proposal_id, version)
    submission = Submission(
        id=uuid.uuid4(),
        proposal_id=proposal_id,
        content_id=latest.id,
        document_date=document.document_date,
        document_hash=document.hash(),
        template_version=pdf.TEMPLATE_VERSION,
        recipient_email=intake.client_email,
        recipient_name=intake.client_name,
        company_name=intake.company_name,
        salesperson_name=intake.salesperson_name,
        contact_email=contact,
        valid_until=valid_until,
        submitted_by=user.id,
    )
    db.add(submission)
    proposal.failure = None
    lifecycle.transition(
        db,
        proposal,
        Status.PENDING_APPROVAL,
        "approval.requested",
        actor_id=user.id,
        details={
            "submission_id": str(submission.id),
            "content_number": latest.number,
            "content_hash": latest.content_hash,
            "document_hash": submission.document_hash,
            "template_version": submission.template_version,
        },
    )
    db.flush()
    stuck = without_approver(db, [proposal])
    jobs.enqueue(db, jobs.NOTIFY, proposal_id, user.id, {"about": "no_approver" if stuck else "submitted"})
    return saved(db, user, proposal)


def withdraw(db: Session, user: User, proposal_id: uuid.UUID, version: int) -> ProposalOut:
    """Also after approval, for an offer that ran out before it was sent."""
    proposal = lock_own(db, user, proposal_id, version)
    submission = latest_submission(db, proposal_id)
    if Status(proposal.status) in lifecycle.REOPENED_BY_EDITING:
        reopen(db, proposal, user)
        proposal.failure = None
        return saved(db, user, proposal)
    if proposal.status != Status.PENDING_APPROVAL or submission is None:
        raise wrong_state(proposal, "This proposal isn't waiting for approval.")
    submission.state = SubmissionState.WITHDRAWN
    lifecycle.transition(
        db,
        proposal,
        Status.IN_REVIEW,
        "approval.withdrawn",
        actor_id=user.id,
        details={"submission_id": str(submission.id)},
    )
    return saved(db, user, proposal)


def decide(
    db: Session, user: User, proposal_id: uuid.UUID, body: DecisionIn
) -> ProposalOut | ProposalOutline:
    if Role.APPROVER not in user.roles:
        raise AppError("FORBIDDEN", "Only approvers can do this.", status=403, stage="approval")
    proposal = lock_readable(db, user, proposal_id, body.version)
    submission = latest_submission(db, proposal_id)
    if (
        proposal.status != Status.PENDING_APPROVAL
        or submission is None
        or submission.id != body.submission_id
    ):
        raise wrong_state(proposal, "This request is no longer waiting for a decision.")
    if had_a_part(db, user, proposal):
        raise AppError(
            "SELF_APPROVAL",
            "You can't decide on a proposal you wrote or submitted. Ask another approver.",
            status=403,
            stage="approval",
            proposal_id=str(proposal_id),
        )
    if body.decision == "reject" and not body.comment:
        raise AppError(
            "COMMENT_REQUIRED",
            "Say what needs to change, so the salesperson can fix it.",
            status=422,
            stage="approval",
            proposal_id=str(proposal_id),
            fields=[{"field": "comment", "message": "Say what needs to change."}],
        )
    approved = body.decision == "approve"
    submission.state = SubmissionState.APPROVED if approved else SubmissionState.REJECTED
    submission.decided_by = user.id
    submission.decided_at = datetime.now(UTC)
    submission.comment = body.comment or None
    lifecycle.transition(
        db,
        proposal,
        Status.APPROVED if approved else Status.IN_REVIEW,
        "approval.approved" if approved else "approval.rejected",
        actor_id=user.id,
        details={
            "submission_id": str(submission.id),
            "document_hash": submission.document_hash,
            "template_version": submission.template_version,
        },
    )
    jobs.enqueue(db, jobs.NOTIFY, proposal_id, user.id, {"about": "approved" if approved else "rejected"})
    return saved(db, user, proposal)
