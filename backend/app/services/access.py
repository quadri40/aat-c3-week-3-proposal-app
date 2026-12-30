"""Who can see a proposal, and how to lock it for a change."""

import uuid
from typing import TypeVar

from pydantic import ValidationError
from sqlalchemy import ColumnElement, Select, false, or_, select
from sqlalchemy.orm import Session

from app.errors import AppError, not_found, stale_version
from app.models import Proposal, ProposalContent, Role, Status, Submission, User
from app.schemas import Intake

T = TypeVar("T", bound=Intake)

# What an approver may open. Drafts stay private to their owner.
APPROVER_VISIBLE = (
    Status.PENDING_APPROVAL,
    Status.APPROVED,
    Status.DELIVERING,
    Status.DELIVERY_FAILED,
    Status.DELIVERY_UNCERTAIN,
    Status.SENT,
)


def owns(user: User, proposal: Proposal) -> bool:
    return Role.SALESPERSON in user.roles and proposal.owner_id == user.id


def _own(user: User) -> ColumnElement[bool]:
    return Proposal.owner_id == user.id if Role.SALESPERSON in user.roles else false()


def visible(user: User) -> Select[tuple[Proposal]]:
    """What they may read through any of their roles. Changing one needs `lock_own`: seeing isn't owning."""
    submitted = Proposal.status.in_(APPROVER_VISIBLE) if Role.APPROVER in user.roles else false()
    return select(Proposal).where(or_(_own(user), submitted))


def _found(proposal: Proposal | None) -> Proposal:
    if proposal is None:
        raise not_found()
    return proposal


def get_visible(db: Session, user: User, proposal_id: uuid.UUID) -> Proposal:
    return _found(db.scalar(visible(user).where(Proposal.id == proposal_id)))


def get_own(db: Session, user: User, proposal_id: uuid.UUID) -> Proposal:
    return _found(db.scalar(select(Proposal).where(_own(user), Proposal.id == proposal_id)))


def _locked(db: Session, query: Select[tuple[Proposal]], version: int | None) -> Proposal:
    proposal = _found(db.scalar(query.with_for_update().execution_options(populate_existing=True)))
    if version is not None and proposal.version != version:
        raise stale_version(str(proposal.id))
    return proposal


def lock_own(db: Session, user: User, proposal_id: uuid.UUID, version: int | None = None) -> Proposal:
    """Leave the version out only for changes that can't overwrite someone else's, such as adding a file."""
    return _locked(db, select(Proposal).where(_own(user), Proposal.id == proposal_id), version)


def lock_visible(db: Session, user: User, proposal_id: uuid.UUID, version: int) -> Proposal:
    return _locked(db, visible(user).where(Proposal.id == proposal_id), version)


def lock_for_worker(db: Session, proposal_id: uuid.UUID) -> Proposal | None:
    return db.scalar(
        select(Proposal)
        .where(Proposal.id == proposal_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def latest_content(db: Session, proposal_id: uuid.UUID) -> ProposalContent | None:
    return db.scalar(
        select(ProposalContent)
        .where(ProposalContent.proposal_id == proposal_id)
        .order_by(ProposalContent.number.desc())
        .limit(1)
    )


def latest_submission(db: Session, proposal_id: uuid.UUID) -> Submission | None:
    return db.scalar(
        select(Submission)
        .where(Submission.proposal_id == proposal_id)
        .order_by(Submission.created_at.desc(), Submission.id)
        .limit(1)
    )


def require_details(proposal: Proposal, model: type[T], message: str, hint: str) -> T:
    try:
        return model.model_validate(proposal.intake)
    except ValidationError as exc:
        fields = []
        for error in exc.errors(include_input=False, include_url=False):
            name = str(error["loc"][0])
            blank = not proposal.intake.get(name)
            fields.append({"field": name, "message": hint if blank else "This doesn't look right. Check it."})
        raise AppError(
            "INTAKE_INCOMPLETE",
            message,
            status=422,
            stage="intake",
            proposal_id=str(proposal.id),
            fields=fields,
        ) from None


def wrong_state(proposal: Proposal, message: str) -> AppError:
    return AppError("PROPOSAL_LOCKED", message, status=409, stage="lifecycle", proposal_id=str(proposal.id))
