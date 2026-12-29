from uuid import UUID

from fastapi import APIRouter

from app.models import User
from app.routes.deps import Admin, Db
from app.schemas import AiSettingsOut, ModelChoice, NewPassword, PersonIn, PersonOut, PersonUpdate
from app.services import ai_settings, people

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/ai")
def view_ai_settings(_: Admin, db: Db) -> AiSettingsOut:
    return ai_settings.view(db)


@router.put("/ai/{task}")
def change_model(task: str, body: ModelChoice, admin: Admin, db: Db) -> AiSettingsOut:
    return ai_settings.change(db, admin, task, body)


@router.get("/people", response_model=list[PersonOut])
def list_people(_: Admin, db: Db) -> list[User]:
    return people.list_people(db)


@router.post("/people", status_code=201)
def add_person(body: PersonIn, admin: Admin, db: Db) -> NewPassword:
    return people.add(db, admin, body)


@router.put("/people/{person_id}", response_model=PersonOut)
def update_person(person_id: UUID, body: PersonUpdate, admin: Admin, db: Db) -> User:
    return people.update(db, admin, person_id, body)


@router.post("/people/{person_id}/password")
def reset_password(person_id: UUID, admin: Admin, db: Db) -> NewPassword:
    return people.reset_password(db, admin, person_id)
