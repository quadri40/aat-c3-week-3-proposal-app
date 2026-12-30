"""Emails the approved proposal's link to the client, once, whatever fails along the way."""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import lifecycle, links, mail
from app.config import get_settings
from app.errors import AppError, not_found
from app.models import (
    Delivery,
    DeliveryState,
    Job,
    Proposal,
    ProposalContent,
    ProposalMask,
    Role,
    Status,
    Submission,
    SubmissionState,
    User,
)
from app.schemas import ProposalOut, ProposalOutline
from app.services import files, jobs
from app.services.access import (
    get_own,
    latest_content,
    latest_submission,
    lock_any,
    lock_family,
    lock_for_worker,
    lock_own,
    wrong_state,
)
from app.services.involvement import family_id
from app.services.present import saved

log = logging.getLogger(__name__)

BACKOFF = [timedelta(seconds=30), timedelta(minutes=2), timedelta(minutes=10), timedelta(minutes=30)]


def _latest(db: Session, proposal_id: uuid.UUID) -> Delivery | None:
    return db.scalar(
        select(Delivery)
        .where(Delivery.proposal_id == proposal_id)
        .order_by(Delivery.created_at.desc(), Delivery.number.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )


def _start(db: Session, proposal: Proposal, submission: Submission, user: User, event: str) -> None:
    if not submission.contact_email:
        raise AppError(
            "CONTACT_MISSING",
            "This was submitted without a contact address for replies. Take it back, then submit it again.",
            status=409,
            stage="delivery",
            proposal_id=str(proposal.id),
        )
    mailer = mail.get_mailer()
    mail.check_recipient(submission.recipient_email, str(proposal.id))
    used = db.scalar(select(func.max(Delivery.number)).where(Delivery.submission_id == submission.id)) or 0
    delivery = Delivery(
        id=uuid.uuid4(),
        proposal_id=proposal.id,
        submission_id=submission.id,
        number=used + 1,
        provider=mailer.name,
        link_expires_at=datetime.now(UTC) + timedelta(days=get_settings().link_days),
        created_by=user.id,
    )
    db.add(delivery)
    proposal.failure = None
    lifecycle.transition(
        db,
        proposal,
        Status.DELIVERING,
        event,
        actor_id=user.id,
        details={
            "delivery_id": str(delivery.id),
            "submission_id": str(submission.id),
            "document_hash": submission.document_hash,
        },
    )
    jobs.enqueue(db, jobs.DELIVER, proposal.id, user.id, {"delivery_id": str(delivery.id)})


def send(db: Session, user: User, proposal_id: uuid.UUID, version: int) -> ProposalOut:
    proposal = lock_own(db, user, proposal_id, version)
    submission = latest_submission(db, proposal_id)
    if (
        proposal.status not in (Status.APPROVED, Status.DELIVERY_FAILED)
        or submission is None
        or submission.state != SubmissionState.APPROVED
    ):
        raise wrong_state(proposal, "Only an approved proposal can be sent.")
    if submission.valid_until and submission.valid_until < datetime.now(UTC).date():
        raise AppError(
            "OFFER_EXPIRED",
            "This offer's end date has passed. Take it back, then submit it again for a new date.",
            status=409,
            stage="delivery",
            proposal_id=str(proposal_id),
        )
    _start(db, proposal, submission, user, "delivery.requested")
    return saved(db, user, proposal)


def resolve(db: Session, user: User, proposal_id: uuid.UUID, version: int, outcome: str) -> ProposalOut:
    """A person has checked what we couldn't find out."""
    proposal = lock_own(db, user, proposal_id, version)
    submission, delivery = latest_submission(db, proposal_id), _latest(db, proposal_id)
    if proposal.status != Status.DELIVERY_UNCERTAIN or submission is None or delivery is None:
        raise wrong_state(proposal, "This delivery is already settled.")
    if outcome == "resend":
        _start(db, proposal, submission, user, "delivery.resent_by_person")
    else:
        delivery.state = DeliveryState.ACCEPTED
        delivery.accepted_at = datetime.now(UTC)
        proposal.failure = None
        lifecycle.transition(
            db,
            proposal,
            Status.SENT,
            "delivery.confirmed_by_person",
            actor_id=user.id,
            details={"delivery_id": str(delivery.id)},
        )
    return saved(db, user, proposal)


def message(delivery: Delivery, submission: Submission) -> mail.Message:
    expires, offer_ends = delivery.link_expires_at, submission.valid_until
    offer = f"The offer is open until {offer_ends.day} {offer_ends:%B %Y}.\n" if offer_ends else ""
    return mail.Message(
        to=submission.recipient_email,
        subject=f"Your proposal from Koya Talent for {submission.company_name}",
        text=(
            f"Hello {submission.recipient_name},\n\n"
            f"Your proposal from Koya Talent is ready:\n{links.url(delivery.id)}\n\n"
            f"{offer}The link is private to you and works until {expires.day} {expires:%B %Y}.\n\n"
            f"{submission.salesperson_name}\nKoya Talent\n"
        ),
        key=f"delivery-{delivery.id}",
        tags={"delivery_id": str(delivery.id)},
        reply_to=submission.contact_email,
    )


def mark_accepted(
    db: Session, proposal: Proposal, delivery: Delivery, email_id: str | None, source: str
) -> None:
    """The provider has it. The caller holds the proposal lock."""
    delivery.state = DeliveryState.ACCEPTED
    delivery.provider_email_id = email_id or delivery.provider_email_id
    delivery.accepted_at = delivery.accepted_at or datetime.now(UTC)
    delivery.error_code = None
    if proposal.status in (Status.DELIVERING, Status.DELIVERY_UNCERTAIN):
        proposal.failure = None
        lifecycle.transition(
            db,
            proposal,
            Status.SENT,
            "delivery.accepted",
            actor_id=None,
            details={"delivery_id": str(delivery.id), "email_id": email_id, "learned_from": source},
        )


def _settle(db: Session, proposal: Proposal, delivery: Delivery, code: str) -> None:
    """Give up: failed if it certainly wasn't sent, otherwise uncertain."""
    uncertain = delivery.maybe_sent
    delivery.state = DeliveryState.UNCERTAIN if uncertain else DeliveryState.FAILED
    delivery.error_code = code
    error = AppError(
        "DELIVERY_UNCERTAIN" if uncertain else "DELIVERY_FAILED",
        "We can't tell whether the email reached the client. Check with them before sending it again."
        if uncertain
        else "The email wasn't sent. The approved proposal is safe, and you can try again.",
        stage="delivery",
        retryable=not uncertain,
        proposal_id=str(proposal.id),
    )
    if proposal.status == Status.DELIVERING:
        proposal.failure = error.envelope()["error"]
        lifecycle.transition(
            db,
            proposal,
            Status.DELIVERY_UNCERTAIN if uncertain else Status.DELIVERY_FAILED,
            "delivery.uncertain" if uncertain else "delivery.failed",
            actor_id=None,
            details={"delivery_id": str(delivery.id), "code": code},
        )
        jobs.enqueue(db, jobs.NOTIFY, proposal.id, None, {"about": "uncertain" if uncertain else "failed"})


def _open(db: Session, job: Job) -> tuple[Job, Proposal, Delivery] | None:
    """Lock everything the job needs, unless it is no longer ours or already settled."""
    proposal = lock_for_worker(db, job.proposal_id)
    owned = jobs.still_ours(db, job.id, job.lock_token)
    delivery = db.get(Delivery, uuid.UUID(job.payload["delivery_id"]), populate_existing=True)
    if proposal is None or owned is None or delivery is None:
        db.rollback()
        return None
    if delivery.state != DeliveryState.SENDING:  # A webhook got here first.
        jobs.finish(owned)
        db.commit()
        return None
    return owned, proposal, delivery


def _expired(delivery: Delivery) -> bool:
    limit = timedelta(hours=get_settings().delivery_retry_hours)
    return bool(delivery.first_attempt_at and datetime.now(UTC) - delivery.first_attempt_at > limit)


def deliver(db: Session, job: Job) -> None:
    opened = _open(db, job)
    if opened is None:
        return
    owned, proposal, delivery = opened
    if _expired(delivery):
        # Past this point the provider may have forgotten the key and would send a second copy.
        _settle(db, proposal, delivery, delivery.error_code or "retry_window_over")
        jobs.finish(owned, "retry_window_over")
        db.commit()
        return
    submission = db.get_one(Submission, delivery.submission_id)
    maybe_before = delivery.maybe_sent
    delivery.first_attempt_at = delivery.first_attempt_at or datetime.now(UTC)
    delivery.maybe_sent = True  # Saved before the call, so a crash during it is never read as "not sent".
    email = message(delivery, submission)
    db.commit()

    reply = mail.get_mailer().send(email)

    opened = _open(db, job)
    if opened is None:
        return
    owned, proposal, delivery = opened
    code = reply.code or "unknown"
    if reply.outcome == mail.Outcome.ACCEPTED:
        mark_accepted(db, proposal, delivery, reply.email_id, "reply")
        jobs.finish(owned)
    else:
        # A definite "no" now says nothing about an earlier attempt we never heard back from.
        delivery.maybe_sent = maybe_before or reply.outcome == mail.Outcome.UNKNOWN
        delivery.error_code = code
        if reply.outcome == mail.Outcome.REFUSED or code == "invalid_idempotent_request":
            _settle(db, proposal, delivery, code)
            jobs.finish(owned, code)
        else:
            jobs.retry_later(owned, BACKOFF[min(job.attempts, len(BACKOFF)) - 1], code)
    log.info("delivery attempt", extra={"delivery_id": delivery.id, "outcome": reply.outcome, "code": code})
    db.commit()


def delivery_failed(db: Session, job: Job, error: AppError) -> None:
    """Something broke on our side. Try again until the window closes, like any other failure."""
    opened = _open(db, job)
    if opened is None:
        return
    owned, proposal, delivery = opened
    if _expired(delivery) or job.attempts >= 40:
        _settle(db, proposal, delivery, error.code)
        jobs.finish(owned, error.code)
    else:
        jobs.retry_later(owned, BACKOFF[min(job.attempts, len(BACKOFF)) - 1], error.code)
    db.commit()


def revoke_link(
    db: Session, user: User, proposal_id: uuid.UUID, version: int, delivery_id: uuid.UUID
) -> ProposalOut | ProposalOutline:
    """The owner, or any manager."""
    lock = lock_any if Role.MANAGER in user.roles else lock_own
    proposal = lock(db, user, proposal_id, version)
    delivery = db.get(Delivery, delivery_id)
    if delivery is None or delivery.proposal_id != proposal.id:
        raise not_found()
    if delivery.link_revoked_at is None:
        delivery.link_revoked_at = datetime.now(UTC)
        lifecycle.touch(proposal)
        lifecycle.record(
            db,
            "link.revoked",
            proposal_id=proposal.id,
            actor_id=user.id,
            details={"delivery_id": str(delivery.id)},
        )
    return saved(db, user, proposal)


def revise(db: Session, user: User, proposal_id: uuid.UUID, version: int) -> ProposalOut:
    """A sent proposal never changes. This starts a new one from the same text."""
    family = lock_family(db, get_own(db, user, proposal_id))
    sent = lock_own(db, user, proposal_id, version)  # Again, in case it moved to someone else meanwhile.
    latest = latest_content(db, proposal_id)
    if sent.status != Status.SENT or latest is None:
        raise wrong_state(sent, "Only a sent proposal can be revised.")
    started = next((p for p in family if p.status != Status.SENT), None)
    if started:  # Pressing the button twice opens the same revision.
        return saved(db, user, started)
    new = Proposal(
        id=uuid.uuid4(),
        owner_id=sent.owner_id,
        status=Status.IN_REVIEW,
        intake=sent.intake,
        revision_of=family_id(sent),
        revision=max(p.revision for p in family) + 1,
    )
    db.add(new)
    db.flush()
    db.add(
        ProposalContent(
            proposal_id=new.id,
            number=1,
            sections=latest.sections,
            missing_information=latest.missing_information,
            content_hash=latest.content_hash,
            source_hash=latest.source_hash,
            change="copied",
            provider=latest.provider,
            model=latest.model,
            prompt_version=latest.prompt_version,
            used_fallback=latest.used_fallback,
            sources=latest.sources,
        )
    )
    files.copy_all(db, sent.id, new.id)
    mask = db.get(ProposalMask, sent.id)
    if mask:
        db.add(ProposalMask(proposal_id=new.id, mapping=mask.mapping))
    lifecycle.record(
        db,
        "revision.created",
        proposal_id=new.id,
        actor_id=user.id,
        to_status=Status.IN_REVIEW,
        details={"from_proposal_id": str(sent.id), "revision": new.revision},
    )
    return saved(db, user, new)
