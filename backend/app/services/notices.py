"""Emails to our own staff. A failed one never holds up a proposal."""

import logging
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import mail
from app.config import get_settings
from app.errors import AppError
from app.models import Job, Proposal, Role, User
from app.services import jobs

log = logging.getLogger(__name__)

SUBJECTS = {
    "received": "Notes from your call are ready",
    "submitted": "A proposal is waiting for approval",
    "approved": "Your proposal was approved and is ready to send",
    "rejected": "Your proposal needs changes",
    "failed": "Your proposal wasn't sent",
    "uncertain": "Check whether your proposal arrived",
    "bounced": "Your proposal email didn't reach the client",
}
MAX_ATTEMPTS = 5


def notify(db: Session, job: Job) -> None:
    proposal = db.get(Proposal, job.proposal_id)
    about = job.payload["about"]
    if proposal is None or get_settings().email_mode == "disabled":
        people = []
    elif about == "submitted":
        people = db.scalars(
            select(User).where(User.with_role(Role.APPROVER), User.is_active, User.id != proposal.owner_id)
        ).all()
    else:
        owner = db.get_one(User, proposal.owner_id)
        people = [owner] if owner.is_active else []
    link = f"{get_settings().public_url.rstrip('/')}/proposals/{job.proposal_id}"
    db.commit()

    again = None
    for person in people:
        if not mail.allowed(person.email):
            log.info("notice skipped, address not allowed", extra={"user_id": person.id})
            continue
        # No client details: the reader signs in to see them.
        reply = mail.get_mailer().send(
            mail.Message(
                to=person.email,
                subject=SUBJECTS[about],
                text=f"Hello {person.name},\n\n{SUBJECTS[about]}:\n{link}\n",
                key=f"notice-{job.id}-{person.id}",
                tags={"kind": "notice"},
            )
        )
        if reply.outcome in (mail.Outcome.NOT_SENT, mail.Outcome.UNKNOWN):
            again = reply.code or "unknown"
        elif reply.outcome == mail.Outcome.REFUSED:
            log.warning("notice refused", extra={"code": reply.code, "user_id": person.id})

    _finish(db, job, again)


def _finish(db: Session, job: Job, code: str | None) -> None:
    owned = jobs.still_ours(db, job.id, job.lock_token)
    if owned is None:
        db.rollback()
        return
    if code and job.attempts < MAX_ATTEMPTS:
        jobs.retry_later(owned, timedelta(minutes=job.attempts), code)
    else:
        jobs.finish(owned, code)
    db.commit()


def notice_failed(db: Session, job: Job, error: AppError) -> None:
    _finish(db, job, error.code)
