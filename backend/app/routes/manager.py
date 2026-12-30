from uuid import UUID

from fastapi import APIRouter

from app.models import User
from app.routes.deps import Db, Manager
from app.schemas import (
    NewOwner,
    ProposalOut,
    ProposalOutline,
    RoleDecision,
    RoleRequestOut,
    TransferIn,
)
from app.services import role_requests, transfers

router = APIRouter(prefix="/api/manager", tags=["manager"])


@router.get("/role-requests")
def list_role_requests(manager: Manager, db: Db) -> list[RoleRequestOut]:
    return role_requests.list_open(db, manager)


@router.post("/role-requests/{request_id}/decision")
def decide_role_request(
    request_id: UUID, body: RoleDecision, manager: Manager, db: Db
) -> list[RoleRequestOut]:
    return role_requests.decide(db, manager, request_id, body)


@router.get("/proposals/{proposal_id}/new-owners", response_model=list[NewOwner])
def list_new_owners(proposal_id: UUID, manager: Manager, db: Db) -> list[User]:
    return transfers.new_owners(db, manager, proposal_id)


@router.post("/proposals/{proposal_id}/transfer")
def transfer(proposal_id: UUID, body: TransferIn, manager: Manager, db: Db) -> ProposalOut | ProposalOutline:
    return transfers.transfer(db, manager, proposal_id, body)
