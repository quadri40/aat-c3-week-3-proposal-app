"""Who had a part in a proposal, and so can never approve it.

That is everyone who has owned it, or submitted any revision of it, even if it has since moved to someone
else. Revisions count as one family, named by the first proposal in it.
"""

import uuid
from collections.abc import Iterable

from sqlalchemy import func, select, union
from sqlalchemy.orm import Session

from app.models import Proposal, ProposalTransfer, Role, Submission, User

FAMILY = func.coalesce(Proposal.revision_of, Proposal.id)


def family_id(proposal: Proposal) -> uuid.UUID:
    return proposal.revision_of or proposal.id


def involved(db: Session, families: Iterable[uuid.UUID]) -> dict[uuid.UUID, set[uuid.UUID]]:
    families = set(families)
    # Everyone it ever moved to either owns it now or is the "from" of a later move.
    parts = union(
        select(FAMILY, Proposal.owner_id).where(FAMILY.in_(families)),
        select(FAMILY, Submission.submitted_by)
        .join(Submission, Submission.proposal_id == Proposal.id)
        .where(FAMILY.in_(families)),
        select(ProposalTransfer.family_id, ProposalTransfer.from_id).where(
            ProposalTransfer.family_id.in_(families)
        ),
    )
    people: dict[uuid.UUID, set[uuid.UUID]] = {family: set() for family in families}
    for family, person in db.execute(parts):
        people[family].add(person)
    return people


def had_a_part(db: Session, user: User, proposal: Proposal) -> bool:
    family = family_id(proposal)
    return user.id in involved(db, [family])[family]


def without_approver(db: Session, proposals: Iterable[Proposal]) -> set[uuid.UUID]:
    """Those that no active approver may decide on, by id."""
    proposals = list(proposals)
    if not proposals:
        return set()
    approvers = set(db.scalars(select(User.id).where(User.with_role(Role.APPROVER), User.is_active)))
    parts = involved(db, map(family_id, proposals))
    return {p.id for p in proposals if approvers <= parts[family_id(p)]}


def eligible_approvers(db: Session, proposal: Proposal) -> list[User]:
    family = family_id(proposal)
    query = select(User).where(
        User.with_role(Role.APPROVER), User.is_active, User.id.not_in(involved(db, [family])[family])
    )
    return list(db.scalars(query))
