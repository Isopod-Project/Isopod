"""Cross-origin protection for the dashboard and API (#144).

The frontend is served by the backend itself, so the browser only needs same-origin access.
Extra origins (the Vite dev server, a custom reverse proxy) are allowed through
ISOPOD_CORS_ORIGINS, a comma-separated list such as "http://localhost:5173".

A proxy that adds HTTPS is told apart by ISOPOD_PUBLIC_URL, never by forwarded headers (#229).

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


def normalize_origin(origin: str) -> str:
    return origin.strip().rstrip("/").lower()


def parse_origins(value: Optional[str]) -> List[str]:
    """Split the env var into normalized origins ("scheme://host[:port]", no trailing slash)."""
    origins = []
    for raw in (value or "").split(","):
        origin = normalize_origin(raw)
        if origin and origin not in origins:
            origins.append(origin)
    return origins


def allowed_origins_from_env() -> List[str]:
    return parse_origins(os.getenv("ISOPOD_CORS_ORIGINS"))


def public_origin_from_env() -> Optional[str]:
    """The https:// address people open when a proxy adds HTTPS (ISOPOD_PUBLIC_URL), as an origin (#229)."""
    value = normalize_origin(os.getenv("ISOPOD_PUBLIC_URL") or "")
    if not value:
        return None
    try:
        parts = urlsplit(value)
        valid = parts.scheme in ("http", "https") and parts.hostname and parts.port != 0 and value == f"{parts.scheme}://{parts.netloc}" and "@" not in value
    except ValueError:
        valid = False
    if not valid:
        print("Warning: ISOPOD_PUBLIC_URL is ignored. It has to look like https://isopod.example.com, without a path.")
        return None
    return value.removesuffix(":443" if parts.scheme == "https" else ":80")


def came_over_https(scheme: str, origin: Optional[str], host: Optional[str], public_origin: Optional[str]) -> bool:
    """Whether the browser used HTTPS. Behind a proxy that adds it, the request itself is plain HTTP, and its
    X-Forwarded-Proto header could come from anyone. So this compares the address with the one the admin set."""
    if scheme == "https":
        return True
    if not public_origin or not public_origin.startswith("https://"):
        return False
    # A proxy can rewrite Host, but not Origin, which browsers send with every POST
    if origin:
        return normalize_origin(origin) == public_origin
    return is_public_host(host, public_origin)


def is_public_host(host: Optional[str], public_origin: Optional[str]) -> bool:
    """Whether a request was sent to the address in ISOPOD_PUBLIC_URL."""
    if not public_origin:
        return False
    scheme, _, netloc = public_origin.partition("://")
    return (host or "").strip().lower().removesuffix(":443" if scheme == "https" else ":80") == netloc


def header(scope, name: bytes) -> Optional[str]:
    for key, value in scope.get("headers") or []:
        if key == name:
            return value.decode("latin-1")
    return None


def is_origin_allowed(origin: str, host: Optional[str], allowed: Iterable[str]) -> bool:
    """Same-origin (the Origin's host:port matches the Host header) or listed in `allowed`."""
    origin = normalize_origin(origin)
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

    def __init__(self, app, allowed_origins: Iterable[str] = (), public_origin: Optional[str] = None):
        self.app = app
        self.allowed = set(parse_origins(",".join(allowed_origins)))
        self.public_origin = public_origin
        if public_origin:
            self.allowed.add(public_origin)

    def _allows(self, origin: str, host: Optional[str]) -> bool:
        if is_public_host(host, self.public_origin):
            # The scheme is known here, so http://name is another site than https://name
            return normalize_origin(origin) in self.allowed
        return is_origin_allowed(origin, host, self.allowed)

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            needs_check = scope["type"] == "websocket" or scope.get("method", "GET").upper() not in SAFE_METHODS
            origin = header(scope, b"origin")
            # Browsers always send Origin on cross-site POSTs and WebSocket upgrades. A missing
            # Origin means a non-browser client (curl, scripts), which CSRF can't come from.
            if needs_check and origin is not None and not self._allows(origin, header(scope, b"host")):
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
