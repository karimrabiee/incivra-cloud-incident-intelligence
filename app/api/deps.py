from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.services import auth

SESSION_COOKIE = "ivr_session"

DbSession = Annotated[Session, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings)]


class NotAuthenticatedError(Exception):
    """Raised for requests without a valid session; main.py turns it into 401 or a redirect."""


def current_user(request: Request, session: DbSession, settings: AppSettings) -> auth.CurrentUser:
    user = auth.user_for_token(session, request.cookies.get(SESSION_COOKIE), settings)
    if user is None:
        raise NotAuthenticatedError
    return user


CurrentUser = Annotated[auth.CurrentUser, Depends(current_user)]
