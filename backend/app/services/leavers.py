"""What someone leaves behind: proposals not sent yet, and client links that still work.

A manager has to move or close these before the account can be turned off, or stop being a salesperson's.
"""

import uuid

from sqlalchemy import and_, exists, func, not_, or_, select
from sqlalchemy.orm import Session

from app.models import Delivery, DeliveryState, Proposal, Role, Status, User

# The same rule as `present.link_active`, for queries. Any attempt counts, not only the latest.
_LIVE_LINK = exists().where(
    Delivery.proposal_id == Proposal.id,
    Delivery.state != DeliveryState.FAILED,
    Delivery.link_revoked_at.is_(None),
    Delivery.link_expires_at > func.now(),
)
_UNFINISHED = or_(Proposal.status != Status.SENT, _LIVE_LINK)


def has_unfinished(db: Session, person: User) -> bool:
    query = select(Proposal.id).where(Proposal.owner_id == person.id, _UNFINISHED)
    return db.scalar(query.limit(1)) is not None


def without_owner(db: Session) -> set[uuid.UUID]:
    """Unfinished proposals whose owner can't work on them."""
    can_work = and_(User.is_active, User.with_role(Role.SALESPERSON))
    query = select(Proposal.id).join(User, User.id == Proposal.owner_id)
    return set(db.scalars(query.where(_UNFINISHED, not_(can_work))))
