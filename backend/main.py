import os
import sys
import subprocess
import shutil
import signal
import re
import secrets
import zipfile
import zlib
import tempfile
import asyncio
import contextlib
import functools
import glob
import ipaddress
import mimetypes
import unicodedata
import urllib.parse
from fastapi import FastAPI, HTTPException, File, UploadFile, Request, BackgroundTasks, Form, Body, Depends, Query
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel
from dotenv import load_dotenv
import docker
import yaml
from typing import Annotated, Awaitable, BinaryIO, Callable, Iterable, Iterator, List, Literal, Optional, Dict, Any, Set, Union, Tuple
from datetime import datetime, timezone
import httpx
import io
import hashlib
import json
import time
from . import resource_packs as rp
from . import backups
from . import instance_compose
from . import server_hardening
from . import exported_compose
from . import exports
from . import resource_usage, server_memory
from . import players
from . import pumpkin
from . import modpacks
from . import manual_downloads
from . import notes
from . import memory_advice
from . import curseforge_key
from . import diagnostics
from . import curseforge_installs, server_packs
from . import public_http, technic
from . import hybrids
from . import spigot
from . import crashes
from . import disk_space
from . import rollback
from . import bedrock
from . import bedrock_users
from . import bedrock_addons
from . import datapacks
from . import hostname_proxy
from . import launcher_instances
from . import level_dat
from . import worlds
from . import user_sync
from . import content_limits
from .published_files import MismatchError, PublishedFile
from . import console_stream
from . import security
from . import autopause
from . import access, auth
from . import tours
from .public_address import PublicAddress
from . import trash
from . import banner
from . import self_update
from . import server_properties
from . import jvm_options
from . import server_versions
from . import safe_files
from . import image_mods, mod_updates
from . import state_files
from . import uptime
from . import schedules
from . import notifications
from . import server_operations
import threading
from concurrent.futures import ThreadPoolExecutor

for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(line_buffering=True)

load_dotenv()

# FastAPI's /docs, /redoc and /openapi.json are off: they sit outside /api, so they'd show the whole
# API to anyone who can reach the port, and nothing in Isopod uses them (#290).
app = FastAPI(title="Isopod Backend", docs_url=None, redoc_url=None, openapi_url=None)

@app.exception_handler(disk_space.NotEnoughSpace)
async def not_enough_space(request: Request, error: disk_space.NotEnoughSpace):
    return JSONResponse({"detail": str(error)}, status_code=507)

ISOPOD_VERSION = "v0.5.0"
GITHUB_REPO = os.getenv("GITHUB_REPO", "Isopod-Project/Isopod")

# CurseForge's official API requires a key (https://console.curseforge.com), set in Settings or as
# CURSEFORGE_API_KEY (see curseforge_key). Instance compose files reference ${CF_API_KEY} and never
# contain the secret itself.
CF_API_BASE = "https://api.curseforge.com/v1"
CF_KEY_MISSING = "Add your CurseForge API key in Settings → CurseForge."
CF_KEY_REJECTED = "CurseForge rejected the API key. Check it in Settings → CurseForge."


def cf_api_key() -> str:
    return cf_key_store.current()


def cf_status_error(res: httpx.Response, context: str = "") -> HTTPException:
    """The error for a non-200 CurseForge reply; a key problem points to the setting."""
    if curseforge_key.is_blocked(res):
        return HTTPException(status_code=502, detail=curseforge_key.BLOCKED)
    if res.status_code in (401, 403):
        return HTTPException(status_code=502, detail=CF_KEY_REJECTED)
    return HTTPException(status_code=502, detail=f"CurseForge API returned {res.status_code}{context}")

def cf_numeric_id(value: str, label: str) -> int:
    """Only ASCII decimal IDs may occupy CurseForge URL path segments."""
    if not re.fullmatch(r"[0-9]{1,20}", str(value)):
        raise HTTPException(status_code=400, detail=f"Invalid CurseForge {label} ID")
    return int(value)


def cf_api_headers() -> Dict[str, str]:
    """Per-request headers for api.curseforge.com. Never set these as client defaults: several
    handlers share one client between Modrinth and CurseForge, and the key must only go to CurseForge."""
    headers = {"User-Agent": "Isopod/1.0", "Accept": "application/json"}
    key = cf_api_key()
    if key:
        headers["x-api-key"] = key
    return headers

# Internal state for background update checks
cached_update_info: Optional[Dict[str, Any]] = None

class SystemInfo(BaseModel):
    version: str
    is_docker: bool

class UpdateInfo(BaseModel):
    current_version: str
    latest_version: str
    has_update: bool
    release_notes: str
    published_at: Optional[str] = None
    can_self_update: bool = False
    failed_version: Optional[str] = None


# Added first so it runs last, only for requests that are allowed
app.add_middleware(disk_space.UploadSpaceMiddleware, uploads={
    r"/api/instances/import": ("this import", None),
    # With some room for the names of a folder's files
    r"/api/instances/[^/]+/datapacks/upload": ("this upload", datapacks.MAX_UPLOAD_BYTES + 32 * 1024 ** 2),
})

SERVERS_DIR = os.getenv("SERVERS_DIR", "./servers")

# Middleware added last runs first: security headers, CORS, then the cross-origin guard, then the login check.
# Every /api route needs a session from the dashboard login (backend/auth.py).
auth_store = auth.AuthStore(os.path.join(SERVERS_DIR, ".isopod_auth.json"))
tour_store = tours.TourStore(os.path.join(SERVERS_DIR, tours.TOURS_FILE))
isopod_runs = diagnostics.Runs(os.path.join(SERVERS_DIR, diagnostics.RUNS_FILE))
# CF_API_KEY too: it's what older setups set, and what the key store itself exports
cf_key_store = curseforge_key.KeyStore(
    os.path.join(SERVERS_DIR, ".isopod_curseforge_key.json"),
    os.getenv("CURSEFORGE_API_KEY") or os.getenv("CF_API_KEY") or "")
cf_key_store.apply()
# The address with HTTPS, when a proxy adds it
PUBLIC_ORIGIN = security.public_origin_from_env()
app.include_router(auth.create_router(auth_store, PUBLIC_ORIGIN))
app.include_router(tours.create_router(tour_store, lambda: ISOPOD_VERSION))
app.add_middleware(auth.AuthMiddleware, store=auth_store)

# The frontend is served from this same origin, so cross-origin access is off unless
# ISOPOD_CORS_ORIGINS lists extra origins (e.g. the Vite dev server). See backend/security.py.
CORS_ORIGINS = security.allowed_origins_from_env()
app.add_middleware(security.OriginGuardMiddleware, allowed_origins=CORS_ORIGINS, public_origin=PUBLIC_ORIGIN)
if CORS_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

# Added last so it runs first and wraps every response, including the early rejections above (#261).
app.add_middleware(security.SecurityHeadersMiddleware)

def get_current_version() -> str:
    # The code that's actually running. Older versions wrote .isopod_version before updating,
    # which could claim a version that never got installed, so that file is ignored.
    return ISOPOD_VERSION

def self_update_compose_file() -> Optional[str]:
    """The compose file an update can rebuild from. A standard install has none in its container."""
    for name in ("isopod-compose.yml", "docker-compose.yml"):
        if os.path.exists(name):
            return name
    return None


try:
    docker_client = docker.from_env()
except docker.errors.DockerException:
    print("Warning: Could not connect to Docker daemon.")
    docker_client = None

def get_settings_path() -> str:
    return os.path.join(SERVERS_DIR, "isopod_settings.json")

def get_docker_client():
    global docker_client
    if docker_client is None:
        try:
            socket_path = None
            if not instance_compose.uses_host_docker():
                socket_path = (state_files.read(get_settings_path()) or {}).get("dockerSocket")
            if socket_path and os.path.exists(socket_path):
                docker_client = docker.DockerClient(base_url=f"unix://{socket_path}")
            else:
                docker_client = docker.from_env()
        except Exception:
            pass
    return docker_client


class InstanceConfig(BaseModel):
    image: str
    environment: Dict[str, str]
    # always | on-failure | never; left unchanged when omitted
    port: Optional[int] = None
    restart_policy: Optional[str] = None

class ModResponse(BaseModel):
    id: str
    name: str
    summary: str
    icon_url: Optional[str]
    author: str
    downloads: int
    url: str

class InstanceStatus(BaseModel):
    instance_id: str
    is_running: bool
    containers: list

class CreateInstanceRequest(BaseModel):
    name: str
    template: str
    port: int
    version: Optional[str] = "latest"
    loader_version: Optional[str] = "latest"
    modrinth_id: Optional[str] = None
    cf_id: Optional[str] = None
    technic_id: Optional[str] = None
    modpack_version: Optional[str] = None
    group: Optional[str] = "No group"
    icon_url: Optional[str] = None
    memory: Optional[str] = "1G"
    # World settings
    seed: Optional[str] = None
    level_type: Optional[str] = "DEFAULT"
    difficulty: Optional[str] = "easy"
    gamemode: Optional[str] = "survival"
    generate_structures: Optional[bool] = True
    whitelist_enabled: Optional[bool] = None
    whitelist_users: Optional[List[str]] = None
    # The user ticked "I accept the Minecraft EULA"; a server can't be created without it
    eula_accepted: bool = False
    # server.properties settings from the form's Advanced section, as itzg env vars (#89)
    properties: Optional[Dict[str, str]] = None

EULA_REQUIRED = "You must accept the Minecraft EULA to create a server."
# A MEMORY value itzg accepts, as in 4G or 3072M (#284)
MEMORY_INVALID = "RAM must be a size like 4G or 3072M."
MEMORY_RE = re.compile(r"[0-9]{1,6}(?:\.[0-9]{1,2})?[MmGg]")


class RenameInstanceRequest(BaseModel):
    name: str

class DuplicateInstanceRequest(BaseModel):
    name: Optional[str] = None

class BackupSettingsRequest(BaseModel):
    enabled: bool
    interval_hours: float
    keep: int
    snapshot_keep: int = backups.DEFAULT_SETTINGS["snapshot_keep"]
    on_start: bool = False

class CommandRequest(BaseModel):
    command: str

class Instance(BaseModel):
    id: str
    name: str
    path: str
    has_compose: bool
    status: str
    group: str = "No group"
    icon_url: Optional[str] = None

def instance_dir(slug: str) -> Optional[str]:
    """The folder for an instance slug inside SERVERS_DIR, or None if the slug would escape it."""
    servers_root = os.path.realpath(SERVERS_DIR)
    path = os.path.realpath(os.path.join(servers_root, slug))
    # Containment check (also what CodeQL recognizes as a path-injection sanitizer).
    # An empty slug resolves to SERVERS_DIR itself, which this rejects too.
    if not path.startswith(servers_root + os.sep):
        return None
    return path

def forget_server_access(slug: str) -> None:
    """A new server mustn't be open to whoever had access to an earlier one with its ID (#64)."""
    try:
        auth_store.forget_server(slug)
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Couldn't save who may use the server: {e.strerror or e}.") from e

def new_instance_dir(name: str) -> Tuple[str, str]:
    """A free slug and folder for a new instance called name, adding -1, -2... on collisions."""
    base_slug = generate_slug(name)
    slug = base_slug
    counter = 1
    while True:
        path = instance_dir(slug)
        if path is None:
            raise HTTPException(status_code=400, detail="Instance name needs at least one letter or number")
        if not os.path.exists(path):
            forget_server_access(slug)
            return slug, path
        slug = f"{base_slug}-{counter}"
        counter += 1

MAX_SERVER_NAME = 100
# After the name in the message of a new server
MOTD_SUFFIX = " Hosted by Isopod"
# They'd make the text around a name read backwards
_BIDI_CONTROLS = set("\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")

def clean_server_name(value: Any) -> str:
    """A server name as it was typed, without characters that can't be shown. Empty if nothing is left."""
    if not isinstance(value, str):
        return ""
    kinds = ((c, unicodedata.category(c)) for c in value if c not in _BIDI_CONTROLS)
    return "".join(" " if kind in ("Cc", "Zl", "Zp") else c for c, kind in kinds if kind != "Cs").strip()

def typed_server_name(value: str) -> str:
    name = clean_server_name(value)
    if len(name) > MAX_SERVER_NAME:
        raise HTTPException(status_code=400, detail=f"A server name can have at most {MAX_SERVER_NAME} characters.")
    return name

def name_from_id(instance_id: str) -> str:
    """What servers without a stored name are called: those from before Isopod kept it (#332)."""
    return instance_id.replace("-", " ").title()

def server_name(instance_path: str, meta: Optional[dict] = None) -> str:
    stored = clean_server_name((get_instance_meta(instance_path) if meta is None else meta).get("name"))
    return stored[:MAX_SERVER_NAME] or name_from_id(os.path.basename(instance_path))

def add_number(name: str, number: str) -> str:
    """name with a number after it. The end of a long name goes, not the number."""
    return f"{name[:MAX_SERVER_NAME - len(number) - 1].rstrip()} {number}" if number else name[:MAX_SERVER_NAME]

def numbered_name(name: str, base_slug: str, slug: str) -> str:
    """A server's name, with the number its ID got if the plain one is taken."""
    return add_number(name, slug[len(base_slug) + 1:])

def unused_name(name: str) -> str:
    """name, with a number if another server is called that."""
    used = {instance.name for instance in list_instances()}
    result, counter = name, 1
    while result in used:
        result = add_number(name, str(counter))
        counter += 1
    return result

# An ID, slug, or version number that's safe to put in a URL path: no slashes, no "..".
URL_SEGMENT_RE = re.compile(r"[A-Za-z0-9_+-]+(?:\.[A-Za-z0-9_+-]+)*")

def url_segment(value: Optional[str], label: str) -> Optional[str]:
    """value, checked safe to put in a URL path. Empty stays None; anything else is a 400."""
    if not value:
        return None
    if URL_SEGMENT_RE.fullmatch(value):
        return value
    raise HTTPException(status_code=400, detail=f"Invalid {label}")

def get_instance_path(instance_id: str) -> str:
    # Basic sanitize
    safe_id = "".join(c for c in instance_id if c.isalnum() or c in ('-', '_'))
    path = instance_dir(safe_id)
    if path is None or not os.path.isdir(path):
        raise HTTPException(status_code=404, detail="Instance not found")
    return path

DEFAULT_INSTANCE_META = {"group": "No group"}

def instance_meta_path(instance_path: str) -> str:
    return os.path.join(instance_path, "isopod-meta.json")

def get_instance_meta(instance_path: str) -> dict:
    meta = state_files.read(instance_meta_path(instance_path))
    return dict(DEFAULT_INSTANCE_META) if meta is None else meta

def change_instance_meta(instance_path: str, change: Callable[[dict], Optional[dict]]) -> bool:
    """Merge what `change` makes of the instance's current metadata into it. Requests do this from
    several threads, so one waits for the other. Nothing is saved if `change` returns None."""
    def merge(current: Optional[dict]) -> Optional[dict]:
        meta = dict(DEFAULT_INSTANCE_META) if current is None else current
        changes = change(meta)
        return None if changes is None else {**meta, **changes}
    return state_files.update(instance_meta_path(instance_path), merge)

def save_instance_meta(instance_path: str, meta: dict, only_if: Optional[dict] = None) -> bool:
    """Merge into the instance's metadata. With only_if, nothing is saved unless the metadata
    still has those values."""
    def change(current: dict) -> Optional[dict]:
        if only_if and any(current.get(k) != v for k, v in only_if.items()):
            return None
        return meta
    return change_instance_meta(instance_path, change)

def try_save_instance_meta(instance_path: str, meta: dict) -> None:
    """For when stopping a server or recording its crash matters more than the metadata."""
    try:
        save_instance_meta(instance_path, meta)
    except OSError as e:
        print(f"Couldn't save the metadata of {os.path.basename(instance_path)}: {e}")

# In the metadata: when the server was last seen running, 0 for never. Missing for servers from before #334.
LAST_ACTIVE = "last_active"

def recorded_active(meta: dict) -> Optional[float]:
    value = meta.get(LAST_ACTIVE)
    # Up to the year 9999. Not a boolean, and NaN isn't between anything.
    return value if type(value) in (int, float) and 0 <= value < 253402300800 else None

def record_active(path: str, at: float) -> None:
    def change(meta: dict) -> Optional[dict]:
        recorded = recorded_active(meta)
        return {LAST_ACTIVE: at} if recorded is None or at > recorded else None
    try:
        change_instance_meta(path, change)
    except OSError as e:
        print(f"Couldn't save when {os.path.basename(path)} last ran: {e}")

def record_run(path: str, began: Optional[float], ended: float, online: int = 0) -> None:
    """Add to how long a server has run, and to its most players."""
    def change(meta: dict) -> Optional[dict]:
        return {**(uptime.add_run(meta, began, ended) or {}), **(uptime.add_players(meta, online) or {})} or None
    try:
        change_instance_meta(path, change)
    except OSError as e:
        print(f"Couldn't save how long {os.path.basename(path)} has run: {e}")

def record_stop(path: str, at: float, began: Optional[float] = None) -> None:
    record_active(path, at)
    record_run(path, began, at)

def record_missed_runs(path: str, containers: list) -> None:
    """Count the last run of a stopped server's containers, in case Isopod missed the stop."""
    meta = get_instance_meta(path)
    for container in containers:
        state = container.attrs.get("State") or {}
        # Docker says 255 for a container it lost, such as after a power cut. It ended some time before FinishedAt.
        if state.get("ExitCode") == 255:
            continue
        began, ended = _docker_time(state.get("StartedAt")), _docker_time(state.get("FinishedAt"))
        if uptime.add_run(meta, began, ended):
            record_run(path, began, ended)

def record_running_servers() -> None:
    """Count the servers that are running now."""
    client = get_docker_client()
    if not client or not os.path.isdir(SERVERS_DIR):
        return
    # From before Docker looks, so a server that stops meanwhile doesn't get time it didn't run
    now = time.time()
    containers = client.containers.list(filters={"label": "com.docker.compose.project", "status": "running"})
    if not containers:
        return
    with os.scandir(SERVERS_DIR) as entries:
        paths = {project: entry.path for entry in entries for project in instance_compose.project_names(entry.name)
                 if os.path.exists(os.path.join(entry.path, "docker-compose.yml"))}
    for container in containers:
        path = paths.get(container.labels.get("com.docker.compose.project"))
        if path and container.status == "running":
            record_run(path, _container_started_at(container), now, uptime.players_online(container.attrs.get("State") or {}))

def last_active(path: str, containers: list) -> Optional[float]:
    """When a server that's stopped last ran, or None if it never did."""
    record_missed_runs(path, containers)
    # Docker knows about the stops that Isopod missed, as long as the container is there
    finished = max((autopause.parse_started_at((c.attrs.get("State") or {}).get("FinishedAt")) or 0 for c in containers), default=0)
    recorded = recorded_active(get_instance_meta(path))
    if finished > (recorded or 0):
        # A rename removes the container, and what it knows with it
        record_active(path, finished)
        return finished
    if recorded is not None:
        return recorded or None
    # Files that servers write while they run
    times = []
    home = os.path.realpath(path)
    if not home.startswith(os.path.realpath(SERVERS_DIR) + os.sep):
        return None
    data = os.path.join(home, "data")
    for file in [os.path.join(data, "logs", "latest.log"), *glob.glob(os.path.join(glob.escape(data), "worlds", "*", "level.dat"))]:
        with contextlib.suppress(OSError):
            times.append(os.lstat(file).st_mtime)
    return max(times, default=0) or None

_player_change_locks: Dict[str, threading.RLock] = {}
_player_change_locks_guard = threading.Lock()
# Longer than a change that has to wait for a few console commands to time out
PLAYER_CHANGE_WAIT = 60

def one_player_change_at_a_time(handler):
    """Saving players reads the pending live changes, runs console commands and saves what is still
    pending. Two of those at once on one server could lose a change, so the second waits (#320)."""
    @functools.wraps(handler)
    def wrapper(instance_id: str, *args, **kwargs):
        path = get_instance_path(instance_id)
        with _player_change_locks_guard:
            lock = _player_change_locks.setdefault(path, threading.RLock())
        if not lock.acquire(timeout=PLAYER_CHANGE_WAIT):
            raise HTTPException(status_code=409, detail="Another player change on this server is still being applied. Try again in a moment.")
        try:
            return handler(instance_id, *args, **kwargs)
        finally:
            lock.release()
    return wrapper

@app.get("/api/instances", response_model=List[Instance])
def get_instances():
    """The servers the user may see."""
    user = access.current_user()
    found = [inst for inst in list_instances() if user.sees(inst.id)]
    return found if user.is_admin else [inst.model_copy(update={"path": ""}) for inst in found]

def list_instances():
    """List all valid instances in the SERVERS_DIR."""
    if not os.path.exists(SERVERS_DIR):
        print(f"Directory {SERVERS_DIR} not found. Creating it.")
        os.makedirs(SERVERS_DIR, exist_ok=True)

    instances = []
    for entry in os.scandir(SERVERS_DIR):
        if entry.is_dir():
            compose_path = os.path.join(entry.path, "docker-compose.yml")
            has_compose = os.path.exists(compose_path)
            
            if has_compose:
                icon_path = os.path.join(entry.path, "icon.png")
                meta = get_instance_meta(entry.path)
                instances.append(Instance(
                    id=entry.name,
                    name=server_name(entry.path, meta),
                    path=entry.path,
                    has_compose=has_compose,
                    status="Valid",
                    # An imported server's could be anything, and mustn't keep the others from being listed
                    group=group if isinstance(group := meta.get("group"), str) else "No group",
                    icon_url=f"/api/instances/{entry.name}/icon" if os.path.exists(icon_path) else None
                ))

    return instances

def get_instance_memory_setting(instance_path: str) -> Optional[str]:
    """The MEMORY value from an instance's docker-compose.yml, e.g. "2G"."""
    try:
        with open(os.path.join(instance_path, "docker-compose.yml"), "r") as f:
            services = (instance_compose.read_yaml(f) or {}).get("services", {})
        mc_config = services.get("mc") or list(services.values())[0]
        env = mc_config.get("environment", {})
        if isinstance(env, list):
            env = dict(item.split("=", 1) for item in env if "=" in item)
        return env.get("MEMORY")
    except Exception:
        return None

@app.get("/api/resources")
async def get_resource_usage():
    """Live CPU and RAM usage per running instance, plus totals across all instances."""
    usage = await shared_docker_check(read_resource_usage)
    user = access.current_user()
    if user.is_admin:
        return usage
    # The totals and the memory warning are about every server
    return {"instances": {server: used for server, used in usage["instances"].items() if user.sees(server)}}

def read_resource_usage() -> dict:
    client = get_docker_client()
    if not client:
        raise HTTPException(status_code=500, detail="Docker client not initialized")
    instances = list_instances()
    # Shown as the Java heap, which Pumpkin doesn't have
    allocated = {inst.id: None if pumpkin.runs_in(inst.path) else server_memory.parse_memory(get_instance_memory_setting(inst.path))
                 for inst in instances}
    return resource_usage.collect(client, [inst.id for inst in instances], allocated)

@app.get("/api/system/disk")
async def get_disk_space():
    """Free space for servers and backups. Apart from /api/resources, so it works without Docker."""
    return await shared_docker_check(read_disk_space, threads=_disk_threads, slow=DISK_SLOW)

def read_disk_space() -> dict:
    return disk_space.overview(SERVERS_DIR, backups.backup_root())

@app.get("/api/instances/{instance_id}/disk")
async def get_instance_disk_use(instance_id: str):
    """What one server takes up. Asked for the selected server only, because measuring reads its whole folder."""
    return await shared_docker_check(read_instance_disk_use, instance_id, threads=_disk_threads, slow=DISK_SLOW)

def read_instance_disk_use(instance_id: str) -> dict:
    path = get_instance_path(instance_id)
    return {"server": disk_space.folder_size(path, (backups.BACKUPS_DIR_NAME,)), "backups": backups.archives_size(path)}

@app.get("/api/system/memory-check")
def check_server_memory(memory: Optional[str] = None, instance_id: Optional[str] = None):
    if memory is not None and not MEMORY_RE.fullmatch(memory.strip()):
        raise HTTPException(status_code=422, detail="Use a memory size such as 4G or 3072M.")
    # Leaving out a server shows how much memory it has
    if instance_id and "configure" not in (access.current_user().permissions(instance_id) or ()):
        raise HTTPException(status_code=403, detail=auth.NOT_ALLOWED)
    client = get_docker_client()
    if not client:
        raise HTTPException(status_code=503, detail="Docker client not initialized")
    running = resource_usage.running_instances(client, [inst.id for inst in list_instances()])
    return resource_usage.memory_check(running, memory, instance_id)


def docker_host_memory() -> Optional[int]:
    """Memory the Docker daemon's host has, in bytes, or None when Docker can't say."""
    client = get_docker_client()
    if not client:
        return None
    try:
        return client.info().get("MemTotal") or None
    except Exception:
        return None

@app.get("/api/modpacks/memory")
async def suggest_modpack_memory(source: str, project: str, version: str):
    """RAM to suggest for a new server from this modpack version (#284)."""
    host_memory = await asyncio.to_thread(docker_host_memory)
    try:
        async with httpx.AsyncClient(headers=modpacks.HEADERS) as client:
            if source == "modrinth":
                counts = await memory_advice.modrinth_pack(client, url_segment(version, "modpack version"))
            elif source == "curseforge":
                if not cf_api_key():
                    raise HTTPException(status_code=503, detail=CF_KEY_MISSING)
                counts = await memory_advice.curseforge_pack(
                    client, CF_API_BASE, cf_api_headers(),
                    cf_numeric_id(project, "project"), cf_numeric_id(version, "file"))
            elif source == "technic":
                counts = ((await technic.newest(project))[2].mods, None)
            else:
                raise HTTPException(status_code=400, detail="Source must be modrinth, curseforge or technic.")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Couldn't read the modpack to suggest RAM: {e}")
    return memory_advice.suggest(counts[0], counts[1], host_memory)

@app.get("/api/modpacks/server-pack")
async def check_server_pack(project: str, version: str) -> dict:
    """What a new server from this CurseForge modpack version would be installed from (#240)."""
    project_id, file_id = cf_numeric_id(project, "project"), cf_numeric_id(version, "file")
    if not cf_api_key():
        raise HTTPException(status_code=503, detail=CF_KEY_MISSING)
    try:
        async with httpx.AsyncClient() as client:
            found = await server_packs.find(client, CF_API_BASE, cf_api_headers(), project_id, file_id)
    except server_packs.Unusable as e:
        # Only ever one of ours, never an error's own text
        return {"source": "client", "reason": next((r for r in server_packs.REASONS if r == str(e)), server_packs.UNCHECKED), "size": None}
    return {"source": "server", "reason": None, "size": found["file"].get("fileLength")}

@app.get("/api/instances/{instance_id}/modpack-source")
def get_modpack_source(instance_id: str) -> dict:
    """Whether a CurseForge modpack server was installed from the server pack, and if not, why. Nulls for other servers."""
    path = get_instance_path(instance_id)
    env = read_compose_env(path)
    if (env.get("TYPE") or "").strip().upper() != "AUTO_CURSEFORGE":
        return {"source": None, "reason": None}
    if server_packs.kind_of(env):
        return {"source": "server", "reason": None}
    saved = get_instance_meta(path).get(SERVER_PACK_PROBLEM)
    # A reason is about one version of the pack
    is_current = isinstance(saved, dict) and saved.get("version") == str(env.get("CF_FILE_ID") or "")
    return {"source": "client", "reason": saved.get("reason") if is_current else None}

# In the metadata: why the client pack was used, and for which CF_FILE_ID
SERVER_PACK_PROBLEM = "server_pack_problem"

@app.get("/api/instances/{instance_id}/memory")
def suggest_instance_memory(instance_id: str):
    """The server's RAM setting, and RAM to suggest from the mods it has installed (#284)."""
    path = get_instance_path(instance_id)
    mods_dir = get_instance_mods_dir(instance_id, create=False)
    mods = 0
    if os.path.isdir(mods_dir) and not is_plugin_server(read_compose_env(path).get("TYPE")):
        mods = sum(1 for e in os.scandir(mods_dir) if e.is_file() and e.name.lower().endswith(rollback.MOD_TYPES))
    return {**memory_advice.suggest(mods, None, docker_host_memory()),
            "current": get_instance_memory_setting(path)}

@app.get("/api/groups")
def list_groups():
    groups = set(["No group"])
    user = access.current_user()
    for entry in os.scandir(SERVERS_DIR):
        if entry.is_dir() and user.sees(entry.name):
            meta = get_instance_meta(entry.path)
            groups.add(meta.get("group", "No group"))
    return sorted(list(groups))

class SetGroupRequest(BaseModel):
    group: str

class RenameGroupRequest(BaseModel):
    new_name: str

@app.post("/api/instances/{instance_id}/group")
def set_instance_group(instance_id: str, req: SetGroupRequest):
    path = get_instance_path(instance_id)
    save_instance_meta(path, {"group": req.group})
    return {"id": instance_id, "group": req.group}

@app.delete("/api/groups/{group_name}")
def delete_group(group_name: str):
    """Dissolve a group, moving all instances in it to 'No group'."""
    if group_name == "No group":
        raise HTTPException(status_code=400, detail="Cannot delete default group")
    
    count = 0
    if not os.path.exists(SERVERS_DIR):
        return {"message": "Groups cleared", "count": 0}

    for entry in os.scandir(SERVERS_DIR):
        if entry.is_dir():
            if (get_instance_meta(entry.path).get("group") == group_name
                    and save_instance_meta(entry.path, {"group": "No group"}, only_if={"group": group_name})):
                count += 1
    return {"message": f"Group dissolved. {count} instances moved to 'No group'.", "count": count}

@app.post("/api/groups/{group_name}/rename")
def rename_group(group_name: str, req: RenameGroupRequest):
    """Rename a group for all instances in it."""
    if group_name == "No group":
        raise HTTPException(status_code=400, detail="Cannot rename default group")
    
    count = 0
    if not os.path.exists(SERVERS_DIR):
        return {"message": "Groups updated", "count": 0}

    for entry in os.scandir(SERVERS_DIR):
        if entry.is_dir():
            if (get_instance_meta(entry.path).get("group") == group_name
                    and save_instance_meta(entry.path, {"group": req.new_name}, only_if={"group": group_name})):
                count += 1
    return {"message": f"Group renamed. {count} instances updated.", "count": count}

@app.get("/api/instances/{instance_id}/status")
async def get_instance_status(instance_id: str):
    """Pull real running status of the Docker containers for an instance."""
    status = dict(await shared_docker_check(read_instance_status, instance_id))
    # Left out until it's looked up, and None if that failed. This never waits for the lookup.
    public = public_address.known()
    if public:
        status["public_ip"] = public.best
    # What Java players can enter instead of an address with a port
    if hostname := await asyncio.to_thread(hostnames.address, instance_id):
        status["hostname"] = hostname
    # The address Bedrock players join on: the Bedrock Address setting, else the public IP
    if status["bedrock_port"]:
        custom = bedrock_address_setting()
        if custom or public:
            status["bedrock_address"] = custom or public.ipv4
    return status

# The dashboard asks for every server's status and resources every few seconds. The checks have
# their own few threads, so a Docker that stops answering can't use up the ones other requests need (#317).
STATUS_TIMEOUT = 10
_status_threads = ThreadPoolExecutor(max_workers=8, thread_name_prefix="server-status")
_docker_checks: Dict[tuple, Tuple[asyncio.Future, float]] = {}
# Apart from those, so a network disk that hangs doesn't hold up server statuses. A server that takes
# longer than the time limit to measure is still measured, for the next request.
_disk_threads = ThreadPoolExecutor(max_workers=4, thread_name_prefix="disk-space")
DISK_SLOW = "Reading the disk is taking too long."

async def shared_docker_check(func, *args, threads: ThreadPoolExecutor = _status_threads,
                              slow: str = "Docker didn't answer in time while checking server status."):
    """Run a check in a thread. Requests that arrive during the same check share its answer.

    They also share its deadline. Browsers open only 6 connections, so if each new request waited
    the full time on a stuck Docker, they'd leave none for the rest of the dashboard.
    """
    loop = asyncio.get_running_loop()
    key = (func.__name__, *args)
    check, deadline = _docker_checks.get(key, (None, 0))
    if check is None or check.get_loop() is not loop:
        check, deadline = loop.run_in_executor(threads, func, *args), loop.time() + STATUS_TIMEOUT
        _docker_checks[key] = check, deadline

        def forget(done: asyncio.Future):
            if _docker_checks.get(key, (None,))[0] is done:
                del _docker_checks[key]
            # Marks an error as seen when every request gave up waiting
            if not done.cancelled():
                done.exception()
        check.add_done_callback(forget)
    try:
        return await asyncio.wait_for(asyncio.shield(check), max(deadline - loop.time(), 0))
    except TimeoutError as e:
        raise HTTPException(status_code=504, detail=slow) from e

def instance_containers(instance_id: str, every_project: bool = False) -> list:
    """A server's containers, running or not, from the first of its possible projects that has any.

    With every_project, from all of them: a project from before names were lowercased can exist
    next to the current one.
    """
    client = get_docker_client()
    if not client:
        raise HTTPException(status_code=500, detail="Docker client not initialized")

    containers = []
    try:
        for project in instance_compose.project_names(instance_id):
            filters = {"label": f"com.docker.compose.project={project}"}
            containers += client.containers.list(all=True, filters=filters)
            if containers and not every_project:
                break
    except (docker.errors.DockerException, OSError) as e:
        print(f"Couldn't list containers for {instance_id}: {e}")
        raise HTTPException(status_code=503, detail="Couldn't check server status via Docker. Check that Docker is running.") from e
    return containers

# "Done (5.123s)! For help, type "help"". Installers print a plain "Done!" long before that.
# The second one is Pumpkin's
JAVA_READY = re.compile(r"Done \([\d.,]+ ?s\)!|INFO Server is now running\. Connect using port:")

# The last run (console_stream.run_id) in which each server was seen to finish starting
_ready_runs: Dict[str, str] = {}

def _started_earlier(instance_id: str, containers: list) -> bool:
    """Whether a running server finished starting before the part of its log that status reads."""
    for c in containers:
        if c.status != "running":
            continue
        # The images' health check pings the server. It covers runs that began before Isopod did.
        health = ((c.attrs.get("State") or {}).get("Health") or {}).get("Status")
        if health == "healthy" or _ready_runs.get(instance_id) == console_stream.run_id(c):
            return True
    return False

def read_instance_status(instance_id: str) -> dict:
    containers = instance_containers(instance_id)

    is_running = any(c.status == "running" for c in containers)
    
    # Check logs for "Done" heartbeat if running
    is_ready = False
    is_paused = False
    startup_status = "Offline"
    # 0 means no real progress to report; the dashboard shows an indeterminate bar.
    startup_percent = 0
    if is_running:
        startup_status = "Starting..."
        try:
            # Only this run's log: after a crash the same container still has the last run's "Done"
            started = max(((c.attrs.get("State") or {}).get("StartedAt") or "" for c in containers if c.status == "running"))
            since = ["--since", started] if started else []
            log_result = subprocess.run(
                instance_compose.command(get_instance_path(instance_id), "logs", "--tail=200", *since, "mc"),
                cwd=get_instance_path(instance_id),
                capture_output=True, text=True, timeout=5
            )
            stdout = log_result.stdout
            lines = stdout.splitlines()
            for line in reversed(lines):
                if any(x in line for x in ["Stopping server", "Stopping the server", "Closing Server"]):
                    startup_status = "Stopping..."
                    break
                if JAVA_READY.search(line) or bedrock.READY_MARKER in line:
                    is_ready = True
                    startup_status = "Online"
                    startup_percent = 100
                    break
            # Once it's ready or stopping, a chat message about downloading something means nothing
            progress = [] if startup_percent or startup_status == "Stopping..." else lines
            for line in reversed(progress):
                # Parse logs for startup state
                m = re.search(r"Preparing spawn area:\s*(\d+)%", line)
                if m:
                    pct = int(m.group(1))
                    startup_status = f"Preparing spawn area ({pct}%)"
                    startup_percent = int(45 + pct * 0.5)
                    break
                if "Building Spigot" in line:
                    startup_status = "Building Spigot (takes a few minutes)..."
                    startup_percent = 10
                    break
                if "Preparing level" in line or "Preparing start region" in line:
                    startup_status = "Preparing level..."
                    startup_percent = 40
                    break
                if "Loading mods" in line or ("Loaded " in line and " mods" in line) or "Applying patches" in line or "Patching" in line:
                    startup_status = "Loading mods..."
                    startup_percent = 30
                    break
                if "Loading properties" in line or "Default game type:" in line:
                    startup_status = "Loading properties..."
                    startup_percent = 20
                    break
                if "Starting minecraft server version" in line or "Starting Minecraft server" in line or "Loading libraries" in line:
                    startup_status = "Starting Minecraft server..."
                    startup_percent = 15
                    break
                if any(x in line.lower() for x in ["downloading", "installing", "resolving"]):
                    startup_status = "Downloading server files..."
                    startup_percent = 10
                    break
        except: pass
        if not is_ready and startup_status != "Stopping..." and _started_earlier(instance_id, containers):
            is_ready = True
            startup_status = "Online"
            startup_percent = 100
        if is_ready:
            _ready_runs.update({instance_id: console_stream.run_id(c) for c in containers if c.status == "running"})
            started = [autopause.parse_started_at(c.attrs.get("State", {}).get("StartedAt")) for c in containers if c.status == "running"]
            is_paused = autopause.is_sleeping(get_instance_path(instance_id), max((t for t in started if t), default=None))
            if is_paused:
                startup_status = "Sleeping"
    else:
        is_restarting = any(c.status == "restarting" for c in containers)
        if is_restarting:
            startup_status = "Restarting..."
        else:
            startup_status = "Offline"

    # Get metadata like version and last active
    version = "Unknown"
    port = 25565
    bedrock_port = None
    server_type = "VANILLA"
    modpack_loader = None
    last_online = None
    modpack_update = None
    ran = {"session_seconds": None, "total_seconds": 0, "peak_players": 0}
    try:
        path = get_instance_path(instance_id)
        # Try to pull version from docker-compose.yml
        compose_path = os.path.join(path, "docker-compose.yml")
        if os.path.exists(compose_path):
           with open(compose_path, 'r') as f:
               cdata = instance_compose.read_yaml(f)
               services = cdata.get("services", {})
               # Support both top-level services or nested keys
               mc_config = services.get("mc") or list(services.values())[0]
               env = mc_config.get("environment", {})
               if isinstance(env, list):
                   env_dict = {}
                   for item in env:
                       if "=" in item:
                           k, v = item.split("=", 1)
                           env_dict[k] = v
                   env = env_dict
               version = env.get("VERSION", "Unknown") if isinstance(env, dict) else "Unknown"
               server_type = (env.get("TYPE") or "VANILLA").upper() if isinstance(env, dict) else "VANILLA"
               if server_type == "MODRINTH" or (isinstance(env, dict) and technic.is_pack(env)):
                   modpack_loader = env.get("ISOPOD_MODPACK_LOADER") or None
               
               # Extract port
               ports = mc_config.get("ports", [])
               if ports:
                   p_str = str(ports[0]).split(":")[0]
                   port = int(p_str)
               bedrock_port = bedrock.bedrock_port(mc_config)
               if isinstance(env, dict):
                   modpack_update = modpacks.cached_update(os.path.join(path, "data"), env.get("MODRINTH_MODPACK"), env.get("MODRINTH_VERSION") or None)

        last_online = time.time() if is_running else last_active(path, containers)
        now = time.time()
        began = max((_container_started_at(c) for c in containers if c.status == "running"), default=0)
        meta = get_instance_meta(path)
        ran = {"session_seconds": max(0, int(now - began)) if began else None,
               "total_seconds": uptime.total(meta, began, now), "peak_players": uptime.peak(meta)}
    except Exception as e:
        print(f"Error parsing compose for status: {e}")

    container_info = []
    for c in containers:
        container_info.append({
            "id": c.short_id,
            "name": c.name,
            "state": c.status,
            "image": c.image.tags[0] if c.image.tags else c.image.id,    
        })

    pending_snapshot = None
    crash = None
    backup_failure = None
    mods_changed = False
    try:
        instance_path = get_instance_path(instance_id)
        started_at = max((_container_started_at(c) for c in containers if c.status == "running"), default=0)
        mods_changed = 0 < started_at < (get_instance_meta(instance_path).get("mods_changed_at") or 0)
        pending_snapshot = current_pending_snapshot(instance_path, containers, is_ready)
        crash = current_crash_state(instance_path, containers, is_running)
        if crash and crash["state"] in ("crashed", "restarting", "halted") \
                and (by_hand := manual_downloads.needed(instance_path, crash.get("time"))):
            crash["manual_downloads"] = sum(not mod["added"] for mod in by_hand)
        backup_failure = backups.current_failure(get_instance_meta(instance_path))
    except HTTPException:
        pass
    if crash and crash["state"] == "crashed":
        startup_status = "Out of memory" if crash.get("oom_killed") else \
            "Failed to start" if crash.get("failed_start") and not crash.get("exit_code") else f"Crashed (Code: {crash.get('exit_code')})"
    elif crash and crash["state"] == "halted":
        startup_status = "Crash loop stopped"
    elif crash and crash["state"] == "restarting":
        startup_status = "Restarting after crash..."

    try:
        operation = server_operations.current(get_instance_path(instance_id))
        restarting = server_operations.is_restarting(get_instance_path(instance_id))
    except HTTPException:
        operation = None
        restarting = False
    if operation and operation.kind == "start" and not is_running:
        # No container yet, for as long as the image takes to download
        is_running = True
        crash = None
        startup_status = operation.detail or "Starting..."
        startup_percent = 0
    elif operation and operation.kind in ("stop", "kill") and is_running:
        is_ready = is_paused = mods_changed = False
        startup_status = "Stopping..."
        startup_percent = 0
    if restarting:
        mods_changed = False
        # The new container shows its own progress. Until there is one, a download may have more to say.
        if not is_running or (operation and startup_status in ("Starting...", "Stopping...")):
            is_running = True
            is_ready = is_paused = False
            crash = None
            startup_status = "Restarting..."
            startup_percent = 0

    return {
        "instance_id": instance_id,
        "is_running": is_running,
        "is_ready": is_ready,
        # Paused by auto-pause; the first player to connect wakes it
        "is_paused": is_paused,
        "pending_snapshot": pending_snapshot,
        "crash": crash,
        # Mods were changed since it started, so it runs without those changes
        "mods_changed": mods_changed,
        # The last scheduled backup's time and error if it failed; drives the Backup Failed badge
        "backup_failure": backup_failure,
        "version": version,
        "type": server_type,
        # What a Modrinth modpack runs on, if known
        "modpack_loader": modpack_loader,
        "port": port,
        # UDP port Bedrock players join on (the game port itself on a Bedrock server); None without cross-play
        "bedrock_port": bedrock_port,
        # When it last ran: now if it's running, None if it never did
        "last_online": last_online,
        # How long it has been running, None if it isn't, and how long in all; the most players seen at once
        "uptime": ran,
        "containers": container_info,
        "startup_status": startup_status,
        "startup_percent": startup_percent,
        # A newer modpack version from the update cache, or None; drives the Update Available badge
        "modpack_update": modpack_update,
    }

# With these the version comes from a pack or an unknown jar, or something else picks the Java
_OWN_JAVA_TYPES = {"MODRINTH", "AUTO_CURSEFORGE", "CURSEFORGE", "FTBA", "CUSTOM", "SPIGOT", "BUKKIT", pumpkin.TYPE}
# Not weekly snapshots such as 25w46a
NUMBERED_VERSION = re.compile(r"[0-9]{1,4}\.[0-9]")


def picks_java(env: dict) -> bool:
    """Whether a server's VERSION alone says which Java it needs."""
    return not bedrock.is_bedrock(env.get("TYPE")) and (env.get("TYPE") or "VANILLA").strip().upper() not in _OWN_JAVA_TYPES


def java_image_for(image: str, version: Optional[str]) -> str:
    """The image for a Minecraft version, or image itself if its Java fits. "latest" and weekly snapshots get the newest Java."""
    if NUMBERED_VERSION.match(version or ""):
        return image_for_mc_version(image, str(version))
    return image if server_hardening.java_variant(image) in ("", None) else server_hardening.java_image("latest")


def repair_java(config: dict, meta: dict) -> bool:
    """Give a server whose last start failed the Java for its Minecraft version, if it has the image that every new
    server got before #426. One that starts keeps what it has."""
    service = ((config or {}).get("services") or {}).get("mc")
    if not isinstance(service, dict) or not (meta.get("last_crash") or {}).get("failed_start"):
        return False
    image, env = service.get("image"), env_as_dict(service.get("environment"))
    if not isinstance(image, str) or not server_hardening.is_java_image(image) or server_hardening.java_variant(image) != "" or not picks_java(env):
        return False
    service["image"] = java_image_for(image, env.get("VERSION"))
    return service["image"] != image


def default_java_image(env: dict) -> str:
    """The image a server with this environment gets when it has none, unless it's a Bedrock server."""
    version = env.get("VERSION", "")
    if pumpkin.is_pumpkin(env.get("TYPE")):
        return server_hardening.pumpkin_image(version) or server_hardening.pumpkin_image("latest")
    if spigot.is_spigot(env.get("TYPE")) and spigot.java_tag(version):
        return server_hardening.java_image(spigot.java_tag(version))
    if version and version.lower() != "latest":
        # The same tag a new server for this version gets
        return server_hardening.java_image(get_java_tag_for_mc_version(version) or "java21")
    return server_hardening.java_image("latest")


def repair_compose_service(instance_path: str) -> List[str]:
    """Restore the keys a server can't run without, if its docker-compose.yml lost them.

    Older versions could save a half-read compose file, dropping the image and whatever
    sorted after it (#255). Compose then refuses every command, including stop.
    Returns the keys that were put back.
    """
    compose_path = os.path.join(instance_path, "docker-compose.yml")
    try:
        with open(compose_path, "r") as f:
            stored = yaml.safe_load(f) or {}
            config = instance_compose.environment_values(stored, encode=False)
    except (OSError, yaml.YAMLError):
        return []
    services = config.get("services") if isinstance(config, dict) else None
    service = services.get("mc") if isinstance(services, dict) else None
    # The image sorts first of the keys a torn save drops, so a file that still has one is
    # whole, and anything else it lacks was left out on purpose.
    if not isinstance(service, dict) or service.get("build") or str(service.get("image") or "").strip():
        if instance_compose.environment_values(config, encode=True) != stored:
            instance_compose.write_yaml(compose_path, config)
        return []

    env = env_as_dict(service.get("environment"))
    is_bedrock_server = bedrock.is_bedrock(env.get("TYPE"))
    image = server_hardening.pin_image(bedrock.BEDROCK_IMAGE, True) if is_bedrock_server else default_java_image(env)
    defaults = {
        "image": image,
        "container_name": f"isopod_{os.path.basename(instance_path)}",
        "volumes": ["./data:/data"],
        "restart": "unless-stopped",
    }
    if is_bedrock_server:
        defaults.update({"stdin_open": True, "tty": True})

    restored = []
    for key, value in defaults.items():
        if not service.get(key) or (key == "image" and not str(service[key]).strip()):
            service[key] = value
            restored.append(key)
    if not service.get("ports"):
        port = game_ports(is_bedrock_server)["port"]
        if port is not None:
            target = f"{bedrock.BEDROCK_CONTAINER_PORT}/udp" if is_bedrock_server else "25565"
            service["ports"] = bedrock.with_signaling_ports([f"{port}:{target}"])
            restored.append("ports")
    if restored:
        instance_compose.write_yaml(compose_path, config)
        print(f"Repaired docker-compose.yml for {os.path.basename(instance_path)}: restored {', '.join(restored)}")
    return restored


def set_downloads_folder(config: dict, path: str) -> bool:
    """Let the installer of a CurseForge pack use the mods someone downloaded by hand (#421)."""
    service = ((config or {}).get("services") or {}).get("mc")
    if not isinstance(service, dict):
        return False
    raw_env = service.get("environment")
    env = env_as_dict(raw_env)
    if not manual_downloads.set_folder(env, path):
        return False
    service["environment"] = env if isinstance(raw_env, dict) else [f"{k}={v}" for k, v in env.items()]
    return True


def repair_install_settings(config: dict) -> List[str]:
    """Fix the environment settings older versions gave a server that stop it installing or starting.

    Changes config in place, keeping the environment's list or mapping form. Returns the keys it changed.
    """
    service = ((config or {}).get("services") or {}).get("mc")
    if not isinstance(service, dict):
        return []
    raw_env = service.get("environment")
    env = env_as_dict(raw_env)
    image = service.get("image")
    variant = server_hardening.java_variant(image) if isinstance(image, str) else None
    changed = []
    # 1.16 servers made before #284 got Java 8, which crashes older Forge 1.16.5 builds
    if (isinstance(image, str) and server_hardening.JAVA_REPO in image and variant == "java8"
            and str(env.get("VERSION", "")).startswith("1.16")):
        image = service["image"] = server_hardening.java_image("java11")
        variant = "java11"
        changed.append("image")
    changed += curseforge_installs.repair_env(env, variant)
    # A Java server out of heap could hang instead of exiting (#284)
    is_java = isinstance(image, str) and server_hardening.JAVA_REPO in image
    if is_java and crashes.exit_on_oom(env):
        changed.append("JVM_XX_OPTS")
    if changed:
        if isinstance(raw_env, dict):
            service["environment"] = env
        else:
            service["environment"] = [f"{k}={v}" for k, v in env.items()]
    return changed


def validate_start_compose(config, path: str) -> None:
    services = config.get("services") if isinstance(config, dict) else None
    if (not isinstance(services, dict) or set(services) != {"mc"}
            or set(config) - {"services", "version"} or not isinstance(services["mc"], dict)):
        raise HTTPException(status_code=400, detail="Expected a Compose file with only the mc service.")
    service = services["mc"]
    env = service.get("environment") or {}
    if not isinstance(env, (dict, list)):
        raise HTTPException(status_code=400, detail="Invalid Compose environment.")
    server_type = env_as_dict(env).get("TYPE")
    if not exported_compose.allowed_image(service.get("image"), server_type):
        raise HTTPException(status_code=400, detail="The Compose image must be the supported image for this server type.")
    if service.get("volumes") != ["./data:/data"] or os.path.islink(os.path.join(path, "data")):
        raise HTTPException(status_code=400, detail="The server's only volume must be ./data:/data using its own data directory.")
    # Reject directives such as build or extends that could replace the checked
    # image or introduce other mounts when Compose loads the service.
    supported = {"image", "container_name", "ports", "environment", "volumes", "restart",
                 "dns", "stdin_open", "tty", "user", "cap_drop", "cap_add", "security_opt",
                 "pids_limit", "read_only", "tmpfs", "mem_limit", "memswap_limit", "logging", "stop_grace_period"}
    if pumpkin.is_pumpkin(server_type) and service.get("working_dir") == "/data":
        supported.add("working_dir")
    if set(service) - supported:
        raise HTTPException(status_code=400, detail="The server's Compose file contains unsupported service settings.")
    # Another driver could send the log to any address, or let it grow until the disk is full
    if "logging" in service and service["logging"] != server_hardening.log_limit():
        raise HTTPException(status_code=400, detail="The server's Compose file has its own logging settings, which Isopod "
                            "doesn't support. Remove the logging section from docker-compose.yml and start the server again.")


@app.post("/api/instances/{instance_id}/start")
async def start_instance(instance_id: str):
    # Also in the moment between a restart's stop and its start
    if server_operations.is_restarting(get_instance_path(instance_id)):
        raise HTTPException(status_code=409, detail="This server is already restarting.")
    return await start_server(instance_id)

async def start_server(instance_id: str, expected_stops: Optional[int] = None, polite: bool = False):
    path = get_instance_path(instance_id)
    with server_operations.operation(path, "start", expected_stops=expected_stops, polite=polite) as operation:
        return await server_operations.interruptible(operation, _start_instance(instance_id, path, operation))

def hand_over_mods(path: str, config: dict) -> None:
    """Let the server image replace the Modrinth mods Isopod downloaded when it gets a newer version (#392)."""
    try:
        # The settings this start uses: others can be saved meanwhile
        env = rollback.compose_env(yaml.safe_dump(config))
        enabled = [rollback.modrinth_entry_id(x).lower() for x in (env.get("MODRINTH_PROJECTS") or "").split(",") if x.strip()]
        records = modrinth_installed_files(path)
        if records:
            mods_dir = os.path.join(path, "data", "plugins" if is_plugin_server(env.get("TYPE")) else "mods")
            check_mods_dir(path, mods_dir)
            replaced = image_mods.hand_over(os.path.join(path, "data"), mods_dir, records, enabled,
                                            lambda file: parse_mod_jar_metadata(file).get("id"))
            if replaced:
                record_files(path, replaced, "modrinth_files")
    except Exception as e:
        # Worst case two versions of a mod are there, which is no reason not to start
        print(f"Couldn't hand the mods of {os.path.basename(path)} to the server image: {e}")

def _compose_up(path: str, config: dict, operation: server_operations.Operation) -> subprocess.CompletedProcess:
    operation.raise_if_cancelled()
    hand_over_mods(path, config)
    # The server runs as its own user and can't chown /data itself (#237)
    server_hardening.prepare_data_dir(os.path.join(path, "data"))
    timeout = server_operations.START_TIMEOUT
    if not _images_present(config):
        operation.detail = "Downloading server image..."
        timeout = server_operations.START_WITH_DOWNLOAD_TIMEOUT
    return server_operations.run(
        instance_compose.command(path, "up", "-d", from_stdin=True),
        # config holds settings as typed; Compose gets them escaped, as on disk (#289)
        input=yaml.safe_dump(instance_compose.environment_values(config, encode=True)),
        cwd=path, timeout=timeout, op=operation, doing="starting the server")

def _images_present(config: dict) -> bool:
    """Whether Docker has every image the server needs. False when it can't say."""
    client = get_docker_client()
    if not client:
        return False
    try:
        for service in config["services"].values():
            client.images.get(service["image"])
        return True
    except Exception:
        return False

def _back_up_before_start(path: str, operation: server_operations.Operation) -> Optional[str]:
    """Makes the backup a server may have asked for at each start (#218). If that fails the server
    starts anyway; what went wrong is returned, and shown until a backup works."""
    meta = get_instance_meta(path)
    settings = backups.get_settings(meta)
    if not settings["on_start"]:
        return None
    operation.detail = "Backing up the world..."
    try:
        backup = backups.back_up_before_start(path, settings["keep"], is_instance_stopped, operation.cancel_event)
        if backup:
            print(f"Backup created before starting {os.path.basename(path)}: {backup['name']}")
            with contextlib.suppress(OSError):
                change_instance_meta(path, backups.settle_failure)
        return None
    except backups.CopyCancelled:
        operation.raise_if_cancelled()
        raise
    except Exception as e:
        error = backups.error_text(e)
        print(f"Backup before starting {os.path.basename(path)} failed: {error}")
        try_save_instance_meta(path, {backups.START_STATUS_KEY: {"time": time.time(), "result": "failed", "error": error}})
        return f"The server started without a backup, because making one failed: {error}"
    finally:
        operation.detail = None

async def _install_server_pack(path: str, operation: server_operations.Operation) -> None:
    """Unpack the server pack of a CurseForge modpack server that doesn't have that version's files yet (#240).
    If that isn't possible, the server gets the client pack."""
    data_dir = os.path.join(path, "data")
    await server_operations.in_thread(server_packs.clear_leftovers, path)
    env = read_compose_env(path)
    if not await server_operations.in_thread(server_packs.is_due, env, data_dir):
        return
    if not cf_api_key():
        raise HTTPException(status_code=503, detail=CF_KEY_MISSING)
    version = str(env.get("CF_FILE_ID") or "")
    kind = server_packs.kind_of(env)

    def raise_if_changed() -> None:
        now = read_compose_env(path)
        if any(now.get(key) != env.get(key) for key in ("TYPE", "CF_SLUG", "CF_FILE_ID", server_packs.FLAG)):
            raise HTTPException(status_code=409, detail="The server's modpack was changed while it was starting. Start it again.")
    found: Optional[dict] = None
    problem = None
    operation.detail = "Finding server pack..."
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            try:
                project = await server_packs.project_id(client, CF_API_BASE, cf_api_headers(), str(env.get("CF_SLUG") or ""))
                found = await server_packs.find(client, CF_API_BASE, cf_api_headers(), project, cf_numeric_id(version, "file"))
                if found["kind"] == server_packs.FILES:
                    if kind == server_packs.LIST:
                        # The image would delete the mods it installed before, and ours with the same names
                        raise server_packs.Unusable(server_packs.OTHER_KIND)
                    await _unpack_server_pack(client, found["file"], path, str(found["client_id"]), operation, raise_if_changed)
            except server_packs.Unavailable as e:
                raise HTTPException(status_code=502, detail=curseforge_key.BLOCKED if str(e) == curseforge_key.BLOCKED else
                                    "CurseForge didn't answer, or refused the API key, so the modpack can't be "
                                    "installed. Try again later, or check the key in Settings → CurseForge.") from e
            except server_packs.Unusable as e:
                found, problem = None, str(e)
    except disk_space.NotEnoughSpace as e:
        raise HTTPException(status_code=507, detail=str(e)) from e
    finally:
        operation.detail = None
    operation.raise_if_cancelled()
    raise_if_changed()
    if kind == server_packs.FILES and not (found and found["kind"] == server_packs.FILES):
        await server_operations.in_thread(server_packs.remove, data_dir)
        # A save may have come in meanwhile. From here on, none can.
        raise_if_changed()
    if problem:
        print(f"Using the client pack for {os.path.basename(path)}: {problem}")
        save_instance_meta(path, {SERVER_PACK_PROBLEM: {"version": version, "reason": problem}})
    set_compose_env(path, server_packs.settings(found, read_compose_env(path)))

async def _unpack_server_pack(client: httpx.AsyncClient, file: dict, path: str, version: str, operation: server_operations.Operation,
                              raise_if_changed: Callable[[], None], unpack_files: Optional[Callable[..., List[str]]] = None,
                              add_files: Optional[Callable[[str, List[str]], Awaitable[None]]] = None, done: bool = True) -> None:
    """add_files can put more into the folder of unpacked files, and their names into the list. For `done`, see server_packs.place()."""
    size = int(file.get("fileLength") or 0)

    def on_progress(total: int) -> None:
        operation.raise_if_cancelled()
        # Short, for the side panel
        operation.detail = f"Server pack: {min(100, total * 100 // size)}%" if size else "Server pack..."

    def unpack(archive: str, folder: str) -> List[str]:
        operation.detail = "Unpacking server pack..."
        os.mkdir(folder)
        return (unpack_files or server_packs.unpack)(archive, folder, operation.raise_if_cancelled)

    def place(folder: str, files: List[str]) -> None:
        raise_if_changed()
        reason[0] = server_packs.NOT_INSTALLED
        server_packs.place(folder, files, os.path.join(path, "data"), version, operation.raise_if_cancelled, done)

    reason = [server_packs.UNREADABLE]
    work = await server_operations.in_thread(server_packs.work_folder, path)
    try:
        archive = await server_packs.download(client, file, work.name, on_progress)
        try:
            folder = os.path.join(work.name, "files")
            files = await server_operations.run_start(operation, unpack, archive, folder)
            if add_files:
                await add_files(folder, files)
            await server_operations.run_start(operation, place, folder, files)
        except (HTTPException, disk_space.NotEnoughSpace, technic.TechnicError):
            raise
        except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, zlib.error, EOFError, httpx.HTTPError) as e:
            print(f"Couldn't install server pack {file.get('id')} for {os.path.basename(path)}: {e!r}")
            raise server_packs.Unusable(reason[0]) from e
    finally:
        await server_operations.in_thread(work.cleanup)

async def _install_technic_pack(path: str, operation: server_operations.Operation) -> None:
    """Unpack the server pack of a Technic modpack server that doesn't have that version's files yet (#44)."""
    data_dir = os.path.join(path, "data")
    env = read_compose_env(path)
    if not technic.is_pack(env) or not await server_operations.in_thread(server_packs.is_missing, technic.key_of(env), data_dir):
        return
    slug, version = env[technic.PACK], env.get(technic.VERSION) or ""

    def raise_if_changed() -> None:
        now = read_compose_env(path)
        if any(now.get(key) != env.get(key) for key in ("TYPE", technic.PACK, technic.VERSION)):
            raise HTTPException(status_code=409, detail="The server's modpack was changed while it was starting. Start it again.")
    operation.detail = "Finding server pack..."
    before = get_instance_meta(path).get(technic.SOURCE)
    before = before if isinstance(before, dict) else {}
    try:
        # The address its version was at, or what Technic has now if that's the version it's set to
        source = before
        if (source.get("slug"), source.get("version")) != (slug, version) or not source.get("url"):
            async with httpx.AsyncClient(timeout=20.0) as client:
                source = technic.source_of(slug, await technic.pack(client, slug))
            if source["version"] != version:
                raise HTTPException(status_code=409, detail=f"Technic only has version {source['version']} of this modpack, not {version}. To install that one, set "
                                                            f"{technic.VERSION} to {source['version']} in Edit → Configuration.")
        minecraft = str(source.get("minecraft") or "")
        found = await technic.look(str(source["url"]), minecraft, again=True)

        def unpack(archive: str, folder: str, check: Callable[[], None]) -> List[str]:
            nonlocal found
            found, files = technic.unpack(archive, folder, check, minecraft)
            return files
        async with httpx.AsyncClient(timeout=30.0, headers=technic.HEADERS, transport=public_http.AsyncPublicTransport()) as client:
            await _unpack_server_pack(client, {"id": f"{slug} {version}", "downloadUrl": source["url"], "fileLength": found.size,
                                               "published": PublishedFile("Technic", found.size, {})}, path, technic.key_of(env),
                                      operation, raise_if_changed, unpack,
                                      lambda folder, files: technic.add_libraries(folder, found.mc_version, files, operation.raise_if_cancelled), done=False)
    except technic.TechnicError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    except server_packs.Unusable as e:
        # Its texts are about falling back to CurseForge's client pack, and there's none here
        raise HTTPException(status_code=502, detail="The modpack's server pack couldn't be downloaded or unpacked. Try to start the server again.") from e
    except disk_space.NotEnoughSpace as e:
        raise HTTPException(status_code=507, detail=str(e)) from e
    finally:
        operation.detail = None
    operation.raise_if_cancelled()
    raise_if_changed()
    # Another version can have another jar, Minecraft version and Java options. Until the end of this, the version counts as not installed.
    values = technic.settings(slug, version, found)
    now = read_compose_env(path)
    options = technic.java_options(now.get("JVM_OPTS") or "", before.get("java_options") or [], found.java_options)
    image = None
    if found.mc_version != now.get("VERSION"):
        image = image_for_mc_version(compose_image(path) or server_hardening.JAVA_REPO, found.mc_version)
        if not curseforge_installs.is_java8(server_hardening.java_variant(image)) and curseforge_installs.ADD_OPENS not in options:
            options = f"{curseforge_installs.ADD_OPENS} {options}".strip()
    set_compose_env(path, {**values, "JVM_OPTS": options or None}, image)
    save_instance_meta(path, {technic.SOURCE: {**source, "java_options": list(found.java_options)}})
    server_packs.mark_done(data_dir, technic.key_of(env))

async def _start_instance(instance_id: str, path: str, operation: server_operations.Operation):
    compose_path = os.path.join(path, "docker-compose.yml")
    # Everything that waits comes before the Compose file is read. From there to the last repair
    # no other async handler can run, so a config save that arrives meanwhile is never overwritten.
    advertise_address = await bedrock_advertise_address()
    await server_operations.in_thread(curseforge_installs.clear_broken_cache, os.path.join(path, "data"))
    backup_problem = await server_operations.run_start(operation, _back_up_before_start, path, operation)
    await _install_server_pack(path, operation)
    await _install_technic_pack(path, operation)
    repair_compose_service(path)

    try:
        with open(compose_path) as f:
            config = instance_compose.read_yaml(f)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise HTTPException(status_code=400, detail="Cannot read the server's Compose file.") from exc
    validate_start_compose(config, path)
    # Servers made before #237 pick up the hardening and their own RCON password here
    if server_hardening.apply_to_compose(config):
        instance_compose.write_yaml(compose_path, config)
    if repair_java(config, get_instance_meta(path)):
        instance_compose.write_yaml(compose_path, config)
    # Older servers' CurseForge excludes and Java 8 options stopped them installing or starting (#182)
    if repair_install_settings(config):
        instance_compose.write_yaml(compose_path, config)
    if set_downloads_folder(config, path):
        instance_compose.write_yaml(compose_path, config)
    # Bedrock servers and cross-play move to NetherNet and learn the address players use (#176)
    mc_service = (config.get("services") or {}).get("mc")
    if isinstance(mc_service, dict) and (bedrock.apply_transport(mc_service, advertise_address)
                                         | bedrock.repair_allow_list(mc_service)):
        instance_compose.write_yaml(compose_path, config)
    
    services = config.get("services", {})
    if not services:
        raise HTTPException(status_code=400, detail="No services found in compose file")
    # Saving other ports while it starts doesn't free the ones this start is about to use
    operation.ports = {port for service in services.values() for mapping in service.get("ports") or []
                       if (port := bedrock.host_port(mapping)) is not None}
        
    first_service = list(services.keys())[0]
    raw_env = services[first_service].get("environment", {})
    
    # Standardize to dict for easier manipulation
    if isinstance(raw_env, list):
        env = {}
        for item in raw_env:
            if '=' in item:
                k, v = item.split('=', 1)
                env[k] = v
    else:
        env = dict(raw_env)
        
    # Servers from before the EULA checkbox never stored the key; they count as accepted.
    # One that says anything else was set by the user, so it's left alone.
    changed = False
    if "EULA" not in env:
        env["EULA"] = "TRUE"
        changed = True
    
    if changed:
        # Save back in the format it was
        if isinstance(raw_env, list):
            services[first_service]["environment"] = [f"{k}={v}" for k, v in env.items()]
        else:
            services[first_service]["environment"] = env
            
        instance_compose.write_yaml(compose_path, config)

    is_pumpkin_server = pumpkin.is_pumpkin(env.get("TYPE"))
    if is_pumpkin_server:
        problem = pumpkin.unsupported(env.get("VERSION"))
        if problem:
            raise HTTPException(status_code=400, detail=problem)
        try:
            pumpkin.write_config(os.path.join(path, "data"), env)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    # Bedrock servers have no Java resource packs, whatever an earlier version saved (#140)
    m_ids_str = "" if is_pumpkin_server or bedrock.is_bedrock(env.get("TYPE")) else env.get("RESOURCE_PACKS_MODRINTH", "")
    pack_problems: List[str] = []
    
    if m_ids_str:
        cache_dir = os.path.join(SERVERS_DIR, ".cache", "resource_packs")
        os.makedirs(cache_dir, exist_ok=True)
        cache_key = os.path.basename(path)
        hash_file = os.path.join(cache_dir, f"{cache_key}_key.txt")
        
        # Check cache
        last_key = ""
        if os.path.exists(hash_file):
            with open(hash_file, "r") as f: last_key = f.read().strip()

        set_version = env.get("VERSION")
        mc_version = await real_mc_version(set_version or "latest", instance_mod_loader(env))
        pack_list_key = f"{m_ids_str}|{mc_version}"
        if not mc_version and str(set_version or "latest").strip().lower() == "latest" and last_key.rpartition("|")[0] == m_ids_str:
            # The newest release couldn't be looked up; the bundle from before is still the best one
            pack_list_key = last_key
            
        if pack_list_key != last_key:
            print(f"--- Bundling Needed for {instance_id} ---")
            # IDs become URL path segments and cache file names, so skip anything else
            m_ids = [i.strip() for i in m_ids_str.split(",") if URL_SEGMENT_RE.fullmatch(i.strip())]
            
            try:
                async with httpx.AsyncClient(timeout=content_limits.DEFAULT_DOWNLOAD_DEADLINE, follow_redirects=True) as client:
                    # A folder of its own: another server can be downloading the same pack for another version
                    with tempfile.TemporaryDirectory(dir=cache_dir) as staging:
                        downloaded_zips = []
                        for mid in m_ids:
                            z_path = os.path.join(staging, f"{mid}.zip")
                            try:
                                await rp.download_pack(client, mid, mc_version, z_path)
                                downloaded_zips.append(z_path)
                            except rp.PackError as e:
                                pack_problems.append(f"{mid}: {e}")

                        # Without one of them, players keep the bundle from before until a start where all of them work
                        if downloaded_zips and not pack_problems:
                            bundle_path = os.path.join(cache_dir, f"bundle_{cache_key}.zip")
                            rp_budget = content_limits.ArchiveBudget(
                                max_members=content_limits.RESOURCE_PACK_MAX_MEMBERS,
                                max_member_bytes=content_limits.RESOURCE_PACK_MAX_MEMBER_BYTES,
                                max_total_bytes=content_limits.RESOURCE_PACK_MAX_EXPANDED_BYTES,
                                deadline_seconds=content_limits.DEFAULT_EXTRACT_DEADLINE,
                                label="Resource pack bundle",
                            )
                            await content_limits.run_bounded(
                                lambda: rp.merge_resource_packs(downloaded_zips, bundle_path, budget=rp_budget),
                                timeout=content_limits.DEFAULT_EXTRACT_DEADLINE,
                                budget=rp_budget,
                                pool="extract",
                            )
                            public_url, sha1 = await rp.upload_to_mcpacks(bundle_path)
                            if public_url and sha1:
                                env["RESOURCE_PACK"] = public_url
                                env["RESOURCE_PACK_SHA1"] = sha1
                                env["RESOURCE_PACK_ID"] = "" # Clear legacy
                                config['services'][first_service]['environment'] = env
                                # Save back to compose so it persists, unless other packs were saved meanwhile
                                saved = read_compose_env(path)
                                if (saved.get("RESOURCE_PACKS_MODRINTH", ""), str(saved.get("VERSION"))) == (m_ids_str, str(set_version)):
                                    set_compose_env(path, {k: env[k] for k in ("RESOURCE_PACK", "RESOURCE_PACK_SHA1", "RESOURCE_PACK_ID")})
                                    # Update cache key
                                    with open(hash_file, "w") as f: f.write(pack_list_key)
                            else:
                                pack_problems.append("mcpacks.dev didn't take the upload that makes them available to players.")
            except content_limits.ContentLimitError as e:
                raise HTTPException(status_code=e.status_code, detail=f"Resource pack bundling failed: {e}")
            except Exception as e:
                print(f"Bundling failed during start: {e}")
                pack_problems.append(str(e) or type(e).__name__)

    # Sync whitelist/allowlist and operator files from users.json before starting so removed
    # operators stay removed even if a running server failed live deop and rewrote disk files on stop (#224).
    pending_users = get_instance_meta(path).get(user_sync.META_KEY)
    reconcile_user_files_for_start(instance_id, path, env)

    # Starting by hand acknowledges any crash and re-arms the watchdog
    save_instance_meta(path, {"last_crash": None, "crash_loop_halted": None})

    result = await server_operations.run_start(operation, _compose_up, path, config, operation)
    if result.returncode != 0:
        raw_lines = [l.strip() for l in result.stderr.splitlines() if l.strip()]
        err_lines = [l for l in raw_lines if not any(k in l for k in ["Downloading", "Extracting", "Waiting", "Pulling fs layer", "Verifying Checksum", "Download complete", "Pull complete"])]
        clean_err = "\n".join(err_lines).strip() or "\n".join(raw_lines[-5:]).strip() or "Unknown error"
        raise HTTPException(status_code=400, detail=f"Docker Compose failed: {clean_err}")
    record_active(path, time.time())
    # The fresh container boots from the reconciled files and environment, clearing pending live sync.
    # A change saved while it was starting came too late for that, so it stays pending.
    save_instance_meta(path, {user_sync.META_KEY: None}, only_if={user_sync.META_KEY: pending_users})
    warnings = [backup_problem] if backup_problem else []
    if pack_problems:
        warnings.append("The server started, but its resource packs weren't updated. Isopod tries again at the next start.\n"
                        + "\n".join(pack_problems))
    if warnings:
        return {"message": "Started", "warning": "\n\n".join(warnings)}
    return {"message": "Started"}

@app.post("/api/instances/{instance_id}/stop")
def stop_instance(instance_id: str):
    return stop_server(instance_id)

@contextlib.contextmanager
def no_backup_meanwhile(path: str):
    """Keep backups from starting, or raise a 409 if one is being made. Not across threads."""
    lock = backups.archive_lock(path)
    if not lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="A backup of this server is being made or restored.")
    try:
        yield
    finally:
        lock.release()

def ignores_stop_signal(container) -> bool:
    """Whether a running container's main process has no answer to being asked to stop.

    The images' setup scripts, which download the server, are like that. The program that runs
    the server and stops it properly takes their place once everything is there.
    """
    result = container.exec_run(["cat", "/proc/1/status"])
    caught = re.search(rb"^SigCgt:\s*([0-9a-f]+)$", result.output or b"", re.M) if result.exit_code == 0 else None
    return caught is not None and not int(caught.group(1), 16) >> (signal.SIGTERM - 1) & 1

def stop_time_args(path: str) -> List[str]:
    """For Compose's stop and down: don't give a server a minute to save while it has no world open yet (#437)."""
    try:
        running = [c for c in instance_containers(os.path.basename(path)) if c.status == "running"]
        if running and all(ignores_stop_signal(c) for c in running):
            return ["--timeout", str(server_hardening.SETUP_STOP_SECONDS)]
    except Exception as e:
        print(f"Couldn't check whether {os.path.basename(path)} is still being set up: {e}")
    return []

def stop_server(instance_id: str, expected_stops: Optional[int] = None, polite: bool = False):
    """A `polite` stop is refused while anything else is going on, instead of calling it off."""
    path = get_instance_path(instance_id)
    with no_backup_meanwhile(path) if polite else contextlib.nullcontext(), \
            server_operations.operation(path, "stop", interrupts=("start", "copy"), expected_stops=expected_stops, polite=polite) as operation:
        # A paused server ignores the shutdown signal until Docker kills it, which looks like a crash
        autopause.wake(path)
        repair_compose_service(path)
        # Use 'down' instead of 'stop' to remove the container, which clears Docker logs
        result = server_operations.run(instance_compose.command(path, "down", *stop_time_args(path)), cwd=path, op=operation,
                                       timeout=server_operations.STOP_TIMEOUT, doing="stopping the server")
    if result.returncode != 0:
        clean_err = result.stderr.strip() or "Unknown error"
        raise HTTPException(status_code=400, detail=f"Docker Compose failed: {clean_err}")
    return {"message": "Stopped"}

_restarts: Set[asyncio.Task] = set()

@app.post("/api/instances/{instance_id}/restart")
async def restart_instance(instance_id: str):
    # A task of its own, so the server also comes back when the browser that asked is gone (#383)
    task = asyncio.create_task(restart_server(instance_id))
    _restarts.add(task)
    task.add_done_callback(_restarts.discard)
    return await asyncio.shield(task)

async def _start_politely(instance_id: str, expected_stops: int) -> dict:
    """The second half of a scheduled restart. An export can begin right after the stop, and the server mustn't stay off for that."""
    deadline = time.monotonic() + SCHEDULE_PATIENCE
    while True:
        try:
            return await start_server(instance_id, expected_stops=expected_stops, polite=True)
        except HTTPException as e:
            if e.status_code != 409 or server_operations.INTERRUPTED_HEADER in (e.headers or {}) or time.monotonic() >= deadline:
                raise
        await asyncio.sleep(SCHEDULE_RETRY)

async def restart_server(instance_id: str, polite: bool = False):
    path = get_instance_path(instance_id)
    with server_operations.restarting(path, polite):
        stops = server_operations.stop_requests(path)
        if stops is None:
            raise HTTPException(status_code=409, detail="This server is being stopped. Try again in a moment.")
        # Someone who stops the server meanwhile wants it to stay stopped
        await asyncio.to_thread(stop_server, instance_id, expected_stops=stops, polite=polite)
        try:
            return await (_start_politely if polite else start_server)(instance_id, expected_stops=stops + 1)
        except HTTPException as e:
            if server_operations.INTERRUPTED_HEADER in (e.headers or {}):
                raise
            raise HTTPException(status_code=e.status_code, detail=f"The server stopped but did not start again. {e.detail}") from e
        except Exception as e:
            print(f"Restarting {instance_id} failed: {e!r}")
            raise HTTPException(status_code=500, detail=f"The server stopped but did not start again. {backups.error_text(e)}") from e

@app.post("/api/instances/{instance_id}/kill")
def kill_instance(instance_id: str):
    path = get_instance_path(instance_id)
    with server_operations.operation(path, "kill", interrupts=("start", "stop"), alongside=("copy",)) as operation:
        # A killed container exits non-zero; this keeps it from showing as crashed
        try_save_instance_meta(path, {"manual_stop_at": time.time()})
        repair_compose_service(path)
        result = server_operations.run(instance_compose.command(path, "kill"), cwd=path, op=operation,
                                       timeout=server_operations.KILL_TIMEOUT, doing="killing the server")
        # A start that was called off may not have made a container yet, and Compose can't kill nothing
        if result.returncode != 0 and "start" in operation.interrupted:
            left = server_operations.run(instance_compose.command(path, "ps", "--all", "--quiet"), cwd=path, op=operation,
                                         timeout=server_operations.KILL_TIMEOUT, doing="checking the server")
            if left.returncode == 0 and not left.stdout.strip():
                return {"message": "Killed"}
        if result.returncode == 0:
            # Again, now that it's down: a container that ended after this time counts as a crash
            try_save_instance_meta(path, {"manual_stop_at": time.time()})
    if result.returncode != 0:
        clean_err = result.stderr.strip() or "Unknown error"
        raise HTTPException(status_code=400, detail=f"Docker Compose failed: {clean_err}")
    return {"message": "Killed"}

@app.get("/api/instances/{instance_id}/config")
def get_config(instance_id: str):
    path = get_instance_path(instance_id)
    compose_path = os.path.join(path, "docker-compose.yml")
    if not os.path.exists(compose_path):
        raise HTTPException(status_code=404, detail="docker-compose.yml not found")
        
    with open(compose_path, "r") as f:
        config = instance_compose.read_yaml(f)
        
    services = config.get("services", {})
    if not services:
        return {"image": "", "environment": {}}
        
    first_service_name = list(services.keys())[0]
    service = services[first_service_name]
    
    raw_env = service.get("environment", {})
    env = {}
    if isinstance(raw_env, list):
        for item in raw_env:
            if '=' in item:
                k, v = item.split('=', 1)
                env[k] = v
    elif isinstance(raw_env, dict):
        env = raw_env

    return {
        "image": service.get("image", ""),
        "environment": env,
        "port": bedrock.host_port((service.get("ports") or [None])[0]),
        "restart_policy": crashes.policy_from_compose(service.get("restart")),
    }

# Include in-flight creates while modpack metadata is being fetched.
pending_game_ports = set()


def used_host_ports(exclude=None):
    """The ports of all servers but exclude, and the one hostname routing listens on."""
    proxy_port = hostnames.reserved_port()
    return servers_host_ports(exclude) | ({proxy_port} if proxy_port else set())


def servers_host_ports(exclude=None):
    ports = pending_game_ports | server_operations.reserved_ports(exclude)
    if not os.path.isdir(SERVERS_DIR):
        return ports
    for entry in os.scandir(SERVERS_DIR):
        if not entry.is_dir() or entry.name == exclude:
            continue
        try:
            with open(os.path.join(entry.path, "docker-compose.yml")) as stream:
                compose = instance_compose.read_yaml(stream) or {}
            for service in compose.get("services", {}).values():
                for mapping in service.get("ports") or []:
                    port = bedrock.host_port(mapping)
                    if port is not None:
                        ports.add(port)
        except (OSError, yaml.YAMLError):
            continue
    return ports


def standard_port_limits(bedrock_server):
    start = 19132 if bedrock_server else 25565
    return start, start + 20


def port_limits(bedrock_server):
    if instance_compose.uses_host_docker():
        return 1, 65535
    return standard_port_limits(bedrock_server)


def validate_game_port(port, bedrock_server, exclude=None):
    low, high = port_limits(bedrock_server)
    if not low <= port <= high:
        reason = "Valid host ports" if instance_compose.uses_host_docker() else "Ports published by the standard dashboard container"
        raise HTTPException(400, f"{reason} range from {low} to {high}.")
    if port == hostnames.reserved_port() and not bedrock_server:
        raise HTTPException(409, f"Port {port} is used for hostnames. Choose another one: players who enter a hostname don't need it.")
    if port in used_host_ports(exclude):
        raise HTTPException(409, f"Port {port} is already used by another instance.")
    first, last = standard_port_limits(bedrock_server)
    if not first <= port <= last:
        return f"Port {port} is outside the standard Docker-in-Docker published range {first}–{last}. Host Docker can publish it directly."


@app.get("/api/game-ports")
def game_ports(bedrock_server: bool = False):
    low, high = port_limits(bedrock_server)
    used = used_host_ports()
    default = 19132 if bedrock_server else 25565
    try:
        preferred = default if bedrock_server else int(get_settings().get("defaultPort") or default)
    except (TypeError, ValueError):
        preferred = default
    start = preferred if low <= preferred <= high else default
    port = next((p for p in range(start, high + 1) if p not in used), None)
    if port is None:
        port = next((p for p in range(low, start) if p not in used), None)
    return {"port": port, "min": low, "max": high}


@app.put("/api/instances/{instance_id}/config")
async def update_config(instance_id: str, new_config: InstanceConfig):
    path = get_instance_path(instance_id)
    compose_path = os.path.join(path, "docker-compose.yml")
    if not os.path.exists(compose_path):
        raise HTTPException(status_code=404, detail="docker-compose.yml not found")
        
    with open(compose_path, "r") as f:
        config = instance_compose.read_yaml(f)
        
    services = config.get("services", {})
    snapshot = None
    warning = None
    # Settings that got another value than was sent, or None if they were removed
    corrected: Dict[str, Optional[str]] = {}
    other_kind = None
    if services:
        old_env = env_as_dict(list(services.values())[0].get("environment"))
        # The server downloads CURSEFORGE_FILES itself. Compose fills the key in, so the file never holds the secret.
        # Added before comparing: the dashboard's copy of the config may not have it, and that isn't a change.
        if cf_api_key() and new_config.environment.get("CURSEFORGE_FILES") and "CF_API_KEY" not in new_config.environment:
            new_config.environment["CF_API_KEY"] = instance_compose.CF_API_KEY_REF
        # Before anything changes on disk
        # Someone's own Spigot server from before Isopod had them downloads it instead. It stays that way.
        builds_spigot = spigot.is_spigot(new_config.environment.get("TYPE")) and not (
            spigot.is_spigot(old_env.get("TYPE")) and old_env.get(spigot.BUILD_ENV) != "true")
        if builds_spigot and spigot.java_tag(new_config.environment.get("VERSION")) is None:
            raise HTTPException(status_code=400, detail=spigot.cannot_build(new_config.environment["VERSION"]))
        hybrid = hybrids.get(new_config.environment.get("TYPE"))
        sent = dict(new_config.environment)
        is_pumpkin_server = pumpkin.is_pumpkin(old_env.get("TYPE"))
        if is_pumpkin_server != pumpkin.is_pumpkin(new_config.environment.get("TYPE")):
            raise HTTPException(status_code=400, detail="A server can't be changed to Pumpkin or from Pumpkin to something else. "
                                "Create a new server instead.")
        if is_pumpkin_server and new_config.environment.get("VERSION") != old_env.get("VERSION"):
            problem = pumpkin.unsupported(new_config.environment.get("VERSION"))
            if problem:
                raise HTTPException(status_code=400, detail=problem)
        # Which Java it needs, and which builds there are, depend on these
        new_software = [k for k in ("TYPE", "VERSION") if (old_env.get(k) or "") != (new_config.environment.get(k) or "")]
        if hybrid:
            env = new_config.environment
            env["VERSION"] = hybrids.real_version(env["TYPE"], env.get("VERSION"))
            if new_software:
                problem = await hybrids.missing(env["TYPE"], env["VERSION"])
                if problem:
                    raise HTTPException(status_code=400, detail=problem)
                if env.get("MOHIST_BUILD") == old_env.get("MOHIST_BUILD"):
                    # Each version has its own builds
                    env.pop("MOHIST_BUILD", None)
        # From a server for plugins to one for both, or back: the lists are of the other kind now. The image would look
        # for a mod with a plugin's name, or a plugin with a mod's, and not start without one. The files stay.
        was_hybrid = hybrids.get(old_env.get("TYPE"))
        other_kind = (is_plugin_server(old_env.get("TYPE")) and hybrid) or (was_hybrid and is_plugin_server(new_config.environment.get("TYPE")))
        if other_kind:
            for key in MOD_LISTS:
                new_config.environment.pop(key, None)
            if hybrid:
                new_config.environment.update(parked_mods(path, new_config.environment))
        corrected = {k: new_config.environment.get(k) for k in {**sent, **new_config.environment} if new_config.environment.get(k) != sent.get(k)}
        reason = describe_update(old_env, new_config.environment)
        if reason:
            snapshot = await asyncio.to_thread(take_pre_update_snapshot, path, reason)
        first_service_name = list(services.keys())[0]
        service = services[first_service_name]
        old_image = service.get("image")
        mappings = service.get("ports") or []
        old_port = bedrock.host_port(mappings[0]) if mappings else None
        if new_config.port is not None and mappings and new_config.port != bedrock.host_port(mappings[0]):
            warning = validate_game_port(new_config.port, bedrock.is_bedrock(new_config.environment.get("TYPE")), instance_id)
            if any(bedrock.host_port(mapping) == new_config.port for mapping in mappings[1:]):
                raise HTTPException(409, "Another listener on this instance already uses that port.")
            mappings[0] = f"{new_config.port}:{str(mappings[0]).split(':', 1)[-1]}"
            service["ports"] = bedrock.with_signaling_ports(mappings)
        # A blank image leaves Compose unable to start or stop the server (#255)
        if new_config.image.strip() and new_config.image.strip() != service.get("image"):
            # Any other image could mount Isopod's own files (#259)
            if not exported_compose.allowed_image(new_config.image, new_config.environment.get("TYPE")):
                raise HTTPException(status_code=400, detail="The image must be itzg/minecraft-server, or itzg/minecraft-bedrock-server for a Bedrock server.")
            service['image'] = new_config.image.strip()
        bad_names = [k for k in new_config.environment if not exported_compose.ENV_NAME_RE.fullmatch(k)]
        if bad_names:
            raise HTTPException(status_code=400, detail=f"Environment variable names can only use letters, digits and underscores: {', '.join(bad_names)}")
        if new_config.restart_policy is not None:
            if new_config.restart_policy not in crashes.RESTART_POLICIES:
                raise HTTPException(status_code=400, detail="Restart policy must be always, on-failure, or never.")
            config['services'][first_service_name]['restart'] = crashes.RESTART_POLICIES[new_config.restart_policy]
        env = new_config.environment
        # Keep the EULA answer the server already has when the dashboard's copy leaves it out
        if "EULA" not in env and "EULA" in old_env:
            env["EULA"] = old_env["EULA"]
        is_bedrock_server = bedrock.is_bedrock(env.get("TYPE"))
        # Server Settings values the user changed. Unchanged ones may be other forms itzg
        # accepts too, like MODE=0, so they're left alone.
        known = {f["env"] for f in server_properties.fields(env.get("TYPE"))}
        try:
            server_properties.validate(
                {k: v for k, v in env.items() if k in known and v != old_env.get(k)}, env.get("TYPE"))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        if not is_bedrock_server:
            try:
                jvm_options.apply_settings(env, old_env)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
        if not is_bedrock_server and not is_pumpkin_server:
            if env.get("MODRINTH_ALLOWED_VERSION_TYPE") == "release,beta,alpha" or "MODRINTH_ALLOWED_VERSION_TYPE" not in env:
                env["MODRINTH_ALLOWED_VERSION_TYPE"] = "alpha"
            try:
                if bedrock.crossplay_enabled(env):
                    udp_port = int(env.get(bedrock.BEDROCK_PORT_ENV) or bedrock.DEFAULT_BEDROCK_PORT)
                    if udp_port != bedrock.bedrock_port(service):
                        validate_game_port(udp_port, True, instance_id)
                bedrock.apply_crossplay(service, env, os.path.join(path, "data"), bedrock.crossplay_enabled(old_env))
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
            autopause.apply_settings(env)
            # On every save, because the dashboard's copy can still have the image and settings from before the last one
            if builds_spigot:
                spigot.set_up(service, env)
            elif not spigot.is_spigot(env.get("TYPE")) and env.pop(spigot.BUILD_ENV, None) and server_hardening.is_java_image(service.get("image")):
                # No longer Spigot: only that build needed this Java
                service["image"] = default_java_image(env)
            elif hybrid and server_hardening.is_java_image(service.get("image")):
                service["image"] = image_for_mc_version(service.get("image") or server_hardening.JAVA_REPO, env["VERSION"])
            elif hybrids.get(old_env.get("TYPE")) and server_hardening.is_java_image(service.get("image")):
                # An old Java that only the hybrid's old Minecraft needed
                service["image"] = default_java_image(env)
            elif new_software and service.get("image") == old_image and server_hardening.is_java_image(old_image) and picks_java(env):
                service["image"] = java_image_for(old_image or server_hardening.JAVA_REPO, env.get("VERSION"))
        config['services'][first_service_name]['environment'] = env

    def publish() -> None:
        # Checked again, because others may have been given the port since
        with _publishing:
            if services:
                port = bedrock.host_port((service.get("ports") or [None])[0])
                if port is not None and port != old_port and port in used_host_ports(instance_id):
                    raise HTTPException(409, f"Port {port} is already in use. Choose another one.")
            instance_compose.write_yaml(compose_path, config)
    await server_operations.in_thread(publish)
    hostnames_changed()
    if other_kind:
        await asyncio.to_thread(part_mods_and_plugins, path, old_env)

    # Synchronize configured mods directly to data/mods/ immediately upon saving
    sync_result = {}
    try:
        if not bedrock.is_bedrock(new_config.environment.get("TYPE")) and not pumpkin.is_pumpkin(new_config.environment.get("TYPE")):
            sync_result = await sync_instance_mods_to_disk(instance_id, new_config.environment) or {}
            if sync_result.get("downloaded"):
                await asyncio.to_thread(mark_mods_changed, instance_id)
    except Exception as e:
        print(f"Error syncing mods to disk during config save: {e}")
        
    if warning:
        sync_result["warning"] = warning
    image = next(iter(services.values())).get("image") if services else None
    return {"message": "Config updated", "snapshot": snapshot, "image": image, "corrected": corrected, **sync_result}

class WhitelistUser(BaseModel):
    name: str
    uuid: Optional[str] = None
    level: int = 0
    is_op: bool = False
    whitelisted: bool = True
    active: bool = True
    # Bedrock only: the Xbox user ID that permissions.json stores operators by
    xuid: Optional[str] = None

class UpdateUsersPayload(BaseModel):
    users: List[WhitelistUser]
    whitelist_enabled: Optional[bool] = None

def get_bedrock_users(path: str, env: dict) -> Tuple[List[dict], bool]:
    """A Bedrock server's users.json, topped up from the allowlist and operators the server already has."""
    data_dir = os.path.join(path, "data")
    os.makedirs(data_dir, exist_ok=True)
    users_file = os.path.join(data_dir, "users.json")
    pending = get_instance_meta(path).get(user_sync.META_KEY) or {}
    ignore_allowlist = list(pending.get("removed_allowlist_names") or [])
    for cmd in pending.get("pending_commands") or ():
        verb, target = user_sync._bedrock_cmd_target(cmd)
        if verb == "allowlist remove" and target:
            ignore_allowlist.append(target)

    saved: List[dict] = []
    users_file_present = False
    if os.path.exists(users_file):
        try:
            with safe_files.open_file(users_file) as f:
                raw = json.load(f)
            if isinstance(raw, list):
                saved = raw
                users_file_present = True
        except (OSError, ValueError):
            saved = []

    if users_file_present and not saved and not bedrock_users.split_env_list(env.get("ALLOW_LIST_USERS")) and not bedrock_users.split_env_list(env.get("OPS")):
        return [], bedrock_users.allow_list_enabled(env)

    users, changed = bedrock_users.load_users(
        saved,
        data_dir,
        env,
        ignore_allowlist_names=ignore_allowlist,
    )
    if users and (changed or not users_file_present):
        try:
            safe_files.write_json(users_file, users)
        except OSError as e:
            print(f"Error writing users.json: {e}")
    return users, bedrock_users.allow_list_enabled(env)

def get_instance_users_internal(instance_id: str) -> Tuple[List[dict], bool]:
    path = get_instance_path(instance_id)
    env = read_compose_env(path)
    if bedrock.is_bedrock(env.get("TYPE")):
        return get_bedrock_users(path, env)
    data_dir = os.path.join(path, "data")
    os.makedirs(data_dir, exist_ok=True)
    users_file = os.path.join(data_dir, "users.json")
    access_dir = pumpkin.access_dir(data_dir, env.get("TYPE"))
    whitelist_path = os.path.join(access_dir, "whitelist.json")
    ops_path = os.path.join(access_dir, "ops.json")
    compose_path = os.path.join(path, "docker-compose.yml")
    
    # Check whitelist_enabled and legacy fallback values from docker-compose.yml
    whitelist_enabled = False
    legacy_whitelist_names = []
    legacy_op_names = []
    if os.path.exists(compose_path):
        try:
            with open(compose_path, "r") as f:
                config = instance_compose.read_yaml(f)
            services = config.get("services", {})
            if services:
                first_service = list(services.keys())[0]
                env = services[first_service].get("environment", {})
                env_dict = {}
                if isinstance(env, list):
                    for item in env:
                        if "=" in item:
                            k, v = item.split("=", 1)
                            env_dict[k] = v
                elif isinstance(env, dict):
                    env_dict = env
                whitelist_enabled = env_dict.get("ENABLE_WHITELIST", "").lower() == "true"
                legacy_wl_str = env_dict.get("WHITELIST", "")
                legacy_whitelist_names = [n.strip() for n in legacy_wl_str.split(",") if n.strip()]
                legacy_ops_str = env_dict.get("OPS", "")
                legacy_op_names = [n.strip() for n in legacy_ops_str.split(",") if n.strip()]
        except Exception as e:
            print(f"Error reading docker-compose.yml for user config: {e}")
            
    users = {}
    users_file_present = False
    
    # 1. Primary source of truth: users.json (remains authoritative even when empty)
    if os.path.exists(users_file):
        try:
            with safe_files.open_file(users_file) as f:
                saved_users = json.load(f)
                if isinstance(saved_users, list):
                    users_file_present = True
                    for u in saved_users:
                        if isinstance(u, dict) and "name" in u:
                            users[u["name"].lower()] = {
                                "name": u["name"],
                                "uuid": u.get("uuid"),
                                "level": u.get("level", 0),
                                "is_op": u.get("is_op", False),
                                "whitelisted": u.get("whitelisted", True),
                                "active": u.get("active", True)
                            }
        except Exception as e:
            print(f"Error reading users.json: {e}")
            
    # 2. Secondary source: construct from ops.json & whitelist.json only if users.json is absent
    if not users_file_present:
        if os.path.exists(ops_path):
            try:
                with safe_files.open_file(ops_path) as f:
                    ops_data = json.load(f)
                    if isinstance(ops_data, list):
                        for entry in ops_data:
                            if isinstance(entry, dict) and "name" in entry:
                                name = entry["name"]
                                users[name.lower()] = {
                                    "name": name,
                                    "uuid": entry.get("uuid"),
                                    "level": entry.get("level", 4),
                                    "is_op": True,
                                    "whitelisted": False,
                                    "active": True
                                }
            except Exception as e:
                print(f"Error reading ops.json: {e}")
                
        if os.path.exists(whitelist_path):
            try:
                with safe_files.open_file(whitelist_path) as f:
                    wl_data = json.load(f)
                    if isinstance(wl_data, list):
                        for entry in wl_data:
                            if isinstance(entry, dict) and "name" in entry:
                                name = entry["name"]
                                key = name.lower()
                                if key in users:
                                    users[key]["whitelisted"] = True
                                    if entry.get("uuid") and not users[key]["uuid"]:
                                        users[key]["uuid"] = entry["uuid"]
                                else:
                                    users[key] = {
                                        "name": name,
                                        "uuid": entry.get("uuid"),
                                        "level": 0,
                                        "is_op": False,
                                        "whitelisted": True,
                                        "active": True
                                    }
            except Exception as e:
                print(f"Error reading whitelist.json: {e}")
                
    # 3. Data Migration / Backward Compatibility:
    # If users.json does not exist yet and legacy WHITELIST/OPS env vars exist in docker-compose.yml,
    # migrate them into the users schema. Never override an authoritative users.json (including empty []).
    migrated_any = False
    if not users_file_present:
        for name in legacy_whitelist_names:
            key = name.lower()
            if key not in users:
                users[key] = {
                    "name": name,
                    "uuid": None,
                    "level": 0,
                    "is_op": False,
                    "whitelisted": True,
                    "active": True
                }
                migrated_any = True
            else:
                if not users[key]["whitelisted"]:
                    users[key]["whitelisted"] = True
                    migrated_any = True

        for name in legacy_op_names:
            key = name.lower()
            if key not in users:
                users[key] = {
                    "name": name,
                    "uuid": None,
                    "level": 4,
                    "is_op": True,
                    "whitelisted": False,
                    "active": True
                }
                migrated_any = True

    user_list = list(users.values())
    
    # Persist migrated schema so future requests and active user access are guaranteed
    if (not users_file_present or migrated_any) and user_list:
        try:
            safe_files.write_json(users_file, user_list)
            if not os.path.exists(whitelist_path):
                wl_to_write = [{"uuid": u["uuid"] or "", "name": u["name"]} for u in user_list if u.get("whitelisted") and u.get("active")]
                safe_files.write_json(whitelist_path, wl_to_write, root=data_dir)
        except Exception as e:
            print(f"Error persisting users.json after migration: {e}")
            
    return user_list, whitelist_enabled


def check_instance_user_access(instance_id: str, username: str) -> Dict[str, Any]:
    """Single source of truth access evaluation based exclusively on User Management schema."""
    users, wl_enabled = get_instance_users_internal(instance_id)
    user_match = None
    for u in users:
        if u.get("name", "").lower() == username.lower():
            user_match = u
            break
            
    is_active = user_match.get("active", True) if user_match else True
    is_whitelisted = user_match.get("whitelisted", False) if user_match else False
    is_op = user_match.get("is_op", False) if user_match else False
    
    # Deactivated users in User Management are rejected regardless
    if user_match and not is_active:
        return {
            "permitted": False,
            "username": username,
            "whitelist_enabled": wl_enabled,
            "whitelisted": is_whitelisted,
            "active": False,
            "is_op": is_op,
            "reason": "User is deactivated in User Management"
        }
        
    if wl_enabled:
        permitted = bool(user_match and is_whitelisted and is_active)
        return {
            "permitted": permitted,
            "username": username,
            "whitelist_enabled": True,
            "whitelisted": is_whitelisted,
            "active": is_active,
            "is_op": is_op,
            "reason": "User is explicitly whitelisted" if permitted else "Whitelist gating active: user is not whitelisted"
        }
    else:
        return {
            "permitted": True,
            "username": username,
            "whitelist_enabled": False,
            "whitelisted": is_whitelisted,
            "active": is_active,
            "is_op": is_op,
            "reason": "Standard user access rules apply without whitelist gating"
        }


@app.get("/api/instances/{instance_id}/users")
def get_instance_users(instance_id: str, response: Response = None):
    users, wl_enabled = get_instance_users_internal(instance_id)
    if response:
        response.headers["X-Whitelist-Enabled"] = "true" if wl_enabled else "false"
    return users


def format_uuid(raw_uuid: str) -> str:
    if len(raw_uuid) == 32:
        return f"{raw_uuid[:8]}-{raw_uuid[8:12]}-{raw_uuid[12:16]}-{raw_uuid[16:20]}-{raw_uuid[20:]}"
    return raw_uuid

def get_minecraft_uuid(username: str) -> str:
    import urllib.request
    import urllib.parse
    import json
    
    url = f"https://api.mojang.com/users/profiles/minecraft/{urllib.parse.quote(username, safe='')}"
    try:
        req = urllib.request.Request(
            url, 
            headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
        )
        with urllib.request.urlopen(req, timeout=3) as response:
            if response.status == 200:
                data = json.loads(response.read().decode())
                raw_id = data.get("id")
                if raw_id:
                    return format_uuid(raw_id)
    except Exception as e:
        print(f"Error fetching UUID from Mojang API: {e}")
        
    # Fallback to offline UUID generation (MD5-based offline UUID)
    # Minecraft's offline-mode UUID scheme, not a security use of MD5
    hash_bytes = hashlib.md5(f"OfflinePlayer:{username}".encode('utf-8'), usedforsecurity=False).digest()
    hash_list = list(hash_bytes)
    hash_list[6] = (hash_list[6] & 0x0f) | 0x30  # Version 3 UUID
    hash_list[8] = (hash_list[8] & 0x3f) | 0x80  # Variant 1
    hex_str = ''.join(f'{b:02x}' for b in hash_list)
    return f"{hex_str[:8]}-{hex_str[8:12]}-{hex_str[12:16]}-{hex_str[16:20]}-{hex_str[20:]}"


def _read_json_list_file(path: str) -> List[dict]:
    if not os.path.exists(path):
        return []
    try:
        data = safe_files.read_json(path)
        return [e for e in data if isinstance(e, dict)] if isinstance(data, list) else []
    except Exception:
        return []


def _reconcile_java_access_files(
    data_dir: str,
    users: List[dict],
    removed_op_names: Iterable[str] = (),
    removed_whitelist_names: Iterable[str] = (),
    server_type: Optional[str] = None,
) -> None:
    """Reconcile whitelist.json and ops.json from users.json while preserving unmanaged in-game additions.

    Any player currently managed in users.json is written according to users.json.
    Any player explicitly tracked in removed_op_names / removed_whitelist_names is stripped
    even if they were deleted from users.json and the server rewrote stale files on shutdown.
    Unmanaged entries (e.g. players opped or whitelisted in-game) are preserved with dashed UUIDs.
    """
    access_dir = pumpkin.access_dir(data_dir, server_type)
    managed_names = {str(u.get("name") or "").lower() for u in users if u.get("name")}
    removed_ops = {str(n).lower() for n in removed_op_names if n}
    removed_wl = {str(n).lower() for n in removed_whitelist_names if n}

    whitelist_data: List[dict] = []
    seen_wl = set()
    for entry in _read_json_list_file(os.path.join(access_dir, "whitelist.json")):
        name = str(entry.get("name") or "").strip()
        key = name.lower()
        if not name or key in managed_names or key in removed_wl or key in seen_wl:
            continue
        raw_uuid = entry.get("uuid") or ""
        whitelist_data.append({
            "uuid": format_uuid(raw_uuid) if isinstance(raw_uuid, str) and raw_uuid else "",
            "name": name,
        })
        seen_wl.add(key)

    ops_data: List[dict] = []
    seen_ops = set()
    for entry in _read_json_list_file(os.path.join(access_dir, "ops.json")):
        name = str(entry.get("name") or "").strip()
        key = name.lower()
        if not name or key in managed_names or key in removed_ops or key in seen_ops:
            continue
        raw_uuid = entry.get("uuid") or ""
        level = entry.get("level")
        ops_data.append({
            "uuid": format_uuid(raw_uuid) if isinstance(raw_uuid, str) and raw_uuid else "",
            "name": name,
            "level": level if isinstance(level, int) and level > 0 else 4,
            "bypassesPlayerLimit": bool(entry.get("bypassesPlayerLimit", False)),
        })
        seen_ops.add(key)

    for u in users:
        name = u.get("name")
        if not name or u.get("active", True) is False:
            continue
        key = name.lower()
        raw_uuid = u.get("uuid") or ""
        uuid = format_uuid(raw_uuid) if raw_uuid else ""
        if u.get("whitelisted") and key not in seen_wl:
            whitelist_data.append({"uuid": uuid, "name": name})
            seen_wl.add(key)
        level = u.get("level") or 0
        if (u.get("is_op") or level > 0) and key not in seen_ops:
            ops_data.append({
                "uuid": uuid,
                "name": name,
                "level": level if level > 0 else 4,
                "bypassesPlayerLimit": False,
            })
            seen_ops.add(key)

    if pumpkin.is_pumpkin(server_type):
        # One entry without an ID, and Pumpkin ignores the whole list
        for entry in whitelist_data + ops_data:
            entry["uuid"] = entry["uuid"] or get_minecraft_uuid(entry["name"])
    safe_files.write_json(os.path.join(access_dir, "whitelist.json"), whitelist_data, root=data_dir)
    safe_files.write_json(os.path.join(access_dir, "ops.json"), ops_data, root=data_dir)


def _pending_java_removed_ops(pending: dict) -> List[str]:
    names = list(pending.get("removed_op_names") or [])
    for cmd in pending.get("pending_commands") or ():
        if isinstance(cmd, str) and cmd.startswith("deop "):
            target = cmd[5:].strip()
            if target:
                names.append(target)
    return names


def reconcile_user_files_for_start(instance_id: str, path: str, env: dict) -> None:
    """Reconcile on-disk access files from users.json before a server starts (#224).

    When a live deop/allowlist command failed on a running server, the server can rewrite
    ops.json or permissions.json with stale in-memory operators on shutdown. Reconciling
    from users.json plus explicit pending removals ensures saved removals stay removed
    after restart while preserving unmanaged in-game additions.
    """
    data_dir = os.path.join(path, "data")
    users_file = os.path.join(data_dir, "users.json")
    pending = get_instance_meta(path).get(user_sync.META_KEY) or {}
    try:
        os.makedirs(data_dir, exist_ok=True)
        if bedrock.is_bedrock(env.get("TYPE")):
            if os.path.exists(users_file):
                users, _ = get_bedrock_users(path, env)
                removed_xuids = pending.get("removed_op_xuids") or []
                bedrock_users.write_access_files(data_dir, users, users, removed_xuids=removed_xuids)
            return

        if os.path.exists(users_file) or pumpkin.is_pumpkin(env.get("TYPE")):
            users, _ = get_instance_users_internal(instance_id)
            _reconcile_java_access_files(
                data_dir,
                users,
                removed_op_names=_pending_java_removed_ops(pending),
                removed_whitelist_names=pending.get("removed_whitelist_names") or (),
                server_type=env.get("TYPE"),
            )
            return

        users, _ = get_instance_users_internal(instance_id)
        wl_path = os.path.join(data_dir, "whitelist.json")
        if not os.path.exists(wl_path) or os.path.getsize(wl_path) == 0:
            wl_entries = [
                {"uuid": format_uuid(u["uuid"]) if u.get("uuid") else "", "name": u["name"]}
                for u in users if u.get("whitelisted") and u.get("active")
            ]
            safe_files.write_json(wl_path, wl_entries)
        # Repair entries saved with undashed UUIDs, which Minecraft ignores
        for access_file in ("whitelist.json", "ops.json"):
            access_path = os.path.join(data_dir, access_file)
            if not os.path.exists(access_path):
                continue
            with safe_files.open_file(access_path) as f:
                entries = json.load(f)
            if not isinstance(entries, list):
                continue
            changed = False
            for entry in entries:
                if isinstance(entry, dict) and isinstance(entry.get("uuid"), str) and entry["uuid"] != format_uuid(entry["uuid"]):
                    entry["uuid"] = format_uuid(entry["uuid"])
                    changed = True
            if changed:
                safe_files.write_json(access_path, entries)
    except Exception as e:
        print(f"Error syncing user management on start: {e}")


@app.put("/api/instances/{instance_id}/users")
@one_player_change_at_a_time
def update_instance_users(
    instance_id: str,
    payload: Union[UpdateUsersPayload, List[WhitelistUser]] = Body(...),
    whitelist_enabled: Optional[bool] = None,
    response: Response = None
):
    if isinstance(payload, UpdateUsersPayload):
        users = payload.users
        wl_enabled = payload.whitelist_enabled if payload.whitelist_enabled is not None else whitelist_enabled
    else:
        users = payload
        wl_enabled = whitelist_enabled

    path = get_instance_path(instance_id)
    server_type = read_compose_env(path).get("TYPE")
    if bedrock.is_bedrock(server_type):
        return update_bedrock_users(path, users, wl_enabled, response)
    data_dir = os.path.join(path, "data")
    os.makedirs(data_dir, exist_ok=True)
    users_file = os.path.join(data_dir, "users.json")
    access_dir = pumpkin.access_dir(data_dir, server_type)
    whitelist_path = os.path.join(access_dir, "whitelist.json")
    ops_path = os.path.join(access_dir, "ops.json")

    # Collect previously opped and whitelisted players so removals are tracked explicitly
    old_ops: Dict[str, str] = {}
    old_whitelisted: Dict[str, str] = {}
    if os.path.exists(ops_path):
        try:
            with safe_files.open_file(ops_path) as f:
                ops_data_old = json.load(f)
                if isinstance(ops_data_old, list):
                    for entry in ops_data_old:
                        if isinstance(entry, dict) and entry.get("name"):
                            old_ops[entry["name"].lower()] = entry["name"]
        except Exception as e:
            print(f"Error reading existing ops.json: {e}")
    if os.path.exists(whitelist_path):
        try:
            with safe_files.open_file(whitelist_path) as f:
                wl_data_old = json.load(f)
                if isinstance(wl_data_old, list):
                    for entry in wl_data_old:
                        if isinstance(entry, dict) and entry.get("name"):
                            old_whitelisted[entry["name"].lower()] = entry["name"]
        except Exception as e:
            print(f"Error reading existing whitelist.json: {e}")
    if os.path.exists(users_file):
        try:
            with safe_files.open_file(users_file) as f:
                saved_old = json.load(f)
                if isinstance(saved_old, list):
                    for entry in saved_old:
                        if isinstance(entry, dict) and entry.get("name") and entry.get("active", True):
                            if entry.get("is_op") or (entry.get("level") or 0) > 0:
                                old_ops.setdefault(entry["name"].lower(), entry["name"])
                            if entry.get("whitelisted"):
                                old_whitelisted.setdefault(entry["name"].lower(), entry["name"])
        except Exception as e:
            print(f"Error reading existing users.json: {e}")

    whitelist_data = []
    ops_data = []
    full_users_data = []

    whitelist_names = []
    ops_names = []

    for u in users:
        name = (u.name or "").strip()
        uuid = u.uuid
        level = u.level
        is_op = u.is_op
        whitelisted = u.whitelisted
        active = u.active

        if not name:
            continue
        if not players.is_valid_name(name):
            raise HTTPException(status_code=400, detail=f'"{name}" isn\'t a valid Minecraft username.')

        # Minecraft silently drops whitelist/ops entries whose UUID lacks dashes
        uuid = format_uuid(uuid) if uuid else get_minecraft_uuid(name)

        full_users_data.append({
            "name": name,
            "uuid": uuid,
            "level": level,
            "is_op": is_op,
            "whitelisted": whitelisted,
            "active": active
        })

        # Only active users are written to access files
        if active and whitelisted:
            whitelist_data.append({
                "uuid": uuid or "",
                "name": name
            })
            whitelist_names.append(name)

        if active and (is_op or level > 0):
            ops_data.append({
                "uuid": uuid or "",
                "name": name,
                "level": level if level > 0 else 4,
                "bypassesPlayerLimit": False
            })
            ops_names.append(name)

    # Write users.json (Single source of truth)
    try:
        safe_files.write_json(users_file, full_users_data)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to write users.json: {str(e)}")

    # Write whitelist.json
    try:
        safe_files.write_json(whitelist_path, whitelist_data, root=data_dir)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to write whitelist.json: {str(e)}")

    # Write ops.json
    try:
        safe_files.write_json(ops_path, ops_data, root=data_dir)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to write ops.json: {str(e)}")

    # Also update environment in docker-compose.yml to keep it in sync
    compose_path = os.path.join(path, "docker-compose.yml")
    if os.path.exists(compose_path):
        try:
            with open(compose_path, "r") as f:
                config = instance_compose.read_yaml(f)
            services = config.get("services", {})
            if services:
                first_service_name = list(services.keys())[0]
                service = services[first_service_name]
                env = service.get("environment", {})

                # The server image turns the whitelist on whenever WHITELIST is non-empty, even
                # with ENABLE_WHITELIST=false, so leave it empty while the whitelist is off.
                # whitelist.json and users.json still hold the names.
                wl_str = "" if wl_enabled is False else ",".join(whitelist_names)
                ops_str = ",".join(ops_names)
                wl_val = "true" if wl_enabled else "false"

                if isinstance(env, list):
                    new_env = []
                    found_wl = False
                    found_ops = False
                    found_enable = False
                    for item in env:
                        if item.startswith("WHITELIST="):
                            new_env.append(f"WHITELIST={wl_str}")
                            found_wl = True
                        elif item.startswith("OPS="):
                            new_env.append(f"OPS={ops_str}")
                            found_ops = True
                        elif item.startswith("ENABLE_WHITELIST=") and wl_enabled is not None:
                            new_env.append(f"ENABLE_WHITELIST={wl_val}")
                            found_enable = True
                        else:
                            new_env.append(item)
                    if not found_wl:
                        new_env.append(f"WHITELIST={wl_str}")
                    if not found_ops:
                        new_env.append(f"OPS={ops_str}")
                    if not found_enable and wl_enabled is not None:
                        new_env.append(f"ENABLE_WHITELIST={wl_val}")
                    service["environment"] = new_env
                elif isinstance(env, dict):
                    env["WHITELIST"] = wl_str
                    env["OPS"] = ops_str
                    if wl_enabled is not None:
                        env["ENABLE_WHITELIST"] = wl_val
                    service["environment"] = env

            instance_compose.write_yaml(compose_path, config)
        except Exception as e:
            print(f"Error syncing environment variables to docker-compose.yml: {e}")

    # Check live RCON results on a running server and record actionable pending state on failure (#224)
    prior_sync = get_instance_meta(path).get(user_sync.META_KEY) or {}
    new_ops_lower = {n.lower() for n in ops_names}
    new_wl_lower = {n.lower() for n in whitelist_names}
    removed_op_names = [
        name for name in list(old_ops.values()) + _pending_java_removed_ops(prior_sync)
        if name and name.lower() not in new_ops_lower
    ]
    removed_whitelist_names = [
        name for name in list(old_whitelisted.values()) + list(prior_sync.get("removed_whitelist_names") or [])
        if name and name.lower() not in new_wl_lower
    ]

    commands = user_sync.java_commands_for_save(
        old_ops.values(),
        ops_names,
        wl_enabled,
        prior_pending=prior_sync.get("pending_commands"),
    )
    running, status_error = probe_instance_running(path)
    failures: List[dict] = []
    if running is True:
        failures = user_sync.run_java_commands(path, commands)

    prior_restart_only = bool(prior_sync.get("restart_only"))
    prior_restart_reason = prior_sync.get("restart_reason")
    keep_removals = running is None or bool(failures) or (running is True and prior_restart_only)
    sync_state = user_sync.build_sync_state(
        running=running,
        failures=failures,
        restart_only=prior_restart_only if running is not False else False,
        restart_reason=prior_restart_reason if prior_restart_only else None,
        removed_op_names=removed_op_names if keep_removals else [],
        removed_whitelist_names=removed_whitelist_names if keep_removals else [],
        pending_commands=commands if running is None else [],
        status_error=status_error,
    )
    save_instance_meta(path, {user_sync.META_KEY: user_sync.meta_value(sync_state)})

    if response and wl_enabled is not None:
        response.headers["X-Whitelist-Enabled"] = "true" if wl_enabled else "false"

    return {
        "message": sync_state["summary"],
        "whitelist_enabled": wl_enabled,
        "restart_required": sync_state["restart_required"],
        "live_sync": sync_state,
    }


def update_bedrock_users(path: str, users: List[WhitelistUser], wl_enabled: Optional[bool], response: Optional[Response]):
    """Save a Bedrock server's allowlist and operators. bedrock_users explains where each copy goes."""
    data_dir = os.path.join(path, "data")
    env = read_compose_env(path)
    old_users, old_enabled = get_bedrock_users(path, env)
    enabled = old_enabled if wl_enabled is None else wl_enabled
    try:
        new_users = bedrock_users.normalize([u.model_dump() for u in users], old_users)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    prior_sync = get_instance_meta(path).get(user_sync.META_KEY) or {}
    new_op_xuids = {u["xuid"] for u in bedrock_users.operators(new_users) if u.get("xuid")}
    removed_xuids = sorted(
        (set(prior_sync.get("removed_op_xuids") or []) | set(bedrock_users.removed_operator_xuids(old_users, new_users)))
        - new_op_xuids
    )
    new_allowed_lower = {u["name"].lower() for u in bedrock_users.allowed(new_users)}
    removed_allowlist_names = [
        name for name in [u["name"] for u in bedrock_users.allowed(old_users)] + list(prior_sync.get("removed_allowlist_names") or [])
        if name and name.lower() not in new_allowed_lower
    ]

    try:
        safe_files.write_json(os.path.join(data_dir, "users.json"), new_users)
        bedrock_users.write_access_files(data_dir, new_users, old_users, removed_xuids=removed_xuids)
    except OSError as e:
        print(f"Error writing Bedrock access files: {e}")
        raise HTTPException(status_code=500, detail="Couldn't save the allowlist files.")

    env_updates = bedrock_users.access_env(new_users, enabled, env, old_users)
    set_compose_env(path, env_updates)

    # Players who aren't online can't be opped live; OPS applies to them on the next start
    commands = user_sync.bedrock_commands_with_pending(
        bedrock_users.live_commands(old_users, old_enabled, new_users, enabled),
        new_users,
        prior_pending=prior_sync.get("pending_commands"),
    )
    running, status_error = probe_instance_running(path)
    failures: List[dict] = []
    restart_cmds: List[dict] = []
    if commands and running is True:
        failures, restart_cmds = user_sync.run_bedrock_commands(path, commands)

    allowlist_toggled = enabled != old_enabled
    prior_restart_only = bool(prior_sync.get("restart_only"))
    restart_only = bool(running is not False and (prior_restart_only or allowlist_toggled or bool(restart_cmds)))
    restart_reason = user_sync.merge_restart_reasons(
        prior_sync.get("restart_reason") if prior_restart_only else None,
        "Allowlist and operators saved. Restart the server to apply the allowlist on/off change." if allowlist_toggled else None,
        "Offline Bedrock operator changes require a server restart to apply." if restart_cmds else None,
    )
    keep_removals = running is None or bool(failures) or restart_only
    sync_state = user_sync.build_sync_state(
        running=running,
        failures=failures,
        restart_only=restart_only,
        restart_reason=restart_reason,
        is_bedrock=True,
        removed_op_xuids=removed_xuids if keep_removals else [],
        removed_allowlist_names=removed_allowlist_names if keep_removals else [],
        pending_commands=commands if running is None else [],
        status_error=status_error,
    )
    save_instance_meta(path, {user_sync.META_KEY: user_sync.meta_value(sync_state)})

    if response:
        response.headers["X-Whitelist-Enabled"] = "true" if enabled else "false"
    return {
        "message": sync_state["summary"],
        "whitelist_enabled": enabled,
        "environment": env_updates,
        "restart_required": sync_state["restart_required"],
        "live_sync": sync_state,
    }


@app.get("/api/instances/{instance_id}/users/sync")
def get_instance_users_sync(instance_id: str):
    """Report whether saved player permissions are synced live or still pending retry/restart (#224)."""
    path = get_instance_path(instance_id)
    env = read_compose_env(path)
    is_br = bedrock.is_bedrock(env.get("TYPE"))
    running, status_error = probe_instance_running(path)
    pending = get_instance_meta(path).get(user_sync.META_KEY)
    prior = pending if isinstance(pending, dict) else {}
    if running is None:
        return user_sync.build_sync_state(
            running=None,
            failures=[],
            restart_only=bool(prior.get("restart_only")),
            restart_reason=prior.get("restart_reason"),
            is_bedrock=is_br,
            removed_op_xuids=prior.get("removed_op_xuids") or [],
            removed_op_names=prior.get("removed_op_names") or [],
            removed_whitelist_names=prior.get("removed_whitelist_names") or [],
            removed_allowlist_names=prior.get("removed_allowlist_names") or [],
            pending_commands=prior.get("pending_commands") or [],
            status_error=status_error,
        )
    if running is False:
        return user_sync.build_sync_state(running=False, failures=[], is_bedrock=is_br)
    if prior.get("status") in (user_sync.STATUS_PENDING_RETRY, user_sync.STATUS_RESTART_REQUIRED):
        return prior
    return user_sync.build_sync_state(running=True, failures=[], is_bedrock=is_br)


@app.post("/api/instances/{instance_id}/users/sync")
@one_player_change_at_a_time
def reconcile_instance_users_sync(instance_id: str):
    """Safely retry live permission synchronization and reconcile access files from users.json (#224)."""
    path = get_instance_path(instance_id)
    env = read_compose_env(path)
    is_br = bedrock.is_bedrock(env.get("TYPE"))
    data_dir = os.path.join(path, "data")
    os.makedirs(data_dir, exist_ok=True)
    prior_sync = get_instance_meta(path).get(user_sync.META_KEY) or {}
    removed_xuids = prior_sync.get("removed_op_xuids") or []
    removed_op_names = _pending_java_removed_ops(prior_sync)
    removed_wl_names = prior_sync.get("removed_whitelist_names") or []
    removed_al_names = prior_sync.get("removed_allowlist_names") or []
    running, status_error = probe_instance_running(path)

    if is_br:
        users, enabled = get_bedrock_users(path, env)
        bedrock_users.write_access_files(data_dir, users, users, removed_xuids=removed_xuids)
        if running is None:
            sync_state = user_sync.build_sync_state(
                running=None,
                failures=[],
                restart_only=bool(prior_sync.get("restart_only")),
                restart_reason=prior_sync.get("restart_reason"),
                is_bedrock=True,
                removed_op_xuids=removed_xuids,
                removed_allowlist_names=removed_al_names,
                pending_commands=prior_sync.get("pending_commands") or [],
                status_error=status_error,
            )
            save_instance_meta(path, {user_sync.META_KEY: user_sync.meta_value(sync_state)})
            return {"message": sync_state["summary"], "restart_required": sync_state["restart_required"], "live_sync": sync_state}
        if running is False:
            sync_state = user_sync.build_sync_state(running=False, failures=[], is_bedrock=True)
            save_instance_meta(path, {user_sync.META_KEY: None})
            return {"message": sync_state["summary"], "restart_required": False, "live_sync": sync_state}
        commands = user_sync.bedrock_commands_for_reconcile(users, prior_pending=prior_sync.get("pending_commands"))
        failures, restart_cmds = user_sync.run_bedrock_commands(path, commands) if commands else ([], [])
        prior_restart_only = bool(prior_sync.get("restart_only"))
        restart_only = prior_restart_only or bool(restart_cmds)
        restart_reason = user_sync.merge_restart_reasons(
            prior_sync.get("restart_reason") if prior_restart_only else None,
            "Offline Bedrock operator changes require a server restart to apply." if restart_cmds else None,
        )
        keep_removals = bool(failures) or restart_only
        sync_state = user_sync.build_sync_state(
            running=True,
            failures=failures,
            restart_only=restart_only,
            restart_reason=restart_reason,
            is_bedrock=True,
            removed_op_xuids=removed_xuids if keep_removals else [],
            removed_allowlist_names=removed_al_names if keep_removals else [],
        )
        save_instance_meta(path, {user_sync.META_KEY: user_sync.meta_value(sync_state)})
        return {
            "message": sync_state["summary"],
            "restart_required": sync_state["restart_required"],
            "live_sync": sync_state,
        }

    users, wl_enabled = get_instance_users_internal(instance_id)
    _reconcile_java_access_files(
        data_dir,
        users,
        removed_op_names=removed_op_names,
        removed_whitelist_names=removed_wl_names,
        server_type=env.get("TYPE"),
    )
    if running is None:
        sync_state = user_sync.build_sync_state(
            running=None,
            failures=[],
            restart_only=bool(prior_sync.get("restart_only")),
            restart_reason=prior_sync.get("restart_reason"),
            removed_op_names=removed_op_names,
            removed_whitelist_names=removed_wl_names,
            pending_commands=prior_sync.get("pending_commands") or [],
            status_error=status_error,
        )
        save_instance_meta(path, {user_sync.META_KEY: user_sync.meta_value(sync_state)})
        return {"message": sync_state["summary"], "restart_required": sync_state["restart_required"], "live_sync": sync_state}
    if running is False:
        sync_state = user_sync.build_sync_state(running=False, failures=[])
        save_instance_meta(path, {user_sync.META_KEY: None})
        return {"message": sync_state["summary"], "restart_required": False, "live_sync": sync_state}

    commands = user_sync.java_commands_for_reconcile(
        users,
        wl_enabled,
        prior_pending=prior_sync.get("pending_commands"),
    )
    failures = user_sync.run_java_commands(path, commands) if commands else []
    prior_restart_only = bool(prior_sync.get("restart_only"))
    keep_removals = bool(failures) or prior_restart_only
    sync_state = user_sync.build_sync_state(
        running=True,
        failures=failures,
        restart_only=prior_restart_only,
        restart_reason=prior_sync.get("restart_reason") if prior_restart_only else None,
        removed_op_names=removed_op_names if keep_removals else [],
        removed_whitelist_names=removed_wl_names if keep_removals else [],
    )
    save_instance_meta(path, {user_sync.META_KEY: user_sync.meta_value(sync_state)})
    return {
        "message": sync_state["summary"],
        "restart_required": sync_state["restart_required"],
        "live_sync": sync_state,
    }


# ==========================================
# Legacy Access Control Whitelist Deprecated Endpoints
# ==========================================
@app.get("/api/instances/{instance_id}/whitelist")
@app.get("/api/instances/{instance_id}/access-control/whitelist")
def get_legacy_whitelist(instance_id: str, response: Response):
    response.headers["Deprecation"] = "true"
    response.headers["X-Deprecated"] = "This endpoint is deprecated. Use /api/instances/{instance_id}/users instead."
    users, _ = get_instance_users_internal(instance_id)
    return [u for u in users if u.get("whitelisted", True) and u.get("active", True)]


@app.put("/api/instances/{instance_id}/whitelist")
@app.post("/api/instances/{instance_id}/whitelist")
@one_player_change_at_a_time
def update_legacy_whitelist(instance_id: str, legacy_users: List[Union[str, dict]], response: Response):
    response.headers["Deprecation"] = "true"
    response.headers["X-Deprecated"] = "This endpoint is deprecated. Use /api/instances/{instance_id}/users instead."
    current_users, wl_enabled = get_instance_users_internal(instance_id)
    current_map = {u["name"].lower(): u for u in current_users}
    for item in legacy_users:
        name = item if isinstance(item, str) else item.get("name")
        if not name:
            continue
        key = name.lower()
        if key in current_map:
            current_map[key]["whitelisted"] = True
            current_map[key]["active"] = True
        else:
            current_map[key] = {
                "name": name,
                "uuid": None if isinstance(item, str) else item.get("uuid"),
                "level": 0,
                "is_op": False,
                "whitelisted": True,
                "active": True
            }
    user_models = [WhitelistUser(**u) for u in current_map.values()]
    result = update_instance_users(instance_id, user_models, whitelist_enabled=wl_enabled)
    live_sync = result.get("live_sync") or {}
    return {
        "message": live_sync.get("summary") or result.get("message") or "Legacy whitelist migrated and updated in User Management",
        "users": list(current_map.values()),
        "restart_required": bool(result.get("restart_required")),
        "live_sync": live_sync,
    }


@app.delete("/api/instances/{instance_id}/whitelist/{user_name}")
@one_player_change_at_a_time
def delete_legacy_whitelist_user(instance_id: str, user_name: str, response: Response):
    response.headers["Deprecation"] = "true"
    response.headers["X-Deprecated"] = "This endpoint is deprecated. Use /api/instances/{instance_id}/users instead."
    current_users, wl_enabled = get_instance_users_internal(instance_id)
    updated = []
    for u in current_users:
        if u["name"].lower() == user_name.lower():
            u["whitelisted"] = False
        updated.append(WhitelistUser(**u))
    result = update_instance_users(instance_id, updated, whitelist_enabled=wl_enabled)
    live_sync = result.get("live_sync") or {}
    return {
        "message": live_sync.get("summary") or result.get("message") or f"User {user_name} unwhitelisted in User Management",
        "restart_required": bool(result.get("restart_required")),
        "live_sync": live_sync,
    }


@app.get("/api/instances/{instance_id}/access/check")
def check_access_endpoint(instance_id: str, username: str):
    return check_instance_user_access(instance_id, username)

ALLOWED_ICON_FORMATS = {"PNG", "JPEG", "WEBP", "GIF", "BMP", "ICO"}


def canonicalize_icon_png(raw_bytes: bytes) -> bytes:
    """Validate and decode an uploaded image into a canonical 64x64 RGBA PNG (#223).

    Delegates to content_limits.decode_icon_png so allowed image decoders, pre-ICO
    header/dimension checks, pixel limits, and full decode validation apply uniformly.
    Raises HTTPException(400/413) on empty, oversized, unsupported, malformed, or
    decompression-bomb inputs so callers never overwrite existing icons with raw bytes.
    """
    try:
        return content_limits.decode_icon_png(raw_bytes, size=(64, 64), label="Icon")
    except content_limits.ContentLimitError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e


def _atomic_write_icon_file(target_path: str, payload: bytes) -> None:
    tmp_path = content_limits._part_path(target_path)
    try:
        with open_for_write(tmp_path) as out:
            out.write(payload)
        if os.path.islink(target_path):
            raise HTTPException(status_code=400, detail="Refusing to overwrite a symlinked icon path.")
        os.replace(tmp_path, target_path)
        tmp_path = None
    finally:
        content_limits._cleanup_quietly(tmp_path)


# A server's icon is two files. Uploading and removing it at once must not leave only one of them (#65).
_icon_files = threading.Lock()

def write_instance_icons(path: str, png_bytes: bytes) -> None:
    with _icon_files:
        _write_instance_icons(path, png_bytes)

def _write_instance_icons(path: str, png_bytes: bytes) -> None:
    """Atomically write validated canonical PNG bytes to icon.png and data/server-icon.png (#223).

    Stages both temp files before replacing either target, rejects symlinks, and restores
    the previous icon.png if replacing data/server-icon.png fails so prior files stay intact.
    """
    icon_path = os.path.join(path, "icon.png")
    data_dir = os.path.join(path, "data")
    if os.path.islink(data_dir):
        raise HTTPException(status_code=400, detail="Refusing to overwrite a symlinked icon path.")
    os.makedirs(data_dir, exist_ok=True)
    mc_icon_path = os.path.join(data_dir, "server-icon.png")

    # Reject symlinks up front so neither icon is half-replaced (#221, #223)
    if os.path.islink(icon_path) or os.path.islink(mc_icon_path):
        raise HTTPException(status_code=400, detail="Refusing to overwrite a symlinked icon path.")

    prior_ui: Optional[bytes] = None
    if os.path.isfile(icon_path) and not os.path.islink(icon_path):
        try:
            with open(icon_path, "rb") as f:
                prior_ui = f.read()
        except OSError:
            prior_ui = None

    tmp_ui = content_limits._part_path(icon_path)
    tmp_mc = content_limits._part_path(mc_icon_path)
    ui_replaced = False
    try:
        with open_for_write(tmp_ui) as out:
            out.write(png_bytes)
        with open_for_write(tmp_mc) as out:
            out.write(png_bytes)

        if os.path.islink(icon_path) or os.path.islink(mc_icon_path):
            raise HTTPException(status_code=400, detail="Refusing to overwrite a symlinked icon path.")

        os.replace(tmp_ui, icon_path)
        tmp_ui = None
        ui_replaced = True

        if os.path.islink(mc_icon_path):
            raise HTTPException(status_code=400, detail="Refusing to overwrite a symlinked icon path.")
        os.replace(tmp_mc, mc_icon_path)
        tmp_mc = None
    except BaseException:
        if ui_replaced:
            try:
                if prior_ui is not None:
                    _atomic_write_icon_file(icon_path, prior_ui)
                elif os.path.lexists(icon_path) and not os.path.islink(icon_path):
                    os.remove(icon_path)
            except Exception as rollback_err:
                print(f"Warning: couldn't roll back icon.png after write failure: {rollback_err}")
        raise
    finally:
        content_limits._cleanup_quietly(tmp_ui)
        content_limits._cleanup_quietly(tmp_mc)


@app.post("/api/instances/{instance_id}/icon")
async def upload_icon(instance_id: str, file: UploadFile = File(...)):
    """Upload an icon for the instance. Validates and canonicalizes to 64x64 PNG before replacing."""
    path = get_instance_path(instance_id)

    # Read in bounded chunks so oversized uploads fail before buffering unbounded memory
    chunks = []
    total = 0
    while True:
        chunk = await file.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > content_limits.MAX_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail="Icon file is too large (maximum 5 MB).")
        chunks.append(chunk)

    try:
        canonical_png = await content_limits.run_bounded(
            canonicalize_icon_png, b"".join(chunks), timeout=content_limits.DEFAULT_IMAGE_DEADLINE
        )
    except content_limits.ContentLimitError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    write_instance_icons(path, canonical_png)

    return {"message": "Icon updated", "icon_url": f"/api/instances/{instance_id}/icon"}

@app.get("/api/instances/{instance_id}/icon")
def get_icon(instance_id: str):
    """Get the instance icon as canonical image/png with nosniff."""
    path = get_instance_path(instance_id)
    icon_path = os.path.join(path, "icon.png")
    if os.path.exists(icon_path) and not os.path.islink(icon_path):
        return FileResponse(
            icon_path,
            media_type="image/png",
            headers={"X-Content-Type-Options": "nosniff"},
        )
    raise HTTPException(status_code=404, detail="Icon not found")

@app.delete("/api/instances/{instance_id}/icon")
def remove_icon(instance_id: str):
    """Go back to Minecraft's default icon."""
    path = get_instance_path(instance_id)
    data_dir = os.path.join(path, "data")
    if os.path.islink(data_dir):
        raise HTTPException(status_code=400, detail="The server's data folder is a link, so its icon can't be removed.")
    with _icon_files:
        for icon in (os.path.join(data_dir, "server-icon.png"), os.path.join(path, "icon.png")):
            # Of a link, this removes only the link
            with contextlib.suppress(FileNotFoundError):
                os.remove(icon)
    return {"message": "Icon removed"}

DEFAULT_SETTINGS = {
    "theme": "Dark",
    "defaultPort": "25565",
    "defaultLoader": "VANILLA",
    "defaultMemory": "1G",
    "autoRefresh": True,
    "showSnapshots": False,
    "defaultWhitelistEnabled": False,
    "defaultWhitelistUsers": [],
    "dockerSocket": "/var/run/docker.sock",
    "backupsPath": "",
    # The IP Bedrock players are told to connect to; empty means the public IP (#176)
    "bedrockAddress": "",
    # What players on the same network connect to. Empty: the address the dashboard is opened with.
    "lanAddress": "",
    # "instance" (Prism Launcher style) or "console" (console on the main page) (#210)
    "layout": "instance"
}

def get_backup_root() -> Optional[str]:
    """Global backup folder from settings; empty means backups stay inside each instance."""
    root = (get_settings().get("backupsPath") or "").strip()
    return root if root and os.path.isabs(root) else None

backups.set_backup_root_provider(get_backup_root)

@app.get("/api/health")
def health():
    """Cheap liveness check the dashboard polls to notice a lost connection."""
    return {"ok": True}

HOST_NAME_RE = re.compile(r"(?=.{1,253}\Z)[A-Za-z0-9_]([A-Za-z0-9_-]{0,62})(\.[A-Za-z0-9_]([A-Za-z0-9_-]{0,62}))*")

def lan_address(value: Any) -> str:
    """The LAN Address setting, checked: an IP address or a host name that other computers can use."""
    address = str(value or "").strip().removeprefix("[").removesuffix("]")
    if not address:
        return ""
    try:
        ip = ipaddress.ip_address(address)
        usable = not (ip.is_loopback or ip.is_unspecified)
    except ValueError:
        # Four numbers that aren't an address are a typo
        usable = bool(HOST_NAME_RE.fullmatch(address)) and not re.fullmatch(r"[0-9.]+", address) \
            and not re.fullmatch(r"(.*\.)?localhost", address.lower())
    if not usable:
        raise HTTPException(status_code=400, detail="LAN address must be an IP address, like 192.168.1.20, or a name, "
                                                    "like minecraft.local, that other devices on your network can use. Leave out the port.")
    return address

# What the dashboard needs of the settings to show servers. The rest is about new servers and Isopod itself.
MEMBER_SETTINGS = ("theme", "autoRefresh", "showSnapshots", "layout", "bedrockAddress", "lanAddress")

@app.get("/api/settings")
def shown_settings():
    settings = get_settings()
    return settings if access.current_user().is_admin else {key: settings[key] for key in MEMBER_SETTINGS}

def get_settings():
    return {**DEFAULT_SETTINGS, **(state_files.read(get_settings_path()) or {})}

@app.put("/api/settings")
def update_settings(new_settings: Dict[str, Any]):
    backups_path = (new_settings.get("backupsPath") or "").strip()
    if backups_path and not os.path.isabs(backups_path):
        raise HTTPException(status_code=400, detail="Backup folder must be an absolute path.")
    if backups_path and os.path.isdir(SERVERS_DIR) and trash.server_around(SERVERS_DIR, backups_path):
        raise HTTPException(status_code=400, detail="The backup folder can't be inside a server's folder. The server could change it, and deleting the server would remove it.")
    bedrock_address = str(new_settings.get("bedrockAddress") or "").strip()
    if bedrock_address and not bedrock.valid_address(bedrock_address):
        raise HTTPException(status_code=400, detail="Bedrock address must be an IP address, like 192.168.1.20, or empty to use the public IP.")
    if "lanAddress" in new_settings:
        new_settings["lanAddress"] = lan_address(new_settings["lanAddress"])
    if new_settings.get("layout", "instance") not in ("instance", "console"):
        raise HTTPException(status_code=400, detail="Layout must be instance or console.")
    if "bedrockAddress" in new_settings:
        new_settings["bedrockAddress"] = bedrock_address
    os.makedirs(SERVERS_DIR, exist_ok=True)
    before, old_root = state_files.read(get_settings_path()) or {}, get_backup_root()
    state_files.update(get_settings_path(), lambda _: new_settings, indent=4)
    # From here on, a backup folder that's missing is one that isn't connected
    root = get_backup_root()
    if root and root != old_root:
        try:
            os.makedirs(root, exist_ok=True)
        except OSError as e:
            state_files.update(get_settings_path(), lambda _: before, indent=4)
            raise HTTPException(status_code=400, detail=f"Couldn't create the backup folder: {e.strerror or e}.")
    return {"message": "Settings updated"}

def _hostname_servers() -> List[hostname_proxy.Server]:
    """The Java servers, with what players can enter to reach each."""
    found = []
    for instance in list_instances():
        try:
            config = get_config(instance.id)
            is_bedrock_server = bedrock.is_bedrock(env_as_dict(config["environment"]).get("TYPE"))
        except (HTTPException, OSError, UnicodeDecodeError, yaml.YAMLError, AttributeError, TypeError, ValueError, LookupError):
            # Someone edited its Compose file. The other servers still need their players.
            continue
        if not is_bedrock_server:
            found.append(hostname_proxy.Server(
                id=instance.id, name=instance.name, port=config.get("port"), **hostname_proxy.read_meta(get_instance_meta(instance.path))))
    return found


hostnames = hostname_proxy.HostnameProxy(lambda: SERVERS_DIR, get_docker_client, _hostname_servers)
# Set when something changed, so it doesn't wait for the next round
_hostnames_changed = asyncio.Event()


def hostnames_changed() -> None:
    if _main_loop is not None:
        _main_loop.call_soon_threadsafe(_hostnames_changed.set)


async def hostname_proxy_loop():
    while True:
        _hostnames_changed.clear()
        await asyncio.to_thread(hostnames.sync)
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(_hostnames_changed.wait(), hostname_proxy.SYNC_SECONDS)


class HostnameProxyRequest(BaseModel):
    enabled: bool
    port: int = hostname_proxy.DEFAULT_PORT
    # The server for players who enter another address, or None to turn them away
    default_server: Optional[str] = None


@app.get("/api/settings/hostnames")
def get_hostname_proxy() -> dict:
    servers = sorted(_hostname_servers(), key=lambda s: s.name.lower())
    routed = hostname_proxy.routed(servers)
    default = hostname_proxy.default_server(servers)
    low, high = port_limits(False)
    return {
        **hostnames.settings(), "min": low, "max": high, "status": hostnames.status(), "problem": hostnames.problem,
        "default_server": default.id if default else None,
        "servers": [{"id": s.id, "name": s.name, "port": s.port, "hostname": s.hostname, "on": s.on,
                     # Another server has the same hostname, such as after restoring a deleted one
                     "conflict": s.on and routed.get(s.hostname) != s} for s in servers],
    }


@app.put("/api/settings/hostnames")
def save_hostname_proxy(req: HostnameProxyRequest) -> dict:
    low, high = port_limits(False)
    if not low <= req.port <= high:
        raise HTTPException(status_code=400, detail=f"Port must be between {low} and {high}.")
    # No new server can take the port in between
    with _publishing:
        servers = _hostname_servers()
        if req.default_server is not None and not any(s.id == req.default_server for s in servers):
            raise HTTPException(status_code=404, detail="That server doesn't exist anymore.")
        if req.enabled and req.port in servers_host_ports():
            name = next((s.name for s in servers if s.port == req.port), "Another server")
            raise HTTPException(status_code=409, detail=f"{name} uses port {req.port}. Give it another port in Edit → Configuration first.")
        hostnames.save(req.enabled, req.port)
        for server in servers:
            if server.default != (server.id == req.default_server):
                _change_hostname(server.id, {"default": server.id == req.default_server})
    hostnames_changed()
    return get_hostname_proxy()


def _change_hostname(instance_id: str, changes: dict) -> None:
    change_instance_meta(get_instance_path(instance_id), lambda meta: {
        hostname_proxy.META_KEY: {**hostname_proxy.read_meta(meta), **changes}})


class HostnameRequest(BaseModel):
    on: bool
    hostname: str = ""


@app.get("/api/instances/{instance_id}/hostname")
def get_server_hostname(instance_id: str) -> dict:
    mine = hostname_proxy.read_meta(get_instance_meta(get_instance_path(instance_id)))
    return {"on": mine["on"], "hostname": mine["hostname"], "status": hostnames.status(), "port": hostnames.settings()["port"]}


@app.put("/api/instances/{instance_id}/hostname")
def save_server_hostname(instance_id: str, req: HostnameRequest) -> dict:
    path = get_instance_path(instance_id)
    if bedrock.is_bedrock(read_compose_env(path).get("TYPE")):
        raise HTTPException(status_code=400, detail="Bedrock players can only connect with an address and port.")
    try:
        hostname = hostname_proxy.clean_hostname(req.hostname)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if req.on and not hostname:
        raise HTTPException(status_code=400, detail="Enter the hostname players use, like smp.example.com.")
    # Nor can a deleted server come back with it in between
    with _publishing:
        unchanged = hostname == hostname_proxy.read_meta(get_instance_meta(path))["hostname"]
        if hostname and not (unchanged and not req.on) and any(s.hostname == hostname and s.id != instance_id for s in _hostname_servers()):
            raise HTTPException(status_code=409, detail=f"Another server already has the hostname {hostname}.")
        _change_hostname(instance_id, {"on": req.on, "hostname": hostname})
    hostnames_changed()
    return get_server_hostname(instance_id)


class CurseForgeKeyRequest(BaseModel):
    key: str


@app.get("/api/settings/curseforge")
def get_curseforge_key_status():
    """Whether a CurseForge API key is set and where from. Never the key itself (#178)."""
    return cf_key_store.status()


@app.put("/api/settings/curseforge")
async def save_curseforge_key(req: CurseForgeKeyRequest):
    key = curseforge_key.normalize(req.key)
    try:
        curseforge_key.validate_format(key)
        await curseforge_key.check(key)
    except curseforge_key.CurseForgeKeyError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))
    cf_key_store.save(key)
    return cf_key_store.status()


@app.delete("/api/settings/curseforge")
def remove_curseforge_key():
    cf_key_store.remove()
    return cf_key_store.status()


# Meta & Mod Proxy Endpoints
VERSION_MANIFEST_URL = "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"
cached_versions = {"time": 0, "data": None}
# Cache for mod metadata to avoid hitting APIs too hard
mod_metadata_cache = {} 
public_address = PublicAddress()

async def get_public_ipv4() -> Optional[str]:
    """The public IPv4 address, or None if it can't be looked up."""
    return (await public_address.get()).ipv4


def bedrock_address_setting() -> Optional[str]:
    custom = str(get_settings().get("bedrockAddress") or "").strip()
    return custom if custom and bedrock.valid_address(custom) else None


async def bedrock_advertise_address() -> Optional[str]:
    """The IP Bedrock servers tell players to connect to: the Bedrock Address setting, else the public IPv4."""
    return bedrock_address_setting() or await get_public_ipv4()


@app.get("/api/meta/versions")
async def get_mc_versions():
    global cached_versions
    now = time.time()
    if cached_versions["data"] and (now - cached_versions["time"] < 3600):
        return cached_versions["data"]
        
    try:
        async with httpx.AsyncClient() as client:
            res = await client.get(VERSION_MANIFEST_URL)
        data = res.json()
        release = data["latest"]["release"]
        listed = data["versions"]
        if (res.status_code != 200 or not isinstance(release, str) or not release or not isinstance(listed, list) or not listed
                or not all(isinstance(v, dict) and isinstance(v.get("id"), str) for v in listed)):
            raise ValueError(f"unexpected answer ({res.status_code})")
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        print(f"Couldn't load the Minecraft version list: {type(e).__name__}: {e}")
        if cached_versions["data"]:
            return cached_versions["data"]
        raise HTTPException(status_code=502, detail="Couldn't load the list of Minecraft versions.") from e
    cached_versions = {"time": now, "data": data}
    return data


async def real_mc_version(version, server_type: Optional[str] = None) -> str:
    """The version to look for on Modrinth and CurseForge, which don't know "latest" (#357). That's the newest one
    the server's software has, which can be behind Minecraft (#371). "" for any version: for snapshots, which hardly
    any project lists, and when the newest release can't be looked up."""
    version = str(version or "").strip()
    if version.lower() in ("", "undefined", "snapshot"):
        return ""
    if version.lower() != "latest":
        return version
    if hybrids.get(server_type):
        return hybrids.real_version(server_type, version)
    if pumpkin.is_pumpkin(server_type):
        return next(iter(server_hardening.PUMPKIN_RELEASES))
    newest = await server_versions.newest(server_type)
    if newest:
        return newest
    try:
        return (await asyncio.wait_for(get_mc_versions(), 10))["latest"]["release"]
    except Exception as e:
        print(f"Couldn't look up the newest Minecraft release: {type(e).__name__}")
        return ""

@app.get("/api/meta/latest")
async def get_latest_version(loader: str = "") -> dict:
    """The Minecraft version a server of this type runs on `latest`, or "" if nobody knows."""
    return {"version": await real_mc_version("latest", loader)}

@app.get("/api/meta/loaders/{loader}")
async def get_loader_versions(loader: str, mc_version: Optional[str] = None, game_version: Optional[str] = None):
    """Fetch available versions for a specific mod loader, optionally filtered by MC version."""
    loader = loader.lower()
    mc_version = url_segment(mc_version or game_version, "Minecraft version")
    if pumpkin.is_pumpkin(loader):
        return [{"id": release, "stable": False, "minecraft": version} for version, release in server_hardening.PUMPKIN_RELEASES.items()]
    print(f"DEBUG: Fetching {loader} versions for MC={mc_version}")
    headers = {"User-Agent": "Isopod-Server-Manager/1.0 (https://github.com/Isopod-Project/Isopod)"}
    try:
        async with httpx.AsyncClient(headers=headers, follow_redirects=True, timeout=10.0) as client:
            if loader == "fabric":
                url = f"https://meta.fabricmc.net/v2/versions/loader"
                if mc_version and mc_version != "latest":
                    url = f"https://meta.fabricmc.net/v2/versions/loader/{mc_version}"
                print(f"DEBUG: Fetching Fabric from {url}")
                res = await client.get(url)
                data = res.json()
                if mc_version and mc_version != "latest":
                    return [{"id": v["loader"]["version"], "stable": v["loader"]["stable"]} for v in data]
                else:
                    return [{"id": v["version"], "stable": v["stable"]} for v in data]

            elif loader == "quilt":
                url = f"https://meta.quiltmc.org/v3/versions/loader"
                if mc_version and mc_version != "latest":
                    url = f"https://meta.quiltmc.org/v3/versions/loader/{mc_version}"
                print(f"DEBUG: Fetching Quilt from {url}")
                try:
                    res = await client.get(url)
                    if res.is_success:
                        data = res.json()
                        if mc_version and mc_version != "latest":
                            return [{"id": v["loader"]["version"], "stable": "-" not in v["loader"]["version"]} for v in data]
                        else:
                            return [{"id": v["version"], "stable": "-" not in v["version"]} for v in data]
                except Exception as qe:
                    print(f"DEBUG: Quilt meta fetch failed ({qe}), trying Prism meta fallback")
                # Fallback to Prism Launcher meta
                try:
                    prism_res = await client.get("https://meta.prismlauncher.org/v1/org.quiltmc.quilt-loader/index.json")
                    if prism_res.is_success:
                        pdata = prism_res.json()
                        return [{"id": v["version"], "stable": v.get("type") == "release"} for v in pdata.get("versions", [])]
                except Exception:
                    pass
                return []

            elif loader == "forge":
                # Primary source: Prism Launcher meta (reliable, pre-filtered with Minecraft version dependencies)
                try:
                    res = await client.get("https://meta.prismlauncher.org/v1/net.minecraftforge/index.json")
                    if res.is_success:
                        data = res.json()
                        versions = data.get("versions", [])
                        if mc_version and mc_version != "latest":
                            matching = [
                                {"id": v["version"], "stable": v.get("recommended", False)}
                                for v in versions
                                if any(req.get("equals") == mc_version for req in v.get("requires", []))
                            ]
                            if matching:
                                return matching
                        else:
                            return [{"id": v["version"], "stable": v.get("recommended", False)} for v in versions[:100]]
                except Exception as fe:
                    print(f"DEBUG: Prism meta fetch for Forge failed ({fe}), trying BMCLAPI fallback")

                # Fallback: BMCLAPI
                url = f"https://bmclapi2.bangbang93.com/forge/minecraft/{mc_version}" if mc_version and mc_version != "latest" else "https://bmclapi2.bangbang93.com/forge/promotions"
                res = await client.get(url)
                if res.is_success:
                    data = res.json()
                    if mc_version and mc_version != "latest" and isinstance(data, list):
                        return [{"id": v["version"], "stable": v.get("type") == "recommended"} for v in reversed(data)]
                    elif isinstance(data, dict):
                        promos = data.get("promos", {})
                        return [{"id": v, "name": k, "stable": "recommended" in k} for k, v in promos.items()]
                return []

            elif loader == "neoforge":
                # Primary source: Prism Launcher meta
                try:
                    res = await client.get("https://meta.prismlauncher.org/v1/net.neoforged/index.json")
                    if res.is_success:
                        data = res.json()
                        versions = data.get("versions", [])
                        if mc_version and mc_version != "latest":
                            matching = [
                                {"id": v["version"], "stable": v.get("recommended", False) or v.get("type") == "release"}
                                for v in versions
                                if any(req.get("equals") == mc_version for req in v.get("requires", []))
                            ]
                            if matching:
                                return matching
                        else:
                            return [{"id": v["version"], "stable": v.get("type") == "release"} for v in versions[:100]]
                except Exception as ne:
                    print(f"DEBUG: Prism meta fetch for NeoForge failed ({ne}), trying BMCLAPI fallback")

                # Fallback: BMCLAPI
                url = f"https://bmclapi2.bangbang93.com/neoforge/list/{mc_version}" if mc_version and mc_version != "latest" else "https://bmclapi2.bangbang93.com/neoforge/list"
                res = await client.get(url)
                if res.is_success:
                    data = res.json()
                    if isinstance(data, list):
                        return [{"id": v.get("version", v.get("rawVersion")), "stable": True} for v in reversed(data)]
                return []

            elif loader in ("paper", "folia"):
                target_ver = mc_version
                if not target_ver or target_ver == "latest":
                    # The project lists its versions newest first
                    try:
                        p_res = await client.get(f"https://fill.papermc.io/v3/projects/{loader}")
                        if p_res.is_success:
                            all_vers = [v for v_list in p_res.json().get("versions", {}).values() for v in v_list]
                            if all_vers:
                                target_ver = all_vers[0]
                    except Exception:
                        target_ver = "1.20.1"

                url = f"https://fill.papermc.io/v3/projects/{loader}/versions/{target_ver}/builds"
                print(f"DEBUG: Fetching {loader} from {url}")
                res = await client.get(url)
                if res.is_success:
                    builds_data = res.json()
                    if isinstance(builds_data, list):
                        return [{"id": str(b["id"]), "stable": b.get("channel", "STABLE") == "STABLE"} for b in builds_data]
                # Folia only has builds for some versions; offering "latest" would fail at start
                return [] if loader == "folia" else [{"id": "latest", "stable": True}]

            elif loader == "purpur":
                target_ver = mc_version
                if not target_ver or target_ver == "latest":
                    p_res = await client.get("https://api.purpurmc.org/v2/purpur")
                    if not p_res.is_success:
                        return []
                    target_ver = p_res.json().get("metadata", {}).get("current")
                res = await client.get(f"https://api.purpurmc.org/v2/purpur/{target_ver}")
                if res.is_success:
                    builds = res.json().get("builds", {}).get("all", [])
                    # Oldest first in the API; newest first here like the other loaders
                    return [{"id": str(b), "stable": True} for b in reversed(builds)]
                return []

            elif loader == "spigot":
                # Each version has one Spigot, so there's nothing to pick. An empty list means this version can't be
                # built, or Spigot doesn't have it: a new one can take some days, and snapshots never come.
                if spigot.java_tag(mc_version) is None:
                    return []
                target_ver = await real_mc_version(mc_version or "latest", loader)
                try:
                    if target_ver and (await client.get(spigot.VERSIONS_URL.format(version=target_ver))).status_code == 404:
                        return []
                except httpx.HTTPError as e:
                    print(f"Couldn't check whether there's a Spigot {target_ver}: {type(e).__name__}")
                return [{"id": "latest", "stable": True}]

            elif hybrids.get(loader):
                try:
                    return await hybrids.builds(client, loader, mc_version)
                except httpx.HTTPError as e:
                    # An empty list would mean that this version has none
                    print(f"Couldn't look up the builds of {loader}: {type(e).__name__}")
                    return [{"id": "latest", "stable": True}]

    except Exception as e:
        print(f"DEBUG: Error fetching {loader} versions: {e}")
        return []

    return []

def get_java_tag_for_mc_version(mc_version: str) -> str:
    if not mc_version:
        return "java21"
    
    parts = mc_version.split(".")
    try:
        if len(parts) >= 1:
            major = int(parts[0])
            if major == 1:
                if len(parts) >= 2:
                    minor = int(parts[1])
                    if minor >= 21:
                        return "java21"
                    elif minor >= 20:
                        if len(parts) >= 3 and int(parts[2]) >= 5:
                            return "java21"
                        return "java17"
                    elif minor >= 18:
                        return "java17"
                    elif minor >= 17:
                        return "java17"
                    elif minor == 16:
                        # Forge 1.16.5 before 36.2.26 crashes on Java 8 updates from 8u321 on,
                        # and every 1.16 loader runs on Java 11 (#284)
                        return "java11"
                    else:
                        return "java8"
            else:
                if major >= 25:
                    return "java25"
                elif major >= 21:
                    return "java21"
                elif major >= 17:
                    return "java17"
                else:
                    return "java8"
    except Exception as e:
        print(f"Error parsing MC version '{mc_version}' for Java mapping: {e}")
    
    if "1.21" in mc_version or "1.20.5" in mc_version or "1.20.6" in mc_version or "26." in mc_version:
        return "java21"
    if "1.20" in mc_version or "1.19" in mc_version or "1.18" in mc_version:
        return "java17"
    
    return "java21"

@app.get("/api/mods/modrinth/{project_id}/versions")
async def get_modrinth_project_versions(project_id: str):
    project_id = url_segment(project_id, "project ID")
    url = f"https://api.modrinth.com/v2/project/{project_id}/version"
    try:
        async with httpx.AsyncClient() as client:
            res = await client.get(url)
            if res.status_code == 200:
                versions = res.json()
                results = []
                for v in versions:
                    results.append({
                        "id": v["id"],
                        "version_number": v["version_number"],
                        "name": v["name"],
                        "game_versions": v["game_versions"],
                        "loaders": v["loaders"],
                        "version_type": v["version_type"]
                    })
                return results
            else:
                raise HTTPException(status_code=res.status_code, detail="Failed to fetch Modrinth versions")
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Modrinth API error: {str(e)}")



@app.get("/api/mods/curseforge/{project_id}/versions")
async def get_curseforge_project_versions(project_id: str):
    if not project_id.isdigit():
        raise HTTPException(status_code=400, detail="Invalid CurseForge project ID")
    url = f"{CF_API_BASE}/mods/{project_id}/files"
    try:
        async with httpx.AsyncClient() as client:
            res = await client.get(url, params={"pageSize": 50}, headers=cf_api_headers(), timeout=20.0)
            if res.status_code == 200:
                files = res.json().get("data", [])
                results = []
                for f in files:
                    # Isopod finds those by itself, from the version they belong to
                    if f.get("isServerPack"):
                        continue
                    game_versions = []
                    loaders = []
                    for ver in f.get("gameVersions", []):
                        ver_lower = ver.lower()
                        if ver_lower in ["fabric", "forge", "quilt", "neoforge"]:
                            loaders.append(ver_lower)
                        elif ver and ver[0].isdigit():
                            game_versions.append(ver)
                    
                    results.append({
                        "id": str(f["id"]),
                        "version_number": f.get("displayName", f.get("fileName", "Unknown")),
                        "name": f.get("displayName", f.get("fileName", "Unknown")),
                        "game_versions": game_versions,
                        "loaders": loaders,
                        "version_type": "release" if f.get("releaseType") == 1 else ("beta" if f.get("releaseType") == 2 else "alpha")
                    })
                return results
            else:
                if res.status_code in (401, 403):
                    raise cf_status_error(res)
                raise HTTPException(status_code=res.status_code, detail="Failed to fetch CurseForge versions")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"CurseForge API error: {str(e)}")

MODPACK_SERVER_TYPES = {"modrinth", "auto_curseforge", "curseforge", "ftba", "custom"}

# Plugin server TYPEs -> the Modrinth loader categories whose plugins they can run.
# Purpur is a Paper fork and runs Paper/Spigot/Bukkit plugins; Folia only runs plugins built for it.
PLUGIN_SERVER_LOADERS = {
    "PAPER": ["paper", "spigot", "bukkit"],
    "PURPUR": ["purpur", "paper", "spigot", "bukkit"],
    "SPIGOT": ["spigot", "bukkit"],
    "FOLIA": ["folia"],
}

# Server TYPE -> the itzg variable that pins its loader version or build (Folia's has no underscore).
LOADER_VERSION_ENV = {
    "FABRIC": "FABRIC_LOADER_VERSION",
    "FORGE": "FORGE_VERSION",
    "NEOFORGE": "NEOFORGE_VERSION",
    "QUILT": "QUILT_LOADER_VERSION",
    "PAPER": "PAPER_BUILD",
    "PURPUR": "PURPUR_BUILD",
    "FOLIA": "FOLIABUILD",
    "MOHIST": "MOHIST_BUILD",
    "YOUER": "MOHIST_BUILD",
}

def is_plugin_server(server_type: Optional[str]) -> bool:
    return (server_type or "").upper() in PLUGIN_SERVER_LOADERS

# modrinth.index.json dependency keys -> itzg TYPE loader names
MRPACK_LOADER_DEPENDENCIES = {
    "neoforge": "NEOFORGE",
    "forge": "FORGE",
    "fabric-loader": "FABRIC",
    "quilt-loader": "QUILT",
}

@app.get("/api/mods/search/modrinth")
async def search_modrinth(q: Optional[str] = None, mc_version: Optional[str] = None, loader: Optional[str] = None, class_type: str = "mod", only_server_side: bool = True):
    """class_type "plugin" is for the plugins of a hybrid server. Plugin servers get plugins as their "mod"s."""
    # Handle "undefined" literals from frontend
    q = None if q == "undefined" or not q else q
    mc_version = await real_mc_version(mc_version, loader)
    loader = None if loader == "undefined" or not loader else loader
    # Modpack server types (e.g. TYPE=MODRINTH) aren't Modrinth loader categories and would match 0 hits
    if loader and loader.lower() in MODPACK_SERVER_TYPES:
        loader = None

    # If query is empty, we browse via facets
    query_str = q if q else ""
        
    # Plugin servers run plugins, not mods
    plugin_loaders = PLUGIN_SERVER_LOADERS.get(loader.upper()) if loader and class_type == "mod" else None
    if class_type == "plugin" and hybrids.get(loader):
        plugin_loaders = list(hybrids.get(loader).plugin_loaders)
    if plugin_loaders:
        class_type = "plugin"

    facets = [
        [f"project_type:{class_type}"],
    ]
    if class_type == "datapack":
        # They work with every loader
        loader = None
    if class_type == "mod" or (class_type == "modpack" and only_server_side):
        facets.append(["server_side:required", "server_side:optional"])
    if mc_version:
        facets.append([f"versions:{mc_version}"])
    if plugin_loaders:
        facets.append([f"categories:{c}" for c in plugin_loaders])
    elif loader:
        hybrid = hybrids.get(loader)
        facets.append([f"categories:{(hybrid.mod_loader if hybrid else loader).lower()}"])
        
    url = "https://api.modrinth.com/v2/search"
    params = {
        "query": q,
        "facets": json.dumps(facets),
        "limit": 120
    }
    
    try:
        async with httpx.AsyncClient() as client:
            res = await client.get(url, params=params, timeout=20.0)
        if res.status_code != 200:
            raise HTTPException(status_code=502, detail=f"Modrinth answered with an error ({res.status_code}).")
        hits = res.json()["hits"]
        if not isinstance(hits, list):
            raise ValueError
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        raise HTTPException(status_code=502, detail="Modrinth didn't answer, or its answer couldn't be read.") from e

    results = []
    for item in hits:
        meta_dict = {
            "id": item["slug"], # Using slug as ID for itzg/minecraft-server
            "name": item["title"],
            "summary": item["description"],
            "icon_url": item.get("icon_url"),
            "author": item.get("author", "Unknown"),
            "downloads": item.get("downloads", 0),
            "url": f"https://modrinth.com/{'plugin' if plugin_loaders else 'datapack' if class_type == 'datapack' else 'mod'}/{item['slug']}",
            "categories": item.get("categories", []),
            "provider": "modrinth",
            # As in the metadata of installed mods, which can come from here
            "mc_versions": item.get("versions") or [],
            "is_client_only": item.get("server_side") == "unsupported",
        }
        mod_metadata_cache[item["slug"].lower()] = meta_dict
        if "project_id" in item:
            mod_metadata_cache[item["project_id"].lower()] = meta_dict
        mod_metadata_cache[item["title"].lower()] = meta_dict
        results.append(meta_dict)
    return results


# itzg server TYPE -> CurseForge modLoaderType values whose mods it runs, best match first.
# Quilt runs most Fabric mods; NeoForge runs Forge mods built for 1.20.1.
CF_MOD_LOADER_TYPES = {
    "FORGE": [1],
    "FABRIC": [4],
    "QUILT": [5, 4],
    "NEOFORGE": [6, 1],
    "MOHIST": [1],
    "KETTING": [1],
    "YOUER": [6],
}
CF_CLASS_IDS = {"mod": 6, "modpack": 4471, "resourcepack": 12, "plugin": 5}
CF_RELATION_REQUIRED = 3
# The most required dependencies one install resolves, so a broken dependency chain can't run forever
CF_MAX_DEPENDENCIES = 50

def instance_mod_loader(env: dict) -> str:
    """The server TYPE whose mods an instance runs. Modrinth and Technic modpacks record their loader separately."""
    server_type = (env.get("TYPE") or "VANILLA").strip().upper()
    if server_type == "MODRINTH" or technic.is_pack(env):
        return (env.get("ISOPOD_MODPACK_LOADER") or server_type).strip().upper()
    return server_type

def cf_file_is_client_only(file: dict) -> bool:
    """Tagged for clients and not servers. Many older files have neither tag, which says nothing."""
    tags = file.get("gameVersions") or []
    return "Client" in tags and "Server" not in tags

def cf_project_is_client_only(item: dict) -> bool:
    """A project whose recent files are tagged for clients, with none tagged for servers."""
    files = item.get("latestFiles") or []
    return any(cf_file_is_client_only(f) for f in files) and not any("Server" in (f.get("gameVersions") or []) for f in files)

def cf_project_meta(item: dict) -> dict:
    """A CurseForge project in the shape the mod search returns, cached for the mods list."""
    authors = item.get("authors") or []
    logo = item.get("logo") or {}
    meta = {
        "id": str(item.get("id", "")),
        "slug": item.get("slug") or "",
        "name": item.get("name") or "Unknown Mod",
        "summary": item.get("summary") or "",
        "icon_url": logo.get("thumbnailUrl"),
        "author": authors[0].get("name", "Unknown") if authors else "Unknown",
        "downloads": int(item.get("downloadCount") or 0),
        "url": (item.get("links") or {}).get("websiteUrl") or "",
        "categories": [c.get("name", "").lower() for c in item.get("categories") or []],
        # Some authors block downloads outside the CurseForge app; the API gives no URL for their files
        "downloadable": item.get("allowModDistribution") is not False,
        "provider": "curseforge",
    }
    mod_metadata_cache[meta["id"].lower()] = meta
    if item.get("name"):
        mod_metadata_cache[item["name"].lower()] = meta
    return meta

async def cf_newest_file(client: httpx.AsyncClient, project_id: str, mc_version: str, server_type: str) -> Optional[dict]:
    """The newest file of a CurseForge project that runs on this Minecraft version and server type, or None."""
    files = await cf_matching_files(client, project_id, mc_version, server_type)
    return files[0] if files else None

async def cf_matching_files(client: httpx.AsyncClient, project_id: str, mc_version: str, server_type: str) -> List[dict]:
    """A CurseForge project's files that run on this Minecraft version and server type, newest first. The 50 CurseForge lists first."""
    loader_types = [None] if is_plugin_server(server_type) else CF_MOD_LOADER_TYPES.get(server_type, [None])
    for loader_type in loader_types:
        params = {"pageSize": 50}
        if mc_version:
            params["gameVersion"] = mc_version
        if loader_type:
            params["modLoaderType"] = loader_type
        res = await client.get(f"{CF_API_BASE}/mods/{project_id}/files", params=params, headers=cf_api_headers(), timeout=20.0)
        if res.status_code != 200:
            raise cf_status_error(res, f" for project {project_id}")
        listed = res.json().get("data")
        if not isinstance(listed, list):
            raise HTTPException(status_code=502, detail=f"CurseForge sent an unreadable answer for project {project_id}")
        files = [f for f in listed if not f.get("isServerPack") and not cf_file_is_client_only(f)]
        if files:
            # ISO 8601 timestamps sort as strings
            return sorted(files, key=lambda f: f.get("fileDate") or "", reverse=True)
    return []

async def cf_required_dependencies(client: httpx.AsyncClient, project_id: str, mc_version: str, server_type: str) -> List[str]:
    """Project IDs of every mod project_id needs, directly or through another dependency."""
    found: List[str] = []
    seen = {project_id}
    queue = [project_id]
    while queue and len(found) < CF_MAX_DEPENDENCIES:
        current = queue.pop(0)
        try:
            file = await cf_newest_file(client, current, mc_version, server_type)
        except HTTPException:
            # A dependency CurseForge can't serve is skipped; the mod itself has to resolve
            if current == project_id:
                raise
            continue
        for dep in (file or {}).get("dependencies") or []:
            dep_id = str(dep.get("modId", ""))
            if dep.get("relationType") == CF_RELATION_REQUIRED and dep_id.isdigit() and dep_id not in seen:
                seen.add(dep_id)
                found.append(dep_id)
                queue.append(dep_id)
    if found:
        # Cache their names so the mods list shows them before they're downloaded
        res = await client.post(f"{CF_API_BASE}/mods", json={"modIds": [int(i) for i in found]}, headers=cf_api_headers(), timeout=20.0)
        if res.status_code == 200:
            for item in res.json().get("data") or []:
                cf_project_meta(item)
    return found

@app.get("/api/mods/search/technic")
async def search_technic(q: Optional[str] = None, class_type: str = "modpack"):
    """Modpacks on Technic that have a server pack (#44). It only has modpacks."""
    if class_type != "modpack":
        raise HTTPException(status_code=400, detail="Technic only has modpacks.")
    try:
        return await technic.search((q or "").strip()[:100])
    except technic.TechnicError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e

@app.get("/api/mods/technic/{slug}/versions")
async def get_technic_versions(slug: str):
    """The one version Technic has of a modpack, in the shape of the other version lists. 422 says why Isopod can't install it."""
    try:
        found, version, server_pack = await technic.newest(slug)
    except technic.TechnicError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    return [{"id": version, "version_number": version, "name": f"{found.get('displayName') or slug} {version}", "game_versions": [server_pack.mc_version],
             "loaders": [server_pack.loader.lower()] if server_pack.loader else [], "version_type": "release", "size": server_pack.size}]

@app.get("/api/mods/search/curseforge")
async def search_curseforge(q: Optional[str] = None, mc_version: Optional[str] = None, loader: Optional[str] = None, class_type: str = "mod"):
    # Handle "undefined" literals from frontend
    q = None if q == "undefined" or not q else q
    mc_version = await real_mc_version(mc_version, loader)
    loader = None if loader == "undefined" or not loader else loader.upper()
    # Modpack server types (e.g. TYPE=AUTO_CURSEFORGE) aren't loaders and would match nothing
    if loader and loader.lower() in MODPACK_SERVER_TYPES:
        loader = None

    # Plugin servers run Bukkit plugins, not mods
    if class_type == "mod" and is_plugin_server(loader):
        class_type = "plugin"
    class_id = CF_CLASS_IDS.get(class_type, CF_CLASS_IDS["mod"])

    params = {
        "gameId": 432, # Minecraft
        "searchFilter": q,
        "classId": class_id,
        "excludeCategoryIds": "4764" if class_id == 6 else None, # Client Side only for mods
        "sortField": 2, # Popularity
        "sortOrder": "desc",
        "pageSize": 50 # the CurseForge API rejects anything above 50
    }
    if mc_version:
        params["gameVersion"] = mc_version
    # Resource packs and plugins have no loader
    loader_types = CF_MOD_LOADER_TYPES.get(loader or "")
    if loader_types and class_id in (CF_CLASS_IDS["mod"], CF_CLASS_IDS["modpack"]):
        params["modLoaderType"] = loader_types[0]
    params = {k: v for k, v in params.items() if v is not None}

    try:
        if not cf_api_key():
            raise HTTPException(status_code=503, detail=CF_KEY_MISSING)
        async with httpx.AsyncClient() as client:
            res = await client.get(f"{CF_API_BASE}/mods/search", params=params, headers=cf_api_headers(), timeout=20.0)
        if res.status_code != 200:
            raise cf_status_error(res)
        data = res.json()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"CurseForge API error: {str(e)}")

    results = []
    try:
        # CurseForge API is notoriously flaky with its data structure
        mod_list = data.get("data", [])
        if not isinstance(mod_list, list):
            mod_list = []
        for item in mod_list:
            # A server can't run client-only mods. CurseForge search has no filter for this.
            if class_id == CF_CLASS_IDS["mod"] and cf_project_is_client_only(item):
                continue
            results.append(cf_project_meta(item))
    except Exception as e:
        print(f"DEBUG: Error parsing CurseForge data: {e}")

    return results

def generate_slug(text: str) -> str:
    slug = text.lower()
    slug = re.sub(r'[^a-z0-9]+', '-', slug)
    return slug.strip('-')

ICON_URL_RE = re.compile(r"https://(?:cdn\.modrinth\.com|media\.forgecdn\.net|cdn\.technicpack\.net)/[A-Za-z0-9._~%/+-]+")

@app.post("/api/instances")
async def create_instance(req: CreateInstanceRequest):
    def reserve_port() -> Optional[str]:
        with _publishing:
            warning = validate_game_port(req.port, bedrock.is_bedrock(req.template))
            pending_game_ports.add(req.port)
            return warning
    warning = await asyncio.to_thread(reserve_port)
    try:
        result = await _create_instance(req)
        if warning:
            result["warning"] = warning
        return result
    finally:
        pending_game_ports.discard(req.port)


def creation_memory(value: str) -> str:
    """The RAM from a create or import form, in the form Java takes."""
    try:
        if MEMORY_RE.fullmatch(value.strip()):
            return jvm_options.java_size(value)
    except ValueError:
        pass
    raise HTTPException(status_code=400, detail=MEMORY_INVALID)


async def _create_instance(req):
    # Validate before creating files or making any outbound request.
    if not req.eula_accepted:
        raise HTTPException(status_code=400, detail=EULA_REQUIRED)
    if req.technic_id:
        # The pack decides these. The form can still have what was chosen on its Custom tab.
        req.template, req.version, req.loader_version = "VANILLA", None, None
    if req.memory:
        req.memory = creation_memory(req.memory)
    try:
        properties = server_properties.validate(req.properties, req.template)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if spigot.is_spigot(req.template) and not req.modrinth_id and not req.cf_id and spigot.java_tag(req.version) is None:
        raise HTTPException(status_code=400, detail=spigot.cannot_build(req.version))
    if hybrids.get(req.template) and not req.modrinth_id and not req.cf_id:
        req.version = hybrids.real_version(req.template, req.version)
        problem = await hybrids.missing(req.template, req.version)
        if problem:
            raise HTTPException(status_code=400, detail=problem)
    if pumpkin.is_pumpkin(req.template):
        if req.modrinth_id or req.cf_id:
            raise HTTPException(status_code=400, detail="Pumpkin can't run modpacks.")
        problem = pumpkin.unsupported(req.version)
        if problem:
            raise HTTPException(status_code=400, detail=problem)
    cf_project_id = cf_numeric_id(req.cf_id, "project") if req.cf_id is not None else None
    cf_file_id = (cf_numeric_id(req.modpack_version, "file")
                  if req.cf_id is not None and req.modpack_version is not None else None)
    req.name = typed_server_name(req.name)
    slug = generate_slug(req.name)
    path = instance_dir(slug)
    if path is None:
        raise HTTPException(status_code=400, detail="Instance name needs at least one letter or number")
    def reserve_name() -> None:
        with _publishing:
            if os.path.exists(path):
                raise HTTPException(status_code=400, detail="Instance with similar name already exists")
            forget_server_access(slug)
            os.makedirs(path)
    await asyncio.to_thread(reserve_name)
    try:
        await asyncio.to_thread(save_instance_meta, path, {"name": req.name, "group": req.group or "No group", LAST_ACTIVE: 0})
        return await _set_up_new_instance(req, slug, path, properties, cf_project_id, cf_file_id)
    except BaseException:
        # Without a Compose file it isn't listed, and would only keep others from having the name.
        # With one it's a server, and by now perhaps another one in the same place.
        if not os.path.exists(os.path.join(path, "docker-compose.yml")):
            await asyncio.to_thread(shutil.rmtree, path, ignore_errors=True)
        raise


async def _set_up_new_instance(req, slug: str, path: str, properties: dict, cf_project_id, cf_file_id) -> dict:
    # Check default whitelist settings if not passed in request
    settings = get_settings()
    w_enabled = req.whitelist_enabled if req.whitelist_enabled is not None else settings.get("defaultWhitelistEnabled", False)
    w_users = req.whitelist_users if req.whitelist_users is not None else settings.get("defaultWhitelistUsers", [])

    if bedrock.is_bedrock(req.template):
        service = bedrock.compose_service(
            slug, req.name, req.port, req.version, req.seed, req.level_type,
            req.difficulty, req.gamemode, bool(w_enabled), w_users or [],
        )
        service["environment"] = apply_env_overrides(service["environment"], properties)
        instance_compose.write_yaml(os.path.join(path, "docker-compose.yml"), {"services": {"mc": service}})
        return {"id": slug, "message": "Instance created"}

    if pumpkin.is_pumpkin(req.template):
        service = pumpkin.compose_service(
            slug, f"{req.name}{MOTD_SUFFIX}", req.port, req.version, req.memory, req.seed,
            req.difficulty, req.gamemode, bool(w_enabled),
        )
        service["environment"] = apply_env_overrides(service["environment"], properties)
        instance_compose.write_yaml(os.path.join(path, "docker-compose.yml"), {"services": {"mc": service}})
        if w_users:
            # With their IDs, which Pumpkin needs
            listed = [{"name": name, "uuid": await asyncio.to_thread(get_minecraft_uuid, name), "level": 0, "is_op": False,
                       "whitelisted": True, "active": True} for name in w_users]
            safe_files.write_json(os.path.join(path, "data", "users.json"), listed, root=os.path.join(path, "data"))
        return {"id": slug, "message": "Instance created"}

    # Generate the docker-compose template using itzg/minecraft-server
    compose_content = {
        "services": {
            "mc": {
                "image": server_hardening.java_image("latest"),
                "container_name": f"isopod_{slug}",
                "ports": [f"{req.port}:25565"],
                "environment": [
                    "EULA=TRUE",
                    f"TYPE={req.template.upper()}",
                    f"VERSION={req.version or 'latest'}",
                    f"MEMORY={req.memory or '1G'}",
                    f"MOTD={req.name}{MOTD_SUFFIX}",
                    "ENABLE_RCON=true",
                    f"SEED={req.seed or ''}",
                    f"LEVEL_TYPE={req.level_type or 'DEFAULT'}",
                    f"DIFFICULTY={req.difficulty or 'easy'}",
                    f"MODE={req.gamemode or 'survival'}",
                    f"GENERATE_STRUCTURES={'true' if req.generate_structures else 'false'}",
                    "JVM_OPTS=--add-opens java.base/sun.misc=ALL-UNNAMED",
                    "MODRINTH_ALLOWED_VERSION_TYPE=alpha"
                ],
                "volumes": ["./data:/data"],
                "restart": "unless-stopped"
            }
        }
    }
    
    env = compose_content["services"]["mc"]["environment"]
    if w_enabled:
        env.append("ENABLE_WHITELIST=true")
        if w_users:
            env.append(f"WHITELIST={','.join(w_users)}")
    elif w_users:
        env.append("ENABLE_WHITELIST=false")
        env.append(f"WHITELIST={','.join(w_users)}")

    template = req.template.upper()
    if req.loader_version and req.loader_version != "latest":
        env.append(f"{LOADER_VERSION_ENV.get(template, 'LOADER_VERSION')}={req.loader_version}")

    # A pack brings its own
    is_pack = req.modrinth_id or req.cf_id or req.technic_id
    mc_version = req.version if not is_pack and NUMBERED_VERSION.match(req.version or "") else None

    if req.modrinth_id:
        # Resolve Modrinth version metadata for Java version & Minecraft version
        try:
            async with httpx.AsyncClient() as client:
                vdata = None
                modpack_version = url_segment(req.modpack_version, "modpack version")
                if modpack_version:
                    res = await client.get(f"https://api.modrinth.com/v2/version/{modpack_version}")
                    if res.status_code == 200:
                        vdata = res.json()
                else:
                    modrinth_id = url_segment(req.modrinth_id, "modpack ID")
                    res = await client.get(f"https://api.modrinth.com/v2/project/{modrinth_id}/version")
                    if res.status_code == 200:
                        versions = res.json()
                        if versions:
                            vdata = versions[0]
                            req.modpack_version = vdata["id"]
                
                if vdata:
                    if vdata.get("game_versions"):
                        mc_version = vdata["game_versions"][0]
                    
                    # Find mrpack file download link and parse index for client-side only mods
                    mrpack_url = None
                    for file_info in vdata.get("files", []):
                        if file_info.get("filename", "").lower().endswith(".mrpack"):
                            mrpack_url = file_info.get("url")
                            break
                    
                    if mrpack_url:
                        mrpack_bytes = await content_limits.stream_download_bytes(
                            client,
                            mrpack_url,
                            max_bytes=content_limits.MAX_MRPACK_BYTES,
                            deadline_seconds=content_limits.DEFAULT_DOWNLOAD_DEADLINE,
                            follow_redirects=True,
                            label="Modpack archive",
                        )
                        mrpack_budget = content_limits.ArchiveBudget(
                            max_members=content_limits.MODPACK_MAX_MEMBERS,
                            max_member_bytes=content_limits.MODPACK_MAX_METADATA_BYTES,
                            max_total_bytes=content_limits.MODPACK_MAX_METADATA_BYTES,
                            deadline_seconds=content_limits.DEFAULT_METADATA_DEADLINE,
                            label="Modpack archive",
                        )
                        index_data = await content_limits.run_bounded(
                            lambda: modpacks.parse_mrpack_index(mrpack_bytes, budget=mrpack_budget),
                            timeout=content_limits.DEFAULT_METADATA_DEADLINE,
                            budget=mrpack_budget,
                        )
                        if index_data:
                            # Record the pack's underlying mod loader so mod searches can filter by it
                            pack_deps = index_data.get("dependencies", {})
                            for dep_key, loader_type in MRPACK_LOADER_DEPENDENCIES.items():
                                if dep_key in pack_deps:
                                    env.append(f"ISOPOD_MODPACK_LOADER={loader_type}")
                                    break
                            try:
                                pack_mods = await modpacks.build_mod_list(client, index_data)
                            except Exception as e:
                                print(f"Error looking up the modpack's mods: {e}")
                                pack_mods = []
                            excludes = modpacks.client_excludes(index_data, pack_mods)
                            if excludes:
                                exclude_str = ",".join(excludes)
                                env.append(f"MODRINTH_EXCLUDE_FILES={exclude_str}")
                                env.append("MODRINTH_FORCE_SYNCHRONIZE=true")

                            # Save the pack's mod list now so the Mods tab can show it before first start
                            try:
                                if pack_mods:
                                    modpacks.save(path, req.modrinth_id, vdata["id"], pack_mods)
                            except Exception as e:
                                print(f"Error saving modpack mod list: {e}")
        except content_limits.ContentLimitError as e:
            raise HTTPException(status_code=e.status_code, detail=str(e))
        except (zipfile.BadZipFile, json.JSONDecodeError) as e:
            raise HTTPException(status_code=400, detail=f"Invalid .mrpack modpack archive: {e}")
        except Exception as e:
            print(f"Error fetching Modrinth version details: {e}")

        # Replace TYPE=... with TYPE=MODRINTH for Modrinth modpack
        for i, val in enumerate(env):
            if val.startswith("TYPE="):
                env[i] = "TYPE=MODRINTH"
                break
        env.append(f"MODRINTH_MODPACK={req.modrinth_id}")
        if req.modpack_version:
            env.append(f"MODRINTH_VERSION={req.modpack_version}")


    if req.cf_id:
        file_id = None
        server_pack_env: Dict[str, Optional[str]] = {}
        cf_slug = str(cf_project_id)
        # If curseforge, req.modpack_version is the file ID
        try:
            async with httpx.AsyncClient(follow_redirects=False) as client:
                # itzg's CF_SLUG needs the slug, but the frontend sends the numeric project ID
                res = await client.get(f"{CF_API_BASE}/mods/{cf_project_id}", headers=cf_api_headers(), timeout=20.0)
                if res.status_code != 200:
                    raise cf_status_error(res, f" while resolving modpack {cf_project_id}")
                cf_slug = res.json().get("data", {}).get("slug") or cf_slug
                if req.modpack_version:
                    file_id = cf_file_id
                else:
                    res = await client.get(f"{CF_API_BASE}/mods/{cf_project_id}", headers=cf_api_headers(), timeout=20.0)
                    if res.status_code == 200:
                        data = res.json().get("data", {})
                        latest_files = data.get("latestFiles", [])
                        if latest_files:
                            file_id = cf_numeric_id(latest_files[0]["id"], "file")
                            req.modpack_version = str(file_id)
                            for ver in latest_files[0].get("gameVersions", []):
                                if ver and ver[0].isdigit():
                                    mc_version = ver
                                    break
                
                if file_id and not mc_version:
                    res = await client.get(f"{CF_API_BASE}/mods/{cf_project_id}/files/{file_id}", headers=cf_api_headers(), timeout=20.0)
                    if res.status_code == 200:
                        fdata = res.json().get("data", {})
                        for ver in fdata.get("gameVersions", []):
                             if ver and ver[0].isdigit():
                                 mc_version = ver
                                 break

                # The author's server pack, unless there's none Isopod can use (#240)
                if file_id:
                    try:
                        found = await server_packs.find(client, CF_API_BASE, cf_api_headers(), cf_project_id, file_id)
                        server_pack_env = server_packs.settings(found, {})
                    except server_packs.Unusable as e:
                        save_instance_meta(path, {SERVER_PACK_PROBLEM: {"version": str(file_id), "reason": str(e)}})
        except HTTPException:
            raise
        except Exception as e:
            print(f"Error fetching CurseForge version details: {e}")

        # Replace TYPE=... with TYPE=AUTO_CURSEFORGE for CurseForge modpack
        for i, val in enumerate(env):
            if val.startswith("TYPE="):
                env[i] = "TYPE=AUTO_CURSEFORGE"
                break
        env.append(f"CF_SLUG={cf_slug}")
        env.append(f"CF_API_KEY={instance_compose.CF_API_KEY_REF}")
        if req.modpack_version:
            env.append(f"CF_FILE_ID={req.modpack_version}")
        
        # Exclude common client-only mods by project ID; a slug the installer can't find stops it (#182)
        env.append(f"CF_EXCLUDE_MODS={curseforge_installs.exclude_mods_value()}")
        env = [item for item in env if item.split("=", 1)[0] not in server_pack_env]
        env += [f"{key}={value}" for key, value in server_pack_env.items() if value is not None]

    technic_java_options: Tuple[str, ...] = ()
    if req.technic_id:
        try:
            found, pack_version, server_pack = await technic.newest(req.technic_id)
        except technic.TechnicError as e:
            raise HTTPException(status_code=e.status_code, detail=str(e)) from e
        mc_version, technic_java_options = server_pack.mc_version, server_pack.java_options
        values = technic.settings(req.technic_id, pack_version, server_pack)
        env = [item for item in env if item.split("=", 1)[0] not in values] + [f"{key}={value}" for key, value in values.items() if value is not None]
        save_instance_meta(path, {technic.SOURCE: {**technic.source_of(req.technic_id, found), "java_options": list(server_pack.java_options)}})

    # Set correct java version and Minecraft version based on resolved version
    if mc_version:
        java_tag = get_java_tag_for_mc_version(mc_version)
        compose_content["services"]["mc"]["image"] = server_hardening.java_image(java_tag)
        if curseforge_installs.is_java8(java_tag):
            # Java 8 refuses to start with a Java 9+ option
            env.remove(f"JVM_OPTS={curseforge_installs.ADD_OPENS}")
        for i, val in enumerate(env):
            if val.startswith("VERSION="):
                env[i] = f"VERSION={mc_version}"
                break

    set_env = env_as_dict(env)
    if technic_java_options:
        set_env["JVM_OPTS"] = " ".join([*set_env.get("JVM_OPTS", "").split(), *technic_java_options])
        env = [f"{key}={value}" for key, value in set_env.items()]
    if spigot.is_spigot(set_env.get("TYPE")):
        spigot.set_up(compose_content["services"]["mc"], set_env)
        env = [f"{key}={value}" for key, value in set_env.items()]
    compose_content["services"]["mc"]["environment"] = apply_env_overrides(env, properties)
    instance_compose.write_yaml(os.path.join(path, "docker-compose.yml"), compose_content)
    
    # Pre-initialize users.json and whitelist.json if whitelist users are provided
    if w_users:
        data_dir = os.path.join(path, "data")
        os.makedirs(data_dir, exist_ok=True)
        users_path = os.path.join(data_dir, "users.json")
        wl_path = os.path.join(data_dir, "whitelist.json")
        try:
            users_data = [{"name": u, "uuid": "", "level": 0, "is_op": False, "whitelisted": True, "active": True} for u in w_users]
            with open(users_path, "w") as uf:
                json.dump(users_data, uf, indent=2)
            wl_data = [{"name": u, "uuid": ""} for u in w_users]
            with open(wl_path, "w") as wf:
                json.dump(wl_data, wf, indent=2)
        except Exception as e:
            print(f"Error initializing users.json and whitelist.json: {e}")


    # Download Icon if provided. Only from the mod sites' image CDNs, so a request can't
    # point the server at an internal address.
    # Technic's have a number at the end, against old copies in caches.
    icon_url = re.sub(r"\?\d+$", "", req.icon_url or "")
    if ICON_URL_RE.fullmatch(icon_url):
        try:
            print(f"DEBUG: Attempting to download icon from {icon_url}")
            headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"}
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as icon_client:
                raw_icon = await content_limits.stream_download_bytes(
                    icon_client,
                    icon_url,
                    max_bytes=content_limits.MAX_IMAGE_BYTES,
                    deadline_seconds=content_limits.DEFAULT_IMAGE_DEADLINE,
                    follow_redirects=False,
                    headers=headers,
                    label="Instance icon",
                )
            png_bytes = await content_limits.run_bounded(
                canonicalize_icon_png,
                raw_icon,
                timeout=content_limits.DEFAULT_IMAGE_DEADLINE,
            )
            write_instance_icons(path, png_bytes)
        except Exception as e:
            print(f"DEBUG: Failed to set instance icon: {e}")
        
    return {"id": slug, "message": "Instance created"}

# How long Delete waits for a backup of the server that's being made
DELETE_WAITS_FOR_BACKUP = 30

@app.delete("/api/instances/{instance_id}")
def delete_instance(instance_id: str, permanent: bool = False):
    """Delete a server. It can be restored for trash.KEEP_DAYS days unless `permanent` is set."""
    path = get_instance_path(instance_id)
    with server_operations.operation(path, "delete", interrupts=("start", "copy")) as operation:
        lock = backups.archive_lock(path)
        if not lock.acquire(timeout=DELETE_WAITS_FOR_BACKUP):
            raise HTTPException(status_code=409, detail="A backup of this server is being made. Try again when it's done.")
        try:
            token = _delete_instance(instance_id, path, operation, permanent)
        finally:
            lock.release()
    with contextlib.suppress(HTTPException, OSError):
        # If this fails, it's done before another server gets the ID
        auth_store.forget_server(os.path.basename(path))
    if permanent:
        try:
            trash.remove(SERVERS_DIR, token)
        except trash.TrashError as e:
            raise HTTPException(status_code=500, detail=f"The server is deleted, but some of its files are left. {e} "
                                                        "Try again under Settings > Deleted Servers.")
    return {"message": "Instance deleted", "restorable_days": 0 if permanent else trash.KEEP_DAYS}

def _delete_instance(instance_id: str, path: str, operation: server_operations.Operation, permanent: bool) -> str:
    # Before the server is stopped for nothing
    try:
        trash.check_backup_folder(SERVERS_DIR)
    except trash.TrashError as e:
        raise HTTPException(status_code=409, detail=str(e))
    if not permanent:
        # It may be restored, so it gets to save its world like with Stop
        autopause.wake(path)
    # Safely stop and remove containers and volumes before purging
    # Use --volumes to ensure bind mounts or volumes are handled, --remove-orphans for completeness
    result = server_operations.run(
        instance_compose.command(path, "down", "-v", "--remove-orphans", *(["--timeout", "5"] if permanent else stop_time_args(path))),
        cwd=path, timeout=server_operations.STOP_TIMEOUT, op=operation, doing="removing the server's container",
    )
    if instance_compose.uses_host_docker() and result.returncode != 0:
        raise HTTPException(status_code=500, detail=result.stderr.strip() or "Could not remove server containers.")
    
    # Direct fallback: Try to remove by name in case compose lost track
    client = None if instance_compose.uses_host_docker() else get_docker_client()
    if client:
        try:
            # The naming convention is isopod_{slug} 
            # Note: rename_instance also updates this, but instance_id is always the current slug.
            c_name = f"isopod_{instance_id}"
            try:
                c = client.containers.get(c_name)
                c.remove(force=True)
            except: pass
        except: pass

    # Moving the files of a server that still runs would break it. Without an answer, it might.
    try:
        containers = instance_containers(instance_id, every_project=True)
    except HTTPException as e:
        raise HTTPException(status_code=503, detail="Docker didn't say whether the server is stopped, so it wasn't deleted. "
                                                    "Check that Docker is running and try again.") from e
    if any(c.status not in ("created", "exited", "dead") for c in containers):
        raise HTTPException(status_code=500, detail="Couldn't stop the server, so it wasn't deleted. Try Force Kill first.")
    if any(c.labels.get("com.docker.compose.project.working_dir") == path for c in containers):
        raise HTTPException(status_code=500, detail="Couldn't remove the server's container, so the server wasn't deleted. Try again.")

    try:
        return trash.put(SERVERS_DIR, path, server_name(path))
    except trash.TrashError as e:
        raise HTTPException(status_code=500, detail=f"{e} The server is stopped.")
    except OSError as e:
        print(f"Couldn't move the deleted server {instance_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Couldn't move the server's folder: {e.strerror or e}. The server is stopped, and its files are still there.")

@app.get("/api/trash")
def list_deleted_servers():
    servers = [{**entry, "name": entry["name"] or name_from_id(entry["id"])} for entry in trash.entries(SERVERS_DIR)]
    return {"days": trash.KEEP_DAYS, "servers": servers}

@app.delete("/api/trash/{token}")
def remove_deleted_server(token: str):
    try:
        trash.remove(SERVERS_DIR, token)
    except trash.TrashError as e:
        raise _trash_error(e)
    return {"message": "Removed"}

@app.post("/api/trash/{token}/restore")
def restore_deleted_server(token: str):
    moved_ports = []

    def place(folder: str, old_id: str) -> str:
        with _publishing:
            slug, path = new_instance_dir(old_id)
            try:
                moved_ports.extend(_fit_in_again(folder, slug))
            except ValueError as e:
                raise trash.TrashError(f"{e} Delete a server or change its port, then restore this one.") from e
            change_instance_meta(folder, lambda meta: hostname_proxy.taken_away(meta, _hostname_servers()))
            # Before it's back, so that nobody renames it in between
            name = get_instance_meta(folder).get("name")
            new_name = numbered_name(clean_server_name(name), old_id, slug) if name else name
            if new_name != name:
                save_instance_meta(folder, {"name": new_name})
            try:
                os.rename(folder, path)
            except OSError:
                if new_name != name:
                    try_save_instance_meta(folder, {"name": name})
                raise
        return slug
    try:
        restored = trash.restore(SERVERS_DIR, token, place)
        return {"id": restored, "name": server_name(os.path.join(SERVERS_DIR, restored)), "moved_ports": moved_ports}
    except trash.TrashError as e:
        raise _trash_error(e)
    except OSError as e:
        print(f"Couldn't restore a deleted server: {e}")
        raise HTTPException(status_code=500, detail="Couldn't restore the server. It's still under Deleted Servers.")

def _trash_error(e: trash.TrashError) -> HTTPException:
    status = 404 if isinstance(e, trash.NotFound) else 409 if isinstance(e, trash.Busy) else 500
    return HTTPException(status_code=status, detail=str(e))

def _fit_in_again(path: str, slug: str) -> list:
    """Give a restored server a container name for its id, and new ports where another server uses the
    old ones by now. Returns [old, new] for each port that changed."""
    compose_path = os.path.join(path, "docker-compose.yml")
    if not os.path.exists(compose_path):
        return []
    try:
        with open(compose_path, "r") as f:
            config = instance_compose.read_yaml(f)
        services = config.get("services") or {}
    except (yaml.YAMLError, UnicodeDecodeError, AttributeError):
        # It was like this before it was deleted, and the Files tab can fix it
        return []
    if not services:
        return []
    service = services.get("mc") or next(iter(services.values()))
    service["container_name"] = f"isopod_{slug}"
    before = [bedrock.host_port(p) for p in service.get("ports") or []]
    bedrock.reassign_ports(service, used_host_ports(slug), limits=port_limits)
    after = [bedrock.host_port(p) for p in service.get("ports") or []]
    sync_bedrock_port_env(service)
    instance_compose.write_yaml(compose_path, config)
    changed = []
    for pair in zip(before, after):
        if pair[0] != pair[1] and list(pair) not in changed:
            changed.append(list(pair))
    return changed

@app.post("/api/instances/{instance_id}/rename")
def rename_instance(instance_id: str, req: RenameInstanceRequest):
    old_path = get_instance_path(instance_id)
    with server_operations.operation(old_path, "rename"):
        return _rename_instance(old_path, req)

def remove_stopped_containers(path: str) -> None:
    """Remove a stopped server's container and network. A 409 if the server isn't stopped.

    Compose finds them by a project name made from the folder's name, so they have to go before
    the folder is renamed. Otherwise the container stays behind, holding its port (#318).

    `docker compose down` isn't used: it also removes the containers of someone else's project
    with the same name.
    """
    containers = instance_containers(os.path.basename(path), every_project=True)
    # "restarting" is a crash loop between two attempts
    if any(c.status in ("running", "restarting", "paused") for c in containers):
        raise HTTPException(status_code=409, detail="Stop the server before renaming it.")
    ours = [c for c in containers if c.labels.get("com.docker.compose.project.working_dir") == path]
    # They know about stops that Isopod missed, so that's saved while they're here
    last_active(path, ours)
    try:
        for container in ours:
            # Without force, Docker refuses if it has started again since
            with contextlib.suppress(docker.errors.NotFound):
                container.remove()
    except (docker.errors.DockerException, OSError) as e:
        print(f"Couldn't remove the old container of {path}: {e}")
        raise HTTPException(status_code=503, detail="Couldn't remove the server's old container, so it wasn't renamed. Try again.") from e
    if len(ours) != len(containers):
        return
    # Only the networks Compose made for these containers. An unused one does no harm if it stays.
    networks = {f"{c.labels.get('com.docker.compose.project')}_default" for c in ours}
    for name in networks & {n for c in ours for n in c.attrs.get("NetworkSettings", {}).get("Networks") or {}}:
        with contextlib.suppress(docker.errors.DockerException, OSError):
            get_docker_client().networks.get(name).remove()

@contextlib.contextmanager
def _backups_held(*paths: str) -> Iterator[None]:
    """Keep the backups of these servers where they are, or a 409 if one is being made."""
    with contextlib.ExitStack() as held:
        for path in paths:
            lock = backups.archive_lock(path)
            if not lock.acquire(timeout=5):
                raise HTTPException(status_code=409, detail="A backup of this server is being made. Try again when it's done.")
            held.callback(lock.release)
        yield

def _move_instance(old_path: str, new_path: str) -> None:
    """Move a stopped server's folder, and its backups in a global backup folder."""
    remove_stopped_containers(old_path)
    old_backups = backups.backups_dir(old_path)
    try:
        with _publishing:
            # Renaming onto an empty folder works, and one can be a server that's being created
            if os.path.exists(new_path):
                raise HTTPException(status_code=400, detail="Instance with that name already exists")
            forget_server_access(os.path.basename(new_path))
            os.rename(old_path, new_path)
        with contextlib.suppress(HTTPException, OSError):
            # Without it they lose their access, which an admin can give back
            auth_store.rename_server(os.path.basename(old_path), os.path.basename(new_path))
    except HTTPException:
        raise
    except Exception as e:
        print(f"Failed to rename instance folder: {e}")
        raise HTTPException(status_code=500, detail="Couldn't rename the instance folder.")

    # Backups kept in a global folder are keyed by instance id, so move them along
    new_backups = backups.backups_dir(new_path)
    if not old_backups.startswith(old_path + os.sep) and os.path.isdir(old_backups) and not os.path.exists(new_backups):
        try:
            shutil.move(old_backups, new_backups)
        except Exception as e:
            print(f"Failed to move backups for renamed instance: {e}")

def _name_in_motd(service: dict, name: str) -> None:
    """Put a new or copied server's name where players see it, unless that text was changed by hand."""
    def renamed(key: str, value: Any) -> Any:
        return f"{name}{MOTD_SUFFIX}" if key in ("MOTD", "SERVER_NAME") and str(value).endswith(MOTD_SUFFIX) else value
    env = service.get("environment")
    if isinstance(env, list):
        for i, item in enumerate(env):
            key, equals, value = str(item).partition("=")
            if equals:
                env[i] = f"{key}={renamed(key, value)}"
    elif isinstance(env, dict):
        for key in env:
            env[key] = renamed(key, env[key])

def _rename_instance(old_path: str, req: RenameInstanceRequest):
    req.name = typed_server_name(req.name)
    new_slug = generate_slug(req.name)
    new_path = instance_dir(new_slug)
    if new_path is None:
        raise HTTPException(status_code=400, detail="Instance name needs at least one letter or number")
    # Only capitals or punctuation changed: the folder stays
    moves = os.path.basename(old_path) != new_slug
    if moves and os.path.exists(new_path):
        raise HTTPException(status_code=400, detail="Instance with that name already exists")
    old_name = get_instance_meta(old_path).get("name")
    try:
        # First, so that a full disk stops the rename before anything has moved
        save_instance_meta(old_path, {"name": req.name})
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Couldn't save the new name: {e.strerror or e}") from e
    try:
        if moves:
            # Until the backups are at the new name too, so that a server that gets the old one doesn't mix them up
            with _backups_held(old_path, new_path):
                _move_instance(old_path, new_path)
        else:
            remove_stopped_containers(old_path)
    except Exception:
        try_save_instance_meta(old_path, {"name": old_name})
        raise
    # Update docker-compose.yml
    compose_path = os.path.join(new_path, "docker-compose.yml")
    if os.path.exists(compose_path):
        try:
            with open(compose_path, "r") as f:
                config = instance_compose.read_yaml(f)
            
            services = config.get("services", {})
            if services:
                # Assuming first or "mc" service is the primary
                service_name = "mc" if "mc" in services else list(services.keys())[0]
                service = services[service_name]
                service["container_name"] = f"isopod_{new_slug}"
                
                _name_in_motd(service, req.name)
            
            instance_compose.write_yaml(compose_path, config)
        except Exception as e:
            # Revert folder name if compose update radically fails?
            # Or just continue since directory rename is the main thing
            print(f"Error updating compose after rename: {e}")
            
    return {"id": new_slug, "message": "Instance renamed"}

def sync_bedrock_port_env(service: dict) -> None:
    """After ports move, point ISOPOD_BEDROCK_PORT at the cross-play port's new host side."""
    port = bedrock.bedrock_port(service)
    env = service.get("environment")
    if port is None or not env:
        return
    if isinstance(env, list):
        for i, item in enumerate(env):
            if str(item).startswith(f"{bedrock.BEDROCK_PORT_ENV}="):
                env[i] = f"{bedrock.BEDROCK_PORT_ENV}={port}"
    elif bedrock.BEDROCK_PORT_ENV in env:
        env[bedrock.BEDROCK_PORT_ENV] = str(port)

# Each duplicate is made inside its own folder with this prefix and moved out when it's complete. It
# doesn't count as a server there: a server's docker-compose.yml is directly in a folder of SERVERS_DIR.
UNFINISHED_COPY_PREFIX = ".isopod-copy-"
# Held while a new, copied, imported, renamed or restored server takes its name or ports, so that no two
# take the same. Only for quick work, and never on the event loop.
_publishing = threading.Lock()

def remove_unfinished_copies() -> None:
    """Remove what's left of duplicates that Isopod was stopped in the middle of."""
    for entry in list(os.scandir(SERVERS_DIR)):
        if not entry.is_dir(follow_symlinks=False):
            continue
        if entry.name.startswith(UNFINISHED_COPY_PREFIX):
            shutil.rmtree(entry.path, ignore_errors=True)
        else:
            worlds.remove_unfinished(entry.path)

class NotesRequest(BaseModel):
    text: str
    # What GET answered, so that notes changed in another window aren't overwritten
    revision: str

@app.get("/api/instances/{instance_id}/notes")
def get_notes(instance_id: str):
    try:
        text, revision = notes.read(get_instance_path(instance_id))
    except notes.TooLong:
        raise HTTPException(status_code=413, detail="notes.md is too long to edit here. Open it in the Files tab.")
    except (OSError, UnicodeDecodeError):
        raise HTTPException(status_code=500, detail="Couldn't read notes.md in the server's folder.")
    return {"text": text, "revision": revision}

@app.put("/api/instances/{instance_id}/notes")
def save_notes(instance_id: str, req: NotesRequest):
    path = get_instance_path(instance_id)
    try:
        return {"revision": notes.save(path, req.text, req.revision)}
    except notes.ChangedMeanwhile:
        raise HTTPException(status_code=409, detail="These notes were changed somewhere else.")
    except notes.TooLong:
        raise HTTPException(status_code=413, detail=f"Notes can have at most {notes.MAX_LENGTH:,} characters.")
    except (OSError, UnicodeError):
        raise HTTPException(status_code=500, detail="Couldn't save notes.md in the server's folder.")

@app.post("/api/instances/{instance_id}/duplicate")
def duplicate_instance(instance_id: str, req: DuplicateInstanceRequest):
    old_path = get_instance_path(instance_id)

    # Use provided name or default to "Copy of <original>"
    new_display_name = typed_server_name(req.name or "") or f"Copy of {server_name(old_path)}"[:MAX_SERVER_NAME]
    # Refuses a bad name before the work starts
    new_instance_dir(new_display_name)

    unfinished = os.path.join(SERVERS_DIR, UNFINISHED_COPY_PREFIX + secrets.token_hex(8))
    copy_path = os.path.join(unfinished, "server")
    try:
        _copy_instance(old_path, copy_path)
        with _publishing:
            new_slug, new_path = new_instance_dir(new_display_name)
            new_display_name = numbered_name(new_display_name, generate_slug(new_display_name), new_slug)
            try:
                _set_up_copy(copy_path, new_slug, new_display_name)
                os.rename(copy_path, new_path)
            except Exception as e:
                print(f"Failed to set up the copy of {instance_id}: {e}")
                raise HTTPException(status_code=500, detail="Couldn't set up the copy, so the server wasn't duplicated.")
    finally:
        shutil.rmtree(unfinished, ignore_errors=True)
    return {"id": new_slug, "message": "Instance duplicated"}

def _copy_instance(old_path: str, copy_path: str) -> None:
    """Copy a server's folder. A running server's world is copied as it was at one moment."""
    cancelled = threading.Event()

    def check() -> None:
        if cancelled.is_set():
            raise backups.CopyCancelled()
    try:
        with server_operations.copying(old_path, cancelled):
            markers = [name for name in os.listdir(old_path) if name.startswith(trash.MARKER_PREFIX)]
            skip = (backups.BACKUPS_DIR_NAME, backups.SAVING_MARKER, *markers)
            disk_space.require(SERVERS_DIR, safe_files.tree_size(old_path, old_path, skip, check), "the copy")
            with backups.saving_paused(old_path, cancelled) as is_saved, \
                    disk_space.guard(SERVERS_DIR, "the copy") as check_space:
                backups.require_saved(old_path, is_saved, is_instance_idle)
                safe_files.copy_tree(old_path, copy_path, skip=skip, check=lambda: (check(), check_space()))
                # A copy doesn't post to the original's Discord channel. Not in skip: plugins have files with that name too.
                with contextlib.suppress(FileNotFoundError):
                    os.remove(os.path.join(copy_path, notifications.SERVER_FILE))
    except (HTTPException, disk_space.NotEnoughSpace):
        raise
    except backups.CopyCancelled:
        raise HTTPException(status_code=409, detail="The server was stopped or deleted meanwhile, so it wasn't duplicated.")
    except backups.NotSavedError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        print(f"Failed to copy instance folder: {e}")
        raise HTTPException(status_code=500, detail="Couldn't copy the instance folder.")

def _set_up_copy(path: str, slug: str, display_name: str) -> None:
    """Give a copied server its own container name, ports and RCON password."""
    compose_path = os.path.join(path, "docker-compose.yml")
    if os.path.exists(compose_path):
        with open(compose_path, "r") as f:
            config = instance_compose.read_yaml(f)

        services = config.get("services", {})
        if services:
            # Find all currently used host ports to pick a new one
            used_ports = used_host_ports(slug)

            # Pick the first service for container rename
            service_name = "mc" if "mc" in services else list(services.keys())[0]
            service = services[service_name]
            service["container_name"] = f"isopod_{slug}"
            # No two servers share an RCON password; write_yaml gives the copy a new one
            server_hardening.forget_rcon_password(service)

            # Move every published port (game port, cross-play UDP port) to a free one
            bedrock.reassign_ports(service, used_ports)
            sync_bedrock_port_env(service)

            _name_in_motd(service, display_name)

        instance_compose.write_yaml(compose_path, config)

    save_instance_meta(path, {"name": display_name, LAST_ACTIVE: 0, **uptime.NEW, **hostname_proxy.NEW})
    # Backups stay with the original, and so does how they went
    meta = get_instance_meta(path)
    if meta.get(backups.STATUS_KEY) or meta.get(backups.START_STATUS_KEY):
        try_save_instance_meta(path, {backups.STATUS_KEY: None, backups.START_STATUS_KEY: None})
    change_instance_meta(path, schedules.turned_off)

async def prepare_export(request: Request, path: str, parts: exports.Parts) -> BinaryIO:
    """Write the export in a thread, and stop if the client goes away."""
    return await copy_while_connected(request, path, lambda cancelled: exports.create(path, parts, cancelled, is_instance_idle))

async def copy_while_connected(request: Request, path: str, write: Callable[[threading.Event], BinaryIO]) -> BinaryIO:
    """Let write make a file from the server's files in a thread. Its event is set when the client goes away."""
    cancelled = threading.Event()

    async def watch() -> None:
        while (await request.receive())["type"] != "http.disconnect":
            pass
        cancelled.set()

    watcher = asyncio.ensure_future(watch())

    # Claimed in the thread, which can outlive the request
    def create() -> BinaryIO:
        with server_operations.copying(path, cancelled):
            return write(cancelled)
    work = asyncio.ensure_future(asyncio.to_thread(create))

    def drop(done: asyncio.Future) -> None:
        if not done.cancelled() and not done.exception():
            done.result().close()
    try:
        await asyncio.wait({work})
        if cancelled.is_set():
            drop(work)
            raise exports.ExportCancelled()
        return work.result()
    except asyncio.CancelledError:
        cancelled.set()
        work.add_done_callback(drop)
        raise
    except exports.ExportCancelled:
        # If the browser called it off, nobody is there to read this
        raise HTTPException(status_code=409, detail="The server was stopped or deleted meanwhile, so it wasn't exported.")
    except HTTPException:
        raise
    except backups.NotSavedError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        print(f"Export of {os.path.basename(path)} failed: {e}")
        reason = e.strerror if isinstance(e, OSError) and e.strerror else str(e)
        raise HTTPException(status_code=500, detail=f"Couldn't export the server: {reason}")
    finally:
        watcher.cancel()

prepared_exports = exports.PreparedExports()

def export_filename(path: str) -> str:
    """The server's name, without what a file name can't have on Windows."""
    return re.sub(r'[<>:"/\\|?*]+', "_", server_name(path)).rstrip(". ") + ".zip"

def export_parts(world: bool = True, mods: bool = True, configs: bool = True, plugins: bool = True, logs: bool = True) -> exports.Parts:
    return exports.Parts(world, mods, configs, plugins, logs)

@app.post("/api/instances/{instance_id}/export")
async def start_export(instance_id: str, request: Request, parts: exports.Parts = Depends(export_parts)):
    """Prepare an export. The answer comes when it's ready and says where to download it, once."""
    path = get_instance_path(instance_id)
    name, filename = os.path.basename(path), export_filename(path)
    file = await prepare_export(request, path, parts)
    return {"download": f"/api/instances/{name}/export/{prepared_exports.add(name, file, filename)}"}

@app.get("/api/instances/{instance_id}/export/{token}")
async def download_export(instance_id: str, token: str):
    prepared = prepared_exports.take(instance_id, token)
    if prepared is None:
        raise HTTPException(status_code=404, detail="This export was already downloaded or has expired. Export the server again.")
    return exports.ExportDownload(*prepared)

@app.get("/api/instances/{instance_id}/export")
async def export_instance(instance_id: str, request: Request, parts: exports.Parts = Depends(export_parts)):
    """Prepare and download an export in one request, for scripts."""
    path = get_instance_path(instance_id)
    filename = export_filename(path)
    return exports.ExportDownload(await prepare_export(request, path, parts), filename)

# ==========================================
# Worlds and datapacks (#51)
# ==========================================

class WorldRequest(BaseModel):
    world: str


class ResetDimensionRequest(WorldRequest):
    dimension: Literal["nether", "end"]
    # Whether the user was told that a snapshot is taken first
    snapshot: bool = False


class DuplicateWorldRequest(WorldRequest):
    name: str


def world_env(path: str) -> dict:
    """The server's environment, for finding its worlds. A running server uses the world it started with, which is in
    server.properties, also when another one has been chosen for its next start."""
    env = read_compose_env(path)
    if pumpkin.is_pumpkin(env.get("TYPE")):
        data_dir = os.path.join(path, "data")
        # Also after LEVEL was cleared: pumpkin.toml keeps the last one
        return env if env.get("LEVEL") and not _containers_up(path) else {**env, "LEVEL": pumpkin.level_name(data_dir)}
    if (env.get("LEVEL") or env.get("LEVEL_NAME")) and _containers_up(path):
        with contextlib.suppress(OSError), safe_files.open_text(os.path.join(path, "data", "server.properties")) as f:
            if re.search(r"^level-name *=", f.read(), re.MULTILINE):
                return {key: value for key, value in env.items() if key not in ("LEVEL", "LEVEL_NAME")}
    return env


@contextlib.contextmanager
def world_errors() -> Iterator[None]:
    """Says what's wrong with a world or datapack as an answer to the request."""
    try:
        yield
    except worlds.WorldNotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except (worlds.WorldError, level_dat.LevelDatError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except (datapacks.DatapackError, content_limits.ContentLimitError) as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    except safe_files.UnsafePathError as e:
        raise HTTPException(status_code=403, detail=f"{e} Delete the link in the Files tab.") from e
    except disk_space.NotEnoughSpace as e:
        raise HTTPException(status_code=507, detail=str(e)) from e
    except backups.NotSavedError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Isopod couldn't change the server's files: {e.strerror or 'unknown error'}.") from e


@app.get("/api/instances/{instance_id}/worlds")
def get_worlds(instance_id: str):
    """The server's worlds, the one in use first."""
    path = get_instance_path(instance_id)
    env = world_env(path)
    return {
        "worlds": worlds.list_worlds(path, env),
        "bedrock": bedrock.is_bedrock(env.get("TYPE")),
        # Whether starting a dimension over can be undone
        "snapshots": backups.get_settings(get_instance_meta(path))["snapshot_keep"] > 0,
    }


@app.post("/api/instances/{instance_id}/worlds/reset")
async def reset_world_dimension(instance_id: str, req: ResetDimensionRequest):
    """Delete The Nether or The End of a world. The server makes it anew when it starts."""
    path = get_instance_path(instance_id)
    env = world_env(path)
    if bedrock.is_bedrock(env.get("TYPE")):
        raise HTTPException(status_code=400, detail="Bedrock servers keep all dimensions in one place, so one of them can't be reset.")

    def reset() -> Optional[dict]:
        # Also not while Docker is about to restart it
        if datapack_state(path) != datapacks.STOPPED:
            raise HTTPException(status_code=409, detail="Stop the server before resetting a dimension.")
        name = worlds.DIMENSION_NAMES[req.dimension]
        if not worlds.dimension_folders(os.path.join(path, "data"), worlds.world_folders(path, env, req.world), req.dimension):
            raise worlds.WorldNotFound(f"{name} isn't there. The server makes it when it starts.")
        snapshot = take_pre_update_snapshot(path, f"Before resetting {name} of {req.world}", fresh=True)
        if req.snapshot and not snapshot:
            raise HTTPException(status_code=409, detail="Snapshots were turned off for this server meanwhile, so this couldn't be undone. Nothing was reset.")
        with backups.archive_lock(path):
            worlds.reset_dimension(path, env, req.world, req.dimension)
        return snapshot
    with world_errors(), server_operations.operation(path, "world"):
        return {"snapshot": await server_operations.in_thread(reset)}


@app.post("/api/instances/{instance_id}/worlds/duplicate")
def duplicate_world(instance_id: str, req: DuplicateWorldRequest):
    path = get_instance_path(instance_id)
    cancelled = threading.Event()
    with world_errors(), server_operations.copying(path, cancelled):
        try:
            name = worlds.duplicate(path, world_env(path), req.world, req.name, cancelled, is_instance_idle)
        except backups.CopyCancelled:
            raise HTTPException(status_code=409, detail="The server was stopped or deleted meanwhile, so the world wasn't duplicated.")
        records = get_instance_meta(path).get(DATAPACK_RECORDS) or {}
        prefix = f"{req.world}/"
        _record_datapacks(path, name, {key[len(prefix):]: record for key, record in records.items() if key.startswith(prefix)})
        return {"name": name}


@app.post("/api/instances/{instance_id}/worlds/export")
async def start_world_export(instance_id: str, req: WorldRequest, request: Request):
    """Prepare a world as a zip. The answer comes when it's ready and says where to download it, once."""
    path = get_instance_path(instance_id)
    env = world_env(path)
    with world_errors():
        await asyncio.to_thread(worlds.world_folders, path, env, req.world)
        file = await copy_while_connected(request, path, lambda cancelled: worlds.export(path, env, req.world, cancelled, is_instance_idle))
    ending = ".mcworld" if bedrock.is_bedrock(env.get("TYPE")) else ".zip"
    name = os.path.basename(path)
    filename = export_filename(path)[:-len(".zip")] + f" - {req.world}{ending}"
    return {"download": f"/api/instances/{name}/worlds/export/{prepared_exports.add(name, file, filename)}"}


@app.get("/api/instances/{instance_id}/worlds/export/{token}")
async def download_world_export(instance_id: str, token: str):
    return await download_export(instance_id, token)


DATAPACKS_REASON = "Before changing datapacks"
DATAPACK_RECORDS = "datapack_files"


def datapack_state(path: str) -> str:
    """What the server can do about its datapacks now."""
    up = _containers_up(path)
    if up is None:
        raise HTTPException(status_code=503, detail="Couldn't check server status via Docker. Check that Docker is running and retry.")
    if not up:
        return datapacks.STOPPED
    return datapacks.READY if all(c.status == "running" for c in up) and not is_instance_idle(path) else datapacks.BUSY


def datapack_world(path: str, name: str) -> datapacks.World:
    """The datapacks of a world, also of the one the server is going to make."""
    env = world_env(path)
    if bedrock.is_bedrock(env.get("TYPE")):
        raise HTTPException(status_code=400, detail="Bedrock servers have add-ons instead of datapacks.")
    data_dir = os.path.join(path, "data")
    used = worlds.level_name(data_dir, env)
    in_use = name == used
    # From here on it's a name from the server's files or settings, not from the request
    name = used if in_use and not os.path.exists(os.path.join(data_dir, used, "level.dat")) else worlds.world_folders(path, env, name)[0]
    version = env.get("VERSION")
    with contextlib.suppress(level_dat.LevelDatError):
        version = level_dat.read(os.path.join(data_dir, name, "level.dat"), data_dir).text(("Data", "Version", "Name")) or version
    if datapacks.too_old(version):
        raise HTTPException(status_code=400, detail="Datapacks need Minecraft 1.13 or newer.")
    return datapacks.World(path, name, in_use, datapack_state(path))


def _record_datapacks(path: str, world: str, changes: Dict[str, Optional[dict]]) -> None:
    """Remember which files came from which Modrinth project."""
    record_files(path, {f"{world}/{name}": record for name, record in changes.items()}, DATAPACK_RECORDS)


def _add_datapacks(path: str, world: str, packs: Dict[str, str], records: Dict[str, dict]) -> dict:
    """Add packs, with where they come from if that's Modrinth. Then older files of the same projects go."""
    packs = {datapacks.added_name(path, name): pack for name, pack in packs.items()}
    records = {datapacks.added_name(path, name): record for name, record in records.items()}
    with world_errors():
        datapack_world(path, world)
        take_pre_update_snapshot(path, DATAPACKS_REASON)
        with server_operations.operation(path, "world"):
            shown = datapack_world(path, world)
            projects = {record["project"] for record in records.values()}
            before = get_instance_meta(path).get(DATAPACK_RECORDS) or {}
            old = [key[len(world) + 1:] for key, record in before.items()
                   if key.startswith(f"{world}/") and record.get("project") in projects and key[len(world) + 1:] not in packs]
            active, problem = shown.add(packs)
            _record_datapacks(path, world, {name: records.get(name) for name in packs})
            # If the server doesn't take the new one, the older one may still work
            if old and not problem:
                there = {pack["filename"] for pack in shown.packs()}
                for name in old:
                    for filename in {name, f"{name}.disabled"} & there:
                        shown.remove(filename)
                _record_datapacks(path, world, {name: None for name in old})
    return {"installed": list(packs), "active": active, "problem": problem}


@app.get("/api/instances/{instance_id}/datapacks")
def get_datapacks(instance_id: str, world: str):
    path = get_instance_path(instance_id)
    with world_errors():
        shown = datapack_world(path, world)
        packs = shown.packs()
    records = get_instance_meta(path).get(DATAPACK_RECORDS) or {}
    for pack in packs:
        record = records.get(f"{world}/{re.sub(r'[.]disabled$', '', pack['filename'])}") or {}
        pack.update({key: record.get(key) for key in ("project", "name", "icon_url", "url")})
    # Not "ready" any more if it turned out that the server is starting
    return {"packs": packs, "state": shown.state}


# Names of files in a folder come with it. A folder with thousands of files is normal for a datapack.
@app.post("/api/instances/{instance_id}/datapacks/upload")
async def upload_datapack(instance_id: str, request: Request):
    """Add one .zip, or all files of one folder, each under its path that starts with the folder's name."""
    path = get_instance_path(instance_id)
    async with request.form(max_files=datapacks.MAX_FILES, max_fields=5) as form:
        world, files = form.get("world"), [f for f in form.getlist("files") if not isinstance(f, str)]
        if not isinstance(world, str) or not files:
            raise HTTPException(status_code=422, detail="The world or the files are missing.")
        first = (files[0].filename or "").replace("\\", "/")
        label = first.split("/")[0]
        with tempfile.TemporaryDirectory() as uploads, world_errors():
            archive, pack = os.path.join(uploads, "upload.zip"), os.path.join(uploads, "pack.zip")
            if "/" in first:
                name = datapacks.pack_name(label)
                await _zip_uploads(files, archive, label)
            elif len(files) == 1 and first.lower().endswith(".zip"):
                name = datapacks.pack_name(first)
                await content_limits.save_upload_bounded(files[0], archive, max_bytes=datapacks.MAX_UPLOAD_BYTES, label=label)
            else:
                raise HTTPException(status_code=400, detail="Choose a .zip file or a folder.")
            try:
                await asyncio.to_thread(datapacks.prepare, archive, pack, label)
            except datapacks.DatapackError as e:
                raise HTTPException(status_code=400, detail=f"{label} wasn't added. {e}")
            return await asyncio.to_thread(_add_datapacks, path, world, {name: pack}, {})


async def _zip_uploads(files: List[UploadFile], archive: str, label: str) -> None:
    written = 0
    seen = set()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zipf:
        for file in files:
            name = (file.filename or "").replace("\\", "/")
            parts = name.split("/")
            if any(p in ("", ".", "..") for p in parts) or parts[0] != label or name in seen:
                raise HTTPException(status_code=400, detail=f"{label} wasn't added. It has a file with a name that can't be used.")
            seen.add(name)
            # Its paths start with the folder, like a zip of the folder. prepare takes that off again.
            with zipf.open(name, "w") as out:
                while chunk := await file.read(content_limits.CHUNK_SIZE):
                    written += len(chunk)
                    if written > datapacks.MAX_UPLOAD_BYTES:
                        raise content_limits.ContentLimitError(
                            f"{label} exceeds the {content_limits.format_limit(datapacks.MAX_UPLOAD_BYTES)} upload limit.", status_code=413)
                    await asyncio.to_thread(out.write, chunk)


class DatapackRequest(WorldRequest):
    filename: str


class ToggleDatapackRequest(DatapackRequest):
    enabled: bool


@app.post("/api/instances/{instance_id}/datapacks/toggle")
def toggle_datapack(instance_id: str, req: ToggleDatapackRequest):
    path = get_instance_path(instance_id)
    with world_errors():
        datapack_world(path, req.world)
        take_pre_update_snapshot(path, DATAPACKS_REASON)
        with server_operations.operation(path, "world"):
            return {"filename": datapack_world(path, req.world).toggle(req.filename, req.enabled)}


@app.post("/api/instances/{instance_id}/datapacks/delete")
def delete_datapack(instance_id: str, req: DatapackRequest):
    path = get_instance_path(instance_id)
    with world_errors():
        datapack_world(path, req.world)
        take_pre_update_snapshot(path, DATAPACKS_REASON)
        with server_operations.operation(path, "world"):
            datapack_world(path, req.world).remove(req.filename)
            _record_datapacks(path, req.world, {req.filename.removesuffix(".disabled"): None})
    return {"deleted": True}


class InstallDatapackRequest(WorldRequest):
    project_id: str


@app.post("/api/instances/{instance_id}/datapacks/install")
async def install_datapack(instance_id: str, req: InstallDatapackRequest):
    """Download a datapack from Modrinth, with the ones it requires. Installing one again gets its newest version."""
    path = get_instance_path(instance_id)
    env = world_env(path)
    with world_errors():
        await asyncio.to_thread(datapack_world, path, req.world)
    # Nothing goes in the world until everything is here
    with tempfile.TemporaryDirectory() as downloads:
        packs: Dict[str, str] = {}
        records: Dict[str, dict] = {}
        try:
            async with httpx.AsyncClient(timeout=45.0, follow_redirects=True) as client:
                mc_version = await real_mc_version(env.get("VERSION") or "latest", env.get("TYPE"))
                found = await _find_projects(client, req.project_id, ["datapack"], mc_version, "datapack", f"Minecraft {mc_version}")
                for index, (project, file) in enumerate(found):
                    # From Modrinth, so it may not be a path (#221). pack_name leaves nothing of one.
                    name = datapacks.pack_name(file.get("filename") or project["id"])
                    source, pack = os.path.join(downloads, f"{index}.zip"), os.path.join(downloads, f"{index}.pack.zip")
                    await content_limits.stream_download_to_file(
                        client, file["url"], source,
                        max_bytes=datapacks.MAX_UPLOAD_BYTES,
                        deadline_seconds=content_limits.DEFAULT_DOWNLOAD_DEADLINE,
                        follow_redirects=True,
                        label=f"The download of {project['title']}",
                        published=PublishedFile.modrinth(file),
                    )
                    await asyncio.to_thread(datapacks.prepare, source, pack, project["title"])
                    packs[name] = pack
                    records[name] = {"project": project["id"], "name": project["title"], "icon_url": project.get("icon_url"),
                                     "url": f"https://modrinth.com/datapack/{(project.get('slug') or project['id'])}"}
        except datapacks.DatapackError as e:
            raise HTTPException(status_code=409, detail=f"{e} Nothing was installed.") from e
        except (content_limits.ContentLimitError, MismatchError) as e:
            raise HTTPException(status_code=502, detail=f"{e} Nothing was installed.") from e
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            raise HTTPException(status_code=502, detail="Modrinth didn't answer, or its answer couldn't be read. Nothing was installed.") from e
        return await asyncio.to_thread(_add_datapacks, path, req.world, packs, records)


def check_import_port(port: Optional[int], bedrock_server: bool) -> None:
    low, high = port_limits(bedrock_server)
    if port is not None and not low <= port <= high:
        raise HTTPException(status_code=400, detail=f"Port must be between {low} and {high}.")


def find_import_entry(folder: str) -> Tuple[Optional[str], Optional[str]]:
    """The docker-compose.yml of a server export, and the level.dat of a world, in an extracted import."""
    compose, level_dat = [], []
    for root, _dirs, files in os.walk(folder):
        for file in files:
            if file.lower() in ('docker-compose.yml', 'docker-compose.yaml'):
                compose.append(os.path.join(root, file))
            if file.lower() == 'level.dat':
                level_dat.append(os.path.join(root, file))

    # The outer one is what was exported. A server or a world can have any file somewhere in it.
    def outer(found: List[str]) -> Optional[str]:
        return min(found, key=lambda path: (path.count(os.sep), path), default=None)
    return outer(compose), outer(level_dat)

@app.post("/api/instances/import")
async def import_instance(
    file: UploadFile = File(...),
    name: Optional[str] = Form(None),
    port: Optional[str] = Form(None),
    difficulty: Optional[str] = Form(None),
    gamemode: Optional[str] = Form(None),
    seed: Optional[str] = Form(None),
    level_type: Optional[str] = Form(None),
    generate_structures: Optional[str] = Form(None),
    memory: Optional[str] = Form(None),
    group: Optional[str] = Form(None),
    eula_accepted: Optional[str] = Form(None),
    # JSON object of server.properties settings as itzg env vars (#89)
    properties: Optional[str] = Form(None)
):
    if (eula_accepted or "").lower() != "true":
        raise HTTPException(status_code=400, detail=EULA_REQUIRED)
    try:
        # Called directly (as in tests), a left-out field is its Form() default, not a string
        requested_properties = json.loads(properties) if isinstance(properties, str) and properties else {}
        if not isinstance(requested_properties, dict):
            raise ValueError
    except ValueError:
        raise HTTPException(status_code=400, detail="Server settings must be a JSON object.")
    memory = memory.strip() if isinstance(memory, str) else ""
    if memory:
        memory = creation_memory(memory)
    if not file.filename.endswith('.zip'):
        raise HTTPException(status_code=400, detail="Only .zip files are supported")
        
    # Stream uploaded zip with a hard size budget before creating the instance folder (#222)
    tmp_path = target_path = None
    try:
        try:
            disk_space.require(tempfile.gettempdir(), file.size or 0, "this import archive")
            with disk_space.guard(tempfile.gettempdir(), "this import archive") as check:
                tmp_fd, tmp_path = tempfile.mkstemp(suffix=".zip")
                os.close(tmp_fd)
                await content_limits.save_upload_bounded(
                    file,
                    tmp_path,
                    max_bytes=content_limits.MAX_IMPORT_ARCHIVE_BYTES,
                    label="Import archive",
                    check=check,
                )
        except disk_space.NotEnoughSpace as e:
            raise HTTPException(status_code=507, detail=str(e))
        except content_limits.ContentLimitError as e:
            raise HTTPException(status_code=e.status_code, detail=str(e))

        # Generate a unique slug for the new instance
        typed_name = typed_server_name(name) if isinstance(name, str) else ""
        base_name = typed_name or clean_server_name(file.filename.rsplit('.', 1)[0])[:MAX_SERVER_NAME] or "Imported server"
        # An ID only has a-z and 0-9, which a file's name may have none of
        id_name = base_name if typed_name or generate_slug(base_name) else "imported-server"

        def reserve_name() -> str:
            nonlocal target_path
            with _publishing:
                slug, path = new_instance_dir(id_name)
                os.makedirs(path)
                # Set here, so it's removed if the request is cancelled now
                target_path = path
                return slug
        new_slug = await server_operations.in_thread(reserve_name)
        new_name = numbered_name(base_name, generate_slug(id_name), new_slug)

        port_val = None
        if isinstance(port, str) and port:
            try:
                port_val = int(port)
            except ValueError:
                pass
                
        gen_struct_bool = True
        if isinstance(generate_structures, str):
            gen_struct_bool = generate_structures.lower() == 'true'

        temp_extract_dir = os.path.join(target_path, "temp_extract")
        os.makedirs(temp_extract_dir, exist_ok=True)
        import_budget = content_limits.ArchiveBudget(
            max_members=content_limits.IMPORT_MAX_MEMBERS,
            max_member_bytes=content_limits.IMPORT_MAX_MEMBER_BYTES,
            max_total_bytes=content_limits.IMPORT_MAX_EXPANDED_BYTES,
            deadline_seconds=content_limits.DEFAULT_EXTRACT_DEADLINE,
            label="Import archive",
        )
        try:
            await content_limits.run_bounded(
                content_limits.extract_zip_archive,
                tmp_path,
                temp_extract_dir,
                import_budget,
                timeout=content_limits.DEFAULT_EXTRACT_DEADLINE,
                budget=import_budget,
                pool="extract",
                on_late_cleanup=lambda p=target_path: shutil.rmtree(p, ignore_errors=True),
            )
        except content_limits.ContentLimitError as e:
            raise HTTPException(status_code=e.status_code, detail=str(e))
        except zipfile.BadZipFile:
            raise HTTPException(status_code=400, detail="Invalid or corrupted .zip archive.")
                        
        def free_ports(service: dict) -> None:
            """Ports no other server has, among those that players can reach. Hold _publishing."""
            try:
                bedrock.reassign_ports(service, used_host_ports(new_slug), port_val, port_limits)
            except ValueError as e:
                raise HTTPException(status_code=409, detail=str(e)) from e

        def write_import_compose(shown_name: str, java_env: Dict[str, str]) -> None:
            """The docker-compose.yml of a new Java server, with what was chosen in the import form. Hold _publishing."""
            # The names come from the uploaded file, which whoever shared it chose
            env = {
                "EULA": "TRUE",
                **java_env,
                "MOTD": f"{shown_name}{MOTD_SUFFIX}",
                "ENABLE_RCON": "true",
                "SEED": seed or "",
                "LEVEL_TYPE": level_type or "DEFAULT",
                "DIFFICULTY": difficulty or "easy",
                "MODE": gamemode or "survival",
                "GENERATE_STRUCTURES": "true" if gen_struct_bool else "false",
                "JVM_OPTS": "--add-opens java.base/sun.misc=ALL-UNNAMED",
            }
            try:
                props = server_properties.validate(requested_properties, "VANILLA")
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
            service = {
                "image": default_java_image(java_env),
                "container_name": f"isopod_{new_slug}",
                "ports": ["25565:25565"],
                "environment": apply_env_overrides([f"{k}={v}" for k, v in env.items()], props),
                "volumes": ["./data:/data"],
                "restart": "unless-stopped",
            }
            free_ports(service)
            instance_compose.write_yaml(os.path.join(target_path, "docker-compose.yml"), {"services": {"mc": service}})

        compose_file_found, level_dat_found = await asyncio.to_thread(find_import_entry, temp_extract_dir)
        launcher_found = await asyncio.to_thread(launcher_instances.find, temp_extract_dir)
        # The outer one is what was exported. A pack can have any file somewhere in it.
        if launcher_found and any(os.path.dirname(other).count(os.sep) <= launcher_found.count(os.sep)
                                  for other in (compose_file_found, level_dat_found) if other):
            launcher_found = None

        if not compose_file_found and not level_dat_found and not launcher_found:
            raise HTTPException(
                status_code=400,
                detail="Isopod can't import this .zip. It needs to be an export of an Isopod server, a Prism Launcher or "
                       "MultiMC instance, or a singleplayer world with its level.dat."
            )

        warning = note = ""
        dropped: List[str] = []
        if launcher_found:
            check_import_port(port_val, False)
            data_dir = os.path.join(target_path, "data")

            def take() -> Tuple[launcher_instances.Instance, launcher_instances.Taken]:
                instance = launcher_instances.read(launcher_found)
                taken = launcher_instances.take(launcher_found, data_dir)
                if instance.icon:
                    try:
                        with safe_files.open_inside(launcher_found, instance.icon) as f:
                            write_instance_icons(target_path, canonicalize_icon_png(f.read(content_limits.MAX_IMAGE_BYTES + 1)))
                    except (OSError, ValueError, HTTPException, content_limits.ContentLimitError) as e:
                        print(f"Left out the icon of an import: {e}")
                shutil.rmtree(temp_extract_dir)
                return instance, taken
            try:
                instance, taken = await server_operations.in_thread(take)
            except launcher_instances.LauncherError as e:
                raise HTTPException(status_code=400, detail=str(e)) from e
            instance_name = clean_server_name(instance.name)[:MAX_SERVER_NAME]
            suggested = memory_advice.suggest(taken.mods, None, await asyncio.to_thread(docker_host_memory))["memory"]
            java_env = {"TYPE": instance.type, "VERSION": instance.mc_version, "MEMORY": memory or suggested,
                        "MODRINTH_ALLOWED_VERSION_TYPE": "alpha"}
            if instance.loader_version:
                java_env[LOADER_VERSION_ENV[instance.type]] = instance.loader_version

            def publish() -> None:
                with _publishing:
                    shown = unused_name(instance_name) if instance_name and not typed_name else new_name
                    save_instance_meta(target_path, {"name": shown, "group": "No group", LAST_ACTIVE: 0})
                    write_import_compose(shown, java_env)
            await server_operations.in_thread(publish)
            note = launcher_instances.describe(instance, taken)
        elif compose_file_found:
            # The export's compose file is untrusted: rebuild it from what an Isopod server can have (#259)
            try:
                with open(compose_file_found, "r") as f:
                    exported = instance_compose.read_yaml(f)
                config, dropped = exported_compose.rebuild(
                    exported, new_slug, default_java_image, port_limits)
            except (yaml.YAMLError, UnicodeDecodeError, ValueError) as e:
                detail = str(e) if isinstance(e, ValueError) else "The export's docker-compose.yml couldn't be read."
                raise HTTPException(status_code=400, detail=detail)

            src_dir = os.path.dirname(compose_file_found)
            for item in os.listdir(src_dir):
                if item in exported_compose.ROOT_ENTRIES and item != "docker-compose.yml":
                    shutil.move(os.path.join(src_dir, item), os.path.join(target_path, item))
                elif item != os.path.basename(compose_file_found):
                    dropped.append(f"file {item}")

            if os.path.exists(temp_extract_dir):
                await server_operations.in_thread(shutil.rmtree, temp_extract_dir)

            # Without a typed name, an export keeps its own
            exported_name = clean_server_name(get_instance_meta(target_path).get("name"))[:MAX_SERVER_NAME]

            service = config["services"]["mc"]
            check_import_port(port_val, service.get("image") == bedrock.BEDROCK_IMAGE)
            def publish() -> None:
                with _publishing:
                    free_ports(service)
                    sync_bedrock_port_env(service)

                    env = env_as_dict(service["environment"])
                    # The user accepted the EULA for this import
                    env["EULA"] = "TRUE"
                    overrides = {"DIFFICULTY": difficulty, "MODE": gamemode, "SEED": seed,
                                 "LEVEL_TYPE": level_type, "MEMORY": memory}
                    if generate_structures is not None:
                        overrides["GENERATE_STRUCTURES"] = "true" if gen_struct_bool else "false"
                    env.update({k: v for k, v in overrides.items() if v})
                    try:
                        # The import form can't tell a Bedrock export from a Java one, so it offers the Java
                        # settings; only the ones this server has are applied
                        known = {f["env"] for f in server_properties.fields(env.get("TYPE"))}
                        props = server_properties.validate(
                            {k: v for k, v in requested_properties.items() if k in known}, env.get("TYPE"))
                    except ValueError as e:
                        raise HTTPException(status_code=400, detail=str(e))
                    env.update(props)
                    service["environment"] = [f"{k}={v}" for k, v in env.items()]
                    # Nobody else can take the name between here and the Compose file, which lists the server
                    save_instance_meta(target_path, {
                        "name": unused_name(exported_name) if exported_name and not typed_name else new_name, LAST_ACTIVE: 0,
                        **uptime.NEW, **hostname_proxy.NEW})
                    change_instance_meta(target_path, schedules.turned_off)
                    instance_compose.write_yaml(os.path.join(target_path, "docker-compose.yml"), config)
            await server_operations.in_thread(publish)
            warning = exported_compose.describe(dropped)
        else:
            src_dir = os.path.dirname(level_dat_found)
            world_dir = os.path.join(target_path, "data", "world")
            os.makedirs(world_dir, exist_ok=True)
            for item in os.listdir(src_dir):
                src_item = os.path.join(src_dir, item)
                dst_item = os.path.join(world_dir, item)
                shutil.move(src_item, dst_item)
                
            if os.path.exists(temp_extract_dir):
                await server_operations.in_thread(shutil.rmtree, temp_extract_dir)
                                
            save_instance_meta(target_path, {"name": new_name, "group": "No group", LAST_ACTIVE: 0})
            # Generate the default docker-compose.yml for this single player world
            check_import_port(port_val, False)
            def publish() -> None:
                with _publishing:
                    write_import_compose(new_name, {"TYPE": "VANILLA", "VERSION": "latest", "MEMORY": memory or "2G"})
            await server_operations.in_thread(publish)

        # Server exports bring their own meta; an explicit group from the import form wins
        if group and group != "No group":
            save_instance_meta(target_path, {"group": group})

        result = {"id": new_slug, "message": "Instance imported successfully"}
        if note:
            result["note"] = note
        if warning:
            result["warning"] = warning
            result["dropped"] = dropped
        return result
    except BaseException as e:
        if target_path:
            await server_operations.in_thread(shutil.rmtree, target_path, ignore_errors=True)
        if isinstance(e, HTTPException):
            raise e
        if isinstance(e, asyncio.CancelledError):
            raise
        raise HTTPException(status_code=500, detail=f"Extraction failed: {str(e)}")
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.remove(tmp_path)

def find_mc_container(instance_id: str):
    """The instance's `mc` container, running or not, or None if it has none."""
    client = get_docker_client()
    if not client:
        return None
    for project in instance_compose.project_names(instance_id):
        filters = {"label": [f"com.docker.compose.project={project}", "com.docker.compose.service=mc"]}
        try:
            containers = client.containers.list(all=True, filters=filters)
        except Exception:
            return None
        if containers:
            # A recreate can briefly leave the old container next to the new one
            return max(containers, key=console_stream.started_at)
    return None

@app.get("/api/instances/{instance_id}/console/stream")
async def stream_console(instance_id: str, request: Request):
    """The server's console output from container start, live (#210). See backend/console_stream.py."""
    get_instance_path(instance_id)

    async def still_allowed() -> bool:
        try:
            return await asyncio.to_thread(request.state.still_allowed)
        except auth.AuthStoreError:
            return False
    return StreamingResponse(
        console_stream.while_allowed(
            console_stream.stream(lambda: find_mc_container(instance_id), request.is_disconnected), still_allowed),
        media_type="text/event-stream",
        # No buffering in nginx and the like, or the console arrives in lumps
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

@app.post("/api/instances/{instance_id}/command")
def execute_command(instance_id: str, req: CommandRequest):
    """Execute a command on the 'mc' service of the instance using docker compose exec."""
    path = get_instance_path(instance_id)
    if bedrock.is_bedrock(read_compose_env(path).get("TYPE")):
        # Bedrock has no RCON; the reply is read back from the server log
        ok, output = bedrock.run_command(path, req.command)
        return {"output": output, "success": ok}
    if pumpkin.runs_in(path):
        try:
            ok, output = pumpkin.run_command(path, req.command)
        except TimeoutError:
            ok, output = False, pumpkin.NOT_ANSWERED
        return {"output": output, "success": ok}
    # Using 'docker compose exec mc rcon-cli -- [command]'. Without the --, a command could be an option
    # like --host, which sends the RCON password elsewhere.
    # rcon-cli is the built-in helper in itzg/minecraft-server
    cmd = instance_compose.command(path, "exec", "-T", "mc", "rcon-cli", "--", req.command)
    try:
        # Check if running
        result = subprocess.run(cmd, cwd=path, capture_output=True, text=True, timeout=10)
        return {
            "output": result.stdout + result.stderr,
            "success": result.returncode == 0
        }
    except Exception as e:
        print(f"Failed to run command on {instance_id}: {e}")
        return {"output": "Couldn't run the command on the server.", "success": False}

class PlayerActionRequest(BaseModel):
    action: str
    reason: Optional[str] = None
    message: Optional[str] = None
    target: Optional[str] = None

@app.get("/api/instances/{instance_id}/players")
def get_online_players(instance_id: str):
    """Who is online right now, from RCON `list` (Bedrock: the server log). Only meaningful while the server is Online."""
    path = get_instance_path(instance_id)
    return players.online_players(instance_id, path, bedrock.is_bedrock(read_compose_env(path).get("TYPE")))

@app.get("/api/instances/{instance_id}/bans")
def get_banned_players(instance_id: str):
    """Banned players, read from banned-players.json. Works whether or not the server is running."""
    path = get_instance_path(instance_id)
    return players.read_bans(pumpkin.access_dir(os.path.join(path, "data"), read_compose_env(path).get("TYPE")))

@app.post("/api/instances/{instance_id}/players/{name}/action")
@one_player_change_at_a_time
def player_action(instance_id: str, name: str, req: PlayerActionRequest):
    """Kick, ban, unban, op/deop, whitelist, message or teleport one player.

    Op and whitelist changes go through User Management so they survive a restart (the
    access files are rebuilt from users.json); the rest are plain RCON commands.
    """
    path = get_instance_path(instance_id)
    if req.action not in players.ACTIONS:
        raise HTTPException(status_code=400, detail=f"Unknown action: {req.action}")
    if not players.is_valid_name(name):
        raise HTTPException(status_code=400, detail="Invalid player name")

    if req.action in ("op", "deop", "whitelist_add", "whitelist_remove"):
        users, wl_enabled = get_instance_users_internal(instance_id)
        user = next((u for u in users if u.get("name", "").lower() == name.lower()), None)
        if user is None:
            user = {"name": name, "uuid": None, "level": 0, "is_op": False, "whitelisted": False, "active": True}
            users.append(user)
        if req.action in ("op", "deop"):
            user["is_op"] = req.action == "op"
            user["level"] = 4 if req.action == "op" else 0
        else:
            user["whitelisted"] = req.action == "whitelist_add"
        # Pass the whitelist setting through: with it unset, the WHITELIST env var written here
        # makes the server image turn whitelist enforcement on at the next restart.
        result = update_instance_users(instance_id, [WhitelistUser(**u) for u in users], whitelist_enabled=wl_enabled)
        live_sync = result.get("live_sync") or {}
        action_label = req.action.replace("_", " ")
        if live_sync.get("status") == user_sync.STATUS_APPLIED:
            msg = f"{name}: {action_label} saved and applied live"
        elif live_sync.get("status") == user_sync.STATUS_SAVED_STOPPED:
            msg = f"{name}: {action_label} saved (will apply when the server starts)"
        else:
            msg = live_sync.get("summary") or f"{name}: {action_label} saved, but live sync is pending"
        return {"message": msg, "live_sync": live_sync}

    running, status_error = probe_instance_running(path)
    if running is None:
        raise HTTPException(status_code=503, detail=status_error or "Couldn't check whether the server is running.")
    if not running:
        if req.action != "pardon":
            raise HTTPException(status_code=409, detail="Start the server first; this action runs on the live server.")
        # Stopped: edit the ban list directly so a player can be unbanned without a restart
        if not players.remove_ban(pumpkin.access_dir(os.path.join(path, "data"), read_compose_env(path).get("TYPE")), name):
            raise HTTPException(status_code=400, detail=f"{name} isn't banned")
        return {"message": f"Unbanned {name}"}

    try:
        command = players.build_command(req.action, name, req.reason or "", req.message or "", req.target or "")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    ok, output = players.rcon(path, command)
    players.forget(instance_id)
    if not ok:
        raise HTTPException(status_code=400, detail=output or "RCON command failed")
    return {"message": output or "Done", "command": command}


class DockerStatusError(RuntimeError):
    """Raised when Docker cannot determine whether an instance container is running."""


class DockerStatusTimeout(DockerStatusError):
    """The Docker status probe exceeded its deadline."""


def is_instance_running(path: str) -> bool:
    try:
        result = subprocess.run(
            instance_compose.command(path, "ps", "--status", "running", "-q"),
            cwd=path, capture_output=True, text=True, timeout=10,
        )
    except subprocess.TimeoutExpired as e:
        raise DockerStatusTimeout("Docker didn't answer in time while checking server status.") from e
    except OSError as e:
        raise DockerStatusError("Couldn't check server status via Docker.") from e
    if result.returncode != 0:
        raise DockerStatusError("Couldn't check server status via Docker.")
    return bool(result.stdout.strip())


def probe_instance_running(path: str) -> Tuple[Optional[bool], Optional[str]]:
    """Return (True/False, None) when Docker answers, or (None, error) when status is unknown."""
    try:
        return bool(is_instance_running(path)), None
    except (subprocess.TimeoutExpired, DockerStatusTimeout):
        return None, "Docker didn't answer in time while checking server status."
    except Exception:
        return None, "Couldn't check server status via Docker. Check that Docker is running and retry."


def _count_for_delete(path: str) -> Optional[dict]:
    """How many backups go when a server is deleted, or None if that can't be found out. It's more than
    the listed ones if some were made before a global backup folder was set."""
    try:
        trash.check_backup_folder(SERVERS_DIR)
        saved, snapshots = backups.count_archives(path)
    except (trash.TrashError, OSError):
        return None
    return {"backups": saved, "snapshots": snapshots}

@app.get("/api/instances/{instance_id}/backups")
def get_backups(instance_id: str):
    path = get_instance_path(instance_id)
    return {
        "settings": backups.get_settings(get_instance_meta(path)),
        "last_scheduled": backups.last_scheduled(get_instance_meta(path)),
        "backups": backups.list_backups(path),
        "snapshots": backups.list_snapshots(path),
        "deleted_with_server": _count_for_delete(path),
        "pending_snapshot": get_instance_meta(path).get("pending_snapshot"),
        "worlds": backups.find_world_dirs(path),
        "location": backups.backups_dir(path),
    }

@app.put("/api/instances/{instance_id}/backups/settings")
def update_backup_settings(instance_id: str, req: BackupSettingsRequest):
    path = get_instance_path(instance_id)
    try:
        settings = backups.validate_settings(req.enabled, req.interval_hours, req.keep, req.snapshot_keep, req.on_start)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    save_instance_meta(path, {"backups": settings})
    if settings["snapshot_keep"]:
        backups.prune_snapshots(path, settings["snapshot_keep"])
    return settings

@app.post("/api/instances/{instance_id}/backups")
async def create_backup(instance_id: str):
    path = get_instance_path(instance_id)
    try:
        backup = await asyncio.to_thread(backups.back_up_now, path, backups.get_settings(get_instance_meta(path))["keep"])
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    with contextlib.suppress(OSError):
        change_instance_meta(path, backups.settle_failure)
    return backup

@app.get("/api/instances/{instance_id}/backups/{name}")
def download_backup(instance_id: str, name: str):
    path = get_instance_path(instance_id)
    try:
        file_path = backups.backup_file_path(path, name)
    except (ValueError, FileNotFoundError):
        raise HTTPException(status_code=404, detail="Backup not found")
    return FileResponse(file_path, media_type="application/zip", filename=f"{instance_id}-{name}")

@app.delete("/api/instances/{instance_id}/backups/{name}")
def delete_backup(instance_id: str, name: str):
    path = get_instance_path(instance_id)
    try:
        os.remove(backups.backup_file_path(path, name))
    except (ValueError, FileNotFoundError):
        raise HTTPException(status_code=404, detail="Backup not found")
    clear_pending_snapshot(path, name)
    return {"deleted": name}

@app.delete("/api/instances/{instance_id}/snapshots/pending")
def dismiss_pending_snapshot(instance_id: str):
    path = get_instance_path(instance_id)
    clear_pending_snapshot(path)
    return {"dismissed": True}

@app.post("/api/instances/{instance_id}/backups/{name}/restore")
async def restore_backup(instance_id: str, name: str):
    path = get_instance_path(instance_id)
    with server_operations.operation(path, "restore"):
        if await asyncio.to_thread(is_instance_running, path):
            raise HTTPException(status_code=409, detail="Stop the server before restoring a backup.")
        try:
            worlds = await server_operations.in_thread(backups.restore_backup, path, name)
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="Backup not found")
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        # A snapshot has the Compose file, with the port from back then
        moved_ports = await server_operations.in_thread(_keep_ports_apart, path) if name.startswith("snapshot-") else []
    clear_pending_snapshot(path, name)
    return {"restored": worlds, "moved_ports": moved_ports}


def _keep_ports_apart(path: str) -> list:
    with _publishing:
        try:
            return _fit_in_again(path, os.path.basename(path))
        except (ValueError, OSError) as e:
            # Its files are back. Starting it says that the port is taken.
            print(f"Couldn't check the ports of {os.path.basename(path)}: {e}")
            return []

# Compose settings that change what the server runs. Changing any of them takes a snapshot first.
UPDATE_ENV_KEYS = {
    "VERSION": "Minecraft version",
    "TYPE": "server type",
    "FABRIC_LOADER_VERSION": "Fabric loader version",
    "FORGE_VERSION": "Forge version",
    "NEOFORGE_VERSION": "NeoForge version",
    "QUILT_LOADER_VERSION": "Quilt loader version",
    "PAPER_BUILD": "Paper build",
    "PURPUR_BUILD": "Purpur build",
    "FOLIABUILD": "Folia build",
    "MOHIST_BUILD": "Mohist or Youer build",
    "LOADER_VERSION": "loader version",
    "MODRINTH_MODPACK": "modpack",
    "MODRINTH_VERSION": "modpack version",
    "MODRINTH_PROJECTS": "mods",
    "MODRINTH_DISABLED": "mods",
    "CURSEFORGE_FILES": "mods",
    "CURSEFORGE_DISABLED": "mods",
    technic.VERSION: "modpack version",
    "ISOPOD_CROSSPLAY": "Bedrock cross-play",
}
UPDATE_ENV_PREFIXES = ("CF_",)

def env_as_dict(env) -> dict:
    if isinstance(env, dict):
        return {k: "" if v is None else str(v) for k, v in env.items()}
    result = {}
    for item in env or []:
        if "=" in str(item):
            k, v = str(item).split("=", 1)
            result[k] = v
    return result

def describe_update(old_env: dict, new_env: dict) -> Optional[str]:
    """Describe the update-relevant changes between two compose environments, or None if there are none."""
    new_env = env_as_dict(new_env)
    keys = set(UPDATE_ENV_KEYS) | {k for k in set(old_env) | set(new_env) if k.startswith(UPDATE_ENV_PREFIXES)}
    changed = sorted(k for k in keys if (old_env.get(k) or "") != (new_env.get(k) or ""))
    if not changed:
        return None
    for key in ("VERSION", "TYPE"):
        if key in changed and old_env.get(key) and new_env.get(key):
            return f"Before changing {UPDATE_ENV_KEYS[key]} {old_env[key]} \u2192 {new_env[key]}"
    labels = []
    for key in changed:
        label = UPDATE_ENV_KEYS.get(key, "CurseForge settings")
        if label not in labels:
            labels.append(label)
    if is_plugin_server(new_env.get("TYPE")):
        labels = ["plugins" if label == "mods" else label for label in labels]
    return "Before changing " + ", ".join(labels)

def mark_mods_changed(instance_id: str) -> None:
    """A server only loads its mods when it starts, so until then the dashboard says it needs a restart."""
    try_save_instance_meta(get_instance_path(instance_id), {"mods_changed_at": time.time()})

def before_changing_mods(instance_id: str) -> str:
    """The reason of a snapshot, in the words of the server's kind."""
    env = read_compose_env(get_instance_path(instance_id))
    return "Before changing " + ("plugins" if is_plugin_server(env.get("TYPE")) else "mods")

def take_pre_update_snapshot(path: str, reason: str, fresh: bool = False, requested: bool = False) -> Optional[dict]:
    """Snapshot the instance before an update, unless snapshots are off or one was just taken.
    fresh always takes a new one, so it records the current state even right after another change.
    A snapshot the user asked for by name (requested) is also always fresh, and kept whatever the settings say.
    """
    keep = backups.get_settings(get_instance_meta(path))["snapshot_keep"]
    if keep <= 0 and not requested:
        return None
    snapshot = None if fresh or requested else backups.recent_snapshot(path)
    if not snapshot:
        try:
            snapshot = backups.create_snapshot(path, reason)
        except Exception as e:
            skip_hint = "To update without one, untick the backup option." if requested else "To skip snapshots, set Snapshots to keep to 0 in the Backups tab."
            raise HTTPException(
                status_code=507 if isinstance(e, disk_space.NotEnoughSpace) else 500,
                detail=f"Couldn't take a snapshot before the change, so nothing was changed: {str(e).rstrip('.')}. {skip_hint}",
            )
        backups.prune_snapshots(path, max(keep, 1) if requested else keep)
    # 'changed' is when this change happened; the offer stays until the server starts fine after it.
    save_instance_meta(path, {"pending_snapshot": {
        "name": snapshot["name"], "reason": snapshot.get("reason") or reason, "changed": time.time(),
    }})
    return snapshot

def discard_pending_snapshot(path: str, pending: dict) -> None:
    """Stop offering this snapshot, unless a newer change has been recorded since it was read."""
    save_instance_meta(path, {"pending_snapshot": None}, only_if={"pending_snapshot": pending})

def clear_pending_snapshot(path: str, name: Optional[str] = None) -> None:
    pending = get_instance_meta(path).get("pending_snapshot")
    if pending and (name is None or pending.get("name") == name):
        discard_pending_snapshot(path, pending)

def _container_started_at(container) -> float:
    return _docker_time((container.attrs.get("State") or {}).get("StartedAt"))

def current_pending_snapshot(path: str, containers, is_ready: bool) -> Optional[dict]:
    """The snapshot to offer for rollback. Cleared once the server has started fine after the change."""
    pending = get_instance_meta(path).get("pending_snapshot")
    if not pending:
        return None
    try:
        backups.backup_file_path(path, pending.get("name", ""))
    except (ValueError, FileNotFoundError):
        discard_pending_snapshot(path, pending)
        return None
    if is_ready and any(_container_started_at(c) > pending.get("changed", 0) for c in containers):
        discard_pending_snapshot(path, pending)
        return None
    return pending

def _docker_time(value: Optional[str]) -> float:
    try:
        # Docker says the year 1 for never, and nanoseconds
        whole = datetime.strptime((value or "")[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
        fraction = re.match(r"\.\d{1,6}", value[19:])
        return max(0, whole + float(fraction.group(0) if fraction else 0))
    except ValueError:
        return 0

def _safe_logs(container) -> str:
    """The end of what a container printed since its last start. Docker keeps what it printed before that too."""
    since = _container_started_at(container)
    try:
        return container.logs(tail=200, **({"since": since} if since else {})).decode("utf-8", errors="replace")
    except Exception:
        return ""

def current_crash_state(path: str, containers, is_running: bool, dismissed: bool = False) -> Optional[dict]:
    """What the dashboard should say about crashes: crashed, restarting, halted, recovered, stopped
    with Isopod, or nothing. With `dismissed`, also what the user already closed."""
    meta = get_instance_meta(path)
    last = meta.get("last_crash")
    halted = meta.get("crash_loop_halted")
    if is_running:
        return {"state": "recovered", **last} if last else None
    if halted:
        return {"state": "halted", **(last or {}), "count": halted.get("count"), "failed_starts": bool(halted.get("failed_starts"))}
    for c in containers:
        state = c.attrs.get("State") or {}
        if state.get("Restarting") and last:
            return {"state": "restarting", **last}
        if state.get("Status") == "exited":
            finished = _docker_time(state.get("FinishedAt"))
            if finished <= max(meta.get("manual_stop_at") or 0, 0 if dismissed else meta.get("crash_dismissed_at") or 0):
                continue
            # However it exited: servers run on the Docker inside Isopod, which stops with it
            # A crash that was seen, or is in the server's log, right before that stays one.
            crashed = state.get("OOMKilled") or (last or {}).get("time", 0) >= finished - diagnostics.GAP_SLACK
            if not crashed and diagnostics.runs_own_docker() and isopod_runs.was_down(finished) \
                    and not (state.get("ExitCode") and (crashes.heap_exhausted(path) or crashes.HEAP_OOM in _safe_logs(c))):
                return {"state": "isopod", "time": finished}
            # Its exit code can say all is well
            if last and last.get("failed_start") and last["time"] >= finished - diagnostics.GAP_SLACK:
                return {"state": "crashed", **last}
            # Covers crashes the watchdog missed, e.g. while Isopod was down
            if state.get("ExitCode") or state.get("OOMKilled"):
                return {
                    "state": "crashed",
                    "time": finished,
                    "exit_code": state.get("ExitCode"),
                    "oom_killed": bool(state.get("OOMKilled")) or crashes.heap_exhausted(path)
                                  or crashes.HEAP_OOM in _safe_logs(c),
                }
    return None

@app.delete("/api/instances/{instance_id}/crash")
def dismiss_crash(instance_id: str):
    path = get_instance_path(instance_id)
    save_instance_meta(path, {"last_crash": None, "crash_loop_halted": None, "crash_dismissed_at": time.time()})
    return {"dismissed": True}

@app.get("/api/instances/{instance_id}/crash-report")
def get_crash_report(instance_id: str):
    path = get_instance_path(instance_id)
    mods_dir = get_instance_mods_dir(instance_id, create=False)
    mod_files = [e.name for e in os.scandir(mods_dir) if e.is_file()] if os.path.isdir(mods_dir) else []
    report = crashes.latest_crash_report(path, mod_files)
    rollback_info = None
    if report and report.get("suspects"):
        try:
            rollback_info = mod_rollback_suggestions(instance_id, report["suspects"], report["created"])
        except Exception as e:
            print(f"Error building rollback suggestions: {e}")
    # Out-of-memory kills, port conflicts and the like leave no report; the log tail shows those
    log_tail = ""
    try:
        result = subprocess.run(
            instance_compose.command(path, "logs", "--no-log-prefix", "--tail=80", "mc"),
            cwd=path, capture_output=True, text=True, timeout=10,
        )
        log_tail = diagnostics.ANSI.sub("", result.stdout)
    except Exception as e:
        print(f"Error reading logs for crash report: {e}")
    crashed_at = (get_instance_meta(path).get("last_crash") or {}).get("time")
    return {"report": report, "log_tail": log_tail, "rollback": rollback_info,
            "manual_downloads": manual_downloads.needed(path, crashed_at)}

def _mods_folder(instance_id: str) -> Tuple[str, str]:
    """The mods (or plugins) folder, and its path relative to the instance as snapshots store it."""
    path = get_instance_path(instance_id)
    mods_dir = get_instance_mods_dir(instance_id, create=False)
    return mods_dir, os.path.relpath(mods_dir, path).replace(os.sep, "/")

ROLLBACK_SNAPSHOT_REASON = "Before rolling back"

def _snapshot_history(path: str, folder: str, before: float) -> List[dict]:
    """Snapshots taken before a crash, newest first, with the jars and settings each recorded."""
    history = []
    for snap in backups.list_snapshots(path):
        # A rollback's own snapshot holds the jars that crashed; never offer those as the earlier version
        if snap["created"] > before or snap["reason"].startswith(ROLLBACK_SNAPSHOT_REASON):
            continue
        try:
            mods, env = rollback.read_snapshot(backups.backup_file_path(path, snap["name"]), folder)
        except (OSError, ValueError, zipfile.BadZipFile) as e:
            print(f"Skipping unreadable snapshot {snap['name']}: {e}")
            continue
        history.append({**snap, "mods": mods, "env": env})
    return history

def mod_rollback_suggestions(instance_id: str, suspects: List[str], before: float) -> dict:
    """Rollback suggestions for a crash's suspect mods, from the snapshots taken before it."""
    path = get_instance_path(instance_id)
    mods_dir, folder = _mods_folder(instance_id)
    current = rollback.read_mods_dir(mods_dir)
    history = _snapshot_history(path, folder, before)
    suggestions = rollback.suggest(suspects, current, history, read_compose_env(path), cf_installed_files(path), modrinth_installed_files(path))
    newest = history[0] if history else None
    return {
        "suggestions": suggestions,
        "snapshot": rollback.snapshot_info(newest) if newest else None,
        "changes": rollback.mod_changes(current, newest["mods"]) if newest else [],
    }

async def modrinth_pins(members: List[dict], previous: Dict[str, dict], env: dict) -> dict:
    """Look up the recorded jars on Modrinth by hash and pin their MODRINTH_PROJECTS entries to those versions."""
    wanted = [m for m in members if m["modrinth"]]
    if not wanted:
        return env
    hashes = [previous[m["id"]]["sha1"] for m in wanted]
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            res = await client.post("https://api.modrinth.com/v2/version_files", json={"hashes": hashes, "algorithm": "sha1"})
            if res.status_code != 200:
                raise HTTPException(status_code=502, detail=f"Modrinth returned {res.status_code} when looking up the previous versions.")
            versions = res.json() or {}
            project_ids = sorted({v["project_id"] for v in versions.values() if v.get("project_id")})
            slugs = {}
            if project_ids:
                res = await client.get("https://api.modrinth.com/v2/projects", params={"ids": json.dumps(project_ids)})
                if res.status_code == 200:
                    slugs = {p["id"]: p.get("slug") or p["id"] for p in res.json() or []}
    except httpx.HTTPError as e:
        raise HTTPException(status_code=502, detail=f"Couldn't reach Modrinth to look up the previous versions: {e}")
    pins = {}
    entries = {rollback.modrinth_entry_id(e).lower() for key in ("MODRINTH_PROJECTS", "MODRINTH_DISABLED")
               for e in (env.get(key) or "").split(",") if e.strip()}
    for m in wanted:
        version = versions.get(previous[m["id"]]["sha1"])
        keys = {version["project_id"].lower(), (slugs.get(version["project_id"]) or "").lower()} if version else set()
        if not keys & entries:
            raise HTTPException(
                status_code=409,
                detail=f"Couldn't find {m['name']} {m['previous']} on Modrinth, so Isopod can't hold it at that version. "
                       "Restore the whole snapshot instead.",
            )
        for key in keys & entries:
            pins[key] = version["id"]
    return rollback.pin_modrinth(env, pins)

class ModRollbackRequest(BaseModel):
    mod_id: str
    snapshot: str

@app.post("/api/instances/{instance_id}/crash-report/rollback")
async def rollback_crash_mod(instance_id: str, req: ModRollbackRequest):
    """Put a suspect mod (and the mods that changed with it) back to the jars a snapshot recorded."""
    path = get_instance_path(instance_id)
    with server_operations.operation(path, "rollback"):
        return await _rollback_crash_mod(instance_id, path, req)

async def _rollback_crash_mod(instance_id: str, path: str, req: ModRollbackRequest):
    if await asyncio.to_thread(is_instance_running, path):
        raise HTTPException(status_code=409, detail="Stop the server before rolling back a mod.")
    mods_dir, folder = _mods_folder(instance_id)

    chosen = next((s for s in backups.list_snapshots(path) if s["name"] == req.snapshot), None)
    if not chosen:
        raise HTTPException(status_code=404, detail="Snapshot not found")

    def plan():
        current = rollback.read_mods_dir(mods_dir)
        history = _snapshot_history(path, folder, chosen["created"])
        found = rollback.suggest([req.mod_id], current, history, read_compose_env(path), cf_installed_files(path), modrinth_installed_files(path))
        return current, history, (found[0] if found else None)

    current, history, suggestion = await asyncio.to_thread(plan)
    if not suggestion or suggestion["status"] != "previous_version" or (suggestion.get("snapshot") or {}).get("name") != req.snapshot:
        raise HTTPException(status_code=409, detail="The mods changed since the crash report was loaded. Refresh it and try again.")
    if not suggestion["available"]:
        raise HTTPException(status_code=409, detail=" ".join(suggestion.get("blockers") or ["This mod can't be rolled back."]))
    snap = next(s for s in history if s["name"] == req.snapshot)
    members = suggestion["group"]
    jars = await asyncio.to_thread(
        rollback.read_previous_jars, backups.backup_file_path(path, req.snapshot), members, snap["mods"])
    env = read_compose_env(path)
    new_env = await modrinth_pins(members, snap["mods"], env)
    # A fresh snapshot of the crashing setup, so the rollback itself can be undone
    await asyncio.to_thread(take_pre_update_snapshot, path, f"{ROLLBACK_SNAPSHOT_REASON} {suggestion['name']}", True)
    changed_env = {k: v for k, v in new_env.items() if env.get(k) != v}

    def swap():
        # Together, so a cancelled request can't leave old jars that the next start updates again
        written = rollback.swap_jars(mods_dir, members, current, jars)
        if changed_env:
            set_compose_env(path, changed_env)
        return written

    written = await server_operations.in_thread(swap)
    return {
        "restored": [{"name": m["name"], "version": m["previous"]} for m in members],
        "files": written,
        "pinned": sorted(changed_env),
    }

def _instance_path_for_project(project: str) -> Optional[str]:
    """Resolve Docker events to an Isopod instance by Compose project name."""
    if not os.path.isdir(SERVERS_DIR):
        return None
    with os.scandir(SERVERS_DIR) as entries:
        for entry in entries:
            if (entry.is_dir() and project in instance_compose.project_names(entry.name)
                    and os.path.exists(os.path.join(entry.path, "docker-compose.yml"))):
                return entry.path
    return None

def _instance_restart_policy(path: str) -> str:
    try:
        with open(os.path.join(path, "docker-compose.yml"), "r") as f:
            services = (instance_compose.read_yaml(f) or {}).get("services") or {}
        service = services.get("mc") or (list(services.values())[0] if services else {})
        return crashes.policy_from_compose(service.get("restart"))
    except Exception:
        return crashes.DEFAULT_RESTART_POLICY

def _halt_crash_loop(path: str, crashed_at: float, meta: dict) -> None:
    """Stop a crash loop and record it, unless someone started or stopped the server since the crash."""
    try:
        with server_operations.operation(path, "stop", interrupts=("copy",)) as operation:
            if server_operations.ended_since(path, crashed_at):
                return
            try_save_instance_meta(path, meta)
            result = server_operations.run(instance_compose.command(path, "stop", *stop_time_args(path)), cwd=path, op=operation,
                                           timeout=120, doing="stopping the server")
    except HTTPException as e:
        print(f"[watchdog] Didn't stop {os.path.basename(path)}: {e.detail}")
        return
    if result.returncode != 0:
        print(f"[watchdog] Failed to stop {os.path.basename(path)}: {result.stderr.strip()}")

def _container_log_tail(container_id: str) -> str:
    client = get_docker_client()
    if not client:
        return ""
    return client.containers.get(container_id).logs(tail=200).decode("utf-8", errors="replace")

# The watchdog waits for this, so a log that can't be read in time counts as unknown
START_LOG_TIMEOUT = 10
# Both images write their first line right away. A log that begins later has lost its start to log rotation.
FIRST_LINE_WITHIN = 60

def _got_ready(container_id: str, began: float, ended: float) -> Optional[bool]:
    """Whether a server finished starting in this run of its container. None if its log doesn't tell.
    Uses the command, because the Docker library hides it when the log is cut off, and can wait forever."""
    command = ["docker", "logs", "--timestamps", "--since", f"{began:.9f}", "--until", f"{ended:.9f}", container_id]
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as process:
        timer = threading.Timer(START_LOG_TIMEOUT, process.kill)
        timer.start()
        try:
            first = True
            for line in iter(lambda: process.stdout.readline(65536), b""):
                text = line.decode("utf-8", errors="replace")
                if JAVA_READY.search(text) or bedrock.READY_MARKER in text:
                    return True
                if first:
                    written = datetime.fromisoformat(text[:19]).replace(tzinfo=timezone.utc).timestamp()
                    if written - began > FIRST_LINE_WITHIN:
                        return None
                    first = False
            return False if process.wait() == 0 and not first else None
        except ValueError:  # An error message in place of the log
            return None
        finally:
            timer.cancel()
            process.kill()

def shared_discord_file() -> str:
    return os.path.join(SERVERS_DIR, notifications.SHARED_FILE)

def _discord_for(path: str) -> Tuple[str, Optional[dict]]:
    """The file with the Discord settings that count for this server, and those settings, or None if it sends nothing."""
    own_file = os.path.join(path, notifications.SERVER_FILE)
    own = notifications.load(own_file)
    if own["mode"] == "off":
        return own_file, None
    file, settings = (own_file, own) if own["mode"] == "own" else (shared_discord_file(), notifications.load(shared_discord_file()))
    return file, settings if settings["url"] else None

def notify_discord(path: str, event: str, details: dict) -> None:
    """Send a message about a server in the background, if someone wants it."""
    file, settings = _discord_for(path)
    run = (details["container"], details["began"])
    # Under the lock, so that a run's messages are in order: the log and the health check both tell when it's online,
    # and reading the log can lag behind
    with _runs_lock:
        if event == "starting":
            _starting_runs[path] = run
        elif _starting_runs.get(path) == run or event != "online":
            _starting_runs.pop(path, None)
        else:
            return
        if settings and event in settings["events"]:
            discord_sender.add(path, {**details, "event": event, "restarting": server_operations.is_restarting(path),
                                      "name": server_name(path), "to": (file, settings["url"])})
    if event == "starting" and settings and "online" in settings["events"]:
        # The images check their health only now and then, but the log says right away that it's ready
        threading.Thread(target=_wait_until_ready, args=(path, details), daemon=True, name="discord-ready").start()

# The run of each server that hasn't been online yet, as container and start
_starting_runs: Dict[str, Tuple[str, float]] = {}
_runs_lock = threading.Lock()
# A big modpack can take long, but not this long
READY_WITHIN = 60 * 60

def _wait_until_ready(path: str, details: dict) -> None:
    """Follow the log of a server that just started until it's ready. Ends when its container stops."""
    command = ["docker", "logs", "--follow", "--since", f"{details['began']:.9f}", details["container"]]
    try:
        with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as process:
            timer = threading.Timer(READY_WITHIN, process.kill)
            timer.daemon = True
            timer.start()
            try:
                ready = any(_is_ready_line(line) for line in iter(lambda: process.stdout.readline(65536), b""))
            finally:
                timer.cancel()
                process.kill()
    except OSError as e:
        print(f"Couldn't follow the log of {os.path.basename(path)}: {e}")
        return
    if ready:
        notify_discord(path, "online", {**details, "at": time.time()})

def _is_ready_line(line: bytes) -> bool:
    text = line.decode("utf-8", errors="replace")
    return bool(JAVA_READY.search(text)) or bedrock.READY_MARKER in text

def _last_log_lines(path: str, container: str, until: float) -> List[str]:
    """The end of what a crashed server printed, without passwords and players' addresses."""
    try:
        result = subprocess.run(["docker", "logs", "--until", f"{until:.9f}", "--tail", "60", container],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=START_LOG_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []
    text = diagnostics.redact(result.stdout[-diagnostics.TAIL_BYTES:].decode("utf-8", errors="replace"), _server_secrets(path))
    # The image's own program that runs the server also writes there, in tab-separated columns
    return [line.rstrip()[:200] for line in text.splitlines() if line.strip() and "\tmc-server-runner\t" not in line]

def _discord_facts(path: str) -> dict:
    """What messages say about a server. The address only if the public one can be looked up."""
    env, port, bedrock_only = read_compose_env(path), None, False
    with contextlib.suppress(Exception), open(os.path.join(path, "docker-compose.yml"), "r", encoding="utf-8") as f:
        services = (instance_compose.read_yaml(f) or {}).get("services") or {}
        port = bedrock.host_port((services.get("mc") or list(services.values())[0])["ports"][0])
    bedrock_only = bedrock.is_bedrock(env.get("TYPE"))
    address = None
    if _main_loop and port:
        with contextlib.suppress(Exception):
            public = asyncio.run_coroutine_threadsafe(public_address.get(), _main_loop).result(20)
            host = (bedrock_address_setting() or public.ipv4) if bedrock_only else public.best
            address = f"[{host}]:{port}" if host and ":" in host else f"{host}:{port}" if host else None
    return {"version": re.sub("(?i)^latest$", "latest", str(env.get("VERSION") or "latest")), "address": address}

def _send_discord(path: str, item: dict) -> None:
    file, settings = _discord_for(path)
    # While it waited, the settings can have changed, or the server can have been renamed or deleted. Better no
    # message than one in a channel it wasn't meant for.
    if not settings or item["event"] not in settings["events"] or item["to"] != (file, settings["url"]) or not os.path.isdir(path):
        return
    server = {**item, **_discord_facts(path)}
    if item.get("began"):
        server["ran"] = item["at"] - item["began"]
    if item["event"] == "crashed" and settings["show_log"]:
        server["log"] = _last_log_lines(path, item["container"], item["at"])
    try:
        notifications.post(settings["url"], notifications.message(item["event"], settings, server), notifications.RETRIES)
        discord_deliveries.record(file, None)
    except notifications.SendError as e:
        print(f"Couldn't send a Discord message about {os.path.basename(path)}: {e}")
        discord_deliveries.record(file, str(e))

discord_sender = notifications.Sender(_send_discord)
discord_deliveries = notifications.Deliveries()
_main_loop: Optional[asyncio.AbstractEventLoop] = None

class DiscordRequest(BaseModel):
    mode: str = "own"
    # Empty keeps the saved one, which the dashboard never gets to see
    url: str = ""
    name: str = ""
    avatar_url: str = ""
    events: List[str] = list(notifications.EVENTS)
    show_address: bool = True
    show_log: bool = True

def _shown_discord(file: str) -> dict:
    return {**notifications.shown(notifications.load(file)), "last": discord_deliveries.last(file)}

def _checked_discord(file: str, req: DiscordRequest) -> dict:
    try:
        return notifications.validate(req.model_dump(), notifications.load(file))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

def _test_discord(settings: dict, name: str) -> dict:
    body = notifications.message("online", settings, {"name": name})
    body["embeds"][0].update(title="Isopod can post here", description="This is a test. Messages about your Minecraft servers will look like this one.")
    try:
        notifications.post(settings["url"], body)
    except notifications.SendError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"message": "Sent"}

@app.get("/api/settings/discord")
def get_shared_discord():
    return _shown_discord(shared_discord_file())

@app.put("/api/settings/discord")
def save_shared_discord(req: DiscordRequest):
    file = shared_discord_file()
    with notifications.saving:
        notifications.save(file, _checked_discord(file, req))
    discord_deliveries.forget(file)
    return _shown_discord(file)

@app.delete("/api/settings/discord")
def remove_shared_discord():
    with notifications.saving, contextlib.suppress(FileNotFoundError):
        os.remove(shared_discord_file())
    discord_deliveries.forget(shared_discord_file())
    return _shown_discord(shared_discord_file())

@app.post("/api/settings/discord/test")
def test_shared_discord(req: DiscordRequest):
    return _test_discord(_checked_discord(shared_discord_file(), req), "Isopod")

@app.get("/api/instances/{instance_id}/discord")
def get_discord(instance_id: str):
    file = os.path.join(get_instance_path(instance_id), notifications.SERVER_FILE)
    return {**_shown_discord(file), "shared": bool(notifications.load(shared_discord_file())["url"])}

@app.put("/api/instances/{instance_id}/discord")
def save_discord(instance_id: str, req: DiscordRequest):
    file = os.path.join(get_instance_path(instance_id), notifications.SERVER_FILE)
    if req.mode not in notifications.MODES:
        raise HTTPException(status_code=400, detail="Choose which settings this server uses.")
    # Without settings of its own, there's no reason to keep a webhook
    with notifications.saving:
        notifications.save(file, {**(_checked_discord(file, req) if req.mode == "own" else {}), "mode": req.mode})
    discord_deliveries.forget(file)
    return get_discord(instance_id)

@app.post("/api/instances/{instance_id}/discord/test")
def test_discord(instance_id: str, req: DiscordRequest):
    path = get_instance_path(instance_id)
    return _test_discord(_checked_discord(os.path.join(path, notifications.SERVER_FILE), req), server_name(path))

crash_watchdog = crashes.CrashWatchdog(
    resolve_instance=_instance_path_for_project,
    save_meta=try_save_instance_meta,
    get_policy=_instance_restart_policy,
    halt=_halt_crash_loop,
    container_log=_container_log_tail,
    stopped=record_stop,
    got_ready=_got_ready,
    notify=notify_discord,
)

def _containers_up(path: str) -> Optional[list]:
    """The server's containers that aren't stopped, or None if Docker can't tell."""
    try:
        return [c for c in instance_containers(os.path.basename(path), every_project=True)
                if c.status not in ("created", "exited", "dead")]
    except HTTPException:
        return None

def is_instance_stopped(path: str) -> bool:
    """Whether Docker says the server is stopped. One that's asleep isn't: it goes on where it was."""
    return _containers_up(path) == []

def is_instance_idle(path: str) -> bool:
    """Whether Docker says the server is stopped, or paused by auto-pause, which saves the world first."""
    up = _containers_up(path)
    if up is None:
        return False
    started = [autopause.parse_started_at((c.attrs.get("State") or {}).get("StartedAt")) for c in up]
    return all(c.status == "running" and autopause.is_sleeping(path, at) for c, at in zip(up, started))

async def backup_schedule_loop():
    """Background task that runs due scheduled backups once a minute, and finishes with deleted servers (trash.settle)."""
    while True:
        try:
            await asyncio.to_thread(backups.run_due_backups, SERVERS_DIR, get_instance_meta,
                                    try_save_instance_meta, is_instance_idle, is_instance_stopped,
                                    server_operations.is_busy)
        except Exception as e:
            print(f"Backup scheduler error: {e}")
        try:
            await asyncio.to_thread(trash.settle, SERVERS_DIR)
        except Exception as e:
            print(f"Couldn't check the deleted servers: {e}")
        await asyncio.sleep(60)

# How long a scheduled action waits for an export or a start to end before it gives up
SCHEDULE_PATIENCE = 5 * 60
SCHEDULE_RETRY = 5

def schedules_path() -> str:
    return os.path.join(SERVERS_DIR, "isopod_schedules.json")

def read_schedules(path: Optional[str]) -> Optional[dict]:
    """What holds the schedules of the server in this folder, or of all servers (None)."""
    return state_files.read(schedules_path()) if path is None else get_instance_meta(path)

def change_schedules(path: Optional[str], change: Callable[[Optional[dict]], Optional[dict]]) -> bool:
    return state_files.update(schedules_path(), change) if path is None else change_instance_meta(path, change)

def _scheduled_servers() -> List[Tuple[str, str]]:
    with os.scandir(SERVERS_DIR) as entries:
        found = [(e.path, server_name(e.path)) for e in entries
                 if e.is_dir() and os.path.exists(os.path.join(e.path, "docker-compose.yml"))]
    return sorted(found, key=lambda server: server[1].lower())

def _schedule_skips(path: str, action: str) -> Optional[str]:
    """Why a scheduled action has nothing to do on this server, if so."""
    up = is_instance_up(path)
    if action == "start":
        return "It was already running." if up else None
    if not up:
        return "It wasn't running."
    if action == "command" and is_instance_idle(path):
        return "It was asleep, because nobody was playing."
    return None

def _scheduled_command(instance_id: str, path: str, command: str) -> dict:
    # A command such as save-on would spoil a backup that's being made
    with no_backup_meanwhile(path):
        return execute_command(instance_id, CommandRequest(command=command))

async def run_schedule(path: str, schedule: dict, is_wanted: Callable[[], bool]) -> Tuple[str, str]:
    """Do what a schedule says to one server. Unlike the buttons, it never calls off what someone else is doing."""
    instance_id, action = os.path.basename(path), schedule["action"]
    deadline = time.monotonic() + SCHEDULE_PATIENCE
    while True:
        try:
            if server_operations.is_busy(path) or await asyncio.to_thread(backups.is_archiving, path):
                raise HTTPException(status_code=409, detail="The server was busy with something else, such as a backup or an export.")
            if skipped := await asyncio.to_thread(_schedule_skips, path, action):
                return schedules.SKIPPED, skipped
            # Last, as it can have been changed while the server was busy
            if not await asyncio.to_thread(is_wanted):
                return schedules.SKIPPED, "It was changed or turned off before its turn."
            if action == "command":
                answer = await asyncio.to_thread(_scheduled_command, instance_id, path, schedule["command"])
                if not answer["success"] and "connect to RCON" in answer["output"]:
                    return schedules.FAILED, "The server didn't answer. It may still have been starting."
                said = " ".join(players.FORMATTING.sub("", answer["output"]).split())[:300]
                return (schedules.DONE, f"The server answered: {said}" if said else "") if answer["success"] else \
                    (schedules.FAILED, f"The server didn't take the command. {said}".strip())
            if action == "stop":
                await asyncio.to_thread(stop_server, instance_id, polite=True)
                return schedules.DONE, ""
            result = await (restart_server if action == "restart" else start_server)(instance_id, polite=True)
            return schedules.DONE, result.get("warning") or ""
        except HTTPException as e:
            if server_operations.INTERRUPTED_HEADER in (e.headers or {}):
                return schedules.SKIPPED, "Someone called it off."
            if e.status_code == 404:
                return schedules.SKIPPED, "The server was deleted."
            if e.status_code != 409 or time.monotonic() >= deadline:
                return schedules.FAILED, str(e.detail)
        except DockerStatusError as e:
            return schedules.FAILED, str(e)
        await asyncio.sleep(SCHEDULE_RETRY)

scheduler = schedules.Scheduler(_scheduled_servers, read_schedules, change_schedules, run_schedule)

class ScheduleTimes(BaseModel):
    every: Optional[int] = None
    unit: Optional[str] = None
    cron: Optional[str] = None
    timezone: Optional[str] = None

class ScheduleRequest(ScheduleTimes):
    name: str = ""
    action: str
    command: str = ""
    enabled: bool = True

def _save_schedule(path: Optional[str], req: ScheduleRequest, schedule_id: Optional[str] = None) -> dict:
    saved = {}
    def change(current: Optional[dict]) -> dict:
        found = schedules.load(current)
        previous = next((s for s in found if s["id"] == schedule_id), None)
        if schedule_id and not previous:
            raise HTTPException(status_code=404, detail="This schedule was deleted.")
        if not previous and len(found) >= schedules.MAX_SCHEDULES:
            raise HTTPException(status_code=400, detail=f"There can be at most {schedules.MAX_SCHEDULES} schedules here. Delete one first.")
        try:
            saved.update(schedules.validate(req.model_dump(), previous))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {schedules.META_KEY: [saved if s is previous else s for s in found] + ([] if previous else [saved])}
    change_schedules(path, change)
    return saved

def _delete_schedule(path: Optional[str], schedule_id: str) -> dict:
    # Gone already is fine too
    change_schedules(path, lambda current: {schedules.META_KEY: [s for s in schedules.load(current) if s["id"] != schedule_id]})
    return {"message": "Deleted"}

@app.post("/api/schedules/preview")
def preview_schedule(req: ScheduleTimes):
    """When a schedule with these times would run next."""
    try:
        times = schedules.validate_times(req.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"next": schedules.next_runs(times, time.time(), 3)}

@app.get("/api/schedules")
def get_shared_schedules():
    return {"all": schedules.load(read_schedules(None))}

@app.post("/api/schedules")
def add_shared_schedule(req: ScheduleRequest):
    return _save_schedule(None, req)

@app.put("/api/schedules/{schedule_id}")
def update_shared_schedule(schedule_id: str, req: ScheduleRequest):
    return _save_schedule(None, req, schedule_id)

@app.delete("/api/schedules/{schedule_id}")
def delete_shared_schedule(schedule_id: str):
    return _delete_schedule(None, schedule_id)

@app.get("/api/instances/{instance_id}/schedules")
def get_schedules(instance_id: str):
    return {"server": schedules.load(read_schedules(get_instance_path(instance_id))), **get_shared_schedules()}

@app.post("/api/instances/{instance_id}/schedules")
def add_schedule(instance_id: str, req: ScheduleRequest):
    return _save_schedule(get_instance_path(instance_id), req)

@app.put("/api/instances/{instance_id}/schedules/{schedule_id}")
def update_schedule(instance_id: str, schedule_id: str, req: ScheduleRequest):
    return _save_schedule(get_instance_path(instance_id), req, schedule_id)

@app.delete("/api/instances/{instance_id}/schedules/{schedule_id}")
def delete_schedule(instance_id: str, schedule_id: str):
    return _delete_schedule(get_instance_path(instance_id), schedule_id)

async def modpack_update_loop():
    """Background task that keeps every modpack's version list recent, for the Update Available badges."""
    while True:
        try:
            for inst in list_instances():
                modpack = read_compose_env(inst.path).get("MODRINTH_MODPACK", "").strip()
                if modpack:
                    try:
                        await modpacks.get_project(modpack)
                    except modpacks.ModpackError as e:
                        print(f"Modpack update check failed for {inst.id}: {e}")
        except Exception as e:
            print(f"Modpack update check error: {e}")
        await asyncio.sleep(1800)

def modpack_env(path: str) -> Tuple[dict, str]:
    """An instance's compose environment and modpack project. A 404 if it isn't a modpack instance."""
    env = read_compose_env(path)
    modpack = env.get("MODRINTH_MODPACK", "").strip()
    if not modpack:
        raise HTTPException(status_code=404, detail="This server wasn't created from a Modrinth modpack.")
    return env, modpack

def image_for_mc_version(image: str, mc_version: str) -> str:
    """The itzg image tag with the Java that Minecraft version needs. Other images and tags for that Java stay."""
    if image.partition(":")[0] != server_hardening.JAVA_REPO:
        return image
    java_tag = get_java_tag_for_mc_version(mc_version)
    variant = server_hardening.java_variant(image) or ""
    return image if variant.startswith(java_tag) else server_hardening.java_image(java_tag)

def set_compose_image(instance_path: str, image: str) -> None:
    compose_path = os.path.join(instance_path, "docker-compose.yml")
    with open(compose_path, "r") as f:
        cdata = instance_compose.read_yaml(f) or {}
    services = cdata.get("services") or {}
    if services:
        (services.get("mc") or list(services.values())[0])["image"] = image
        instance_compose.write_yaml(compose_path, cdata)

def compose_image(instance_path: str) -> str:
    with open(os.path.join(instance_path, "docker-compose.yml"), "r") as f:
        services = (instance_compose.read_yaml(f) or {}).get("services") or {}
    return (services.get("mc") or list(services.values())[0]).get("image", "") if services else ""

def is_instance_up(instance_path: str) -> bool:
    """Whether the server is running, starting, or between two attempts of a crash loop."""
    operation = server_operations.current(instance_path)
    if operation and operation.kind == "start" and not operation.cancelled:
        # There's no container yet while its image downloads
        return True
    try:
        result = subprocess.run(
            instance_compose.command(instance_path, "ps", "-q", "--status", "running", "--status", "restarting"),
            cwd=instance_path, capture_output=True, text=True, timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as e:
        raise DockerStatusError("Couldn't check via Docker whether it's running.") from e
    if result.returncode != 0:
        print(f"Couldn't check whether {os.path.basename(instance_path)} is running: {result.stderr.strip()}")
        raise DockerStatusError("Couldn't check via Docker whether it's running.")
    return bool(result.stdout.strip())

class ModpackUpdateRequest(BaseModel):
    version_id: str
    # Takes a snapshot first, so the whole instance can be rolled back
    backup: bool = True
    # Only applies if the server is running; otherwise the update happens on its next start
    restart: bool = True

@app.get("/api/instances/{instance_id}/modpack/status")
async def get_modpack_status(instance_id: str, force: bool = False):
    path = get_instance_path(instance_id)
    env, modpack = modpack_env(path)
    try:
        return await modpacks.get_status(os.path.join(path, "data"), modpack, env.get("MODRINTH_VERSION") or None, force)
    except modpacks.ModpackError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))

@app.post("/api/instances/{instance_id}/modpack/update")
async def update_modpack(instance_id: str, req: ModpackUpdateRequest):
    if req.restart and "control" not in (access.current_user().permissions(instance_id) or ()):
        raise HTTPException(status_code=403, detail=auth.NOT_ALLOWED)
    path = get_instance_path(instance_id)
    env, modpack = modpack_env(path)
    version_id = url_segment(req.version_id, "modpack version")
    if not version_id:
        raise HTTPException(status_code=400, detail="Invalid modpack version")
    try:
        target = await modpacks.load_target(modpack, version_id)
    except modpacks.ModpackError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))

    version, mc_version = target["version"], target["minecraft_version"]
    index_data, new_mods = target["index_data"], target["mods"]
    snapshot = None
    if req.backup:
        reason = f"Before switching the modpack to {version.get('version_number')}"
        snapshot = await asyncio.to_thread(take_pre_update_snapshot, path, reason, requested=True)

    saved = modpacks.load_saved(path, None)
    old_mods = saved.get("mods", []) if saved else []
    previous = [x.strip() for x in env.get("MODRINTH_EXCLUDE_FILES", "").split(",") if x.strip()]
    # The Mods tab disables a downloaded pack mod by renaming it to .jar.disabled; follow those too
    previous += modpacks.disabled_pack_mods(get_instance_mods_dir(instance_id), old_mods)
    values = {
        "MODRINTH_VERSION": version["id"],
        "MODRINTH_EXCLUDE_FILES": ",".join(modpacks.merge_excludes(index_data, previous, old_mods, new_mods)),
        "MODRINTH_FORCE_SYNCHRONIZE": "true",
    }
    pack_deps = index_data.get("dependencies", {})
    for dep_key, loader_type in MRPACK_LOADER_DEPENDENCIES.items():
        if dep_key in pack_deps:
            values["ISOPOD_MODPACK_LOADER"] = loader_type
            break
    image = compose_image(path)
    if mc_version:
        values["VERSION"] = mc_version
        image = image_for_mc_version(image, mc_version)
        set_compose_image(path, image)
    set_compose_env(path, values)

    modpacks.carry_removed(old_mods, new_mods)
    modpacks.save(path, modpack, version["id"], new_mods)

    restarted = False
    restart_error = None
    if req.restart:
        try:
            stops = server_operations.stop_requests(path)
            if stops is not None and await asyncio.to_thread(is_instance_up, path):
                # Stop then start, like the dashboard's Restart: 'up' alone wouldn't wake a sleeping server first
                await asyncio.to_thread(stop_server, instance_id, expected_stops=stops)
                await start_server(instance_id, expected_stops=stops + 1)
                restarted = True
        except HTTPException as e:
            # Someone who stops the server meanwhile wants it to stay stopped, which is no failure
            if server_operations.INTERRUPTED_HEADER not in (e.headers or {}):
                restart_error = e.detail
        except DockerStatusError as e:
            restart_error = str(e)

    return {
        "version_number": version.get("version_number"),
        "image": image,
        "environment": values,
        "snapshot": snapshot,
        "restarted": restarted,
        "restart_error": restart_error,
    }

@app.get("/api/mods/metadata")
async def get_mods_metadata(modrinth_ids: str = "", cf_ids: str = "", modrinth_modpack: str = "", cf_modpack: str = ""):
    """Fetch metadata for multiple mods from Modrinth."""
    results = []
    
    m_ids = [rollback.modrinth_entry_id(i) for i in modrinth_ids.split(",") if i.strip()]
    
    async with httpx.AsyncClient() as client:
        # If modrinth_modpack is specified, fetch its dependencies (constituent mods)
        if modrinth_modpack:
            try:
                modrinth_modpack = url_segment(modrinth_modpack, "modpack ID")
                res = await client.get(f"https://api.modrinth.com/v2/project/{modrinth_modpack}/version")
                if res.status_code == 200:
                    versions = res.json()
                    if versions:
                        # Grab dependencies from the latest version of the modpack
                        deps = versions[0].get("dependencies", [])
                        for d in deps:
                            p_id = d.get("project_id")
                            if p_id and p_id not in m_ids:
                                m_ids.append(p_id)
            except Exception as e:
                print(f"Error resolving Modrinth modpack dependencies: {e}")

        # Modrinth bulk lookup
        if m_ids:
            # Check cache first
            to_fetch = [mid for mid in m_ids if mid not in mod_metadata_cache]
            if to_fetch:
                try:
                    # Modrinth supports bulk projects via /projects?ids=[...]
                    # But they recommend slugs/ids in a list
                    res = await client.get(f"https://api.modrinth.com/v2/projects", params={"ids": json.dumps(to_fetch)})
                    if res.status_code == 200:
                        for project in res.json():
                            meta = {
                                "id": project["slug"],
                                "name": project["title"],
                                "summary": project["description"],
                                "icon_url": project.get("icon_url"),
                                "author": "-", 
                                "downloads": project.get("downloads", 0),
                                "url": f"https://modrinth.com/mod/{project['slug']}",
                                "provider": "modrinth",
                                "mc_versions": project.get("game_versions") or [],
                                "is_client_only": project.get("server_side") == "unsupported"
                            }
                            mod_metadata_cache[project["slug"]] = meta
                            mod_metadata_cache[project["id"]] = meta
                except Exception as e:
                    print(f"Modrinth bulk error: {e}")
            
            for mid in m_ids:
                if mid in mod_metadata_cache:
                    meta = mod_metadata_cache[mid]
                    if meta.get("is_client_only"):
                        continue
                    meta_copy = meta.copy()
                    meta_copy["requested_id"] = mid
                    results.append(meta_copy)
                else:
                    results.append({"id": mid, "name": mid, "provider": "modrinth", "unknown": True, "requested_id": mid})

    return results

@app.post("/api/mods/check-compatibility")
async def check_mod_compatibility(req: Dict[str, Any]):
    """
    Check if a list of mods is compatible with a target MC version and loader.
    """
    target_loader = (req.get("loader") or "VANILLA").upper()
    target_mc = await real_mc_version(req.get("mc_version"), target_loader)
    m_ids = [rollback.modrinth_entry_id(str(i)) for i in req.get("modrinth_ids", [])]
    
    results = {
        "compatible": [],
        "incompatible": [],
        # Nobody could tell, for example because Modrinth didn't answer. Not the same as incompatible: those get removed.
        "unchecked": [],
        # What "latest" stands for
        "mc_version": target_mc,
    }
    params = modrinth_loader_filter(target_loader)
    if target_mc:
        params["game_versions"] = json.dumps([target_mc])
    
    async with httpx.AsyncClient() as client:
        # Modrinth Compatibility Check
        for mid in m_ids:
            try:
                mid = url_segment(str(mid), "mod ID")
                url = f"https://api.modrinth.com/v2/project/{mid}/version"
                res = await client.get(url, params=params)
                
                if res.status_code == 404:
                    result = "incompatible"
                elif res.status_code == 200:
                    versions = res.json()
                    result = "unchecked" if not isinstance(versions, list) else "compatible" if versions else "incompatible"
                else:
                    result = "unchecked"
            except Exception:
                result = "unchecked"
            results[result].append({"id": mid, "provider": "modrinth"})

        # CurseForge Compatibility Check. Only project IDs (what Isopod adds); hand-written slugs or URLs stay as they are.
        for cid in req.get("curseforge_ids", []):
            cid = str(cid)
            name = (mod_metadata_cache.get(cid.lower()) or {}).get("name") or cid
            entry = {"id": cid, "name": name, "provider": "curseforge"}
            if not cid.isdigit():
                results["compatible"].append(entry)
                continue
            try:
                file = await cf_newest_file(client, cid, target_mc, instance_mod_loader({"TYPE": target_loader}))
                result = "compatible" if file else "incompatible"
            except Exception:
                result = "unchecked"
            results[result].append(entry)

    return results

@app.get("/api/mods/dependencies")
async def get_mod_dependencies(provider: str, project_id: str, mc_version: str = "", loader: str = ""):
    """Fetch dependencies for a mod version. Defaults to latest."""
    if provider == "curseforge":
        if not project_id.isdigit():
            raise HTTPException(status_code=400, detail="Invalid CurseForge project ID")
        if not cf_api_key():
            raise HTTPException(status_code=503, detail=CF_KEY_MISSING)
        mc_version = await real_mc_version(mc_version, loader)
        try:
            async with httpx.AsyncClient() as client:
                return await cf_required_dependencies(client, project_id, mc_version, instance_mod_loader({"TYPE": loader}))
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"CurseForge API error: {e}")
    if provider == "modrinth":
        try:
            async with httpx.AsyncClient() as client:
                project_id = url_segment(project_id, "project ID")
                # Those of the file that gets downloaded
                res, versions = await modrinth_versions(client, project_id, await real_mc_version(mc_version, loader), instance_mod_loader({"TYPE": loader}))
                if res.status_code == 200:
                    if versions:
                        # Modrinth returns UUIDs in project_id. We want slugs for consistency with search hits.
                        dep_ids = [d["project_id"] for d in versions[0].get("dependencies", [])
                                   if d.get("dependency_type") == "required" and d.get("project_id")]
                        if not dep_ids:
                            return []
                        
                        # Bulk lookup slugs
                        res_p = await client.get(f"https://api.modrinth.com/v2/projects", params={"ids": json.dumps(dep_ids)})
                        if res_p.status_code == 200:
                            return [p["slug"] for p in res_p.json()]
                        return dep_ids # Fallback
        except Exception as e:
            print(f"Modrinth dependency error: {e}")
    return []

@app.get("/api/mods/conflicts")
async def get_mod_conflicts(provider: str, project_id: str, current_mods: str = ""):
    """Check for obvious loader/engine conflicts."""
    return {"conflicts": []}


# ==========================================
# Instance Mods Management (Prism Launcher Style)
# ==========================================

def apply_env_overrides(env: list, values: dict) -> list:
    """A compose environment list with values set, replacing any entries for the same names."""
    if not values:
        return env
    kept = [item for item in env if str(item).split("=", 1)[0] not in values]
    return kept + [f"{k}={v}" for k, v in values.items()]

def set_compose_env(instance_path: str, values: dict, image: Optional[str] = None) -> None:
    """Set variables on the mc service in docker-compose.yml, keeping its list or mapping form. None removes one.
    Also sets its image if there is one."""
    compose_path = os.path.join(instance_path, "docker-compose.yml")
    with open(compose_path, "r") as f:
        cdata = instance_compose.read_yaml(f) or {}
    services = cdata.get("services") or {}
    if not services:
        return
    service = services.get("mc") or list(services.values())[0]
    env = service.get("environment") or []
    kept = {k: v for k, v in values.items() if v is not None}
    if isinstance(env, dict):
        env = {**{k: v for k, v in env.items() if k not in values}, **kept}
    else:
        env = [item for item in env if str(item).split("=", 1)[0] not in values]
        env += [f"{k}={v}" for k, v in kept.items()]
    service["environment"] = env
    if image:
        service["image"] = image
    instance_compose.write_yaml(compose_path, cdata)

def read_compose_env(instance_path: str) -> dict:
    """The mc service's environment from docker-compose.yml, as a dict ({} if unreadable)."""
    try:
        with open(os.path.join(instance_path, "docker-compose.yml"), "r") as f:
            cdata = instance_compose.read_yaml(f) or {}
        services = cdata.get("services") or {}
        service = services.get("mc") or (list(services.values())[0] if services else {})
        return env_as_dict(service.get("environment"))
    except Exception:
        return {}

def make_instance_dir(instance_path: str, path: str) -> None:
    """Create path (and any missing parents) inside an instance, owned like its data folder.

    The backend runs as root, but the server process runs as the image's UID (1000 by default).
    itzg only re-owns /data when the top folder belongs to someone else, so a root-owned folder
    made after the first start stays unwritable for the server (#202).
    """
    missing = []
    current = os.path.abspath(path)
    while not os.path.exists(current):
        missing.append(current)
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    os.makedirs(path, exist_ok=True)

    data_dir = os.path.join(instance_path, "data")
    if not missing or not hasattr(os, "chown") or not os.path.isdir(data_dir):
        return
    owner = os.stat(data_dir)
    for created in missing:
        try:
            st = os.stat(created)
            if (st.st_uid, st.st_gid) != (owner.st_uid, owner.st_gid):
                os.chown(created, owner.st_uid, owner.st_gid)
        except OSError as e:
            print(f"Could not set the owner of {created}: {e}")


def check_mods_dir(instance_path: str, mods_dir: str) -> None:
    """Refuse a mods or plugins folder the server swapped for a link to somewhere else."""
    try:
        safe_files.require_inside(os.path.join(instance_path, "data"), mods_dir)
    except safe_files.UnsafePathError as e:
        raise HTTPException(status_code=403, detail=f"{e} Delete the link in the Files tab.") from e


def get_instance_mods_dir(instance_id: str, create: bool = True) -> str:
    """The instance's mods (or plugins) folder. With create=False a missing folder isn't made,
    so read-only callers never create it while the server is starting (#202)."""
    base = get_instance_path(instance_id)
    if is_plugin_server(read_compose_env(base).get("TYPE")):
        plugins_dir = os.path.join(base, "data", "plugins")
        check_mods_dir(base, plugins_dir)
        if create:
            make_instance_dir(base, plugins_dir)
        return plugins_dir
    # Check data/mods first (standard Docker mount)
    data_mods = os.path.join(base, "data", "mods")
    check_mods_dir(base, data_mods)
    if os.path.exists(data_mods):
        return data_mods
    # Fallback to base/mods
    plain_mods = os.path.join(base, "mods")
    if os.path.exists(plain_mods):
        return plain_mods
    # Default to data/mods
    if create:
        make_instance_dir(base, data_mods)
    return data_mods


def safe_http_url(value: Any) -> Optional[str]:
    """Return a validated HTTP/HTTPS URL string, or None for unsupported or malformed URLs (#220)."""
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw):
        return None
    try:
        parsed = urllib.parse.urlsplit(raw)
    except ValueError:
        return None
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        return None
    try:
        _ = parsed.port
    except ValueError:
        return None
    return raw


_mod_jar_meta_cache: Dict[tuple, dict] = {}
_mod_jar_meta_cache_lock = threading.Lock()
MAX_MOD_JAR_META_CACHE = 4096


def _mod_jar_cache_key(jar_path: str) -> Optional[tuple]:
    try:
        st = os.stat(jar_path)
    except OSError:
        return None
    return (
        os.path.realpath(jar_path),
        st.st_size,
        st.st_mtime_ns,
        content_limits.JAR_MAX_MEMBERS,
        content_limits.JAR_MAX_METADATA_BYTES,
        content_limits.JAR_MAX_ICON_BYTES,
        content_limits.MAX_IMAGE_DIMENSION,
        content_limits.MAX_IMAGE_PIXELS,
    )


def _pick_jar_url(*raw_values: Any) -> Tuple[Optional[str], bool]:
    """Return (first valid HTTP/HTTPS URL, rejected_explicit_url)."""
    saw_explicit = False
    for val in raw_values:
        if isinstance(val, str) and val.strip():
            saw_explicit = True
            valid = safe_http_url(val)
            if valid:
                return valid, False
    return None, saw_explicit


def parse_mod_jar_metadata(jar_path: str, *, budget: Optional[content_limits.ArchiveBudget] = None) -> dict:
    import base64
    cache_key = None if budget is not None else _mod_jar_cache_key(jar_path)
    if cache_key is not None:
        with _mod_jar_meta_cache_lock:
            cached = _mod_jar_meta_cache.get(cache_key)
            if cached is not None:
                return dict(cached)

    meta = {
        "id": None,
        "name": None,
        "version": None,
        "summary": None,
        "url": None,
        "url_rejected": False,
        "icon_url": None,
    }
    icon_file = None
    jar_budget = budget or content_limits.ArchiveBudget(
        max_members=content_limits.JAR_MAX_MEMBERS,
        max_member_bytes=content_limits.JAR_MAX_METADATA_BYTES,
        max_total_bytes=content_limits.JAR_MAX_TOTAL_READ_BYTES,
        deadline_seconds=content_limits.DEFAULT_METADATA_DEADLINE,
        label=os.path.basename(jar_path),
    )
    try:
        with safe_files.open_mod(jar_path) as jar, zipfile.ZipFile(jar) as z:
            infos = z.infolist()
            info_map = {}
            for info in infos:
                jar_budget.count_member(info, check_declared_size=False)
                info_map[info.filename] = info
            names = set(info_map.keys())
            if "fabric.mod.json" in names:
                raw = content_limits.read_zip_member(
                    z, info_map["fabric.mod.json"], jar_budget, max_bytes=content_limits.JAR_MAX_METADATA_BYTES
                )
                data = json.loads(raw.decode('utf-8', errors='ignore'))
                meta["id"] = data.get("id")
                meta["name"] = data.get("name") or data.get("id")
                meta["version"] = str(data.get("version", ""))
                meta["summary"] = data.get("description")
                contact = data.get("contact") if isinstance(data.get("contact"), dict) else {}
                meta["url"], meta["url_rejected"] = _pick_jar_url(contact.get("homepage"), contact.get("sources"))
                icon_field = data.get("icon")
                if isinstance(icon_field, str):
                    icon_file = icon_field
                elif isinstance(icon_field, dict):
                    icon_file = icon_field.get("128") or icon_field.get("64") or next(iter(icon_field.values()), None)
            elif "quilt.mod.json" in names:
                raw = content_limits.read_zip_member(
                    z, info_map["quilt.mod.json"], jar_budget, max_bytes=content_limits.JAR_MAX_METADATA_BYTES
                )
                data = json.loads(raw.decode('utf-8', errors='ignore'))
                q_meta = data.get("quilt_loader", {}).get("metadata", {})
                meta["id"] = data.get("quilt_loader", {}).get("id")
                meta["name"] = q_meta.get("name") or meta["id"]
                meta["version"] = str(data.get("quilt_loader", {}).get("version", ""))
                meta["summary"] = q_meta.get("description")
                q_contact = q_meta.get("contact") if isinstance(q_meta.get("contact"), dict) else {}
                meta["url"], meta["url_rejected"] = _pick_jar_url(q_contact.get("homepage"), q_contact.get("sources"))
                icon_field = q_meta.get("icon")
                if isinstance(icon_field, str):
                    icon_file = icon_field
                elif isinstance(icon_field, dict):
                    icon_file = icon_field.get("128") or icon_field.get("64") or next(iter(icon_field.values()), None)
            elif "META-INF/mods.toml" in names or "META-INF/neoforge.mods.toml" in names:
                toml_name = "META-INF/neoforge.mods.toml" if "META-INF/neoforge.mods.toml" in names else "META-INF/mods.toml"
                raw = content_limits.read_zip_member(
                    z, info_map[toml_name], jar_budget, max_bytes=content_limits.JAR_MAX_METADATA_BYTES
                )
                content = raw.decode('utf-8', errors='ignore')
                import re
                m_id = re.search(r'modId\s*=\s*["\']([^"\']+)["\']', content)
                m_name = re.search(r'displayName\s*=\s*["\']([^"\']+)["\']', content)
                m_ver = re.search(r'version\s*=\s*["\']([^"\']+)["\']', content)
                m_desc = re.search(r'description\s*=\s*["\']([^"\']+)["\']', content)
                m_url = re.search(r'displayURL\s*=\s*["\']([^"\']+)["\']', content)
                m_logo = re.search(r'logoFile\s*=\s*["\']([^"\']+)["\']', content)
                if m_id: meta["id"] = m_id.group(1)
                if m_name: meta["name"] = m_name.group(1)
                if m_ver: meta["version"] = m_ver.group(1)
                if m_desc: meta["summary"] = m_desc.group(1)
                if m_url:
                    meta["url"], meta["url_rejected"] = _pick_jar_url(m_url.group(1))
                if m_logo: icon_file = m_logo.group(1)
            elif "mcmod.info" in names:
                raw = content_limits.read_zip_member(
                    z, info_map["mcmod.info"], jar_budget, max_bytes=content_limits.JAR_MAX_METADATA_BYTES
                )
                # Many have line breaks in their texts, and some a list inside an object
                data = json.loads(raw.decode('utf-8', errors='ignore'), strict=False)
                if isinstance(data, dict):
                    data = data.get("modList")
                if isinstance(data, list) and data:
                    item = data[0]
                    meta["id"] = item.get("modid")
                    meta["name"] = item.get("name") or item.get("modid")
                    meta["version"] = str(item.get("version", ""))
                    meta["summary"] = item.get("description")
                    meta["url"], meta["url_rejected"] = _pick_jar_url(item.get("url"))
                    if item.get("logoFile"):
                        icon_file = item.get("logoFile")

            if "${" in (meta["version"] or ""):
                # ${file.jarVersion}: the mod loader takes it from the jar's own manifest
                meta["version"] = rollback.manifest_version(info_map, z, jar_budget)

            if not icon_file:
                for candidate in ["icon.png", "logo.png", "pack.png"]:
                    if candidate in names:
                        icon_file = candidate
                        break
                if not icon_file:
                    for n in names:
                        if n.endswith("/icon.png") or n.endswith("/logo.png"):
                            icon_file = n
                            break

            if icon_file and icon_file in info_map:
                try:
                    img_bytes = content_limits.read_zip_member(
                        z, info_map[icon_file], jar_budget, max_bytes=content_limits.JAR_MAX_ICON_BYTES
                    )
                    fmt, _ = content_limits.validate_image_bytes(
                        img_bytes,
                        max_bytes=content_limits.JAR_MAX_ICON_BYTES,
                        label="Mod icon",
                    )
                    ext = "jpeg" if fmt == "JPEG" else ("webp" if fmt == "WEBP" else "png")
                    meta["icon_url"] = f"data:image/{ext};base64,{base64.b64encode(img_bytes).decode('ascii')}"
                except Exception:
                    pass
    except content_limits.ContentLimitError:
        if budget is not None:
            raise
    except Exception:
        pass

    clean_name = rollback.filename_stem(os.path.basename(jar_path))

    import re
    if not meta["name"]:
        # "Some-Mod_1.2.3" -> name "Some Mod", version "1.2.3": split at the first - or _ before a version
        split = re.search(r"[-_](?=[vV]?\d)", clean_name[1:])
        prefix = clean_name[:split.start() + 1] if split else ""
        if prefix and re.fullmatch(r"[A-Za-z0-9_\s+-]+", prefix):
            meta["name"] = prefix.replace("-", " ").replace("_", " ").title()
            if not meta["version"]:
                meta["version"] = clean_name[len(prefix) + 1:]
        else:
            meta["name"] = clean_name.replace("-", " ").replace("_", " ").title()
    else:
        # Strip trailing version suffixes from mod name
        meta["name"] = re.sub(r'[-_vV]?\d+(\.\d+)+.*$', '', meta["name"]).strip()
        meta["name"] = re.sub(r'[-_]\d+.*$', '', meta["name"]).strip()
        if not meta["name"]:
            meta["name"] = clean_name.replace("-", " ").replace("_", " ").title()

    if not meta["id"]:
        meta["id"] = clean_name.lower().replace(" ", "-")

    if cache_key is not None:
        with _mod_jar_meta_cache_lock:
            if len(_mod_jar_meta_cache) >= MAX_MOD_JAR_META_CACHE:
                _mod_jar_meta_cache.clear()
            _mod_jar_meta_cache[cache_key] = dict(meta)

    return meta


def cf_installed_files(instance_path: str) -> Dict[str, dict]:
    """CurseForge mods Isopod downloaded: project ID -> {slug, name, file, mod_id}."""
    return dict(get_instance_meta(instance_path).get("curseforge_files") or {})

def modrinth_installed_files(instance_path: str) -> Dict[str, dict]:
    """Modrinth mods Isopod downloaded: the ID or slug they're configured with -> {file, mod_id, project, sha1}. A project
    can be called anything: Let Me Despawn's is lmd (#390). sha1 is only there for a file Modrinth published."""
    return dict(get_instance_meta(instance_path).get("modrinth_files") or {})

def record_files(instance_path: str, changes: Dict[str, Optional[dict]], key: str) -> None:
    """Add or replace projects' records, or remove them with None, leaving the others as they are now."""
    def change(meta: dict) -> Optional[dict]:
        records = dict(meta.get(key) or {})
        if not any(record or project_id in records for project_id, record in changes.items()):
            return None
        for project_id, record in changes.items():
            records.pop(project_id, None)
            if record is not None:
                records[project_id] = record
        return {key: records}
    change_instance_meta(instance_path, change)

def record_cf_file(instance_path: str, project_id: str, record: Optional[dict], key: str = "curseforge_files") -> None:
    record_files(instance_path, {project_id: record}, key)

def cf_mod_url(pid: str, rec: Optional[dict]) -> Optional[str]:
    cached = mod_metadata_cache.get(pid)
    if cached and cached.get("url"):
        return cached["url"]
    slug = (rec or {}).get("slug")
    return f"https://www.curseforge.com/minecraft/mc-mods/{slug}" if slug else None

def _match_reliable_modrinth_slug(
    fname: str,
    mod_id: str,
    modrinth_env_ids: List[str],
    pack_modrinth_by_file: Dict[str, str],
) -> Optional[str]:
    """Identify a reliable Modrinth project slug/id for an on-disk jar when cache is empty (#220)."""
    base_fname = fname[:-len(".disabled")] if fname.lower().endswith(".disabled") else fname
    from_pack = pack_modrinth_by_file.get(base_fname.lower())
    if from_pack:
        return from_pack

    clean_stem = rollback.filename_stem(base_fname).lower()
    mod_id_lower = (mod_id or "").lower()
    mod_id_norm = mod_id_lower.replace("-", "").replace("_", "")
    # The longest first: create-stuff-1.jar isn't from "create" if there's a "create-stuff"
    for mid in sorted(modrinth_env_ids, key=len, reverse=True):
        entry_lower = mid.lower()
        entry_norm = entry_lower.replace("-", "").replace("_", "")
        if (
            mod_id_lower == entry_lower
            or (mod_id_norm and mod_id_norm == entry_norm)
            or clean_stem == entry_lower
            or clean_stem.startswith(f"{entry_lower}-")
            or clean_stem.startswith(f"{entry_lower}_")
        ):
            return mid
    return None


# What a file name can have after the project's name, before the version
_AFTER_PROJECT = re.compile(r"(?:[-_+.](?:paper|spigot|bukkit|purpur|folia|fabric|forge|neoforge|quilt|minecraft|all|universal|"
                            r"(?:alpha|beta|rc|snapshot|release|build)\d*|mc|(?:mc|v)?\d+(?:\.\w+)*))*", re.I)

def _is_from_project(fname: str, jar_id: Optional[str], project: str) -> bool:
    """Whether a file surely belongs to a project it was matched with by name, enough to turn that one off or remove it."""
    def plain(name: str) -> str:
        return re.sub(r"[-_]", "", name.lower())
    stem = rollback.filename_stem(fname).lower()
    return plain(jar_id or "") == plain(project) or \
        stem.startswith(project.lower()) and bool(_AFTER_PROJECT.fullmatch(stem[len(project):]))


def _scan_mod_files_on_disk(
    mods_dir: str,
    cf_records: Dict[str, dict],
    budget: content_limits.ArchiveBudget,
    modrinth_env_ids: Optional[List[str]] = None,
    pack_modrinth_by_file: Optional[Dict[str, str]] = None,
    modrinth_records: Optional[Dict[str, dict]] = None,
):
    """Scan mod JAR files and parse bounded metadata inside a worker thread (#222)."""
    from datetime import datetime
    mods = []
    seen_ids = set()
    unsure = set()  # Projects a file has the name of, but maybe isn't from
    env_modrinth = list(modrinth_env_ids or ())
    pack_modrinth = dict(pack_modrinth_by_file or {})
    configured = {mid.lower(): mid for mid in env_modrinth}
    records = modrinth_records or {}
    if not os.path.exists(mods_dir):
        return mods, seen_ids, unsure
    on_disk = {name.lower().removesuffix(".disabled") for name in os.listdir(mods_dir)}

    def came_from(fname: str, jar_id: Optional[str], known: Dict[str, dict]) -> Optional[str]:
        pid = rollback.project_for_file(fname, jar_id, known)
        # Another build of a mod that's here too, such as a fork
        own = (known[pid].get("file") or "").lower() if pid else ""
        return None if own in on_disk and own != fname.lower().removesuffix(".disabled") else pid

    # Projects whose own file is here, so a file with a similar name is another mod's
    present = {mid for mid, rec in records.items() if (rec.get("file") or "").lower() in on_disk}

    for entry in os.scandir(mods_dir):
        budget.check_deadline()
        if not entry.is_file():
            continue
        fname = entry.name
        if not rollback.is_mod_file(fname, mods_dir):
            continue
        is_enabled = not fname.lower().endswith(".disabled")

        try:
            st = entry.stat()
            mtime_str = datetime.fromtimestamp(st.st_mtime).strftime("%m/%d/%y %H:%M")
            jar_meta = parse_mod_jar_metadata(entry.path)

            mod_id = jar_meta["id"] or fname
            # A CurseForge mod goes by its project ID, the ID CURSEFORGE_FILES lists it under
            cf_pid = came_from(fname, jar_meta["id"], cf_records)
            if cf_pid:
                mod_id = cf_pid
            seen_ids.add(mod_id.lower())
            seen_ids.add(fname.lower())

            clean_stem = rollback.filename_stem(fname).lower()
            cached = mod_metadata_cache.get(mod_id.lower()) or mod_metadata_cache.get(clean_stem)
            recorded = None if cf_pid else came_from(fname, jar_meta["id"], records)
            if recorded not in configured:
                recorded = None
            modrinth_slug = configured[recorded] if recorded else \
                None if cf_pid else _match_reliable_modrinth_slug(fname, mod_id, env_modrinth, pack_modrinth)
            if not recorded and (modrinth_slug or "").lower() in present:
                modrinth_slug = None
            if modrinth_slug:
                seen_ids.add(modrinth_slug.lower())
                # The same for a Modrinth one, so turning it off or removing it finds it in MODRINTH_PROJECTS (#390)
                if recorded or _is_from_project(fname, jar_meta["id"], modrinth_slug):
                    mod_id = configured.get(modrinth_slug.lower(), mod_id)
                else:
                    unsure.add(modrinth_slug.lower())

            icon_url = jar_meta.get("icon_url") or (cached.get("icon_url") if cached else None)
            url_rejected = bool(jar_meta.get("url_rejected"))
            url = safe_http_url(jar_meta.get("url"))
            if not url and not url_rejected:
                url = safe_http_url(cached.get("url") if cached else None)
            if not url and not url_rejected and cf_pid:
                url = safe_http_url(cf_mod_url(cf_pid, cf_records[cf_pid]))
            if not url and not url_rejected and modrinth_slug:
                url = safe_http_url(f"https://modrinth.com/mod/{urllib.parse.quote(modrinth_slug, safe='')}")
            summary = jar_meta.get("summary") or (cached.get("summary") if cached else None)

            import re
            mod_display_name = (cached.get("name") if cached else None) or jar_meta["name"] or fname
            mod_display_name = re.sub(r'[-_vV]?\d+(\.\d+)+.*$', '', mod_display_name).strip()
            mod_display_name = re.sub(r'[-_]\d+.*$', '', mod_display_name).strip()
            # Nothing is left of "[1.4.7]Some Mod"
            if not re.search(r"\w", mod_display_name):
                mod_display_name = jar_meta["name"] or fname

            version_str = jar_meta.get("version")
            if not version_str or version_str == "-":
                vm = re.search(r'[-_vV](\d+(\.\d+).*)$', clean_stem)
                if vm:
                    version_str = vm.group(1)
                else:
                    version_str = "-"

            provider = (
                "curseforge"
                if cf_pid
                else ("modrinth" if modrinth_slug else (cached.get("provider", "local") if cached else "local"))
            )
            mod_record = {
                "filename": fname,
                "id": mod_id,
                "name": mod_display_name,
                "version": version_str,
                "enabled": is_enabled,
                "size": st.st_size,
                "modified": st.st_mtime,
                "modified_str": mtime_str,
                "icon_url": icon_url,
                "summary": summary,
                "url": safe_http_url(url),
                "provider": provider,
                "source": "file",
            }
            if url_rejected:
                mod_record["url_rejected"] = True
            mods.append(mod_record)
        except content_limits.ContentLimitError:
            raise
        except Exception as e:
            print(f"Error reading mod file {fname}: {e}")
    return mods, seen_ids, unsure


def _enabled_name(file: str) -> str:
    return re.sub(r"\.disabled$", "", file, flags=re.I)

def _unchecked(record: dict) -> bool:
    """Whether Modrinth hasn't been asked yet if it published the recorded file. Its sha1 is "" if it didn't."""
    return record.get("sha1") is None

async def link_modrinth_files(client: httpx.AsyncClient, instance_path: str, mods_dir: str, mids: List[str],
                              files: List[Tuple[str, Optional[str]]]) -> Optional[set]:
    """Record which of the mod files (name, the jar's mod ID) came from these Modrinth projects, asking Modrinth by hash.
    It's for files from before Isopod recorded that, and for settings that went from a project's ID to its short name.
    Returns the projects (lowercase) it found a file for, or None if Modrinth couldn't say."""
    records = modrinth_installed_files(instance_path)
    cf_records = cf_installed_files(instance_path)
    def sort_files() -> Tuple[set, set, Dict[str, Optional[str]], Dict[str, str]]:
        matched, done, unknown, unchecked = set(), set(), {}, {}
        for name, jar_id in files:
            project = rollback.project_for_file(name, jar_id, records)
            if project:
                matched.add(project)
                if _unchecked(records[project]) and records[project].get("file") == _enabled_name(name):
                    unchecked[name] = project
                else:
                    done.add(project)
                    continue
            if project or not rollback.project_for_file(name, jar_id, cf_records):
                unknown[name] = jar_id
        return matched, done, unknown, unchecked
    matched, done, unknown, unchecked = await asyncio.to_thread(sort_files)
    mids = [mid for mid in mids if mid.lower() not in done or mid.lower() in unchecked.values()]
    moved = {records[pid]["project"]: pid for pid in matched if records[pid].get("project") and pid not in {m.lower() for m in mids}}
    if not mids or not (unknown or moved):
        return set()

    def sha1s() -> Dict[str, str]:
        hashes = {}
        for name in unknown:
            try:
                hashes[image_mods.sha1(os.path.join(mods_dir, name))] = name
            except OSError as e:
                print(f"Couldn't read {name}: {e}")
        return hashes

    try:
        hashes = await content_limits.run_bounded(sha1s, timeout=content_limits.DEFAULT_METADATA_DEADLINE)
        published = {}
        if hashes:
            res = await client.post("https://api.modrinth.com/v2/version_files", json={"hashes": list(hashes), "algorithm": "sha1"})
            res.raise_for_status()
            for h, v in res.json().items():
                # The recorded one, if there are two versions of it
                if h in hashes and v.get("project_id") and (v["project_id"] not in published or hashes[h] in unchecked):
                    published[v["project_id"]] = hashes[h]
        projects = {}
        if published or moved:
            res = await client.get("https://api.modrinth.com/v2/projects", params={"ids": json.dumps(mids)})
            res.raise_for_status()
            projects = {key.lower(): p["id"] for p in res.json() for key in (p["id"], p.get("slug")) if key}
    except Exception as e:
        print(f"Couldn't look up mod files on Modrinth: {e}")
        return None
    linked, changes = set(), {}
    published_hashes = {name: h for h, name in hashes.items()}
    for mid in (m.lower() for m in mids):
        project = projects.get(mid)
        if project in moved:
            before = moved.pop(project)
            changes.update({before: None, mid: records[before]})
        elif project in published:
            name = published.pop(project)
            changes[mid] = {"file": _enabled_name(name), "mod_id": unknown[name], "project": project, "sha1": published_hashes[name]}
        else:
            continue
        linked.add(mid)
    # Modrinth doesn't know these, so they were changed: the server image mustn't replace them
    changes.update({pid: {**records[pid], "sha1": ""} for name, pid in unchecked.items() if pid not in changes and name in published_hashes})
    if changes:
        await asyncio.to_thread(record_files, instance_path, changes, "modrinth_files")
    return linked


# What was last asked about each server's mod files, and when Modrinth knew nothing about them
_links_looked_up: Dict[str, Tuple[tuple, float]] = {}
_link_locks: Dict[str, asyncio.Lock] = {}

def _link_question(mods_dir: str, mids: List[str], names: List[str]) -> tuple:
    """What's asked, which is something else once a file changes."""
    def version(name: str) -> Tuple[int, int]:
        try:
            st = os.lstat(os.path.join(mods_dir, name))
            return st.st_size, st.st_mtime_ns
        except OSError:
            return 0, 0
    return sorted(mids), sorted((name, version(name)) for name in names)

def _asked_lately(instance_path: str, question: tuple) -> bool:
    asked, when = _links_looked_up.get(instance_path, (None, 0.0))
    return asked == question and time.monotonic() - when < 600

async def link_listed_mods(instance_path: str, mods_dir: str, mids: List[str], names: List[str], records: Dict[str, dict]) -> None:
    """For a mod list with configured mods that have no file or no record: record it if one of the files (names) turns
    out to be theirs. records are the ones the list was made with."""
    def mod_files() -> List[Tuple[str, Optional[str]]]:
        found = []
        for name in names:
            try:
                found.append((name, parse_mod_jar_metadata(os.path.join(mods_dir, name)).get("id")))
            except Exception as e:
                print(f"Error reading mod file {name}: {e}")
        return found
    question = _link_question(mods_dir, mids, names)
    # A second request for the list waits for the first one's answer
    async with _link_locks.setdefault(instance_path, asyncio.Lock()):
        if _asked_lately(instance_path, question) or modrinth_installed_files(instance_path) != records:
            return
        try:
            files = await content_limits.run_bounded(mod_files, timeout=content_limits.DEFAULT_METADATA_DEADLINE)
        except content_limits.ContentLimitError:
            files = []
        async with httpx.AsyncClient(timeout=5.0) as client:
            if not files or not await link_modrinth_files(client, instance_path, mods_dir, mids, files):
                _links_looked_up[instance_path] = (question, time.monotonic())


@app.get("/api/instances/{instance_id}/mods")
async def list_instance_mods(instance_id: str):
    """List all mods installed in an instance with enable/disable state and file metadata."""
    base_path = get_instance_path(instance_id)
    mods_dir = get_instance_mods_dir(instance_id, create=False)
    cf_records = cf_installed_files(base_path)

    # Read compose env & saved modpack index first so on-disk Modrinth jars keep reliable
    # provider info and safe Modrinth fallback links even when mod_metadata_cache is empty (#220).
    env_dict: Dict[str, str] = {}
    compose_path = os.path.join(base_path, "docker-compose.yml")
    if os.path.exists(compose_path):
        try:
            with open(compose_path, 'r') as f:
                cdata = instance_compose.read_yaml(f) or {}
            env = cdata.get("services", {}).get("mc", {}).get("environment", {})
            if isinstance(env, list):
                for item in env:
                    if "=" in item:
                        k, v = item.split("=", 1)
                        env_dict[k] = v
            elif isinstance(env, dict):
                env_dict = env
        except Exception as e:
            print(f"Error reading compose env for mods: {e}")

    m_enabled = [rollback.modrinth_entry_id(x) for x in env_dict.get("MODRINTH_PROJECTS", "").split(",") if x.strip()]
    m_disabled = [rollback.modrinth_entry_id(x) for x in env_dict.get("MODRINTH_DISABLED", "").split(",") if x.strip()]
    saved_pack = modpacks.load_saved(base_path, None) or {}
    pack_modrinth_by_file: Dict[str, str] = {}
    for pm in saved_pack.get("mods") or []:
        if isinstance(pm, dict) and pm.get("filename") and pm.get("project_id"):
            slug_or_id = pm.get("slug") or pm.get("project_id")
            if slug_or_id:
                pack_modrinth_by_file[str(pm["filename"]).lower()] = str(slug_or_id)

    # 1. Physical mod files on disk (offloaded to bounded worker pool with deadline, #222)
    records = modrinth_installed_files(base_path)

    async def scan():
        scan_budget = content_limits.ArchiveBudget(
            max_members=content_limits.JAR_MAX_MEMBERS,
            max_member_bytes=content_limits.JAR_MAX_METADATA_BYTES,
            max_total_bytes=content_limits.JAR_MAX_TOTAL_READ_BYTES,
            deadline_seconds=content_limits.DEFAULT_METADATA_DEADLINE,
            label="Mod list scan",
        )
        try:
            return await content_limits.run_bounded(
                _scan_mod_files_on_disk,
                mods_dir,
                cf_records,
                scan_budget,
                m_enabled + m_disabled,
                pack_modrinth_by_file,
                records,
                timeout=content_limits.DEFAULT_METADATA_DEADLINE,
                budget=scan_budget,
            )
        except content_limits.ContentLimitError as e:
            raise HTTPException(status_code=e.status_code, detail=str(e))

    mods, seen_ids, unsure = await scan()
    without_file = [mid for mid in m_enabled + m_disabled if mid.lower() not in seen_ids or mid.lower() in unsure or _unchecked(records.get(mid.lower()) or {})]
    if without_file and mods:
        await link_listed_mods(base_path, mods_dir, without_file, [m["filename"] for m in mods], records)
        # Another request can have linked them too
        scanned, records = records, modrinth_installed_files(base_path)
        if records != scanned:
            mods, seen_ids, unsure = await scan()

    # 2. Correlate with docker-compose.yml environment mods (Modrinth)
    try:
        if env_dict:
            # Modrinth projects
            for mid in m_enabled + m_disabled:
                if mid.lower() not in seen_ids:
                    seen_ids.add(mid.lower())
                    cached = mod_metadata_cache.get(mid.lower())
                    name = cached.get("name", mid) if cached else mid
                    icon_url = cached.get("icon_url") if cached else None
                    url = safe_http_url(cached.get("url") if cached else None) or safe_http_url(f"https://modrinth.com/mod/{urllib.parse.quote(mid, safe='')}")
                    summary = cached.get("summary") if cached else None
                    is_en = mid in m_enabled
                    mods.append({
                        "filename": f"{mid}.jar" if is_en else f"{mid}.jar.disabled",
                        "id": mid,
                        "name": name,
                        "version": "-",
                        "enabled": is_en,
                        "size": 0,
                        "modified": 0,
                        "modified_str": "Configured",
                        "icon_url": icon_url,
                        "summary": summary,
                        "url": url,
                        "provider": "modrinth",
                        "source": "env"
                    })

            # CurseForge projects
            c_enabled = [x.strip() for x in env_dict.get("CURSEFORGE_FILES", "").split(",") if x.strip()]
            c_disabled = [x.strip() for x in env_dict.get("CURSEFORGE_DISABLED", "").split(",") if x.strip()]
            for cid in c_enabled + c_disabled:
                if cid.lower() in seen_ids:
                    continue
                seen_ids.add(cid.lower())
                cached = mod_metadata_cache.get(cid.lower()) or {}
                rec = cf_records.get(cid) or {}
                is_en = cid in c_enabled
                mods.append({
                    "filename": f"{cid}.jar" if is_en else f"{cid}.jar.disabled",
                    "id": cid,
                    "name": cached.get("name") or rec.get("name") or cid,
                    "version": "-",
                    "enabled": is_en,
                    "size": 0,
                    "modified": 0,
                    "modified_str": "Configured",
                    "icon_url": cached.get("icon_url"),
                    "summary": cached.get("summary"),
                    "url": safe_http_url(cf_mod_url(cid, rec)),
                    "provider": "curseforge",
                    "source": "env"
                })

        # 3. Mods bundled in a Modrinth modpack that itzg hasn't downloaded yet (before first start)
        modpack = env_dict.get("MODRINTH_MODPACK", "").strip()
        if modpack and "/" not in modpack:
            excluded = {x.strip().lower() for x in env_dict.get("MODRINTH_EXCLUDE_FILES", "").split(",") if x.strip()}
            pack_version = env_dict.get("MODRINTH_VERSION") or None
            pack_mods = await modpacks.get_mods(base_path, modpack, pack_version)
            # Once installed, a pack mod missing from disk was skipped by itzg (e.g. its built-in
            # client-only exclusions) and won't appear; only list the ones the user excluded.
            installed = modpacks.is_installed(os.path.join(base_path, "data"), pack_version)
            for pm in pack_mods:
                if pm.get("removed"):
                    continue
                fname = pm["filename"]
                mod_id = pm.get("slug") or pm.get("project_id") or fname
                if {fname.lower(), f"{fname}.disabled".lower(), mod_id.lower()} & seen_ids:
                    continue
                is_en = fname.lower() not in excluded
                if installed and is_en:
                    continue
                seen_ids.add(fname.lower())
                mods.append({
                    "filename": fname if is_en else f"{fname}.disabled",
                    "id": mod_id,
                    "name": pm.get("name") or fname,
                    "version": pm.get("version_number") or "-",
                    "enabled": is_en,
                    "size": 0,
                    "modified": 0,
                    "modified_str": "Installs on start",
                    "icon_url": pm.get("icon_url"),
                    "summary": pm.get("summary"),
                    "url": safe_http_url(f"https://modrinth.com/mod/{urllib.parse.quote(mod_id, safe='')}") if pm.get("project_id") else None,
                    "provider": "modrinth" if pm.get("project_id") else "local",
                    "source": "modpack"
                })

    except Exception as e:
        print(f"Error checking compose env mods: {e}")

    mods.sort(key=lambda x: x["name"].lower())
    return mods


def set_modpack_mod_excluded(instance_id: str, filename: Optional[str], excluded: bool) -> Dict[str, str]:
    """Exclude (or re-include) a modpack mod via MODRINTH_EXCLUDE_FILES.

    Returns the settings that changed, or nothing if the file isn't one of the instance's modpack mods.
    """
    if not filename:
        return {}
    base_path = get_instance_path(instance_id)
    fname = filename[:-len(".disabled")] if filename.endswith(".disabled") else filename
    if fname not in modpacks.saved_filenames(base_path):
        return {}

    compose_path = os.path.join(base_path, "docker-compose.yml")
    with open(compose_path, 'r') as f:
        cdata = instance_compose.read_yaml(f) or {}
    service = cdata.get("services", {}).get("mc", {})
    env = service.get("environment") or []
    env_map = dict(item.split("=", 1) for item in env if "=" in item) if isinstance(env, list) else dict(env)

    items = [x.strip() for x in env_map.get("MODRINTH_EXCLUDE_FILES", "").split(",") if x.strip()]
    items = [x for x in items if x.lower() != fname.lower()]
    if excluded:
        items.append(fname)
    changes = {"MODRINTH_EXCLUDE_FILES": ",".join(items), "MODRINTH_FORCE_SYNCHRONIZE": "true"}
    env_map.update(changes)

    service["environment"] = [f"{k}={v}" for k, v in env_map.items()] if isinstance(env, list) else env_map
    instance_compose.write_yaml(compose_path, cdata, sort_keys=False)
    return changes


def mod_file_path(mods_dir: str, filename: str) -> Optional[str]:
    """The path of a file directly inside mods_dir, or None if filename points anywhere else."""
    root = os.path.realpath(mods_dir)
    path = os.path.realpath(os.path.join(root, filename))
    if not path.startswith(root + os.sep) or os.path.dirname(path) != root:
        return None
    return path


class ToggleModRequest(BaseModel):
    filename: Optional[str] = None
    mod_id: Optional[str] = None
    enabled: bool


@app.post("/api/instances/{instance_id}/mods/toggle")
def toggle_instance_mod(instance_id: str, req: ToggleModRequest):
    """Toggle a mod between enabled (.jar) and disabled (.jar.disabled) state."""
    mods_dir = get_instance_mods_dir(instance_id)
    take_pre_update_snapshot(get_instance_path(instance_id), before_changing_mods(instance_id))
    target_file = None
    new_filename = None

    # Check disk file
    if req.filename:
        full_path = mod_file_path(mods_dir, req.filename)
        if full_path and os.path.exists(full_path):
            target_file = full_path

    # If filename didn't match directly, try by mod_id or stem
    if not target_file and os.path.exists(mods_dir):
        for entry in os.scandir(mods_dir):
            stem = rollback.filename_stem(entry.name)
            if req.filename and stem.lower() in req.filename.lower():
                target_file = entry.path
                break
            if req.mod_id and stem.lower() == req.mod_id.lower():
                target_file = entry.path
                break

    if target_file:
        cur_name = os.path.basename(target_file)
        if req.enabled:
            # Enabling: remove .disabled
            if cur_name.endswith(".disabled"):
                new_name = cur_name[:-9]
                dest = os.path.join(mods_dir, new_name)
                os.rename(target_file, dest)
                new_filename = new_name
            else:
                new_filename = cur_name
        else:
            # Disabling: add .disabled
            if not cur_name.endswith(".disabled"):
                new_name = cur_name + ".disabled"
                dest = os.path.join(mods_dir, new_name)
                os.rename(target_file, dest)
                new_filename = new_name
            else:
                new_filename = cur_name

    # A modpack mod that itzg hasn't downloaded yet is toggled through the pack's exclude list.
    # One that was off during an update of the pack is on that list too.
    environment = {}
    if not target_file or req.enabled:
        try:
            environment = set_modpack_mod_excluded(instance_id, new_filename or req.filename, not req.enabled)
            if environment and not target_file:
                new_filename = req.filename.replace(".disabled", "") + ("" if req.enabled else ".disabled")
        except Exception as e:
            print(f"Error updating modpack excludes for mod toggle: {e}")

    # Also update compose environment variables if tracked there
    try:
        base_path = get_instance_path(instance_id)
        compose_path = os.path.join(base_path, "docker-compose.yml")
        if os.path.exists(compose_path):
            with open(compose_path, 'r') as f:
                cdata = instance_compose.read_yaml(f) or {}
            service = cdata.get("services", {}).get("mc", {})
            env = service.get("environment")

            # Helper to update comma lists in env
            def move_in_env(enabled_key, disabled_key, target_id):
                # Read it fresh: an earlier call may have replaced it
                env = service.get("environment")
                is_list = isinstance(env, list)
                env_map = {}
                if is_list:
                    for item in env:
                        if "=" in item:
                            k, v = item.split("=", 1)
                            env_map[k] = v
                elif isinstance(env, dict):
                    env_map = env

                en_list = [x.strip() for x in env_map.get(enabled_key, "").split(",") if x.strip()]
                dis_list = [x.strip() for x in env_map.get(disabled_key, "").split(",") if x.strip()]

                matched = None
                for candidate in en_list + dis_list:
                    if rollback.modrinth_entry_id(candidate).lower() == target_id.lower():
                        matched = candidate
                        break

                if matched:
                    if req.enabled:
                        dis_list = [x for x in dis_list if x != matched]
                        if matched not in en_list:
                            en_list.append(matched)
                    else:
                        en_list = [x for x in en_list if x != matched]
                        if matched not in dis_list:
                            dis_list.append(matched)

                    env_map[enabled_key] = ",".join(en_list)
                    env_map[disabled_key] = ",".join(dis_list)

                    if is_list:
                        new_env_list = []
                        for k, v in env_map.items():
                            new_env_list.append(f"{k}={v}")
                        service["environment"] = new_env_list
                    else:
                        service["environment"] = env_map

            target_identifier = req.mod_id or rollback.filename_stem(req.filename or "")
            if target_identifier:
                move_in_env("MODRINTH_PROJECTS", "MODRINTH_DISABLED", target_identifier)
                move_in_env("CURSEFORGE_FILES", "CURSEFORGE_DISABLED", target_identifier)

            instance_compose.write_yaml(compose_path, cdata, sort_keys=False)
    except Exception as e:
        print(f"Error updating compose for mod toggle: {e}")

    mark_mods_changed(instance_id)
    return {"message": "Mod state updated successfully", "filename": new_filename, "enabled": req.enabled, "environment": environment}


class DeleteModRequest(BaseModel):
    filename: Optional[str] = None
    mod_id: Optional[str] = None


@app.post("/api/instances/{instance_id}/mods/delete")
@app.delete("/api/instances/{instance_id}/mods")
def delete_instance_mod(instance_id: str, req: DeleteModRequest):
    """Delete a mod file from an instance and remove it from compose configuration."""
    mods_dir = get_instance_mods_dir(instance_id)
    take_pre_update_snapshot(get_instance_path(instance_id), before_changing_mods(instance_id))
    deleted = False
    removed = req.filename
    target = None

    # Check file
    if req.filename:
        for fname in [req.filename, req.filename + ".disabled", req.filename.replace(".disabled", "")]:
            p = mod_file_path(mods_dir, fname)
            if p and os.path.isfile(p):
                target = p
                break

    if not target and req.mod_id and os.path.exists(mods_dir):
        for entry in os.scandir(mods_dir):
            stem = rollback.filename_stem(entry.name)
            if stem.lower() == req.mod_id.lower():
                target = entry.path
                removed = entry.name
                break

    # The next start downloads a missing mod of the modpack again, unless it's excluded from the pack.
    # So that comes first: if it fails, the mod is still there to try again.
    environment = {}
    try:
        environment = set_modpack_mod_excluded(instance_id, removed, True)
        if environment:
            modpacks.mark_removed(get_instance_path(instance_id), removed.replace(".disabled", ""))
            deleted = True
    except Exception as e:
        print(f"Error updating modpack excludes for mod delete: {e}")
        raise HTTPException(status_code=500, detail="Couldn't take the mod out of the modpack, so it wasn't removed.") from e
    if target:
        os.remove(target)
        deleted = True

    # Remove from docker-compose.yml
    try:
        base_path = get_instance_path(instance_id)
        compose_path = os.path.join(base_path, "docker-compose.yml")
        if os.path.exists(compose_path):
            with open(compose_path, 'r') as f:
                cdata = instance_compose.read_yaml(f) or {}
            service = cdata.get("services", {}).get("mc", {})
            env = service.get("environment")

            is_list = isinstance(env, list)
            env_map = {}
            if is_list:
                for item in env:
                    if "=" in item:
                        k, v = item.split("=", 1)
                        env_map[k] = v
            elif isinstance(env, dict):
                env_map = env

            target = rollback.filename_stem(req.mod_id or req.filename or "").lower()

            for key in ["MODRINTH_PROJECTS", "MODRINTH_DISABLED", "CURSEFORGE_FILES", "CURSEFORGE_DISABLED"]:
                if key in env_map:
                    items = [x.strip() for x in env_map[key].split(",") if x.strip()]
                    items = [x for x in items if rollback.modrinth_entry_id(x).lower() != target]
                    env_map[key] = ",".join(items)

            if is_list:
                new_env = [f"{k}={v}" for k, v in env_map.items()]
                service["environment"] = new_env
            else:
                service["environment"] = env_map

            instance_compose.write_yaml(compose_path, cdata, sort_keys=False)
            deleted = True

            record_cf_file(base_path, target, None)
            record_cf_file(base_path, target, None, "modrinth_files")
    except Exception as e:
        print(f"Error removing mod from compose: {e}")

    if deleted:
        mark_mods_changed(instance_id)
    return {"message": "Mod deleted successfully", "deleted": deleted, "environment": environment}


@app.delete("/api/instances/{instance_id}/mods/changed")
def dismiss_mods_changed(instance_id: str):
    """Stop saying that the server needs a restart to load its changed mods."""
    save_instance_meta(get_instance_path(instance_id), {"mods_changed_at": None})
    return {"dismissed": True}


@app.post("/api/instances/{instance_id}/mods/upload")
async def upload_instance_mod(instance_id: str, file: UploadFile = File(...)):
    """Upload a custom mod (.jar, .zip or .litemod) to the instance mods directory."""
    filename = safe_file_name(file.filename)
    mods_dir = get_instance_mods_dir(instance_id)
    if not rollback.is_mod_file(filename, mods_dir):
        plugins = os.path.basename(mods_dir) == "plugins"
        raise HTTPException(status_code=400, detail="Only .jar files are allowed" if plugins else "Only .jar, .zip or .litemod files are allowed")
    return await save_uploaded_mod(instance_id, mods_dir, file, filename, before_changing_mods(instance_id))


async def save_uploaded_mod(instance_id: str, mods_dir: str, file: UploadFile, filename: str, reason: str) -> dict:
    """Put an uploaded mod or plugin in its folder. reason is the one of the snapshot taken first."""
    dest_path = mod_file_path(mods_dir, filename)
    if not dest_path or os.path.isdir(dest_path):
        raise HTTPException(status_code=400, detail="Invalid file name")
    await asyncio.to_thread(take_pre_update_snapshot, get_instance_path(instance_id), reason)

    # Stream into a bounded temp file first so oversized or failed uploads never leave partial jars (#222)
    tmp_path = content_limits._part_path(dest_path)
    try:
        try:
            await content_limits.save_upload_bounded(
                file,
                tmp_path,
                max_bytes=content_limits.MAX_MOD_JAR_BYTES,
                label="Mod file",
            )
            jar_budget = content_limits.ArchiveBudget(
                max_members=content_limits.JAR_MAX_MEMBERS,
                max_member_bytes=content_limits.JAR_MAX_METADATA_BYTES,
                max_total_bytes=content_limits.JAR_MAX_TOTAL_READ_BYTES,
                deadline_seconds=content_limits.DEFAULT_METADATA_DEADLINE,
                label=filename,
            )
            meta = await content_limits.run_bounded(
                lambda: parse_mod_jar_metadata(tmp_path, budget=jar_budget),
                timeout=content_limits.DEFAULT_METADATA_DEADLINE,
                budget=jar_budget,
            )
        except content_limits.ContentLimitError as e:
            raise HTTPException(status_code=e.status_code, detail=str(e))
        if os.path.islink(dest_path):
            raise HTTPException(status_code=400, detail="Invalid file name")
        os.replace(tmp_path, dest_path)
        tmp_path = None
    finally:
        content_limits._cleanup_quietly(tmp_path)

    await asyncio.to_thread(mark_mods_changed, instance_id)
    return {
        "message": f"Mod {filename} uploaded successfully",
        "filename": filename,
        "name": meta["name"],
        "version": meta["version"]
    }


# ==========================================
# Updating mods (#49)
# ==========================================

MODS_UPDATE_REASON = "Before updating"
UPDATE_SETTINGS_CHANGED = "The server's settings changed meanwhile, so nothing was updated. Check for updates again."
# What the last check found, by server. Only here: after a restart of Isopod the user checks again.
_update_plans: Dict[str, dict] = {}
_update_jobs: Dict[str, dict] = {}
_update_locks: Dict[str, asyncio.Lock] = {}
CF_PACK_TYPES = {"AUTO_CURSEFORGE", "CURSEFORGE", "FTBA"}


def _split_list(value: Optional[str]) -> List[str]:
    return [x.strip() for x in (value or "").split(",") if x.strip()]


def _update_basis(env: dict) -> list:
    """The settings that decide which files fit a server. A plan made with others doesn't count anymore."""
    entries = _split_list(env.get("MODRINTH_PROJECTS")) + _split_list(env.get("MODRINTH_DISABLED"))
    return [env.get(key) or "" for key in ("TYPE", "VERSION", "ISOPOD_MODPACK_LOADER", "MODRINTH_MODPACK", "MODRINTH_VERSION", "CF_SLUG", "CF_FILE_ID",
                                           "MODRINTH_PROJECTS_DEFAULT_VERSION_TYPE", "MODRINTH_ALLOWED_VERSION_TYPE")] \
        + [sorted(rollback.modrinth_entry_id(e).lower() for e in entries if rollback.modrinth_entry_id(e) != e)]


def _java_env(instance_id: str) -> Tuple[str, dict]:
    path = get_instance_path(instance_id)
    env = read_compose_env(path)
    if bedrock.is_bedrock(env.get("TYPE")):
        raise HTTPException(status_code=400, detail="Bedrock servers have no mods.")
    if pumpkin.is_pumpkin(env.get("TYPE")):
        raise HTTPException(status_code=400, detail="Pumpkin servers have no mods.")
    return path, env


async def _update_server(path: str, env: dict) -> mod_updates.Server:
    server_type = instance_mod_loader(env)
    is_pack = server_type.lower() in MODPACK_SERVER_TYPES
    # A modpack brings its own version, so "latest" would be a guess
    unclear = is_pack and (env.get("VERSION") or "latest").lower() in ("latest", "snapshot")
    mc_version = "" if unclear else await real_mc_version(env.get("VERSION") or "latest", server_type)
    if not mc_version:
        raise HTTPException(status_code=409, detail="Isopod can't tell which Minecraft version this server runs, so it can't look for updates. "
                                                    "Pick a version in the Version tab.")
    entries = _split_list(env.get("MODRINTH_PROJECTS")) + _split_list(env.get("MODRINTH_DISABLED"))
    return mod_updates.Server(
        mc_version=mc_version,
        loaders=json.loads(modrinth_loader_filter(server_type).get("loaders", "[]")),
        # As in the server image's start-setupModpack
        allowed=(env.get("MODRINTH_PROJECTS_DEFAULT_VERSION_TYPE") or env.get("MODRINTH_ALLOWED_VERSION_TYPE") or "release").strip().lower(),
        listed={rollback.modrinth_entry_id(e).lower() for e in entries},
        pinned={rollback.modrinth_entry_id(e).lower() for e in entries if rollback.modrinth_entry_id(e) != e},
        pack_files=await asyncio.to_thread(modpacks.pack_files, path) if env.get("MODRINTH_MODPACK") else set(),
        all_from_pack=(env.get("TYPE") or "").strip().upper() in CF_PACK_TYPES or technic.is_pack(env),
        is_plugins=is_plugin_server(server_type),
    )


async def _curseforge_update(client: httpx.AsyncClient, server: mod_updates.Server, server_type: str, mod: dict,
                             is_installed: Callable[[str], bool], listed: Set[str], record: dict) -> Tuple[Optional[dict], Optional[str]]:
    """A CurseForge mod's newer file and the mods it needs, or why there's none to install. (None, None) if it's up to date."""
    if not cf_api_key():
        return None, CF_KEY_MISSING
    try:
        files = await cf_matching_files(client, mod["id"], server.mc_version, server_type)
        if not files:
            return None, "CurseForge has no file for this kind of server."
        file, name = files[0], _enabled_name(mod["filename"]).lower()
        # By its hash first: authors use a name again for another file
        installed = next((f for f in files if any(str(h.get("value")).lower() == mod["sha1"] for h in f.get("hashes") or [])), None) \
            or next((f for f in files if (f.get("fileName") or "").lower() == name), None)
        date = (installed or {}).get("fileDate") or (record.get("date") if (record.get("file") or "").lower() == name else None)
        # Without a date it's no longer listed. The server replaces it with the newest one at its next start as well.
        if installed is file or date and (file.get("fileDate") or "") <= date:
            return None, None
        if not file.get("downloadUrl"):
            return None, "There's a newer file, but its author only allows downloads through the CurseForge app."
        if not mod_updates.usable_name(file.get("fileName") or ""):
            return None, "The name of its new file can't be used in the server's folder."
        update = {"latest": file.get("displayName") or file["fileName"], "date": file.get("fileDate"),
                  "uses": [], "version_type": {1: "release", 2: "beta"}.get(file.get("releaseType"), "alpha"),
                  "url": f"{mod['url']}/files/{file['id']}" if (mod.get("url") or "").startswith("https://www.curseforge.com/") else mod.get("url"),
                  "install": {"url": file["downloadUrl"], "filename": file["fileName"], "published": PublishedFile.curseforge(file)},
                  "needs": [], "new_mods": {}}
        if not mod["enabled"]:
            return update, None
        for project_id in await cf_required_dependencies(client, mod["id"], server.mc_version, server_type):
            project = mod_metadata_cache.get(project_id) or {}
            if project_id in listed or is_installed(project.get("slug") or project_id):
                continue
            name = project.get("name") or project_id
            needed = await cf_newest_file(client, project_id, server.mc_version, server_type)
            if not needed or not needed.get("downloadUrl") or not mod_updates.usable_name(needed.get("fileName") or ""):
                update["blocked"] = f"It needs {name}, which has no file for this server."
                break
            key = f"cf:{project_id}"
            update["needs"].append(key)
            update["new_mods"][key] = {
                "id": project_id, "provider": "curseforge", "entry": project_id, "name": name, "slug": project.get("slug"), "date": needed.get("fileDate"),
                "version": needed.get("displayName") or needed["fileName"], "url": project.get("url"), "required": [],
                "install": {"url": needed["downloadUrl"], "filename": needed["fileName"], "published": PublishedFile.curseforge(needed)},
            }
        return update, None
    except HTTPException as e:
        return None, str(e.detail)
    except MismatchError as e:
        return None, str(e)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        return None, "CurseForge didn't answer, or its answer couldn't be read."


def _hash_mods(mods_dir: str, mods: List[dict]) -> List[dict]:
    """The mods, with the sha1 of those that have a file."""
    hashed = []
    for mod in mods:
        if mod["source"] == "file":
            try:
                mod = {**mod, "sha1": image_mods.sha1(os.path.join(mods_dir, mod["filename"]))}
            except OSError as e:
                # Removed since, or a link
                print(f"Couldn't read {mod['filename']}: {e}")
                continue
        hashed.append(mod)
    return hashed


def _current_plan(path: str, env: dict) -> Optional[dict]:
    plan = _update_plans.get(path)
    return plan if plan and plan["basis"] == _update_basis(env) else None


@app.get("/api/instances/{instance_id}/mods/updates")
def get_mod_updates(instance_id: str) -> dict:
    """What the last check found that's still there to update, and how the last update is going or went."""
    path, env = _java_env(instance_id)
    plan = _current_plan(path, env)
    if plan:
        mods_dir = get_instance_mods_dir(instance_id, create=False)
        there = {_enabled_name(name).lower() for name in os.listdir(mods_dir)} if os.path.isdir(mods_dir) else set()
        plan = mod_updates.public({**plan, "updates": [u for u in plan["updates"] if _enabled_name(u["filename"]).lower() in there]})
    return {"check": plan, "job": _update_jobs.get(path)}


@app.post("/api/instances/{instance_id}/mods/updates/check")
async def check_mod_updates(instance_id: str) -> dict:
    """Ask Modrinth and CurseForge for newer versions of all installed mods."""
    path, env = _java_env(instance_id)
    async with _update_locks.setdefault(path, asyncio.Lock()):
        if (_update_jobs.get(path) or {}).get("running"):
            raise HTTPException(status_code=409, detail="Mods are being updated on this server. Check again when that's done.")
        server = await _update_server(path, env)
        mods = await list_instance_mods(instance_id)
        mods = await asyncio.to_thread(_hash_mods, get_instance_mods_dir(instance_id, create=False), mods)
        cf_records = cf_installed_files(path)
        listed_cf = set(_split_list(env.get("CURSEFORGE_FILES")) + _split_list(env.get("CURSEFORGE_DISABLED")))

        def names_match(mod: dict, slug: str) -> bool:
            jar_id = None if mod["source"] != "file" else _installed_jar_id(instance_id, mod["filename"])
            return mod["id"].lower() == slug.lower() or _is_from_project(mod["filename"], jar_id, slug)
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            try:
                plan = await mod_updates.check(client, server, mods, names_match, lambda mod, is_installed: _curseforge_update(
                    client, server, instance_mod_loader(env), mod, is_installed, listed_cf, cf_records.get(mod["id"]) or {}))
            except mod_updates.CheckError as e:
                raise HTTPException(status_code=502, detail=str(e))
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                raise HTTPException(status_code=502, detail="Modrinth's answer couldn't be read. Try again later.") from e
        _update_plans[path] = {**plan, "basis": _update_basis(env)}
        _update_jobs.pop(path, None)
        return mod_updates.public(plan)


def _installed_jar_id(instance_id: str, filename: str) -> Optional[str]:
    try:
        return parse_mod_jar_metadata(os.path.join(get_instance_mods_dir(instance_id, create=False), filename)).get("id")
    except (OSError, content_limits.ContentLimitError):
        return None


class UpdateModsRequest(BaseModel):
    check_id: str
    # The mods to update, by their files' names in the check
    filenames: List[str]


@app.post("/api/instances/{instance_id}/mods/updates/apply", status_code=202)
async def apply_mod_updates(instance_id: str, req: UpdateModsRequest) -> dict:
    """Start updating mods to the versions the last check found. GET .../mods/updates says how it's going."""
    path, env = _java_env(instance_id)
    async with _update_locks.setdefault(path, asyncio.Lock()):
        if (_update_jobs.get(path) or {}).get("running"):
            raise HTTPException(status_code=409, detail="Mods are already being updated on this server.")
        plan = _current_plan(path, env)
        if not plan or plan["id"] != req.check_id:
            raise HTTPException(status_code=409, detail="The server's settings changed, or someone else checked since. Check for updates again.")
        wanted = {_enabled_name(name) for name in req.filenames}
        updates = [u for u in plan["updates"] if _enabled_name(u["filename"]) in wanted and not u["blocked"]]
        if not updates or len(updates) != len(wanted):
            raise HTTPException(status_code=409, detail="Not all of these mods can be updated. Check for updates again.")
        new_ids = list(dict.fromkeys(p for u in updates for p in u["needs"]))
        job = {"running": True, "step": "download", "done": 0, "total": len(updates) + len(new_ids), "name": None,
               "updated": [], "added": [], "failed": [], "settings": {"pins": {}, "added": {}}, "error": None}
        _update_jobs[path] = job
        task = asyncio.create_task(_run_mod_updates(instance_id, path, plan, updates, new_ids, job))
        # The loop only keeps a weak reference
        _update_tasks.add(task)
        task.add_done_callback(_update_tasks.discard)
        return job


_update_tasks: Set[asyncio.Task] = set()


async def _run_mod_updates(instance_id: str, path: str, plan: dict, updates: List[dict], new_ids: List[str], job: dict) -> None:
    try:
        with tempfile.TemporaryDirectory() as downloads:
            sources: Dict[str, str] = {}
            problems: Dict[str, str] = {}
            items = [(p, plan["new_mods"][p]) for p in new_ids] + [(u["filename"], u) for u in updates]
            async with httpx.AsyncClient(timeout=45.0, follow_redirects=True) as client:
                for index, (key, item) in enumerate(items):
                    lost = next((p for p in item.get("needs") or [] if p in problems), None)
                    job["name"] = item["name"]
                    if lost:
                        problems[key] = f"It needs {plan['new_mods'][lost]['name']}, which couldn't be downloaded: {problems[lost]}"
                    else:
                        try:
                            source = os.path.join(downloads, str(index), item["install"]["filename"])
                            await content_limits.stream_download_to_file(
                                client, item["install"]["url"], source,
                                max_bytes=content_limits.MAX_MOD_JAR_BYTES,
                                deadline_seconds=content_limits.DEFAULT_DOWNLOAD_DEADLINE,
                                follow_redirects=True,
                                label="The download",
                                published=item["install"]["published"],
                            )
                            sources[key] = source
                        except (content_limits.ContentLimitError, MismatchError) as e:
                            problems[key] = str(e)
                        except httpx.HTTPError:
                            problems[key] = "The connection failed during the download."
                    job["done"] += 1
            job["name"] = None
            # Not one that only a mod that failed needs
            ready = [u for u in updates if u["filename"] in sources]
            needed = [p for p in new_ids if p in sources and any(p in u["needs"] for u in ready)]
            job["failed"] = [{"name": u["name"], "reason": problems[u["filename"]]} for u in updates if u["filename"] in problems]
            if ready:
                kind = "plugins" if is_plugin_server(read_compose_env(path).get("TYPE")) else "mods"
                # It can have been renamed or deleted during the downloads. A snapshot would make its folder again.
                if not os.path.isdir(path) or _update_basis(read_compose_env(path)) != plan["basis"]:
                    raise HTTPException(status_code=409, detail=UPDATE_SETTINGS_CHANGED)
                job["step"] = "backup"
                await asyncio.to_thread(take_pre_update_snapshot, path, f"{MODS_UPDATE_REASON} {kind}")
                job["step"] = "install"
                await server_operations.in_thread(_put_updates, instance_id, path, plan, ready, [plan["new_mods"][p] for p in needed],
                                                  {**{u["filename"]: sources[u["filename"]] for u in ready}, **{plan["new_mods"][p]["id"]: sources[p] for p in needed}}, job)
    except HTTPException as e:
        job["error"] = str(e.detail)
    except Exception as e:
        print(f"Couldn't update the mods of {os.path.basename(path)}: {type(e).__name__}: {e}")
        job["error"] = "Something went wrong, so nothing was changed."
    finally:
        job.update(running=False, name=None)


def _put_updates(instance_id: str, path: str, plan: dict, updates: List[dict], new_mods: List[dict], sources: Dict[str, str], job: dict) -> None:
    """Swap the downloaded files in: all that still can be, or none if something goes wrong on the way."""
    # Anything that starts, copies or restores the server waits for this, or this doesn't happen
    with server_operations.operation(path, "mods"):
        env = read_compose_env(path)
        if _update_basis(env) != plan["basis"]:
            raise HTTPException(status_code=409, detail=UPDATE_SETTINGS_CHANGED)
        mods_dir = get_instance_mods_dir(instance_id)
        data = os.path.join(path, "data")
        root = data if safe_files.is_inside(data, mods_dir) else path
        failed: List[dict] = []
        files: Dict[str, str] = {}
        old: List[str] = []
        done: List[Tuple[dict, str]] = []
        try:
            with hybrids.mod_folder(root, mods_dir) as folder:
                for update in updates:
                    # It can have been turned on or off since the check
                    base = _enabled_name(update["filename"])
                    names = [n for n in (base, f"{base}.disabled") if folder.is_plugin(n)]
                    try:
                        same = len(names) == 1 and image_mods.sha1(os.path.join(mods_dir, names[0])) == update["sha1"]
                    except OSError:
                        same = False
                    if not same:
                        failed.append({"name": update["name"], "reason": "Its file changed since the check." if names else "Its file isn't there anymore."})
                        continue
                    if names[0] == base and update["needs_later"] or not all(folder.is_plugin(n) for n in update["uses"]):
                        failed.append({"name": update["name"], "reason": "The mods it needs changed since the check. Check for updates again."})
                        continue
                    new = update["install"]["filename"]
                    if new in files or f"{new}.disabled" in files or any(folder.taken(n) and n not in names for n in (new, f"{new}.disabled")):
                        failed.append({"name": update["name"], "reason": f"There's already another file named {new}."})
                        continue
                    old.append(names[0])
                    files[new if names[0] == base else f"{new}.disabled"] = sources[update["filename"]]
                    done.append((update, new))
                still_needed = {p for u, _ in done for p in u["needs"]}
                added = []
                for mod in new_mods:
                    name = mod["install"]["filename"]
                    if not any(plan["new_mods"][p] is mod for p in still_needed):
                        continue
                    if name in files or any(folder.taken(n) for n in (name, f"{name}.disabled")):
                        raise HTTPException(status_code=409, detail=f"{mod['name']} can't be added, because there's already a file named {name}. Nothing was updated.")
                    files[name] = sources[mod["id"]]
                    added.append(mod)
                if done:
                    settings = {"pins": {u["entry"]: u["version_id"] for u, _ in done if u["pinned"]},
                                "added": {key: names for provider, key in (("modrinth", "MODRINTH_PROJECTS"), ("curseforge", "CURSEFORGE_FILES"))
                                          for names in [[m["entry"] for m in added if m["provider"] == provider]] if names}}
                    with folder.swap(files, old) as aside:
                        # Uploads don't wait for this, and copying the new files took a moment
                        for (update, _), name in zip(done, old):
                            if image_mods.sha1(os.path.join(mods_dir, aside[name])) != update["sha1"]:
                                raise HTTPException(status_code=409, detail=f"The file of {update['name']} was replaced meanwhile, so nothing was updated. Check for updates again.")
                        # Nor does saving the settings
                        env = read_compose_env(path)
                        if _update_basis(env) != plan["basis"]:
                            raise HTTPException(status_code=409, detail=UPDATE_SETTINGS_CHANGED)
                        changes = _update_env(env, settings)
                        if changes:
                            set_compose_env(path, changes)
                        try:
                            _record_updates(path, done, added, sources)
                        except Exception:
                            if changes:
                                set_compose_env(path, {k: env.get(k, "") for k in changes})
                            raise
                    job.update(settings=settings, updated=[{"name": u["name"], "from": u["current"], "to": u["latest"]} for u, _ in done],
                               added=[m["name"] for m in added])
                    # The rest can still be updated from the same check, without what's there now
                    here = {p for p, mod in plan["new_mods"].items() if mod in added}
                    renamed = {u["filename"]: name for u, name in done}
                    plan["updates"] = [{**u, "needs": [p for p in u["needs"] if p not in here], "uses": [renamed.get(n, n) for n in u["uses"]]}
                                       for u in plan["updates"] if all(u is not d for d, _ in done)]
                    mark_mods_changed(instance_id)
        except safe_files.UnsafePathError as e:
            raise HTTPException(status_code=403, detail=f"{e} Delete the link in the Files tab.") from e
        except OSError as e:
            print(f"Couldn't put the new mods of {os.path.basename(path)} in place: {e}")
            raise HTTPException(status_code=500, detail="The new files couldn't be put in the server's folder, so nothing was changed.") from e
        job["failed"] = job["failed"] + failed


def _update_env(env: dict, settings: dict) -> dict:
    """The settings to change: mods held at a version are now held at the new one, and new mods join the list.
    The dashboard does the same to settings that are open, in withModUpdates."""
    new_env = rollback.pin_modrinth(env, settings["pins"])
    for key, names in settings["added"].items():
        there = {rollback.modrinth_entry_id(e).lower() for e in _split_list(new_env.get(key))}
        new_env[key] = ",".join(_split_list(new_env.get(key)) + [n for n in names if n.lower() not in there])
    return {k: v for k, v in new_env.items() if env.get(k) != v}


def _record_updates(path: str, updates: List[Tuple[dict, str]], added: List[dict], sources: Dict[str, str]) -> None:
    """Say which files came from which project, as for mods that are downloaded one by one."""
    records: Dict[str, Dict[str, Optional[dict]]] = {"modrinth_files": {}, "curseforge_files": {}}
    known = cf_installed_files(path)
    for item, name, source in [(u, name, sources[u["filename"]]) for u, name in updates] + [(m, m["install"]["filename"], sources[m["id"]]) for m in added]:
        if not item["entry"]:
            continue
        jar_id = parse_mod_jar_metadata(source).get("id")
        if item["provider"] == "curseforge":
            before = known.get(item["entry"]) or {}
            records["curseforge_files"][item["entry"]] = {"slug": before.get("slug") or item.get("slug"), "name": before.get("name") or item["name"], "file": name, "mod_id": jar_id, "date": item.get("date")}
        else:
            records["modrinth_files"][item["entry"].lower()] = {"file": name, "mod_id": jar_id, "project": item.get("project") or item["id"],
                                                                "sha1": image_mods.sha1(source)}
    # Both at once, so a failure leaves neither
    change_instance_meta(path, lambda meta: {key: {**(meta.get(key) or {}), **changes} for key, changes in records.items() if changes} or None)


# ==========================================
# Plugins of servers that run mods too (#87)
# ==========================================

PLUGINS_REASON = "Before changing plugins"
# The most plugins one install can add, so a broken dependency chain can't run forever
MAX_PLUGIN_DEPENDENCIES = 20
_plugin_locks: Dict[str, asyncio.Lock] = {}


def hybrid_plugins(instance_id: str) -> Tuple[str, dict]:
    """(instance path, compose env) of a hybrid server. A 400 for others: the Mods tab's one list has their mods or
    plugins."""
    path = get_instance_path(instance_id)
    env = read_compose_env(path)
    if not hybrids.get(env.get("TYPE")):
        raise HTTPException(status_code=400, detail="Only servers that run both mods and plugins have a separate list of plugins.")
    return path, env


@contextlib.contextmanager
def open_plugins(instance_path: str) -> Iterator[hybrids.PluginFolder]:
    try:
        with hybrids.plugin_folder(instance_path) as folder:
            yield folder
    except safe_files.UnsafePathError as e:
        raise HTTPException(status_code=403, detail=f"{e} Delete the link in the Files tab.") from e


MOD_LISTS = ("MODRINTH_PROJECTS", "MODRINTH_DISABLED", "CURSEFORGE_FILES", "CURSEFORGE_DISABLED")


def parked_mods(instance_path: str, env: dict) -> Dict[str, str]:
    """The lists of mods a hybrid had before it became a plugin server, if it's to run the same loader and Minecraft
    version again. With others its mods may not have a file, and the server wouldn't start."""
    parked = get_instance_meta(instance_path).get("parked_mods") or {}
    if [parked.get("loader"), parked.get("version")] != [hybrids.get(env.get("TYPE")).mod_loader, env.get("VERSION")]:
        return {}
    return dict(parked.get("lists") or {})


def part_mods_and_plugins(instance_path: str, old_env: dict) -> None:
    """After a plugin server became a hybrid, or a hybrid a plugin server: keep what's known about its files."""
    # The image deletes files it listed here once it doesn't install them anymore. They stay, so they're no longer its own.
    for name in (image_mods.MANIFEST, image_mods.CURSEFORGE_MANIFEST):
        try:
            os.remove(os.path.join(instance_path, "data", name))
        except FileNotFoundError:
            pass
    old_type = old_env.get("TYPE")
    if hybrids.get(old_type):
        lists = {key: old_env[key] for key in MOD_LISTS if old_env.get(key)}
        save_instance_meta(instance_path, {"parked_mods": {"loader": hybrids.get(old_type).mod_loader, "version": old_env.get("VERSION"), "lists": lists}})
        return
    listed = {rollback.modrinth_entry_id(x).lower() for key in MOD_LISTS[:2] for x in (old_env.get(key) or "").split(",") if x.strip()}
    plugins = {slug: rec for slug, rec in modrinth_installed_files(instance_path).items() if slug in listed}
    record_files(instance_path, {slug: {k: rec.get(k) for k in ("file", "mod_id", "project")} for slug, rec in plugins.items()}, "plugin_files")
    record_files(instance_path, {slug: None for slug in plugins}, "modrinth_files")
    save_instance_meta(instance_path, {"parked_mods": None})


def installed_plugins(instance_path: str) -> Dict[str, dict]:
    """Plugins Isopod downloaded for a hybrid server: the Modrinth slug -> {file, mod_id, project}."""
    return dict(get_instance_meta(instance_path).get("plugin_files") or {})


@app.get("/api/instances/{instance_id}/plugins")
async def list_hybrid_plugins(instance_id: str) -> List[dict]:
    """The plugins in a hybrid server's folder, like the mods list."""
    path, _ = hybrid_plugins(instance_id)
    plugins_dir = os.path.join(path, "data", "plugins")
    check_mods_dir(path, plugins_dir)
    records = installed_plugins(path)
    try:
        plugins, _, _ = await content_limits.run_bounded(
            lambda: _scan_mod_files_on_disk(plugins_dir, {}, content_limits.ArchiveBudget(
                max_members=content_limits.JAR_MAX_MEMBERS,
                max_member_bytes=content_limits.JAR_MAX_METADATA_BYTES,
                max_total_bytes=content_limits.JAR_MAX_TOTAL_READ_BYTES,
                deadline_seconds=content_limits.DEFAULT_METADATA_DEADLINE,
                label="Plugin list scan",
            ), list(records), {}, records),
            timeout=content_limits.DEFAULT_METADATA_DEADLINE,
        )
    except content_limits.ContentLimitError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))
    for plugin in plugins:
        plugin["url"] = plugin["url"] and plugin["url"].replace("https://modrinth.com/mod/", "https://modrinth.com/plugin/")
    return sorted(plugins, key=lambda p: p["name"].lower())


async def _find_plugins(client: httpx.AsyncClient, project_id: str, server_type: str, mc_version: str) -> List[Tuple[dict, dict]]:
    """(project, file) for a Modrinth plugin and all it requires. A 409 if one has no file for the server."""
    hybrid = hybrids.get(server_type)
    return await _find_projects(client, project_id, list(hybrid.plugin_loaders), mc_version, "plugin", f"{hybrid.name} {mc_version}")


async def _find_projects(client: httpx.AsyncClient, project_id: str, loaders: List[str], mc_version: str, kind: str,
                         server: str) -> List[Tuple[dict, dict]]:
    """(project, file) for a Modrinth project of this kind and all it requires. server says what they're for."""
    params = {"loaders": json.dumps(loaders), "game_versions": json.dumps([mc_version])}
    found: List[Tuple[dict, dict]] = []
    seen = set()
    queue = [project_id]
    while queue:
        wanted = queue.pop(0)
        res = await client.get(f"https://api.modrinth.com/v2/project/{url_segment(wanted, f'{kind} ID')}")
        if res.status_code == 404:
            raise HTTPException(status_code=404, detail=f"Modrinth doesn't have the {kind} {wanted}.")
        res.raise_for_status()
        project = res.json()
        if project["id"] in seen:
            continue
        seen.add(project["id"])
        if len(seen) > MAX_PLUGIN_DEPENDENCIES:
            raise HTTPException(status_code=409, detail=f"This {kind} needs more than {MAX_PLUGIN_DEPENDENCIES} others.")
        res = await client.get(f"https://api.modrinth.com/v2/project/{project['id']}/version", params=params)
        res.raise_for_status()
        versions = [v for v in res.json() if v.get("files")]
        if not versions:
            raise HTTPException(status_code=409, detail=f"{project['title']} has no {kind} file for {server}. Nothing was installed.")
        files = versions[0]["files"]
        found.append((project, next((f for f in files if f.get("primary")), files[0])))
        queue += [d["project_id"] for d in versions[0].get("dependencies") or []
                  if d.get("dependency_type") == "required" and d.get("project_id")]
    return found


class InstallPluginRequest(BaseModel):
    project_id: str


def _put_plugins(path: str, plugins: List[Tuple[dict, str, str]]) -> Tuple[List[str], Optional[dict]]:
    """Put downloaded plugins (project, file name, where it is now) in the server's folder: all, or none if one can't be.
    The first is the one that was asked for, and the others are what it requires. Those stay as they are if they're
    there, but are turned on. Returns the names of the new ones, and the snapshot taken first."""
    records = installed_plugins(path)
    with open_plugins(path) as folder:
        add: Dict[str, str] = {}
        enable, replaced, names = [], [], []
        changes: Dict[str, Optional[dict]] = {}
        for index, (project, name, source) in enumerate(plugins):
            slug = (project.get("slug") or project["id"]).lower()
            key = next((k for k, rec in records.items() if rec.get("project") == project["id"]), slug if slug in records else None)
            file = records[key]["file"] if key else ""
            old = [n for n in (file, f"{file}.disabled") if key and folder.is_plugin(n)]
            if old and index:
                if file not in old:
                    enable.append(file)
                continue
            if name in add or any(folder.taken(n) and n not in old for n in (name, f"{name}.disabled")):
                raise HTTPException(status_code=409, detail=f"There's already another plugin file named {name}, which {project['title']} would replace. "
                                                            "Remove that one first. Nothing was installed.")
            add[name] = source
            replaced += [n for n in old if n != name]
            names.append(project["title"])
            if key:
                changes[key] = None
            changes[slug] = {"file": name, "mod_id": parse_mod_jar_metadata(source).get("id"), "project": project["id"]}
        snapshot = take_pre_update_snapshot(path, PLUGINS_REASON)
        folder.add(add)
        for name in replaced:
            folder.remove(name)
        for name in enable:
            folder.rename(f"{name}.disabled", name)
    record_files(path, changes, "plugin_files")
    return names, snapshot


@app.post("/api/instances/{instance_id}/plugins/install")
async def install_hybrid_plugin(instance_id: str, req: InstallPluginRequest):
    """Download a plugin from Modrinth, with the plugins it requires. Installing one again gets its newest version."""
    path, env = hybrid_plugins(instance_id)
    async with _plugin_locks.setdefault(path, asyncio.Lock()):
        # Nothing goes in the server's folder until everything is here
        with tempfile.TemporaryDirectory() as downloads:
            try:
                async with httpx.AsyncClient(timeout=45.0, follow_redirects=True) as client:
                    mc_version = await real_mc_version(env.get("VERSION") or "latest", env["TYPE"])
                    plugins = []
                    for index, (project, file) in enumerate(await _find_plugins(client, req.project_id, env["TYPE"], mc_version)):
                        name = file.get("filename") or f"{project['id']}.jar"
                        # It comes from Modrinth, so it must be a name and not a path (#221)
                        if not name.lower().endswith(".jar") or re.search(r"[/\\\0]", name):
                            raise HTTPException(status_code=409, detail=f"The file name of {project['title']} can't be used in the server's folder. Nothing was installed.")
                        source = os.path.join(downloads, f"{index}.jar")
                        await content_limits.stream_download_to_file(
                            client, file["url"], source,
                            max_bytes=content_limits.MAX_MOD_JAR_BYTES,
                            deadline_seconds=content_limits.DEFAULT_DOWNLOAD_DEADLINE,
                            follow_redirects=True,
                            label=f"The download of {project['title']}",
                            published=PublishedFile.modrinth(file),
                        )
                        plugins.append((project, name, source))
                installed, snapshot = await asyncio.to_thread(_put_plugins, path, plugins)
            except (content_limits.ContentLimitError, MismatchError) as e:
                raise HTTPException(status_code=502, detail=f"{e} Nothing was installed.")
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
                raise HTTPException(status_code=502, detail="Modrinth didn't answer, or its answer couldn't be read. Nothing was installed.") from e
        for project, _, _ in plugins:
            slug = (project.get("slug") or project["id"]).lower()
            mod_metadata_cache.setdefault(slug, {"id": slug, "name": project["title"], "summary": project.get("description"), "provider": "modrinth",
                                                 "icon_url": project.get("icon_url"), "url": f"https://modrinth.com/plugin/{slug}"})
        await asyncio.to_thread(mark_mods_changed, instance_id)
    return {"installed": installed, "snapshot": snapshot}


PLUGIN_GONE = "The plugin isn't there anymore."


class TogglePluginRequest(BaseModel):
    filename: str
    enabled: bool


@app.post("/api/instances/{instance_id}/plugins/toggle")
def toggle_hybrid_plugin(instance_id: str, req: TogglePluginRequest):
    """Turn a plugin on (.jar) or off (.jar.disabled)."""
    path, _ = hybrid_plugins(instance_id)
    name = _enabled_name(req.filename) + ("" if req.enabled else ".disabled")
    with open_plugins(path) as folder:
        if not folder.is_plugin(req.filename):
            raise HTTPException(status_code=404, detail=PLUGIN_GONE)
        if name != req.filename:
            if folder.taken(name):
                raise HTTPException(status_code=409, detail=f"There's already a file named {name}. Remove one of them first.")
            take_pre_update_snapshot(path, PLUGINS_REASON)
            folder.rename(req.filename, name)
            mark_mods_changed(instance_id)
    return {"filename": name, "enabled": req.enabled}


class DeletePluginRequest(BaseModel):
    filename: str


@app.post("/api/instances/{instance_id}/plugins/delete")
def delete_hybrid_plugin(instance_id: str, req: DeletePluginRequest):
    """Delete a plugin's file. The folder with its settings and data stays."""
    path, _ = hybrid_plugins(instance_id)
    with open_plugins(path) as folder:
        if not folder.is_plugin(req.filename):
            raise HTTPException(status_code=404, detail=PLUGIN_GONE)
        take_pre_update_snapshot(path, PLUGINS_REASON)
        folder.remove(req.filename)
    gone = _enabled_name(req.filename)
    record_files(path, {key: None for key, rec in installed_plugins(path).items() if rec.get("file") == gone}, "plugin_files")
    mark_mods_changed(instance_id)
    return {"deleted": True}


@app.post("/api/instances/{instance_id}/plugins/upload")
async def upload_hybrid_plugin(instance_id: str, file: UploadFile = File(...)):
    """Upload a plugin jar to a hybrid server. It replaces one with the same name, like an uploaded mod."""
    filename = safe_file_name(file.filename)
    if not filename.lower().endswith(".jar"):
        raise HTTPException(status_code=400, detail="Only .jar files are allowed")
    path, _ = hybrid_plugins(instance_id)

    def put(source: str) -> None:
        with open_plugins(path) as folder:
            folder.add({filename: source})
            if folder.is_plugin(f"{filename}.disabled"):
                folder.remove(f"{filename}.disabled")
    with tempfile.TemporaryDirectory() as uploads:
        saved = await save_uploaded_mod(instance_id, uploads, file, filename, PLUGINS_REASON)
        await asyncio.to_thread(put, os.path.join(uploads, filename))
    return saved


def bedrock_addon_context(instance_id: str) -> Tuple[str, str, dict]:
    """(instance path, data dir, compose env) for a Bedrock instance; 400 for a Java one."""
    path = get_instance_path(instance_id)
    env = read_compose_env(path)
    if not bedrock.is_bedrock(env.get("TYPE")):
        raise HTTPException(status_code=400, detail="Add-ons are only for Bedrock servers.")
    return path, os.path.join(path, "data"), env


@app.get("/api/instances/{instance_id}/addons")
def list_bedrock_addons(instance_id: str):
    """Behavior and resource packs installed on a Bedrock server, and which the world has on."""
    _, data_dir, env = bedrock_addon_context(instance_id)
    try:
        return bedrock_addons.list_addons(data_dir, env)
    except bedrock_addons.AddonError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/instances/{instance_id}/addons/upload")
async def upload_bedrock_addon(instance_id: str, file: UploadFile = File(...), type: Optional[str] = Form(None)):
    """Install a .mcpack or .mcaddon and turn its packs on for the world.

    type="resource" is the Resource Packs tab: only a .mcpack holding resource packs is installed.
    """
    path, data_dir, env = bedrock_addon_context(instance_id)
    filename = os.path.basename(file.filename or "")
    if type not in (None, "resource"):
        raise HTTPException(status_code=400, detail="type must be resource or left out.")
    extensions = bedrock_addons.RESOURCE_PACK_EXTENSIONS if type == "resource" else bedrock_addons.ADDON_EXTENSIONS
    if not filename.lower().endswith(extensions):
        detail = "Only .mcpack files can be installed as resource packs." if type == "resource" else "Only .mcpack and .mcaddon files can be installed."
        raise HTTPException(status_code=400, detail=detail)
    await asyncio.to_thread(take_pre_update_snapshot, path, "Before changing add-ons")
    tmp_fd, tmp_name = tempfile.mkstemp(suffix=".zip")
    os.close(tmp_fd)
    try:
        try:
            await content_limits.save_upload_bounded(
                file,
                tmp_name,
                max_bytes=content_limits.MAX_ADDON_UPLOAD_BYTES,
                label=filename,
            )
            addon_budget = content_limits.ArchiveBudget(
                max_members=bedrock_addons.MAX_ENTRIES,
                max_member_bytes=bedrock_addons.MAX_MEMBER_BYTES,
                max_total_bytes=bedrock_addons.MAX_UNPACKED_BYTES,
                deadline_seconds=content_limits.DEFAULT_EXTRACT_DEADLINE,
                label=filename,
            )
            installed = await content_limits.run_bounded(
                lambda: bedrock_addons.install_addon(
                    data_dir, tmp_name, filename, env, kind=type, shared_budget=addon_budget
                ),
                timeout=content_limits.DEFAULT_EXTRACT_DEADLINE,
                budget=addon_budget,
                pool="extract",
            )
        except content_limits.ContentLimitError as e:
            raise HTTPException(status_code=e.status_code, detail=f"{filename} wasn't installed. {e}")
        except bedrock_addons.AddonError as e:
            raise HTTPException(status_code=400, detail=f"{filename} wasn't installed. {e}")
    finally:
        content_limits._cleanup_quietly(tmp_name)
    return {"message": f"Installed {filename}", "installed": installed}


class AddonRequest(BaseModel):
    uuid: str
    enabled: Optional[bool] = None


@app.post("/api/instances/{instance_id}/addons/toggle")
def toggle_bedrock_addon(instance_id: str, req: AddonRequest):
    """Turn an installed pack on or off for the world, keeping its files."""
    path, data_dir, env = bedrock_addon_context(instance_id)
    if req.enabled is None:
        raise HTTPException(status_code=400, detail="enabled is required")
    take_pre_update_snapshot(path, "Before changing add-ons")
    try:
        bedrock_addons.toggle_addon(data_dir, req.uuid, req.enabled, env)
    except bedrock_addons.AddonError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"message": "Add-on enabled" if req.enabled else "Add-on disabled"}


@app.post("/api/instances/{instance_id}/addons/delete")
def delete_bedrock_addon(instance_id: str, req: AddonRequest):
    """Turn a pack off for the world and delete its files."""
    path, data_dir, env = bedrock_addon_context(instance_id)
    take_pre_update_snapshot(path, "Before changing add-ons")
    try:
        bedrock_addons.remove_addon(data_dir, req.uuid, env)
    except bedrock_addons.AddonError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"message": "Add-on removed"}


# Server TYPE -> the Modrinth loader categories whose mods it runs, besides plugin servers
MODRINTH_MOD_LOADERS = {
    "FABRIC": ["fabric"],
    "QUILT": ["quilt", "fabric"],
    "NEOFORGE": ["neoforge", "forge"],
    "FORGE": ["forge"],
    # The server image installs their mods for this one loader, and won't start if there's no file for it
    **{server_type: [hybrid.mod_loader.lower()] for server_type, hybrid in hybrids.HYBRIDS.items()},
}


def modrinth_loader_filter(server_type: str) -> Dict[str, str]:
    """The parameters for files that run on a server type. Empty for one that has no loader of its own."""
    loaders = PLUGIN_SERVER_LOADERS.get(server_type) or MODRINTH_MOD_LOADERS.get(server_type)
    if not loaders and server_type != "VANILLA" and server_type.lower() not in MODPACK_SERVER_TYPES:
        loaders = [server_type.lower()]
    return {"loaders": json.dumps(loaders)} if loaders else {}


async def modrinth_versions(client: httpx.AsyncClient, project_id: str, mc_version: str, server_type: str) -> Tuple[httpx.Response, list]:
    """Modrinth's last answer and a project's versions, newest first: those for this Minecraft version ("" for any)
    and server type, else those for the server type, else all of them."""
    filters = modrinth_loader_filter(server_type)
    tries = [{**filters, "game_versions": json.dumps([mc_version])}] if mc_version else []
    tries += [filters] if filters else []
    for params in [*tries, {}]:
        res = await client.get(f"https://api.modrinth.com/v2/project/{project_id}/version", params=params)
        versions = res.json() if res.status_code == 200 else None
        if versions and isinstance(versions, list):
            return res, versions
    return res, []


async def sync_instance_mods_to_disk(instance_id: str, env: Optional[dict] = None):
    """
    Download missing configured mod jar files for an instance directly into data/mods/ 
    so they exist immediately when configured/saved rather than waiting for server boot.
    Returns the mod ids it downloaded and the ones it could not, with the reasons.
    """
    path = get_instance_path(instance_id)
    mods_dir = get_instance_mods_dir(instance_id)

    if env is None:
        compose_path = os.path.join(path, "docker-compose.yml")
        if not os.path.exists(compose_path):
            return {"downloaded": [], "failed": [], "reasons": {}}
        with open(compose_path, "r") as f:
            cdata = instance_compose.read_yaml(f) or {}
        env_raw = cdata.get("services", {}).get("mc", {}).get("environment", {})
        env = {}
        if isinstance(env_raw, list):
            for item in env_raw:
                if "=" in item:
                    k, v = item.split("=", 1)
                    env[k] = v
        elif isinstance(env_raw, dict):
            env = env_raw

    server_type = instance_mod_loader(env)
    mc_version = await real_mc_version(env.get("VERSION") or "latest", server_type)

    # Collect existing mod files and parsed stems on disk (in bounded worker pool, #222)
    def _collect_existing_mods():
        stems = set()
        ids = set()
        files = []
        if os.path.exists(mods_dir):
            for entry in os.scandir(mods_dir):
                if entry.is_file() and rollback.is_mod_file(entry.name, mods_dir):
                    stem = rollback.filename_stem(entry.name).lower()
                    stems.add(stem)
                    jar_id = None
                    try:
                        jar_id = parse_mod_jar_metadata(entry.path).get("id")
                        if jar_id:
                            ids.add(jar_id.lower())
                    except Exception:
                        pass
                    files.append((entry.name, jar_id))
        return stems, ids, files

    existing_stems, existing_ids, existing_files = await content_limits.run_bounded(
        _collect_existing_mods,
        timeout=content_limits.DEFAULT_METADATA_DEADLINE,
    )

    def is_mod_on_disk(mid: str) -> bool:
        clean = mid.lower().strip()
        clean_no_hyphen = clean.replace("-", "").replace("_", "")
        if clean in existing_ids:
            return True
        for stem in existing_stems:
            stem_no_hyphen = stem.replace("-", "").replace("_", "")
            if clean == stem or clean_no_hyphen == stem_no_hyphen or clean in stem or stem in clean:
                return True
        return False

    m_enabled = [x.strip() for x in env.get("MODRINTH_PROJECTS", "").split(",") if x.strip()]
    m_disabled = [x.strip() for x in env.get("MODRINTH_DISABLED", "").split(",") if x.strip()]
    downloaded, reasons = [], {}
    modrinth_records = modrinth_installed_files(path)

    def entries_without_file() -> Tuple[List[str], Dict[str, str]]:
        """The projects without a checked record, and by their entries those that don't seem to have a file either."""
        projects = [rollback.project_for_file(name, jar_id, modrinth_records) for name, jar_id in existing_files]
        # Files from before Isopod recorded where they come from, or that didn't come from it
        unknown = [file for file, project in zip(existing_files, projects) if not project]
        unrecorded = {entry: mid for entry in m_enabled + m_disabled for mid in [rollback.modrinth_entry_id(entry)]
                      if mid.lower() not in projects or _unchecked(modrinth_records[mid.lower()])}
        return list(unrecorded.values()), {entry: mid for entry, mid in unrecorded.items()
                                           if mid.lower() not in projects and not any(_is_from_project(name, jar_id, mid) for name, jar_id in unknown)}
    unrecorded, without_file = await asyncio.to_thread(entries_without_file)

    async def record_modrinth(mid: str, file_path: str, project: Optional[str], published: bool) -> None:
        jar_id = (await content_limits.run_bounded(
            parse_mod_jar_metadata,
            file_path,
            timeout=content_limits.DEFAULT_METADATA_DEADLINE,
        )).get("id")
        name = os.path.basename(file_path)
        record_cf_file(path, mid.lower(), {"file": name[:-len(".disabled")] if name.endswith(".disabled") else name, "mod_id": jar_id, "project": project,
                                          "sha1": await asyncio.to_thread(image_mods.sha1, file_path) if published else None}, "modrinth_files")
        if jar_id:
            existing_ids.add(jar_id.lower())

    def why(e: Exception, source: str) -> str:
        if isinstance(e, (content_limits.ContentLimitError, MismatchError, HTTPException)):
            return e.detail if isinstance(e, HTTPException) else str(e)
        return f"The connection to {source} failed." if isinstance(e, httpx.HTTPError) else f"Something went wrong ({type(e).__name__})."

    async with httpx.AsyncClient(timeout=45.0, follow_redirects=True) as client:
        # 1. Modrinth
        question = _link_question(mods_dir, unrecorded, [name for name, _ in existing_files])
        linked = set()
        if without_file or not _asked_lately(path, question):
            linked = await link_modrinth_files(client, path, mods_dir, unrecorded, existing_files)
            if not linked:
                _links_looked_up[path] = (question, time.monotonic())
        for entry, mid in without_file.items():
            if is_mod_on_disk(mid) if linked is None else mid.lower() in linked:
                continue
            is_disabled = entry in m_disabled
            pin = entry[len(mid) + 1:] if entry != mid else ""
            try:
                versions = []
                if pin:
                    # Pinned by a crash rollback: only that version will do
                    res = await client.get(f"https://api.modrinth.com/v2/version/{url_segment(pin, 'version ID')}")
                    versions = [res.json()] if res.status_code == 200 else []
                    if not versions:
                        reasons[mid] = f"Modrinth didn't give the pinned version {pin} ({res.status_code})."
                        continue
                if not versions:
                    res, versions = await modrinth_versions(client, mid, mc_version, server_type)

                if versions:
                    chosen = versions[0]
                    files = chosen.get("files", [])
                    primary = next((f for f in files if f.get("primary")), files[0] if files else None)
                    if primary and primary.get("url"):
                        target_fname = primary.get("filename") or f"{mid}.jar"
                        if is_disabled and not target_fname.endswith(".disabled"):
                            target_fname += ".disabled"
                        # The file name comes from Modrinth, so it must land directly inside the mods folder (#221)
                        dest_path = mod_file_path(mods_dir, target_fname)
                        if not dest_path or os.path.isdir(dest_path):
                            reasons[mid] = "Its file name can't be used in the server's folder."
                            continue
                        # Turned on or off before Isopod recorded where files come from
                        other = mod_file_path(mods_dir, target_fname[:-len(".disabled")] if is_disabled else f"{target_fname}.disabled")
                        if other and os.path.isfile(other) and not os.path.exists(dest_path):
                            await record_modrinth(mid, other, chosen.get("project_id"), published=False)
                            continue
                        size = await content_limits.stream_download_to_file(
                            client,
                            primary["url"],
                            dest_path,
                            max_bytes=content_limits.MAX_MOD_JAR_BYTES,
                            deadline_seconds=content_limits.DEFAULT_DOWNLOAD_DEADLINE,
                            follow_redirects=True,
                            label="The download",
                            published=PublishedFile.modrinth(primary),
                        )
                        existing_stems.add(rollback.filename_stem(target_fname).lower())
                        existing_ids.add(mid.lower())
                        await record_modrinth(mid, dest_path, chosen.get("project_id"), published=True)
                        downloaded.append(mid)
                        print(f"Synced Modrinth mod {mid} -> {target_fname} ({size} bytes)")
                        continue
                reasons[mid] = ("Modrinth has no file for it." if res.status_code == 200 else
                                "Modrinth doesn't have it." if res.status_code == 404 else
                                f"Modrinth answered with an error ({res.status_code}).")
            except Exception as e:
                reasons[mid] = why(e, "Modrinth")
                print(f"Error syncing Modrinth mod {mid}: {e}")

        # 2. CurseForge. Only project IDs, which is what Isopod adds; the server resolves anything else itself.
        c_enabled = [x.strip() for x in env.get("CURSEFORGE_FILES", "").split(",") if x.strip()]
        c_disabled = [x.strip() for x in env.get("CURSEFORGE_DISABLED", "").split(",") if x.strip()]
        cf_records = cf_installed_files(path)
        for cid in c_enabled + c_disabled:
            if not cid.isdigit():
                continue
            rec = cf_records.get(cid) or {}
            label = rec.get("name") or (mod_metadata_cache.get(cid) or {}).get("name") or cid
            if rec.get("mod_id") and rec["mod_id"].lower() in existing_ids:
                continue
            if rec.get("file") and rollback.filename_stem(rec["file"]).lower() in existing_stems:
                continue
            if not cf_api_key():
                reasons[label] = CF_KEY_MISSING
                continue
            try:
                res = await client.get(f"{CF_API_BASE}/mods/{cid}", headers=cf_api_headers())
                if res.status_code != 200:
                    raise cf_status_error(res)
                project = cf_project_meta(res.json().get("data") or {})
                label = project["name"]
                # A jar the user uploaded themselves
                if not rec and project["slug"] and is_mod_on_disk(project["slug"]):
                    continue
                file = await cf_newest_file(client, cid, mc_version, server_type)
                # No downloadUrl when the author only allows downloads through the CurseForge app
                file_name = file.get("fileName") if file else None
                if file_name and cid in c_disabled:
                    file_name += ".disabled"
                dest_path = mod_file_path(mods_dir, file_name) if file_name else None
                if not file:
                    reasons[label] = f"CurseForge has no file for {f'Minecraft {mc_version} on ' if mc_version else ''}this kind of server."
                    continue
                if not file.get("downloadUrl"):
                    reasons[label] = "Its author only allows downloads through the CurseForge app."
                    continue
                if not dest_path or os.path.isdir(dest_path):
                    reasons[label] = "Its file name can't be used in the server's folder."
                    continue
                size = await content_limits.stream_download_to_file(
                    client,
                    file["downloadUrl"],
                    dest_path,
                    max_bytes=content_limits.MAX_MOD_JAR_BYTES,
                    deadline_seconds=content_limits.DEFAULT_DOWNLOAD_DEADLINE,
                    follow_redirects=True,
                    label="The download",
                    published=PublishedFile.curseforge(file),
                )
                jar_id = (await content_limits.run_bounded(
                    parse_mod_jar_metadata,
                    dest_path,
                    timeout=content_limits.DEFAULT_METADATA_DEADLINE,
                )).get("id")
                cf_records[cid] = {"slug": project["slug"], "name": project["name"], "file": file["fileName"], "mod_id": jar_id, "date": file.get("fileDate")}
                record_cf_file(path, cid, cf_records[cid])
                existing_stems.add(rollback.filename_stem(file["fileName"]).lower())
                if jar_id:
                    existing_ids.add(jar_id.lower())
                downloaded.append(label)
                print(f"Synced CurseForge mod {cid} -> {file['fileName']} ({size} bytes)")
            except Exception as e:
                reasons[label] = why(e, "CurseForge")
                print(f"Error syncing CurseForge mod {cid}: {e}")

    return {"downloaded": downloaded, "failed": list(reasons), "reasons": reasons}



@app.post("/api/instances/{instance_id}/mods/sync")
async def sync_instance_mods(instance_id: str):
    """Explicitly synchronize missing mods to data/mods on disk."""
    try:
        result = await sync_instance_mods_to_disk(instance_id)
        if result.get("downloaded"):
            await asyncio.to_thread(mark_mods_changed, instance_id)
        return {"message": "Mods synchronized successfully", **result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def core_list_files(base_path: str, path: str):
    target_path = get_safe_target_path(base_path, path)
    if not os.path.exists(target_path):
        raise HTTPException(status_code=404, detail="Path not found")
    if not os.path.isdir(target_path):
        raise HTTPException(status_code=400, detail="Not a folder")

    base = os.path.realpath(base_path)
    items = []
    for entry in os.scandir(target_path):
        # A link that leaves the folder (or whose target is gone) is shown as the link itself,
        # so its target's size and dates aren't given away (#221)
        follow = not entry.is_symlink() or os.path.realpath(entry.path).startswith(base + os.sep)
        try:
            st = entry.stat(follow_symlinks=follow)
        except OSError:
            follow = False
            st = entry.stat(follow_symlinks=False)
        items.append({
            "name": entry.name,
            "is_dir": entry.is_dir(follow_symlinks=follow),
            "size": st.st_size,
            "modified": st.st_mtime,
            "ext": os.path.splitext(entry.name)[1].lower() if entry.is_file(follow_symlinks=follow) else ""
        })

    # Sort folders first, then alphabetically
    items.sort(key=lambda x: (not x["is_dir"], x["name"].lower()))
    return {"path": path, "items": items}

def core_read_file(base_path: str, path: str):
    target_path = get_safe_target_path(base_path, path)
    if os.path.isdir(target_path):
        raise HTTPException(status_code=400, detail="Not a file")
    max_bytes = 1 * 1024 * 1024
    try:
        fh = safe_files.open_inside(base_path, target_path)
    except (FileNotFoundError, IsADirectoryError):
        raise HTTPException(status_code=400, detail="Not a file")
    except safe_files.UnsafePathError:
        raise HTTPException(status_code=403, detail="Access denied: Path traversal detected")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    with fh:
        if os.fstat(fh.fileno()).st_size > max_bytes:
            raise HTTPException(status_code=400, detail="File too large to view (Max 1MB)")
        raw = fh.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise HTTPException(status_code=400, detail="File too large to view (Max 1MB)")
        return {"content": raw.decode("utf-8", errors="replace")}

@app.get("/api/files")
def list_global_files(path: str = "."):
    """List files within the SERVERS_DIR."""
    base_path = os.path.abspath(SERVERS_DIR)
    os.makedirs(base_path, exist_ok=True)
    return core_list_files(base_path, path)

@app.get("/api/file/content")
def get_global_file_content(path: str):
    """Get text content of a file in SERVERS_DIR."""
    return core_read_file(os.path.abspath(SERVERS_DIR), path)

FILES_OUTSIDE_DATA = "Only admins can open files outside the server's data folder."

def files_in(instance_id: str, *paths: str) -> Tuple[str, List[str]]:
    """The folder that the user may work in, and these paths in the server's folder as paths in that one.
    Everyone but admins stays in data, away from the Compose file, the metadata and the backups (#64)."""
    base_path = get_instance_path(instance_id)
    if access.current_user().is_admin:
        return base_path, list(paths)
    inside = [access.in_data(path) for path in paths]
    if None in inside:
        raise HTTPException(status_code=403, detail=FILES_OUTSIDE_DATA)
    return os.path.join(base_path, access.DATA), inside

@app.get("/api/instances/{instance_id}/files")
def list_instance_files(instance_id: str, path: str = "."):
    """List files within an instance directory."""
    base_path = get_instance_path(instance_id)
    if not access.current_user().is_admin and os.path.normpath(path) == ".":
        # Only the way into data
        listed = core_list_files(base_path, ".")
        return {**listed, "path": path, "items": [item for item in listed["items"] if item["name"] == access.DATA]}
    folder, (inside,) = files_in(instance_id, path)
    return {**core_list_files(folder, inside), "path": path}

@app.get("/api/instances/{instance_id}/file/content")
def get_file_content(instance_id: str, path: str):
    """Get text content of a file."""
    folder, (inside,) = files_in(instance_id, path)
    return core_read_file(folder, inside)

class FileWriteRequest(BaseModel):
    path: str
    content: str

MAX_EDIT_BYTES = 1 * 1024 * 1024
# Compose reads these from the instance folder. Writing them could change the image or its
# mounts (#259), so they're changed through the Config tab instead.
COMPOSE_FILES = {"docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml", ".env"}

COMPOSE_FILE_ERROR = "The server's compose files can't be edited here. Use the Config tab to change its settings."


def check_file_destination(base_path: str, target: str, source: Optional[str] = None) -> None:
    """Protect the same instance-root entries through either file manager."""
    base = os.path.realpath(base_path)
    parts = os.path.relpath(target, base).split(os.sep)
    if base == os.path.realpath(SERVERS_DIR):
        # Placing a whole folder under SERVERS_DIR also places its immediate children
        # in an instance root, even if the folder is new.
        if len(parts) == 1 and source and os.path.islink(source):
            raise HTTPException(status_code=400, detail=COMPOSE_FILE_ERROR)
        if len(parts) == 1 and source and os.path.isdir(source):
            if any(name.lower() in COMPOSE_FILES for name in os.listdir(source)):
                raise HTTPException(status_code=400, detail=COMPOSE_FILE_ERROR)
        parts = parts[1:]
    if parts and parts[0].lower() in COMPOSE_FILES:
        raise HTTPException(status_code=400, detail=COMPOSE_FILE_ERROR)


def instance_is_running(instance_id: str) -> bool:
    client = get_docker_client()
    if not client:
        return False
    try:
        for project in instance_compose.project_names(instance_id):
            containers = client.containers.list(filters={"label": f"com.docker.compose.project={project}"})
            if any(c.status == "running" for c in containers):
                return True
    except Exception:
        pass
    return False

@app.put("/api/instances/{instance_id}/file/content")
def save_file_content(instance_id: str, req: FileWriteRequest):
    """Save an edited text file inside an instance (#89)."""
    base_path = os.path.realpath(get_instance_path(instance_id))
    folder, (inside,) = files_in(instance_id, req.path)
    target = get_safe_target_path(folder, inside)
    if not os.path.isfile(target):
        raise HTTPException(status_code=404, detail="That file doesn't exist anymore.")
    check_file_destination(base_path, target)
    if len(req.content.encode("utf-8")) > MAX_EDIT_BYTES:
        raise HTTPException(status_code=413, detail="File too large to save (Max 1MB)")

    safe_files.write_text(target, req.content, root=os.path.realpath(folder))

    updates = {}
    env = read_compose_env(base_path)
    if target == os.path.join(base_path, "data", server_properties.file_name(env.get("TYPE"))):
        updates = server_properties.env_updates(req.content, env, env.get("TYPE"))
        if updates:
            set_compose_env(base_path, updates)
    return {"message": "Saved", "restart_required": instance_is_running(instance_id),
            "synced_env": sorted(updates), "environment": updates}

@app.get("/api/server-properties/fields")
def server_property_fields(server_type: str = ""):
    """The settings the create and import forms offer for a type of server."""
    return {"fields": server_properties.fields(server_type)}

@app.get("/api/instances/{instance_id}/server-properties")
def instance_server_properties(instance_id: str):
    """The Server Settings tab's fields, with the values the server's settings file has now."""
    path = get_instance_path(instance_id)
    server_type = read_compose_env(path).get("TYPE")
    current = {}
    try:
        with safe_files.open_text(os.path.join(path, "data", server_properties.file_name(server_type))) as f:
            current = server_properties.current_values(f.read(), server_type)
    except OSError:
        pass
    return {"bedrock": bedrock.is_bedrock(server_type), "fields": server_properties.fields(server_type), "current": current}

class FileCreateRequest(BaseModel):
    path: str = "."
    name: str
    is_dir: bool = False

class FileRenameRequest(BaseModel):
    path: str
    new_name: str

class FileMoveCopyRequest(BaseModel):
    source_paths: List[str]
    destination_dir: str = "."
    collision_strategy: Literal["fail", "overwrite", "rename_new"] = "fail"

class FileDeleteRequest(BaseModel):
    paths: List[str]

def get_safe_target_path(base_path: str, rel_path: str) -> str:
    """base_path/rel_path with every symlink resolved, or a 403 if that lands outside base_path.
    A server can plant links in its own folder, so anything that reads or writes uses this (#221)."""
    base = os.path.realpath(base_path)
    clean_rel = rel_path.lstrip("/\\")
    target = os.path.realpath(os.path.join(base, clean_rel))
    if target == base:
        return base
    if not target.startswith(base + os.sep):
        raise HTTPException(status_code=403, detail="Access denied: Path traversal detected")
    return target

def child_path(folder: str, name: str) -> str:
    """folder/name for a single name, without following a link at name. A 403 if it isn't
    directly inside folder (also what CodeQL recognizes as a path-injection sanitizer)."""
    parent = os.path.realpath(folder)
    path = os.path.normpath(os.path.join(parent, name))
    if not path.startswith(parent + os.sep) or os.path.dirname(path) != parent:
        raise HTTPException(status_code=403, detail="Access denied: Path traversal detected")
    return path

def get_safe_entry_path(base_path: str, rel_path: str) -> str:
    """base_path/rel_path without following a link at the end, so delete, rename and move act on
    the link itself. Its folder still has to resolve inside base_path."""
    parent_rel, name = os.path.split(rel_path.replace("\\", "/").strip("/"))
    if name in ("", ".", ".."):
        return get_safe_target_path(base_path, rel_path)
    return child_path(get_safe_target_path(base_path, parent_rel or "."), name)

def safe_file_name(name: Optional[str]) -> str:
    """The last part of an uploaded file's name, or a 400 if nothing usable is left."""
    name = os.path.basename((name or "").replace("\\", "/"))
    if name in ("", ".", "..") or "\0" in name:
        raise HTTPException(status_code=400, detail="Invalid file name")
    return name

def open_for_write(path: str):
    """Open path to write bytes, refusing a symlink there (one a server planted after the path was checked)."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    return os.fdopen(os.open(path, flags, 0o644), "wb")

def remove_entry(path: str) -> None:
    """Delete a file, folder or link. A link is removed itself, never what it points to."""
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    else:
        os.remove(path)

def zip_folder(zipf: zipfile.ZipFile, base_path: str, folder: str, arc_root: str) -> None:
    """Add folder's files to zipf, skipping links that point outside base_path (#221)."""
    safe_files.zip_tree(zipf, base_path, folder, arc_root)

def get_unique_name(target_dir: str, name: str) -> str:
    base_name, ext = os.path.splitext(name)
    counter = 1
    new_name = name
    while os.path.lexists(child_path(target_dir, new_name)):
        if ext:
            new_name = f"{base_name} ({counter}){ext}"
        else:
            new_name = f"{base_name} ({counter})"
        counter += 1
    return new_name

def cleanup_temp_file(path: str):
    try:
        if os.path.exists(path):
            os.remove(path)
    except Exception:
        pass

def core_create_file_or_dir(base_path: str, req: FileCreateRequest):
    target_dir = get_safe_target_path(base_path, req.path)
    target = get_safe_target_path(target_dir, req.name)
    check_file_destination(base_path, target)
    try:
        if req.is_dir:
            safe_files.create_dir(base_path, target)
        else:
            safe_files.create_file(base_path, target)
    except FileExistsError:
        raise HTTPException(status_code=409, detail="An item with that name already exists")
    except safe_files.UnsafePathError:
        raise HTTPException(status_code=403, detail="Access denied: Path traversal detected")
    return {"success": True, "name": req.name, "is_dir": req.is_dir}

def core_rename_file_or_dir(base_path: str, req: FileRenameRequest):
    src = get_safe_entry_path(base_path, req.path)
    if src == os.path.realpath(base_path):
        raise HTTPException(status_code=400, detail="Can't rename this folder")
    if not os.path.lexists(src):
        raise HTTPException(status_code=404, detail="Item not found")
    parent_rel = os.path.relpath(os.path.dirname(src), os.path.realpath(base_path))
    dst = get_safe_target_path(base_path, os.path.join(parent_rel, req.new_name))
    check_file_destination(base_path, dst, src)
    if os.path.lexists(dst):
        raise HTTPException(status_code=409, detail="An item with that name already exists")
    os.rename(src, dst)
    return {"success": True, "name": req.new_name}

def core_move_files(base_path: str, req: FileMoveCopyRequest):
    dst_dir = get_safe_target_path(base_path, req.destination_dir)
    if not os.path.isdir(dst_dir):
        raise HTTPException(status_code=400, detail="Destination must be a directory")
    
    for p in req.source_paths:
        src = get_safe_entry_path(base_path, p)
        check_file_destination(base_path, child_path(dst_dir, os.path.basename(src)), src)

    if req.collision_strategy == "fail":
        conflicts = [
            os.path.basename(p.rstrip("/\\"))
            for p in req.source_paths
            if os.path.exists(get_safe_target_path(dst_dir, os.path.basename(p.rstrip("/\\"))))
        ]
        if conflicts:
            raise HTTPException(status_code=409, detail=f"Conflicts detected: {', '.join(conflicts)}")

    moved = []
    for p in req.source_paths:
        src = get_safe_entry_path(base_path, p)
        if src == os.path.realpath(base_path) or not os.path.lexists(src):
            continue
        if os.path.isdir(src) and (dst_dir == src or dst_dir.startswith(src + os.sep)):
            continue
        name = os.path.basename(src)
        final_name = name
        target = child_path(dst_dir, final_name)
        if os.path.lexists(target):
            if req.collision_strategy == "rename_new":
                final_name = get_unique_name(dst_dir, name)
                target = child_path(dst_dir, final_name)
            elif req.collision_strategy == "overwrite":
                remove_entry(target)
        shutil.move(src, target)
        moved.append(final_name)
    return {"success": True, "moved": moved}

def _is_same_or_ancestor(target: str, src: str, stop_at: str) -> bool:
    """Whether target is src itself or an ancestor directory of src (including on case-insensitive filesystems)."""
    if target == src or src.startswith(target + os.sep):
        return True
    if not os.path.lexists(target):
        return False
    try:
        target_st = os.lstat(target)
    except OSError:
        return False
    cur = src
    root = os.path.realpath(stop_at)
    while True:
        try:
            if os.path.samestat(target_st, os.lstat(cur)):
                return True
        except OSError:
            pass
        if cur == root or os.path.dirname(cur) == cur:
            break
        cur = os.path.dirname(cur)
    return False

def core_copy_files(base_path: str, req: FileMoveCopyRequest):
    dst_dir = get_safe_target_path(base_path, req.destination_dir)
    if not os.path.isdir(dst_dir):
        raise HTTPException(status_code=400, detail="Destination must be a directory")

    for p in req.source_paths:
        src = get_safe_target_path(base_path, p)
        check_file_destination(base_path, child_path(dst_dir, os.path.basename(src)), src)

    if req.collision_strategy == "fail":
        conflicts = [
            os.path.basename(p.rstrip("/\\"))
            for p in req.source_paths
            if os.path.exists(get_safe_target_path(dst_dir, os.path.basename(p.rstrip("/\\"))))
        ]
        if conflicts:
            raise HTTPException(status_code=409, detail=f"Conflicts detected: {', '.join(conflicts)}")

    copied = []
    for p in req.source_paths:
        src = get_safe_target_path(base_path, p)
        if not os.path.exists(src):
            continue
        if os.path.isdir(src) and (dst_dir == src or dst_dir.startswith(src + os.sep)):
            continue
        name = os.path.basename(src)
        final_name = name
        target = child_path(dst_dir, final_name)
        if _is_same_or_ancestor(target, src, base_path):
            if req.collision_strategy == "rename_new":
                final_name = get_unique_name(dst_dir, name)
                target = child_path(dst_dir, final_name)
            else:
                continue
        elif os.path.lexists(target):
            if req.collision_strategy == "rename_new":
                final_name = get_unique_name(dst_dir, name)
                target = child_path(dst_dir, final_name)
            elif req.collision_strategy == "overwrite":
                remove_entry(target)
        if os.path.isdir(src):
            # Links are copied as links, so a link out of the folder can't be turned into a copy of what it points to
            safe_files.copy_tree(src, target)
        else:
            try:
                safe_files.copy_file(base_path, src, target)
            except safe_files.UnsafePathError:
                raise HTTPException(status_code=403, detail="Access denied: Path traversal detected")
        copied.append(final_name)
    return {"success": True, "copied": copied}

def core_delete_files(base_path: str, req: FileDeleteRequest):
    deleted = []
    for p in req.paths:
        target = get_safe_entry_path(base_path, p)
        if target == os.path.realpath(base_path):
            raise HTTPException(status_code=400, detail="Can't delete this folder")
        if os.path.lexists(target):
            remove_entry(target)
            deleted.append(p)
    return {"success": True, "deleted": deleted}

def core_upload_files(base_path: str, files: List[UploadFile], path: str = ".", collision_strategy: str = "overwrite"):
    dst_dir = get_safe_target_path(base_path, path)
    for f in files:
        filename = safe_file_name(f.filename or "uploaded_file")
        check_file_destination(base_path, get_safe_target_path(dst_dir, filename))
    uploaded = []
    for f in files:
        filename = safe_file_name(f.filename or "uploaded_file")
        if collision_strategy == "rename_new" and os.path.lexists(child_path(dst_dir, filename)):
            filename = get_unique_name(dst_dir, filename)
        target = get_safe_target_path(dst_dir, filename)
        if target == dst_dir or os.path.isdir(target):
            raise HTTPException(status_code=400, detail=f"{filename} is a folder")
        try:
            safe_files.write_stream(base_path, target, f.file)
        except IsADirectoryError:
            raise HTTPException(status_code=400, detail=f"{filename} is a folder")
        except safe_files.UnsafePathError:
            raise HTTPException(status_code=403, detail="Access denied: Path traversal detected")
        uploaded.append(filename)
    return {"success": True, "uploaded": uploaded}

def _download_disposition(filename: str) -> str:
    ascii_name = "".join(
        ch if 32 <= ord(ch) < 127 and ch not in ('"', "\\") else "_"
        for ch in filename
    ).strip() or "download"
    quoted = urllib.parse.quote(filename, safe="")
    return f"attachment; filename=\"{ascii_name}\"; filename*=utf-8''{quoted}"

def _stream_open_file(fh: BinaryIO) -> Iterator[bytes]:
    try:
        while chunk := fh.read(65536):
            yield chunk
    finally:
        fh.close()

def core_download_files(base_path: str, background_tasks: BackgroundTasks, path: str = ".", paths: Optional[List[str]] = None):
    if paths:
        # An empty path would be the whole folder
        paths = [p for p in paths if p.strip()]
        if not paths:
            raise HTTPException(status_code=400, detail="No paths specified")
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".zip")
        tmp.close()
        with zipfile.ZipFile(tmp.name, 'w', zipfile.ZIP_DEFLATED) as zipf:
            for p in paths:
                item_target = get_safe_target_path(base_path, p)
                if not os.path.exists(item_target):
                    continue
                if os.path.isfile(item_target):
                    safe_files.zip_file(zipf, base_path, item_target, os.path.basename(item_target))
                elif os.path.isdir(item_target):
                    zip_folder(zipf, base_path, item_target, os.path.dirname(item_target))
        background_tasks.add_task(cleanup_temp_file, tmp.name)
        return FileResponse(tmp.name, media_type="application/zip", filename="archive.zip")

    target = get_safe_target_path(base_path, path)
    if not os.path.exists(target):
        raise HTTPException(status_code=404, detail="File or folder not found")

    if not os.path.isdir(target):
        try:
            fh = safe_files.open_inside(base_path, target)
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="File or folder not found")
        except safe_files.UnsafePathError:
            raise HTTPException(status_code=403, detail="Access denied: Path traversal detected")
        try:
            filename = os.path.basename(target)
            size = os.fstat(fh.fileno()).st_size
            media_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
            headers = {
                "Content-Disposition": _download_disposition(filename),
                "Content-Length": str(size),
            }
        except BaseException:
            fh.close()
            raise
        return StreamingResponse(
            _stream_open_file(fh),
            media_type=media_type,
            headers=headers,
        )

    # Directory download as zip
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".zip")
    tmp.close()
    folder_name = os.path.basename(target.rstrip("/\\")) or "folder"
    with zipfile.ZipFile(tmp.name, 'w', zipfile.ZIP_DEFLATED) as zipf:
        zip_folder(zipf, base_path, target, target)
    background_tasks.add_task(cleanup_temp_file, tmp.name)
    return FileResponse(tmp.name, media_type="application/zip", filename=f"{folder_name}.zip")

# Instance file operations
@app.post("/api/instances/{instance_id}/files/create")
def instance_create_file(instance_id: str, req: FileCreateRequest):
    folder, (path,) = files_in(instance_id, req.path)
    return core_create_file_or_dir(folder, req.model_copy(update={"path": path}))

@app.post("/api/instances/{instance_id}/files/rename")
def instance_rename_file(instance_id: str, req: FileRenameRequest):
    folder, (path,) = files_in(instance_id, req.path)
    return core_rename_file_or_dir(folder, req.model_copy(update={"path": path}))

@app.post("/api/instances/{instance_id}/files/move")
def instance_move_files(instance_id: str, req: FileMoveCopyRequest):
    folder, (destination, *sources) = files_in(instance_id, req.destination_dir, *req.source_paths)
    return core_move_files(folder, req.model_copy(update={"destination_dir": destination, "source_paths": sources}))

@app.post("/api/instances/{instance_id}/files/copy")
def instance_copy_files(instance_id: str, req: FileMoveCopyRequest):
    folder, (destination, *sources) = files_in(instance_id, req.destination_dir, *req.source_paths)
    return core_copy_files(folder, req.model_copy(update={"destination_dir": destination, "source_paths": sources}))

@app.post("/api/instances/{instance_id}/files/delete")
def instance_delete_files(instance_id: str, req: FileDeleteRequest):
    folder, paths = files_in(instance_id, *req.paths)
    deleted = core_delete_files(folder, FileDeleteRequest(paths=paths))["deleted"]
    return {"success": True, "deleted": [path for path, inside in zip(req.paths, paths) if inside in deleted]}

@app.post("/api/instances/{instance_id}/files/upload")
def instance_upload_files(
    instance_id: str,
    files: List[UploadFile] = File(...),
    path: str = Form("."),
    collision_strategy: str = Form("overwrite")
):
    folder, (path,) = files_in(instance_id, path)
    return core_upload_files(folder, files, path, collision_strategy)

@app.get("/api/instances/{instance_id}/files/download")
def instance_download_files(
    instance_id: str,
    background_tasks: BackgroundTasks,
    path: str = ".",
    paths: Annotated[Optional[List[str]], Query()] = None
):
    if paths:
        folder, paths = files_in(instance_id, *(p for p in paths if p.strip()))
        # Or, with none left, it would be the whole folder
        return core_download_files(folder, background_tasks, ".", paths or [""])
    folder, (path,) = files_in(instance_id, path)
    return core_download_files(folder, background_tasks, path)

# Global file operations
@app.post("/api/files/create")
def global_create_file(req: FileCreateRequest):
    base_path = os.path.abspath(SERVERS_DIR)
    return core_create_file_or_dir(base_path, req)

@app.post("/api/files/rename")
def global_rename_file(req: FileRenameRequest):
    base_path = os.path.abspath(SERVERS_DIR)
    return core_rename_file_or_dir(base_path, req)

@app.post("/api/files/move")
def global_move_files(req: FileMoveCopyRequest):
    base_path = os.path.abspath(SERVERS_DIR)
    return core_move_files(base_path, req)

@app.post("/api/files/copy")
def global_copy_files(req: FileMoveCopyRequest):
    base_path = os.path.abspath(SERVERS_DIR)
    return core_copy_files(base_path, req)

@app.post("/api/files/delete")
def global_delete_files(req: FileDeleteRequest):
    base_path = os.path.abspath(SERVERS_DIR)
    return core_delete_files(base_path, req)

@app.post("/api/files/upload")
def global_upload_files(
    files: List[UploadFile] = File(...),
    path: str = Form("."),
    collision_strategy: str = Form("overwrite")
):
    base_path = os.path.abspath(SERVERS_DIR)
    return core_upload_files(base_path, files, path, collision_strategy)

@app.get("/api/files/download")
def global_download_files(
    background_tasks: BackgroundTasks,
    path: str = ".",
    paths: Annotated[Optional[List[str]], Query()] = None
):
    base_path = os.path.abspath(SERVERS_DIR)
    return core_download_files(base_path, background_tasks, path, paths)

@app.get("/api/system/info", response_model=SystemInfo)
def get_system_info():
    return {
        "version": get_current_version(),
        "is_docker": os.path.exists("/.dockerenv")
    }

async def get_latest_release():
    """Fetches the latest release info from GitHub API."""
    curr_v = get_current_version()
    try:
        async with httpx.AsyncClient(follow_redirects=True) as client:
            headers = {"Accept": "application/vnd.github.v3+json"}
            res = await client.get(f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest", headers=headers, timeout=10)
            
            if res.status_code == 200:
                data = res.json()
                latest_v = data.get("tag_name", "Unknown")
                return {
                    "current_version": curr_v,
                    "latest_version": latest_v,
                    "has_update": self_update.is_newer_release(latest_v, curr_v),
                    "release_notes": data.get("body", "No release notes available."),
                    "published_at": data.get("published_at"),
                    "can_self_update": self_update_compose_file() is not None or self_update.can_install(data, GITHUB_REPO),
                    "failed_version": self_update.failed_version(SERVERS_DIR),
                    "bundle": self_update.find_bundle(data, GITHUB_REPO),
                }
            elif res.status_code == 404:
                return {
                    "current_version": curr_v,
                    "latest_version": curr_v,
                    "has_update": False,
                    "release_notes": "You are running the latest version of Isopod.",
                    "published_at": None
                }
            return None
    except Exception as e:
        print(f"Error fetching release: {e}")
        return None

async def update_check_loop():
    """Background task to check for updates every 12 hours."""
    global cached_update_info
    while True:
        info = await get_latest_release()
        if info:
            cached_update_info = info
        # Sleep for 12 hours
        await asyncio.sleep(12 * 3600)

async def isopod_runs_loop():
    while True:
        await asyncio.sleep(60)
        await asyncio.to_thread(isopod_runs.alive)

async def uptime_loop():
    while True:
        try:
            await asyncio.to_thread(record_running_servers)
        except Exception as e:
            print(f"Couldn't count how long the servers have run: {e}")
        await asyncio.sleep(uptime.INTERVAL)

@app.on_event("shutdown")
def shutdown_event():
    isopod_runs.stopping()

@app.on_event("startup")
async def startup_event():
    global _main_loop
    _main_loop = asyncio.get_running_loop()
    diagnostics.keep_own_log()
    isopod_runs.start()
    asyncio.create_task(isopod_runs_loop())
    # Before a new duplicate can be started
    try:
        await asyncio.to_thread(remove_unfinished_copies)
    except OSError as exc:
        print(f"Warning: could not remove unfinished duplicates: {exc}")
    # Before anything can be done with a server that waits for its backups
    try:
        await asyncio.to_thread(trash.settle, SERVERS_DIR, removing=False)
    except OSError as exc:
        print(f"Warning: could not check the deleted servers: {exc}")
    banner.print_banner(ISOPOD_VERSION)
    # Until the admin exists, put the one-time setup code in the container log (#228)
    auth_store.announce_setup_code()
    try:
        tour_store.mark_existing_install(os.path.exists(auth_store.path))
    except Exception as exc:
        print(f"Warning: could not initialize dashboard tour state: {exc}")
    self_update.mark_started(SERVERS_DIR, ISOPOD_VERSION)
    # Start the periodic update check in the background
    asyncio.create_task(update_check_loop())
    asyncio.create_task(backup_schedule_loop())
    asyncio.create_task(scheduler.loop())
    asyncio.create_task(modpack_update_loop())
    asyncio.create_task(uptime_loop())
    asyncio.create_task(hostname_proxy_loop())
    threading.Thread(target=crash_watchdog.run, args=(get_docker_client,), daemon=True, name="crash-watchdog").start()

@app.get("/api/system/check-updates", response_model=UpdateInfo)
async def check_updates(force: bool = False):
    """
    Returns update information. Uses cached data unless 'force' is True 
    or no cache exists yet.
    """
    global cached_update_info
    if force or not cached_update_info:
        info = await get_latest_release()
        if info:
            cached_update_info = info
            return info
        else:
            curr_v = get_current_version()
            return {
                "current_version": curr_v,
                "latest_version": curr_v,
                "has_update": False,
                "release_notes": "Could not connect to update service."
            }
    
    return cached_update_info

async def update_in_place():
    """Install the latest release's bundle, then restart into it."""
    global cached_update_info

    info = await get_latest_release()
    bundle = info.get("bundle") if info else None
    if not info or not info.get("has_update"):
        raise HTTPException(status_code=409, detail="There's no update to install.")
    if not bundle or self_update.image_rev() is None:
        raise HTTPException(status_code=409, detail="This install can't update itself. Run the update commands on the machine hosting Isopod.")
    try:
        await asyncio.to_thread(self_update.install, bundle, SERVERS_DIR)
    except self_update.UpdateError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        print(f"Self-update failed: {e}")
        raise HTTPException(status_code=500, detail="The update couldn't be installed. Isopod wasn't changed.")

    cached_update_info = None

    async def restart():
        await asyncio.sleep(1)
        isopod_runs.stopping()
        if not instance_compose.uses_host_docker():
            await asyncio.to_thread(self_update.stop_docker_daemon)
        os._exit(0)

    asyncio.create_task(restart())
    return {
        "status": "initiated",
        "message": f"Installed {bundle['tag']}. Isopod is restarting.",
        "version": bundle["tag"],
    }

@app.post("/api/system/update")
async def perform_update():
    """
    Attempts to update the launcher by pulling the latest code/images 
    and rebuilding/restarting the container via the mounted Docker socket.
    """
    global cached_update_info

    compose_file = self_update_compose_file()
    if compose_file is None:
        return await update_in_place()

    cached_update_info = None  # Immediately clear cached update info

    async def trigger_restart():
        await asyncio.sleep(2)

        has_build = False
        try:
            with open(compose_file, "r", encoding="utf-8") as cf:
                content = cf.read()
                if "build:" in content or "build :" in content:
                    has_build = True
        except Exception:
            pass

        try:
            if os.path.exists(".git"):
                print("Git repository detected. Pulling latest code...")
                try:
                    await asyncio.to_thread(subprocess.run, ["git", "pull"], check=False, timeout=30)
                except Exception as ge:
                    print(f"Git pull warning: {ge}")

            if has_build:
                cmd = ["docker", "compose", "-f", compose_file, "up", "-d", "--build"]
            else:
                cmd = ["docker", "compose", "-f", compose_file, "up", "-d", "--pull", "always"]

            print(f"Executing update sequence: {' '.join(cmd)}")
            subprocess.Popen(cmd, start_new_session=True)
        except Exception as e:
            print(f"Self-update trigger failed: {e}")

    asyncio.create_task(trigger_restart())
    
    return {
        "status": "initiated",
        "message": "Update sequence initiated. The container will rebuild and restart."
    }

def _server_diagnostics(instance_id: str, docker_running: bool) -> dict:
    """What Docker and Isopod know about one server's last run."""
    path = get_instance_path(instance_id)
    meta = get_instance_meta(path)
    facts = {"id": instance_id, "name": server_name(path, meta), "state": None, "exit_code": None, "oom_killed": False,
             "restarts": None, "started": None, "finished": None, "last_active": None,
             "reason": "Isopod can't tell while Docker isn't running."}
    if not docker_running:
        return facts
    containers = instance_containers(instance_id)
    container = max(containers, key=lambda c: (c.attrs.get("State") or {}).get("StartedAt") or "", default=None)
    state = (container.attrs.get("State") or {}) if container else None
    is_running = any(c.status == "running" for c in containers)
    crash = current_crash_state(path, containers, is_running, dismissed=True)
    finished = 0 if state is None or is_running else _docker_time(state.get("FinishedAt"))
    ran = None if is_running else last_active(path, containers)
    if state:
        facts |= {
            "state": state.get("Status"),
            "exit_code": None if is_running or not finished else state.get("ExitCode"),
            "oom_killed": bool((crash or {}).get("oom_killed") or state.get("OOMKilled")),
            "restarts": container.attrs.get("RestartCount"),
            "started": _docker_time(state.get("StartedAt")) or None,
            "finished": finished or None,
        }
    return facts | {
        "last_active": ran,
        "reason": diagnostics.explain(state, crash, bool(ran), meta.get("manual_stop_at") or 0, finished),
    }

def diagnostics_report() -> dict:
    docker_state = diagnostics.docker_facts(get_docker_client())
    info = docker_state.pop("info")
    servers = []
    for instance in list_instances():
        try:
            servers.append(_server_diagnostics(instance.id, docker_state["running"]))
        except HTTPException as e:
            servers.append({"id": instance.id, "name": instance.name, "reason": e.detail})
    disk = None
    with contextlib.suppress(OSError):
        usage = shutil.disk_usage(SERVERS_DIR)
        disk = {"free": usage.free, "total": usage.total}
    return {
        "created": time.time(),
        "isopod": {"version": ISOPOD_VERSION, "started": isopod_runs.started, "uptime": time.time() - isopod_runs.started,
                   "restarts": isopod_runs.restarts},
        "docker": {**docker_state, "inside_isopod": diagnostics.runs_own_docker()},
        "host": {**diagnostics.host_facts(info), "disk": disk},
        "servers": sorted(servers, key=lambda s: s["name"].lower()),
    }

@app.get("/api/system/diagnostics")
def get_diagnostics():
    """How Isopod, Docker and each server are doing, and why a server isn't running."""
    return diagnostics_report()

def _server_secrets(path: str) -> List[str]:
    """The passwords and keys in a server's settings, to keep them out of the download."""
    found = []
    try:
        with open(os.path.join(path, "docker-compose.yml"), "r", encoding="utf-8") as f:
            services = (instance_compose.read_yaml(f) or {}).get("services") or {}
        for service in services.values():
            env = service.get("environment") or {}
            if isinstance(env, list):
                env = dict(item.split("=", 1) for item in env if "=" in item)
            found += diagnostics.secret_values(env)
    except (OSError, ValueError, AttributeError, yaml.YAMLError) as e:
        print(f"Couldn't read the settings of {os.path.basename(path)} for the diagnostics: {type(e).__name__}")
    data = os.path.join(path, "data")
    with contextlib.suppress(OSError):
        with safe_files.open_text(os.path.join(data, "server.properties"), data) as f:
            found += diagnostics.secrets_in_properties(f.read(diagnostics.TAIL_BYTES))
    return found

def _server_output(instance_id: str, path: str) -> str:
    """The end of what a server printed, from its container if it still has one."""
    output = ""
    with contextlib.suppress(HTTPException, docker.errors.DockerException, OSError):
        for container in instance_containers(instance_id):
            log = container.logs(tail=diagnostics.TAIL_LINES, timestamps=True)
            output += log[-diagnostics.TAIL_BYTES:].decode("utf-8", errors="replace")
    return output or diagnostics.server_log(path)

@app.get("/api/system/diagnostics/download")
def download_diagnostics():
    """Everything a bug report needs, in a zip without passwords or keys."""
    report = diagnostics_report()
    paths = {server["id"]: get_instance_path(server["id"]) for server in report["servers"]}
    hidden = [cf_api_key(), *diagnostics.secret_values(dict(os.environ))]
    for path in paths.values():
        hidden += _server_secrets(path)

    def servers():
        for server_id, path in paths.items():
            crash_report = None
            with contextlib.suppress(OSError):
                crash_report = crashes.read_latest_report(path)
            yield server_id, _server_output(server_id, path), (crash_report or {}).get("text", "")

    # Not in a temporary file: a full disk is one of the things this is for
    bundle = io.BytesIO()
    diagnostics.write_bundle(bundle, report, servers(), hidden)
    name = time.strftime("isopod-diagnostics-%Y-%m-%d-%H%M%S.zip", time.gmtime())
    return Response(bundle.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})

# Mount the compiled frontend to be served statically


# Ensure '/app/frontend/dist' exists or gracefully ignore if not fully built locally
dist_path = os.path.join(os.path.dirname(__file__), "..", "frontend", "dist")
if os.path.exists(dist_path):
    app.mount("/", StaticFiles(directory=dist_path, html=True), name="frontend")
else:
    # Docker container path
    app.mount("/", StaticFiles(directory="/app/frontend/dist", html=True), name="frontend")

