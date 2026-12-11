"""Shared fixtures.

Tests run against a REAL PostgreSQL database (never SQLite), migrated with the
same Alembic migrations used in production. Point them at a dedicated, empty
database; every table is truncated between tests:

    export INCIVRA_TEST_DATABASE_URL=postgresql+psycopg://incivra:pass@127.0.0.1:5432/incivra_test
"""

from __future__ import annotations

import os

TEST_DB_URL = os.environ.get("INCIVRA_TEST_DATABASE_URL", "")
if not TEST_DB_URL:
    raise SystemExit(
        "Set INCIVRA_TEST_DATABASE_URL to a dedicated, disposable PostgreSQL database "
        "(it is truncated between tests). See README.md, section Tests."
    )
# Must be set before any app module reads settings.
os.environ["INCIVRA_DATABASE_URL"] = TEST_DB_URL
os.environ["INCIVRA_ALLOWED_HOSTS"] = "testserver,127.0.0.1,localhost"
os.environ.setdefault("INCIVRA_LOG_LEVEL", "WARNING")
os.environ["INCIVRA_SESSION_COOKIE_SECURE"] = "false"  # TestClient speaks plain http

import http.server  # noqa: E402
import socket  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
from collections.abc import Iterator  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.core.config import Settings, get_settings  # noqa: E402
from app.db.session import get_engine, get_sessionmaker  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def alembic_config() -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    return cfg


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> Iterator[None]:
    cfg = alembic_config()
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    yield
    get_engine().dispose()


@pytest.fixture(autouse=True)
def clean_tables() -> Iterator[None]:
    yield
    with get_engine().begin() as conn:
        # A test that leaks an open transaction makes this fail fast with a
        # lock-timeout error instead of hanging the whole run.
        conn.execute(text("SET LOCAL lock_timeout = '10s'"))
        conn.execute(text("TRUNCATE monitors, worker_heartbeats, users, auth_throttle CASCADE"))


@pytest.fixture
def settings() -> Settings:
    return get_settings()


@pytest.fixture
def sessions() -> sessionmaker[Session]:
    return get_sessionmaker()


PASSWORD = "correct horse battery"


def make_user(name: str) -> None:
    from app.services.auth import create_user

    with get_sessionmaker()() as s:
        create_user(s, name, PASSWORD)


def _logged_in_client(name: str) -> TestClient:
    from app.main import create_app

    make_user(name)
    test_client = TestClient(create_app())
    response = test_client.post("/api/auth/login", json={"username": name, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return test_client


@pytest.fixture
def anon_client() -> Iterator[TestClient]:
    """No session: every protected endpoint must refuse it."""
    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture
def client() -> Iterator[TestClient]:
    """Signed in as user 'alice'."""
    with _logged_in_client("alice") as test_client:
        yield test_client


@pytest.fixture
def other_client() -> Iterator[TestClient]:
    """Signed in as a second user 'bob' (separate cookie jar)."""
    with _logged_in_client("bob") as test_client:
        yield test_client


# --- a controllable local HTTP target ----------------------------------------


class _TargetState:
    def __init__(self) -> None:
        self.toggle_status = 200
        self.hits = 0


class _Handler(http.server.BaseHTTPRequestHandler):
    state: _TargetState

    def do_GET(self) -> None:
        self.state.hits += 1
        path = self.path.split("?", 1)[0]
        if path == "/ok":
            self._reply(200, b"ok")
        elif path == "/notfound":
            self._reply(404, b"missing")
        elif path == "/error":
            self._reply(500, b"boom")
        elif path == "/redirect-internal":
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif path == "/slow":
            time.sleep(6)
            self._reply(200, b"late")
        elif path == "/big":
            self.send_response(200)
            self.send_header("Content-Length", str(50 * 1024 * 1024))
            self.end_headers()
            try:
                chunk = b"x" * 65536
                for _ in range(800):
                    self.wfile.write(chunk)
            except OSError:
                pass  # client hung up without reading the body: expected
        elif path == "/drip":
            # Sends a valid status line, then one header byte every 0.4 s, so
            # no single read ever times out. Only a TOTAL deadline stops it.
            try:
                self.wfile.write(b"HTTP/1.1 200 OK\r\n")
                self.wfile.flush()
                for _ in range(40):
                    self.wfile.write(b"X")
                    self.wfile.flush()
                    time.sleep(0.4)
            except OSError:
                pass
            self.close_connection = True
        elif path == "/toggle":
            self._reply(self.state.toggle_status, b"toggle")
        else:
            self._reply(404, b"unknown")

    def _reply(self, status: int, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


class LocalTarget:
    def __init__(self) -> None:
        self.state = _TargetState()
        handler = type("Handler", (_Handler,), {"state": self.state})
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def url(self, path: str, host: str = "127.0.0.1") -> str:
        return f"http://{host}:{self.port}{path}"


@pytest.fixture(scope="session")
def target() -> Iterator[LocalTarget]:
    server = LocalTarget()
    yield server
    server.server.shutdown()


@pytest.fixture
def closed_port() -> int:
    """A port with nothing listening, for 'connection refused'."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


@pytest.fixture
def lab_settings(target: LocalTarget, closed_port: int) -> Settings:
    """Settings that allow the loopback test server. Used ONLY by engine tests."""
    return get_settings().model_copy(
        update={
            "allow_private_targets": True,
            "allowed_ports": [80, 443, target.port, closed_port],
            "min_interval_seconds": 10,
        }
    )
