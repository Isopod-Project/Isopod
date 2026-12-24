"""The CurseForge API key, set from the dashboard or from CURSEFORGE_API_KEY (#178).

A key saved from Settings wins over the environment variable, and removing it falls back to that
variable. The saved key lives in its own owner-only file next to the login data, never in
isopod_settings.json, and the API never sends it back.

itzg's AUTO_CURSEFORGE installer reads the key as CF_API_KEY, and instance compose files only
reference ${CF_API_KEY}. The current key is kept in this process's CF_API_KEY, so every
`docker compose` started after a change picks it up without restarting Isopod.
"""
import json
import os
import threading
from typing import Optional

import httpx

API_BASE = "https://api.curseforge.com/v1"
CONSOLE_URL = "https://console.curseforge.com/#/api-keys"
# Minecraft's game ID; any request that needs a key works to check one
CHECK_URL = f"{API_BASE}/games/432"

# Keys are short; anything this long is a paste of the wrong thing
MAX_KEY_LENGTH = 200

# Its firewall blocks a network for a while after many downloads (#417). Doesn't name the setting, as that offers to open it.
BLOCKED = "CurseForge is blocking requests from your network for now, probably because of many downloads. This isn't about your API key. Try again later."

QUOTES = ("'", '"', "`")


class CurseForgeKeyError(Exception):
    """A key couldn't be saved. The message is safe to show to the user."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def normalize(raw: str) -> str:
    """A pasted key without surrounding whitespace or quotes."""
    key = (raw or "").strip()
    while len(key) >= 2 and key[0] == key[-1] and key[0] in QUOTES:
        key = key[1:-1].strip()
    return key


def validate_format(key: str) -> None:
    if not key:
        raise CurseForgeKeyError("Paste your CurseForge API key.")
    if len(key) > MAX_KEY_LENGTH or any(ch.isspace() or not ch.isprintable() for ch in key):
        raise CurseForgeKeyError("That doesn't look like a CurseForge API key. Copy it again from the CurseForge console.")


def is_blocked(res: httpx.Response) -> bool:
    """Whether a 403 is the firewall's page. The answer to a wrong key has no text."""
    return res.status_code == 403 and "request blocked" in res.text.lower()


async def check(key: str, transport: Optional[httpx.AsyncBaseTransport] = None) -> None:
    """Raise CurseForgeKeyError unless CurseForge accepts the key."""
    headers = {"User-Agent": "Isopod/1.0", "Accept": "application/json", "x-api-key": key}
    try:
        async with httpx.AsyncClient(follow_redirects=False, timeout=15.0, transport=transport) as client:
            res = await client.get(CHECK_URL, headers=headers)
    except httpx.HTTPError:
        raise CurseForgeKeyError("Couldn't reach CurseForge to check the key. Check Isopod's internet connection and try again.", 502)
    if is_blocked(res):
        raise CurseForgeKeyError(BLOCKED, 502)
    if res.status_code in (401, 403):
        raise CurseForgeKeyError("CurseForge rejected this key. Copy it again from the CurseForge console; "
                        "if it still fails, generate a new key there.")
    if res.status_code != 200:
        raise CurseForgeKeyError(f"CurseForge answered {res.status_code} while checking the key. Try again later.", 502)


class KeyStore:
    def __init__(self, path: str, env_key: str):
        self.path = path
        self.env_key = normalize(env_key)
        self._lock = threading.Lock()
        self._saved = self._load()

    def _load(self) -> str:
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            key = data.get("key") if isinstance(data, dict) else None
            return key.strip() if isinstance(key, str) else ""
        except FileNotFoundError:
            return ""
        except (OSError, ValueError) as e:
            print(f"Can't read the saved CurseForge API key in {self.path}: {e}")
            return ""

    def current(self) -> str:
        """The key to use: the saved one, else the environment's, else ""."""
        return self._saved or self.env_key

    def status(self) -> dict:
        """What the dashboard may know about the key. Never the key itself."""
        source = "saved" if self._saved else ("environment" if self.env_key else None)
        return {"configured": bool(source), "source": source,
                "environment_key": bool(self.env_key), "console_url": CONSOLE_URL}

    def save(self, key: str) -> None:
        with self._lock:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            tmp = self.path + ".tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            # O_CREAT's mode only applies to a new file; a leftover temp file keeps its own
            if hasattr(os, "fchmod"):
                os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"key": key}, f)
            os.replace(tmp, self.path)
            self._saved = key
            self.apply()

    def remove(self) -> None:
        with self._lock:
            try:
                os.remove(self.path)
            except FileNotFoundError:
                pass
            self._saved = ""
            self.apply()

    def apply(self) -> None:
        """Hand the current key to docker compose subprocesses as CF_API_KEY."""
        key = self.current()
        if key:
            os.environ["CF_API_KEY"] = key
        else:
            os.environ.pop("CF_API_KEY", None)
