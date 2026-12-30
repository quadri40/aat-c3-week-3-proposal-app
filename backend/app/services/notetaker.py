"""A transcript from a call notetaker becomes a draft for the salesperson who was on the call.

Nothing is sent to an AI here. The salesperson checks who the client is first, because those names are
what we hide.
"""

import uuid

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import lifecycle
from app.errors import AppError
from app.models import Proposal, Role, Status, User
from app.schemas import CallNotesEvent, Intake
from app.services import jobs, webhooks


def receive(db: Session, body: bytes, event_id: str) -> bool:
    """False when this event was already handled."""
    try:
        event = CallNotesEvent.model_validate_json(body)
    except ValidationError as exc:
        # Field names only: the values can be client details.
        errors = exc.errors(include_input=False, include_url=False, include_context=False)
        fields = [{"field": ".".join(map(str, e["loc"])) or "body", "message": e["msg"]} for e in errors[:10]]
        raise AppError(
            "WEBHOOK_INVALID",
            "Some of the details can't be used.",
            status=422,
            stage="webhook",
            fields=fields,
        ) from None
    owner = db.scalar(
        select(User).where(
            User.email == event.salesperson_email, User.with_role(Role.SALESPERSON), User.is_active
        )
    )
    if owner is None:
        # Not remembered as handled, so sending it again works once the account exists.
        raise AppError(
            "SALESPERSON_NOT_FOUND",
            "No active salesperson has this email address.",
            status=422,
            stage="webhook",
        )
    if not webhooks.first_time(db, f"call-notes:{event_id}"):
        db.rollback()
        return False
    intake = Intake(
        client_name=event.client_name,
        client_email=event.client_email,
        company_name=event.company_name,
        date_of_call=event.date_of_call,
        salesperson_name=owner.name,
    )
    proposal = Proposal(
        id=uuid.uuid4(),
        owner_id=owner.id,
        status=Status.DRAFT,
        intake=intake.model_dump(mode="json"),
        call_notes=event.transcript,
    )
    db.add(proposal)
    db.flush()
    lifecycle.record(db, "proposal.received", proposal_id=proposal.id, to_status=Status.DRAFT)
    jobs.enqueue(db, jobs.NOTIFY, proposal.id, None, {"about": "received"})
    db.commit()
    return True
