"""Cross-origin protection for the dashboard and API (#144).

The frontend is served by the backend itself, so the browser only needs same-origin access.
Extra origins (the Vite dev server, a custom reverse proxy) are allowed through
ISOPOD_CORS_ORIGINS, a comma-separated list such as "http://localhost:5173".

CORS alone doesn't stop a foreign page from sending a "simple" POST or opening a WebSocket,
so OriginGuardMiddleware also rejects state-changing requests and WebSocket upgrades whose
Origin header names another site.

SecurityHeadersMiddleware adds browser security headers to every HTTP response (#261).
"""
import os
from typing import Iterable, List, Optional
from urllib.parse import urlsplit

from starlette.responses import JSONResponse

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def parse_origins(value: Optional[str]) -> List[str]:
    """Split the env var into normalized origins ("scheme://host[:port]", no trailing slash)."""
    origins = []
    for raw in (value or "").split(","):
        origin = raw.strip().rstrip("/").lower()
        if origin and origin not in origins:
            origins.append(origin)
    return origins


def allowed_origins_from_env() -> List[str]:
    return parse_origins(os.getenv("ISOPOD_CORS_ORIGINS"))


def header(scope, name: bytes) -> Optional[str]:
    for key, value in scope.get("headers") or []:
        if key == name:
            return value.decode("latin-1")
    return None


def is_origin_allowed(origin: str, host: Optional[str], allowed: Iterable[str]) -> bool:
    """Same-origin (the Origin's host:port matches the Host header) or listed in `allowed`."""
    origin = origin.strip().rstrip("/").lower()
    if origin in allowed:
        return True
    if not host:
        return False
    parts = urlsplit(origin)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return False
    default_port = "443" if parts.scheme == "https" else "80"
    host = host.strip().lower()
    # "example.com" and "example.com:80" are the same origin for http
    return parts.netloc in (host, f"{host}:{default_port}") or f"{parts.netloc}:{default_port}" == host


async def deny(scope, receive, send, status: int, detail: str) -> None:
    """Reject an HTTP request or WebSocket upgrade with a JSON error."""
    response = JSONResponse(status_code=status, content={"detail": detail})
    if scope["type"] == "websocket" and "websocket.http.response" not in scope.get("extensions", {}):
        # Server can't send an HTTP response to an upgrade; closing before accept gives a 403
        await send({"type": "websocket.close", "code": 1008})
        return
    await response(scope, receive, send)


class OriginGuardMiddleware:
    """Pure ASGI middleware so it covers WebSocket upgrades as well as HTTP requests."""

    def __init__(self, app, allowed_origins: Iterable[str] = ()):
        self.app = app
        self.allowed = set(parse_origins(",".join(allowed_origins)))

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            needs_check = scope["type"] == "websocket" or scope.get("method", "GET").upper() not in SAFE_METHODS
            origin = header(scope, b"origin")
            # Browsers always send Origin on cross-site POSTs and WebSocket upgrades. A missing
            # Origin means a non-browser client (curl, scripts), which CSRF can't come from.
            if needs_check and origin is not None and not is_origin_allowed(origin, header(scope, b"host"), self.allowed):
                await deny(scope, receive, send, 403, "Cross-origin request blocked")
                return
        await self.app(scope, receive, send)


# script-src 'self' works because the built frontend loads only its own bundled scripts (no inline
# scripts, eval or CDNs). Styles, images and connections stay unrestricted: CodeMirror injects
# <style> tags, and mod icons load from Modrinth and CurseForge. The Vite dev server serves its own
# HTML, so this policy never reaches the dev frontend.
CONTENT_SECURITY_POLICY = "; ".join([
    "frame-ancestors 'none'",
    "script-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
])

SECURITY_HEADERS = [
    (b"content-security-policy", CONTENT_SECURITY_POLICY.encode("latin-1")),
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"same-origin"),
]


class SecurityHeadersMiddleware:
    """Pure ASGI middleware, so it also covers static files, file downloads, streaming responses
    and responses other middleware sends early (the origin guard's 403, CORS preflights).
    A header a route sets itself is kept."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers") or [])
                present = {key.lower() for key, _ in headers}
                headers.extend((key, value) for key, value in SECURITY_HEADERS if key not in present)
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)
