"""Accounts, managed by admins. There is no public signup."""

import secrets
import uuid

from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.errors import AppError
from app.lifecycle import record
from app.models import Proposal, User, UserSession
from app.schemas import NewPassword, PersonIn, PersonOut, PersonUpdate
from app.services.auth import hash_password


def _problem(code: str, message: str, status: int = 409) -> AppError:
    return AppError(code, message, status=status, stage="people")


def list_people(db: Session) -> list[User]:
    return list(db.scalars(select(User).order_by(User.is_active.desc(), User.name, User.id)))


def _with_password(db: Session, person: User, password: str) -> NewPassword:
    db.commit()
    db.refresh(person)
    return NewPassword(person=PersonOut.model_validate(person), password=password)


def add(db: Session, admin: User, details: PersonIn) -> NewPassword:
    password = secrets.token_urlsafe(15)
    person = User(
        email=details.email.lower(),
        name=details.name,
        role=details.role,
        password_hash=hash_password(password),
        is_active=True,
    )
    db.add(person)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise _problem("EMAIL_TAKEN", "Someone already has an account with this email address.") from None
    record(db, "people.added", actor_id=admin.id, details={"user_id": str(person.id), "role": person.role})
    return _with_password(db, person, password)


def _other(db: Session, admin: User, person_id: uuid.UUID) -> User:
    """Lock an account for a change. Nobody can change their own, so one admin always remains."""
    if person_id == admin.id:
        raise _problem("OWN_ACCOUNT", "You can't change your own account. Ask another admin.")
    # One change at a time, so two admins can't remove each other at the same moment.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('people'))"))
    db.refresh(admin)
    if not admin.is_active or admin.role != "ADMIN":
        raise _problem("FORBIDDEN", "Only admins can do this.", 403)
    person = db.get(User, person_id, populate_existing=True, with_for_update=True)
    if person is None:
        raise _problem("PERSON_NOT_FOUND", "That account doesn't exist.", 404)
    return person


def _sign_out(db: Session, person: User) -> None:
    db.execute(delete(UserSession).where(UserSession.user_id == person.id))


def update(db: Session, admin: User, person_id: uuid.UUID, details: PersonUpdate) -> User:
    person = _other(db, admin, person_id)
    after = details.model_dump()
    changed = sorted(name for name, value in after.items() if getattr(person, name) != value)
    if "role" in changed and db.scalar(select(Proposal.id).where(Proposal.owner_id == person.id).limit(1)):
        # Only salespeople can open their proposals, so these would be out of everybody's reach.
        raise _problem(
            "HAS_PROPOSALS",
            "This person has proposals, so their role can't change. Add a second account for the new role.",
        )
    if changed:
        for name in changed:
            setattr(person, name, after[name])
        if "role" in changed or not person.is_active:
            _sign_out(db, person)
        record(
            db,
            "people.changed",
            actor_id=admin.id,
            details={
                "user_id": str(person.id),
                "changed": changed,
                "role": person.role,
                "is_active": person.is_active,
            },
        )
    db.commit()
    db.refresh(person)
    return person


def reset_password(db: Session, admin: User, person_id: uuid.UUID) -> NewPassword:
    person = _other(db, admin, person_id)
    password = secrets.token_urlsafe(15)
    person.password_hash = hash_password(password)
    _sign_out(db, person)
    record(db, "people.password_reset", actor_id=admin.id, details={"user_id": str(person.id)})
    return _with_password(db, person, password)
