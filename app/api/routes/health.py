"""Liveness and readiness probes, in the shape ECS and Kubernetes health checks expect.

/health        -> the process is up (never touches the database)
/health/ready  -> the process can serve traffic (runs SELECT 1, 2-second timeout)
"""

from __future__ import annotations

import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import DbSession

router = APIRouter(tags=["health"])
logger = logging.getLogger(__name__)


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready")
def ready(session: DbSession) -> JSONResponse:
    try:
        session.execute(text("SET LOCAL statement_timeout = 2000"))
        session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.warning("readiness check failed: database unavailable")
        return JSONResponse({"status": "unavailable", "database": "error"}, status_code=503)
    finally:
        session.rollback()
    return JSONResponse({"status": "ready", "database": "ok"})
