"""Looks for newer versions of a server's installed mods (#49).

Modrinth is asked by the hashes of the files, so it also knows the ones a user added themselves. For
CurseForge, only mods Isopod installed are known. A check gives a plan: what would be replaced by which
file, and what that needs. The plan stays here, and what gets installed is what the user was shown.
"""
import json
import re
import secrets
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Dict, Iterable, List, Optional, Set, Tuple

import httpx

from . import rollback
from .published_files import MismatchError, PublishedFile

API = "https://api.modrinth.com/v2"
# Most stable first
VERSION_TYPES = ("release", "beta", "alpha")
MAX_CHANGELOG = 20_000
# The most mods one update can bring along, so a broken dependency chain can't run forever
MAX_NEW_MODS = 20
IDS_PER_REQUEST = 100

NOT_ON_MODRINTH = "Modrinth doesn't have this file, so Isopod can't tell what it is."
IN_PACK = "It's part of the modpack, which decides its version."
MORE_FILES = "Another file of it is installed too. Remove one of them first."
MANY_FILES = "Its new version has several files, and Isopod can't tell which one you need."


class CheckError(Exception):
    """Its message can be shown as it is."""


@dataclass
class Server:
    mc_version: str
    # The loaders whose files it runs, best first. Empty if that isn't known, as with a CurseForge modpack.
    loaders: List[str]
    # The least stable kind of version the server image installs on its own
    allowed: str
    # The mods the image downloads, and those of them that are turned off: Modrinth IDs or short names (lowercase)
    listed: Set[str]
    # The ones held at a version
    pinned: Set[str]
    # Files of the modpack (lowercase), and whether everything that isn't listed belongs to one
    pack_files: Set[str] = field(default_factory=set)
    all_from_pack: bool = False
    is_plugins: bool = False


def types_up_to(least_stable: str) -> List[str]:
    known = least_stable if least_stable in VERSION_TYPES else "release"
    return list(VERSION_TYPES[:VERSION_TYPES.index(known) + 1])


async def _ask(client: httpx.AsyncClient, method: str, path: str, **kwargs):
    try:
        res = await client.request(method, f"{API}/{path}", **kwargs)
    except httpx.HTTPError as e:
        raise CheckError("Modrinth didn't answer. Try again later.") from e
    if res.status_code == 429:
        raise CheckError("Modrinth got too many requests from this connection. Try again in a minute.")
    if res.status_code != 200:
        raise CheckError(f"Modrinth answered with an error ({res.status_code}). Try again later.")
    try:
        return res.json()
    except ValueError as e:
        raise CheckError("Modrinth's answer couldn't be read. Try again later.") from e


async def _by_hash(client: httpx.AsyncClient, hashes: Iterable[str], path: str = "version_files", **filters) -> Dict[str, dict]:
    wanted = list(hashes)
    if not wanted:
        return {}
    found = await _ask(client, "POST", path, json={"hashes": wanted, "algorithm": "sha1", **filters})
    if not isinstance(found, dict):
        raise CheckError("Modrinth's answer couldn't be read. Try again later.")
    return {h: v for h, v in found.items() if h in wanted and isinstance(v, dict) and v.get("id") and v.get("project_id")}


async def _projects(client: httpx.AsyncClient, ids: Iterable[str]) -> Dict[str, dict]:
    wanted = sorted(set(ids))
    found: Dict[str, dict] = {}
    for start in range(0, len(wanted), IDS_PER_REQUEST):
        answer = await _ask(client, "GET", "projects", params={"ids": json.dumps(wanted[start:start + IDS_PER_REQUEST])})
        found.update({p["id"]: p for p in answer if isinstance(p, dict) and p.get("id")})
    return found


async def _versions(client: httpx.AsyncClient, ids: Iterable[str]) -> Dict[str, dict]:
    wanted = sorted(set(ids))
    found: Dict[str, dict] = {}
    for start in range(0, len(wanted), IDS_PER_REQUEST):
        answer = await _ask(client, "GET", "versions", params={"ids": json.dumps(wanted[start:start + IDS_PER_REQUEST])})
        found.update({v["id"]: v for v in answer if isinstance(v, dict) and v.get("id")})
    return found


def _newer_needed(latest: dict, wanted: Dict[str, dict], new_mods: "_NewMods", known: Dict[str, dict],
                  find_owner: Callable[[dict], Optional[dict]], outdated: List[tuple]) -> List[dict]:
    """Installed mods that are older than the version its authors name. They often name the one they happened to have,
    so that's no reason to refuse it. can_update: one that's new enough is among the updates."""
    found = []
    for dependency in _dependencies(latest, "required"):
        version = wanted.get(dependency.get("version_id") or "")
        project = new_mods.projects.get(dependency["project_id"])
        owner = find_owner(project) if version and project else None
        installed = known.get((owner or {}).get("sha1") or "")
        date = version.get("date_published") or "" if version else ""
        if installed and installed["project_id"] == dependency["project_id"] and (installed.get("date_published") or "") < date:
            found.append({"name": new_mods.title(dependency["project_id"]), "version": version["version_number"], "installed": installed["version_number"],
                          "can_update": any(m is owner and (new.get("date_published") or "") >= date for m, _, new in outdated)})
    return found


def _dependencies(version: dict, kind: str) -> List[dict]:
    return [d for d in version.get("dependencies") or [] if d.get("dependency_type") == kind and d.get("project_id")]


def _required(version: dict) -> List[str]:
    return list(dict.fromkeys(d["project_id"] for d in _dependencies(version, "required")))


def pick_file(version: dict, current_name: Optional[str] = None, current_hash: Optional[str] = None,
              current: Optional[dict] = None) -> Optional[dict]:
    """The file of a version to install. If the installed one (from the version `current`) isn't that version's main
    file, the one with the same name apart from the version. None if there's no telling."""
    files = [f for f in version.get("files") or [] if f.get("url") and f.get("filename")]
    if not files:
        return None
    main = next((f for f in files if f.get("primary")), files[0])
    old_files = (current or {}).get("files") or []
    old_main = next((f for f in old_files if f.get("primary")), old_files[0] if old_files else None)
    if not old_main or len(old_files) == 1 or (old_main.get("hashes") or {}).get("sha1") == current_hash:
        return main
    name = rollback._without_version(rollback._filename_stem(current_name or "") + ".jar")
    same = [f for f in files if rollback._without_version(f["filename"]) == name]
    return same[0] if len(same) == 1 else None


def _install(file: dict) -> dict:
    """What downloading a Modrinth file takes. A MismatchError if it can't be checked."""
    return {"url": file["url"], "filename": file["filename"], "published": PublishedFile.modrinth(file)}


def usable_name(name: str) -> bool:
    """Whether a file name from outside is only a name, and a mod's."""
    return name.lower().endswith(".jar") and not name.startswith(".") and not re.search(r"[/\\\x00-\x1f]", name)


class _NewMods:
    """The mods that updates need and the server doesn't have."""

    def __init__(self, client: httpx.AsyncClient, server: Server, is_installed: Callable[[dict], bool]):
        self.client, self.server, self.is_installed = client, server, is_installed
        self.projects: Dict[str, dict] = {}
        self.found: Dict[str, dict] = {}
        self.missing: Dict[str, str] = {}

    async def look_up(self, ids: Iterable[str]) -> None:
        self.projects.update(await _projects(self.client, set(ids) - set(self.projects)))

    def title(self, project_id: str) -> str:
        return (self.projects.get(project_id) or {}).get("title") or project_id

    def is_missing(self, project_id: str) -> bool:
        project = self.projects.get(project_id)
        # One that isn't for servers is only needed on players' computers. One Modrinth doesn't show can't be installed.
        return bool(project) and project.get("server_side") != "unsupported" and not self.is_installed(project)

    async def _find(self, project_id: str) -> None:
        if project_id in self.found or project_id in self.missing:
            return
        title = self.title(project_id)
        params = {"game_versions": json.dumps([self.server.mc_version])}
        if self.server.loaders:
            params["loaders"] = json.dumps(self.server.loaders)
        versions = [v for v in await _ask(self.client, "GET", f"project/{project_id}/version", params=params) if v.get("files")]
        allowed = types_up_to(self.server.allowed)
        version = next((v for v in versions if v.get("version_type") in allowed), versions[0] if versions else None)
        file = pick_file(version) if version else None
        try:
            install = _install(file) if file else None
        except MismatchError:
            install = None
        if not install or not usable_name(install["filename"]):
            self.missing[project_id] = f"It needs {title}, which has no file for this server."
            return
        project = self.projects[project_id]
        self.found[project_id] = {
            "id": project_id, "provider": "modrinth", "entry": project.get("slug") or project_id, "name": title,
            "version": version["version_number"], "url": project_url(project, self.server), "required": _required(version), "install": install,
        }

    async def for_version(self, wanted: List[str]) -> Tuple[List[str], Optional[str]]:
        """What to install for these required projects, theirs included, or why that's impossible."""
        needed: List[str] = []
        queue = list(wanted)
        while queue:
            project_id = queue.pop(0)
            if project_id in needed:
                continue
            await self.look_up([project_id])
            if not self.is_missing(project_id):
                continue
            if len(needed) >= MAX_NEW_MODS:
                return [], f"It needs more than {MAX_NEW_MODS} other mods."
            await self._find(project_id)
            if project_id in self.missing:
                return [], self.missing[project_id]
            needed.append(project_id)
            queue += self.found[project_id]["required"]
        return needed, None


def project_url(project: dict, server: Server) -> str:
    return f"https://modrinth.com/{'plugin' if server.is_plugins else 'mod'}/{project.get('slug') or project['id']}"


def _loaders_for(server: Server, current: dict) -> List[str]:
    """The loaders a mod's new version has to be for. A NeoForge server also runs Forge mods, but a mod that has files
    for both keeps the kind that's installed."""
    theirs = [loader for loader in current.get("loaders") or [] if isinstance(loader, str)]
    if server.is_plugins or not server.loaders:
        return server.loaders or theirs
    return [loader for loader in server.loaders if loader in theirs] or server.loaders


async def check(client: httpx.AsyncClient, server: Server, mods: List[dict], names_match: Callable[[dict, str], bool],
                curseforge: Callable[[dict, Callable[[str], bool]], Awaitable[Tuple[Optional[dict], Optional[str]]]]) -> dict:
    """A plan for these mods: those of the mods list, with the sha1 of the ones that have a file.
    names_match says whether a mod surely is the project with a short name. curseforge gives a CurseForge mod's update,
    or why there can't be one, from the mod and a function that says whether a short name is installed."""
    on_disk = [m for m in mods if m.get("sha1")]
    from_curseforge = [m for m in on_disk if m["provider"] == "curseforge" and m["id"].isdigit()]
    rest = [m for m in on_disk if m not in from_curseforge]
    known = await _by_hash(client, {m["sha1"] for m in rest})

    skipped: List[dict] = []

    def skip(mod: dict, reason: str) -> None:
        skipped.append({"filename": mod["filename"], "name": mod["name"], "reason": reason})

    def in_pack(mod: dict) -> bool:
        return mod["filename"].lower().removesuffix(".disabled") in server.pack_files

    projects = await _projects(client, {v["project_id"] for v in known.values()})

    def entry_of(project_id: str) -> Optional[str]:
        """What the server's list of mods calls a project, if it's on it."""
        slug = (projects.get(project_id) or {}).get("slug") or ""
        return next((name for name in (project_id.lower(), slug.lower()) if name in server.listed), None)

    checked: List[dict] = []
    owner: Dict[str, dict] = {}
    # Those that are turned on first: a second file of the same mod is left alone
    for mod in sorted(rest, key=lambda m: not m["enabled"]):
        current = known.get(mod["sha1"])
        if in_pack(mod) or server.all_from_pack and not (current and entry_of(current["project_id"])):
            skip(mod, IN_PACK)
        elif not current:
            skip(mod, NOT_ON_MODRINTH)
        elif current["project_id"] in owner:
            skip(mod, MORE_FILES)
        else:
            owner[current["project_id"]] = mod
            checked.append(mod)

    groups: Dict[Tuple[tuple, tuple], List[str]] = {}
    for mod in checked:
        current = known[mod["sha1"]]
        entry = entry_of(current["project_id"])
        # The image installs the newest one it's allowed to at the next start. Otherwise nothing less stable than now.
        starts_with_newest = entry and mod["enabled"] and entry not in server.pinned
        types = types_up_to(server.allowed if starts_with_newest else current.get("version_type") or "release")
        groups.setdefault((tuple(_loaders_for(server, current)), tuple(types)), []).append(mod["sha1"])
    newest: Dict[str, dict] = {}
    for (loaders, types), hashes in groups.items():
        filters = {"loaders": list(loaders)} if loaders else {}
        newest.update(await _by_hash(client, hashes, "version_files/update", game_versions=[server.mc_version], version_types=list(types), **filters))

    outdated = []
    for mod in checked:
        current, latest = known[mod["sha1"]], newest.get(mod["sha1"])
        # ISO 8601 timestamps sort as strings
        if latest and latest["project_id"] == current["project_id"] and latest["id"] != current["id"] \
                and (latest.get("date_published") or "") > (current.get("date_published") or ""):
            outdated.append((mod, current, latest))

    others = [m for m in mods if m not in rest or m["sha1"] not in known]
    installed_ids = {known[m["sha1"]]["project_id"]: m for m in rest if m["sha1"] in known}

    installed_slugs = {(projects.get(p) or {}).get("slug") for p in installed_ids}

    def owner_of(slug: str, project_id: Optional[str] = None) -> Optional[dict]:
        return installed_ids.get(project_id or "") or next((m for m in others if names_match(m, slug)), None)

    def find_owner(project: dict) -> Optional[dict]:
        return owner_of(project.get("slug") or project["id"], project["id"])

    new_mods = _NewMods(client, server, lambda project: bool(find_owner(project)))
    new_mods.projects.update(projects)
    await new_mods.look_up(p for _, current, latest in outdated for v in (current, latest) for d in v.get("dependencies") or [] for p in [d.get("project_id")] if p)

    wanted = await _versions(client, {d["version_id"] for _, _, latest in outdated for d in _dependencies(latest, "required") if d.get("version_id")})

    updates: List[dict] = []
    for mod, current, latest in outdated:
        project = projects.get(current["project_id"]) or {"id": current["project_id"]}
        entry = entry_of(current["project_id"])
        file = pick_file(latest, mod["filename"], mod["sha1"], current)
        blocked = None if file else MANY_FILES
        install = None
        if file:
            try:
                install = _install(file)
                if not usable_name(install["filename"]):
                    blocked = "The name of its new file can't be used in the server's folder."
            except MismatchError as e:
                blocked = str(e)
        before, after = _required(current), _required(latest)
        # One that was missing before too, the server does without
        added = [p for p in after if p not in before]
        needs, needs_later = [], []
        if mod["enabled"]:
            needs, problem = await new_mods.for_version(added)
            blocked = blocked or problem
        else:
            # Nothing starts because of a mod that's turned off
            needs_later = [new_mods.title(p) for p in added if new_mods.is_missing(p)]
        owners = [find_owner(new_mods.projects[p]) for p in added if p in new_mods.projects]
        off = [m for p in added if p in new_mods.projects for m in [find_owner(new_mods.projects[p])] if m and not m["enabled"]]
        dropped = [p for p in before if p not in after and p in new_mods.projects and find_owner(new_mods.projects[p])]
        conflicts = [m for d in _dependencies(latest, "incompatible") if d["project_id"] in new_mods.projects
                     for m in [find_owner(new_mods.projects[d["project_id"]])]
                     if m and m["enabled"] and (not d.get("version_id") or d["version_id"] == (known.get(m.get("sha1") or "") or {}).get("id"))]
        updates.append({
            "filename": mod["filename"], "sha1": mod["sha1"], "provider": "modrinth", "project": current["project_id"], "entry": entry,
            "version_id": latest["id"], "name": project.get("title") or mod["name"], "icon_url": mod.get("icon_url") or project.get("icon_url"),
            "enabled": mod["enabled"], "current": current["version_number"], "latest": latest["version_number"],
            "version_type": latest.get("version_type") or "release", "date": latest.get("date_published"),
            "changelog": (latest.get("changelog") or "").strip()[:MAX_CHANGELOG], "url": f"{project_url(project, server)}/version/{latest['id']}",
            "pinned": bool(entry and entry in server.pinned),
            # What it needs that was there. Without it, this isn't what should be installed.
            "uses": [m["filename"] for m in owners if m and m["enabled"] and m.get("sha1")] if mod["enabled"] else [],
            "newer": _newer_needed(latest, wanted, new_mods, known, find_owner, outdated),
            "needs": needs, "needs_later": needs_later, "turned_off": [m["name"] for m in off] if mod["enabled"] else [],
            "dropped": [new_mods.title(p) for p in dropped], "conflicts": [m["name"] for m in conflicts], "blocked": blocked, "install": install,
        })

    for mod in from_curseforge:
        update, reason = await curseforge(mod, lambda slug: slug in installed_slugs or bool(owner_of(slug)))
        if update:
            new_mods.found.update(update.pop("new_mods"))
            updates.append({"filename": mod["filename"], "sha1": mod["sha1"], "provider": "curseforge", "project": mod["id"], "entry": mod["id"], "name": mod["name"],
                            "icon_url": mod.get("icon_url"), "enabled": mod["enabled"], "current": mod["version"], "changelog": "", "pinned": False,
                            "newer": [], "needs_later": [], "turned_off": [], "dropped": [], "conflicts": [], "blocked": None, **update})
        elif reason:
            skip(mod, reason)

    used = {p for u in updates for p in u["needs"]}
    return {
        "id": secrets.token_hex(8), "checked_at": time.time(), "mc_version": server.mc_version,
        "checked": len(on_disk) - len(skipped),
        "updates": sorted(updates, key=lambda u: u["name"].lower()),
        "new_mods": {p: found for p, found in new_mods.found.items() if p in used},
        "skipped": sorted(skipped, key=lambda s: s["name"].lower()),
    }


_PRIVATE = ("install", "uses", "sha1", "project", "entry", "version_id", "required")


def public(plan: dict) -> dict:
    """A plan as the dashboard gets it."""
    def shown(entry: dict) -> dict:
        return {k: v for k, v in entry.items() if k not in _PRIVATE}
    return {
        **{k: plan[k] for k in ("id", "checked_at", "mc_version", "checked", "skipped")},
        "updates": [{**shown(u), "needs": [{k: plan["new_mods"][p][k] for k in ("name", "version", "url")} for p in u["needs"]]} for u in plan["updates"]],
    }
