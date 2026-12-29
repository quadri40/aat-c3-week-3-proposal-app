import enum
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Role(enum.StrEnum):
    SALESPERSON = "SALESPERSON"
    APPROVER = "APPROVER"
    ADMIN = "ADMIN"


class Status(enum.StrEnum):
    DRAFT = "DRAFT"
    EXTRACTING = "EXTRACTING"
    AWAITING_VERIFICATION = "AWAITING_VERIFICATION"
    GENERATING = "GENERATING"
    GENERATION_FAILED = "GENERATION_FAILED"
    IN_REVIEW = "IN_REVIEW"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    DELIVERING = "DELIVERING"
    DELIVERY_FAILED = "DELIVERY_FAILED"
    DELIVERY_UNCERTAIN = "DELIVERY_UNCERTAIN"
    SENT = "SENT"


class JobStatus(enum.StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    DONE = "DONE"
    FAILED = "FAILED"


class Base(DeclarativeBase):
    type_annotation_map = {
        str: Text,
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
        list[str]: JSONB,
    }


def _uuid() -> Mapped[uuid.UUID]:
    return mapped_column(primary_key=True, default=uuid.uuid4)


def _now() -> Mapped[datetime]:
    return mapped_column(server_default=func.now())


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = _uuid()
    email: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    role: Mapped[str]
    password_hash: Mapped[str]
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[datetime] = _now()


class UserSession(Base):
    __tablename__ = "user_sessions"
    token_hash: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime]
    created_at: Mapped[datetime] = _now()


class LoginFailure(Base):
    __tablename__ = "login_failures"
    __table_args__ = (
        Index("ix_login_failures_email_at", "email", "at"),
        Index("ix_login_failures_ip_at", "ip", "at"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    email: Mapped[str]
    ip: Mapped[str]
    at: Mapped[datetime] = _now()


class Proposal(Base):
    __tablename__ = "proposals"
    __table_args__ = (Index("ix_proposals_owner_updated", "owner_id", "updated_at"),)
    id: Mapped[uuid.UUID] = _uuid()
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(server_default=Status.DRAFT)
    # Optimistic lock: goes up on every change of any kind.
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"), default=1)
    intake: Mapped[dict[str, Any]]
    failure: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class ProposalContent(Base):
    """An immutable snapshot of the generated proposal. A change adds a new row."""

    __tablename__ = "proposal_contents"
    __table_args__ = (UniqueConstraint("proposal_id", "number"),)
    id: Mapped[uuid.UUID] = _uuid()
    proposal_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("proposals.id", ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(Integer)
    sections: Mapped[dict[str, Any]]
    missing_information: Mapped[list[str]]
    content_hash: Mapped[str]
    intake_hash: Mapped[str]
    provider: Mapped[str]
    model: Mapped[str]
    prompt_version: Mapped[str]
    used_fallback: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime] = _now()


class ProposalMask(Base):
    """Placeholder -> real value. Personal data: never logged, deleted with the proposal."""

    __tablename__ = "proposal_masks"
    proposal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("proposals.id", ondelete="CASCADE"), primary_key=True
    )
    mapping: Mapped[dict[str, Any]]


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        Index("ix_jobs_claim", "status", "run_after"),
        # At most one live job of a kind per proposal, whatever the callers do.
        Index(
            "uq_jobs_live",
            "proposal_id",
            "kind",
            unique=True,
            postgresql_where=text("status IN ('QUEUED', 'RUNNING')"),
        ),
    )
    id: Mapped[uuid.UUID] = _uuid()
    kind: Mapped[str]
    proposal_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("proposals.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(server_default=JobStatus.QUEUED)
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"), default=0)
    run_after: Mapped[datetime] = _now()
    locked_until: Mapped[datetime | None]
    # Changes on every claim, so a worker that lost its lease cannot save its result.
    lock_token: Mapped[uuid.UUID | None]
    actor_id: Mapped[uuid.UUID | None]
    correlation_id: Mapped[str]
    error_code: Mapped[str | None]
    created_at: Mapped[datetime] = _now()


class AuditEntry(Base):
    """Append-only (enforced by a trigger). Holds IDs and hashes, never proposal text.

    proposal_id is deliberately not a foreign key: the log outlives deleted proposals.
    """

    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    at: Mapped[datetime] = _now()
    event: Mapped[str]
    proposal_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    actor_id: Mapped[uuid.UUID | None]
    from_status: Mapped[str | None]
    to_status: Mapped[str | None]
    correlation_id: Mapped[str]
    details: Mapped[dict[str, Any]]


class ModelSetting(Base):
    __tablename__ = "model_settings"
    task: Mapped[str] = mapped_column(primary_key=True)
    provider: Mapped[str]
    model: Mapped[str]
    effort: Mapped[str]
    updated_at: Mapped[datetime] = _now()


class AiUsage(Base):
    __tablename__ = "ai_usage"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)
    # Not a foreign key: spend must still count after a proposal is deleted.
    proposal_id: Mapped[uuid.UUID | None]
    task: Mapped[str]
    provider: Mapped[str]
    model: Mapped[str]
    input_tokens: Mapped[int] = mapped_column(Integer)
    output_tokens: Mapped[int] = mapped_column(Integer)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 6))
    outcome: Mapped[str]
