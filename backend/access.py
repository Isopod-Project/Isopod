"""What dashboard users may do (#64).

An admin may do everything. An operator has permissions on all servers or on chosen ones, and a viewer only
sees those servers. MEMBER_ROUTES lists everything that someone who isn't an admin can reach at all, and what
they need for it. An endpoint that isn't there is only for admins, so a new one has to be added on purpose.

Someone with "files" or "configure" can run their own code inside that server's container, by adding a mod.
They still mustn't get at other servers, Isopod itself or the host.
"""
import posixpath
import re
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Dict, FrozenSet, List, Mapping, Optional, Tuple

ROLES = ("admin", "operator", "viewer")
# In the order they're shown and saved
PERMISSIONS = ("control", "console", "files", "backups", "configure")
# The key for access to every server, also ones made later
ALL_SERVERS = "*"
MAX_SERVERS = 1000
# What get_instance_path in main.py leaves of an ID. With others, two IDs could be the same server.
SERVER_ID_RE = re.compile(r"[\w-]{1,255}")


@dataclass(frozen=True)
class User:
    id: str
    username: str
    role: str
    access: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    def permissions(self, server: str) -> Optional[FrozenSet[str]]:
        """What they may do with a server. None if they may not even see it."""
        if self.is_admin:
            return frozenset(PERMISSIONS)
        granted = self.access.get(server, self.access.get(ALL_SERVERS))
        if granted is None:
            return None
        return frozenset(granted) if self.role == "operator" else frozenset()

    def sees(self, server: str) -> bool:
        return self.permissions(server) is not None


# For requests that aren't from a user but may do everything, such as ones with an API token (those have scopes of their own)
ISOPOD = User("", "", "admin")

# Who the current request is from. Isopod's own background work isn't a request and has nobody.
_current: ContextVar[User] = ContextVar("isopod_user", default=ISOPOD)


def current_user() -> User:
    return _current.get()


def set_current_user(user: User) -> None:
    _current.set(user)


_SERVER = r"/api/instances/(?P<server>[^/]+)"
_ANY_SERVER: Dict[Tuple[str, ...], List[Tuple[str, str]]] = {
    # Everyone who's logged in, for themselves
    (): [
        ("POST", "/api/auth/password"),
        ("PUT", "/api/auth/language"),
        ("GET", "/api/auth/sessions"),
        ("POST", "/api/auth/sessions/end-others"),
        ("DELETE", "/api/auth/sessions/[^/]+"),
        # These leave out what the user can't see
        ("GET", "/api/instances"),
        ("GET", "/api/groups"),
        ("GET", "/api/resources"),
        ("GET", "/api/settings"),
        ("GET", "/api/system/info"),
        ("GET", "/api/meta/versions"),
    ],
    # Lookups for a server's settings and mods. They say nothing about which servers there are.
    ("configure",): [
        ("GET", "/api/meta/latest"),
        ("GET", "/api/meta/loaders/[^/]+"),
        ("GET", "/api/mods/(modrinth|curseforge)/[^/]+/versions"),
        ("GET", "/api/mods/search/(modrinth|curseforge)"),
        ("GET", "/api/mods/metadata"),
        ("POST", "/api/mods/check-compatibility"),
        ("GET", "/api/mods/dependencies"),
        ("GET", "/api/mods/conflicts"),
        # Only sums of all servers' memory
        ("GET", "/api/system/memory-check"),
    ],
    ("control", "console"): [
        ("POST", "/api/schedules/preview"),
    ],
}
_ONE_SERVER: Dict[Tuple[str, ...], List[Tuple[str, str]]] = {
    # Everyone who may see the server
    (): [
        ("GET", "/status"),
        ("GET", "/players"),
        ("GET", "/disk"),
        ("GET", "/icon"),
    ],
    ("control",): [
        ("POST", "/start"),
        ("POST", "/stop"),
        ("POST", "/restart"),
        ("POST", "/kill"),
    ],
    ("console",): [
        ("GET", "/console/stream"),
        ("POST", "/command"),
        ("GET", "/users"),
        ("PUT", "/users"),
        ("GET", "/users/sync"),
        ("POST", "/users/sync"),
        ("GET", "/whitelist"),
        ("GET", "/access-control/whitelist"),
        ("PUT", "/whitelist"),
        ("POST", "/whitelist"),
        ("DELETE", "/whitelist/[^/]+"),
        ("GET", "/access/check"),
        ("GET", "/bans"),
        ("POST", "/players/[^/]+/action"),
        ("GET", "/crash-report"),
        ("DELETE", "/crash"),
    ],
    # They start, stop and restart it and run commands
    ("control", "console"): [
        ("GET", "/schedules"),
        ("POST", "/schedules"),
        ("PUT", "/schedules/[^/]+"),
        ("DELETE", "/schedules/[^/]+"),
    ],
    ("files",): [
        ("GET", "/files"),
        ("GET", "/file/content"),
        ("PUT", "/file/content"),
        ("POST", "/files/(create|rename|move|copy|delete|upload)"),
        ("GET", "/files/download"),
    ],
    ("backups",): [
        ("GET", "/backups"),
        ("POST", "/backups"),
        ("PUT", "/backups/settings"),
        ("DELETE", "/backups/[^/]+"),
        ("POST", "/backups/[^/]+/restore"),
        ("DELETE", "/snapshots/pending"),
    ],
    # The archives have more than the world: a snapshot has the Compose file and server.properties, with their secrets
    ("backups", "files"): [
        ("GET", "/backups/[^/]+"),
    ],
    # The report's "undo the last change" restores a snapshot
    ("backups", "console"): [
        ("POST", "/crash-report/rollback"),
    ],
    # A world is as much as its files
    ("configure", "files"): [
        ("POST", "/worlds/export"),
        ("GET", "/worlds/export/[^/]+"),
    ],
    ("configure",): [
        ("GET", "/worlds"),
        ("POST", "/worlds/(reset|duplicate)"),
        ("GET", "/datapacks"),
        ("POST", "/datapacks/(upload|toggle|delete|install)"),
        ("GET", "/config"),
        ("PUT", "/config"),
        ("GET", "/memory"),
        ("POST", "/icon"),
        ("DELETE", "/icon"),
        ("GET", "/hostname"),
        ("PUT", "/hostname"),
        ("GET", "/notes"),
        ("PUT", "/notes"),
        ("GET", "/discord"),
        ("PUT", "/discord"),
        ("POST", "/discord/test"),
        ("GET", "/server-properties"),
        ("GET", "/modpack-source"),
        ("GET", "/modpack/status"),
        ("POST", "/modpack/update"),
        ("GET", "/mods"),
        ("DELETE", "/mods"),
        ("POST", "/mods/(toggle|delete|upload|sync)"),
        ("DELETE", "/mods/changed"),
        ("GET", "/mods/updates"),
        ("POST", "/mods/updates/(check|apply)"),
        ("GET", "/plugins"),
        ("POST", "/plugins/(install|toggle|delete|upload)"),
        ("GET", "/addons"),
        ("POST", "/addons/(upload|toggle|delete)"),
    ],
}
MEMBER_ROUTES: List[Tuple[str, "re.Pattern[str]", Tuple[str, ...]]] = [
    (method, re.compile(prefix + path), needed)
    for prefix, routes in (("", _ANY_SERVER), (_SERVER, _ONE_SERVER))
    for needed, entries in routes.items() for method, path in entries
]


def allowed(user: User, method: str, path: str) -> bool:
    """Whether the user may make this request. The path is the decoded one that the endpoint gets."""
    if user.is_admin:
        return True
    for route_method, pattern, needed in MEMBER_ROUTES:
        match = pattern.fullmatch(path) if route_method == method else None
        if match is None:
            continue
        server = match.groupdict().get("server")
        if server is not None:
            granted = user.permissions(server)
            return granted is not None and granted.issuperset(needed)
        return not needed or any((user.permissions(s) or frozenset()).issuperset(needed) for s in user.access)
    return False


def clean_access(value, *, strict: bool) -> Optional[Dict[str, List[str]]]:
    """Access as it's saved, without anything unknown. With `strict` None if there is something unknown."""
    if not isinstance(value, dict) or len(value) > MAX_SERVERS:
        return None if strict else {}
    clean = {}
    for server, granted in value.items():
        known = isinstance(server, str) and (server == ALL_SERVERS or SERVER_ID_RE.fullmatch(server)) and isinstance(granted, (list, tuple))
        if strict and not (known and all(p in PERMISSIONS for p in granted)):
            return None
        if known:
            clean[server] = [p for p in PERMISSIONS if p in granted]
    if strict and ALL_SERVERS in clean and len(clean) > 1:
        return None
    return clean


# The only part of a server's folder that someone who isn't an admin gets at. Next to it are Isopod's own files:
# the Compose file, the metadata and the backups.
DATA = "data"


def in_data(path: str) -> Optional[str]:
    """A path in a server's folder as one in its data folder, or None if it's somewhere else."""
    clean = posixpath.normpath(path.replace("\\", "/").lstrip("/") or ".")
    if clean == DATA:
        return "."
    return clean.removeprefix(DATA + "/") if clean.startswith(DATA + "/") else None
