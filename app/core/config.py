"""Application settings, loaded from environment variables (prefix INCIVRA_).

Every value has a safe local default except the database URL, which is required:
the app refuses to start without it rather than guessing a connection string.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy.engine import URL


def _split_csv(value: object) -> object:
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="INCIVRA_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Database -------------------------------------------------------
    # Two ways to say where the database is. Exactly one must be complete:
    #   1. database_url          local development, Docker Compose, tests
    #   2. db_host + db_user + db_password (+ db_name, db_port, db_sslmode)
    #                            AWS: the password arrives as its own secret, so Terraform never
    #                            stitches it into a URL (and it never sits in Terraform state)
    database_url: SecretStr | None = Field(
        default=None,
        description="SQLAlchemy URL, e.g. postgresql+psycopg://user:pass@host:5432/db",
    )
    db_host: str | None = Field(default=None, min_length=1)
    db_port: int = Field(default=5432, ge=1, le=65_535)
    db_name: str = Field(default="incivra", min_length=1)
    db_user: str | None = Field(default=None, min_length=1)
    db_password: SecretStr | None = Field(default=None, repr=False)
    db_sslmode: str = Field(default="require")
    # Used only by `python -m app.cli migrate` (the one-off migration task): the unprivileged
    # role the API and worker connect as. The migration task itself connects as the owner.
    app_db_user: str | None = Field(default=None, min_length=1, max_length=63)
    app_db_password: SecretStr | None = Field(default=None, repr=False)
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=5, ge=0, le=50)
    db_pool_timeout_seconds: int = Field(default=10, ge=1, le=60)

    # --- HTTP API ---------------------------------------------------------
    # Hosts the API answers to (TrustedHostMiddleware). Protects the
    # unauthenticated dashboard against DNS-rebinding from a malicious page.
    allowed_hosts: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["127.0.0.1", "localhost"]
    )
    log_level: str = Field(default="INFO")
    enable_docs: bool = Field(default=False)  # /docs, /redoc, /openapi.json
    max_request_body_bytes: int = Field(default=16_384, ge=1_024, le=1_048_576)

    # --- Authentication -----------------------------------------------------
    # Secure cookies are the default; set false ONLY for plain-http local use.
    session_cookie_secure: bool = Field(default=True)
    session_idle_seconds: int = Field(default=12 * 3600, ge=300)
    session_max_age_seconds: int = Field(default=7 * 86_400, ge=3600)
    registration_enabled: bool = Field(default=False)  # users are created with the CLI otherwise
    login_max_failures: int = Field(default=5, ge=3, le=50)
    login_lock_seconds: int = Field(default=900, ge=30)
    login_window_seconds: int = Field(default=900, ge=30)
    # Prometheus endpoint /metrics is disabled unless a bearer token (16+ chars) is set.
    metrics_token: str | None = Field(default=None, min_length=16, repr=False)
    incident_retention_days: int = Field(default=365, ge=31, le=3650)
    max_monitors_per_user: int = Field(default=50, ge=1, le=10_000)

    # --- Monitoring rules -------------------------------------------------
    check_timeout_seconds: float = Field(default=5.0, gt=0, le=30)
    failure_threshold: int = Field(default=2, ge=1, le=10)
    min_interval_seconds: int = Field(default=30, ge=10)
    max_interval_seconds: int = Field(default=86_400, le=604_800)
    max_monitors: int = Field(default=200, ge=1, le=10_000)
    allowed_ports: Annotated[list[int], NoDecode] = Field(default_factory=lambda: [80, 443])
    # Only for automated tests and isolated labs. Never enable on a host that
    # can reach a cloud metadata endpoint or internal services.
    allow_private_targets: bool = Field(default=False)

    # --- Worker -----------------------------------------------------------
    worker_concurrency: int = Field(default=10, ge=1, le=100)
    worker_poll_seconds: float = Field(default=2.0, gt=0, le=60)
    worker_lease_seconds: int = Field(default=30, ge=10, le=600)
    worker_shutdown_grace_seconds: float = Field(default=20.0, gt=0, le=120)
    worker_heartbeat_seconds: float = Field(default=10.0, gt=0, le=120)
    # Liveness endpoint (127.0.0.1 only) for the container health check; 0 turns it off.
    worker_health_port: int = Field(default=8081, ge=0, le=65_535)
    # The health check fails when the loop has not turned for this long.
    worker_liveness_max_age_seconds: float = Field(default=120.0, ge=30, le=3600)
    # Set (for example "incivra-prod") to print CloudWatch metric lines once a minute.
    metrics_deployment: str | None = Field(default=None, pattern=r"^[A-Za-z0-9._-]{1,64}$")
    metrics_every_seconds: float = Field(default=60.0, ge=10, le=600)
    # Must exceed the longest statistics window (30 d) so "30 d" uptime never
    # silently covers less than 30 days.
    retention_days: int = Field(default=35, ge=31, le=3650)
    retention_batch_size: int = Field(default=5_000, ge=100, le=100_000)
    retention_every_seconds: int = Field(default=3_600, ge=60)

    @field_validator("allowed_hosts", "allowed_ports", mode="before")
    @classmethod
    def _csv(cls, value: object) -> object:
        return _split_csv(value)

    @field_validator("database_url")
    @classmethod
    def _psycopg_driver(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not value.get_secret_value().startswith("postgresql+psycopg://"):
            raise ValueError("database_url must start with postgresql+psycopg://")
        return value

    @field_validator("db_sslmode")
    @classmethod
    def _sslmode(cls, value: str) -> str:
        allowed = {"disable", "allow", "prefer", "require", "verify-ca", "verify-full"}
        if value not in allowed:
            raise ValueError(f"db_sslmode must be one of {sorted(allowed)}")
        return value

    @model_validator(mode="after")
    def _database_is_configured(self) -> Settings:
        has_url = self.database_url is not None
        parts = [self.db_host, self.db_user, self.db_password]
        has_parts = all(p is not None for p in parts)
        if has_url and any(p is not None for p in parts):
            raise ValueError("set database_url or db_host/db_user/db_password, not both")
        if not has_url and not has_parts:
            raise ValueError(
                "database_url is required (or db_host, db_user and db_password together)"
            )
        return self

    @property
    def sqlalchemy_url(self) -> str:
        """The connection URL with the password included. Never log this value."""
        if self.database_url is not None:
            return self.database_url.get_secret_value()
        assert self.db_password is not None  # the validator guarantees it
        return URL.create(
            "postgresql+psycopg",
            username=self.db_user,
            password=self.db_password.get_secret_value(),  # URL.create escapes special characters
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
            query={"sslmode": self.db_sslmode},
        ).render_as_string(hide_password=False)

    @field_validator("allowed_ports")
    @classmethod
    def _ports(cls, value: list[int]) -> list[int]:
        if not value or any(not 1 <= port <= 65_535 for port in value):
            raise ValueError("allowed_ports must be a non-empty list of 1-65535")
        return value

    @field_validator("log_level")
    @classmethod
    def _level(cls, value: str) -> str:
        upper = value.upper()
        if upper not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
            raise ValueError("log_level must be DEBUG, INFO, WARNING or ERROR")
        return upper

    @model_validator(mode="after")
    def _lease_outlives_check(self) -> Settings:
        if self.worker_lease_seconds < self.check_timeout_seconds + 10:
            raise ValueError(
                "worker_lease_seconds must be at least check_timeout_seconds + 10, "
                "otherwise a running check can lose its lease to another worker"
            )
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from the environment
