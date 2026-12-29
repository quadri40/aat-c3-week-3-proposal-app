from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.routes.deps import CurrentUser, Db
from app.schemas import AuditOut, ProposalCreate, ProposalOut, ProposalPage, ProposalUpdate, VersionIn
from app.services import proposals

router = APIRouter(prefix="/api/proposals", tags=["proposals"])


@router.get("")
def list_proposals(
    user: CurrentUser,
    db: Db,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> ProposalPage:
    return proposals.list_page(db, user, offset, limit)


@router.post("", status_code=201)
def create_proposal(body: ProposalCreate, user: CurrentUser, db: Db) -> ProposalOut:
    return proposals.create(db, user, body.intake)


@router.get("/{proposal_id}")
def get_proposal(proposal_id: UUID, user: CurrentUser, db: Db) -> ProposalOut:
    return proposals.get(db, user, proposal_id)


@router.put("/{proposal_id}/intake")
def update_intake(proposal_id: UUID, body: ProposalUpdate, user: CurrentUser, db: Db) -> ProposalOut:
    return proposals.update_intake(db, user, proposal_id, body.version, body.intake)


@router.post("/{proposal_id}/generate", status_code=202)
def generate(proposal_id: UUID, body: VersionIn, user: CurrentUser, db: Db) -> ProposalOut:
    return proposals.request_generation(db, user, proposal_id, body.version)


@router.get("/{proposal_id}/history", response_model=list[AuditOut])
def history(proposal_id: UUID, user: CurrentUser, db: Db) -> list[dict]:
    return proposals.history(db, user, proposal_id)
