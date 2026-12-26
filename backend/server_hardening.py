"""Locks down the container each server runs in (#237).

The game port is the part of Isopod meant to face the internet, so the container behind it
gets as few powers as the itzg images can run with:

- It runs as SERVER_USER from the start, so the image's entrypoint never needs root to
  chown /data or switch users. The backend owns /data over to that user before each start
  instead (prepare_data_dir).
- Every Linux capability is dropped, and no-new-privileges stops setuid binaries in the
  image (su, passwd, mount...) from gaining any back.
- The root filesystem is read-only. The images only write to /data and /tmp; /tmp is a
  tmpfs, mounted exec because Netty unpacks its native transport there.
- A PID limit stops a runaway or hostile process from fork-bombing the host.
- Each Java server gets its own random RCON password. RCON is never published; Isopod
  reaches it through `docker compose exec`, inside the container.
- The container's log is capped, so a noisy mod or a crash loop can't fill the disk (#324).
- It gets a minute to save when it's stopped, instead of Docker's 10 seconds (#437).
- The image is pinned to a tested itzg release, updated deliberately with Isopod releases.

Auto-pause is the one exception. Its knockd watches the game port through a raw socket,
and gets CAP_NET_RAW from a file capability on the binary. no-new-privileges blocks file
capabilities, so a server with auto-pause on keeps NET_RAW and goes without
no-new-privileges. Everything else still applies to it.

Each Compose project gets its own default network, and Isopod runs one server per project,
so servers can't reach each other's RCON port.

apply() is idempotent and runs on every write Isopod makes to a compose file and before
every start, so servers created by older versions pick the settings up then.
"""
import os
import re
import secrets
from typing import Optional, Tuple

from .server_memory import container_limit

# Tested itzg releases. Bump these deliberately, after checking every server type starts.
JAVA_IMAGE_VERSION = "2026.11.1"
BEDROCK_IMAGE_VERSION = "2026.11.1"

JAVA_REPO = "itzg/minecraft-server"
BEDROCK_REPO = "itzg/minecraft-bedrock-server"
PUMPKIN_REPO = "ghcr.io/pumpkin-mc/pumpkin"

# Minecraft version -> the tested Pumpkin for it, newest first (#88). When adding one, check the commands, replies and
# files that pumpkin.py relies on: they change between releases.
PUMPKIN_RELEASES = {"26.4": "0.3.0"}

# Variants itzg publishes for JAVA_IMAGE_VERSION, as in `<version>-<variant>`.
JAVA_VARIANTS = {
    "java8", "java8-jdk", "java11", "java16", "java17", "java17-graalvm",
    "java21", "java21-alpine", "java21-graalvm", "java21-jdk",
    "java25", "java25-alpine", "java25-graalvm", "java25-jdk",
}

# The itzg images' own minecraft user. Files it already wrote in /data belong to it.
SERVER_UID = 1000
SERVER_GID = 1000
SERVER_USER = f"{SERVER_UID}:{SERVER_GID}"

PIDS_LIMIT = 4096
# Building Spigot runs a few Java processes at once, however much RAM the server gets (#45)
SPIGOT_BUILD_MEMORY = 4 * 1024 ** 3

# Docker keeps this much of each server's log and drops the oldest part. The driver is named
# because the host's default may be one that refuses these options.
LOG_MAX_MB = 10
LOG_FILES = 3


# How long a server gets to save its world when it's stopped. Docker's own default is 10 seconds (#437).
STOP_GRACE_PERIOD = "1m"
# While it's still being downloaded, there's nothing to save
SETUP_STOP_SECONDS = 10


def log_limit() -> dict:
    return {"driver": "json-file", "options": {"max-size": f"{LOG_MAX_MB}m", "max-file": str(LOG_FILES)}}


# Older versions wrote this on every server. It bypassed the host's own DNS settings.
LEGACY_DNS = ["8.8.8.8", "1.1.1.1"]
# The RCON value every server shared before #237. Public, so it's replaced wherever it's found.
SHARED_RCON_DEFAULT = "isopod"
RCON_CONTAINER_PORT = "25575"

_RELEASE_TAG = re.compile(r"\d{4}\.\d+\.\d+(?:-(?P<variant>.+))?")


def new_rcon_password() -> str:
    return secrets.token_urlsafe(24)


def _split_image(image: str) -> Tuple[str, str]:
    image = image.strip()
    # Docker Hub's own registry name, as in docker.io/itzg/minecraft-server
    image = re.sub(r"^docker\.io/", "", image)
    repo, _, tag = image.partition(":")
    return repo, tag


def is_java_image(image: Optional[str]) -> bool:
    """Whether it's itzg's Java image, or none is set yet."""
    return _split_image(image or "")[0] in ("", JAVA_REPO)


def java_variant(image: str) -> Optional[str]:
    """The Java variant an itzg image tag names (java21, java17-alpine...), or "" for the default one."""
    _, tag = _split_image(image)
    match = _RELEASE_TAG.fullmatch(tag)
    if match:
        tag = match.group("variant") or ""
    elif tag.startswith("stable-"):
        tag = tag[len("stable-"):]
    return "" if tag in ("", "latest", "stable") else tag


def pin_image(image: str, bedrock_server: bool) -> str:
    """The pinned itzg release of image, keeping its Java variant.

    Images that aren't itzg's, digests, and variants the pinned release doesn't publish are
    left as they are.
    """
    if not isinstance(image, str) or "@" in image:
        return image
    repo, _ = _split_image(image)
    if bedrock_server:
        return f"{BEDROCK_REPO}:{BEDROCK_IMAGE_VERSION}" if repo == BEDROCK_REPO else image
    if repo != JAVA_REPO:
        return image
    variant = java_variant(image)
    if variant == "":
        return f"{JAVA_REPO}:{JAVA_IMAGE_VERSION}"
    if variant in JAVA_VARIANTS:
        return f"{JAVA_REPO}:{JAVA_IMAGE_VERSION}-{variant}"
    return image


def pumpkin_image(version: Optional[str]) -> Optional[str]:
    """The Pumpkin image for a Minecraft version, the newest for "latest". None if there's none."""
    version = str(version or "latest").strip().lower()
    release = next(iter(PUMPKIN_RELEASES.values())) if version == "latest" else PUMPKIN_RELEASES.get(version)
    return f"{PUMPKIN_REPO}:{release}" if release else None


def java_image(java_tag: str) -> str:
    """The pinned Java image for a variant like java21."""
    return pin_image(f"{JAVA_REPO}:{java_tag}", False)


def _env_get(env, key: str) -> Optional[str]:
    if isinstance(env, dict):
        value = env.get(key)
        return None if value is None else str(value)
    for item in env or []:
        if isinstance(item, str) and item.startswith(f"{key}="):
            return item.split("=", 1)[1]
    return None


def _env_set(env, key: str, value: str):
    if isinstance(env, dict):
        env[key] = value
        return env
    env = list(env or [])
    for i, item in enumerate(env):
        if isinstance(item, str) and item.startswith(f"{key}="):
            env[i] = f"{key}={value}"
            return env
    env.append(f"{key}={value}")
    return env


def _publishes_rcon(mapping) -> bool:
    if isinstance(mapping, dict):
        return str(mapping.get("target")) == RCON_CONTAINER_PORT
    container_side = str(mapping).rsplit(":", 1)[-1].split("/")[0]
    return container_side == RCON_CONTAINER_PORT


def is_pumpkin_service(service: dict) -> bool:
    return str(_env_get(service.get("environment"), "TYPE") or "").strip().upper() == "PUMPKIN"


def apply(service: dict, bedrock_server: bool) -> bool:
    """Harden one server's Compose service in place. Returns whether anything changed."""
    before = repr(service)
    env = service.get("environment")
    autopause = str(_env_get(env, "ENABLE_AUTOPAUSE") or "").lower() == "true"
    pumpkin_server = is_pumpkin_service(service)

    if pumpkin_server:
        # Start says so if there's no image for the version
        service["image"] = pumpkin_image(_env_get(env, "VERSION")) or service.get("image")
        # Its files go where it's started, and commands come in through its input (see pumpkin.py)
        service["working_dir"] = "/data"
        service["stdin_open"] = True
    elif service.get("image"):
        service["image"] = pin_image(service["image"], bedrock_server)
    service["user"] = SERVER_USER
    service["cap_drop"] = ["ALL"]
    # knockd needs a raw socket to see the first join attempt (see the module docstring)
    if autopause and not bedrock_server and not pumpkin_server:
        service["cap_add"] = ["NET_RAW"]
        service.pop("security_opt", None)
    else:
        service.pop("cap_add", None)
        service["security_opt"] = ["no-new-privileges:true"]
    service["pids_limit"] = PIDS_LIMIT
    service["read_only"] = True
    service["tmpfs"] = ["/tmp:exec"]
    # Settings someone else wrote stay, so Start refuses them instead of quietly replacing them
    service.setdefault("logging", log_limit())
    service.setdefault("stop_grace_period", STOP_GRACE_PERIOD)
    for key in ("privileged", "network_mode", "pid", "ipc", "devices"):
        service.pop(key, None)
    if service.get("dns") == LEGACY_DNS:
        del service["dns"]
    if service.get("ports"):
        service["ports"] = [p for p in service["ports"] if not _publishes_rcon(p)]

    if not bedrock_server:
        limit = container_limit(_env_get(env, "MAX_MEMORY") or _env_get(env, "MEMORY") or "1G")
        if limit is not None and str(_env_get(env, "TYPE") or "").upper() == "SPIGOT":
            limit = max(limit, SPIGOT_BUILD_MEMORY)
        if limit is None:
            service.pop("mem_limit", None)
            service.pop("memswap_limit", None)
        else:
            service["mem_limit"] = service["memswap_limit"] = limit
    if not bedrock_server and not pumpkin_server:
        password = _env_get(env, "RCON_PASSWORD")
        if not password or password == SHARED_RCON_DEFAULT:
            service["environment"] = _env_set(env, "RCON_PASSWORD", new_rcon_password())
    return repr(service) != before


def apply_to_compose(config) -> bool:
    """apply() to the server service of a docker-compose.yml's contents."""
    services = config.get("services") if isinstance(config, dict) else None
    if not isinstance(services, dict) or not services:
        return False
    service = services.get("mc") or next(iter(services.values()))
    if not isinstance(service, dict) or service.get("build"):
        return False
    server_type = _env_get(service.get("environment"), "TYPE") or ""
    return apply(service, server_type.upper() == "BEDROCK")


def forget_rcon_password(service: dict) -> None:
    """Drop the RCON password from a copied service, so apply() gives the copy its own."""
    env = service.get("environment")
    if isinstance(env, dict):
        env.pop("RCON_PASSWORD", None)
    elif isinstance(env, list):
        service["environment"] = [e for e in env if not (isinstance(e, str) and e.startswith("RCON_PASSWORD="))]


def prepare_data_dir(data_dir: str) -> int:
    """Hand everything in a server's data folder to SERVER_USER. Returns how many entries changed.

    The server can't chown files itself any more, and the backend (root) writes into this
    folder too: mods, users.json, the server icon. Only entries owned by someone else are
    touched, so a folder that's already right costs one stat per file.
    """
    os.makedirs(data_dir, exist_ok=True)
    changed = 0

    def fix(path: str) -> None:
        nonlocal changed
        try:
            st = os.lstat(path)
            if st.st_uid != SERVER_UID or st.st_gid != SERVER_GID:
                os.lchown(path, SERVER_UID, SERVER_GID)
                changed += 1
        except OSError as e:
            print(f"Couldn't hand {path} to the server user: {e}")

    fix(data_dir)
    for root, dirs, files in os.walk(data_dir):
        for name in dirs + files:
            fix(os.path.join(root, name))
    return changed
