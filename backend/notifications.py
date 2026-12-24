"""Discord messages when a server starts, comes online, stops or crashes (#55).

Anyone with a webhook's URL can post to its channel, so it's handled like a password: kept in a file only its
owner can read, never sent to the browser, and left out of exports and copies. The settings for all
servers are next to the servers, and a server's own in its folder, where they go along with a rename or the trash.
"""
import os
import re
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Callable, Deque, Dict, Optional, Tuple

import httpx

from . import state_files

SERVER_FILE = "discord.json"
SHARED_FILE = ".isopod_discord.json"
EVENTS = ("starting", "online", "offline", "crashed")
# A server follows the settings for all servers, has its own, or sends nothing
MODES = ("inherit", "own", "off")
DEFAULTS = {"url": "", "name": "", "avatar_url": "", "events": list(EVENTS), "show_address": True, "show_log": True}

API = "https://discord.com/api/webhooks"
_WEBHOOK = re.compile(r"https://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/api/(?:v[0-9]{1,2}/)?webhooks/([0-9]{5,25})/([A-Za-z0-9_-]{20,200})/?")
MAX_NAME = 80
MAX_URL = 2000
TIMEOUT = 10
# Waits before trying again when Discord or the connection is down
RETRIES = (2, 10, 30)
MAX_RETRY_AFTER = 60
# More than this waiting for one server means nobody would read the oldest any more
MAX_WAITING = 20

COLOURS = {"starting": 0xF0B232, "online": 0x23A55A, "offline": 0x80848E, "crashed": 0xF23F43}
LOG_LINES = 10
# Discord allows 4096 in a description
MAX_LOG = 1500


class SendError(Exception):
    """A message didn't arrive. Its text is safe to show."""


def validate(data: dict, previous: Optional[dict] = None) -> dict:
    """The settings to save, or a ValueError that says what's wrong. An empty URL keeps the previous one."""
    url = str(data.get("url") or "").strip()
    if url and not _WEBHOOK.fullmatch(url):
        raise ValueError("That isn't a Discord webhook URL. It starts with https://discord.com/api/webhooks/. "
                         "Copy it in Discord under Edit Channel → Integrations → Webhooks.")
    url = url or (previous or {}).get("url") or ""
    if not url:
        raise ValueError("Paste a Discord webhook URL.")
    name = " ".join(str(data.get("name") or "").split())
    if len(name) > MAX_NAME:
        raise ValueError(f"The bot name can have at most {MAX_NAME} characters.")
    if "discord" in name.lower() or "clyde" in name.lower():
        raise ValueError("Discord doesn't allow “discord” or “clyde” in the bot name.")
    avatar = str(data.get("avatar_url") or "").strip()
    if avatar and (not re.fullmatch(r"https?://[^\s/]+/\S*", avatar) or len(avatar) > MAX_URL):
        raise ValueError("The avatar has to be the web address of a picture, starting with https://.")
    events = data.get("events")
    if not isinstance(events, list) or any(event not in EVENTS for event in events):
        raise ValueError("Choose which events to send.")
    return {"url": url, "name": name, "avatar_url": avatar, "events": [e for e in EVENTS if e in events],
            "show_address": data.get("show_address") is not False, "show_log": data.get("show_log") is not False}


def load(path: str) -> dict:
    """What's saved in this file, with `mode`, and no `url` if there are no usable settings. A damaged file counts
    as off: following the settings for all servers could post about a server where it was never meant to."""
    saved = state_files.read(path)
    if saved is None:
        return {**DEFAULTS, "mode": "off" if os.path.lexists(path) else "inherit"}
    mode = saved.get("mode", "inherit")
    mode = mode if mode in MODES else "off"
    try:
        return {**validate(saved), "mode": mode}
    except ValueError:
        return {**DEFAULTS, "mode": mode}


# Held from reading the settings until they're saved, or an older webhook could come back
saving = threading.Lock()


def save(path: str, settings: dict) -> None:
    # A new file is only readable by its owner, and an existing one keeps its permissions
    state_files.write(path, settings)


def shown(settings: dict) -> dict:
    """The settings as the dashboard may see them: with the webhook's number, but not the secret after it."""
    match = _WEBHOOK.fullmatch(settings["url"])
    return {**{k: v for k, v in settings.items() if k != "url"}, "webhook": match.group(1) if match else None}


# --- What a message says ---------------------------------------------------------------

def _plain(text: str) -> str:
    """Text without Discord's formatting: a server can be called *anything*."""
    return re.sub(r"([\\*_~|`>\[\]()#])", r"\\\1", text)


def duration(seconds: float) -> str:
    minutes = int(seconds // 60)
    days, hours, minutes = minutes // 1440, minutes // 60 % 24, minutes % 60
    parts = [f"{n} {unit}{'' if n == 1 else 's'}" for n, unit in ((days, "day"), (hours, "hour"), (minutes, "minute")) if n]
    return ", ".join(parts[:2]) or "less than a minute"


def _crash_text(crash: dict, halted: bool, restarts: bool) -> str:
    code = crash.get("exit_code")
    why = "It ran out of memory." if crash.get("oom_killed") else \
        "It stopped before it had finished starting." if crash.get("failed_start") else f"It stopped unexpectedly (exit code {code})."
    if halted:
        return f"{why} That's {crash.get('count')} times now, so Isopod won't restart it again."
    return f"{why} It's being restarted." if restarts else why


def message(event: str, settings: dict, server: dict) -> dict:
    """What to post. `server` has the name, and maybe version, address, at, ran (seconds), restarting, crash, halted, restarts, and log."""
    name = _plain(server["name"])
    title = f"{name} is restarting" if event == "offline" and server.get("restarting") else \
        {"starting": f"{name} is starting", "online": f"{name} is online", "offline": f"{name} is offline", "crashed": f"{name} crashed"}[event]
    description = ""
    if event == "crashed":
        description = _crash_text(server.get("crash") or {}, bool(server.get("halted")), bool(server.get("restarts")))
        log = "\n".join((server.get("log") or [])[-LOG_LINES:]).replace("```", "'''")[-MAX_LOG:].strip()
        if log and settings["show_log"]:
            description += f"\n```\n{log}\n```"
    fields = [(label, value) for label, value in (
        ("Address", settings["show_address"] and event in ("starting", "online") and server.get("address")),
        ("Version", server.get("version")),
        ("Was up for", event in ("offline", "crashed") and server.get("ran") and duration(server["ran"]))) if value]
    embed = {"title": title[:256], "color": COLOURS[event],
             "fields": [{"name": label, "value": str(value)[:1024], "inline": True} for label, value in fields],
             "timestamp": datetime.fromtimestamp(server.get("at") or time.time(), timezone.utc).isoformat()}
    if description:
        embed["description"] = description
    # Nothing in it may ping anyone, whatever the server is called or logs
    body = {"username": settings["name"] or "Isopod", "embeds": [embed], "allowed_mentions": {"parse": []}}
    if settings["avatar_url"]:
        body["avatar_url"] = settings["avatar_url"]
    return body


# --- Sending ---------------------------------------------------------------------------

def _retry_after(response: httpx.Response) -> float:
    try:
        return min(max(float(response.headers.get("Retry-After") or 1), 0.5), MAX_RETRY_AFTER)
    except ValueError:
        return 1


def post(url: str, body: dict, retries: Tuple[float, ...] = (), transport: Optional[httpx.BaseTransport] = None) -> None:
    """Send one message, or raise SendError."""
    match = _WEBHOOK.fullmatch(url)
    if not match:
        raise SendError("The webhook URL can't be used. Paste it again.")
    problem = ""
    with httpx.Client(timeout=TIMEOUT, follow_redirects=False, transport=transport) as client:
        for wait in (*retries, None):
            try:
                response = client.post(f"{API}/{int(match.group(1))}/{match.group(2)}", json=body)
            except httpx.HTTPError as e:
                # Not the error itself: it can have the URL in it
                print(f"Couldn't reach Discord: {type(e).__name__}")
                problem = "Couldn't reach Discord. Check Isopod's internet connection."
            else:
                if response.is_success:
                    return
                if response.status_code in (401, 403, 404):
                    raise SendError("Discord doesn't know this webhook any more. Make a new one and paste its URL.")
                if response.status_code == 400:
                    raise SendError("Discord refused the message. Check the bot name and the avatar.")
                problem = f"Discord answered with error {response.status_code}."
                if response.status_code == 429:
                    problem = "Discord is getting too many messages from this webhook."
                    wait = wait and _retry_after(response)
                elif response.status_code < 500:
                    raise SendError(problem)
            if wait is None:
                break
            time.sleep(wait)
    raise SendError(problem)


class Sender:
    """Sends messages in the background: those of one server in order, without waiting for other servers'."""

    def __init__(self, send: Callable[[str, dict], None]):
        """`send` gets a server's folder and an event, and does the slow work."""
        self._send = send
        self._waiting: Dict[str, Deque[dict]] = {}
        self._lock = threading.Lock()

    def add(self, path: str, event: dict) -> None:
        with self._lock:
            waiting = self._waiting.get(path)
            if waiting is not None:
                waiting.append(event)
                return
            self._waiting[path] = deque([event], MAX_WAITING)
        threading.Thread(target=self._work, args=(path,), daemon=True, name="discord").start()

    def _work(self, path: str) -> None:
        while True:
            with self._lock:
                if not self._waiting[path]:
                    del self._waiting[path]
                    return
                event = self._waiting[path].popleft()
            try:
                self._send(path, event)
            except Exception as e:
                print(f"Couldn't send a Discord message about {os.path.basename(path)}: {type(e).__name__}")


class Deliveries:
    """How the last message went, for each settings file. Forgotten when Isopod restarts."""

    def __init__(self) -> None:
        self._last: Dict[str, dict] = {}

    def record(self, path: str, error: Optional[str]) -> None:
        self._last[path] = {"time": time.time(), "error": error}

    def last(self, path: str) -> Optional[dict]:
        return self._last.get(path)

    def forget(self, path: str) -> None:
        self._last.pop(path, None)
