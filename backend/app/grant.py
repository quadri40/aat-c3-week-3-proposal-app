"""Give someone a role without a second person, for the first manager or when nobody else can:

    python -m app.grant ada@example.com manager --by "Your name" --reason "First manager"

Also turns their account back on. It is written to the audit log. The name is only what was typed here.
"""

import argparse
import sys

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.lifecycle import record
from app.models import AccountState, RequestState, Role, RoleRequest, User
from app.services.auth import sign_out
from app.services.role_requests import lock_people

ROLES = {"manager": Role.MANAGER, "approver": Role.APPROVER, "admin": Role.ADMIN}


def grant(db: Session, email: str, role: Role, by: str, reason: str) -> User | None:
    """None when there is no such account."""
    lock_people(db)
    query = select(User).where(User.email == email.strip().lower())
    person = db.scalar(query.with_for_update().execution_options(populate_existing=True))
    if person is None:
        return None
    person.roles = [*person.roles, role]
    person.state = AccountState.ACTIVE
    db.execute(
        update(RoleRequest)
        .where(
            RoleRequest.user_id == person.id,
            RoleRequest.role == role,
            RoleRequest.state == RequestState.PENDING,
        )
        .values(state=RequestState.CANCELLED)
    )
    sign_out(db, person)
    record(
        db,
        "role.granted_on_server",
        details={"user_id": str(person.id), "role": role, "by": by, "reason": reason},
    )
    db.commit()
    return person


def _words(value: str) -> str:
    if not (value := value.strip()):
        raise argparse.ArgumentTypeError("can't be blank")
    return value


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.grant", description="Give someone a role.")
    parser.add_argument("email")
    parser.add_argument("role", choices=ROLES)
    parser.add_argument("--by", required=True, type=_words, help="who is running this")
    parser.add_argument("--reason", required=True, type=_words)
    args = parser.parse_args()
    with SessionLocal() as db:
        person = grant(db, args.email, ROLES[args.role], args.by, args.reason)
        if person is None:
            sys.exit("There is no account with this email address. An admin can add it first.")
        print(f"{person.email} now has: {', '.join(person.roles)}. They need to sign in again.")


if __name__ == "__main__":
    main()
