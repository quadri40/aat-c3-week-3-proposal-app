"""Approver and Manager take two people: an admin asks, and a manager who isn't involved confirms."""

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, aliased

from app.errors import AppError
from app.lifecycle import record
from app.models import RequestState, Role, RoleRequest, User
from app.schemas import RoleDecision, RoleRequestOut
from app.services import jobs
from app.services.auth import sign_out

CONTROLLED = (Role.APPROVER, Role.MANAGER)
LASTS = timedelta(days=7)


def _problem(code: str, message: str, status: int = 409) -> AppError:
    return AppError(code, message, status=status, stage="roles")


def lock_people(db: Session) -> None:
    """One change to accounts at a time, so two people can't undo each other's at the same moment."""
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('people'))"))


def _open():
    return (RoleRequest.state == RequestState.PENDING) & (RoleRequest.expires_at > func.now())


def _waiting(db: Session, person: User) -> list[RoleRequest]:
    query = select(RoleRequest).where(
        RoleRequest.user_id == person.id, RoleRequest.state == RequestState.PENDING
    )
    return list(db.scalars(query.with_for_update()))


def sync(db: Session, admin: User, person: User, wanted: Iterable[Role]) -> None:
    """Ask for the controlled roles that are wanted and not held, and take back requests no longer wanted."""
    missing = {role for role in CONTROLLED if role in wanted and role not in person.roles}
    now = datetime.now(UTC)
    for request in _waiting(db, person):
        if request.expires_at <= now:
            request.state = RequestState.EXPIRED
        elif request.role in missing:
            missing.discard(Role(request.role))
        else:
            request.state = RequestState.CANCELLED
            _log(db, "role.request_cancelled", request, admin.id)
    db.flush()  # The old ones first: only one may wait for each role.
    if missing and not another_manager(db, admin, person):
        raise _problem(
            "NO_MANAGER",
            "There is no other manager to confirm this. Someone with server access must give the role.",
        )
    for role in sorted(missing):
        request = RoleRequest(
            id=uuid.uuid4(), user_id=person.id, role=role, requested_by=admin.id, expires_at=now + LASTS
        )
        db.add(request)
        _log(db, "role.requested", request, admin.id)
        _tell(db, "role_requested", person, [role], admin.id)


def another_manager(db: Session, *besides: User) -> bool:
    managers = select(User.id).where(
        User.with_role(Role.MANAGER), User.is_active, User.id.not_in([person.id for person in besides])
    )
    return db.scalar(managers.limit(1)) is not None


def _log(db: Session, event: str, request: RoleRequest, actor_id: uuid.UUID) -> None:
    details = {"request_id": str(request.id), "user_id": str(request.user_id), "role": request.role}
    record(db, event, actor_id=actor_id, details=details)


def _tell(
    db: Session,
    about: str,
    person: User,
    roles: list[Role],
    actor_id: uuid.UUID,
    to: uuid.UUID | None = None,
) -> None:
    payload = {"about": about, "user_id": str(person.id), "roles": roles, "to": str(to) if to else None}
    jobs.enqueue(db, jobs.NOTIFY, None, actor_id, payload)


def tell_removed(db: Session, admin: User, person: User, roles: list[Role]) -> None:
    _tell(db, "role_removed", person, roles, admin.id)


def tell_suspended(db: Session, admin: User, person: User) -> None:
    _tell(db, "account_suspended", person, [], admin.id)


def list_open(db: Session, manager: User) -> list[RoleRequestOut]:
    asker = aliased(User)
    rows = db.execute(
        select(RoleRequest, User, asker.name)
        .join(User, User.id == RoleRequest.user_id)
        .join(asker, asker.id == RoleRequest.requested_by)
        .where(_open())
        .order_by(RoleRequest.created_at, RoleRequest.id)
    ).all()
    return [
        RoleRequestOut(
            id=request.id,
            role=request.role,
            person_name=person.name,
            person_email=person.email,
            roles=person.roles,
            requested_by=name,
            created_at=request.created_at,
            expires_at=request.expires_at,
            can_decide=manager.id not in (request.requested_by, request.user_id),
        )
        for request, person, name in rows
    ]


def decide(db: Session, manager: User, request_id: uuid.UUID, body: RoleDecision) -> list[RoleRequestOut]:
    lock_people(db)
    db.refresh(manager)
    if not manager.is_active or Role.MANAGER not in manager.roles:
        raise _problem("FORBIDDEN", "Only managers can do this.", 403)
    request = db.scalar(select(RoleRequest).where(RoleRequest.id == request_id, _open()).with_for_update())
    if request is None:
        raise _problem("REQUEST_CLOSED", "This request is no longer waiting for a decision.")
    if manager.id in (request.requested_by, request.user_id):
        raise _problem(
            "OWN_REQUEST", "You can't decide on a role you asked for, or your own. Ask another manager.", 403
        )
    confirmed = body.decision == "confirm"
    if not confirmed and not body.reason:
        raise AppError(
            "REASON_REQUIRED",
            "Say why, so the admin knows what to do.",
            status=422,
            stage="roles",
            fields=[{"field": "reason", "message": "Say why."}],
        )
    person = db.get_one(User, request.user_id, populate_existing=True, with_for_update=True)
    if confirmed and not person.is_active:
        raise _problem("ACCOUNT_OFF", "This account is suspended or turned off.")
    request.state = RequestState.CONFIRMED if confirmed else RequestState.DECLINED
    request.decided_by, request.decided_at = manager.id, datetime.now(UTC)
    request.reason = body.reason or None
    if confirmed:
        person.roles = [*person.roles, Role(request.role)]
        sign_out(db, person)  # So the app shows what they can now do.
    _log(db, "role.confirmed" if confirmed else "role.declined", request, manager.id)
    about = "role_confirmed" if confirmed else "role_declined"
    _tell(db, about, person, [Role(request.role)], manager.id, to=request.requested_by)
    db.commit()
    return list_open(db, manager)
