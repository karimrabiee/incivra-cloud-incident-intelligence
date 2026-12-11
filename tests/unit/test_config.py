import pytest
from pydantic import ValidationError
from sqlalchemy.engine import make_url

from app.core.config import Settings
from app.core.logging import redact_url

URL = "postgresql+psycopg://u:p@db:5432/x"


def test_database_url_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INCIVRA_DATABASE_URL", raising=False)
    with pytest.raises(ValidationError, match="database_url"):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_wrong_driver_rejected() -> None:
    with pytest.raises(ValidationError, match="postgresql\\+psycopg"):
        Settings(database_url="postgresql://u:p@db/x", _env_file=None)  # type: ignore[call-arg]


def test_csv_lists_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INCIVRA_ALLOWED_HOSTS", "a.example, b.example")
    monkeypatch.setenv("INCIVRA_ALLOWED_PORTS", "443,8443")
    s = Settings(database_url=URL, _env_file=None)  # type: ignore[call-arg]
    assert s.allowed_hosts == ["a.example", "b.example"]
    assert s.allowed_ports == [443, 8443]


def test_secret_not_in_repr() -> None:
    s = Settings(database_url=URL, _env_file=None)  # type: ignore[call-arg]
    assert "u:p@" not in repr(s)


def test_defaults_match_specification() -> None:
    s = Settings(database_url=URL, _env_file=None)  # type: ignore[call-arg]
    assert (s.check_timeout_seconds, s.failure_threshold, s.allow_private_targets) == (
        5.0,
        2,
        False,
    )


def test_redact_url() -> None:
    assert (
        redact_url("https://u:p@ex.com:8443/a?token=s3cret#f") == "https://ex.com:8443/a?<redacted>"
    )
    assert redact_url("http://ex.com/") == "http://ex.com/"


def test_lease_must_outlive_check_timeout() -> None:
    with pytest.raises(ValidationError, match="worker_lease_seconds"):
        Settings(  # type: ignore[call-arg]
            database_url=URL, worker_lease_seconds=10, check_timeout_seconds=30, _env_file=None
        )


def test_worker_offline_threshold_scales_with_heartbeat() -> None:
    from app.services.stats import worker_stale_after

    assert worker_stale_after(10).total_seconds() == 30
    assert worker_stale_after(60).total_seconds() == 180


def _no_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INCIVRA_DATABASE_URL", raising=False)


def test_database_can_be_given_as_separate_parts(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_url(monkeypatch)
    s = Settings(db_host="db.internal", db_user="incivra_app", db_password="pw", _env_file=None)  # type: ignore[call-arg]
    assert s.sqlalchemy_url == (
        "postgresql+psycopg://incivra_app:pw@db.internal:5432/incivra?sslmode=require"
    )


def test_password_with_special_characters_is_escaped(monkeypatch: pytest.MonkeyPatch) -> None:
    """RDS-generated passwords can contain characters that break a hand-built URL."""
    _no_url(monkeypatch)
    password = "a:b@c/d?e#f%g&h=i+j k"
    s = Settings(db_host="h", db_user="u", db_password=password, _env_file=None)  # type: ignore[call-arg]
    parsed = make_url(s.sqlalchemy_url)
    assert parsed.password == password
    assert parsed.host == "h"
    assert parsed.database == "incivra"


def test_parts_are_all_required_together(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_url(monkeypatch)
    with pytest.raises(ValidationError, match="database_url is required"):
        Settings(db_host="h", db_user="u", _env_file=None)  # type: ignore[call-arg]


def test_url_and_parts_together_are_rejected() -> None:
    with pytest.raises(ValidationError, match="not both"):
        Settings(database_url=URL, db_host="h", db_user="u", db_password="p", _env_file=None)  # type: ignore[call-arg]


def test_unknown_sslmode_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_url(monkeypatch)
    with pytest.raises(ValidationError, match="db_sslmode"):
        Settings(db_host="h", db_user="u", db_password="p", db_sslmode="yes", _env_file=None)  # type: ignore[call-arg]


def test_password_never_appears_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_url(monkeypatch)
    s = Settings(db_host="h", db_user="u", db_password="super-secret-value", _env_file=None)  # type: ignore[call-arg]
    assert "super-secret-value" not in repr(s)
    assert "super-secret-value" not in str(s.model_dump())
