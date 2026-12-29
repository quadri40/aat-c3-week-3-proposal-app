"""What every incoming webhook needs: proof of who sent it, and protection against repeats.

Signatures follow the Standard Webhooks format, which Resend also uses.
"""

import base64
import binascii
import hashlib
import hmac
import time

from pydantic import SecretStr
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import signing_key
from app.errors import AppError
from app.models import WebhookEvent

TOLERANCE_SECONDS = 300


def sign(key: bytes, body: bytes, event_id: str, timestamp: str) -> str:
    signed = f"{event_id}.{timestamp}.".encode() + body
    return "v1," + base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()


def verify(secret: SecretStr | None, body: bytes, event_id: str, timestamp: str, signatures: str) -> None:
    refused = AppError("WEBHOOK_REFUSED", "The signature isn't valid.", status=401, stage="webhook")
    if secret is None or not event_id or len(event_id) > 200 or not timestamp.isdecimal():
        raise refused
    if abs(time.time() - int(timestamp)) > TOLERANCE_SECONDS:
        raise refused
    try:
        expected = sign(signing_key(secret), body, event_id, timestamp).encode()
    except binascii.Error:
        raise refused from None
    if not any(hmac.compare_digest(given.encode(), expected) for given in signatures.split(" ")):
        raise refused


def first_time(db: Session, event_id: str) -> bool:
    """Remember this event. It is forgotten again if the caller rolls back."""
    added = insert(WebhookEvent).values(id=event_id).on_conflict_do_nothing().returning(WebhookEvent.id)
    return db.scalar(added) is not None
