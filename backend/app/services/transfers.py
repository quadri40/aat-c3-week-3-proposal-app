"""A manager moves a proposal, with all its revisions, to another salesperson."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError, stale_version
from app.lifecycle import record
from app.models import ProposalTransfer, Role, Status, User
from app.schemas import ProposalOut, ProposalOutline, TransferIn
from app.services import jobs
from app.services.access import get_visible, lock_family
from app.services.involvement import family_id, without_approver
from app.services.present import saved
from app.services.role_requests import lock_people


def _problem(code: str, message: str, status: int = 409) -> AppError:
    return AppError(code, message, status=status, stage="transfer")


def new_owners(db: Session, manager: User, proposal_id: uuid.UUID) -> list[User]:
    """Everyone it could move to."""
    proposal = get_visible(db, manager, proposal_id)
    query = select(User).where(User.with_role(Role.SALESPERSON), User.is_active, User.id != proposal.owner_id)
    return list(db.scalars(query.order_by(User.name, User.id)))


def transfer(
    db: Session, manager: User, proposal_id: uuid.UUID, body: TransferIn
) -> ProposalOut | ProposalOutline:
    """Nothing else about it changes: its status, a request waiting for approval, and the client's links stay.

    What the client reads and replies to was locked when it was submitted, so that doesn't change either.
    """
    lock_people(db)  # So nobody is turned off, or stops selling, while they are being given work.
    db.refresh(manager)
    if not manager.is_active or Role.MANAGER not in manager.roles:
        raise _problem("FORBIDDEN", "Only managers can do this.", 403)
    to = db.get(User, body.to, populate_existing=True)
    if to is None or not to.is_active or Role.SALESPERSON not in to.roles:
        raise _problem("NOT_A_SALESPERSON", "Choose someone who is an active salesperson.", 422)
    family = lock_family(db, get_visible(db, manager, proposal_id))
    proposal = next(p for p in family if p.id == proposal_id)
    if proposal.version != body.version:
        raise stale_version(str(proposal_id))
    if proposal.owner_id == to.id:
        raise _problem("SAME_OWNER", "This proposal is already theirs.")

    before = proposal.owner_id
    db.add(ProposalTransfer(family_id=family_id(proposal), from_id=before, to_id=to.id, moved_by=manager.id))
    for each in family:
        each.owner_id = to.id
        # The date stays: nobody worked on it. The version still stops anyone saving over this unseen.
        each.version += 1
        details = {"from": str(before), "to": str(to.id)}
        record(db, "proposal.transferred", proposal_id=each.id, actor_id=manager.id, details=details)
    db.flush()
    jobs.enqueue(db, jobs.NOTIFY, proposal_id, manager.id, {"about": "given", "to": str(to.id)})
    jobs.enqueue(db, jobs.NOTIFY, proposal_id, manager.id, {"about": "taken", "to": str(before)})
    waiting = [p for p in family if p.status == Status.PENDING_APPROVAL]
    for stuck in without_approver(db, waiting):
        jobs.enqueue(db, jobs.NOTIFY, stuck, manager.id, {"about": "no_approver"})
    return saved(db, manager, proposal)
