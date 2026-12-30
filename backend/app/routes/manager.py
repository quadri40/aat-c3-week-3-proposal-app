from uuid import UUID

from fastapi import APIRouter

from app.routes.deps import Db, Manager
from app.schemas import RoleDecision, RoleRequestOut
from app.services import role_requests

router = APIRouter(prefix="/api/manager", tags=["manager"])


@router.get("/role-requests")
def list_role_requests(manager: Manager, db: Db) -> list[RoleRequestOut]:
    return role_requests.list_open(db, manager)


@router.post("/role-requests/{request_id}/decision")
def decide_role_request(
    request_id: UUID, body: RoleDecision, manager: Manager, db: Db
) -> list[RoleRequestOut]:
    return role_requests.decide(db, manager, request_id, body)
