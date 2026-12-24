"""The worlds in a server's data folder: what they take up, copies of them, and starting The Nether or The End over (#51).

Where a Java world keeps its dimensions depends on the server:
- since Minecraft 26: <world>/dimensions/minecraft/the_nether and the_end
- before: <world>/DIM-1 and DIM1
- before, on Paper and other plugin servers: <world>_nether/DIM-1 and <world>_the_end/DIM1, two world folders of their own
"""
import contextlib
import os
import re
import secrets
import shutil
import tempfile
import threading
import zipfile
from typing import BinaryIO, Callable, Dict, List, Optional, Tuple

from . import backups, bedrock, bedrock_addons, disk_space, exports, level_dat, safe_files

DIMENSIONS: Dict[str, Tuple[str, str, str]] = {
    # In a world of Minecraft 26 and newer, in an older one, and the ending of its own folder on Paper
    "nether": (os.path.join("dimensions", "minecraft", "the_nether"), "DIM-1", "_nether"),
    "end": (os.path.join("dimensions", "minecraft", "the_end"), "DIM1", "_the_end"),
}
DIMENSION_NAMES = {"nether": "The Nether", "end": "The End"}
# Paper's settings for a dimension, which someone may have changed
KEPT_IN_DIMENSION = ("paper-world.yml",)
# Where the dragon fight is in the level.dat of versions before 26, and of 1.15 and older. Without
# clearing it, The End would come back without its dragon.
DRAGON_FIGHTS = (("Data", "DragonFight"), ("Data", "DimensionData", "1", "DragonFight"))
DEFAULT_LEVEL_NAME = "world"
# session.lock belongs to the running server. With the same uid.dat, Paper refuses to load the copy next to the original.
NOT_COPIED = ("session.lock", "uid.dat")
COPY_PREFIX = ".isopod-copy-"
RESET_PREFIX = ".isopod-reset-"
WORLD_NAME_RE = re.compile(r"\w[\w .-]{0,62}")
# What servers keep in their data folder, whether or not it's there yet
RESERVED_NAMES = {"mods", "plugins", "config", "logs", "libraries", "versions", "cache", "crash-reports", "worlds", "world_templates",
                  "datapacks", "resource_packs", "behavior_packs", "defaultconfigs", "kubejs"}
# Files there. A folder with such a name would keep the server from starting.
SERVER_FILES = {"server.properties", "eula.txt", "ops.json", "whitelist.json", "banned-players.json", "banned-ips.json", "usercache.json",
                "bukkit.yml", "spigot.yml", "commands.yml", "help.yml", "permissions.yml", "server-icon.png", "run.sh", "run.bat",
                "user_jvm_args.txt"}


class WorldError(ValueError):
    """Something about the request or the world is wrong. The message is safe to show."""


class WorldNotFound(WorldError):
    pass


def level_name(data_dir: str, env: dict) -> str:
    """The Java world the server uses at its next start. "" if it isn't a folder in data."""
    name = env.get("LEVEL")
    if not name:
        with contextlib.suppress(OSError), safe_files.open_text(os.path.join(data_dir, "server.properties")) as f:
            for line in f:
                key, sep, value = line.partition("=")
                if sep and key.strip() == "level-name":
                    name = value.strip()
    name = str(name or DEFAULT_LEVEL_NAME)
    return "" if name in (".", "..") or re.search(r"[/\\\0]", name) else name


def _folder(data_dir: str, *parts: str) -> Optional[str]:
    """A folder in data that's there and that no link is on the way to."""
    path = os.path.join(data_dir, *parts)
    real = os.path.join(os.path.realpath(data_dir), *parts)
    return path if os.path.isdir(path) and os.path.realpath(path) == os.path.normpath(real) else None


def _is_dimension_folder(data_dir: str, name: str) -> bool:
    """Whether a folder is one that Paper keeps a dimension in, and not a world of its own that's only named like one:
    those have an Overworld too."""
    folder = os.path.join(data_dir, name)
    return not any(os.path.lexists(os.path.join(folder, n)) for n in ("region", "dimensions"))


def _java_folders(instance_path: str) -> Dict[str, List[str]]:
    """Each world, with the folders Paper keeps its other dimensions in."""
    data_dir = os.path.join(instance_path, "data")
    names = backups.find_world_dirs(instance_path)
    others = {name: [name + ending for *_, ending in DIMENSIONS.values()
                     if name + ending in names and _is_dimension_folder(data_dir, name + ending)] for name in names}
    parts = {other for found in others.values() for other in found}
    return {name: [name] + found for name, found in others.items() if name not in parts}


def dimension_folders(data_dir: str, folders: List[str], dimension: str) -> List[str]:
    """Where a world with these folders has this dimension."""
    new, old, ending = DIMENSIONS[dimension]
    world = folders[0]
    found = [_folder(data_dir, world, new), _folder(data_dir, world, old)]
    found += [_folder(data_dir, other, old) for other in folders[1:] if other == world + ending]
    return [folder for folder in found if folder]


def _size(data_dir: str, folders: List[str]) -> int:
    return sum(disk_space.folder_size(folder) for folder in folders)


def _modified(path: str) -> Optional[float]:
    try:
        return os.stat(path, follow_symlinks=False).st_mtime
    except OSError:
        return None


def _java_world(data_dir: str, name: str, folders: List[str], in_use: bool) -> dict:
    level = os.path.join(data_dir, name, "level.dat")
    world = {"name": name, "folders": folders, "in_use": in_use, "exists": True, "level_name": None, "version": None,
             "modified": _modified(level), "size": _size(data_dir, [os.path.join(data_dir, f) for f in folders]), "dimensions": {}}
    with contextlib.suppress(level_dat.LevelDatError):
        dat = level_dat.read(level, data_dir)
        world["level_name"] = dat.text(("Data", "LevelName"))
        world["version"] = dat.text(("Data", "Version", "Name"))
    for dimension in DIMENSIONS:
        found = dimension_folders(data_dir, folders, dimension)
        if found:
            world["dimensions"][dimension] = {"size": _size(data_dir, found)}
    return world


def _bedrock_worlds(data_dir: str, env: dict) -> List[dict]:
    try:
        used = bedrock_addons.level_name(data_dir, env)
    except bedrock_addons.AddonError:
        used = ""
    found = []
    for name in bedrock.world_names(data_dir):
        folder = os.path.join(data_dir, "worlds", name)
        shown = None
        with contextlib.suppress(OSError), safe_files.open_text(os.path.join(folder, "levelname.txt"), data_dir) as f:
            shown = bedrock_addons.clean_name(f.read(1000)) or None
        found.append({"name": name, "folders": [f"worlds/{name}"], "in_use": name == used, "exists": True, "level_name": shown, "version": None,
                      "modified": _modified(os.path.join(folder, "level.dat")), "size": _size(data_dir, [folder]), "dimensions": {}})
    return found


def _in_order(worlds: List[dict]) -> List[dict]:
    return sorted(worlds, key=lambda w: (not w["in_use"], w["name"].lower()))


def list_worlds(instance_path: str, env: dict) -> List[dict]:
    """The worlds, the one in use first. That one is there even if the server hasn't made it yet, because
    datapacks that change how a world is generated have to be there before."""
    data_dir = os.path.join(instance_path, "data")
    if bedrock.is_bedrock(env.get("TYPE")):
        return _in_order(_bedrock_worlds(data_dir, env))
    used = level_name(data_dir, env)
    folders = _java_folders(instance_path)
    worlds = [_java_world(data_dir, name, all_folders, name == used) for name, all_folders in folders.items()]
    if used and not any(w["in_use"] for w in worlds):
        worlds.append({"name": used, "folders": [], "in_use": True, "exists": False, "level_name": None, "version": None,
                       "modified": None, "size": 0, "dimensions": {}})
    return _in_order(worlds)


def world_folders(instance_path: str, env: dict, name: str) -> List[str]:
    """The folders of a world in data, with their names from the disk. A WorldNotFound if there's no such world."""
    if bedrock.is_bedrock(env.get("TYPE")):
        for known in bedrock.world_names(os.path.join(instance_path, "data")):
            if known == name:
                return [os.path.join("worlds", known)]
    else:
        folders = _java_folders(instance_path).get(name)
        if folders:
            return folders
    raise WorldNotFound("That world isn't there anymore.")


def reset_dimension(instance_path: str, env: dict, world: str, dimension: str) -> None:
    """Delete a dimension, so the server makes it anew with the same seed. The server has to be stopped.
    If that fails, everything is as it was."""
    data_dir = os.path.join(instance_path, "data")
    folders = world_folders(instance_path, env, world)
    found = dimension_folders(data_dir, folders, dimension)
    if not found:
        raise WorldNotFound(f"{DIMENSION_NAMES[dimension]} isn't there. The server makes it when it starts.")
    # Moved there in one go, because deleting takes time and can stop halfway
    aside = tempfile.mkdtemp(prefix=RESET_PREFIX, dir=data_dir)
    moved: List[Tuple[str, str]] = []
    try:
        for folder in found:
            old = os.path.join(aside, str(len(moved)))
            os.rename(folder, old)
            moved.append((folder, old))
            os.mkdir(folder)
            shutil.copystat(old, folder)
            for name in KEPT_IN_DIMENSION:
                if os.path.lexists(os.path.join(old, name)):
                    os.rename(os.path.join(old, name), os.path.join(folder, name))
        _give_to_owner_of(data_dir, found)
        if dimension == "end":
            for folder in folders:
                level = os.path.join(data_dir, folder, "level.dat")
                if os.path.isfile(level):
                    level_dat.change(level, data_dir, _without_dragon_fight)
    except BaseException:
        for folder, old in reversed(moved):
            if os.path.isdir(folder):
                for name in os.listdir(folder):
                    os.rename(os.path.join(folder, name), os.path.join(old, name))
                os.rmdir(folder)
            os.rename(old, folder)
        os.rmdir(aside)
        raise
    finally:
        disk_space.forget_sizes(data_dir)
    shutil.rmtree(aside, ignore_errors=True)


def remove_unfinished(instance_path: str) -> None:
    """Remove what's left of copies and resets that Isopod was stopped in the middle of."""
    data_dir = os.path.join(instance_path, "data")
    for folder in (data_dir, os.path.join(data_dir, "worlds")):
        # Not through a link
        if os.path.realpath(folder) != os.path.join(os.path.realpath(instance_path), os.path.relpath(folder, instance_path)):
            continue
        with contextlib.suppress(OSError):
            for entry in list(os.scandir(folder)):
                if entry.name.startswith((COPY_PREFIX, RESET_PREFIX)) and entry.is_dir(follow_symlinks=False):
                    shutil.rmtree(entry.path, ignore_errors=True)


def _without_dragon_fight(dat: level_dat.LevelDat) -> level_dat.LevelDat:
    for path in DRAGON_FIGHTS:
        dat = dat.without(path)
    return dat


def check_new_name(data_dir: str, name: str, is_bedrock: bool) -> str:
    """The folder name for a copy of a world, without spaces around it."""
    name = name.strip()
    if not WORLD_NAME_RE.fullmatch(name) or name.endswith("."):
        raise WorldError("Use up to 63 letters, numbers, spaces, dots, dashes and underscores for the name, and start with a letter or number.")
    base = os.path.normpath(os.path.join(data_dir, "worlds") if is_bedrock else data_dir)
    path = os.path.normpath(os.path.join(base, name))
    if not path.startswith(base + os.sep):
        raise WorldError("The name can't be a path.")
    taken = [path]
    if not is_bedrock:
        if name.lower() in RESERVED_NAMES | SERVER_FILES:
            raise WorldError(f"The server uses the name {name} for something else. Choose another name.")
        for *_, ending in DIMENSIONS.values():
            if name.lower().endswith(ending):
                raise WorldError(f"Some servers keep a dimension in a folder that ends with {ending}. Choose another name.")
        taken += [path + ending for *_, ending in DIMENSIONS.values()]
    for folder in taken:
        if os.path.lexists(folder):
            raise WorldError(f"There's already a folder named {os.path.basename(folder)}. Choose another name.")
    return os.path.basename(path)


def duplicate(instance_path: str, env: dict, world: str, name: str, cancelled: threading.Event, is_idle: Callable[[str], bool]) -> str:
    """Copy a world as it is at one moment. Returns the copy's name. The server may be running.
    Raises backups.CopyCancelled once `cancelled` is set, and backups.NotSavedError."""
    data_dir = os.path.join(instance_path, "data")
    is_bedrock = bedrock.is_bedrock(env.get("TYPE"))
    folders = world_folders(instance_path, env, world)
    name = check_new_name(data_dir, name, is_bedrock)
    parent = os.path.dirname(os.path.join(data_dir, folders[0]))
    unfinished = os.path.join(parent, COPY_PREFIX + secrets.token_hex(8))

    def check_cancelled() -> None:
        if cancelled.is_set():
            raise backups.CopyCancelled()
    try:
        with backups.saving_paused(instance_path, cancelled) as is_saved, disk_space.guard(data_dir, "the copy") as has_room:
            backups.require_saved(instance_path, is_saved, is_idle)
            sources = [safe_files.require_inside(data_dir, os.path.join(data_dir, f)) for f in folders]
            disk_space.require(data_dir, sum(safe_files.tree_size(data_dir, s, NOT_COPIED, check_cancelled) for s in sources), "the copy")
            os.mkdir(unfinished)
            copies = []
            for source in sources:
                target = os.path.join(unfinished, name + os.path.basename(source)[len(os.path.basename(sources[0])):])
                safe_files.copy_tree(source, target, skip=NOT_COPIED, check=lambda: (check_cancelled(), has_room()))
                copies.append(target)
        _name_copy(copies[0], unfinished, name, is_bedrock)
        _give_to_owner_of(data_dir, copies)
        # Again: someone can have used the name meanwhile
        check_new_name(data_dir, name, is_bedrock)
        # The world itself last, so there's never a world without its other dimensions
        for copy in reversed(copies):
            os.rename(copy, os.path.join(parent, os.path.basename(copy)))
    finally:
        shutil.rmtree(unfinished, ignore_errors=True)
    return name


def _name_copy(folder: str, root: str, name: str, is_bedrock: bool) -> None:
    """Give the copy its name inside too. It's only for telling worlds apart, so it's no reason to fail."""
    if is_bedrock:
        with contextlib.suppress(OSError):
            safe_files.write_text(os.path.join(folder, "levelname.txt"), name, root)
        return
    with contextlib.suppress(level_dat.LevelDatError, OSError):
        level_dat.change(os.path.join(folder, "level.dat"), root, lambda dat: dat.with_text(("Data", "LevelName"), name))


def _give_to_owner_of(data_dir: str, folders: List[str]) -> None:
    """The server runs as its own user and has to be able to write to its files."""
    if not hasattr(os, "chown"):
        return
    owner = os.stat(data_dir)
    for folder in folders:
        for current, dirs, files in os.walk(folder):
            for path in [current, *(os.path.join(current, n) for n in dirs + files)]:
                with contextlib.suppress(PermissionError):
                    os.chown(path, owner.st_uid, owner.st_gid, follow_symlinks=False)


def export(instance_path: str, env: dict, world: str, cancelled: threading.Event, is_idle: Callable[[str], bool]) -> BinaryIO:
    """A world as a zip, in an open file without a name. Bedrock's has the world's files at the top, which is what a
    .mcworld is. Raises exports.ExportCancelled once `cancelled` is set, and backups.NotSavedError."""
    data_dir = os.path.join(instance_path, "data")
    folders = [os.path.join(data_dir, f) for f in world_folders(instance_path, env, world)]
    top = folders[0] if bedrock.is_bedrock(env.get("TYPE")) else data_dir
    # Paper's other dimensions go where every other server and the game itself have them. An older Paper moves them back.
    others = {old: os.path.join(folder, old) for folder in folders[1:] for _, old, ending in DIMENSIONS.values()
              if folder == folders[0] + ending and os.path.isdir(os.path.join(folder, old))}

    def fill(zipf: zipfile.ZipFile) -> None:
        # A link to one of these would bring the RCON password along
        never = exports.secret_files(instance_path)
        safe_files.zip_tree(zipf, data_dir, folders[0], top, skip=backups.SKIPPED_FILES, never=never, skip_at_top=others)
        for old, folder in others.items():
            safe_files.zip_tree(zipf, data_dir, folder, top, skip=backups.SKIPPED_FILES, never=never, to=os.path.join(os.path.basename(folders[0]), old))
    return exports.write(instance_path, fill, cancelled, is_idle)
