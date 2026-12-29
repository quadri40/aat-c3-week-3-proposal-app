"""Sending email. The outcome of a send is always one of four things, and callers handle each."""

import enum
import logging
import re
from dataclasses import dataclass
from typing import Protocol

import httpx2

from app.config import get_settings
from app.errors import AppError

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Message:
    to: str
    subject: str
    text: str
    # Same key, same email: the provider sends it once however often we ask.
    key: str
    tags: dict[str, str]
    reply_to: str | None = None


class Outcome(enum.Enum):
    ACCEPTED = "accepted"
    REFUSED = "refused"  # Definitely not sent, and asking again won't help.
    NOT_SENT = "not_sent"  # Definitely not sent; try again later.
    UNKNOWN = "unknown"  # It may have been sent. Only the same key makes asking again safe.


@dataclass(frozen=True)
class Reply:
    outcome: Outcome
    email_id: str | None = None
    code: str | None = None


class Mailer(Protocol):
    name: str

    def send(self, message: Message) -> Reply: ...


class SimulatedMailer:
    name = "simulated"

    def send(self, message: Message) -> Reply:
        # The only copy of the client's link. Settings never allows this mailer in production.
        log.info("simulated email", extra={"to": message.to, "text": message.text})
        # Addresses of the form fail-…, down-… and maybe-… let each failure be tried by hand.
        prefix = message.to.split("-", 1)[0]
        if prefix == "fail":
            return Reply(Outcome.REFUSED, code="simulated_refusal")
        if prefix == "down":
            return Reply(Outcome.NOT_SENT, code="simulated_outage")
        if prefix == "maybe":
            return Reply(Outcome.UNKNOWN, code="simulated_timeout")
        return Reply(Outcome.ACCEPTED, email_id=f"simulated-{message.key}")


class ResendMailer:
    name = "resend"

    def __init__(self, transport: httpx2.BaseTransport | None = None):
        self._transport = transport

    def send(self, message: Message) -> Reply:
        settings = get_settings()
        assert settings.resend_api_key  # noqa: S101 - guaranteed by Settings
        try:
            with httpx2.Client(transport=self._transport, timeout=settings.email_timeout_seconds) as client:
                response = client.post(
                    "https://api.resend.com/emails",
                    headers={
                        "Authorization": f"Bearer {settings.resend_api_key.get_secret_value()}",
                        "Idempotency-Key": message.key,
                    },
                    json=({"reply_to": message.reply_to} if message.reply_to else {})
                    | {
                        "from": settings.email_from,
                        "to": [message.to],
                        "subject": message.subject,
                        "text": message.text,
                        "tags": [{"name": k, "value": v} for k, v in message.tags.items()],
                    },
                )
        except (httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.PoolTimeout):
            return Reply(Outcome.NOT_SENT, code="connection_failed")
        except httpx2.HTTPError as exc:
            return Reply(Outcome.UNKNOWN, code=type(exc).__name__)
        return _read(response)


def _read(response: httpx2.Response) -> Reply:
    try:
        body = response.json()
    except ValueError:
        body = None
    body = body if isinstance(body, dict) else {}
    if response.is_success:
        email_id = body.get("id")
        if isinstance(email_id, str) and email_id:
            return Reply(Outcome.ACCEPTED, email_id=email_id)
        return Reply(Outcome.UNKNOWN, code="no_email_id")
    # Only the short error name is kept: messages can quote addresses.
    name = str(body.get("name", ""))
    code = name if re.fullmatch(r"[a-z_]{1,60}", name) else f"http_{response.status_code}"
    if response.status_code == 409:
        # Someone already used this key, so an earlier request reached the provider.
        return Reply(Outcome.UNKNOWN, code=code)
    if response.status_code == 429:
        return Reply(Outcome.REFUSED if "quota" in code else Outcome.NOT_SENT, code=code)
    if response.status_code >= 500 or response.status_code == 408:
        return Reply(Outcome.UNKNOWN, code=code)
    return Reply(Outcome.REFUSED, code=code)


def allowed(address: str) -> bool:
    settings = get_settings()
    if settings.email_mode != "resend":
        return True
    listed = {a.strip().casefold() for a in settings.email_allowlist.split(",") if a.strip()}
    return address.casefold() in listed


def check_recipient(address: str, proposal_id: str) -> None:
    if not allowed(address):
        raise AppError(
            "RECIPIENT_NOT_ALLOWED",
            "This demo can only email approved addresses, and the client's isn't one of them.",
            status=422,
            stage="delivery",
            proposal_id=proposal_id,
            fields=[{"field": "client_email", "message": "This address isn't on the approved list."}],
        )


def get_mailer() -> Mailer:
    mode = get_settings().email_mode
    if mode == "resend":
        return ResendMailer()
    if mode == "simulated":
        return SimulatedMailer()
    raise AppError(
        "EMAIL_DISABLED",
        "Email isn't set up yet, so nothing was sent. Tell an admin.",
        status=503,
        stage="delivery",
    )
