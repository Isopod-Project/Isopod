"""Bedrock Edition support: native Bedrock Dedicated Server instances and Geyser/Floodgate cross-play.

A Bedrock instance (TYPE=BEDROCK) runs itzg/minecraft-bedrock-server instead of
itzg/minecraft-server. It listens on 19132, has no RCON (commands go through the
image's send-command helper), and keeps its worlds under data/worlds/.

Bedrock 26.60 clients only connect over NetherNet (#176): HTTP signaling over TCP on the
server port, then WebRTC over UDP. Each Bedrock port is published for both protocols, and
the server is told the one address players reach it on (see apply_transport).

Cross-play lets Bedrock players join a Java server. Turning it on (ISOPOD_CROSSPLAY=true)
adds Geyser and Floodgate from GeyserMC's download API to the PLUGINS or MODS list and
publishes a UDP port (ISOPOD_BEDROCK_PORT) for Geyser's Bedrock listener.
"""
import os
import re
import stat
import subprocess
import threading
import time
import ipaddress
from typing import Callable, Dict, List, Optional, Tuple

from . import instance_compose, safe_files

BEDROCK_IMAGE = "itzg/minecraft-bedrock-server"
BEDROCK_CONTAINER_PORT = 19132
DEFAULT_BEDROCK_PORT = 19132

CROSSPLAY_ENV = "ISOPOD_CROSSPLAY"
BEDROCK_PORT_ENV = "ISOPOD_BEDROCK_PORT"

GEYSER_DOWNLOAD = "https://download.geysermc.org/v2/projects/{project}/versions/latest/builds/latest/downloads/{platform}"

# Java server TYPE -> (GeyserMC download platform, itzg variable that downloads the jars)
CROSSPLAY_PLATFORMS = {
    "PAPER": ("spigot", "PLUGINS"),
    "PURPUR": ("spigot", "PLUGINS"),
    "FABRIC": ("fabric", "MODS"),
    "NEOFORGE": ("neoforge", "MODS"),
}

# Geyser and Floodgate for Fabric both need Fabric API.
FABRIC_API = "fabric-api"

# Bedrock only has these world types; Java ones fall back to DEFAULT.
LEVEL_TYPES = {"DEFAULT", "FLAT", "LEGACY"}
GAMEMODES = {"survival", "creative", "adventure"}

# Bedrock Dedicated Server logs this once players can join.
READY_MARKER = "Server started."

# BDS logs this at the start of every run. Players listed before it belong to an earlier run.
# With the end of the line's "[... INFO] " prefix, because a player can be called "Starting Server"
START_MARKER = "] Starting Server"

# "Player connected: Tacoz YouTube, xuid: 2535400000000001"
# "Player disconnected: Tacoz YouTube, xuid: 2535400000000001, pfid: 7f3c..."
PLAYER_EVENT = re.compile(r"Player (connected|disconnected): (.+?), xuid: ?(\d*)")

# "[2024-01-01 12:00:00:123 INFO] " in front of BDS's own log lines
BDS_LINE_PREFIX = re.compile(r"^\[\d{4}-\d{2}-\d{2} [\d:]+ \w+\] ")

# "There are 2/10 players online:", then the names on the next line: "Tacoz YouTube, Alex".
# The whole line has to match, because add-ons can write to the log too.
LIST_REPLY = re.compile(BDS_LINE_PREFIX.pattern + r"There are (\d+)/\d+ players online:\s*$")

# Docker only drops old lines once a log is full, and what's left is always much longer than
# this, even if it's all empty lines. A server that is still starting has a far shorter log.
ROTATED_LOG_MIN = 250_000

# BDS's own default when server.properties has no max-players.
DEFAULT_MAX_PLAYERS = 10


def is_bedrock(server_type: Optional[str]) -> bool:
    return (server_type or "").upper() == "BEDROCK"


def supports_crossplay(server_type: Optional[str]) -> bool:
    return (server_type or "").upper() in CROSSPLAY_PLATFORMS


def crossplay_enabled(env: dict) -> bool:
    return str(env.get(CROSSPLAY_ENV, "")).lower() == "true"


def crossplay_urls(server_type: str) -> List[str]:
    platform = CROSSPLAY_PLATFORMS[server_type.upper()][0]
    return [GEYSER_DOWNLOAD.format(project=p, platform=platform) for p in ("geyser", "floodgate")]


def compose_service(slug: str, name: str, port: int, version: Optional[str], seed: Optional[str],
                    level_type: Optional[str], difficulty: Optional[str], gamemode: Optional[str],
                    allow_list_enabled: bool, allow_list_users: List[str]) -> dict:
    """The docker-compose service for a new Bedrock Dedicated Server instance."""
    version = version or "LATEST"
    if version.lower() in ("latest", "preview"):
        version = version.upper()
    level_type = (level_type or "DEFAULT").upper()
    gamemode = (gamemode or "survival").lower()
    env = [
        "EULA=TRUE",
        "TYPE=BEDROCK",
        f"VERSION={version}",
        f"SERVER_NAME={name} Hosted by Isopod",
        f"LEVEL_SEED={seed or ''}",
        f"LEVEL_TYPE={level_type if level_type in LEVEL_TYPES else 'DEFAULT'}",
        f"DIFFICULTY={difficulty or 'easy'}",
        f"GAMEMODE={gamemode if gamemode in GAMEMODES else 'survival'}",
        f"TRANSPORT={'nethernet' if uses_nethernet(version) else 'raknet'}",
    ]
    # Always set: current BDS turns the allowlist on when server.properties doesn't say (#176)
    env.append(f"ALLOW_LIST={'true' if allow_list_enabled else 'false'}")
    # The entrypoint turns the allowlist on whenever ALLOW_LIST_USERS has names, so it's only
    # set while the allowlist is on. users.json keeps the names either way.
    if allow_list_enabled and allow_list_users:
        env.append(f"ALLOW_LIST_USERS={','.join(allow_list_users)}")
    return {
        "image": BEDROCK_IMAGE,
        "container_name": f"isopod_{slug}",
        "ports": with_signaling_ports([f"{port}:{BEDROCK_CONTAINER_PORT}/udp"]),
        "environment": env,
        "volumes": ["./data:/data"],
        "restart": "unless-stopped",
        # send-command writes to the server console through the container's stdin
        "stdin_open": True,
        "tty": True,
    }


def host_port(mapping) -> Optional[int]:
    try:
        return int(str(mapping).split(":")[0])
    except ValueError:
        return None


def is_bedrock_mapping(mapping) -> bool:
    """True for a port mapping that publishes the Bedrock (Geyser or BDS) UDP listener."""
    return str(mapping).endswith(f":{BEDROCK_CONTAINER_PORT}/udp")


def bedrock_port(service: dict) -> Optional[int]:
    """The host port Bedrock players connect to, or None if the instance doesn't accept them."""
    for mapping in service.get("ports") or []:
        if is_bedrock_mapping(mapping):
            return host_port(mapping)
    return None


def reassign_ports(service: dict, used_ports: set, game_port: Optional[int] = None,
                   limits: Optional[Callable[[bool], Tuple[int, int]]] = None) -> None:
    """Move every published port to a free host port, keeping its container side and protocol.

    The first mapping is the game port; game_port, when given, is tried for it first.
    A Bedrock port's TCP signaling mapping moves with it.

    `limits(is_bedrock)` gives the first and last port that players can reach. A taken port inside
    them moves to another one inside them, or a ValueError says that there's none.
    """
    new_ports = []
    for i, mapping in enumerate(p for p in service.get("ports") or [] if not is_signaling_mapping(p)):
        current = host_port(mapping)
        if current is None:
            new_ports.append(mapping)
            continue
        port = game_port if i == 0 and game_port else current
        low, high = limits(is_bedrock_mapping(mapping)) if limits else (1024, 65535)
        if limits and port in used_ports and low <= port <= high:
            free = (p for p in [*range(port, high + 1), *range(max(low, 1024), port)] if p not in used_ports)
            port = next(free, None)
            if port is None:
                raise ValueError(f"Every port from {low} to {high} is used by another server.")
        while port in used_ports or port < 1024:
            port += 1
        used_ports.add(port)
        container_side = str(mapping).split(":", 1)[1] if ":" in str(mapping) else str(mapping)
        new_ports.append(f"{port}:{container_side}")
    service["ports"] = with_signaling_ports(new_ports)


# NetherNet (#176). BDS made it the default in 1.26.50, and 26.60 clients can't use RakNet.
NETHERNET_MIN_VERSION = (1, 26, 50)
# Bedrock ports are published over TCP too, for NetherNet's HTTP signaling
SIGNALING_SUFFIX = f":{BEDROCK_CONTAINER_PORT}/tcp"
# The -D options Isopod sets on a cross-play server through itzg's JVM_DD_OPTS
GEYSER_DD_OPTS = ("geyserTransport", "geyserAdvertiseAddresses")


def uses_nethernet(version: Optional[str]) -> bool:
    """True unless VERSION pins a BDS release older than NetherNet, which only speaks RakNet."""
    numbers = [int(n) for n in re.findall(r"\d+", version or "")[:3]]
    if not numbers:
        # LATEST, PREVIEW, or anything else itzg resolves to a current release
        return True
    # Releases are numbered 1.26.x; a bare 26.x or later is newer than any of them
    return numbers[0] >= 2 or tuple(numbers) >= NETHERNET_MIN_VERSION


def is_signaling_mapping(mapping) -> bool:
    return str(mapping).endswith(SIGNALING_SUFFIX)


def with_signaling_ports(ports: List) -> List:
    """ports with a TCP mapping right after each Bedrock UDP one, on the same host port, and no others."""
    result = []
    for mapping in ports or []:
        if is_signaling_mapping(mapping):
            continue
        result.append(mapping)
        port = host_port(mapping) if is_bedrock_mapping(mapping) else None
        if port is not None:
            result.append(f"{port}{SIGNALING_SUFFIX}")
    return result


def valid_address(address: str) -> bool:
    """True for an IP literal. BDS refuses host names in server-udp-ports."""
    try:
        ipaddress.ip_address(address)
    except ValueError:
        return False
    return True


def _ip_part(address: str) -> str:
    return f"[{address}]" if ":" in address else address


def udp_ports_setting(address: Optional[str], public_port: int) -> str:
    """server-udp-ports for one UDP port shared by every player.

    BDS tells players to connect to address:public_port, and listens on the container's
    Bedrock port, which Docker publishes as public_port. Without an address BDS offers its
    own container address, which only works with host networking.
    """
    ports = f"{public_port}:{BEDROCK_CONTAINER_PORT}"
    return f"{_ip_part(address)}:{ports}" if address else ports


def _env_set(service: dict, values: Dict[str, Optional[str]]) -> bool:
    """Set (or, for None, remove) environment variables, keeping the list or mapping form."""
    raw = service.get("environment")
    items = list(raw.items()) if isinstance(raw, dict) else [
        tuple(str(e).split("=", 1)) if "=" in str(e) else (str(e), None) for e in raw or []]
    current = dict(items)
    if all(current.get(k) == v and (v is not None or k not in current) for k, v in values.items()):
        return False
    kept = [(k, v) for k, v in items if k not in values]
    kept += [(k, v) for k, v in values.items() if v is not None]
    if isinstance(raw, dict):
        service["environment"] = dict(kept)
    else:
        service["environment"] = [k if v is None else f"{k}={v}" for k, v in kept]
    return True


def _geyser_dd_opts(current: Optional[str], address: Optional[str], public_port: Optional[int]) -> Optional[str]:
    """JVM_DD_OPTS with Isopod's Geyser options replaced. None when nothing is left."""
    opts = [o for o in (current or "").split() if o.split(":", 1)[0] not in GEYSER_DD_OPTS]
    if public_port is not None:
        opts.append("geyserTransport:nethernet")
        if address:
            # The port players reach Geyser on, which Docker maps to the container's 19132
            opts.append(f"geyserAdvertiseAddresses:{_ip_part(address)}:{public_port}")
    return " ".join(opts) or None


def apply_transport(service: dict, address: Optional[str]) -> bool:
    """Set a server up for the transport current Bedrock clients use. Returns True if it changed.

    Runs before every start, so existing servers move to NetherNet and pick up a new port or
    address. address is the IP players connect to (the public IP or the user's choice), or
    None if it isn't known.
    """
    ports = with_signaling_ports(service.get("ports") or [])
    changed = ports != (service.get("ports") or [])
    service["ports"] = ports
    env = dict(
        (str(e).split("=", 1) + [""])[:2] for e in service.get("environment") or []
    ) if isinstance(service.get("environment"), list) else dict(service.get("environment") or {})
    port = bedrock_port(service)

    if is_bedrock(env.get("TYPE")):
        if uses_nethernet(env.get("VERSION")) and port is not None:
            values = {"TRANSPORT": "nethernet", "SERVER_UDP_PORTS": udp_ports_setting(address, port)}
        else:
            values = {"TRANSPORT": "raknet", "SERVER_UDP_PORTS": None}
        return _env_set(service, values) or changed

    # A Java server: Geyser's options while cross-play is on, none of them after
    enabled = crossplay_enabled(env) and port is not None
    dd_opts = _geyser_dd_opts(env.get("JVM_DD_OPTS"), address, port if enabled else None)
    if dd_opts == (env.get("JVM_DD_OPTS") or None):
        return changed
    return _env_set(service, {"JVM_DD_OPTS": dd_opts}) or changed


def repair_allow_list(service: dict) -> bool:
    """Turn the allowlist off on a Bedrock server that never set ALLOW_LIST. Returns True if it changed.

    Isopod used to leave ALLOW_LIST out while the allowlist was off, and current BDS
    releases then turn it on with nobody on it, so no one can join (#176). The dashboard
    already shows such a server's allowlist as off.
    """
    raw = service.get("environment")
    names = list(raw) if isinstance(raw, dict) else [str(e).split("=", 1)[0] for e in raw or []]
    env = raw if isinstance(raw, dict) else dict(str(e).split("=", 1) for e in raw or [] if "=" in str(e))
    if not is_bedrock(env.get("TYPE")) or "ALLOW_LIST" in names or _split_list(env.get("ALLOW_LIST_USERS")):
        return False
    return _env_set(service, {"ALLOW_LIST": "false"})


def _split_list(value: Optional[str]) -> List[str]:
    return [x.strip() for x in str(value or "").replace("\n", ",").split(",") if x.strip()]


def apply_crossplay(service: dict, env: dict, data_dir: str, was_enabled: bool) -> None:
    """Install or remove Geyser and Floodgate to match ISOPOD_CROSSPLAY. Edits service and env in place.

    Does nothing unless cross-play is on or was on before this save, so a Geyser the user
    installed by hand is left alone. Raises ValueError for a bad Bedrock port or a server
    type Geyser can't run on.
    """
    server_type = (env.get("TYPE") or "").upper()
    enabled = crossplay_enabled(env)
    if not enabled and not was_enabled:
        return
    if enabled and not supports_crossplay(server_type):
        raise ValueError("Bedrock cross-play needs a Paper, Purpur, Fabric, or NeoForge server.")

    # Drop whatever an earlier toggle added, then add back what the current setting needs
    for key in ("PLUGINS", "MODS"):
        kept = [u for u in _split_list(env.get(key)) if "download.geysermc.org" not in u]
        if kept:
            env[key] = ",".join(kept)
        else:
            env.pop(key, None)
    ports = [p for p in (service.get("ports") or []) if not is_bedrock_mapping(p) and not is_signaling_mapping(p)]

    if enabled:
        try:
            port = int(env.get(BEDROCK_PORT_ENV) or DEFAULT_BEDROCK_PORT)
        except ValueError:
            raise ValueError("Bedrock port must be a number.")
        min_port = 1 if instance_compose.uses_host_docker() else 1024
        if not min_port <= port <= 65535:
            raise ValueError(f"Bedrock port must be between {min_port} and 65535.")
        env[BEDROCK_PORT_ENV] = str(port)
        platform_key = CROSSPLAY_PLATFORMS[server_type][1]
        env[platform_key] = ",".join(_split_list(env.get(platform_key)) + crossplay_urls(server_type))
        if server_type == "FABRIC":
            projects = _split_list(env.get("MODRINTH_PROJECTS"))
            if FABRIC_API not in [p.split(":", 1)[0].lower() for p in projects]:
                env["MODRINTH_PROJECTS"] = ",".join(projects + [FABRIC_API])
        ports.append(f"{port}:{BEDROCK_CONTAINER_PORT}/udp")
    else:
        remove_crossplay_jars(data_dir)

    service["ports"] = with_signaling_ports(ports)


def remove_crossplay_jars(data_dir: str) -> List[str]:
    """Delete downloaded Geyser and Floodgate jars so turning cross-play off really removes them."""
    removed = []
    for folder in ("plugins", "mods"):
        path = os.path.join(data_dir, folder)
        if not os.path.isdir(path) or not safe_files.is_inside(data_dir, path):
            continue
        with safe_files.open_folder(data_dir, path) as at:
            for entry in os.scandir(path if at is None else at):
                name = entry.name.lower()
                if entry.is_file() and name.endswith((".jar", ".jar.disabled")) and name.startswith(("geyser", "floodgate")):
                    os.remove(entry.path, dir_fd=at)
                    removed.append(entry.name)
    return removed


def _has_level(world: str, dir_fd: Optional[int]) -> bool:
    try:
        return stat.S_ISREG(os.stat(os.path.join(world, "level.dat"), dir_fd=dir_fd, follow_symlinks=False).st_mode)
    except OSError:
        return False


def world_names(data_dir: str) -> List[str]:
    """The Bedrock worlds in data/worlds/, apart from any whose level.dat is a link."""
    worlds = os.path.join(data_dir, "worlds")
    try:
        with safe_files.open_folder(data_dir, worlds) as at:
            return [e.name for e in os.scandir(worlds if at is None else at)
                    if e.is_dir(follow_symlinks=False) and _has_level(e.path, at)]
    except (FileNotFoundError, safe_files.UnsafePathError):
        return []


def find_world_dirs(data_dir: str) -> List[str]:
    """["worlds"] when data/worlds/ holds a Bedrock world, else []."""
    return ["worlds"] if world_names(data_dir) else []


def parse_online_players(log: str) -> Optional[Dict[str, Optional[str]]]:
    """Gamertag -> XUID (None if the log had none) for the players online at the end of a BDS log.

    Rebuilt from connect/disconnect lines, starting over at each server start, so players
    still listed when the server stopped or crashed don't carry over into the next run.
    A reply to `list` names everyone online, so the list starts over there too. One is
    ignored if its names don't directly follow it, don't add up, or could be something else.

    None if the log has neither, so it can't tell who joined before its first line.
    """
    online: Dict[str, Optional[str]] = {}
    known = False
    xuids: Dict[str, str] = {}

    def leave(name: str) -> None:
        # Gamertags are case-insensitive, so a rejoin with different casing replaces the old entry
        for same in [n for n in online if n.lower() == name.lower()]:
            del online[same]

    lines = (log or "").splitlines()

    def unprefixed(at: int) -> str:
        line = lines[at].strip() if at < len(lines) else ""
        return "" if BDS_LINE_PREFIX.match(line) else line

    for i, line in enumerate(lines):
        if START_MARKER in line:
            online, known = {}, True
            continue
        reply = LIST_REPLY.match(line)
        if reply:
            count = int(reply.group(1))
            names = [name.strip() for name in unprefixed(i + 1).split(",")] if count else []
            # With more text after the names, either line could be a command typed meanwhile
            if len(names) == count and all(names) and not (count and unprefixed(i + 2)):
                online, known = {name: xuids.get(name.lower()) for name in names}, True
            continue
        event = PLAYER_EVENT.search(line)
        if event:
            name = event.group(2).strip()
            leave(name)
            if event.group(1) == "connected" and name:
                online[name] = event.group(3) or None
                if event.group(3):
                    xuids[name.lower()] = event.group(3)
    return online if known else None


def read_max_players(data_dir: str) -> int:
    """max-players from server.properties, or BDS's default if it's missing or unreadable."""
    try:
        with safe_files.open_text(os.path.join(data_dir, "server.properties")) as f:
            for line in f:
                key, sep, value = line.partition("=")
                if sep and key.strip() == "max-players":
                    return int(value.strip())
    except (OSError, ValueError):
        pass
    return DEFAULT_MAX_PLAYERS


def _read_log(instance_path: str) -> Optional[str]:
    try:
        result = subprocess.run(
            instance_compose.command(instance_path, "logs", "--no-log-prefix", "mc"),
            cwd=instance_path, capture_output=True, text=True, timeout=10,
        )
    except Exception as e:
        print(f"Couldn't read the Bedrock server log: {e}")
        return None
    return result.stdout if result.returncode == 0 else None


# A server that didn't answer `list` isn't asked again for this long
LIST_RETRY_SECONDS = 30
_list_locks: Dict[str, threading.Lock] = {}
_list_unanswered: Dict[str, float] = {}


def _ask_who_is_online(instance_path: str) -> Optional[Dict[str, Optional[str]]]:
    """Have `list` put everyone's names back in the log. None if the server doesn't answer."""
    with _list_locks.setdefault(instance_path, threading.Lock()):
        # Someone else may have asked while this waited
        online = parse_online_players(_read_log(instance_path) or "")
        if online is not None:
            return online
        asked = _list_unanswered.get(instance_path)
        if asked is not None and time.monotonic() - asked < LIST_RETRY_SECONDS:
            return None
        run_command(instance_path, "list")
        online = parse_online_players(_read_log(instance_path) or "")
        if online is None:
            _list_unanswered[instance_path] = time.monotonic()
        else:
            _list_unanswered.pop(instance_path, None)
        return online


def online_players(instance_path: str) -> Optional[dict]:
    """Online players of a running BDS instance, read from its container log. None if it can't tell.

    Docker drops the oldest lines of a long log (server_hardening.log_limit). Once the server's
    start is gone, `list` puts everyone's names back in the log, which lasts until they're dropped too.
    """
    log = _read_log(instance_path)
    if log is None:
        return None
    online = parse_online_players(log)
    if online is None and len(log) >= ROTATED_LOG_MIN:
        online = _ask_who_is_online(instance_path)
        if online is None:
            return None
    online = online or {}
    return {
        "online": len(online),
        "max": read_max_players(os.path.join(instance_path, "data")),
        "players": list(online),
        "xuids": online,
    }


SEND_TIMED_OUT = "The server didn't accept the command in time."


def send_command(instance_path: str, command: str, timeout: int = 10) -> Tuple[bool, str]:
    """Type a command into the Bedrock server console. The output only shows up in the log."""
    try:
        result = subprocess.run(
            instance_compose.command(instance_path, "exec", "-T", "mc", "send-command", command),
            cwd=instance_path, capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False, SEND_TIMED_OUT
    except Exception as e:
        print(f"Bedrock send-command failed: {e}")
        return False, "Couldn't send the command to the server."
    return result.returncode == 0, (result.stdout + result.stderr).strip()


# How long to wait for a command's reply in the log. BDS answers within a fraction of a
# second, so a command that prints nothing gives up after COMMAND_REPLY_WAIT.
COMMAND_REPLY_WAIT = 1.5
COMMAND_REPLY_QUIET = 0.3
COMMAND_POLL_INTERVAL = 0.1

# Log lines BDS writes on its own, which can land between a command and its reply
UNRELATED_LINE = re.compile(r"^(Player (connected|disconnected|Spawned): |Running AutoCompaction)")


def _log_lines_after(instance_path: str, after: Optional[str]) -> Optional[List[Tuple[str, str]]]:
    """(docker timestamp, text) for each log line, newer than `after` if given. None if the log can't be read."""
    args = instance_compose.command(instance_path, "logs", "--no-log-prefix", "--timestamps")
    args += ["--since", after] if after else ["--tail=1"]
    try:
        result = subprocess.run(args + ["mc"], cwd=instance_path, capture_output=True, text=True, timeout=5)
    except Exception as e:
        print(f"Couldn't read the Bedrock server log: {e}")
        return None
    if result.returncode != 0:
        return None
    lines = []
    for line in result.stdout.splitlines():
        stamp, _, text = line.partition(" ")
        if after is None or _timestamp_key(stamp) > _timestamp_key(after):
            lines.append((stamp, text))
    return lines


def _timestamp_key(stamp: str) -> str:
    """Docker trims trailing zeros from its nanosecond timestamps, so pad them before comparing."""
    base, dot, rest = stamp.rstrip("Z").partition(".")
    return f"{base}.{rest.ljust(9, '0')}" if dot else f"{base}.{'0' * 9}"


def command_reply(command: str, lines: List[str]) -> str:
    """The reply to a command, from the log lines written after it was sent."""
    reply = []
    for line in lines:
        text = BDS_LINE_PREFIX.sub("", line.rstrip())
        # The console's TTY echoes the command itself into the log
        if text and text != command.strip() and not UNRELATED_LINE.search(text):
            reply.append(text)
    return "\n".join(reply)


def run_command(instance_path: str, command: str) -> Tuple[bool, str]:
    """Send a console command and return its reply, read from the log lines that follow it.

    Bedrock has no RCON, so send-command prints nothing; the reply only reaches the log.
    Waits until the reply stops growing, or COMMAND_REPLY_WAIT if nothing shows up.
    """
    before = _log_lines_after(instance_path, None)
    ok, output = send_command(instance_path, command)
    if not ok or before is None:
        return ok, output
    # An empty log means everything written from here on is new
    marker = before[-1][0] if before else "1970-01-01T00:00:00Z"

    lines: List[Tuple[str, str]] = []
    start = last_change = time.monotonic()
    while True:
        time.sleep(COMMAND_POLL_INTERVAL)
        now = time.monotonic()
        latest = _log_lines_after(instance_path, marker)
        if latest is not None and len(latest) > len(lines):
            lines, last_change = latest, now
        if command_reply(command, [text for _, text in lines]) and now - last_change >= COMMAND_REPLY_QUIET:
            break
        if now - start >= COMMAND_REPLY_WAIT:
            break
    return True, command_reply(command, [text for _, text in lines])


# BDS finishes writing pending chunks within a few seconds of `save hold`.
SAVE_HOLD_WAIT = 5


def hold_saving(instance_path: str) -> Optional[bool]:
    """Stop a running Bedrock server writing its world files, so they can be copied.

    False if it isn't running, None if it didn't answer and may have stopped writing."""
    ok, output = send_command(instance_path, "save hold")
    if ok:
        time.sleep(SAVE_HOLD_WAIT)
        return True
    return None if output == SEND_TIMED_OUT else False


def saving_finished(instance_path: str, timeout: float = 15) -> bool:
    """Whether a server told to hold saving confirms that everything is on disk."""
    deadline = time.monotonic() + timeout
    while True:
        ok, reply = run_command(instance_path, "save query")
        if ok and "Data saved" in reply:
            return True
        if not ok or time.monotonic() >= deadline:
            return False
        time.sleep(1)


def resume_saving(instance_path: str) -> bool:
    return send_command(instance_path, "save resume")[0]
