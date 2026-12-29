"""Circuit breaker: after several failures in a row, leave a provider alone for a while.

Kept in the database so that every worker agrees and an admin can see it.
"""

import logging
from datetime import timedelta

from sqlalchemy import case, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import ProviderHealth

log = logging.getLogger(__name__)


def paused(db: Session, provider: str) -> bool:
    return bool(
        db.scalar(
            select(ProviderHealth.provider).where(
                ProviderHealth.provider == provider, ProviderHealth.paused_until > func.now()
            )
        )
    )


def failed(db: Session, provider: str, code: str) -> None:
    """The count stays high after a pause, so one more failure pauses it again at once."""
    settings = get_settings()
    until = func.now() + timedelta(minutes=settings.llm_breaker_minutes)
    failures = ProviderHealth.failures + 1
    limit = settings.llm_breaker_failures
    row = db.execute(
        insert(ProviderHealth)
        .values(provider=provider, failures=1, last_error=code, paused_until=until if limit <= 1 else None)
        .on_conflict_do_update(
            index_elements=[ProviderHealth.provider],
            set_={
                "failures": failures,
                "last_error": code,
                "at": func.now(),
                "paused_until": case((failures >= limit, until), else_=None),
            },
        )
        .returning(ProviderHealth.failures, ProviderHealth.paused_until)
    ).one()
    db.commit()
    if row.paused_until:
        log.error("provider paused", extra={"provider": provider, "failures": row.failures, "code": code})


def worked(db: Session, provider: str) -> None:
    if db.execute(delete(ProviderHealth).where(ProviderHealth.provider == provider)).rowcount:
        log.info("provider working again", extra={"provider": provider})
    db.commit()
