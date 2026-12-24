"""CurseForge server packs: the archive many modpack authors publish for servers (#240).

It leaves out client-only mods and has configs that aren't in the client pack. There are two kinds that
Isopod can use, by the value of ISOPOD_SERVER_PACK in the server's environment:

- FILES: the mods themselves, with configs and usually start scripts. The server image only installs the
  mod loader then (LOADER_ONLY), and Isopod unpacks the archive over it before the server starts, without
  the scripts: the image has its own. What was unpacked is in STATE_FILE, so a later version can replace it.
- LIST and the server pack's file ID: a CurseForge manifest like the client pack's, but for servers. The image
  installs that one itself, with the server pack's ID as CF_FILE_ID. The author chose those mods for servers, so
  the image's filters for client-only mods are off. They'd also take out mods that others need.

Some have neither, only a script that downloads the mods. Then, or when anything goes wrong, the client pack
is used without the client-only mods Isopod knows.
"""
import errno
import json
import os
import re
import shutil
import stat
import tempfile
import zipfile
from typing import Callable, Dict, Iterable, List, NamedTuple, Optional, Tuple

import httpx

from . import content_limits, curseforge_installs, curseforge_key, disk_space, memory_advice, rollback, safe_files
from .published_files import MismatchError, PublishedFile

FLAG = "ISOPOD_SERVER_PACK"
FILES = "files"
LIST = "list"
# Makes the image install the client pack's mod loader and nothing else of it
LOADER_ONLY = {"CF_EXCLUDE_ALL_MODS": "true", "CF_OVERRIDES_EXCLUSIONS": "**"}
# For lists. The image has a list of client-only mods of its own.
NO_FILTER = {"CF_EXCLUDE_INCLUDE_FILE": ""}
EXCLUDED, FORCED = "CF_EXCLUDE_MODS", "CF_FORCE_INCLUDE_MODS"
# In data/, so it goes along when the server is duplicated or exported
STATE_FILE = ".isopod-server-pack.json"
# Where the image's installer notes what it installed, to skip that the next time
IMAGE_STATE_FILE = ".curseforge-manifest.json"
WORK_PREFIX = ".server-pack-"
DOWNLOAD_SECONDS = 50 * 60
CLASS_MODPACKS = 4471
FILES_PER_REQUEST = 500

NO_SERVER_PACK = "This pack has no server pack."
APP_ONLY = "The author only allows downloading this pack's server pack with the CurseForge app."
NO_MODS = "This pack's server pack doesn't contain its mods."
SOME_MODS = "This pack's server pack only contains some of its mods."
UNREADABLE = "This pack's server pack can't be read."
UNCHECKED = "Isopod couldn't check this pack's server pack."
OTHER_KIND = "This version's server pack is made differently from the one before."
NOT_INSTALLED = "This pack's server pack couldn't be installed."
MISSING_MODS = "CurseForge no longer has some mods of this pack's server pack."
DOWNLOAD_FAILED = "This pack's server pack couldn't be downloaded."
REASONS = (NO_SERVER_PACK, APP_ONLY, NO_MODS, SOME_MODS, UNREADABLE, UNCHECKED, OTHER_KIND, NOT_INSTALLED, MISSING_MODS, DOWNLOAD_FAILED)

# In the pack's top folder: the image has its own of these, and Isopod manages the player lists
_SKIPPED_FILES = {"eula.txt", "user_jvm_args.txt", "variables.txt", "ops.json", "whitelist.json", "banned-players.json", "banned-ips.json",
                  "usercache.json", "users.json", "manifest.txt", STATE_FILE}
_SKIPPED_TYPES = (".sh", ".bat", ".cmd", ".ps1", ".fish", ".command", ".jar", ".exe")
_SKIPPED_FOLDERS = {"libraries", "versions", "logs", "crash-reports", "__macosx"}
# Settings in the pack's server.properties that belong to the server or to Isopod
_OWN_PROPERTIES = re.compile(r"(server-ip|server-port|query\.port|enable-query|enable-rcon|rcon\..*|management-server.*|level-name|online-mode|white-list"
                             r"|enforce-whitelist|motd|resource-pack.*)")
MOD_TYPES = (".jar", ".zip", ".litemod")
_MODS = re.compile(r"((?:[^/]+/){0,2})mods/.+\.(?i:jar)")


class Layout(NamedTuple):
    kind: str
    # The folder in the zip that everything is in
    base: str
    mods: int
    # CurseForge file IDs of the mods on a list
    listed: Tuple[int, ...] = ()


# By the server pack's file ID. A published file never changes.
_layouts: Dict[int, Layout] = {}


class Unusable(Exception):
    """There's no server pack Isopod can use. The message is a sentence for the user."""


class Unavailable(Unusable):
    """CurseForge itself doesn't answer, so the client pack couldn't be installed either."""


def _archive(data) -> Tuple[zipfile.ZipFile, List[zipfile.ZipInfo]]:
    z = zipfile.ZipFile(data)
    budget = content_limits.ArchiveBudget(
        max_members=content_limits.IMPORT_MAX_MEMBERS, max_member_bytes=content_limits.IMPORT_MAX_MEMBER_BYTES,
        max_total_bytes=content_limits.IMPORT_MAX_EXPANDED_BYTES, deadline_seconds=content_limits.DEFAULT_METADATA_DEADLINE, label="Server pack")
    infos = z.infolist()
    for info in infos:
        budget.count_member(info)
    return z, infos


def layout(data) -> Layout:
    """What kind of server pack a zip is."""
    z, infos = _archive(data)
    with z:
        names = [info.filename.replace("\\", "/") for info in infos if not info.is_dir()]
        found: Dict[str, int] = {}
        for name in names:
            if match := _MODS.fullmatch(name):
                found[match[1]] = found.get(match[1], 0) + 1
        # Those come with a manifest that lists the rest
        found = {folder: count for folder, count in found.items() if not folder.lower().endswith("overrides/")}
        # Complete packs can have a manifest too, for making them
        if "" in found:
            return Layout(FILES, "", found[""])
        if "manifest.json" in names:
            info = z.getinfo("manifest.json")
            if info.file_size <= content_limits.MODPACK_MAX_METADATA_BYTES:
                try:
                    manifest = json.loads(z.read(info).decode("utf-8-sig"))
                    files = manifest.get("files") if manifest.get("manifestType") == "minecraftModpack" else None
                    if files:
                        return Layout(LIST, "", len(files), tuple(int(f["fileID"]) for f in files))
                except (ValueError, AttributeError, TypeError, KeyError):
                    pass
        if found:
            base = min(found, key=lambda folder: (folder.count("/"), -found[folder]))
            return Layout(FILES, base, found[base])
    raise Unusable(NO_MODS)


async def _data(client: httpx.AsyncClient, url: str, headers: dict, post: Optional[dict] = None, **params):
    try:
        res = await client.request("POST" if post else "GET", url, headers=headers, params=params or None, json=post, timeout=20.0)
    except httpx.HTTPError as e:
        print(f"CurseForge didn't answer about a server pack: {e!r}")
        raise Unavailable(UNCHECKED) from e
    if res.status_code != 200:
        print(f"CurseForge answered {res.status_code} about a server pack")
        if curseforge_key.is_blocked(res):
            raise Unavailable(curseforge_key.BLOCKED)
        raise (Unusable if res.status_code == 404 else Unavailable)(UNCHECKED)
    return res.json().get("data")


async def project_id(client: httpx.AsyncClient, api: str, headers: dict, slug: str) -> int:
    if slug.isdigit():
        return int(slug)
    for project in await _data(client, f"{api}/mods/search", headers, gameId=432, classId=CLASS_MODPACKS, slug=slug) or []:
        if project.get("slug") == slug:
            return int(project["id"])
    raise Unusable(UNCHECKED)


async def find(client: httpx.AsyncClient, api: str, headers: dict, project: int, file_id: int) -> dict:
    """The server pack of a modpack's file, as {"kind", "file", "forced", "client_id"}. Raises Unusable if there's none to use.
    "forced" are the projects on a list that the image would leave out, because their file is only tagged Client.
    "client_id" is the client pack's file, also if file_id is the server pack's own."""
    try:
        file = await _data(client, f"{api}/mods/{project}/files/{file_id}", headers) or {}
        if not file.get("isServerPack"):
            if not file.get("serverPackFileId"):
                raise Unusable(NO_SERVER_PACK)
            file = await _data(client, f"{api}/mods/{project}/files/{int(file['serverPackFileId'])}", headers) or {}
        url = file.get("downloadUrl")
        if not url:
            raise Unusable(APP_ONLY)
        server_id = int(file["id"])
        client_id = int(file.get("parentProjectFileId") or 0) if server_id == file_id else file_id
        if server_id not in _layouts:
            _layouts[server_id] = await content_limits.run_bounded(
                memory_advice.read_archive, url, layout, timeout=content_limits.DEFAULT_METADATA_DEADLINE)
        found = _layouts[server_id]
        forced = set()
        for start in range(0, len(found.listed), FILES_PER_REQUEST):
            files = await _data(client, f"{api}/mods/files", headers, post={"fileIds": found.listed[start:start + FILES_PER_REQUEST]}) or []
            # Not those without a downloadUrl: the image gets them anyway
            if len(files) < len(set(found.listed[start:start + FILES_PER_REQUEST])):
                raise Unusable(MISSING_MODS)
            forced |= {int(f["modId"]) for f in files if "Client" in f["gameVersions"] and "Server" not in f["gameVersions"]}
    except (httpx.HTTPError, KeyError, TypeError, AttributeError) as e:
        print(f"Couldn't look up the server pack of CurseForge file {file_id}: {e!r}")
        raise Unusable(UNCHECKED) from e
    except (zipfile.BadZipFile, NotImplementedError, OSError, ValueError, TimeoutError) as e:
        print(f"Couldn't read the server pack of CurseForge file {file_id}: {e!r}")
        raise Unusable(UNREADABLE) from e
    if server_id != file_id:
        try:
            in_client = (await memory_advice.curseforge_pack(client, api, headers, project, file_id))[0]
        except Exception as e:
            # Only a check for packs whose script downloads the rest
            print(f"Couldn't count the mods of CurseForge file {file_id}: {e!r}")
            in_client = 0
        if found.mods * 5 < in_client:
            raise Unusable(SOME_MODS)
    return {"kind": found.kind, "file": file, "forced": sorted(forced), "client_id": client_id or file_id}


def settings(found: Optional[dict], before: Dict[str, str]) -> Dict[str, Optional[str]]:
    """What to change in a server's environment for the server pack find() found, or for the client pack (None).
    None removes a variable."""
    was_list = kind_of(before) == LIST
    if found and found["kind"] == LIST:
        server_id = str(int(found["file"]["id"]))
        # Mods the owner excluded since stay excluded
        own = {} if was_list else {EXCLUDED: None}
        return {**{key: None for key in LOADER_ONLY}, **NO_FILTER, **own, FORCED: ",".join(map(str, found["forced"])) or None,
                FLAG: f"{LIST}:{server_id}", "CF_FILE_ID": server_id}
    values: Dict[str, Optional[str]] = {FLAG: FILES, **LOADER_ONLY, "CF_FILE_ID": str(found["client_id"])} if found else {key: None for key in (FLAG, *LOADER_ONLY)}
    if was_list:
        excluded = ",".join(filter(None, (curseforge_installs.exclude_mods_value(), before.get(EXCLUDED))))
        values.update({**{key: None for key in NO_FILTER}, FORCED: None, EXCLUDED: excluded})
    return values


def _state(data_dir: str) -> dict:
    try:
        state = safe_files.read_json(os.path.join(data_dir, STATE_FILE))
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def _state_files(state: dict) -> List[str]:
    """The files an earlier version put there. The server can write this list, so only names that stay inside its folder count."""
    files = state.get("files")
    return [f for f in files if isinstance(f, str) and _is_plain(f)] if isinstance(files, list) else []


def _is_plain(rel: str) -> bool:
    return "\0" not in rel and all(part not in ("", ".", "..") for part in rel.split("/"))


def kind_of(env: dict) -> Optional[str]:
    """The kind of server pack a server uses, or None for the client pack."""
    kind = str(env.get(FLAG) or "").partition(":")[0]
    return kind if kind in (FILES, LIST) else None


def is_due(env: dict, data_dir: str) -> bool:
    """Whether the server is set to another pack version than the one whose server pack it uses."""
    version = str(env.get("CF_FILE_ID") or "")
    kind = kind_of(env)
    if kind == LIST:
        return env[FLAG] != f"{LIST}:{version}"
    return kind == FILES and is_missing(version, data_dir)


def is_missing(pack: str, data_dir: str) -> bool:
    """Whether another pack version than this one was unpacked last, or its mods are gone."""
    return _state(data_dir).get("pack") != pack or not _has_mods(data_dir)


def _has_mods(data_dir: str) -> bool:
    """Whether there are any, in subfolders too. An export without them still has the state file. Old packs have zips too."""
    return any(name.lower().removesuffix(".disabled").endswith(MOD_TYPES)
               for _, _, names in os.walk(os.path.join(data_dir, "mods")) for name in names)


def _wanted(rel: str) -> bool:
    top, _, rest = rel.partition("/")
    if rest:
        return top.lower() not in _SKIPPED_FOLDERS
    return wanted_file(top)


def wanted_file(name: str, allow_jars: bool = False) -> bool:
    """Whether a server needs this file from the pack's top folder."""
    name = name.lower()
    return name not in _SKIPPED_FILES and not (name.endswith(_SKIPPED_TYPES) and not (allow_jars and name.endswith(".jar"))) and not name.startswith(".")


def _server_properties(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not _OWN_PROPERTIES.fullmatch(line.partition("=")[0].strip())) + "\n"


def unpack(archive: str, folder: str, check: Callable[[], None], base: Optional[str] = None, wanted: Callable[[str], bool] = _wanted) -> List[str]:
    """Unpack what a server needs into an empty folder. Returns the files' paths in it."""
    if base is None:
        base = layout(archive).base
    budget = content_limits.ArchiveBudget(
        max_members=content_limits.IMPORT_MAX_MEMBERS, max_member_bytes=content_limits.IMPORT_MAX_MEMBER_BYTES,
        max_total_bytes=content_limits.IMPORT_MAX_EXPANDED_BYTES, deadline_seconds=content_limits.DEFAULT_EXTRACT_DEADLINE, label="Server pack")
    z, infos = _archive(archive)
    files: Dict[str, None] = {}
    with z, disk_space.guard(folder, "unpacking the server pack") as has_space:
        disk_space.require(folder, sum(info.file_size for info in infos), "unpacking the server pack")

        def go_on() -> None:
            check()
            has_space()
        for info in infos:
            name = info.filename.replace("\\", "/")
            if info.is_dir() or not name.startswith(base) or content_limits.is_zip_symlink(info):
                continue
            rel = "/".join(part for part in name[len(base):].split("/") if part not in ("", "."))
            target = content_limits.safe_extract_target(folder, rel)
            if target is None or not wanted(rel):
                continue
            content_limits.extract_zip_member(z, info, target, budget, go_on)
            files[rel] = None
    return list(files)


def _remove(data_dir: str, files: Iterable[str]) -> None:
    for rel in files:
        folder, name = os.path.split(os.path.join(data_dir, rel))
        try:
            with safe_files.open_folder(data_dir, folder) as at:
                os.remove(name if at is not None else os.path.join(folder, name), **({"dir_fd": at} if at is not None else {}))
        except OSError:
            # Deleted already, or a link took its place
            pass


def _switched(rel: str) -> Optional[str]:
    """What a mod is called when it's turned off, or on again if the pack brings it turned off."""
    if not rel.startswith("mods/"):
        return None
    return rel.removesuffix(".disabled") if rel.endswith(".jar.disabled") else f"{rel}.disabled"


def _either_way(files: Iterable[str]) -> List[str]:
    return [name for rel in files for name in (rel, _switched(rel)) if name]


def _mod_ids(folder: str) -> Dict[str, str]:
    """The mod IDs of the jars in a mods folder, by "mods/<filename>"."""
    if not os.path.isdir(folder):
        return {}
    try:
        return {f"mods/{mod['file']}": mod_id for mod_id, mod in rollback.read_mods_dir(folder).items()}
    except (OSError, ValueError) as e:
        print(f"Couldn't read the mods in {folder}: {e!r}")
        return {}


def _switched_mods(old: Iterable[str], new: Iterable[str], unpacked: str, data_dir: str) -> Dict[str, str]:
    """What to call the new mods that the owner had turned off or on, by the pack's name for them.
    A mod's file usually has another name in each version, so they're matched by mod ID too."""
    def is_there(rel: str) -> bool:
        return os.path.lexists(os.path.join(data_dir, rel))
    by_owner = {rel: other for rel in old if (other := _switched(rel)) and is_there(other) and not is_there(rel)}
    result = {rel: by_owner[rel] for rel in new if rel in by_owner}
    renamed = {rel: other for rel, other in by_owner.items() if rel not in result}
    if renamed:
        ids = _mod_ids(os.path.join(data_dir, "mods"))
        turned_off = {ids[other]: other.endswith(".disabled") for other in renamed.values() if other in ids}
        for rel, mod_id in _mod_ids(os.path.join(unpacked, "mods")).items():
            if rel in new and rel not in result and turned_off.get(mod_id, rel.endswith(".disabled")) != rel.endswith(".disabled"):
                result[rel] = _switched(rel) or rel
    return result


class _Moves:
    """Files moved in a server's folder, to be put back if not all of them can be."""

    def __init__(self, data_dir: str, aside: str):
        self.data_dir, self.aside = data_dir, aside
        self.placed: List[str] = []
        self.taken: List[Tuple[str, str]] = []

    def _move(self, rel: str, outside: str, into: bool) -> None:
        folder, name = os.path.split(os.path.join(self.data_dir, rel))
        with safe_files.open_folder(self.data_dir, folder, create=into) as at:
            inside = name if at is not None else os.path.join(folder, name)
            if into:
                os.rename(outside, inside, dst_dir_fd=at)
            else:
                if stat.S_ISDIR(os.stat(inside, dir_fd=at, follow_symlinks=False).st_mode):
                    raise IsADirectoryError(errno.EISDIR, "A folder is in the way", rel)
                os.rename(inside, outside, src_dir_fd=at)

    def take_away(self, rel: str) -> None:
        kept = os.path.join(self.aside, str(len(self.taken)))
        try:
            self._move(rel, kept, into=False)
        except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
            # With a folder in its place, put() fails
            return
        self.taken.append((rel, kept))

    def put(self, source: str, rel: str) -> None:
        self.take_away(rel)
        self._move(rel, source, into=True)
        self.placed.append(rel)

    def undo(self) -> None:
        _remove(self.data_dir, self.placed)
        for rel, kept in reversed(self.taken):
            try:
                self._move(rel, kept, into=True)
            except OSError as e:
                print(f"Couldn't put {rel} back: {e!r}")


def place(unpacked: str, files: List[str], data_dir: str, pack: str, check: Callable[[], None], done: bool = True) -> None:
    """Move unpacked files into the server's folder, and take away those of the version before.
    Without `done`, a new version only counts as installed after mark_done().
    An error puts everything back. If Isopod itself is cut off, the next start does it again."""
    os.makedirs(data_dir, exist_ok=True)
    state = _state(data_dir)
    # Never over a world that's there, and never one that a later version would delete
    worlds = {rel.rpartition("/")[0] + "/" for rel in files if rel.rpartition("/")[2] == "level.dat" and "/" in rel}
    protected = tuple({world for world in worlds if os.path.lexists(os.path.join(data_dir, world.rstrip("/")))}
                      | {f"{entry.name}/" for entry in os.scandir(data_dir) if os.path.lexists(os.path.join(entry.path, "level.dat"))})
    files = [rel for rel in files if not rel.startswith(protected)]
    once = {rel for rel in ("server.properties", "server-icon.png") if rel in files}
    # The server owner's own changes to these stay. If only the mods got lost, that goes for all others too.
    is_repair = state.get("pack") == pack
    files = [rel for rel in files if not (is_repair or rel in once) or not os.path.lexists(os.path.join(data_dir, rel))]
    if "server.properties" in files:
        path = os.path.join(unpacked, "server.properties")
        with open(path, encoding="utf-8", errors="replace") as f:
            text = _server_properties(f.read())
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    old = [rel for rel in _state_files(state) if not rel.startswith(protected)]
    replaceable = [rel for rel in files if rel not in once and not rel.startswith(tuple(worlds))]
    names = _switched_mods(old, set(files), unpacked, data_dir)
    state_path = os.path.join(data_dir, STATE_FILE)
    aside = tempfile.mkdtemp(prefix="old-", dir=os.path.dirname(unpacked))
    moves = _Moves(data_dir, aside)
    safe_files.write_json(state_path, {"pack": None, "files": sorted({*old, *replaceable})})
    try:
        for rel in [] if is_repair else _either_way(old):
            check()
            moves.take_away(rel)
        for rel in files:
            check()
            moves.put(os.path.join(unpacked, *rel.split("/")), names.get(rel, rel))
        safe_files.write_json(state_path, {"pack": pack if done or is_repair else None, "files": sorted({*old, *replaceable} if is_repair else replaceable)})
    except BaseException:
        moves.undo()
        safe_files.write_json(state_path, state)
        raise


def mark_done(data_dir: str, pack: str) -> None:
    """The server's settings are for the pack version that place() put there."""
    safe_files.write_json(os.path.join(data_dir, STATE_FILE), {**_state(data_dir), "pack": pack})


def remove(data_dir: str) -> None:
    """Take away the mods Isopod unpacked, for the image to install its own. Configs stay."""
    files = _state_files(_state(data_dir))
    # The image only installed the loader. Without its note it installs the rest too.
    _remove(data_dir, [*_either_way(rel for rel in files if rel.startswith("mods/")), IMAGE_STATE_FILE, STATE_FILE])


def clear_leftovers(path: str) -> None:
    """Delete what a start that was cut off left behind."""
    for entry in os.scandir(path):
        if entry.name.startswith(WORK_PREFIX) and entry.is_dir(follow_symlinks=False):
            shutil.rmtree(entry.path, ignore_errors=True)


async def download(client: httpx.AsyncClient, file: dict, folder: str, progress: Callable[[int], None]) -> str:
    """Download a server pack into folder. Tries again once, since falling back to the client pack is for good."""
    archive = os.path.join(folder, "pack.zip")
    size = int(file.get("fileLength") or 0)
    disk_space.require(folder, size * 2, "this pack's server pack")
    for again in (True, False):
        try:
            with disk_space.guard(folder, "downloading the server pack") as has_space:
                def on_bytes(total: int) -> None:
                    has_space()
                    progress(total)
                await content_limits.stream_download_to_file(
                    client, file["downloadUrl"], archive, max_bytes=content_limits.MAX_IMPORT_ARCHIVE_BYTES, deadline_seconds=DOWNLOAD_SECONDS,
                    label="Server pack", published=file.get("published") or PublishedFile.curseforge(file), on_progress=on_bytes)
            return archive
        except (httpx.HTTPError, content_limits.ContentLimitError, MismatchError) as e:
            print(f"Downloading server pack {file.get('id')} failed: {e!r}")
            if not again:
                raise Unusable(DOWNLOAD_FAILED) from e
    raise Unusable(DOWNLOAD_FAILED)


def work_folder(path: str) -> tempfile.TemporaryDirectory:
    """Next to data/, so moving the files there doesn't copy them, and the server can't get at them."""
    return tempfile.TemporaryDirectory(prefix=WORK_PREFIX, dir=path)
