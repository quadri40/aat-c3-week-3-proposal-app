from typing import Annotated

from fastapi import Cookie, Depends, Request
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.errors import AppError
from app.models import Role, User
from app.services import auth

COOKIE = "session"

Db = Annotated[Session, Depends(get_db)]


def current_user(db: Db, session: Annotated[str | None, Cookie()] = None) -> User:
    user = auth.user_for_token(db, session) if session else None
    if user is None:
        raise AppError("NOT_SIGNED_IN", "Sign in to continue.", status=401, stage="auth")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def current_admin(user: CurrentUser) -> User:
    if Role.ADMIN not in user.roles:
        raise AppError("FORBIDDEN", "Only admins can do this.", status=403, stage="auth")
    return user


Admin = Annotated[User, Depends(current_admin)]


def current_manager(user: CurrentUser) -> User:
    if Role.MANAGER not in user.roles:
        raise AppError("FORBIDDEN", "Only managers can do this.", status=403, stage="auth")
    return user


Manager = Annotated[User, Depends(current_manager)]


def client_ip(request: Request) -> str:
    header = get_settings().client_ip_header
    if header and (value := request.headers.get(header)):
        return value[:64]
    return request.client.host if request.client else "unknown"
