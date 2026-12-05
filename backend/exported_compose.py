"""Rebuild the docker-compose.yml of an imported server export (#259).

Exports are meant to be shared, so an export's compose file is untrusted. Compose would
run whatever it says: any image, bind mounts into Isopod's own files, privileged mode.
An import therefore keeps only what a server Isopod created could have: an itzg image,
`./data:/data`, the game port (and the cross-play port), a restart policy and
environment variables. Everything else is reported back as dropped.
"""
import re
from typing import Callable, List, Optional, Tuple

from . import bedrock, crashes

JAVA_IMAGE = "itzg/minecraft-server"

# Files Isopod keeps in an instance's folder. Anything else at the top of an export is
# dropped, because Compose reads some files there on its own: .env, compose.yaml,
# docker-compose.override.yml.
ROOT_ENTRIES = {"data", "docker-compose.yml", "isopod-meta.json", "icon.png", "modpack_mods.json"}

_TAG = r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}"
ENV_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

# Compose fills this in from Isopod's own environment. Servers that download from
# CurseForge get it, as a newly created one would.
CF_API_KEY_REF = "${CF_API_KEY}"


def allowed_image(image, bedrock_server: bool) -> bool:
    """True for the itzg image a server of this kind runs, with or without a tag."""
    repo = bedrock.BEDROCK_IMAGE if bedrock_server else JAVA_IMAGE
    return isinstance(image, str) and re.fullmatch(
        rf"(?:docker\.io/)?{re.escape(repo)}(?::{_TAG})?", image.strip()) is not None


def literal(value: str) -> str:
    """value with every `$` escaped for Compose. An already escaped `$$` stays as it is,
    so a server exported and imported again doesn't gain a `$` each time."""
    return re.sub(r"\$\$|\$", "$$", value)


def _env_items(raw) -> List[Tuple[object, object]]:
    if isinstance(raw, dict):
        return list(raw.items())
    items = []
    for entry in raw if isinstance(raw, list) else []:
        if isinstance(entry, str) and "=" in entry:
            items.append(tuple(entry.split("=", 1)))
        else:
            # A bare name copies that variable from Isopod's environment into the server
            items.append((entry, None))
    return items


def environment(raw) -> Tuple[dict, List[str]]:
    """The export's variables that can be kept, and the names of the ones that can't.

    Values are escaped so Compose doesn't fill `${...}` in from Isopod's own environment,
    which would show its secrets to anyone who can read the server's MOTD or console.
    """
    env, dropped = {}, []
    for key, value in _env_items(raw):
        if not isinstance(key, str) or not ENV_NAME_RE.fullmatch(key) or value is None \
                or not isinstance(value, (str, int, float, bool)):
            dropped.append(f"environment variable {key}")
            continue
        if isinstance(value, bool):
            value = "true" if value else "false"
        env[key] = literal(str(value))
    env.pop("CF_API_KEY", None)
    # Every server gets its own RCON password; the imported one is replaced on write (#237)
    env.pop("RCON_PASSWORD", None)
    if (env.get("TYPE") or "").upper() == "AUTO_CURSEFORGE" or env.get("CURSEFORGE_FILES"):
        env["CF_API_KEY"] = CF_API_KEY_REF
    return env, dropped


def _host_port(mapping, low: int, high: int) -> Optional[int]:
    port = bedrock.host_port(mapping)
    return port if port is not None and low <= port <= high else None


def rebuild(config, slug: str, default_image: Callable[[dict], str],
            port_range: Callable[[bool], Tuple[int, int]]) -> Tuple[dict, List[str]]:
    """A compose file for an imported server, and what was left out of the export's.

    default_image(env) names the image for a Java server whose export had none Isopod
    allows. port_range(bedrock_server) bounds the host ports kept as hints; the caller
    still moves them off ports other servers use.
    """
    if not isinstance(config, dict):
        raise ValueError("The export's docker-compose.yml isn't a Compose file.")
    services = config.get("services")
    if not isinstance(services, dict) or not services:
        raise ValueError("The export's docker-compose.yml has no server in it.")
    name = "mc" if "mc" in services else next(iter(services))
    old = services[name]
    if not isinstance(old, dict):
        raise ValueError("The export's docker-compose.yml has no server in it.")

    dropped = [f"top-level {key}" for key in config if key != "services"]
    dropped += [f"service {other}" for other in services if other != name]

    env, dropped_env = environment(old.get("environment"))
    is_bedrock = bedrock.is_bedrock(env.get("TYPE"))

    image = old.get("image")
    if allowed_image(image, is_bedrock):
        image = image.strip()
    else:
        if image:
            dropped.append(f"image {image}")
        image = bedrock.BEDROCK_IMAGE if is_bedrock else default_image(env)

    if old.get("volumes") not in (None, ["./data:/data"]):
        dropped.append("volumes")
    kept = {"image", "container_name", "ports", "environment", "volumes", "dns", "restart",
            "stdin_open", "tty"}
    dropped += sorted(str(key) for key in old if key not in kept)
    dropped += dropped_env

    if old.get("dns") not in (None, ["8.8.8.8", "1.1.1.1"]):
        dropped.append("dns")

    old_ports = old.get("ports") if isinstance(old.get("ports"), list) else []
    low, high = port_range(is_bedrock)
    game_port = _host_port(old_ports[0], low, high) if old_ports else None
    if is_bedrock:
        ports = [f"{game_port or bedrock.DEFAULT_BEDROCK_PORT}:{bedrock.BEDROCK_CONTAINER_PORT}/udp"]
    else:
        ports = [f"{game_port or 25565}:25565"]
        if bedrock.crossplay_enabled(env) and bedrock.supports_crossplay(env.get("TYPE")):
            b_low, b_high = port_range(True)
            old_bedrock = next((p for p in old_ports[1:] if bedrock.is_bedrock_mapping(p)), None)
            b_port = (_host_port(old_bedrock, b_low, b_high)
                      or _host_port(env.get(bedrock.BEDROCK_PORT_ENV), b_low, b_high)
                      or bedrock.DEFAULT_BEDROCK_PORT)
            ports.append(f"{b_port}:{bedrock.BEDROCK_CONTAINER_PORT}/udp")
    # Only the game port, and on Java the cross-play port, are published again
    extra = [p for p in old_ports[1:] if not bedrock.is_signaling_mapping(p)]
    if len(ports) > 1:
        kept_bedrock = next((i for i, p in enumerate(extra) if bedrock.is_bedrock_mapping(p)), None)
        extra = [p for i, p in enumerate(extra) if i != kept_bedrock]
    dropped += [f"port {p}" for p in extra]

    restart = old.get("restart")
    policy = crashes.policy_from_compose(restart) if restart else crashes.DEFAULT_RESTART_POLICY

    service = {
        "image": image,
        "container_name": f"isopod_{slug}",
        "ports": bedrock.with_signaling_ports(ports),
        "environment": [f"{k}={v}" for k, v in env.items()],
        "volumes": ["./data:/data"],
        "restart": crashes.RESTART_POLICIES[policy],
    }
    if is_bedrock:
        service.update({"stdin_open": True, "tty": True})
    return {"services": {"mc": service}}, dropped


def describe(dropped: List[str]) -> Optional[str]:
    if not dropped:
        return None
    return ("Some settings in this export weren't imported, because Isopod only runs its own "
            f"server setup: {', '.join(dropped)}.")
