import hashlib
import json
from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
)


def _no_control_chars(value: str) -> str:
    if any(ord(c) < 32 and c not in "\n\t\r" for c in value):
        raise ValueError("contains characters that can't be saved")
    return value


def _single_line(value: str) -> str:
    if "\n" in value or "\r" in value:
        raise ValueError("must be a single line")
    return value


Clean = AfterValidator(_no_control_chars)
Line = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=200), Clean, AfterValidator(_single_line)
]
RequiredLine = Annotated[Line, Field(min_length=1)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=10_000), Clean]


class Intake(BaseModel):
    """Everything is optional so an unfinished form can be saved; generating checks the rest."""

    model_config = ConfigDict(extra="forbid")

    client_name: Line = ""
    client_email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=254)] = ""
    company_name: Line = ""
    date_of_call: date | None = None
    salesperson_name: Line = ""
    client_needs_summary: LongText = ""
    project_scope: LongText = ""
    goals_and_objectives: LongText = ""
    recommended_services: LongText = ""
    proposed_timeline: LongText = ""
    estimated_pricing: LongText = ""


class ReadyIntake(Intake):
    """What must be present before anything is sent to a model."""

    client_name: RequiredLine
    client_email: EmailStr
    company_name: RequiredLine
    salesperson_name: RequiredLine
    client_needs_summary: Annotated[LongText, Field(min_length=1)]


def fingerprint(value: Any) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


class LoginIn(BaseModel):
    email: Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=254)]
    password: Annotated[str, StringConstraints(max_length=256)]


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    email: str
    name: str
    role: str


class ProposalCreate(BaseModel):
    intake: Intake


class ProposalUpdate(BaseModel):
    version: int
    intake: Intake


class VersionIn(BaseModel):
    version: int


SectionText = Annotated[LongText, Field(min_length=1)]
Comment = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000), Clean]


class SectionEdit(VersionIn):
    body: SectionText


class SectionRewrite(VersionIn):
    request: Annotated[Comment, Field(min_length=3)]


class SubmitIn(VersionIn):
    confirm_outdated: bool = False


class DecisionIn(VersionIn):
    submission_id: UUID
    decision: Literal["approve", "reject"]
    comment: Comment = ""


class ResolveIn(VersionIn):
    outcome: Literal["sent", "resend"]


class SectionOut(BaseModel):
    key: str
    title: str
    body: str
    origin: str


class ContentOut(BaseModel):
    number: int
    sections: list[SectionOut]
    missing_information: list[str]
    provider: str
    model: str
    used_fallback: bool
    created_at: datetime
    may_be_outdated: bool


class DocumentOut(BaseModel):
    """The version locked at submission, for staff."""

    model_config = ConfigDict(from_attributes=True)
    company_name: str
    salesperson_name: str
    document_date: date
    sections: list[SectionOut]


class PublicSection(BaseModel):
    key: str
    title: str
    body: str
    # Shown exactly as typed, not read as Markdown.
    verbatim: bool


class PublicProposal(BaseModel):
    """What the client may see. How each part was written is for staff only."""

    company_name: str
    salesperson_name: str
    document_date: date
    sections: list[PublicSection]
    expires_at: datetime


class SubmissionOut(BaseModel):
    id: UUID
    state: str
    recipient_email: str
    submitted_at: datetime
    decided_by: str | None
    decided_at: datetime | None
    comment: str | None


class LinkAccessOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    at: datetime
    kind: str
    browser: str
    ip: str


class DeliveryOut(BaseModel):
    id: UUID
    state: str
    provider: str
    recipient_email: str
    created_at: datetime
    accepted_at: datetime | None
    error_code: str | None
    last_event: str | None
    last_event_at: datetime | None
    link_active: bool
    link_expires_at: datetime
    link_revoked_at: datetime | None


class ProposalSummary(BaseModel):
    id: UUID
    status: str
    client_name: str
    company_name: str
    updated_at: datetime


class ProposalPage(BaseModel):
    items: list[ProposalSummary]
    next_offset: int | None


class ProposalOut(BaseModel):
    id: UUID
    status: str
    version: int
    intake: Intake
    failure: dict[str, Any] | None
    content: ContentOut | None
    owner_name: str
    revision: int
    # What this user may do right now. The server checks again on every request.
    actions: list[str]
    blockers: list[str]
    submission: SubmissionOut | None
    deliveries: list[DeliveryOut]
    created_at: datetime
    updated_at: datetime


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    at: datetime
    event: str
    actor_name: str | None
    from_status: str | None
    to_status: str | None
    correlation_id: str
