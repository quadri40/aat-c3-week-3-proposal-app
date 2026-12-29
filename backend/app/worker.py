import logging
import signal
import threading

from app.config import get_settings
from app.db import SessionLocal
from app.errors import AppError, correlation_id
from app.logs import configure_logging
from app.models import Job
from app.services import jobs, proposals

log = logging.getLogger("worker")

RUN = {jobs.GENERATE: proposals.generate}
FAIL = {jobs.GENERATE: proposals.generation_failed}


def run_job(job: Job) -> None:
    correlation_id.set(job.correlation_id)
    log.info("job started", extra={"job_id": job.id, "kind": job.kind, "attempt": job.attempts})
    try:
        if job.attempts > get_settings().job_max_attempts:
            raise AppError(
                "WORKER_INTERRUPTED",
                "Generation was interrupted. Your details are saved. Try again.",
                status=500,
                stage="generation",
                retryable=True,
            )
        with SessionLocal() as db:
            RUN[job.kind](db, job)
        log.info("job finished", extra={"job_id": job.id})
    except AppError as error:
        log.warning("job failed", extra={"job_id": job.id, "code": error.code, "stage": error.stage})
        with SessionLocal() as db:
            FAIL[job.kind](db, job, error)
    except Exception:
        log.exception("job crashed", extra={"job_id": job.id})
        error = AppError(
            "INTERNAL_ERROR",
            "Something went wrong on our side. Your details are saved. Try again.",
            status=500,
            stage="generation",
            retryable=True,
        )
        with SessionLocal() as db:
            FAIL[job.kind](db, job, error)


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
    while not stop.is_set():
        try:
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
