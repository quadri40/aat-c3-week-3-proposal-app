import enum
import uuid
from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    ColumnElement,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Role(enum.StrEnum):
    SALESPERSON = "SALESPERSON"
    APPROVER = "APPROVER"
    MANAGER = "MANAGER"
    ADMIN = "ADMIN"


class AccountState(enum.StrEnum):
    ACTIVE = "ACTIVE"
    # Locked out at once. What they were working on is still theirs.
    SUSPENDED = "SUSPENDED"
    # Locked out, with nothing left open.
    OFF = "OFF"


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


class SubmissionState(enum.StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    WITHDRAWN = "WITHDRAWN"
    # Approved, then the proposal was edited.
    CANCELLED = "CANCELLED"


class Outcome(enum.StrEnum):
    WON = "WON"
    LOST = "LOST"
    NO_DECISION = "NO_DECISION"


class FileState(enum.StrEnum):
    PROCESSING = "PROCESSING"
    READY = "READY"
    FAILED = "FAILED"


class DeliveryState(enum.StrEnum):
    SENDING = "SENDING"
    ACCEPTED = "ACCEPTED"
    FAILED = "FAILED"
    UNCERTAIN = "UNCERTAIN"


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
    password_hash: Mapped[str]
    # Whether they can sign in. `state` is the way to change it.
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    is_suspended: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)
    created_at: Mapped[datetime] = _now()
    # Unused since people can have several roles. A later migration drops it.
    old_role: Mapped[str | None] = mapped_column("role", deferred=True)
    held: Mapped[list["UserRole"]] = relationship(cascade="all, delete-orphan", lazy="selectin")

    @property
    def state(self) -> AccountState:
        if self.is_active:
            return AccountState.ACTIVE
        return AccountState.SUSPENDED if self.is_suspended else AccountState.OFF

    @state.setter
    def state(self, state: AccountState) -> None:
        self.is_active = state == AccountState.ACTIVE
        self.is_suspended = state == AccountState.SUSPENDED

    @property
    def roles(self) -> list[Role]:
        """Always in the same order, so two sets of roles can be compared."""
        names = {row.role for row in self.held}
        return [role for role in Role if role in names]

    @roles.setter
    def roles(self, roles: Iterable[Role]) -> None:
        kept = {row.role: row for row in self.held}
        self.held = [kept.get(role) or UserRole(role=role) for role in sorted(set(roles))]

    @classmethod
    def with_role(cls, role: Role) -> ColumnElement[bool]:
        """For queries: people who have this role, whatever else they have."""
        return cls.held.any(UserRole.role == role)


class UserRole(Base):
    __tablename__ = "user_roles"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role: Mapped[str] = mapped_column(primary_key=True)


class RequestState(enum.StrEnum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    DECLINED = "DECLINED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class RoleRequest(Base):
    """An admin asked for someone to become an approver or a manager. The database insists on two people."""

    __tablename__ = "role_requests"
    __table_args__ = (
        Index(
            "uq_role_requests_pending",
            "user_id",
            "role",
            unique=True,
            postgresql_where=text("state = 'PENDING'"),
        ),
    )
    id: Mapped[uuid.UUID] = _uuid()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    role: Mapped[str]
    # One that ran out stays PENDING until somebody asks again. Its end date decides.
    state: Mapped[str] = mapped_column(server_default=RequestState.PENDING)
    requested_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None]
    reason: Mapped[str | None]
    created_at: Mapped[datetime] = _now()
    expires_at: Mapped[datetime]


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
    __table_args__ = (
        Index("ix_proposals_owner_updated", "owner_id", "updated_at"),
        Index("ix_proposals_status_updated", "status", "updated_at"),
    )
    id: Mapped[uuid.UUID] = _uuid()
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(server_default=Status.DRAFT)
    # Optimistic lock: goes up on every change of any kind.
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"), default=1)
    intake: Mapped[dict[str, Any]]
    failure: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    call_notes: Mapped[str] = mapped_column(server_default="", default="", deferred=True)
    # What the AI took from the call notes and nobody has checked yet: filled, conflicts, questions.
    extraction: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    # The first proposal in the family; set on revisions made after sending.
    revision_of: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("proposals.id", ondelete="SET NULL"), index=True
    )
    revision: Mapped[int] = mapped_column(Integer, server_default=text("1"), default=1)
    # Parts the salesperson confirmed: section -> {hash, by, at}. A changed text no longer matches its hash.
    checks: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"), default=dict)
    # What the client decided, as the salesperson recorded it. Separate from the status: SENT is final.
    outcome: Mapped[str | None]
    outcome_reason: Mapped[str | None]
    outcome_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class ProposalTransfer(Base):
    """Each move to another salesperson. It keeps past owners from approving what was once theirs."""

    __tablename__ = "proposal_transfers"
    id: Mapped[uuid.UUID] = _uuid()
    # The first proposal in the family. All its revisions moved together.
    family_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("proposals.id", ondelete="CASCADE"), index=True)
    from_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    to_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    moved_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _now()


class ProposalContent(Base):
    """An immutable snapshot of the proposal text. Every change adds a new row."""

    __tablename__ = "proposal_contents"
    __table_args__ = (UniqueConstraint("proposal_id", "number"),)
    id: Mapped[uuid.UUID] = _uuid()
    proposal_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("proposals.id", ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(Integer)
    sections: Mapped[dict[str, Any]]
    missing_information: Mapped[list[str]]
    content_hash: Mapped[str]
    # Fingerprint of the details the AI wrote from; a mismatch means the draft may be out of date.
    source_hash: Mapped[str]
    change: Mapped[str] = mapped_column(server_default="generated")
    provider: Mapped[str]
    model: Mapped[str]
    prompt_version: Mapped[str]
    used_fallback: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # Files whose passages the AI was given: {"items": [{"name", "library"}], "limited"}. "limited" means
    # some were picked by shared words because search by meaning wasn't available.
    sources: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"), default=dict)
    created_at: Mapped[datetime] = _now()


class ProposalMask(Base):
    """Placeholder -> real value. Personal data: never logged, deleted with the proposal."""

    __tablename__ = "proposal_masks"
    proposal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("proposals.id", ondelete="CASCADE"), primary_key=True
    )
    mapping: Mapped[dict[str, Any]]


EMBEDDING_SIZE = 1024


class SourceFile(Base):
    """Supporting material: private to one proposal, or in the shared library when it has none."""

    __tablename__ = "source_files"
    # The same file can't be added twice to one proposal, or twice to the library.
    __table_args__ = (UniqueConstraint("proposal_id", "sha256", postgresql_nulls_not_distinct=True),)
    id: Mapped[uuid.UUID] = _uuid()
    proposal_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("proposals.id", ondelete="CASCADE"))
    name: Mapped[str]
    kind: Mapped[str]
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str]
    # The upload itself, only until the worker has read it. After that we keep just the text.
    data: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    state: Mapped[str] = mapped_column(server_default=FileState.PROCESSING, default=FileState.PROCESSING)
    embedding_model: Mapped[str | None]
    error_code: Mapped[str | None]
    # What to tell people: why it failed, or what couldn't be read.
    note: Mapped[str | None]
    uploaded_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _now()

    @property
    def words_only(self) -> bool:
        return self.state == FileState.READY and self.embedding_model is None


class FilePassage(Base):
    __tablename__ = "file_passages"
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("source_files.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    text: Mapped[str]
    # Made from the masked text. Searched exactly: one proposal's files are too few for an index.
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_SIZE), deferred=True)
    # For searching by words when vectors aren't available. Postgres keeps it up to date.
    words: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('english'::regconfig, text)", persisted=True), deferred=True
    )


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
            postgresql_where=text("status IN ('QUEUED', 'RUNNING') AND kind NOT IN ('notify', 'read_file')"),
        ),
    )
    id: Mapped[uuid.UUID] = _uuid()
    kind: Mapped[str]
    # Empty only for files in the shared library.
    proposal_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("proposals.id", ondelete="CASCADE"))
    payload: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'::jsonb"), default=dict)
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


class Submission(Base):
    """One request for approval. Locks what the approver sees and the client gets.

    The text is a ProposalContent row, which never changes. No PDF is kept: one is made from this
    record each time somebody downloads it.
    """

    __tablename__ = "submissions"
    __table_args__ = (
        Index("ix_submissions_proposal_created", "proposal_id", "created_at"),
        Index(
            "uq_submissions_pending", "proposal_id", unique=True, postgresql_where=text("state = 'PENDING'")
        ),
    )
    id: Mapped[uuid.UUID] = _uuid()
    proposal_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("proposals.id", ondelete="CASCADE"))
    state: Mapped[str] = mapped_column(server_default=SubmissionState.PENDING)
    content_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("proposal_contents.id", ondelete="CASCADE"))
    document_date: Mapped[date]
    # Covers the text, names and date, so approval can be tied to exactly these words.
    document_hash: Mapped[str]
    template_version: Mapped[str]
    recipient_email: Mapped[str]
    recipient_name: Mapped[str]
    company_name: Mapped[str]
    salesperson_name: Mapped[str]
    # Where the client's replies go. Empty on those submitted before this was a business setting.
    contact_email: Mapped[str | None]
    # Printed in the document. Empty on those submitted before offers had an end date.
    valid_until: Mapped[date | None]
    submitted_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None]
    comment: Mapped[str | None]
    created_at: Mapped[datetime] = _now()


class Delivery(Base):
    """One attempt to email a proposal. Retries of the same attempt share its idempotency key."""

    __tablename__ = "deliveries"
    __table_args__ = (UniqueConstraint("submission_id", "number"),)
    id: Mapped[uuid.UUID] = _uuid()
    proposal_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("proposals.id", ondelete="CASCADE"), index=True)
    submission_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(server_default=DeliveryState.SENDING)
    provider: Mapped[str]
    provider_email_id: Mapped[str | None] = mapped_column(index=True)
    # True from just before a call until a definite "no", so a crash mid-call counts as "maybe".
    maybe_sent: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)
    first_attempt_at: Mapped[datetime | None]
    accepted_at: Mapped[datetime | None]
    error_code: Mapped[str | None]
    last_event: Mapped[str | None]
    last_event_at: Mapped[datetime | None]
    link_expires_at: Mapped[datetime]
    link_revoked_at: Mapped[datetime | None]
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _now()


class LinkAccess(Base):
    __tablename__ = "link_accesses"
    __table_args__ = (Index("ix_link_accesses_delivery_at", "delivery_id", "at"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    delivery_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("deliveries.id", ondelete="CASCADE"))
    at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)
    kind: Mapped[str]
    browser: Mapped[str]
    ip: Mapped[str]


class WebhookEvent(Base):
    """IDs already handled, so a repeated webhook does nothing."""

    __tablename__ = "webhook_events"
    id: Mapped[str] = mapped_column(primary_key=True)
    at: Mapped[datetime] = _now()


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
    # Another provider's model, for when this one can't answer. Both are empty when there is none.
    fallback_model: Mapped[str | None]
    fallback_effort: Mapped[str | None]
    updated_at: Mapped[datetime] = _now()


class ProviderHealth(Base):
    """Failures in a row, so we can stop asking a provider that is down. No row means it is fine."""

    __tablename__ = "provider_health"
    provider: Mapped[str] = mapped_column(primary_key=True)
    failures: Mapped[int] = mapped_column(Integer)
    # Until then we go straight to the other provider.
    paused_until: Mapped[datetime | None]
    last_error: Mapped[str]
    at: Mapped[datetime] = _now()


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
    # "ok", "rejected", or "unknown" for a call we got no answer to, where the numbers are a high estimate.
    outcome: Mapped[str]
