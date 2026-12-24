"""One port for every Java server: players are sent to a server by the hostname they typed (#61).

A Java client says which address it connects to in its first packet. mc-router (from the maker of the server images)
reads that, and passes the connection on to the port that server has anyway. It runs in a container of its own next to
the servers, so players stay connected while the dashboard restarts, as they do with a server's own port.

What's wanted is in files: whether it's on in SETTINGS_FILE, and each server's hostname in its metadata. sync() makes the
container match. It runs after every change made here and every few seconds, which also covers servers that were deleted,
renamed, restored or got another port. See docs/adr/0005-hostname-proxy.md.
"""
import hashlib
import ipaddress
import json
import os
import re
import tempfile
import threading
import time
from typing import Callable, Dict, List, NamedTuple, Optional

import docker

from . import server_hardening, state_files

# Tested release. Bump it deliberately, after trying a join, a status request and a changed route.
IMAGE = "itzg/mc-router:1.58.8"
CONTAINER = "isopod-hostname-proxy"
LABEL = "isopod.hostname-proxy"
OWNER_LABEL = "isopod.servers-dir"
SETTINGS_FILE = ".isopod_hostname_proxy.json"
# A folder: a single file that's mounted stays the old one when a new one replaces it
ROUTES_FOLDER = ".isopod_hostname_proxy"
ROUTES_FILE = "routes.json"
DEFAULT_PORT = 25565
LISTEN_PORT = 25565
# Where the container finds the servers' own ports
HOST = "host.docker.internal"
# Connections a second. Each server in a player's list is one, and they refresh all at once.
RATE_LIMIT = 50
SYNC_SECONDS = 15
START_SECONDS = 1
# In a server's metadata
META_KEY = "hostname_proxy"
# For a copied or imported server: a hostname belongs to one server
NEW = {META_KEY: None}

_LABEL_RE = re.compile(r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?")


class Server(NamedTuple):
    id: str
    name: str
    # The host port of a Java server, or None if it has none
    port: Optional[int]
    # What its metadata says
    hostname: str
    on: bool
    default: bool


def clean_hostname(value) -> str:
    """A hostname as clients send it, or a ValueError that says what's wrong."""
    host = str(value or "").strip().lower().rstrip(".")
    if not host:
        return ""
    if "://" in host or "/" in host or re.search(r":\d*$", host):
        raise ValueError("Enter only the hostname, like smp.example.com, without a port or https://.")
    try:
        # What a client makes of letters like ü
        host = host if host.isascii() else host.encode("idna").decode()
    except UnicodeError:
        host = ""
    labels = host.split(".")
    try:
        ipaddress.ip_address(host)
        raise ValueError("Enter a hostname, like smp.example.com, not an IP address.")
    except ValueError as e:
        if "hostname" in str(e):
            raise
    if len(host) > 253 or not all(_LABEL_RE.fullmatch(part) for part in labels) or labels[-1].isdigit():
        raise ValueError("A hostname has letters, numbers and dashes, with dots in between, like smp.example.com.")
    return host


def read_meta(meta: dict) -> dict:
    saved = meta.get(META_KEY)
    saved = saved if isinstance(saved, dict) else {}
    try:
        # An edited file mustn't put anything else in the routes
        hostname = clean_hostname(saved.get("hostname"))
    except ValueError:
        hostname = ""
    return {"hostname": hostname, "on": saved.get("on") is True and bool(hostname), "default": saved.get("default") is True}


def taken_away(meta: dict, servers: List[Server]) -> Optional[dict]:
    """The change to the metadata of a server that comes back, if others got its hostname or its role meanwhile."""
    mine = read_meta(meta)
    changed = dict(mine)
    if any(s.hostname == mine["hostname"] for s in servers):
        changed.update(hostname="", on=False)
    if any(s.default for s in servers):
        changed["default"] = False
    return {META_KEY: changed} if changed != mine else None


def routed(servers: List[Server]) -> Dict[str, Server]:
    """The server for each hostname. Two only have the same one if a file was edited. Then it's the first by ID."""
    found: Dict[str, Server] = {}
    for server in sorted(servers, key=lambda s: s.id):
        if server.on and server.port:
            found.setdefault(server.hostname, server)
    return found


def default_server(servers: List[Server]) -> Optional[Server]:
    return next((s for s in sorted(servers, key=lambda s: s.id) if s.default and s.port), None)


def routes(servers: List[Server]) -> dict:
    """mc-router's routes file."""
    config: dict = {"mappings": {host: f"{HOST}:{server.port}" for host, server in sorted(routed(servers).items())}}
    if default := default_server(servers):
        config["default-server"] = f"{HOST}:{default.port}"
    return config


class HostnameProxy:
    def __init__(self, servers_dir: Callable[[], str], client: Callable[[], Optional[docker.DockerClient]],
                 servers: Callable[[], List[Server]]):
        self._servers_dir, self._client, self._servers = servers_dir, client, servers
        self._syncing = threading.Lock()
        # The container and routes that it has loaded
        self._loaded: Optional[tuple] = None
        # The hostname of each server that players can reach by it
        self._reachable: Dict[str, str] = {}
        self.running = False
        self.problem: Optional[str] = None

    @property
    def _settings_path(self) -> str:
        return os.path.join(self._servers_dir(), SETTINGS_FILE)

    def settings(self) -> dict:
        saved = state_files.read(self._settings_path) or {}
        port = saved.get("port")
        return {"enabled": saved.get("enabled") is True, "port": port if type(port) is int and 0 < port < 65536 else DEFAULT_PORT}

    def save(self, enabled: bool, port: int) -> None:
        if {"enabled": enabled, "port": port} != self.settings():
            self.running, self.problem = False, None
        state_files.update(self._settings_path, lambda _: {"enabled": enabled, "port": port})

    def reserved_port(self) -> Optional[int]:
        """The port no server can have, or None if it's off."""
        settings = self.settings()
        return settings["port"] if settings["enabled"] else None

    def status(self) -> str:
        if not self.settings()["enabled"]:
            return "problem" if self.problem else "off"
        return "problem" if self.problem else "running" if self.running else "starting"

    def address(self, server_id: str) -> Optional[str]:
        """What players enter to reach a server by its hostname, or None if that doesn't work now."""
        hostname, settings = self._reachable.get(server_id), self.settings()
        if not (hostname and settings["enabled"] and self.running):
            return None
        return hostname if settings["port"] == DEFAULT_PORT else f"{hostname}:{settings['port']}"

    def sync(self) -> None:
        """Make the container match the settings. Slow the first time, when Docker downloads the image."""
        with self._syncing:
            try:
                settings = self.settings()
                client = self._client()
                if client is None:
                    if settings["enabled"]:
                        raise ProxyError("Docker isn't running.")
                elif settings["enabled"]:
                    servers = self._with_real_ports(client, settings["port"])
                    self._run(client, settings["port"], routes(servers))
                    self._reachable = {server.id: hostname for hostname, server in routed(servers).items()}
                else:
                    self._remove(client)
                # Turned on, off or to another port meanwhile: the next round is about that
                if settings == self.settings():
                    self.running, self.problem = settings["enabled"], None
            # Anything, because the next round has to come. A server's files can have the oddest things in them.
            except Exception as e:
                before, self.running, self.problem = self.problem, False, _explain(e)
                if self.problem != before:
                    print(f"Hostname proxy: {e}")

    def _with_real_ports(self, client: docker.DockerClient, own_port: int) -> List[Server]:
        """The servers with the ports they can be reached on. A server without one gets no players."""
        running = running_ports(client, self._servers_dir())
        owners = {port: server_id for server_id, port in running.items()}
        servers = self._servers()
        if owners.get(own_port):
            self._remove(client)
            name = next((s.name for s in servers if s.id == owners[own_port]), "A server")
            raise ProxyError(f"{name} still runs on port {own_port}. Restart it, so it changes to its new port.")
        # One that's stopped can have been given a port that another one keeps until it restarts
        return [s._replace(port=port if port != own_port and owners.get(port, s.id) == s.id else None)
                for s in servers for port in (running.get(s.id, s.port),)]

    def _existing(self, client: docker.DockerClient):
        try:
            found = client.containers.get(CONTAINER)
        except docker.errors.NotFound:
            return None
        if found.labels.get(OWNER_LABEL) != self._servers_dir():
            raise ProxyError(f"Another container is already called {CONTAINER}.")
        return found

    def _remove(self, client: docker.DockerClient) -> None:
        # Not a problem while it's off
        try:
            found = self._existing(client)
        except ProxyError:
            return
        if found:
            found.remove(force=True)
        self._loaded = None

    def _run(self, client: docker.DockerClient, port: int, wanted: dict) -> None:
        folder = os.path.join(self._servers_dir(), ROUTES_FOLDER)
        text = json.dumps(wanted, indent=2)
        _write(folder, text)
        options = self._options(folder, port)
        fingerprint = hashlib.sha256(json.dumps(options, sort_keys=True).encode()).hexdigest()[:16]
        container = self._existing(client)
        if container and (container.labels.get(LABEL) != fingerprint or container.status != "running"):
            container.remove(force=True)
            container = None
        if container is None:
            try:
                client.images.get(IMAGE)
            except docker.errors.ImageNotFound:
                try:
                    client.images.pull(IMAGE)
                except docker.errors.DockerException as e:
                    raise ProxyError("Docker couldn't download the proxy. Check the internet connection.") from e
            container = client.containers.create(IMAGE, labels={LABEL: fingerprint, OWNER_LABEL: self._servers_dir()}, **options)
            try:
                container.start()
                # It stops at once if it doesn't like something
                time.sleep(START_SECONDS)
                container.reload()
                if container.status != "running":
                    raise ProxyError("The proxy stopped right after it started.")
            except (ProxyError, docker.errors.DockerException):
                container.remove(force=True)
                raise
        elif self._loaded != (container.id, text):
            # It reads the routes again. Players who are connected stay.
            container.kill(signal="SIGHUP")
        self._loaded = (container.id, text)

    @staticmethod
    def _options(folder: str, port: int) -> dict:
        return {
            "name": CONTAINER,
            "environment": {"PORT": str(LISTEN_PORT), "ROUTES_CONFIG": f"/routes/{ROUTES_FILE}", "CONNECTION_RATE_LIMIT": str(RATE_LIMIT)},
            "ports": {f"{LISTEN_PORT}/tcp": port},
            "volumes": {folder: {"bind": "/routes", "mode": "ro"}},
            "extra_hosts": {HOST: "host-gateway"},
            "restart_policy": {"Name": "unless-stopped"},
            "user": server_hardening.SERVER_USER,
            "cap_drop": ["ALL"],
            "security_opt": ["no-new-privileges:true"],
            "read_only": True,
            "mem_limit": "256m",
            "pids_limit": 256,
            "log_config": {"Type": server_hardening.log_limit()["driver"], "Config": server_hardening.log_limit()["options"]},
        }


def running_ports(client: docker.DockerClient, servers_dir: str) -> Dict[str, int]:
    """The game ports of the servers that run, by ID. One that was given another port has the old one until it restarts."""
    found = {}
    for container in client.api.containers(filters={"label": "com.docker.compose.service=mc"}):
        folder, server_id = os.path.split((container.get("Labels") or {}).get("com.docker.compose.project.working_dir") or "")
        port = next((p["PublicPort"] for p in container.get("Ports") or [] if p.get("PrivatePort") == LISTEN_PORT and p.get("PublicPort")), None)
        if port and folder == servers_dir:
            found[server_id] = port
    return found


class ProxyError(Exception):
    """The message is safe to show."""


def _explain(e: Exception) -> str:
    if isinstance(e, ProxyError):
        return str(e)
    if isinstance(e, docker.errors.DockerException) and re.search(r"port is already allocated|address already in use", str(e)):
        return "Another program already uses the port."
    return "Docker couldn't start the proxy. Isopod's log says why."


def _write(folder: str, text: str) -> None:
    """The routes file, replaced in one step. It belongs to the user that the proxy runs as."""
    path = os.path.join(folder, ROUTES_FILE)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    os.chown(folder, server_hardening.SERVER_UID, server_hardening.SERVER_GID)
    try:
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return
    except (OSError, UnicodeDecodeError):
        pass
    fd, temporary = tempfile.mkstemp(dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chown(temporary, server_hardening.SERVER_UID, server_hardening.SERVER_GID)
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise
