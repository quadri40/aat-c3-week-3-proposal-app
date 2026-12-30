"""Emails to our own staff. A failed one never holds up a proposal."""

import logging
import uuid
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import mail
from app.config import get_settings
from app.errors import AppError
from app.models import Job, Proposal, Role, User
from app.services import jobs
from app.services.involvement import eligible_approvers

log = logging.getLogger(__name__)

SUBJECTS = {
    "received": "Notes from your call are ready",
    "submitted": "A proposal is waiting for approval",
    "approved": "Your proposal was approved and is ready to send",
    "rejected": "Your proposal needs changes",
    "failed": "Your proposal wasn't sent",
    "uncertain": "Check whether your proposal arrived",
    "bounced": "Your proposal email didn't reach the client",
    "given": "A manager moved a proposal to you",
    "taken": "A manager moved one of your proposals to someone else",
    "no_approver": "A proposal is waiting, and nobody can approve it",
    "role_requested": "A role is waiting for a manager to confirm",
    "role_confirmed": "A role you asked for was confirmed",
    "role_declined": "A role you asked for was declined",
    "role_removed": "Someone no longer has a role",
    "account_suspended": "A suspended account has proposals that need a new owner",
}
MAX_ATTEMPTS = 5


def _about_proposal(db: Session, job: Job) -> tuple[list[User], str]:
    proposal = db.get(Proposal, job.proposal_id)
    about = job.payload["about"]
    if proposal is None:
        return [], ""
    page = f"/proposals/{job.proposal_id}"
    if about == "submitted":
        people = eligible_approvers(db, proposal)
    elif about == "no_approver":
        people = db.scalars(select(User).where(User.with_role(Role.MANAGER), User.is_active))
    else:
        person = db.get_one(User, uuid.UUID(job.payload.get("to") or str(proposal.owner_id)))
        people = [person] if person.is_active else []
        if about == "taken":  # They can't open it any more.
            page = "/"
    # No client details: the reader signs in to see them.
    return list(people), f"{SUBJECTS[about]}:\n{_link(page)}"


def _about_person(db: Session, job: Job) -> tuple[list[User], str]:
    """To the admin who asked, or else to every manager who had no part in it."""
    about, to = job.payload["about"], job.payload["to"]
    subject_id = uuid.UUID(job.payload["user_id"])
    query = select(User).where(User.is_active)
    if to:
        query = query.where(User.id == uuid.UUID(to))
    else:
        query = query.where(User.with_role(Role.MANAGER), User.id.not_in((job.actor_id, subject_id)))
    pages = {"role_requested": "/role-requests", "role_removed": "/", "account_suspended": "/"}
    about_whom = [db.get_one(User, subject_id).name, *(role.capitalize() for role in job.payload["roles"])]
    words = f"{SUBJECTS[about]}: {', '.join(about_whom)}.\n{_link(pages.get(about, '/people'))}"
    return list(db.scalars(query)), words


def _link(path: str) -> str:
    return get_settings().public_url.rstrip("/") + path


def notify(db: Session, job: Job) -> None:
    about = job.payload["about"]
    people, words = (_about_person if "user_id" in job.payload else _about_proposal)(db, job)
    if get_settings().email_mode == "disabled":
        people = []
    db.commit()

    again = None
    for person in people:
        if not mail.allowed(person.email):
            log.info("notice skipped, address not allowed", extra={"user_id": person.id})
            continue
        reply = mail.get_mailer().send(
            mail.Message(
                to=person.email,
                subject=SUBJECTS[about],
                text=f"Hello {person.name},\n\n{words}\n",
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
