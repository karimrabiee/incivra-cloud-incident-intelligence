"""Operator commands:  python -m app.cli <command>

create-user --username NAME           (password read from the prompt or INCIVRA_NEW_PASSWORD)
set-password --username NAME          (also revokes the user's sessions)
claim-monitors --username NAME        (assign monitors that predate authentication)
migrate                               (alembic upgrade head, then create/sync the unprivileged
                                       application database role when INCIVRA_APP_DB_USER and
                                       INCIVRA_APP_DB_PASSWORD are set; the one-off ECS task)
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys

from alembic import command
from alembic.config import Config
from sqlalchemy import select, update

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.provisioning import ProvisioningError, provision_app_role
from app.db.session import get_engine, get_sessionmaker
from app.models import Monitor, User
from app.services import auth


def _password(confirm: bool) -> str:
    env = os.environ.get("INCIVRA_NEW_PASSWORD")
    if env:
        return env
    first = getpass.getpass("Password: ")
    if confirm and getpass.getpass("Repeat password: ") != first:
        raise SystemExit("passwords do not match")
    return first


def migrate() -> int:
    """Run as the schema owner. Fails (non-zero) on any error so the pipeline stops."""
    settings = get_settings()
    # Validate before touching the schema: a bad role name must not leave a half-done release.
    if bool(settings.app_db_user) != bool(settings.app_db_password):
        print("error: set both app_db_user and app_db_password, or neither", file=sys.stderr)
        return 1
    try:
        command.upgrade(Config("alembic.ini"), "head")
        if settings.app_db_user and settings.app_db_password:
            provision_app_role(
                settings.sqlalchemy_url,
                role=settings.app_db_user,
                password=settings.app_db_password.get_secret_value(),
            )
    except ProvisioningError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("migrate")
    for name in ("create-user", "set-password", "claim-monitors"):
        sub.add_parser(name).add_argument("--username", required=True)
    args = parser.parse_args(argv)

    configure_logging(get_settings().log_level)
    if args.command == "migrate":
        return migrate()
    session = get_sessionmaker()()
    try:
        username = auth.normalize_username(args.username)
        if args.command == "create-user":
            auth.create_user(session, username, _password(confirm=True))
            print(f"created user {username}")
        elif args.command == "set-password":
            auth.set_password(session, username, _password(confirm=True))
            print(f"password updated for {username}; existing sessions revoked")
        else:
            with session.begin():
                user_id = session.scalar(select(User.id).where(User.username == username))
                if user_id is None:
                    raise auth.AuthError("no such user")
                result = session.execute(
                    update(Monitor).where(Monitor.owner_id.is_(None)).values(owner_id=user_id)
                )
            print(f"assigned {result.rowcount} monitor(s) to {username}")
    except auth.AuthError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        session.close()
        get_engine().dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
