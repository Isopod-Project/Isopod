"""Pumpkin servers (TYPE=PUMPKIN, #88): a Minecraft server written in Rust. Experimental, and without mods.

They run Pumpkin's own image instead of itzg/minecraft-server, so Isopod does here what that image does for the others:

- Settings. Pumpkin reads pumpkin.toml and no environment variables. The Compose file still keeps the settings under
  the names itzg uses (MOTD, MAX_PLAYERS...), and write_config puts them in pumpkin.toml before every start.
- Commands. There's no RCON. A command is typed into the server's input, and its reply is read from the log.
- Who is online. The server's own status answer says so. Typing `list` would fill the log, as the dashboard asks often.

Its commands, worlds and access files are like vanilla's, except that the access files are in data/data.
Which Pumpkin runs is set in server_hardening.PUMPKIN_RELEASES.
"""
import json
import os
import re
import subprocess
import threading
import time
import tomllib
from typing import Dict, List, Optional, Tuple

from . import bedrock, instance_compose, safe_files, server_hardening

TYPE = "PUMPKIN"
CONFIG_FILE = "pumpkin.toml"
# Where it keeps ops.json, whitelist.json and the ban lists, in the server's data folder
ACCESS_DIR = "data"
DEFAULT_LEVEL_NAME = "world"

# A place in pumpkin.toml: the table, "" for the top of the file, and the key
Place = Tuple[str, str]

_JAVA = "networking.java"
_TEXT = {"MOTD": (_JAVA, "motd"), "SEED": ("", "seed"), "LEVEL": ("", "default_level_name")}
_NUMBERS = {"MAX_PLAYERS": (_JAVA, "max_players"), "VIEW_DISTANCE": (_JAVA, "view_distance"),
            "SIMULATION_DISTANCE": (_JAVA, "simulation_distance"), "SPAWN_PROTECTION": ("", "spawn_protection")}
_SWITCHES = {"ONLINE_MODE": (_JAVA, "online_mode"), "PVP": ("pvp", "enabled"), "ALLOW_FLIGHT": ("", "allow_flight"),
             "HARDCORE": ("", "hardcore"), "ALLOW_NETHER": ("", "allow_nether"), "FORCE_GAMEMODE": ("", "force_gamemode"),
             "ENABLE_WHITELIST": ("", "white_list")}
_CHOICES = {"DIFFICULTY": (("", "default_difficulty"), ("peaceful", "easy", "normal", "hard")),
            "MODE": (("", "default_gamemode"), ("survival", "creative", "adventure", "spectator"))}
SETTINGS: Dict[str, Place] = {**_TEXT, **_NUMBERS, **_SWITCHES, **{env: place for env, (place, _) in _CHOICES.items()}}

# What Isopod needs, whatever the file says
FIXED: Dict[Place, object] = {
    # The port in the container that's published
    (_JAVA, "enabled"): True, (_JAVA, "address"): "0.0.0.0:25565",
    # Only the Java port is published
    ("networking.bedrock", "enabled"): False,
    # Commands come in through the input. run_command tells replies from log lines by the time in front of those.
    ("commands", "use_console"): True, ("commands", "use_tty"): False,
    ("logging", "enabled"): True, ("logging", "color"): False, ("logging", "timestamp"): True,
    ("logging", "timestamp_format"): "[hour]:[minute]:[second]",
    # Isopod's updates bring the next Pumpkin
    ("update_checker", "enabled"): False,
    # On by default, and sends facts about the server to Pumpkin's developers
    ("telemetry", "enabled"): False,
}

# Minecraft's own defaults for a new server, where Pumpkin's are far higher (1000 players, 16 chunks)
NEW_SERVER_DEFAULTS = {"ONLINE_MODE": "true", "MAX_PLAYERS": "20", "VIEW_DISTANCE": "10", "SIMULATION_DISTANCE": "10"}


def is_pumpkin(server_type: Optional[str]) -> bool:
    return (server_type or "").strip().upper() == TYPE


def runs_in(instance_path: str) -> bool:
    """Whether the server in this folder is a Pumpkin server."""
    try:
        with open(os.path.join(instance_path, "docker-compose.yml"), encoding="utf-8") as f:
            return server_hardening.is_pumpkin_service((instance_compose.read_yaml(f) or {})["services"]["mc"])
    except Exception:
        return False


def unsupported(version: Optional[str]) -> Optional[str]:
    """Why there's no Pumpkin for this Minecraft version, or None if there is one."""
    if server_hardening.pumpkin_image(version):
        return None
    versions = ", ".join(server_hardening.PUMPKIN_RELEASES)
    return f"Isopod has no Pumpkin for Minecraft {version}. It runs Pumpkin for Minecraft {versions}."


def access_dir(data_dir: str, server_type: Optional[str]) -> str:
    """The folder with ops.json, whitelist.json and the ban lists of a Java or Pumpkin server."""
    return os.path.join(data_dir, ACCESS_DIR) if is_pumpkin(server_type) else data_dir


def compose_service(slug: str, motd: str, port: int, version: Optional[str], memory: Optional[str], seed: Optional[str],
                    difficulty: Optional[str], gamemode: Optional[str], whitelist: bool) -> dict:
    """The docker-compose service for a new Pumpkin server. server_hardening.apply adds how it's run."""
    env = {
        "EULA": "TRUE",
        "TYPE": TYPE,
        "VERSION": version or "latest",
        "MEMORY": memory or "1G",
        "MOTD": motd,
        "SEED": seed or "",
        "DIFFICULTY": difficulty or "easy",
        "MODE": gamemode or "survival",
        "ENABLE_WHITELIST": "true" if whitelist else "false",
        **NEW_SERVER_DEFAULTS,
    }
    return {
        "image": server_hardening.pumpkin_image(version),
        "container_name": f"isopod_{slug}",
        "ports": [f"{port}:25565"],
        "environment": [f"{k}={v}" for k, v in env.items()],
        "volumes": ["./data:/data"],
        "restart": "unless-stopped",
    }


# ---------- pumpkin.toml ----------

def _value(env_name: str, text: str) -> object:
    """A setting as pumpkin.toml has it. Raises ValueError with a message for the user."""
    if env_name in _NUMBERS:
        if not re.fullmatch(r"[0-9]{1,9}", text):
            raise ValueError(f"{env_name} must be a whole number.")
        return int(text)
    if env_name in _SWITCHES:
        if text.lower() not in ("true", "false"):
            raise ValueError(f"{env_name} must be true or false.")
        return text.lower() == "true"
    if env_name in _CHOICES:
        if text.lower() not in _CHOICES[env_name][1]:
            raise ValueError(f"{env_name} must be one of: {', '.join(_CHOICES[env_name][1])}.")
        return text.capitalize()
    # As in the itzg image, a typed-out \n starts the message's second line
    return text.replace("\\n", "\n") if env_name == "MOTD" else text


def wanted(env: Dict[str, str]) -> Dict[Place, object]:
    """What pumpkin.toml must say for a server with this environment. A blank or missing setting isn't touched."""
    values = {place: _value(name, env[name].strip()) for name, place in SETTINGS.items() if (env.get(name) or "").strip()}
    if ("", "white_list") in values:
        # Also sends away who is online when they're taken off the list
        values["", "enforce_whitelist"] = values["", "white_list"]
    # As in vanilla. Online mode doesn't start without it.
    values[_JAVA, "encryption"] = values.get((_JAVA, "online_mode"), True)
    return {**values, **FIXED}


def _lookup(parsed: dict, place: Place) -> object:
    table, key = place
    for part in table.split(".") if table else []:
        parsed = parsed.get(part) if isinstance(parsed, dict) else None
    return parsed.get(key) if isinstance(parsed, dict) else None


def _toml(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    # A JSON string is a TOML one too, apart from this character
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007F")


UNREADABLE = (f"Isopod can't change {CONFIG_FILE}, because it isn't written in the usual way. Fix it in the Files tab, "
              "or delete it, and Pumpkin writes a new one.")

_TABLE = re.compile(r"\s*\[\s*([A-Za-z0-9_.\-]+)\s*\]\s*(?:#.*)?")
_KEY = re.compile(r"\s*([A-Za-z0-9_\-]+)\s*=")


def with_values(content: str, values: Dict[Place, object]) -> str:
    """pumpkin.toml with these values, and everything else as it was, comments too. Raises ValueError if it can't be done."""
    try:
        before = tomllib.loads(content)
    except tomllib.TOMLDecodeError as e:
        raise ValueError(UNREADABLE) from e
    left = {place: value for place, value in values.items() if _lookup(before, place) != value or type(_lookup(before, place)) is not type(value)}
    if not left:
        return content
    lines, table, ends = [], "", {"": 0}
    for line in content.splitlines():
        header, key = _TABLE.fullmatch(line), _KEY.match(line)
        if header:
            table = header.group(1)
        elif line.lstrip().startswith("["):
            table = "?"  # A list of tables, or a name in quotes. Nothing of ours is in one.
        elif key and (table, key.group(1)) in left:
            line = f"{key.group(1)} = {_toml(left.pop((table, key.group(1))))}"
        lines.append(line)
        if line.strip():
            ends[table] = len(lines)
    # New keys go at the end of their table. From the bottom up, so that the places above stay right.
    for table in sorted({table for table, _ in left}, key=lambda t: ends.get(t, len(lines) + 1), reverse=True):
        added = [f"{key} = {_toml(value)}" for (place, key), value in left.items() if place == table]
        if table in ends:
            lines[ends[table]:ends[table]] = added
        else:
            lines += ["", f"[{table}]", *added]
    result = "\n".join(lines) + "\n"
    try:
        after = tomllib.loads(result)
    except tomllib.TOMLDecodeError as e:
        raise ValueError(UNREADABLE) from e
    if any(_lookup(after, place) != value for place, value in values.items()):
        raise ValueError(UNREADABLE)
    return result


def read_config(data_dir: str) -> str:
    """The text of pumpkin.toml, or "" before the first start."""
    try:
        with safe_files.open_text(os.path.join(data_dir, CONFIG_FILE)) as f:
            return f.read()
    except FileNotFoundError:
        return ""


def write_config(data_dir: str, env: Dict[str, str]) -> None:
    """Put the server's settings in pumpkin.toml, for the start that follows. ValueError has a message for the user."""
    values = wanted(env)
    if os.path.isfile(os.path.join(data_dir, "server-icon.png")):
        values["", "favicon_path"] = "server-icon.png"
    try:
        content = read_config(data_dir)
        changed = with_values(content, values)
        if changed != content:
            safe_files.write_text(os.path.join(data_dir, CONFIG_FILE), changed, root=data_dir)
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError(UNREADABLE) from e


def current_values(content: str) -> Dict[str, str]:
    """Setting -> the value pumpkin.toml has now, as the environment writes it. {} if the file can't be read."""
    try:
        parsed = tomllib.loads(content)
    except tomllib.TOMLDecodeError:
        return {}
    found = {name: _lookup(parsed, place) for name, place in SETTINGS.items()}
    return {name: str(value).lower() if isinstance(value, bool) or name in _CHOICES else str(value)
            for name, value in found.items() if isinstance(value, (str, int))}


def level_name(data_dir: str) -> str:
    """The world in pumpkin.toml: the one a running server uses."""
    try:
        return current_values(read_config(data_dir)).get("LEVEL") or DEFAULT_LEVEL_NAME
    except (OSError, UnicodeDecodeError):
        return DEFAULT_LEVEL_NAME


# ---------- the running server ----------

# Types a line into the server's console. Pumpkin is the container's first process.
_TYPE_LINE = 'printf "%s\\n" "$1" > /proc/1/fd/0'

# What the server writes on its own begins with the time. A command's reply doesn't.
_LOG_LINE = re.compile(r"\d\d:\d\d:\d\d +(?:TRACE|DEBUG|INFO|WARN|ERROR) ")

NOT_ANSWERED = "The server didn't answer in time."
REPLY_WAIT = 2.0
REPLY_QUIET = 0.25
POLL_INTERVAL = 0.1

_locks: Dict[str, threading.Lock] = {}


def _reply(lines: List[Tuple[str, str]]) -> str:
    return "\n".join(text.rstrip() for _, text in lines if text.strip() and not _LOG_LINE.match(text))


def run_command(instance_path: str, command: str, until: str = "", timeout: float = 10) -> Tuple[bool, str]:
    """Type a command into the console and read its reply from the log. Returns (whether it was sent, reply).

    Waits until the reply stops growing, or a moment if there's none. With `until`, waits for that text instead, up
    to the timeout. Raises TimeoutError if the server doesn't take the command: it may still do so later."""
    command = " ".join(command.splitlines()).strip()
    # One at a time, so that no command gets another one's reply
    with _locks.setdefault(instance_path, threading.Lock()):
        before = bedrock.log_lines_after(instance_path, None)
        try:
            sent = subprocess.run(
                instance_compose.command(instance_path, "exec", "-T", "mc", "sh", "-c", _TYPE_LINE, "sh", command),
                cwd=instance_path, capture_output=True, text=True, timeout=timeout,
            )
        except subprocess.TimeoutExpired as e:
            raise TimeoutError(NOT_ANSWERED) from e
        except OSError as e:
            print(f"Couldn't send a command to Pumpkin: {e}")
            return False, "Couldn't reach the server console."
        if sent.returncode != 0:
            return False, "The server isn't running."
        if before is None:
            return True, ""
        marker = before[-1][0] if before else "1970-01-01T00:00:00Z"
        lines: List[Tuple[str, str]] = []
        start = changed = time.monotonic()
        while True:
            time.sleep(POLL_INTERVAL)
            now = time.monotonic()
            latest = bedrock.log_lines_after(instance_path, marker)
            if latest is not None and len(latest) > len(lines):
                lines, changed = latest, now
            reply = _reply(lines)
            if until in reply if until else reply and now - changed >= REPLY_QUIET:
                return True, reply
            if now - start >= (timeout if until else REPLY_WAIT):
                return True, reply


# A status request, as a client's server list sends it, and a ping, after which the server hangs up at once
_STATUS_REQUEST = (rb"\020\000\212\006\011127.0.0.1\143\335\001" rb"\001\000" rb"\011\001\000\000\000\000\000\000\000\000").decode()
_ASK_STATUS = f"printf '{_STATUS_REQUEST}' | timeout 3 nc 127.0.0.1 25565"


def parse_status(answer: bytes) -> Optional[dict]:
    """Who is online, from the server's answer to a status request. It names at most 12 players."""
    start = answer.find(b"{")
    if start < 0:
        return None
    try:
        status, _ = json.JSONDecoder().raw_decode(answer[start:].decode("utf-8", errors="replace"))
        found = status["players"]
        names = [player["name"] for player in found.get("sample") or []]
        return {"online": int(found["online"]), "max": int(found["max"]), "players": [name for name in names if isinstance(name, str)]}
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def online_players(instance_path: str) -> Optional[dict]:
    """The online players of a running server, or None if it doesn't answer."""
    try:
        result = subprocess.run(
            instance_compose.command(instance_path, "exec", "-T", "mc", "sh", "-c", _ASK_STATUS),
            cwd=instance_path, capture_output=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_status(result.stdout)
