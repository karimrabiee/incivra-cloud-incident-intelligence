"""HTTP-level protections for an unauthenticated, locally hosted dashboard.

* Security headers, including a strict Content-Security-Policy (no inline script
  or style, nothing loaded from other origins).
* Cross-site request protection: a malicious page in the same browser must not
  be able to create or delete monitors through http://127.0.0.1:8000. State-
  changing API calls are refused when the browser reports a cross-site origin,
  and request bodies must be JSON (which a plain HTML form cannot send).
"""

from __future__ import annotations

from urllib.parse import urlsplit

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'"
)
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}
_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        # Everything except static assets may contain account data.
        if not request.url.path.startswith("/static/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response


def _forbidden(reason: str) -> JSONResponse:
    return JSONResponse({"detail": reason}, status_code=403)


class CrossSiteRequestMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.method in _UNSAFE_METHODS and request.url.path.startswith("/api/"):
            if request.headers.get("sec-fetch-site") == "cross-site":
                return _forbidden("cross-site request refused")
            origin = request.headers.get("origin")
            if origin is not None:
                origin_host = urlsplit(origin).netloc.lower()
                if origin == "null" or origin_host != request.headers.get("host", "").lower():
                    return _forbidden("cross-origin request refused")
            if request.method in {"POST", "PUT", "PATCH"}:
                content_type = request.headers.get("content-type", "")
                if content_type.split(";", 1)[0].strip().lower() != "application/json":
                    return JSONResponse(
                        {"detail": "Content-Type must be application/json"}, status_code=415
                    )
        return await call_next(request)


class BodySizeLimitMiddleware:
    """Refuse request bodies above ``max_bytes`` before they are parsed.

    Checks Content-Length up front and counts streamed (chunked) bodies, so a
    client cannot make the API buffer megabytes of JSON.
    """

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] in {"GET", "HEAD", "OPTIONS"}:
            await self.app(scope, receive, send)
            return
        declared = dict(scope["headers"]).get(b"content-length")
        too_big = JSONResponse({"detail": "Request body too large"}, status_code=413)
        if declared is not None:
            try:
                if int(declared) > self.max_bytes:
                    await too_big(scope, receive, send)
                    return
            except ValueError:
                await JSONResponse({"detail": "Bad Content-Length"}, status_code=400)(
                    scope, receive, send
                )
                return
        received = 0
        started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise _BodyTooLargeError
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal started
            started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _BodyTooLargeError:
            if not started:
                await too_big(scope, receive, send)


class _BodyTooLargeError(Exception):
    pass
