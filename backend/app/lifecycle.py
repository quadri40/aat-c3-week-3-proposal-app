"""The only place that may change a proposal's status."""

import uuid
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.errors import AppError, correlation_id
from app.models import AuditEntry, Proposal, Status

S = Status

ALLOWED: dict[Status, frozenset[Status]] = {
    S.DRAFT: frozenset({S.EXTRACTING, S.GENERATING}),
    S.EXTRACTING: frozenset({S.AWAITING_VERIFICATION, S.DRAFT}),
    S.AWAITING_VERIFICATION: frozenset({S.GENERATING, S.EXTRACTING}),
    # Also used while one section is rewritten; if that fails the draft is still good.
    S.GENERATING: frozenset({S.IN_REVIEW, S.GENERATION_FAILED}),
    S.GENERATION_FAILED: frozenset({S.GENERATING}),
    S.IN_REVIEW: frozenset({S.GENERATING, S.PENDING_APPROVAL}),
    S.PENDING_APPROVAL: frozenset({S.IN_REVIEW, S.APPROVED}),
    S.APPROVED: frozenset({S.IN_REVIEW, S.DELIVERING}),
    S.DELIVERING: frozenset({S.SENT, S.DELIVERY_FAILED, S.DELIVERY_UNCERTAIN}),
    S.DELIVERY_FAILED: frozenset({S.DELIVERING, S.IN_REVIEW}),
    S.DELIVERY_UNCERTAIN: frozenset({S.SENT, S.DELIVERING}),
    S.SENT: frozenset(),
}

# Editing here cancels the approval and returns the proposal to review.
REOPENED_BY_EDITING = frozenset({S.APPROVED, S.DELIVERY_FAILED})
# Details may change here. Everywhere else the content is in use, locked or final.
DETAILS_EDITABLE = (
    frozenset({S.DRAFT, S.AWAITING_VERIFICATION, S.GENERATION_FAILED, S.IN_REVIEW}) | REOPENED_BY_EDITING
)
SECTIONS_EDITABLE = frozenset({S.IN_REVIEW}) | REOPENED_BY_EDITING


def record(
    db: Session,
    event: str,
    *,
    proposal_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
    from_status: str | None = None,
    to_status: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Add an audit entry to the caller's transaction, so neither can commit without the other."""
    db.add(
        AuditEntry(
            event=event,
            proposal_id=proposal_id,
            actor_id=actor_id,
            from_status=from_status,
            to_status=to_status,
            correlation_id=correlation_id.get(),
            details=details or {},
        )
    )


def touch(proposal: Proposal) -> None:
    proposal.version += 1
    proposal.updated_at = func.now()


def transition(
    db: Session,
    proposal: Proposal,
    to: Status,
    event: str,
    *,
    actor_id: uuid.UUID | None,
    details: dict[str, Any] | None = None,
) -> None:
    """Move a proposal to a new status. The caller must hold the row lock."""
    current = Status(proposal.status)
    if to not in ALLOWED[current]:
        raise AppError(
            "INVALID_TRANSITION",
            f"This can't be done while the proposal is {current.replace('_', ' ').lower()}.",
            status=409,
            stage="lifecycle",
            proposal_id=str(proposal.id),
        )
    proposal.status = to
    touch(proposal)
    record(
        db,
        event,
        proposal_id=proposal.id,
        actor_id=actor_id,
        from_status=current,
        to_status=to,
        details=details,
    )
