"""Dashboard login (#143).

The first admin account, the owner, is created on first run through the dashboard. The password is stored as an
argon2 hash and sessions as SHA-256 hashes of random tokens, in .isopod_auth.json under
SERVERS_DIR. Every /api route and WebSocket needs a session cookie except the few in
PUBLIC_PATHS. Deleting the file puts Isopod back into first-run setup.

First-run setup needs a one-time setup code (#228). While there's no admin, Isopod keeps a random
code in .isopod_setup_code next to the credentials file and prints it in the container log, so
only someone who can read the host's files or `docker logs` can create the admin. No API route
returns it. Creating the admin deletes the file.

Admins can add more users (#64). They're under "users" in the same file, each with a password, sessions and
devices of their own, so an older Isopod that doesn't know them only lets the owner in. A new user gets an
invite link and chooses the password themselves. What they may do is in backend/access.py.

Scripts can use API tokens instead (#68), sent as `Authorization: Bearer isopod_...`. A token only
opens the endpoints in TOKEN_ROUTES that its scopes allow, never anything else.
"""
import asyncio
import hashlib
import json
import os
import re
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Dict, List, Optional, Tuple

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from . import access, security

SESSION_COOKIE = "isopod_session"
SESSION_TTL = 30 * 24 * 3600
# A browser that has logged in before gets a device cookie (#260). It grants no access by itself;
# it only gives that browser its own failed-login counter, so failures from other clients can't
# lock it out.
DEVICE_COOKIE = "isopod_device"
DEVICE_TTL = 365 * 24 * 3600
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 1024
MAX_USERNAME_LENGTH = 64
MAX_SETUP_CODE_LENGTH = 64
MAX_TOKEN_LENGTH = 256
MAX_CLIENT_KEY_LENGTH = 128
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,32}$")

# Failed logins allowed per counter within the window before that counter gets 429s. A browser
# with a valid device cookie has its own counter. Every other login shares its client address's
# counter, and behind Docker's port mapping or a proxy every client has the same address.
MAX_FAILED_LOGINS = 10
FAILED_LOGIN_WINDOW = 15 * 60
MAX_FAILED_TRACKED_CLIENTS = 1024
MAX_CONCURRENT_VERIFICATIONS = 4
OVERFLOW_FAILED_KEY = "overflow:addr"

UNKNOWN_DEVICE = "Unknown device"
# How often a login's last use is saved, so not every request writes the file
LAST_USED_SECONDS = 5 * 60
SESSION_INFO_KEYS = ("id", "device", "created", "last_used")
API_TOKEN_KEYS = ("id", "name", "scopes", "created", "last_used")

# Setup code: 12 characters without look-alikes (0/O, 1/I/L), about 59 bits, shown as XXXX-XXXX-XXXX
SETUP_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
SETUP_CODE_LENGTH = 12
SETUP_CODE_FILE = ".isopod_setup_code"

# API tokens (#68). The prefix tells them from bearer tokens that a proxy in front of Isopod adds for itself.
BEARER_PREFIX = "isopod_"
MAX_API_TOKENS = 50
MAX_API_TOKEN_NAME = 50
_SERVER = r"/api/instances/[^/]+"
# Everything an API token can reach. An endpoint that isn't here is only for the dashboard, so a new one
# has to be added on purpose. Nothing here may give away a token's way to more: no settings, files or logins.
TOKEN_ROUTES: Dict[str, List[Tuple[str, "re.Pattern[str]"]]] = {
    scope: [(method, re.compile(path)) for method, path in routes] for scope, routes in {
        "read": [
            ("GET", "/api/instances"),
            ("GET", _SERVER + "/status"),
            ("GET", _SERVER + "/players"),
            ("GET", _SERVER + "/disk"),
            ("GET", "/api/resources"),
            ("GET", "/api/system/disk"),
            ("GET", "/api/system/info"),
        ],
        "control": [
            ("POST", _SERVER + "/start"),
            ("POST", _SERVER + "/stop"),
            ("POST", _SERVER + "/restart"),
        ],
        "command": [
            ("POST", _SERVER + "/command"),
            ("GET", _SERVER + "/console/stream"),
        ],
    }.items()
}
SCOPE_NAMES = {"read": "Read status", "control": "Start and stop", "command": "Run commands"}

PUBLIC_PATHS = {"/api/health", "/api/auth/status", "/api/auth/login", "/api/auth/setup", "/api/auth/logout",
                "/api/auth/invite", "/api/auth/invite/accept"}

# Users besides the owner (#64)
OWNER = "owner"
MAX_USERS = 50
INVITE_TTL = 7 * 24 * 3600
USER_KEYS = ("id", "username", "password_hash", "password_version", "role", "access", "created",
             "sessions", "devices", "session_info", "invite", "language")

_hasher = PasswordHasher()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


UNREADABLE = "Isopod's login file is unreadable. Check the logs."
LOCKED_SHARED = (
    "Too many failed logins from this network address. Try again in a few minutes, "
    "or log in from a browser you've used to log in to Isopod before."
)
LOCKED_KNOWN = "Too many failed logins from this browser. Try again in a few minutes."
LOGIN_BUSY = "Too many login attempts are in progress. Try again in a moment."
CREDENTIALS_TOO_LONG = "Username or password is too long."
USERNAME_RULE = "Username can use letters, numbers, '.', '_' and '-' (up to 32)."
NOT_ALLOWED = "You don't have permission to do this. An admin of this Isopod can change that."
INVITE_GONE = "This link isn't valid anymore. Ask an admin of this Isopod for a new one."
USER_GONE = "This user doesn't exist anymore."
WRONG_SETUP_CODE = (
    "Wrong setup code. Run docker logs isopod on the machine running Isopod, "
    "or open .isopod_setup_code in Isopod's servers folder."
)


# First match wins: Edge and Opera also say they're Chrome, and everything says it's Safari
BROWSERS = (("Edg", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser/", "Samsung Internet"), ("Firefox/", "Firefox"), ("FxiOS/", "Firefox"),
            ("CriOS/", "Chrome"), ("Chrome/", "Chrome"), ("Safari/", "Safari"))
SYSTEMS = (("Windows", "Windows"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("CrOS", "ChromeOS"),
           ("Mac OS X", "macOS"), ("Linux", "Linux"))


def device_name(user_agent: Optional[str]) -> str:
    """For example "Firefox on Windows". Only names from the lists, never the client's own text."""
    browser, system = (next((name for mark, name in known if mark in (user_agent or "")), None) for known in (BROWSERS, SYSTEMS))
    return " on ".join(filter(None, (browser, system))) or UNKNOWN_DEVICE


def _valid_session_info(info, sessions: dict) -> dict:
    """Only what the list of logins can use. It's extra: a damaged entry mustn't break the login it's about."""
    def valid(entry):
        return (isinstance(entry, dict) and isinstance(entry.get("id"), str) and entry["id"] and _is_number(entry.get("created"))
                and (entry.get("device") is None or isinstance(entry["device"], str))
                and (entry.get("last_used") is None or _is_number(entry["last_used"])))
    if not isinstance(info, dict):
        return {}
    return {session: {key: entry.get(key) for key in SESSION_INFO_KEYS}
            for session, entry in info.items() if session in sessions and valid(entry)}


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < 1e11


def _valid_api_tokens(tokens) -> dict:
    """The API tokens by their hashes, without damaged ones, which then don't work."""
    def valid(entry):
        return (isinstance(entry, dict) and isinstance(entry.get("id"), str) and re.fullmatch(r"[0-9a-f]{16}", entry["id"])
                and isinstance(entry.get("name"), str) and _is_number(entry.get("created"))
                and isinstance(entry.get("scopes"), list) and entry["scopes"]
                and all(isinstance(scope, str) and scope in TOKEN_ROUTES for scope in entry["scopes"])
                and (entry.get("last_used") is None or _is_number(entry["last_used"])))
    if not isinstance(tokens, dict):
        return {}
    return {token: {key: entry.get(key) for key in API_TOKEN_KEYS} for token, entry in tokens.items() if valid(entry)}


def _valid_language(value) -> Optional[str]:
    """A language code such as "es" or "pt-BR", or None for the browser's own. The dashboard knows which ones there are."""
    return value if isinstance(value, str) and re.fullmatch(r"[a-z]{2,3}(-[A-Za-z]{2,4})?", value) else None


def _valid_users(users) -> dict:
    """The users besides the owner by their IDs, without damaged ones, who then can't log in."""
    def expiries(value):
        return isinstance(value, dict) and all(_is_number(expires) for expires in value.values())

    def valid(user_id, entry):
        invite = entry.get("invite") if isinstance(entry, dict) else None
        return (isinstance(entry, dict) and re.fullmatch(r"[0-9a-f]{16}", user_id)
                and isinstance(entry.get("username"), str) and USERNAME_RE.fullmatch(entry["username"])
                and (entry.get("password_hash") is None or isinstance(entry["password_hash"], str))
                and isinstance(entry.get("password_version"), int) and entry.get("role") in access.ROLES
                and _is_number(entry.get("created")) and expiries(entry.get("sessions")) and expiries(entry.get("devices"))
                and (invite is None or isinstance(invite, dict) and isinstance(invite.get("hash"), str) and _is_number(invite.get("expires"))))
    if not isinstance(users, dict):
        return {}
    return {user_id: {**{key: entry.get(key) for key in USER_KEYS}, "id": user_id,
                      "access": access.clean_access(entry.get("access"), strict=False),
                      "language": _valid_language(entry.get("language")),
                      "session_info": _valid_session_info(entry.get("session_info"), entry["sessions"])}
            for user_id, entry in users.items() if valid(user_id, entry)}


def scope_for(method: str, path: str) -> Optional[str]:
    """The scope an API token needs for a request, or None if no token can make it."""
    for scope, routes in TOKEN_ROUTES.items():
        if any(method == allowed and pattern.fullmatch(path) for allowed, pattern in routes):
            return scope
    return None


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
    def __init__(
        self,
        path: str,
        code_path: Optional[str] = None,
        *,
        max_concurrent_verifications: int = MAX_CONCURRENT_VERIFICATIONS,
        max_failed_clients: int = MAX_FAILED_TRACKED_CLIENTS,
    ):
        self.path = path
        self.code_path = code_path or os.path.join(os.path.dirname(os.path.abspath(path)), SETUP_CODE_FILE)
        self._noted: Dict[str, float] = {}
        self._lock = threading.Lock()
        self._setup_lock = threading.Lock()
        self._max_concurrent_verifications = max(1, max_concurrent_verifications)
        self._max_failed_clients = max(1, max_failed_clients)
        self._anon_verify_slots = threading.BoundedSemaphore(self._max_concurrent_verifications)
        self._known_verify_slots = threading.BoundedSemaphore(self._max_concurrent_verifications)
        self._password_change_slots = threading.BoundedSemaphore(self._max_concurrent_verifications)
        self._failed: Dict[str, List[float]] = {}
        self._overflow_failed: List[float] = []
        self._in_flight: Dict[str, int] = {}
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
            # What the list of logins shows, by the same hashes as "sessions". Logins from before #327 have
            # nothing here until they're next used, and older versions ignore it.
            data["session_info"] = _valid_session_info(data.get("session_info"), data["sessions"])
            data["api_tokens"] = _valid_api_tokens(data.get("api_tokens"))
            data["users"] = _valid_users(data.get("users"))
            data["language"] = _valid_language(data.get("language"))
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

    def setup(self, username: str, password: str, code: str, user_agent: Optional[str] = None) -> Tuple[str, str]:
        """Create the admin account and return (session token, device token).

        Needs the current setup code. Fails once an admin exists, so a second or concurrent
        setup can never replace the first admin.
        """
        if len(username) > MAX_USERNAME_LENGTH:
            raise HTTPException(status_code=400, detail=USERNAME_RULE)
        username = username.strip()
        if not USERNAME_RE.match(username):
            raise HTTPException(status_code=400, detail=USERNAME_RULE)
        _validate_new_password(password)
        with self._setup_lock:
            with self._lock:
                if self._load() is not None:
                    raise HTTPException(status_code=409, detail="Isopod is already set up.")
                # No lockout for wrong codes: behind Docker's port mapping every client shares one
                # address, so one would let anyone on the network block setup (see #260). Guessing
                # a 59-bit code over HTTP isn't practical.
                if len(code) > MAX_SETUP_CODE_LENGTH:
                    raise HTTPException(status_code=403, detail=WRONG_SETUP_CODE)
                expected = self._setup_code_locked()
                normalized = _normalize_code(code)
                if not secrets.compare_digest(normalized.encode("utf-8"), expected.encode("utf-8")):
                    raise HTTPException(status_code=403, detail=WRONG_SETUP_CODE)
            password_hash = _hasher.hash(password)
            with self._lock:
                if self._load() is not None:
                    raise HTTPException(status_code=409, detail="Isopod is already set up.")
                expected = self._setup_code_locked()
                if not secrets.compare_digest(normalized.encode("utf-8"), expected.encode("utf-8")):
                    raise HTTPException(status_code=403, detail=WRONG_SETUP_CODE)
                data = {
                    "username": username,
                    "password_hash": password_hash,
                    "password_version": 1,
                    "sessions": {},
                    "devices": {},
                }
                token = self._new_session(data, user_agent)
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

    def _prune_failed_locked(self, now: float) -> None:
        """Drop expired failure timestamps and empty client entries. Caller holds _lock."""
        cutoff = now - FAILED_LOGIN_WINDOW
        for key in list(self._failed.keys()):
            times = self._failed[key]
            if not times:
                del self._failed[key]
                continue
            if times[0] > cutoff and times[-1] > cutoff:
                continue
            recent = [t for t in times if t > cutoff]
            if recent:
                self._failed[key] = recent
            else:
                del self._failed[key]
        if self._overflow_failed:
            self._overflow_failed = [t for t in self._overflow_failed if t > cutoff]

    def _tracking_key_locked(self, key: str, known_device: bool) -> str:
        """Return the failure-tracking bucket for this client without exceeding the client cap."""
        if known_device:
            return key
        if key in self._failed or len(self._failed) < self._max_failed_clients:
            return key
        return OVERFLOW_FAILED_KEY

    def _failed_list_locked(self, tracking_key: str) -> List[float]:
        if tracking_key == OVERFLOW_FAILED_KEY:
            return self._overflow_failed
        return self._failed.get(tracking_key, [])

    def _release_in_flight_locked(self, tracking_key: str) -> None:
        remaining = self._in_flight.get(tracking_key, 0) - 1
        if remaining > 0:
            self._in_flight[tracking_key] = remaining
        else:
            self._in_flight.pop(tracking_key, None)

    def _append_overflow_locked(self, timestamps: List[float]) -> None:
        merged = sorted(self._overflow_failed + timestamps)
        if len(merged) > MAX_FAILED_LOGINS:
            merged = merged[-MAX_FAILED_LOGINS:]
        self._overflow_failed = merged

    def _record_failure_locked(self, tracking_key: str, key: str, known_device: bool, now: float) -> None:
        if tracking_key == OVERFLOW_FAILED_KEY:
            self._append_overflow_locked([now])
            return
        if key not in self._failed and len(self._failed) >= self._max_failed_clients:
            if not known_device:
                self._append_overflow_locked([now])
                return
            # Preserve per-device tracking for known browsers even under an anonymous address flood
            # by folding the least-loaded address entry into the shared overflow bucket.
            addr_keys = [k for k in self._failed if k.startswith("addr:")]
            if not addr_keys:
                self._append_overflow_locked([now])
                return
            victim = min(addr_keys, key=lambda k: (len(self._failed[k]), self._failed[k][-1]))
            self._append_overflow_locked(self._failed.pop(victim))
        bucket = self._failed.setdefault(key, [])
        bucket.append(now)
        if len(bucket) > MAX_FAILED_LOGINS:
            del bucket[:-MAX_FAILED_LOGINS]

    def login(self, username: str, password: str, client: str, device: Optional[str] = None,
              user_agent: Optional[str] = None) -> Tuple[str, str]:
        """Check the password and return (session token, device token).

        Failures count against the browser's own device counter when it sends a valid device
        cookie, and against the client address's shared counter otherwise.
        """
        if len(username) > MAX_USERNAME_LENGTH or len(password) > MAX_PASSWORD_LENGTH:
            raise HTTPException(status_code=400, detail=CREDENTIALS_TOO_LONG)
        username = username.strip()
        if device and len(device) > MAX_TOKEN_LENGTH:
            device = None
        client_key = (client or "unknown")[:MAX_CLIENT_KEY_LENGTH]

        with self._lock:
            data = self._load()
            if data is None:
                raise HTTPException(status_code=409, detail="Isopod isn't set up yet.")
            now = time.time()
            self._prune_failed_locked(now)
            # A name nobody has goes on like the owner's, so that nothing gives away which names there are
            account_id = self._find_user(data, username)
            account = self._account(data, account_id or OWNER)
            # Only on the browser's own account. On another's, a user could guess its password with a counter of their own.
            known_device = bool(device) and self._device_valid(account, device)
            key = "device:" + _token_hash(device) if known_device else "addr:" + client_key
            tracking_key = self._tracking_key_locked(key, known_device)
            recent = self._failed_list_locked(tracking_key)
            in_flight = self._in_flight.get(tracking_key, 0)
            if len(recent) + in_flight >= MAX_FAILED_LOGINS:
                retry = max(1, int(FAILED_LOGIN_WINDOW - (now - recent[0])) + 1) if recent else 1
                raise HTTPException(
                    status_code=429,
                    detail=LOCKED_KNOWN if known_device else LOCKED_SHARED,
                    headers={"Retry-After": str(retry)},
                )
            sem = self._known_verify_slots if known_device else self._anon_verify_slots
            if not sem.acquire(blocking=False):
                raise HTTPException(
                    status_code=429,
                    detail=LOGIN_BUSY,
                    headers={"Retry-After": "1"},
                )
            self._in_flight[tracking_key] = in_flight + 1
            expected_hash = account["password_hash"]
            expected_version = int(account.get("password_version", 0))

        released_in_flight = False
        try:
            for attempt in range(2):
                ok = account_id is not None
                rehashed: Optional[str] = None
                try:
                    # Verify even on a wrong username so both cases take the same time
                    _hasher.verify(expected_hash, password)
                except (VerificationError, InvalidHashError):
                    ok = False
                if ok and _hasher.check_needs_rehash(expected_hash):
                    rehashed = _hasher.hash(password)

                with self._lock:
                    now = time.time()
                    self._prune_failed_locked(now)
                    data = self._load()
                    if data is None:
                        raise HTTPException(status_code=409, detail="Isopod isn't set up yet.")
                    # A concurrent password change bumps password_version and revokes all prior
                    # credentials, so an in-flight login must never mint a session after it.
                    account = self._account(data, account_id or OWNER)
                    if (account is None or int(account.get("password_version", 0)) != expected_version
                            or self._find_user(data, username) != account_id):
                        raise HTTPException(status_code=401, detail="Wrong username or password.")
                    if ok and account["password_hash"] != expected_hash:
                        # A concurrent valid login transparently rehashed the same password.
                        # Safely reverify once against the new hash outside the lock while keeping
                        # the same admission and in-flight bounds (#227).
                        if attempt == 0:
                            expected_hash = account["password_hash"]
                            continue
                        raise HTTPException(status_code=401, detail="Wrong username or password.")
                    if not ok:
                        self._record_failure_locked(tracking_key, key, known_device, now)
                        raise HTTPException(status_code=401, detail="Wrong username or password.")
                    # Only this counter resets: a correct login mustn't clear an attacker's failures
                    # on the shared address counter or overflow bucket. Nor may a user who isn't an admin
                    # clear that one, or they could go on guessing an admin's password by logging in in between.
                    if tracking_key != OVERFLOW_FAILED_KEY and (known_device or account.get("role", "admin") == "admin"):
                        self._failed.pop(tracking_key, None)
                    if rehashed is not None:
                        account["password_hash"] = rehashed
                    token = self._new_session(account, user_agent)
                    device_still_valid = bool(device) and self._device_valid(account, device)
                    if not device_still_valid:
                        device = self._new_device(account)
                    self._save(data)
                    self._release_in_flight_locked(tracking_key)
                    released_in_flight = True
                    return token, device
        finally:
            if not released_in_flight:
                with self._lock:
                    self._release_in_flight_locked(tracking_key)
            sem.release()

    def change_password(self, token: str, current: str, new: str, user_agent: Optional[str] = None) -> Tuple[str, str]:
        """Set a new password, end every session and forget every device. Return a fresh
        (session token, device token) for the caller."""
        _validate_new_password(new)
        if not token or len(token) > MAX_TOKEN_LENGTH:
            raise HTTPException(status_code=401, detail="Not logged in.")
        if len(current) > MAX_PASSWORD_LENGTH:
            raise HTTPException(status_code=400, detail="Current password is wrong.")

        with self._lock:
            _, account_id, account = self._load_for(token)
            if not self._password_change_slots.acquire(blocking=False):
                raise HTTPException(
                    status_code=429,
                    detail=LOGIN_BUSY,
                    headers={"Retry-After": "1"},
                )
            expected_hash = account["password_hash"]
            expected_version = int(account.get("password_version", 0))

        try:
            try:
                _hasher.verify(expected_hash, current)
            except (VerificationError, InvalidHashError):
                raise HTTPException(status_code=400, detail="Current password is wrong.")
            new_hash = _hasher.hash(new)
        finally:
            self._password_change_slots.release()

        with self._lock:
            data, current_id, account = self._load_for(token)
            if current_id != account_id or int(account.get("password_version", 0)) != expected_version:
                raise HTTPException(status_code=401, detail="Not logged in.")
            for device in account["devices"]:
                self._failed.pop("device:" + device, None)
            self._set_password(account, new_hash)
            new_token = self._new_session(account, user_agent)
            device = self._new_device(account)
            self._save(data)
            return new_token, device

    def logout(self, token: str) -> None:
        if not token or len(token) > MAX_TOKEN_LENGTH:
            return
        with self._lock:
            data = self._load()
            _, account = self._logged_in(data, token, expired=True)
            if data is not None and account is not None:
                del account["sessions"][_token_hash(token)]
                account["session_info"].pop(_token_hash(token), None)
                self._save(data)

    def user_for(self, token: Optional[str]) -> Optional[access.User]:
        """Who is logged in with this session token, with what they may do right now."""
        if not token or len(token) > MAX_TOKEN_LENGTH:
            return None
        with self._lock:
            account_id, account = self._logged_in(self._load(), token)
            if account is None:
                return None
            if account_id == OWNER:
                return access.User(OWNER, account["username"], "admin")
            return access.User(account_id, account["username"], account["role"],
                               {server: tuple(granted) for server, granted in account["access"].items()})

    def language_for(self, token: str) -> Optional[str]:
        """The dashboard language that who is logged in chose, or None for the browser's."""
        with self._lock:
            _, account = self._logged_in(self._load(), token)
            return account.get("language") if account else None

    def set_language(self, token: str, language: Optional[str]) -> None:
        with self._lock:
            data, _, account = self._load_for(token)
            account["language"] = language
            self._save(data)

    def use_is_due(self, token: str) -> bool:
        """Whether note_use should be called for this valid token. Says yes once per LAST_USED_SECONDS."""
        session, now = _token_hash(token), time.time()
        with self._lock:
            if now - self._noted.get(session, 0) < LAST_USED_SECONDS:
                return False
            self._noted = {s: noted for s, noted in self._noted.items() if now - noted < LAST_USED_SECONDS}
            self._noted[session] = now
            return True

    def note_use(self, token: str, user_agent: str) -> None:
        """Save that a login was used, and by which browser if that isn't known. Writes the file, so not on the event loop."""
        session = _token_hash(token)
        try:
            with self._lock:
                data = self._load()
                _, account = self._logged_in(data, token)
                if data is None or account is None:
                    return
                info = account["session_info"].get(session) or self._old_session_info(account, session)
                account["session_info"][session] = {**info, "device": info["device"] or device_name(user_agent), "last_used": time.time()}
                self._save(data)
        except (OSError, AuthStoreError) as e:
            # A full disk mustn't lock anyone out
            print(f"Auth: couldn't save a login's last use: {e}")

    @staticmethod
    def _old_session_info(data: dict, session: str) -> dict:
        """For a login from before the list of logins. Its device shows up once it's used."""
        return {"id": secrets.token_hex(8), "device": None, "created": data["sessions"][session] - SESSION_TTL, "last_used": None}

    def list_sessions(self, token: str) -> List[dict]:
        """The active logins, the one with this token first, then the latest used. Never their tokens or hashes."""
        current = _token_hash(token)
        with self._lock:
            data, _, account = self._load_for(token)
            active = [s for s, expires in account["sessions"].items() if expires > time.time()]
            missing = [s for s in active if s not in account["session_info"]]
            for session in missing:
                account["session_info"][session] = self._old_session_info(account, session)
            if missing:
                # Saved, or the ids would be others by the time one is signed out
                self._save(data)
            listed = [{**account["session_info"][s], "current": s == current} for s in active]
        listed.sort(key=lambda s: (s["current"], s["last_used"] or s["created"]), reverse=True)
        return [{**s, "device": s["device"] or UNKNOWN_DEVICE} for s in listed]

    def end_sessions(self, token: str, session_id: Optional[str] = None) -> int:
        """Sign out the login with this id, or every login but the one with this token. Returns how many there were."""
        current = _token_hash(token)
        with self._lock:
            data, _, account = self._load_for(token)
            if session_id is None:
                ended = [s for s in account["sessions"] if s != current]
            else:
                ended = [s for s, info in account["session_info"].items() if info["id"] == session_id and s in account["sessions"]]
            for session in ended:
                del account["sessions"][session]
                account["session_info"].pop(session, None)
            if ended:
                self._save(data)
            return len(ended)

    def list_api_tokens(self, session: str) -> List[dict]:
        """The API tokens, newest first. Never the tokens themselves or their hashes."""
        with self._lock:
            return sorted(self._load_for_admin(session)[0]["api_tokens"].values(), key=lambda t: t["created"], reverse=True)

    def create_api_token(self, session: str, name: str, scopes: List[str]) -> Tuple[str, dict]:
        """Make a token and return it with its entry. This is the only time the token itself is known."""
        name = " ".join(name.split())
        if not name or len(name) > MAX_API_TOKEN_NAME or not name.isprintable():
            raise HTTPException(status_code=400, detail=f"Give the token a name of up to {MAX_API_TOKEN_NAME} characters.")
        if not scopes or any(scope not in TOKEN_ROUTES for scope in scopes):
            raise HTTPException(status_code=400, detail="Choose what the token can do.")
        with self._lock:
            data, _ = self._load_for_admin(session)
            tokens = data["api_tokens"]
            if any(t["name"].casefold() == name.casefold() for t in tokens.values()):
                raise HTTPException(status_code=409, detail="There's already a token with this name.")
            if len(tokens) >= MAX_API_TOKENS:
                raise HTTPException(status_code=409, detail=f"There can be at most {MAX_API_TOKENS} tokens. Revoke one you don't use.")
            token = BEARER_PREFIX + secrets.token_urlsafe(32)
            entry = {"id": secrets.token_hex(8), "name": name, "scopes": [s for s in TOKEN_ROUTES if s in scopes],
                     "created": time.time(), "last_used": None}
            tokens[_token_hash(token)] = entry
            self._save(data)
            return token, entry

    def revoke_api_token(self, session: str, token_id: str) -> bool:
        """Returns whether there was a token with this id."""
        with self._lock:
            data, _ = self._load_for_admin(session)
            kept = {h: t for h, t in data["api_tokens"].items() if t["id"] != token_id}
            if len(kept) == len(data["api_tokens"]):
                return False
            data["api_tokens"] = kept
            self._save(data)
            return True

    def api_token(self, token: str) -> Optional[dict]:
        """The entry of an API token, or None if there's no such token (anymore)."""
        if len(token) > MAX_TOKEN_LENGTH:
            return None
        with self._lock:
            data = self._load()
            return data["api_tokens"].get(_token_hash(token)) if data else None

    def note_api_token_use(self, token: str) -> None:
        """Save that an API token was used. Writes the file, so not on the event loop."""
        try:
            with self._lock:
                data = self._load()
                entry = data["api_tokens"].get(_token_hash(token)) if data else None
                if data is None or entry is None:
                    return
                entry["last_used"] = time.time()
                self._save(data)
        except (OSError, AuthStoreError) as e:
            # A full disk mustn't stop anyone's scripts
            print(f"Auth: couldn't save an API token's last use: {e}")

    def _load_for(self, session: str) -> Tuple[dict, str, dict]:
        """What's saved, and the ID and account of who is logged in. Caller holds the lock."""
        data = self._load()
        account_id, account = self._logged_in(data, session)
        if data is None or account is None:
            raise HTTPException(status_code=401, detail="Not logged in.")
        return data, account_id, account

    def _load_for_admin(self, session: str) -> Tuple[dict, str]:
        """What's saved, and the ID of the admin who is logged in. The middleware checks this too."""
        data, account_id, account = self._load_for(session)
        if account_id != OWNER and account["role"] != "admin":
            raise HTTPException(status_code=403, detail=NOT_ALLOWED)
        return data, account_id

    @staticmethod
    def _account(data: dict, account_id: str) -> Optional[dict]:
        """The owner's account is the file's top level, as it was before there were others. They all have the same keys."""
        return data if account_id == OWNER else data["users"].get(account_id)

    @staticmethod
    def _find_user(data: dict, username: str) -> Optional[str]:
        """The ID of who logs in with this name. Not someone who hasn't chosen a password yet."""
        if username.lower() == data["username"].lower():
            return OWNER
        return next((i for i, u in data["users"].items() if u["username"].lower() == username.lower() and u["password_hash"]), None)

    @classmethod
    def _logged_in(cls, data: Optional[dict], token: str, *, expired: bool = False) -> Tuple[str, Optional[dict]]:
        """The ID and account a session token is for. With `expired` also if it has expired."""
        for account_id in (OWNER, *data["users"]) if data else ():
            account = cls._account(data, account_id)
            if cls._session_valid(account, token) or expired and _token_hash(token) in account["sessions"]:
                return account_id, account
        return "", None

    @staticmethod
    def _set_password(account: dict, password_hash: Optional[str]) -> None:
        """Set or remove a password. Either way every session ends, and logins that are being checked fail."""
        account["password_hash"] = password_hash
        account["password_version"] = int(account.get("password_version", 0)) + 1
        account["sessions"], account["devices"], account["session_info"] = {}, {}, {}

    def list_users(self, session: str) -> List[dict]:
        """Everyone who can log in or was invited, the owner first. Never passwords, sessions or invite codes."""
        with self._lock:
            data, own_id = self._load_for_admin(session)
            return [self._shown_user(self._account(data, i), i, own_id) for i in (OWNER, *sorted(data["users"], key=lambda i: data["users"][i]["created"]))]

    @staticmethod
    def _shown_user(account: dict, account_id: str, own_id: str) -> dict:
        invite = None if account_id == OWNER else account["invite"]
        used = [info["last_used"] for info in account["session_info"].values() if info["last_used"]]
        owner = account_id == OWNER
        return {"id": account_id, "username": account["username"], "owner": owner, "you": account_id == own_id,
                "role": "admin" if owner else account["role"], "access": {} if owner else account["access"],
                "invited": not account["password_hash"],
                "invite_expires": invite["expires"] if invite and invite["expires"] > time.time() else None,
                "last_used": max(used, default=None)}

    def add_user(self, session: str, username: str, role: str, granted: dict) -> Tuple[str, dict]:
        """Add a user and return the code for their invite link with their entry. This is the only time the code is known."""
        username = username.strip()
        if not USERNAME_RE.fullmatch(username):
            raise HTTPException(status_code=400, detail=USERNAME_RULE)
        role, granted = _checked_access(role, granted)
        with self._lock:
            data, own_id = self._load_for_admin(session)
            if any(username.lower() == u["username"].lower() for u in (data, *data["users"].values())):
                raise HTTPException(status_code=409, detail="There's already a user with this name.")
            if len(data["users"]) >= MAX_USERS:
                raise HTTPException(status_code=409, detail=f"There can be at most {MAX_USERS} users besides the owner.")
            user_id = secrets.token_hex(8)
            user = {"id": user_id, "username": username, "password_hash": None, "password_version": 0, "role": role, "access": granted,
                    "created": time.time(), "sessions": {}, "devices": {}, "session_info": {}, "invite": None}
            data["users"][user_id] = user
            code = self._new_invite(user)
            self._save(data)
            return code, self._shown_user(user, user_id, own_id)

    def change_user(self, session: str, user_id: str, role: str, granted: dict) -> dict:
        """Give a user another role or other permissions. They count from the user's next request on."""
        role, granted = _checked_access(role, granted)
        with self._lock:
            data, own_id, user = self._load_other(session, user_id)
            user["role"], user["access"] = role, granted
            self._save(data)
            return self._shown_user(user, user_id, own_id)

    def reset_user(self, session: str, user_id: str) -> Tuple[str, dict]:
        """Log a user out everywhere, forget their password and return the code for a new invite link."""
        with self._lock:
            data, own_id, user = self._load_other(session, user_id)
            self._set_password(user, None)
            code = self._new_invite(user)
            self._save(data)
            return code, self._shown_user(user, user_id, own_id)

    def remove_user(self, session: str, user_id: str) -> None:
        with self._lock:
            data, _, _ = self._load_other(session, user_id)
            del data["users"][user_id]
            self._save(data)

    def _load_other(self, session: str, user_id: str) -> Tuple[dict, str, dict]:
        """For changing another user: what's saved, the admin's own ID and that user's account. Caller holds the lock."""
        data, own_id = self._load_for_admin(session)
        if user_id == OWNER:
            raise HTTPException(status_code=403, detail="The owner's account can't be changed here.")
        if user_id == own_id:
            raise HTTPException(status_code=403, detail="You can't change your own access. Another admin can.")
        user = data["users"].get(user_id)
        if user is None:
            raise HTTPException(status_code=404, detail=USER_GONE)
        return data, own_id, user

    @staticmethod
    def _new_invite(user: dict) -> str:
        code = secrets.token_urlsafe(32)
        user["invite"] = {"hash": _token_hash(code), "expires": time.time() + INVITE_TTL}
        return code

    @staticmethod
    def _invited(data: Optional[dict], code: str) -> dict:
        """The account an invite code is for."""
        if data and code and len(code) <= MAX_TOKEN_LENGTH:
            for user in data["users"].values():
                invite = user["invite"]
                if invite and invite["hash"] == _token_hash(code) and invite["expires"] > time.time():
                    return user
        raise HTTPException(status_code=404, detail=INVITE_GONE)

    def invited_name(self, code: str) -> str:
        """The username an invite code is for."""
        with self._lock:
            return self._invited(self._load(), code)["username"]

    def accept_invite(self, code: str, password: str, user_agent: Optional[str] = None) -> Tuple[str, str]:
        """Set an invited user's password and return (session token, device token). The code is used up."""
        _validate_new_password(password)
        self.invited_name(code)
        if not self._password_change_slots.acquire(blocking=False):
            raise HTTPException(status_code=429, detail=LOGIN_BUSY, headers={"Retry-After": "1"})
        try:
            password_hash = _hasher.hash(password)
        finally:
            self._password_change_slots.release()
        with self._lock:
            data = self._load()
            user = self._invited(data, code)
            self._set_password(user, password_hash)
            user["invite"] = None
            token, device = self._new_session(user, user_agent), self._new_device(user)
            self._save(data)
            return token, device

    def forget_server(self, server: str) -> None:
        """Take away what users may do with a server, once it's gone or before a new one gets its ID."""
        self._change_access(lambda granted: granted.pop(server, None) is not None)

    def rename_server(self, old: str, new: str) -> None:
        """Let users keep their access to a server that got another ID."""
        def rename(granted: dict) -> bool:
            stale, moved = granted.pop(new, None), granted.pop(old, None)
            if moved is not None:
                granted[new] = moved
            return stale is not None or moved is not None
        self._change_access(rename)

    def _change_access(self, change: Callable[[dict], bool]) -> None:
        with self._lock:
            data = self._load()
            if data and any([change(user["access"]) for user in data["users"].values()]):
                self._save(data)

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
    def _new_session(data: dict, user_agent: Optional[str]) -> str:
        now = time.time()
        data["sessions"] = {h: exp for h, exp in data["sessions"].items() if exp > now}
        data["session_info"] = {h: info for h, info in data.get("session_info", {}).items() if h in data["sessions"]}
        token = secrets.token_urlsafe(32)
        data["sessions"][_token_hash(token)] = now + SESSION_TTL
        data["session_info"][_token_hash(token)] = {
            "id": secrets.token_hex(8), "device": device_name(user_agent), "created": now, "last_used": now}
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


def _bearer(scope) -> Optional[str]:
    """The API token a request was sent with. Other Authorization headers are left alone, since a proxy may add its own."""
    kind, _, token = (security.header(scope, b"authorization") or "").partition(" ")
    token = token.strip()
    return token if kind.lower() == "bearer" and token.startswith(BEARER_PREFIX) else None


class AuthMiddleware:
    """Returns 401 for /api requests and WebSockets without a valid session or API token, and 403 for what the user or token can't do.

    `access.current_user()` then says who a request is from, and its `state.still_allowed()` tells a long
    answer whether that login or token has ended since, or may not get it anymore."""

    def __init__(self, app, store: AuthStore):
        self.app = app
        self.store = store
        # Reading the file, or waiting for a write to it, mustn't stop the event loop on a slow disk.
        # Its own threads, so slow work elsewhere can't hold up every request.
        self._threads = ThreadPoolExecutor(4, thread_name_prefix="auth")

    def _user(self, token: Optional[str], user_agent: str) -> Optional[access.User]:
        user = self.store.user_for(token)
        if user is not None and token and self.store.use_is_due(token):
            self.store.note_use(token, user_agent)
        return user

    def _refuse_token(self, token: str, needed: Optional[str]) -> Optional[Tuple[int, str]]:
        entry = self.store.api_token(token)
        if entry is None:
            return 401, "This API token isn't valid. It may have been revoked."
        if needed is None:
            return 403, "API tokens can't be used for this."
        if needed not in entry["scopes"]:
            return 403, f'This API token doesn\'t have the "{SCOPE_NAMES[needed]}" permission.'
        if self.store.use_is_due(token):
            self.store.note_api_token_use(token)
        return None

    def _still_allowed(self, token: Optional[str], cookie: Optional[str], method: str, path: str) -> bool:
        if token is not None:
            return self.store.api_token(token) is not None
        user = self.store.user_for(cookie)
        return user is not None and access.allowed(user, method, path)

    async def _in_thread(self, check, *args):
        return await asyncio.get_running_loop().run_in_executor(self._threads, check, *args)

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            path = scope.get("path", "")
            is_api = path == "/api" or path.startswith("/api/")
            preflight = scope["type"] == "http" and scope.get("method") == "OPTIONS"
            if is_api and path not in PUBLIC_PATHS and not preflight:
                token, cookie = _bearer(scope), _cookie(scope)
                # No endpoint is a WebSocket, so only an admin gets that far
                method = scope["method"] if scope["type"] == "http" else ""
                user: Optional[access.User] = access.ISOPOD
                try:
                    if token is not None:
                        # The token alone decides, also in a browser that's logged in
                        needed = scope_for(method, path) if method else None
                        refused = await self._in_thread(self._refuse_token, token, needed)
                    else:
                        user = await self._in_thread(self._user, cookie, security.header(scope, b"user-agent") or "")
                        refused = ((401, "Not logged in.") if user is None
                                   else None if access.allowed(user, method, path) else (403, NOT_ALLOWED))
                except AuthStoreError:
                    refused = 503, UNREADABLE
                if refused or user is None:
                    await security.deny(scope, receive, send, *refused)
                    return
                access.set_current_user(user)
                scope.setdefault("state", {})["still_allowed"] = lambda: self._still_allowed(token, cookie, method, path)
        await self.app(scope, receive, send)


class Credentials(BaseModel):
    username: str
    password: str


class SetupRequest(Credentials):
    setup_code: str = ""


class PasswordChange(BaseModel):
    current_password: str
    new_password: str


class LanguageChoice(BaseModel):
    language: Optional[str] = None


class NewApiToken(BaseModel):
    name: str
    scopes: List[str]


class UserAccess(BaseModel):
    role: str
    access: Dict[str, List[str]] = Field(default_factory=dict)


class NewUser(UserAccess):
    username: str


class InviteCode(BaseModel):
    code: str


class AcceptInvite(InviteCode):
    password: str


def _checked_access(role: str, granted: dict) -> Tuple[str, dict]:
    """A role and the access that goes with it, or a 400."""
    if role not in access.ROLES:
        raise HTTPException(status_code=400, detail="Choose a role.")
    if role == "admin":
        return role, {}
    clean = access.clean_access(granted, strict=True)
    if clean is None:
        raise HTTPException(status_code=400, detail="These servers or permissions aren't valid.")
    if not clean:
        raise HTTPException(status_code=400, detail="Choose at least one server.")
    return role, {server: permissions if role == "operator" else [] for server, permissions in clean.items()}


def _validate_new_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise HTTPException(status_code=400, detail=f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise HTTPException(status_code=400, detail=f"Password must be at most {MAX_PASSWORD_LENGTH} characters.")


def _set_session_cookie(request: Request, response: Response, tokens: Tuple[str, str], public_origin: Optional[str]) -> None:
    """Set the session cookie and the device cookie from a (session, device) token pair."""
    token, device = tokens
    secure = security.came_over_https(request.url.scheme, request.headers.get("origin"), request.headers.get("host"), public_origin)
    for name, value, ttl in ((SESSION_COOKIE, token, SESSION_TTL), (DEVICE_COOKIE, device, DEVICE_TTL)):
        response.set_cookie(
            name,
            value,
            max_age=ttl,
            path="/",
            httponly=True,
            samesite="strict",
            secure=secure,
        )


def create_router(store: AuthStore, public_origin: Optional[str] = None) -> APIRouter:
    router = APIRouter(prefix="/api/auth")

    @router.get("/status")
    def status(request: Request):
        # setup_code() also makes the code again after the credentials file is deleted (recovery)
        setup_done = store.setup_code() is None
        user = store.user_for(request.cookies.get(SESSION_COOKIE)) if setup_done else None
        # The role and access are for showing only what the user can do. The middleware is what checks them.
        return {"setup_required": not setup_done, "authenticated": user is not None, "username": user and user.username,
                **({"role": user.role, "access": user.access, "language": store.language_for(request.cookies[SESSION_COOKIE])} if user else {})}

    @router.post("/setup")
    def setup(creds: SetupRequest, request: Request, response: Response):
        if len(creds.username) > MAX_USERNAME_LENGTH:
            raise HTTPException(status_code=400, detail=USERNAME_RULE)
        username = creds.username.strip()
        if not USERNAME_RE.match(username):
            raise HTTPException(status_code=400, detail=USERNAME_RULE)
        _validate_new_password(creds.password)
        _set_session_cookie(request, response, store.setup(username, creds.password, creds.setup_code, request.headers.get("user-agent")), public_origin)
        return {"username": username}

    @router.post("/login")
    def login(creds: Credentials, request: Request, response: Response):
        client = request.client.host if request.client else "unknown"
        tokens = store.login(creds.username, creds.password, client, request.cookies.get(DEVICE_COOKIE),
                             request.headers.get("user-agent"))
        _set_session_cookie(request, response, tokens, public_origin)
        user = store.user_for(tokens[0])
        return {"username": user and user.username}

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
        token = store.change_password(request.cookies.get(SESSION_COOKIE) or "", change.current_password, change.new_password,
                                      request.headers.get("user-agent"))
        _set_session_cookie(request, response, token, public_origin)
        return {"ok": True}

    @router.put("/language")
    def set_language(choice: LanguageChoice, request: Request):
        language = _valid_language(choice.language)
        if choice.language is not None and language is None:
            raise HTTPException(status_code=400, detail="This isn't a language code.")
        store.set_language(request.cookies.get(SESSION_COOKIE) or "", language)
        return {"language": language}

    @router.get("/sessions")
    def sessions(request: Request):
        return store.list_sessions(request.cookies.get(SESSION_COOKIE) or "")

    @router.post("/sessions/end-others")
    def end_other_sessions(request: Request):
        return {"ended": store.end_sessions(request.cookies.get(SESSION_COOKIE) or "")}

    @router.delete("/sessions/{session_id}")
    def end_session(session_id: str, request: Request):
        if not store.end_sessions(request.cookies.get(SESSION_COOKIE) or "", session_id):
            raise HTTPException(status_code=404, detail="This login has already ended.")
        return {"ok": True}

    @router.get("/tokens")
    def api_tokens(request: Request):
        return store.list_api_tokens(request.cookies.get(SESSION_COOKIE) or "")

    @router.post("/tokens")
    def create_api_token(new: NewApiToken, request: Request):
        token, entry = store.create_api_token(request.cookies.get(SESSION_COOKIE) or "", new.name, new.scopes)
        return {**entry, "token": token}

    @router.delete("/tokens/{token_id}")
    def revoke_api_token(token_id: str, request: Request):
        if not store.revoke_api_token(request.cookies.get(SESSION_COOKIE) or "", token_id):
            raise HTTPException(status_code=404, detail="This token has already been revoked.")
        return {"ok": True}

    @router.get("/users")
    def users(request: Request):
        return store.list_users(request.cookies.get(SESSION_COOKIE) or "")

    @router.post("/users")
    def add_user(new: NewUser, request: Request):
        code, user = store.add_user(request.cookies.get(SESSION_COOKIE) or "", new.username, new.role, new.access)
        return {**user, "code": code}

    @router.put("/users/{user_id}")
    def change_user(user_id: str, change: UserAccess, request: Request):
        return store.change_user(request.cookies.get(SESSION_COOKIE) or "", user_id, change.role, change.access)

    @router.post("/users/{user_id}/reset")
    def reset_user(user_id: str, request: Request):
        code, user = store.reset_user(request.cookies.get(SESSION_COOKIE) or "", user_id)
        return {**user, "code": code}

    @router.delete("/users/{user_id}")
    def remove_user(user_id: str, request: Request):
        store.remove_user(request.cookies.get(SESSION_COOKIE) or "", user_id)
        return {"ok": True}

    # A POST, so that the code isn't in an address that a proxy writes down
    @router.post("/invite")
    def invite(invited: InviteCode):
        return {"username": store.invited_name(invited.code)}

    @router.post("/invite/accept")
    def accept_invite(accepted: AcceptInvite, request: Request, response: Response):
        tokens = store.accept_invite(accepted.code, accepted.password, request.headers.get("user-agent"))
        _set_session_cookie(request, response, tokens, public_origin)
        return {"ok": True}

    return router
