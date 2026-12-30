"""What the client decided, as the salesperson heard it. For our own records only."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import lifecycle
from app.errors import AppError
from app.models import Outcome, Proposal, Status, User
from app.schemas import OutcomeIn, ProposalOut
from app.services.access import lock_own, wrong_state
from app.services.present import saved


def record(db: Session, user: User, proposal_id: uuid.UUID, body: OutcomeIn) -> ProposalOut:
    """Recording again corrects a mistake. An empty outcome means still waiting."""
    proposal = lock_own(db, user, proposal_id, body.version)
    if proposal.status != Status.SENT:
        raise wrong_state(proposal, "Only a sent proposal can have an outcome.")
    root = proposal.revision_of or proposal.id
    newer = select(Proposal.id).where(
        Proposal.revision_of == root, Proposal.revision > proposal.revision, Proposal.status == Status.SENT
    )
    if db.scalar(newer.limit(1)):
        raise wrong_state(proposal, "A later revision was sent. Record the outcome on that one.")
    if body.outcome == Outcome.LOST and not body.reason:
        raise AppError(
            "REASON_REQUIRED",
            "Say briefly why it was lost.",
            status=422,
            stage="outcome",
            proposal_id=str(proposal_id),
            fields=[{"field": "reason", "message": "Say briefly why it was lost."}],
        )
    proposal.outcome = body.outcome
    proposal.outcome_reason = (body.reason or None) if body.outcome else None
    proposal.outcome_at = datetime.now(UTC) if body.outcome else None
    lifecycle.touch(proposal)
    # Not the reason: it can hold client details, and the log is permanent.
    lifecycle.record(
        db, "outcome.recorded", proposal_id=proposal.id, actor_id=user.id, details={"outcome": body.outcome}
    )
    return saved(db, user, proposal)
