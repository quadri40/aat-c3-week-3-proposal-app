import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import AppError
from app.lifecycle import record
from app.models import LoginFailure, User, UserSession

_hasher = PasswordHasher()
# Verified when the account doesn't exist, so timing doesn't reveal which emails are real.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _password_ok(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def _check_rate_limit(db: Session, email: str, ip: str) -> None:
    settings = get_settings()
    since = datetime.now(UTC) - timedelta(minutes=settings.login_window_minutes)
    recent = select(func.count()).where(LoginFailure.ip == ip, LoginFailure.at > since)
    # Per account *and* address, so an attacker elsewhere can't lock a real user out.
    for_account = db.scalar(recent.where(LoginFailure.email == email)) or 0
    from_address = db.scalar(recent) or 0
    if (
        for_account >= settings.login_max_failures_per_account
        or from_address >= settings.login_max_failures_per_ip
    ):
        raise AppError(
            "TOO_MANY_ATTEMPTS",
            f"Too many failed sign-ins. Try again in {settings.login_window_minutes} minutes.",
            status=429,
            stage="auth",
            retryable=True,
        )


def login(db: Session, email: str, password: str, ip: str) -> tuple[User, str]:
    _check_rate_limit(db, email, ip)
    user = db.scalar(select(User).where(User.email == email))
    ok = _password_ok(user.password_hash if user else _DUMMY_HASH, password)
    if not user or not ok or not user.is_active:
        db.add(LoginFailure(email=email, ip=ip))
        record(db, "auth.login_failed", actor_id=user.id if user else None)
        db.commit()
        raise AppError(
            "INVALID_CREDENTIALS", "That email and password don't match.", status=401, stage="auth"
        )
    now = datetime.now(UTC)
    token = secrets.token_urlsafe(32)
    db.add(
        UserSession(
            token_hash=_token_hash(token),
            user_id=user.id,
            expires_at=now + timedelta(hours=get_settings().session_hours),
        )
    )
    db.execute(delete(LoginFailure).where(LoginFailure.email == email, LoginFailure.ip == ip))
    db.execute(delete(LoginFailure).where(LoginFailure.at < now - timedelta(days=1)))
    db.execute(delete(UserSession).where(UserSession.expires_at < now))
    record(db, "auth.login", actor_id=user.id)
    db.commit()
    return user, token


def user_for_token(db: Session, token: str) -> User | None:
    return db.scalar(
        select(User)
        .join(UserSession, UserSession.user_id == User.id)
        .where(
            UserSession.token_hash == _token_hash(token),
            UserSession.expires_at > datetime.now(UTC),
            User.is_active,
        )
    )


def sign_out(db: Session, user: User) -> None:
    """Everywhere at once. The caller commits."""
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))


def logout(db: Session, token: str, user: User) -> None:
    db.execute(delete(UserSession).where(UserSession.token_hash == _token_hash(token)))
    record(db, "auth.logout", actor_id=user.id)
    db.commit()
