from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import SESSION_COOKIE, AppSettings, CurrentUser, DbSession
from app.services import auth

router = APIRouter(prefix="/api/auth", tags=["auth"])


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class Me(BaseModel):
    username: str


def _set_cookie(response: Response, token: str, settings: AppSettings) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_max_age_seconds,
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="strict",
        path="/",
    )


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.post("/login", response_model=Me)
def login(
    data: Credentials,
    request: Request,
    response: Response,
    session: DbSession,
    settings: AppSettings,
) -> Me:
    try:
        token = auth.login(session, data.username, data.password, _client_ip(request), settings)
    except auth.LockedError as exc:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc
    except auth.AuthError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    _set_cookie(response, token, settings)
    return Me(username=auth.normalize_username(data.username))


@router.post("/register", response_model=Me, status_code=status.HTTP_201_CREATED)
def register(
    data: Credentials,
    request: Request,
    response: Response,
    session: DbSession,
    settings: AppSettings,
) -> Me:
    if not settings.registration_enabled:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="registration is disabled")
    try:
        auth.create_user(session, data.username, data.password)
        token = auth.login(session, data.username, data.password, _client_ip(request), settings)
    except auth.AuthError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
    _set_cookie(response, token, settings)
    return Me(username=auth.normalize_username(data.username))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, session: DbSession) -> Response:
    auth.logout(session, request.cookies.get(SESSION_COOKIE))
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@router.get("/me", response_model=Me)
def me(user: CurrentUser) -> Me:
    return Me(username=user.username)
