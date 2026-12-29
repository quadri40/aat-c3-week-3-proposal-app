from datetime import UTC, datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import LinkAccess, LoginFailure, UserSession, WebhookEvent


def tidy(db: Session) -> None:
    """Delete personal data and leftovers that are past their time."""
    now = datetime.now(UTC)
    db.execute(
        delete(LinkAccess).where(LinkAccess.at < now - timedelta(days=get_settings().link_access_days))
    )
    db.execute(delete(UserSession).where(UserSession.expires_at < now))
    db.execute(delete(LoginFailure).where(LoginFailure.at < now - timedelta(days=1)))
    db.execute(delete(WebhookEvent).where(WebhookEvent.at < now - timedelta(days=30)))
    db.commit()
