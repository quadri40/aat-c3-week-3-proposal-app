import hashlib
import json
import re
from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
)

from app.models import AccountState, Role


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


def _plain_amount(value: Any) -> Any:
    """Accepts "18,500.00", but not "1,50", which could mean two very different sums."""
    if isinstance(value, str) and re.fullmatch(r"\s*[0-9]{1,3}(,[0-9]{3})+(\.[0-9]{1,2})?\s*", value):
        return value.replace(",", "")
    return value


def _is_amount(value: str) -> str:
    if value and not re.fullmatch(r"[0-9]{1,9}(\.[0-9]{1,2})?", value):
        raise ValueError("Use a plain number, such as 18500 or 18,500.00")
    return value


# Kept as text so no digit is ever changed by rounding.
Amount = Annotated[
    str, StringConstraints(strip_whitespace=True), BeforeValidator(_plain_amount), AfterValidator(_is_amount)
]
Currency = Literal["", "USD", "GBP", "EUR", "NGN"]
MAX_VALID_DAYS = 30


class Row(BaseModel):
    """Every part may be blank, so an unfinished form can be saved. Submitting checks the rest."""

    model_config = ConfigDict(extra="forbid")


class PriceRow(Row):
    description: Line = ""
    amount: Amount = ""


class PaymentRow(Row):
    percent: Annotated[int, Field(ge=1, le=100)] | None = None
    trigger: Line = ""


class MilestoneRow(Row):
    period: Line = ""
    name: Line = ""
    outcome: Line = ""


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
    milestones: Annotated[list[MilestoneRow], Field(max_length=20)] = []
    # Notes shown under the milestones, and under the prices.
    proposed_timeline: LongText = ""
    currency: Currency = ""
    price_items: Annotated[list[PriceRow], Field(max_length=30)] = []
    payments: Annotated[list[PaymentRow], Field(max_length=12)] = []
    # Ongoing support the client may add. Never part of the total.
    support_items: Annotated[list[PriceRow], Field(max_length=10)] = []
    estimated_pricing: LongText = ""
    # From the day it is submitted. No longer than the client's link works.
    valid_days: Annotated[int, Field(ge=1, le=MAX_VALID_DAYS)] = MAX_VALID_DAYS


class Identity(Intake):
    """What must be known before anything is sent to a provider, so it can be hidden."""

    client_name: RequiredLine
    client_email: EmailStr
    company_name: RequiredLine
    salesperson_name: RequiredLine


class ReadyIntake(Identity):
    """What must be present before a draft can be written."""

    client_needs_summary: Annotated[LongText, Field(min_length=1)]


def fingerprint(value: Any) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


Email = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=254)]


class LoginIn(BaseModel):
    email: Email
    password: Annotated[str, StringConstraints(max_length=256)]


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    email: str
    name: str
    roles: list[Role]


class ProposalCreate(BaseModel):
    intake: Intake


class ProposalUpdate(BaseModel):
    version: int
    intake: Intake


class VersionIn(BaseModel):
    version: int


Comment = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000), Clean]


class SectionEdit(VersionIn):
    # Blank only for a section that may be left out; the service checks which.
    body: LongText


class SectionCheck(VersionIn):
    checked: bool


class OutcomeIn(VersionIn):
    outcome: Literal["WON", "LOST", "NO_DECISION"] | None
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500), Clean] = ""


class SectionRewrite(VersionIn):
    request: Annotated[Comment, Field(min_length=3)]


class SubmitIn(VersionIn):
    confirm_outdated: bool = False


class DecisionIn(VersionIn):
    submission_id: UUID
    decision: Literal["approve", "reject"]
    comment: Comment = ""


CallNotes = Annotated[str, StringConstraints(strip_whitespace=True, min_length=20, max_length=100_000), Clean]


class CallNotesEvent(BaseModel):
    """What a notetaker sends us. Fields we don't know are ignored, so senders can add their own."""

    salesperson_email: Email
    transcript: CallNotes
    client_name: Line = ""
    client_email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=254)] = ""
    company_name: Line = ""
    date_of_call: date | None = None


class ExtractIn(VersionIn):
    notes: CallNotes


class ConflictIn(VersionIn):
    use: Literal["form", "notes"]


class CallNotesOut(BaseModel):
    notes: str


class FileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    size: int
    state: str
    note: str | None
    # Usable, but not yet searchable by meaning.
    words_only: bool
    created_at: datetime


class FileList(BaseModel):
    items: list[FileOut]
    # False when no search provider is set up.
    enabled: bool
    limit: int
    # Too much text to give the AI whole, so the form's wording decides which parts it gets.
    searched: bool


class Conflict(BaseModel):
    field: str
    suggested: str


class ExtractionOut(BaseModel):
    """What came from the call notes and still needs a look."""

    filled: list[str]
    conflicts: list[Conflict]
    questions: list[str]
    # Price and timeline, word for word. Shown beside the rows; a person enters the figures.
    quotes: dict[str, str] = {}


class SourceOut(BaseModel):
    name: str
    library: bool


class ResolveIn(VersionIn):
    outcome: Literal["sent", "resend"]


class Table(BaseModel):
    """Plain text throughout. With a total, the last column holds money."""

    title: str
    columns: list[str]
    rows: list[list[str]]
    total: list[str] | None = None


class SectionOut(BaseModel):
    key: str
    title: str
    body: str
    origin: str
    tables: list[Table] = []


class CheckOut(BaseModel):
    name: str
    at: datetime


class OutcomeOut(BaseModel):
    outcome: str
    reason: str | None
    at: datetime


class ContentOut(BaseModel):
    number: int
    sections: list[SectionOut]
    missing_information: list[str]
    provider: str
    model: str
    used_fallback: bool
    created_at: datetime
    may_be_outdated: bool
    sources: list[SourceOut]
    # Some passages were picked by shared words, because the better search wasn't available.
    search_limited: bool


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
    tables: list[Table] = []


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
    # Where the client's replies go. None when submitted before this was a business setting.
    contact_email: str | None
    # Not always the owner: the proposal may have moved to someone else since.
    submitted_by: str
    submitted_at: datetime
    decided_by: str | None
    decided_at: datetime | None
    comment: str | None
    # None for proposals sent before offers had an end date.
    valid_until: date | None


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
    owner_name: str
    revision: int
    # Still being worked on by someone else, so the price and end date are left out.
    outline: bool
    # The total as the client sees it. None when there is no fixed price.
    value: str | None
    valid_until: date | None
    outcome: str | None


class ProposalPage(BaseModel):
    items: list[ProposalSummary]
    next_offset: int | None


class ProposalOut(BaseModel):
    id: UUID
    status: str
    version: int
    intake: Intake
    failure: dict[str, Any] | None
    extraction: ExtractionOut | None
    content: ContentOut | None
    # Tells this apart from ProposalOutline.
    outline: Literal[False] = False
    owner_name: str
    # Whether it is this user's. They may also see others' as an approver.
    own: bool
    revision: int
    # What this user may do right now. The server checks again on every request.
    actions: list[str]
    # For the owner and managers: no active approver is free of any part in this proposal.
    no_approver: bool
    blockers: list[str]
    # Who confirmed each part the AI suggested. Gone as soon as that text changes.
    checks: dict[str, CheckOut]
    outcome: OutcomeOut | None
    submission: SubmissionOut | None
    deliveries: list[DeliveryOut]
    created_at: datetime
    updated_at: datetime


class ProposalOutline(BaseModel):
    """What a manager or approver gets while the owner works on it. The draft has no place in it."""

    outline: Literal[True] = True
    id: UUID
    status: str
    version: int
    company_name: str
    client_name: str
    owner_name: str
    revision: int
    updated_at: datetime
    # The version that was decided on before it went back to the owner.
    submission: SubmissionOut | None


class AttentionOut(BaseModel):
    proposal_id: UUID
    company_name: str
    client_name: str
    owner_name: str
    reason: str
    since: datetime
    valid_until: date | None = None


class MoneyOut(BaseModel):
    currency: str
    text: str
    count: int


class SalesNumbers(BaseModel):
    """One salesperson's own proposals. Only the latest version sent counts."""

    open_values: list[MoneyOut]
    # Open too, but priced as a range, so they can't be added up.
    open_without_value: int
    won: int
    lost: int
    hours_to_send: float | None


class ApprovalNumbers(BaseModel):
    waiting: int
    hours_to_decide: float | None


class DashboardOut(BaseModel):
    attention: list[AttentionOut]
    sales: SalesNumbers | None = None
    approvals: ApprovalNumbers | None = None


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    at: datetime
    event: str
    actor_name: str | None
    from_status: str | None
    to_status: str | None
    correlation_id: str
    # Only on a move to another salesperson.
    moved_from: str | None
    moved_to: str | None


class ModelChoice(BaseModel):
    model: str
    effort: str
    # Both or neither.
    fallback_model: str | None = None
    fallback_effort: str | None = None


class TaskSettingOut(ModelChoice):
    model_config = ConfigDict(from_attributes=True)
    task: str
    updated_at: datetime


class ModelOut(BaseModel):
    id: str
    provider: str
    input_price: float
    output_price: float
    efforts: list[str]


class ProviderOut(BaseModel):
    name: str
    has_key: bool
    # In a row, up to now.
    failures: int
    last_error: str | None
    paused_until: datetime | None


class SpendOut(BaseModel):
    today_usd: float
    daily_cap_usd: float
    total_usd: float
    total_cap_usd: float
    # Part of the total: calls we got no answer to, counted at a high estimate.
    estimated_usd: float


class AiSettingsOut(BaseModel):
    tasks: list[TaskSettingOut]
    models: list[ModelOut]
    providers: list[ProviderOut]
    spend: SpendOut
    simulated: bool


class PersonRequest(BaseModel):
    """A role somebody asked for: still waiting, or declined lately."""

    role: Role
    state: Literal["PENDING", "DECLINED"]
    expires_at: datetime
    decided_by: str | None
    reason: str | None


class PersonOut(UserOut):
    state: AccountState
    created_at: datetime
    requests: list[PersonRequest] = []


class RoleRequestOut(BaseModel):
    id: UUID
    role: Role
    person_name: str
    person_email: str
    # What they have already.
    roles: list[Role]
    requested_by: str
    created_at: datetime
    expires_at: datetime
    # Not for a role they asked for, or their own.
    can_decide: bool


class NewOwner(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    email: str


class TransferIn(BaseModel):
    version: int
    to: UUID


class RoleDecision(BaseModel):
    decision: Literal["confirm", "decline"]
    reason: Comment = ""


Roles = Annotated[set[Role], Field(min_length=1)]


class PersonIn(BaseModel):
    email: EmailStr
    name: RequiredLine
    roles: Roles


class PersonUpdate(BaseModel):
    name: RequiredLine
    roles: Roles
    state: AccountState


class NewPassword(BaseModel):
    """The only time this password can be seen."""

    person: PersonOut
    password: str
