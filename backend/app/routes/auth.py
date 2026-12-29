from typing import Annotated

from fastapi import APIRouter, Cookie, Request, Response

from app.config import get_settings
from app.models import User
from app.routes.deps import COOKIE, CurrentUser, Db, client_ip
from app.schemas import LoginIn, UserOut
from app.services import auth

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=UserOut)
def login(body: LoginIn, request: Request, response: Response, db: Db) -> User:
    user, token = auth.login(db, body.email, body.password, client_ip(request))
    settings = get_settings()
    response.set_cookie(
        COOKIE,
        token,
        max_age=settings.session_hours * 3600,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )
    return user


@router.post("/logout", status_code=204)
def logout(response: Response, user: CurrentUser, db: Db, session: Annotated[str, Cookie()]) -> None:
    auth.logout(db, session, user)
    response.delete_cookie(COOKIE)


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> User:
    return user
