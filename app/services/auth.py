"""Users, sessions and login throttling. Each function owns its transaction."""

from __future__ import annotations

import hashlib
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.passwords import hash_password, needs_rehash, password_problem, verify_password
from app.core.time import utcnow
from app.models import AuthThrottle, User, UserSession


@dataclass(frozen=True)
class CurrentUser:
    id: uuid.UUID
    username: str


USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,63}$")


class AuthError(ValueError):
    """Message is safe to show to the client."""


class LockedError(AuthError):
    pass


def normalize_username(raw: str) -> str:
    return raw.strip().lower()


def create_user(session: Session, username: str, password: str) -> User:
    name = normalize_username(username)
    if not USERNAME_RE.match(name):
        raise AuthError("username must be 3-64 characters: letters, digits, '.', '_' or '-'")
    problem = password_problem(password)
    if problem:
        raise AuthError(problem)
    user = User(username=name, password_hash=hash_password(password))
    try:
        with session.begin():
            session.add(user)
    except IntegrityError as exc:
        raise AuthError("username is already taken") from exc
    return user


def set_password(session: Session, username: str, password: str) -> None:
    problem = password_problem(password)
    if problem:
        raise AuthError(problem)
    with session.begin():
        user = session.scalar(
            select(User).where(User.username == normalize_username(username)).with_for_update()
        )
        if user is None:
            raise AuthError("no such user")
        user.password_hash = hash_password(password)
        # A new password revokes every existing session.
        session.execute(delete(UserSession).where(UserSession.user_id == user.id))


# --- throttling --------------------------------------------------------------
def _keys(username: str, ip: str) -> list[str]:
    return [f"user:{username[:64]}", f"ip:{ip[:64]}"]


def _check_not_locked(session: Session, keys: list[str]) -> None:
    now = utcnow()
    rows = session.scalars(select(AuthThrottle).where(AuthThrottle.key.in_(keys))).all()
    if any(r.locked_until and r.locked_until > now for r in rows):
        raise LockedError("too many failed attempts; try again later")


def _record_failure(session: Session, keys: list[str], settings: Settings) -> None:
    now = utcnow()
    with session.begin():
        for key in keys:
            row = session.get(AuthThrottle, key, with_for_update=True)
            if row is None:
                session.execute(
                    insert(AuthThrottle)
                    .values(key=key, failures=1, window_started_at=now)
                    .on_conflict_do_nothing()
                )
                continue
            if now - row.window_started_at > timedelta(seconds=settings.login_window_seconds):
                row.failures, row.window_started_at, row.locked_until = 1, now, None
            else:
                row.failures += 1
                # The per-IP key tolerates shared addresses: ten times the per-user budget.
                limit = settings.login_max_failures * (10 if key.startswith("ip:") else 1)
                if row.failures >= limit:
                    row.locked_until = now + timedelta(seconds=settings.login_lock_seconds)


def _clear_user_failures(session: Session, username: str) -> None:
    with session.begin():
        session.execute(delete(AuthThrottle).where(AuthThrottle.key == f"user:{username[:64]}"))


# --- login / sessions -----------------------------------------------------------
def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def login(session: Session, username: str, password: str, ip: str, settings: Settings) -> str:
    """Return a new session token, or raise AuthError / LockedError."""
    name = normalize_username(username)[:64]
    keys = _keys(name, ip)
    _check_not_locked(session, keys)
    row = session.execute(
        select(User.id, User.password_hash, User.is_active).where(User.username == name)
    ).first()
    session.rollback()  # end the read transaction; later writes use begin()
    user_id, stored_hash, active = (row[0], row[1], row[2]) if row else (None, None, False)
    ok = verify_password(stored_hash, password)
    if not ok or user_id is None or not active:
        _record_failure(session, keys, settings)
        raise AuthError("invalid username or password")
    _clear_user_failures(session, name)
    if needs_rehash(stored_hash):
        with session.begin():
            session.execute(
                User.__table__.update()
                .where(User.id == user_id)
                .values(password_hash=hash_password(password))
            )
    token = secrets.token_urlsafe(32)
    now = utcnow()
    with session.begin():
        session.add(
            UserSession(
                token_hash=_hash_token(token),
                user_id=user_id,
                created_at=now,
                last_seen_at=now,
                expires_at=now + timedelta(seconds=settings.session_max_age_seconds),
            )
        )
        # Opportunistic clean-up of this user's dead sessions.
        session.execute(
            delete(UserSession).where(UserSession.user_id == user_id, UserSession.expires_at < now)
        )
    return token


def user_for_token(session: Session, token: str | None, settings: Settings) -> CurrentUser | None:
    """Return the authenticated user for a session cookie, or None."""
    if not token:
        return None
    now = utcnow()
    token_hash = _hash_token(token)
    found = session.execute(
        select(
            UserSession.last_seen_at,
            UserSession.expires_at,
            User.id,
            User.username,
            User.is_active,
        )
        .join(User, User.id == UserSession.user_id)
        .where(UserSession.token_hash == token_hash)
    ).first()
    session.rollback()
    if found is None:
        return None
    last_seen, expires_at, user_id, username, active = found
    idle = timedelta(seconds=settings.session_idle_seconds)
    if expires_at <= now or now - last_seen > idle:
        with session.begin():
            session.execute(delete(UserSession).where(UserSession.token_hash == token_hash))
        return None
    if not active:
        return None
    if now - last_seen > timedelta(seconds=60):  # avoid a write per request
        with session.begin():
            session.execute(
                UserSession.__table__.update()
                .where(UserSession.token_hash == token_hash)
                .values(last_seen_at=now)
            )
    return CurrentUser(user_id, username)


def logout(session: Session, token: str | None) -> None:
    if not token:
        return
    with session.begin():
        session.execute(delete(UserSession).where(UserSession.token_hash == _hash_token(token)))
