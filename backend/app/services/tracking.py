"""What happens after sending: the client's page, its access log, and the provider's webhooks."""

import base64
import binascii
import hashlib
import hmac
import ipaddress
import json
import logging
import re
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import lifecycle, links
from app.config import get_settings
from app.errors import AppError
from app.models import Delivery, DeliveryState, LinkAccess, Submission, User, WebhookEvent
from app.services import delivery as deliveries
from app.services import documents, jobs
from app.services.access import get_visible, lock_for_worker

log = logging.getLogger(__name__)

WEBHOOK_TOLERANCE_SECONDS = 300


def _browser(agent: str) -> str:
    if not agent or re.search(r"bot|crawl|spider|scan|preview|python|curl|wget|http", agent, re.I):
        return "Automated"
    names = (
        ("Edg", "Edge"),
        ("Firefox", "Firefox"),
        ("Chrome", "Chrome"),
        ("CriOS", "Chrome"),
        ("Safari", "Safari"),
    )
    name = next((label for mark, label in names if mark in agent), "Other")
    return f"{name}, {'mobile' if re.search(r'Mobi|Android|iPhone|iPad', agent) else 'desktop'}"


def short_ip(value: str) -> str:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return "unknown"
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    prefix = 24 if address.version == 4 else 48
    return str(ipaddress.ip_network(f"{address}/{prefix}", strict=False))


def open_link(db: Session, token: str, kind: str, agent: str, ip: str) -> tuple[Delivery, documents.Document]:
    delivery_id = links.read(token)
    delivery = db.get(Delivery, delivery_id) if delivery_id else None
    if delivery is None or delivery.state == DeliveryState.FAILED or delivery.link_revoked_at:
        raise AppError("LINK_NOT_ACTIVE", "This link doesn't work.", status=404, stage="client_link")
    if delivery.link_expires_at <= datetime.now(UTC):
        raise AppError("LINK_EXPIRED", "This link has expired.", status=410, stage="client_link")
    if kind == "download":
        _count_download(db, delivery.id)
    document = documents.load(db, db.get_one(Submission, delivery.submission_id))
    seen = {"delivery_id": delivery.id, "kind": kind, "browser": _browser(agent), "ip": short_ip(ip)}
    # Reloading over and over makes one entry a minute, not thousands. Downloads are limited anyway.
    recent = select(LinkAccess.id).filter_by(**seen).where(LinkAccess.at > func.now() - timedelta(minutes=1))
    if kind == "download" or not db.scalar(recent.limit(1)):
        db.add(LinkAccess(**seen))
    db.commit()
    return delivery, document


def _count_download(db: Session, delivery_id: uuid.UUID) -> None:
    """Making a PDF takes about a second of work, and anyone with the link can ask for one."""
    settings = get_settings()
    # Locked until the visit is saved, so requests arriving together are counted one by one.
    db.scalar(select(Delivery.id).where(Delivery.id == delivery_id).with_for_update())
    window = func.now() - timedelta(minutes=settings.link_download_window_minutes)
    used = db.scalar(
        select(func.count())
        .select_from(LinkAccess)
        .where(LinkAccess.delivery_id == delivery_id, LinkAccess.kind == "download", LinkAccess.at > window)
    )
    if used >= settings.link_downloads_per_window:
        raise AppError(
            "TOO_MANY_DOWNLOADS",
            "This proposal was downloaded many times just now. Wait a few minutes, then try again.",
            status=429,
            stage="client_link",
            retryable=True,
        )


def accesses(db: Session, user: User, proposal_id: uuid.UUID) -> list[LinkAccess]:
    get_visible(db, user, proposal_id)
    return list(
        db.scalars(
            select(LinkAccess)
            .join(Delivery, Delivery.id == LinkAccess.delivery_id)
            .where(Delivery.proposal_id == proposal_id)
            .order_by(LinkAccess.at.desc())
            .limit(100)
        )
    )


def verify(body: bytes, event_id: str, timestamp: str, signatures: str) -> None:
    secret = get_settings().resend_webhook_secret
    refused = AppError("WEBHOOK_REFUSED", "The signature isn't valid.", status=401, stage="webhook")
    if secret is None or not event_id or not timestamp.isdecimal():
        raise refused
    if abs(time.time() - int(timestamp)) > WEBHOOK_TOLERANCE_SECONDS:
        raise refused
    try:
        key = base64.b64decode(secret.get_secret_value().removeprefix("whsec_"))
    except binascii.Error:
        raise refused from None
    signed = f"{event_id}.{timestamp}.".encode() + body
    expected = b"v1," + base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest())
    if not any(hmac.compare_digest(given.encode(), expected) for given in signatures.split(" ")):
        raise refused


EVENTS = {
    "email.sent": "accepted",
    "email.delivered": "delivered",
    "email.delivery_delayed": "delayed",
    "email.bounced": "bounced",
    "email.complained": "complained",
    "email.failed": "failed",
}
NEEDS_ATTENTION = {"bounced", "complained", "failed"}


def _delivery_for(db: Session, data: dict[str, Any]) -> uuid.UUID | None:
    """Our own tag first: the event can arrive before we have saved the provider's ID."""
    tags = data.get("tags")
    tag = tags.get("delivery_id") if isinstance(tags, dict) else None
    try:
        if isinstance(tag, str) and (found := db.get(Delivery, uuid.UUID(tag))):
            return found.id
    except ValueError:
        pass
    email_id = data.get("email_id")
    if not isinstance(email_id, str) or not email_id:
        return None
    return db.scalar(select(Delivery.id).where(Delivery.provider_email_id == email_id))


def handle(db: Session, body: bytes, event_id: str) -> None:
    """Apply one verified webhook, exactly once and in any order."""
    try:
        event = json.loads(body)
        name = EVENTS.get(event["type"])
        at = datetime.fromisoformat(event["created_at"])
        data = event["data"]
        if at.tzinfo is None or not isinstance(data, dict):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise AppError("WEBHOOK_INVALID", "Unreadable event.", status=400, stage="webhook") from None
    new = db.scalar(
        insert(WebhookEvent).values(id=event_id).on_conflict_do_nothing().returning(WebhookEvent.id)
    )
    delivery_id = _delivery_for(db, data) if new and name else None
    if delivery_id is None:
        db.commit()
        return
    # Same order as everywhere else: the proposal first, then what belongs to it.
    proposal = lock_for_worker(db, db.get_one(Delivery, delivery_id).proposal_id)
    delivery = db.get(Delivery, delivery_id, populate_existing=True)
    if proposal is None or delivery is None:
        db.commit()
        return
    if delivery.state in (DeliveryState.SENDING, DeliveryState.UNCERTAIN) and name != "failed":
        # Any later event proves the provider had accepted the email.
        email_id = data.get("email_id")
        deliveries.mark_accepted(
            db, proposal, delivery, email_id if isinstance(email_id, str) else None, "webhook"
        )
    if delivery.last_event_at is None or at > delivery.last_event_at:
        previous, delivery.last_event, delivery.last_event_at = delivery.last_event, name, at
        lifecycle.record(
            db, f"email.{name}", proposal_id=proposal.id, details={"delivery_id": str(delivery.id)}
        )
        if name in NEEDS_ATTENTION and previous not in NEEDS_ATTENTION:
            jobs.enqueue(db, jobs.NOTIFY, proposal.id, None, {"about": "bounced"})
    db.commit()
