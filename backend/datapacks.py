"""Datapacks of a Java world, in <world>/datapacks as .zip files or folders (#51).

Which ones are on is known by the running server, and otherwise by the world's level.dat: it lists the
packs that are on and those that are off. The game turns a pack that's in neither list on at its next start.
While the server runs, changes go through its /datapack command, because it writes its own lists over level.dat.
"""
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile
import zlib
from contextlib import contextmanager
from typing import Callable, Dict, Iterable, Iterator, List, Optional, Set, Tuple

from . import content_limits, hybrids, instance_compose, level_dat, pumpkin, safe_files

FOLDER = "datapacks"
PACK_FILE = "pack.mcmeta"
MAX_PACK_FILE_BYTES = 256 * 1024
MAX_UPLOAD_BYTES = content_limits._env_int("ISOPOD_MAX_DATAPACK_BYTES", 512 * 1024 * 1024)
MAX_UNPACKED_BYTES = 4 * MAX_UPLOAD_BYTES
MAX_FILES = 50_000
MAX_NAME = 120
# CraftBukkit's own, for recipes and such of plugins
HIDDEN = ("bukkit",)
# The server loads everything again when a pack is turned on or off, which takes a while with many mods
COMMAND_TIMEOUT = 120
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_ENABLED, _DISABLED = ("Data", "DataPacks", "Enabled"), ("Data", "DataPacks", "Disabled")

# What a server can do about its datapacks now
STOPPED, READY, BUSY = "stopped", "ready", "busy"


class DatapackError(ValueError):
    """Something about the pack or the request is wrong. The message is safe to show."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def too_old(version: Optional[str]) -> bool:
    """Whether this Minecraft version is from before datapacks."""
    match = re.match(r"1\.(\d+)", str(version or ""))
    return bool(match) and int(match.group(1)) < 13


# ---------- what's in a pack ----------

def _plain_text(value, depth: int = 0) -> str:
    """A description without colors. It can be a text, or Minecraft's text components."""
    if depth > 20:
        return ""
    if isinstance(value, list):
        return "".join(_plain_text(v, depth + 1) for v in value)
    if isinstance(value, dict):
        text = value.get("text") or value.get("fallback") or value.get("translate") or ""
        return _plain_text(text, depth + 1) + _plain_text(value.get("extra") or [], depth + 1)
    return re.sub("§.", "", value) if isinstance(value, str) else ""


def _description(raw: bytes) -> str:
    try:
        return _plain_text(json.loads(raw.decode("utf-8-sig"))["pack"]["description"]).strip()[:500]
    except (ValueError, KeyError, TypeError, RecursionError):
        return ""


def _read_pack(root: str, path: str, is_folder: bool) -> Optional[str]:
    """The pack's description, or None if it isn't a datapack."""
    try:
        if is_folder:
            with safe_files.open_inside(root, os.path.join(path, PACK_FILE)) as f:
                return _description(f.read(MAX_PACK_FILE_BYTES))
        with safe_files.open_inside(root, path) as f, zipfile.ZipFile(f) as zipf, zipf.open(PACK_FILE) as member:
            return _description(member.read(MAX_PACK_FILE_BYTES))
    except (OSError, KeyError, zipfile.BadZipFile, RuntimeError, NotImplementedError, ValueError):
        return None


def prepare(archive: str, target: str, label: str) -> None:
    """Write the datapack in a zip to target. It may be in a folder in there, which the game wouldn't find."""
    budget = content_limits.ArchiveBudget(max_members=MAX_FILES, max_member_bytes=MAX_UPLOAD_BYTES, max_total_bytes=MAX_UNPACKED_BYTES, deadline_seconds=content_limits.DEFAULT_EXTRACT_DEADLINE, label=label)
    try:
        with zipfile.ZipFile(archive) as zipf:
            members = []
            for info in zipf.infolist():
                budget.count_member(info)
                if content_limits.is_zip_symlink(info):
                    raise DatapackError("It contains a symbolic link.")
                if info.flag_bits & 1:
                    raise DatapackError("It's protected with a password.")
                if not info.is_dir() and not info.filename.startswith("__MACOSX/"):
                    members.append(info)
            packs = [i.filename for i in members if i.filename.rsplit("/", 1)[-1] == PACK_FILE]
            if not packs:
                raise DatapackError(f"It isn't a datapack: there's no {PACK_FILE} in it.")
            prefix = min(packs, key=lambda name: (name.count("/"), name))[:-len(PACK_FILE)]
            if len([p for p in packs if p.count("/") == prefix.count("/")]) > 1:
                raise DatapackError("There are several packs in it. Unzip it and add them one by one.")
            inside = [i for i in members if i.filename.startswith(prefix)]
            kinds = {part for i in inside for part in i.filename[len(prefix):].split("/")[:2]}
            if "assets" in kinds and "data" not in kinds:
                raise DatapackError("It's a resource pack, which players' games load. Set it up in the Resource Packs tab.")
            if not prefix:
                shutil.copyfile(archive, target)
                return
            with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
                written = 0
                for info in inside:
                    renamed = zipfile.ZipInfo(info.filename[len(prefix):], info.date_time)
                    renamed.compress_type = zipfile.ZIP_DEFLATED
                    size = 0
                    with zipf.open(info) as source, out.open(renamed, "w") as copy:
                        while chunk := source.read(content_limits.CHUNK_SIZE):
                            size += len(chunk)
                            written += len(chunk)
                            budget.consume_bytes(len(chunk), size, info.filename)
                            copy.write(chunk)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, NotImplementedError, EOFError, RuntimeError) as e:
        raise DatapackError("It isn't a zip file that can be read.") from e


def pack_name(name: str) -> str:
    """The name for a pack that's added: .zip, and nothing in it that the /datapack command could trip over."""
    stem = re.sub(r'[\x00-\x1f\x7f"\\/:*?<>|\[\]]+', "_", re.sub(r"\.zip$", "", name, flags=re.IGNORECASE)).strip(" .")
    if not stem:
        raise DatapackError("The file has no usable name.")
    return stem[:MAX_NAME] + ".zip"


def added_name(instance_path: str, name: str) -> str:
    """What a pack from pack_name is called in this server's worlds. Pumpkin only loads packs that are folders."""
    return name.removesuffix(".zip") if pumpkin.runs_in(instance_path) else name


@contextmanager
def _unpacked(instance_path: str, packs: Dict[str, str]) -> Iterator[Tuple[str, Dict[str, str]]]:
    """An empty folder, and the packs as folders in it. It's on the disk of the server's files, but outside of data, so
    that nothing the server does can lead a file elsewhere."""
    with tempfile.TemporaryDirectory(prefix=".isopod-datapacks-", dir=instance_path) as top:
        folders = {}
        for index, (name, source) in enumerate(packs.items()):
            folders[name] = os.path.join(top, str(index))
            budget = content_limits.ArchiveBudget(max_members=MAX_FILES, max_member_bytes=MAX_UPLOAD_BYTES, max_total_bytes=MAX_UNPACKED_BYTES,
                                                  deadline_seconds=content_limits.DEFAULT_EXTRACT_DEADLINE, label=name)
            try:
                content_limits.extract_zip_archive(source, folders[name], budget)
            except (zipfile.BadZipFile, NotImplementedError, EOFError, RuntimeError, zlib.error,
                    FileExistsError, NotADirectoryError, IsADirectoryError) as e:
                raise DatapackError(f"{name} can't be unpacked. Its file may be damaged.") from e
        yield top, folders


def _place_folders(packs: Dict[str, str], top: str, target: hybrids.PluginFolder) -> None:
    """Move unpacked packs to a world's folder. Those with the same names go to top, which is deleted afterwards."""
    if target.at is not None:
        owner = os.fstat(target.at)
        for source in packs.values():
            for root, _folders, files in os.walk(source):
                for path in (root, *(os.path.join(root, file) for file in files)):
                    try:
                        os.chown(path, owner.st_uid, owner.st_gid)
                    except OSError:
                        pass
    for index, (name, source) in enumerate(packs.items()):
        old = os.path.join(top, f"old-{index}")
        if replaces := target.taken(name):
            target.move_out(name, old)
        try:
            target.move_in(source, name)
        except OSError:
            if replaces:
                target.move_in(old, name)
            raise


# ---------- the server ----------

def _run(instance_path: str, commands: List[str]) -> str:
    """What a running server answers to console commands, one a line. A DatapackError if it doesn't."""
    if pumpkin.runs_in(instance_path):
        try:
            answers = [pumpkin.run_command(instance_path, command) for command in commands]
        except TimeoutError as e:
            raise DatapackError(pumpkin.NOT_ANSWERED, 504) from e
        if not all(ok and answer for ok, answer in answers):
            raise DatapackError("The server doesn't take commands yet. Try again when it's online.", 409)
        return "\n".join(answer for _, answer in answers)
    try:
        result = subprocess.run(
            instance_compose.command(instance_path, "exec", "-T", "mc", "rcon-cli"),
            cwd=instance_path, capture_output=True, text=True, timeout=COMMAND_TIMEOUT, input="".join(f"{c}\n" for c in commands),
        )
    except subprocess.TimeoutExpired as e:
        raise DatapackError("The server didn't answer in time. It may still be loading its datapacks. Look again in a moment.", 504) from e
    except OSError as e:
        raise DatapackError("Isopod couldn't reach the server.", 502) from e
    if result.returncode != 0:
        raise DatapackError("The server doesn't take commands yet. Try again when it's online.", 409)
    # rcon-cli writes a prompt for each command
    return re.sub(r"\x1b\[[0-9;]*m|§.|^(?:> ?)+", "", result.stdout, flags=re.MULTILINE).strip()


def _quoted(name: str) -> str:
    return '"' + f"file/{name}".replace("\\", "\\\\").replace('"', '\\"') + '"'


def _ask(instance_path: str, names: Iterable[str]) -> Set[str]:
    """Which of these packs are on."""
    names = [name for name in names if not _CONTROL_RE.search(name)]
    # The list makes the server look for new packs in the folder. It's cut off after a few packs, so it can't tell which
    # are on. Turning a pack on after one that doesn't exist changes nothing, and the server says so if it's on already.
    answer = _run(instance_path, ["datapack list"] + [f'datapack enable {_quoted(name)} after "file/ no such pack"' for name in names])
    if "enabled:" not in answer:
        raise DatapackError("The server didn't say which datapacks are on.", 502)
    return {name for name in names if f"Pack 'file/{name}' is already enabled" in answer}


def _switch(instance_path: str, name: str, enabled: bool) -> None:
    if _CONTROL_RE.search(name):
        raise DatapackError("The server can't be told about a pack with this name. Rename it in the Files tab.")
    if (name in _ask(instance_path, [name])) == enabled:
        return
    answer = _run(instance_path, [f'datapack {"enable" if enabled else "disable"} {_quoted(name)}'])
    if (name in _ask(instance_path, [name])) != enabled:
        if answer.startswith("Enabling"):
            # It tried. Enchantments, biomes and the like can only be added while it starts.
            raise DatapackError("The server can't load it while it's running. Stop the server, turn the datapack on, and start it again. "
                                "If it still isn't on then, the datapack doesn't work with this server.", 409)
        raise DatapackError(f"The server didn't turn it {'on' if enabled else 'off'}. It says: {answer[:300] or 'nothing'}", 409)


# ---------- the packs of a world ----------

class World:
    """The datapacks of one world. state is what the server can do now, and only matters if it uses this world."""

    def __init__(self, instance_path: str, name: str, in_use: bool, state: str):
        self.path = instance_path
        self.name = name
        self.data = os.path.join(instance_path, "data")
        self.folder = os.path.join(self.data, name, FOLDER)
        self.level = os.path.join(self.data, name, "level.dat")
        self.state = state if in_use else STOPPED
        self.only_folders = pumpkin.runs_in(instance_path)

    def _entries(self) -> Dict[str, bool]:
        """Everything that could be a pack, and whether it's a folder."""
        try:
            with safe_files.open_folder(self.data, self.folder) as at:
                found = {}
                for entry in os.scandir(self.folder if at is None else at):
                    mode = entry.stat(follow_symlinks=False).st_mode
                    if stat.S_ISDIR(mode) and entry.name not in HIDDEN:
                        found[entry.name] = True
                    elif stat.S_ISREG(mode) and entry.name.lower().endswith((".zip", ".zip.disabled")):
                        found[entry.name] = False
                return found
        except FileNotFoundError:
            return {}

    def _lists(self) -> Optional[Tuple[List[str], List[str]]]:
        """The packs level.dat says are on and off. None if the world hasn't been made yet."""
        if not os.path.exists(self.level):
            return None
        dat = level_dat.read(self.level, self.data)
        return dat.texts(_ENABLED) or [], dat.texts(_DISABLED) or []

    def _saved_state(self) -> Callable[[str], bool]:
        try:
            lists = self._lists()
        except level_dat.LevelDatError:
            lists = None
        off = lists[1] if lists else []
        return lambda name: f"file/{name}" not in off

    def packs(self) -> List[dict]:
        is_on = self._saved_state()
        if self.state == READY:
            try:
                on = _ask(self.path, self._entries())
                is_on = lambda name: name in on
            except DatapackError:
                # It's starting. What it saved is the best there is.
                self.state = BUSY
        found = []
        for name, is_folder in self._entries().items():
            description = _read_pack(self.data, os.path.join(self.folder, name), is_folder)
            if description is None and is_folder:
                continue
            loads = not name.lower().endswith(".disabled") and (is_folder or not self.only_folders)
            found.append({"filename": name, "enabled": loads and is_on(name),
                          "description": description or "", "broken": description is None})
        return sorted(found, key=lambda p: p["filename"].lower())

    def _require(self, name: str) -> Tuple[str, bool]:
        """The pack's name as it is on the disk, and whether it's a folder. An error if it isn't there."""
        for known, is_folder in self._entries().items():
            if known == name:
                return known, is_folder
        raise DatapackError("The datapack isn't there anymore.", 404)

    def _can_save(self) -> bool:
        """Whether level.dat can say that a pack is off. An older one can't until a newer server has loaded it."""
        return os.path.exists(self.level) and level_dat.read(self.level, self.data).texts(_DISABLED) is not None

    def _save(self, name: str, enabled: Optional[bool]) -> None:
        """Put a pack in the lists of a world that no server has open, or with None in neither."""
        pack = f"file/{name}"

        def edit(dat: level_dat.LevelDat) -> level_dat.LevelDat:
            for path, wanted in ((_ENABLED, enabled is True), (_DISABLED, enabled is False)):
                listed = dat.texts(path)
                if listed is None:
                    continue
                if (pack in listed) != wanted:
                    dat = dat.with_texts(path, [p for p in listed if p != pack] + ([pack] if wanted else []))
            return dat
        level_dat.change(self.level, self.data, edit)

    def toggle(self, name: str, enabled: bool) -> str:
        """Turn a pack on or off. Returns its file name, which only changes for one that's off by its name."""
        name, is_folder = self._require(name)
        if self.state == BUSY:
            raise DatapackError("The server is starting, stopping or asleep. Change its datapacks when it's online or stopped.", 409)
        if enabled and self.only_folders and not is_folder:
            raise DatapackError("Pumpkin doesn't load zipped datapacks. Download this one in the Files tab and add it here again: "
                                "Isopod then unpacks it for the server.", 409)
        if name.lower().endswith(".disabled"):
            if not enabled:
                return name
            with hybrids.mod_folder(self.data, self.folder) as folder:
                to = name[:-len(".disabled")]
                if folder.taken(to):
                    raise DatapackError(f"There's already a datapack named {to}. Delete one of them first.", 409)
                folder.rename(name, to)
            name = to
        if self.state == READY:
            _switch(self.path, name, enabled)
        elif self._can_save():
            self._save(name, enabled)
        elif not enabled:
            # Only the name can keep the server from loading a pack then
            if is_folder:
                raise DatapackError("A pack in a folder can only be turned off once the server has loaded this world. Delete it instead.", 409)
            with hybrids.mod_folder(self.data, self.folder) as folder:
                if folder.taken(f"{name}.disabled"):
                    raise DatapackError(f"There's already a file named {name}.disabled. Delete one of them first.", 409)
                folder.rename(name, f"{name}.disabled")
            name += ".disabled"
        return name

    def add(self, packs: Dict[str, str]) -> Tuple[bool, Optional[str]]:
        """Put packs (added_name: where its .zip is now) in the world and turn them on, replacing those with the same names.
        Says whether they work now already, and not only after the next start, and why the server didn't take one."""
        entries = self._entries()
        for name in packs:
            if entries.get(name) and not self.only_folders:
                raise DatapackError(f"There's already a folder named {name}. Delete it first.", 409)
        on = set()
        if self.state == READY:
            try:
                on = _ask(self.path, packs)
            except DatapackError:
                self.state = BUSY
        if self.only_folders:
            with _unpacked(self.path, packs) as (top, folders), hybrids.mod_folder(self.data, self.folder) as folder:
                _place_folders(folders, top, folder)
                for name in packs:
                    # The zip it was made from, if it came with the world. Pumpkin never loads that one.
                    for old in (f"{name}.zip", f"{name}.zip.disabled"):
                        if old in entries and not entries[old]:
                            folder.remove(old)
        else:
            with hybrids.mod_folder(self.data, self.folder) as folder:
                folder.add(packs)
                for name in packs:
                    if folder.taken(f"{name}.disabled"):
                        folder.remove(f"{name}.disabled")
        if self.state == STOPPED and os.path.exists(self.level):
            for name in packs:
                self._save(name, True)
        if self.state != READY:
            return False, None
        try:
            for name in packs:
                if name in on:
                    # The server only reads the new file when it loads the pack again
                    _switch(self.path, name, False)
                _switch(self.path, name, True)
        except DatapackError as e:
            return False, str(e)
        return True, None

    def remove(self, name: str) -> None:
        name, is_folder = self._require(name)
        if self.state == READY:
            try:
                _switch(self.path, name, False)
            except DatapackError as e:
                if e.status_code != 409:
                    raise
                # It's still starting, or never loaded it because it's broken
        path = safe_files.require_inside(self.data, os.path.join(self.folder, name))
        if is_folder:
            shutil.rmtree(path)
        else:
            with hybrids.mod_folder(self.data, self.folder) as folder:
                folder.remove(name)
        if self.state == STOPPED and os.path.exists(self.level):
            self._save(name, None)
