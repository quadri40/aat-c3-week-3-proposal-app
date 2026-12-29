"""A small job queue in Postgres. A job commits in the same transaction as the change that needs it."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import correlation_id
from app.models import Job, JobStatus

GENERATE = "generate"


def enqueue(db: Session, kind: str, proposal_id: uuid.UUID, actor_id: uuid.UUID) -> Job:
    job = Job(kind=kind, proposal_id=proposal_id, actor_id=actor_id, correlation_id=correlation_id.get())
    db.add(job)
    return job


def claim(db: Session) -> Job | None:
    """Take the next job, including any whose worker died and let its lease run out."""
    now = datetime.now(UTC)
    job = db.scalar(
        select(Job)
        .where(
            or_(
                (Job.status == JobStatus.QUEUED) & (Job.run_after <= now),
                (Job.status == JobStatus.RUNNING) & (Job.locked_until < now),
            )
        )
        .order_by(Job.run_after)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if job is None:
        db.rollback()
        return None
    job.status = JobStatus.RUNNING
    job.attempts += 1
    job.lock_token = uuid.uuid4()
    job.locked_until = now + timedelta(seconds=get_settings().job_lease_seconds)
    db.commit()
    return job


def still_ours(db: Session, job_id: uuid.UUID, token: uuid.UUID | None) -> Job | None:
    """Lock the job for finishing, unless another worker has since taken it over."""
    return db.scalar(
        select(Job)
        .where(Job.id == job_id, Job.lock_token == token, Job.status == JobStatus.RUNNING)
        .with_for_update()
    )


def finish(job: Job, error_code: str | None = None) -> None:
    job.status = JobStatus.FAILED if error_code else JobStatus.DONE
    job.error_code = error_code
    job.locked_until = None
