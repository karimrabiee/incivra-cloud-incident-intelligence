"""FastAPI application factory.

Run:  uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.deps import NotAuthenticatedError
from app.api.routes import auth, health, incidents, metrics, monitors
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.security import (
    SECURITY_HEADERS,
    BodySizeLimitMiddleware,
    CrossSiteRequestMiddleware,
    SecurityHeadersMiddleware,
)
from app.db.session import get_engine
from app.web import pages

logger = logging.getLogger(__name__)


class HostCheckMiddleware(TrustedHostMiddleware):
    """Host allow-list, except for the liveness probe.

    Load balancers and container runtimes probe by IP address, so their Host header
    never matches the public name. ``/health`` returns a constant and touches nothing.
    """

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and scope["path"] == "/health":
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    logger.info("api starting")
    yield
    get_engine().dispose()  # close pooled connections on shutdown (SIGTERM)
    logger.info("api stopped")


def create_app() -> FastAPI:
    settings = get_settings()  # fails fast if INCIVRA_DATABASE_URL is missing
    configure_logging(settings.log_level)

    app = FastAPI(
        title="INCIVRA",
        version="0.5.0",
        description="Website and API uptime monitoring.",
        lifespan=lifespan,
        docs_url="/docs" if settings.enable_docs else None,
        redoc_url="/redoc" if settings.enable_docs else None,
        openapi_url="/openapi.json" if settings.enable_docs else None,
    )
    # Starlette runs the last-added middleware first: host -> body limit -> CSRF -> headers.
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(CrossSiteRequestMiddleware)
    app.add_middleware(metrics.RequestMetricsMiddleware)
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_body_bytes)
    app.add_middleware(HostCheckMiddleware, allowed_hosts=settings.allowed_hosts)

    @app.exception_handler(NotAuthenticatedError)
    async def unauthenticated(request: Request, _exc: NotAuthenticatedError) -> Response:
        path = request.url.path
        if path.startswith(("/api/", "/ui/")):
            return JSONResponse(
                {"detail": "Not authenticated"}, status_code=401, headers=SECURITY_HEADERS
            )
        return RedirectResponse("/login", status_code=303, headers=SECURITY_HEADERS)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception) -> JSONResponse:
        # Full detail goes to the log; the client gets nothing it could exploit.
        logger.exception("unhandled error path=%s", request.url.path)
        # This handler runs outside the middleware stack, so add headers here too.
        return JSONResponse(
            {"detail": "Internal server error"}, status_code=500, headers=SECURITY_HEADERS
        )

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(metrics.router)
    app.include_router(monitors.router)
    app.include_router(incidents.router)
    app.include_router(pages.router)
    return app
