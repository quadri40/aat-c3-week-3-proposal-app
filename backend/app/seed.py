"""Create the demo accounts. Safe to run again: existing accounts are left alone."""

import sys

from sqlalchemy import select

from app.config import get_settings
from app.db import SessionLocal
from app.models import Role, User
from app.services.auth import hash_password

ACCOUNTS = [
    ("sales@demo.example", "Sam Sales", Role.SALESPERSON),
    ("sales2@demo.example", "Robin Sales", Role.SALESPERSON),
    ("approver@demo.example", "Alex Approver", Role.APPROVER),
    ("admin@demo.example", "Ade Admin", Role.ADMIN),
]


def main() -> None:
    settings = get_settings()
    if not settings.demo_password or len(settings.demo_password.get_secret_value()) < 12:
        sys.exit("Set DEMO_PASSWORD to at least 12 characters first.")
    with SessionLocal() as db:
        for email, name, role in ACCOUNTS:
            if db.scalar(select(User).where(User.email == email)):
                continue
            password_hash = hash_password(settings.demo_password.get_secret_value())
            db.add(User(email=email, name=name, roles=[role], password_hash=password_hash))
            print(f"created {email} ({role})")
        db.commit()


if __name__ == "__main__":
    main()
