"""Who can see a proposal, and how to lock it for a change."""

import uuid
from typing import TypeVar

from pydantic import ValidationError
from sqlalchemy import ColumnElement, Select, and_, exists, false, or_, select, true
from sqlalchemy.orm import Session

from app.errors import AppError, not_found, stale_version
from app.models import Proposal, ProposalContent, Role, Status, Submission, User
from app.schemas import Intake

T = TypeVar("T", bound=Intake)

# From being submitted on. Approvers and managers may read these in full.
SUBMITTED = (
    Status.PENDING_APPROVAL,
    Status.APPROVED,
    Status.DELIVERING,
    Status.DELIVERY_FAILED,
    Status.DELIVERY_UNCERTAIN,
    Status.SENT,
)
REVIEWERS = frozenset({Role.APPROVER, Role.MANAGER})
Condition = ColumnElement[bool]


def owns(user: User, proposal: Proposal) -> bool:
    return Role.SALESPERSON in user.roles and proposal.owner_id == user.id


def _own(user: User) -> Condition:
    return Proposal.owner_id == user.id if Role.SALESPERSON in user.roles else false()


def reads_all(user: User, proposal: Proposal) -> bool:
    """Whether they get the whole proposal. The same rule as `_readable`, for one already loaded."""
    return owns(user, proposal) or (
        not REVIEWERS.isdisjoint(user.roles) and Status(proposal.status) in SUBMITTED
    )


def _readable(user: User) -> Condition:
    reviewed = false() if REVIEWERS.isdisjoint(user.roles) else Proposal.status.in_(SUBMITTED)
    return or_(_own(user), reviewed)


def visible(user: User, live: Condition | None = None, locked: Condition | None = None) -> Select:
    """Every proposal they may know about. Some only in outline: ask `reads_all` before showing one.

    Managers know about all of them. An approver keeps those they decided on that went back to the owner,
    and of these only the submitted version, so a search has to look there too: `live` narrows by the
    proposal as it is now, `locked` by that version.
    """
    known = true() if Role.MANAGER in user.roles else _readable(user)
    decided = false()
    if Role.APPROVER in user.roles:
        decided = exists().where(
            Submission.proposal_id == Proposal.id,
            Submission.decided_by == user.id,
            true() if locked is None else locked,
        ) & Proposal.status.not_in(SUBMITTED)
    return select(Proposal).where(or_(and_(known, true() if live is None else live), decided))


def decided_version(db: Session, user: User, proposal: Proposal) -> Submission | None:
    """What they may still read of a proposal that went back to its owner: the last version decided on.

    For an approver who isn't a manager, that is the last one they decided on themselves.
    """
    if REVIEWERS.isdisjoint(user.roles):
        return None
    query = select(Submission).where(
        Submission.proposal_id == proposal.id, Submission.decided_by.is_not(None)
    )
    if Role.MANAGER not in user.roles:
        query = query.where(Submission.decided_by == user.id)
    return db.scalar(query.order_by(Submission.created_at.desc(), Submission.id).limit(1))


def _found(proposal: Proposal | None) -> Proposal:
    if proposal is None:
        raise not_found()
    return proposal


def get_visible(db: Session, user: User, proposal_id: uuid.UUID) -> Proposal:
    """Maybe only in outline: ask `reads_all` before showing any of it."""
    return _found(db.scalar(visible(user).where(Proposal.id == proposal_id)))


def get_readable(db: Session, user: User, proposal_id: uuid.UUID) -> Proposal:
    return _found(db.scalar(select(Proposal).where(_readable(user), Proposal.id == proposal_id)))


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


def lock_readable(db: Session, user: User, proposal_id: uuid.UUID, version: int) -> Proposal:
    return _locked(db, select(Proposal).where(_readable(user), Proposal.id == proposal_id), version)


def lock_any(db: Session, manager: User, proposal_id: uuid.UUID, version: int) -> Proposal:
    """For the few things a manager may do to somebody else's."""
    if Role.MANAGER not in manager.roles:
        raise not_found()
    return _locked(db, select(Proposal).where(Proposal.id == proposal_id), version)


def lock_family(db: Session, proposal: Proposal) -> list[Proposal]:
    """Every revision. The first is always locked before the rest, so two callers can't block each other."""
    root_id = proposal.revision_of or proposal.id
    db.scalar(select(Proposal.id).where(Proposal.id == root_id).with_for_update())
    family = select(Proposal).where((Proposal.id == root_id) | (Proposal.revision_of == root_id))
    query = family.order_by(Proposal.revision, Proposal.id).with_for_update()
    return list(db.scalars(query.execution_options(populate_existing=True)))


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
