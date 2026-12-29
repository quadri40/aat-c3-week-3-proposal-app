"""The client's private link: the delivery's ID plus a signature nobody else can make."""

import hashlib
import hmac
import uuid

from app.config import get_settings


def _sign(delivery_id: uuid.UUID) -> str:
    secret = get_settings().link_secret.get_secret_value().encode()
    return hmac.new(secret, b"proposal-link:" + delivery_id.bytes, hashlib.sha256).hexdigest()


def token(delivery_id: uuid.UUID) -> str:
    # Worked out from the ID, not stored, so every retry of an email carries the same link.
    return delivery_id.hex + _sign(delivery_id)


def url(delivery_id: uuid.UUID) -> str:
    return f"{get_settings().public_url.rstrip('/')}/p/{token(delivery_id)}"


def read(value: str) -> uuid.UUID | None:
    if len(value) != 96 or not value.isascii():
        return None
    try:
        delivery_id = uuid.UUID(hex=value[:32])
    except ValueError:
        return None
    return delivery_id if hmac.compare_digest(value, token(delivery_id)) else None
