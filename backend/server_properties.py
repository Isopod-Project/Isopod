"""Common server.properties settings and the itzg environment variables that set them (#89).

The itzg images rewrite server.properties from their environment on every start, for each
variable that is set. So Isopod keeps these settings as environment variables, and an edit
made only in the file is lost on the next start if the variable is set too.
The Server Settings tab, the create/import forms and the file editor all use this one table.
"""
from typing import Dict, List, Optional

from . import bedrock, pumpkin

DIFFICULTIES = ["peaceful", "easy", "normal", "hard"]
JAVA_GAMEMODES = ["survival", "creative", "adventure", "spectator"]
BEDROCK_GAMEMODES = ["survival", "creative", "adventure"]

MAX_TEXT_LENGTH = 512


def _field(key, env, label, kind, default, help, options=None, min=None, max=None):
    return {"key": key, "env": env, "label": label, "type": kind, "default": default,
            "help": help, "options": options, "min": min, "max": max,
            "max_length": MAX_TEXT_LENGTH if kind == "text" else None}


JAVA_FIELDS = [
    _field("motd", "MOTD", "MOTD", "text", "A Minecraft Server", "The message shown under the server in the multiplayer list."),
    _field("max-players", "MAX_PLAYERS", "Max players", "number", "20", "How many players can be online at once.", min=1, max=10000),
    _field("view-distance", "VIEW_DISTANCE", "View distance", "number", "10", "How many chunks around each player the server sends.", min=2, max=32),
    _field("simulation-distance", "SIMULATION_DISTANCE", "Simulation distance", "number", "10", "How many chunks around each player keep ticking.", min=2, max=32),
    _field("difficulty", "DIFFICULTY", "Difficulty", "select", "easy", "", options=DIFFICULTIES),
    _field("gamemode", "MODE", "Game mode", "select", "survival", "The game mode new players start in.", options=JAVA_GAMEMODES),
    _field("pvp", "PVP", "PvP", "boolean", "true", "Players can hurt each other."),
    _field("online-mode", "ONLINE_MODE", "Online mode", "boolean", "true", "Check players against Mojang's account servers. Turn off only for offline LAN play."),
    _field("allow-flight", "ALLOW_FLIGHT", "Allow flight", "boolean", "false", "Don't kick players who fly in survival, e.g. with a flight mod."),
    _field("hardcore", "HARDCORE", "Hardcore", "boolean", "false", "Players are set to spectator when they die."),
    _field("spawn-protection", "SPAWN_PROTECTION", "Spawn protection", "number", "16", "Radius around spawn that only operators can build in. 0 turns it off.", min=0, max=10000),
    _field("allow-nether", "ALLOW_NETHER", "Allow Nether", "boolean", "true", "Players can travel to the Nether."),
    _field("enable-command-block", "ENABLE_COMMAND_BLOCK", "Command blocks", "boolean", "false", "Command blocks run their commands."),
    _field("force-gamemode", "FORCE_GAMEMODE", "Force game mode", "boolean", "false", "Put players in the default game mode every time they join."),
    _field("spawn-monsters", "SPAWN_MONSTERS", "Spawn monsters", "boolean", "true", "Hostile mobs spawn."),
]

BEDROCK_FIELDS = [
    _field("server-name", "SERVER_NAME", "Server name", "text", "Dedicated Server", "The name shown in the server list."),
    _field("max-players", "MAX_PLAYERS", "Max players", "number", "10", "How many players can be online at once.", min=1, max=10000),
    _field("view-distance", "VIEW_DISTANCE", "View distance", "number", "32", "How many chunks around each player the server sends.", min=5, max=96),
    _field("tick-distance", "TICK_DISTANCE", "Tick distance", "number", "4", "How many chunks around each player keep ticking.", min=4, max=12),
    _field("difficulty", "DIFFICULTY", "Difficulty", "select", "easy", "", options=DIFFICULTIES),
    _field("gamemode", "GAMEMODE", "Game mode", "select", "survival", "The game mode new players start in.", options=BEDROCK_GAMEMODES),
    _field("online-mode", "ONLINE_MODE", "Online mode", "boolean", "true", "Players must sign in with an Xbox account."),
    _field("allow-cheats", "ALLOW_CHEATS", "Allow cheats", "boolean", "false", "Commands like /give work."),
    _field("player-idle-timeout", "PLAYER_IDLE_TIMEOUT", "Player idle timeout", "number", "30", "Minutes before an idle player is kicked. 0 never kicks.", min=0, max=1440),
]


# The Java settings that Pumpkin has too (#88)
PUMPKIN_FIELDS = [f for f in JAVA_FIELDS if f["env"] in pumpkin.SETTINGS]


def _table(server_type: Optional[str]) -> List[dict]:
    if bedrock.is_bedrock(server_type):
        return BEDROCK_FIELDS
    return PUMPKIN_FIELDS if pumpkin.is_pumpkin(server_type) else JAVA_FIELDS


def fields(server_type: Optional[str]) -> List[dict]:
    return [dict(f) for f in _table(server_type)]


def file_name(server_type: Optional[str]) -> str:
    """The file in the server's data folder that has these settings."""
    return pumpkin.CONFIG_FILE if pumpkin.is_pumpkin(server_type) else "server.properties"


def _by_env(server_type: Optional[str]) -> Dict[str, dict]:
    return {f["env"]: f for f in _table(server_type)}


def validate(values: Optional[Dict[str, object]], server_type: Optional[str]) -> Dict[str, str]:
    """The settings from a create or import form, as env vars. Blank values are left out,
    so the server keeps Minecraft's default. Raises ValueError with a message for the user."""
    known = _by_env(server_type)
    result = {}
    for env, raw in (values or {}).items():
        field = known.get(env)
        if field is None:
            raise ValueError(f"{env} isn't a server setting Isopod knows.")
        value = "" if raw is None else str(raw).strip()
        if not value:
            continue
        label = field["label"]
        if field["type"] == "boolean":
            value = value.lower()
            if value not in ("true", "false"):
                raise ValueError(f"{label} must be true or false.")
        elif field["type"] == "select":
            value = value.lower()
            if value not in field["options"]:
                raise ValueError(f"{label} must be one of: {', '.join(field['options'])}.")
        elif field["type"] == "number":
            try:
                number = int(value)
            except ValueError:
                raise ValueError(f"{label} must be a whole number.")
            if not field["min"] <= number <= field["max"]:
                raise ValueError(f"{label} must be between {field['min']} and {field['max']}.")
            value = str(number)
        else:
            if "\n" in value or "\r" in value:
                raise ValueError(f"{label} must be one line.")
            if len(value) > MAX_TEXT_LENGTH:
                raise ValueError(f"{label} can be at most {MAX_TEXT_LENGTH} characters.")
        result[env] = value
    return result


_ESCAPES = {"t": "\t", "n": "\n", "r": "\r", "f": "\f"}


def _unescape(text: str) -> str:
    out, i = [], 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            nxt = text[i + 1]
            if nxt == "u" and i + 6 <= len(text):
                try:
                    out.append(chr(int(text[i + 2:i + 6], 16)))
                    i += 6
                    continue
                except ValueError:
                    pass
            out.append(_ESCAPES.get(nxt, nxt))
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def parse(content: str) -> Dict[str, str]:
    """key -> value from a .properties file. Handles comments, `=`/`:` separators and escapes."""
    result = {}
    for line in content.splitlines():
        stripped = line.lstrip()
        if not stripped or stripped[0] in "#!":
            continue
        key_end, sep_end = len(stripped), len(stripped)
        i = 0
        while i < len(stripped):
            ch = stripped[i]
            if ch == "\\":
                i += 2
                continue
            if ch in "=:" or ch.isspace():
                key_end = i
                j = i
                while j < len(stripped) and stripped[j].isspace():
                    j += 1
                if j < len(stripped) and stripped[j] in "=:" and (ch.isspace() or j == i):
                    j += 1
                while j < len(stripped) and stripped[j].isspace():
                    j += 1
                sep_end = j
                break
            i += 1
        result[_unescape(stripped[:key_end])] = _unescape(stripped[sep_end:])
    return result


def current_values(content: str, server_type: Optional[str]) -> Dict[str, str]:
    """env -> the value the server's settings file has now, for the fields in the table."""
    if pumpkin.is_pumpkin(server_type):
        known = _by_env(server_type)
        return {env: value for env, value in pumpkin.current_values(content).items() if env in known}
    props = parse(content)
    return {f["env"]: props[f["key"]] for f in _table(server_type) if f["key"] in props}


def _same(a: str, b: str) -> bool:
    return a.strip().lower() == b.strip().lower()


def _one_line(text: str) -> str:
    return text.replace("\r", "").replace("\n", "\\n")


def env_updates(content: str, env: Dict[str, str], server_type: Optional[str]) -> Dict[str, str]:
    """Env vars to change so the image keeps an edit made in server.properties.

    Only variables that are already set: the image leaves the others alone. `env` holds
    the values as Compose would pass them, with `$$` already turned back into `$`.
    """
    updates = {}
    for env_name, value in current_values(content, server_type).items():
        if env_name not in env:
            continue
        if env_name == "MOTD":
            # In the variable, a typed-out \\n starts the second line. Capitals matter here.
            value = _one_line(value)
            if value.strip() == _one_line(env[env_name]).strip():
                continue
        elif _same(env[env_name], value):
            continue
        if "\n" in value or "\r" in value:
            continue
        updates[env_name] = value
    return updates
