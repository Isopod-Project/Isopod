"""Dashboard login (#143).

One admin account, created on first run through the dashboard. The password is stored as an
argon2 hash and sessions as SHA-256 hashes of random tokens, in .isopod_auth.json under
SERVERS_DIR. Every /api route and WebSocket needs a session cookie except the few in
PUBLIC_PATHS. Deleting the file puts Isopod back into first-run setup.

First-run setup needs a one-time setup code (#228). While there's no admin, Isopod keeps a random
code in .isopod_setup_code next to the credentials file and prints it in the container log, so
only someone who can read the host's files or `docker logs` can create the admin. No API route
returns it. Creating the admin deletes the file.
"""
import hashlib
import json
import os
import re
import secrets
import threading
import time
from typing import Dict, List, Optional, Tuple

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from . import security

SESSION_COOKIE = "isopod_session"
SESSION_TTL = 30 * 24 * 3600
# A browser that has logged in before gets a device cookie (#260). It grants no access by itself;
# it only gives that browser its own failed-login counter, so failures from other clients can't
# lock it out.
DEVICE_COOKIE = "isopod_device"
DEVICE_TTL = 365 * 24 * 3600
MIN_PASSWORD_LENGTH = 8
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,32}$")

# Failed logins allowed per counter within the window before that counter gets 429s. A browser
# with a valid device cookie has its own counter. Every other login shares its client address's
# counter, and behind Docker's port mapping or a proxy every client has the same address.
MAX_FAILED_LOGINS = 10
FAILED_LOGIN_WINDOW = 15 * 60

# Setup code: 12 characters without look-alikes (0/O, 1/I/L), about 59 bits, shown as XXXX-XXXX-XXXX
SETUP_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
SETUP_CODE_LENGTH = 12
SETUP_CODE_FILE = ".isopod_setup_code"

PUBLIC_PATHS = {"/api/health", "/api/auth/status", "/api/auth/login", "/api/auth/setup", "/api/auth/logout"}

_hasher = PasswordHasher()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


UNREADABLE = "Isopod's login file is unreadable. Check the logs."
LOCKED_SHARED = (
    "Too many failed logins from this network address. Try again in a few minutes, "
    "or log in from a browser you've used to log in to Isopod before."
)
LOCKED_KNOWN = "Too many failed logins from this browser. Try again in a few minutes."
WRONG_SETUP_CODE = (
    "Wrong setup code. Run docker logs isopod on the machine running Isopod, "
    "or open .isopod_setup_code in Isopod's servers folder."
)


def _normalize_code(code: str) -> str:
    return "".join(ch for ch in code.upper() if ch.isalnum())


def _format_code(code: str) -> str:
    return "-".join(code[i:i + 4] for i in range(0, len(code), 4))


class AuthStoreError(HTTPException):
    """The credentials file exists but can't be read. Fail closed rather than re-open setup."""

    def __init__(self, reason: str):
        print(f"Auth: {reason}")
        super().__init__(status_code=503, detail=UNREADABLE)


class AuthStore:
    def __init__(self, path: str, code_path: Optional[str] = None):
        self.path = path
        self.code_path = code_path or os.path.join(os.path.dirname(os.path.abspath(path)), SETUP_CODE_FILE)
        self._lock = threading.Lock()
        self._failed: Dict[str, List[float]] = {}
        self._printed_code: Optional[str] = None

    def _load(self) -> Optional[dict]:
        if not os.path.exists(self.path):
            return None
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not data.get("username") or not data.get("password_hash"):
                raise ValueError("missing credentials")
            data.setdefault("sessions", {})
            data.setdefault("devices", {})
            return data
        except (OSError, ValueError, AttributeError) as e:
            raise AuthStoreError(f"Can't read {self.path}: {e}") from e

    def _save(self, data: dict) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        tmp = self.path + ".tmp"
        # Owner-only: the file holds the password hash and live session hashes
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, self.path)

    def setup(self, username: str, password: str, code: str) -> Tuple[str, str]:
        """Create the admin account and return (session token, device token).

        Needs the current setup code. Fails once an admin exists, so a second or concurrent
        setup can never replace the first admin.
        """
        with self._lock:
            if self._load() is not None:
                raise HTTPException(status_code=409, detail="Isopod is already set up.")
            # No lockout for wrong codes: behind Docker's port mapping every client shares one
            # address, so one would let anyone on the network block setup (see #260). Guessing
            # a 59-bit code over HTTP isn't practical.
            expected = self._setup_code_locked()
            if not secrets.compare_digest(_normalize_code(code).encode(), expected.encode()):
                raise HTTPException(status_code=403, detail=WRONG_SETUP_CODE)
            data = {"username": username, "password_hash": _hasher.hash(password), "sessions": {}, "devices": {}}
            token = self._new_session(data)
            device = self._new_device(data)
            self._save(data)
            self._remove_setup_code()
            return token, device

    def setup_code(self) -> Optional[str]:
        """The current setup code while setup is pending (creating one if needed), else None."""
        with self._lock:
            if self._load() is not None:
                self._remove_setup_code()
                return None
            return self._setup_code_locked()

    def announce_setup_code(self) -> None:
        """Print the setup code to the log while setup is pending. Called at startup."""
        try:
            code = self.setup_code()
        except AuthStoreError:
            return  # Already logged; setup stays closed until the file is fixed
        if code and code != self._printed_code:
            self._print_code(code)

    def _print_code(self, code: str) -> None:
        self._printed_code = code
        print(f"Isopod setup code: {_format_code(code)} (also saved in {self.code_path}). "
              "Enter it in the dashboard to create the admin account.", flush=True)

    def _setup_code_locked(self) -> str:
        """Read the saved setup code, or make, save and print a new one. Caller holds the lock."""
        try:
            with open(self.code_path, "r", encoding="utf-8") as f:
                code = _normalize_code(f.read())
            if len(code) == SETUP_CODE_LENGTH and all(ch in SETUP_CODE_ALPHABET for ch in code):
                return code
        except FileNotFoundError:
            pass
        except OSError as e:
            raise AuthStoreError(f"Can't read {self.code_path}: {e}") from e
        code = "".join(secrets.choice(SETUP_CODE_ALPHABET) for _ in range(SETUP_CODE_LENGTH))
        try:
            os.makedirs(os.path.dirname(self.code_path), exist_ok=True)
            tmp = self.code_path + ".tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(_format_code(code) + "\n")
            os.replace(tmp, self.code_path)
        except OSError as e:
            raise AuthStoreError(f"Can't write {self.code_path}: {e}") from e
        self._print_code(code)
        return code

    def _remove_setup_code(self) -> None:
        try:
            os.remove(self.code_path)
        except FileNotFoundError:
            pass
        except OSError as e:
            # The admin exists, so setup is closed whether or not the stale file goes
            print(f"Auth: couldn't remove {self.code_path}: {e}")

    def login(self, username: str, password: str, client: str, device: Optional[str] = None) -> Tuple[str, str]:
        """Check the password and return (session token, device token).

        Failures count against the browser's own device counter when it sends a valid device
        cookie, and against the client address's shared counter otherwise.
        """
        with self._lock:
            data = self._load()
            if data is None:
                raise HTTPException(status_code=409, detail="Isopod isn't set up yet.")
            known_device = bool(device) and self._device_valid(data, device)
            key = "device:" + _token_hash(device) if known_device else "addr:" + client
            now = time.time()
            recent = [t for t in self._failed.get(key, []) if now - t < FAILED_LOGIN_WINDOW]
            self._failed[key] = recent
            if len(recent) >= MAX_FAILED_LOGINS:
                retry = int(FAILED_LOGIN_WINDOW - (now - recent[0])) + 1
                raise HTTPException(
                    status_code=429,
                    detail=LOCKED_KNOWN if known_device else LOCKED_SHARED,
                    headers={"Retry-After": str(retry)},
                )
            ok = secrets.compare_digest(username.lower(), data["username"].lower())
            try:
                # Verify even on a wrong username so both cases take the same time
                _hasher.verify(data["password_hash"], password)
            except (VerificationError, InvalidHashError):
                ok = False
            if not ok:
                recent.append(now)
                raise HTTPException(status_code=401, detail="Wrong username or password.")
            # Only this counter resets: a correct login mustn't clear an attacker's failures
            # on the shared address counter.
            self._failed.pop(key, None)
            if _hasher.check_needs_rehash(data["password_hash"]):
                data["password_hash"] = _hasher.hash(password)
            token = self._new_session(data)
            if not known_device:
                device = self._new_device(data)
            self._save(data)
            return token, device

    def change_password(self, token: str, current: str, new: str) -> Tuple[str, str]:
        """Set a new password, end every session and forget every device. Return a fresh
        (session token, device token) for the caller."""
        with self._lock:
            data = self._load()
            if data is None or not self._session_valid(data, token):
                raise HTTPException(status_code=401, detail="Not logged in.")
            try:
                _hasher.verify(data["password_hash"], current)
            except (VerificationError, InvalidHashError):
                raise HTTPException(status_code=400, detail="Current password is wrong.")
            data["password_hash"] = _hasher.hash(new)
            data["sessions"] = {}
            data["devices"] = {}
            new_token = self._new_session(data)
            device = self._new_device(data)
            self._save(data)
            return new_token, device

    def logout(self, token: str) -> None:
        with self._lock:
            data = self._load()
            if data and data["sessions"].pop(_token_hash(token), None) is not None:
                self._save(data)

    def username_for(self, token: Optional[str]) -> Optional[str]:
        if not token:
            return None
        with self._lock:
            data = self._load()
            if data is None or not self._session_valid(data, token):
                return None
            return data["username"]

    @staticmethod
    def _session_valid(data: dict, token: str) -> bool:
        expires = data["sessions"].get(_token_hash(token))
        return expires is not None and expires > time.time()

    @staticmethod
    def _device_valid(data: dict, device: str) -> bool:
        expires = data["devices"].get(_token_hash(device))
        return expires is not None and expires > time.time()

    @staticmethod
    def _new_device(data: dict) -> str:
        now = time.time()
        data["devices"] = {h: exp for h, exp in data["devices"].items() if exp > now}
        device = secrets.token_urlsafe(32)
        data["devices"][_token_hash(device)] = now + DEVICE_TTL
        return device

    @staticmethod
    def _new_session(data: dict) -> str:
        now = time.time()
        data["sessions"] = {h: exp for h, exp in data["sessions"].items() if exp > now}
        token = secrets.token_urlsafe(32)
        data["sessions"][_token_hash(token)] = now + SESSION_TTL
        return token


def _cookie(scope) -> Optional[str]:
    raw = security.header(scope, b"cookie")
    if not raw:
        return None
    for part in raw.split(";"):
        name, _, value = part.strip().partition("=")
        if name == SESSION_COOKIE:
            return value
    return None


class AuthMiddleware:
    """Returns 401 for /api requests and WebSockets without a valid session."""

    def __init__(self, app, store: AuthStore):
        self.app = app
        self.store = store

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            path = scope.get("path", "")
            is_api = path == "/api" or path.startswith("/api/")
            preflight = scope["type"] == "http" and scope.get("method") == "OPTIONS"
            if is_api and path not in PUBLIC_PATHS and not preflight:
                try:
                    user = self.store.username_for(_cookie(scope))
                except AuthStoreError:
                    await security.deny(scope, receive, send, 503, UNREADABLE)
                    return
                if user is None:
                    await security.deny(scope, receive, send, 401, "Not logged in.")
                    return
                scope.setdefault("state", {})["user"] = user
        await self.app(scope, receive, send)


class Credentials(BaseModel):
    username: str
    password: str


class SetupRequest(Credentials):
    setup_code: str = ""


class PasswordChange(BaseModel):
    current_password: str
    new_password: str


def _validate_new_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise HTTPException(status_code=400, detail=f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")


def _set_session_cookie(request: Request, response: Response, tokens: Tuple[str, str]) -> None:
    """Set the session cookie and the device cookie from a (session, device) token pair."""
    token, device = tokens
    for name, value, ttl in ((SESSION_COOKIE, token, SESSION_TTL), (DEVICE_COOKIE, device, DEVICE_TTL)):
        response.set_cookie(
            name,
            value,
            max_age=ttl,
            path="/",
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
        )


def create_router(store: AuthStore) -> APIRouter:
    router = APIRouter(prefix="/api/auth")

    @router.get("/status")
    def status(request: Request):
        # setup_code() also makes the code again after the credentials file is deleted (recovery)
        setup_done = store.setup_code() is None
        user = store.username_for(request.cookies.get(SESSION_COOKIE)) if setup_done else None
        return {"setup_required": not setup_done, "authenticated": user is not None, "username": user}

    @router.post("/setup")
    def setup(creds: SetupRequest, request: Request, response: Response):
        username = creds.username.strip()
        if not USERNAME_RE.match(username):
            raise HTTPException(status_code=400, detail="Username can use letters, numbers, '.', '_' and '-' (up to 32).")
        _validate_new_password(creds.password)
        _set_session_cookie(request, response, store.setup(username, creds.password, creds.setup_code))
        return {"username": username}

    @router.post("/login")
    def login(creds: Credentials, request: Request, response: Response):
        client = request.client.host if request.client else "unknown"
        tokens = store.login(creds.username.strip(), creds.password, client, request.cookies.get(DEVICE_COOKIE))
        _set_session_cookie(request, response, tokens)
        return {"username": store.username_for(tokens[0])}

    @router.post("/logout")
    def logout(request: Request, response: Response):
        token = request.cookies.get(SESSION_COOKIE)
        if token:
            store.logout(token)
        response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="strict")
        return {"ok": True}

    @router.post("/password")
    def change_password(change: PasswordChange, request: Request, response: Response):
        _validate_new_password(change.new_password)
        token = store.change_password(request.cookies.get(SESSION_COOKIE) or "", change.current_password, change.new_password)
        _set_session_cookie(request, response, token)
        return {"ok": True}

    return router
