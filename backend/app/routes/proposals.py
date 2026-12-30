from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from app.routes.deps import CurrentUser, Db
from app.routes.public import pdf_response
from app.schemas import (
    AuditOut,
    CallNotesOut,
    ConflictIn,
    DashboardOut,
    DecisionIn,
    DocumentOut,
    ExtractIn,
    LinkAccessOut,
    OutcomeIn,
    ProposalCreate,
    ProposalOut,
    ProposalOutline,
    ProposalPage,
    ProposalUpdate,
    ResolveIn,
    SectionCheck,
    SectionEdit,
    SectionRewrite,
    SubmitIn,
    VersionIn,
)
from app.services import (
    approvals,
    delivery,
    documents,
    extraction,
    outcomes,
    overview,
    proposals,
    sections,
    tracking,
)

router = APIRouter(prefix="/api/proposals", tags=["proposals"])


@router.get("")
def list_proposals(
    user: CurrentUser,
    db: Db,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    q: Annotated[str, Query(max_length=200)] = "",
    view: overview.View = "all",
) -> ProposalPage:
    return overview.list_page(db, user, offset, limit, q, view)


@router.get("/dashboard")
def dashboard(user: CurrentUser, db: Db) -> DashboardOut:
    return overview.dashboard(db, user)


@router.post("", status_code=201)
def create_proposal(body: ProposalCreate, user: CurrentUser, db: Db) -> ProposalOut:
    return proposals.create(db, user, body.intake)


@router.get("/{proposal_id}")
def get_proposal(proposal_id: UUID, user: CurrentUser, db: Db) -> ProposalOut | ProposalOutline:
    return proposals.get(db, user, proposal_id)


@router.put("/{proposal_id}/intake")
def update_intake(proposal_id: UUID, body: ProposalUpdate, user: CurrentUser, db: Db) -> ProposalOut:
    return proposals.update_intake(db, user, proposal_id, body.version, body.intake)


@router.get("/{proposal_id}/call-notes")
def call_notes(proposal_id: UUID, user: CurrentUser, db: Db) -> CallNotesOut:
    return extraction.notes(db, user, proposal_id)


@router.post("/{proposal_id}/extract", status_code=202)
def extract(proposal_id: UUID, body: ExtractIn, user: CurrentUser, db: Db) -> ProposalOut:
    return extraction.request(db, user, proposal_id, body.version, body.notes)


@router.post("/{proposal_id}/conflicts/{field}")
def resolve_conflict(
    proposal_id: UUID, field: str, body: ConflictIn, user: CurrentUser, db: Db
) -> ProposalOut:
    return extraction.resolve(db, user, proposal_id, body.version, field, body.use)


@router.post("/{proposal_id}/generate", status_code=202)
def generate(proposal_id: UUID, body: VersionIn, user: CurrentUser, db: Db) -> ProposalOut:
    return proposals.request_generation(db, user, proposal_id, body.version)


@router.put("/{proposal_id}/sections/{key}")
def edit_section(proposal_id: UUID, key: str, body: SectionEdit, user: CurrentUser, db: Db) -> ProposalOut:
    return sections.edit(db, user, proposal_id, body.version, key, body.body)


@router.post("/{proposal_id}/sections/{key}/rewrite", status_code=202)
def rewrite_section(
    proposal_id: UUID, key: str, body: SectionRewrite, user: CurrentUser, db: Db
) -> ProposalOut:
    return sections.request_rewrite(db, user, proposal_id, body.version, key, body.request)


@router.put("/{proposal_id}/sections/{key}/check")
def check_section(proposal_id: UUID, key: str, body: SectionCheck, user: CurrentUser, db: Db) -> ProposalOut:
    return sections.check(db, user, proposal_id, body.version, key, body.checked)


@router.put("/{proposal_id}/outcome")
def record_outcome(proposal_id: UUID, body: OutcomeIn, user: CurrentUser, db: Db) -> ProposalOut:
    return outcomes.record(db, user, proposal_id, body)


@router.post("/{proposal_id}/submit")
def submit(proposal_id: UUID, body: SubmitIn, user: CurrentUser, db: Db) -> ProposalOut:
    return approvals.submit(db, user, proposal_id, body.version, body.confirm_outdated)


@router.post("/{proposal_id}/withdraw")
def withdraw(proposal_id: UUID, body: VersionIn, user: CurrentUser, db: Db) -> ProposalOut:
    return approvals.withdraw(db, user, proposal_id, body.version)


@router.post("/{proposal_id}/decision")
def decide(proposal_id: UUID, body: DecisionIn, user: CurrentUser, db: Db) -> ProposalOut | ProposalOutline:
    return approvals.decide(db, user, proposal_id, body)


@router.get("/{proposal_id}/submissions/{submission_id}", response_model=DocumentOut)
def submitted_document(
    proposal_id: UUID, submission_id: UUID, user: CurrentUser, db: Db
) -> documents.Document:
    return documents.for_staff(db, user, proposal_id, submission_id)


@router.get("/{proposal_id}/submissions/{submission_id}/pdf")
def submitted_pdf(proposal_id: UUID, submission_id: UUID, user: CurrentUser, db: Db) -> Response:
    return pdf_response(documents.for_staff(db, user, proposal_id, submission_id))


@router.post("/{proposal_id}/send", status_code=202)
def send(proposal_id: UUID, body: VersionIn, user: CurrentUser, db: Db) -> ProposalOut:
    return delivery.send(db, user, proposal_id, body.version)


@router.post("/{proposal_id}/resolve-delivery")
def resolve_delivery(proposal_id: UUID, body: ResolveIn, user: CurrentUser, db: Db) -> ProposalOut:
    return delivery.resolve(db, user, proposal_id, body.version, body.outcome)


@router.post("/{proposal_id}/deliveries/{delivery_id}/revoke-link")
def revoke_link(
    proposal_id: UUID, delivery_id: UUID, body: VersionIn, user: CurrentUser, db: Db
) -> ProposalOut | ProposalOutline:
    return delivery.revoke_link(db, user, proposal_id, body.version, delivery_id)


@router.post("/{proposal_id}/revise", status_code=201)
def revise(proposal_id: UUID, body: VersionIn, user: CurrentUser, db: Db) -> ProposalOut:
    return delivery.revise(db, user, proposal_id, body.version)


@router.get("/{proposal_id}/accesses", response_model=list[LinkAccessOut])
def accesses(proposal_id: UUID, user: CurrentUser, db: Db) -> list:
    return tracking.accesses(db, user, proposal_id)


@router.get("/{proposal_id}/history", response_model=list[AuditOut])
def history(proposal_id: UUID, user: CurrentUser, db: Db) -> list[dict]:
    return proposals.history(db, user, proposal_id)
