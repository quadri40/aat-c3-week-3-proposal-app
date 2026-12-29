import logging
import signal
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.errors import AppError, correlation_id
from app.logs import configure_logging
from app.models import Job
from app.services import delivery, extraction, files, housekeeping, jobs, notices, proposals, sections

log = logging.getLogger("worker")


@dataclass(frozen=True)
class Kind:
    run: Callable[[Session, Job], None]
    fail: Callable[[Session, Job, AppError], None]
    # Kinds without a limit decide for themselves when to stop.
    limited: bool = True


KINDS = {
    jobs.GENERATE: Kind(proposals.generate, proposals.generation_failed),
    jobs.REWRITE: Kind(sections.rewrite, sections.rewrite_failed),
    jobs.EXTRACT: Kind(extraction.extract, extraction.extraction_failed),
    jobs.READ_FILE: Kind(files.read, files.read_failed, limited=False),
    jobs.DELIVER: Kind(delivery.deliver, delivery.delivery_failed, limited=False),
    jobs.NOTIFY: Kind(notices.notify, notices.notice_failed, limited=False),
}
TIDY_EVERY_SECONDS = 3600


def run_job(job: Job) -> None:
    correlation_id.set(job.correlation_id)
    log.info("job started", extra={"job_id": job.id, "kind": job.kind, "attempt": job.attempts})
    kind = KINDS[job.kind]
    try:
        if kind.limited and job.attempts > get_settings().job_max_attempts:
            raise AppError(
                "WORKER_INTERRUPTED",
                "This was interrupted. Your work is saved. Try again.",
                status=500,
                stage=job.kind,
                retryable=True,
            )
        with SessionLocal() as db:
            kind.run(db, job)
        log.info("job finished", extra={"job_id": job.id})
    except AppError as error:
        log.warning("job failed", extra={"job_id": job.id, "code": error.code, "stage": error.stage})
        with SessionLocal() as db:
            kind.fail(db, job, error)
    except Exception:
        log.exception("job crashed", extra={"job_id": job.id})
        error = AppError(
            "INTERNAL_ERROR",
            "Something went wrong on our side. Your work is saved. Try again.",
            status=500,
            stage=job.kind,
            retryable=True,
        )
        with SessionLocal() as db:
            kind.fail(db, job, error)


def run_once() -> bool:
    with SessionLocal() as db:
        job = jobs.claim(db)
    if job is None:
        return False
    run_job(job)
    return True


def main() -> None:
    configure_logging()
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    log.info("worker started")
    tidied = float("-inf")
    while not stop.is_set():
        try:
            if time.monotonic() - tidied > TIDY_EVERY_SECONDS:
                tidied = time.monotonic()
                with SessionLocal() as db:
                    housekeeping.tidy(db)
                    files.fill_in_vectors(db)
            worked = run_once()
        except Exception:
            # Usually the database restarting. Keep the worker alive and try again.
            log.exception("worker loop error")
            worked = False
            stop.wait(5)
        if not worked:
            stop.wait(get_settings().worker_poll_seconds)
    log.info("worker stopped")


if __name__ == "__main__":
    main()
