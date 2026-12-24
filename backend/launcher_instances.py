"""Instances exported from Prism Launcher and MultiMC, turned into servers (#54).

Both write the instance's folder as a zip: instance.cfg with its name, mmc-pack.json with the Minecraft version and mod
loader, and the game folder (.minecraft or minecraft). Everything in it was made for the game, not for a server, and
whoever shared it chose it. So only folders a server can use are taken, and mods that only work in the game are turned off.
"""
import json
import os
import re
import shutil
import tomllib
import zipfile
from typing import Dict, List, NamedTuple, Optional, Set, Tuple

from . import content_limits, level_dat, modpacks, rollback, safe_files, worlds

PACK_FILE, CONFIG_FILE = "mmc-pack.json", "instance.cfg"
MAX_FILE_BYTES = 1024 * 1024
VERSION_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}")
# The launchers' name for each loader, the server's TYPE, and what people call it
LOADERS = {
    "net.fabricmc.fabric-loader": ("FABRIC", "Fabric"),
    "org.quiltmc.quilt-loader": ("QUILT", "Quilt"),
    "net.minecraftforge": ("FORGE", "Forge"),
    "net.neoforged": ("NEOFORGE", "NeoForge"),
}
# In the game folder, in lower case. Only the game uses these, or the server has its own. Folders starting with a dot
# aren't taken either, and no files: they're the game's settings, server list and accounts' names.
SKIPPED_FOLDERS = {
    "saves", "resourcepacks", "shaderpacks", "texturepacks", "screenshots", "logs", "crash-reports", "libraries", "versions",
    "assets", "natives", "bin", "runtime", "downloads", "server-resource-packs", "backups", "journeymap", "xaero", "xaerowaypoints",
    "xaeroworldmap", "schematics", "replay_recordings", "replay_videos", "worlds", "world", "cache", "stats", "webcache", "webcache2",
    "distant_horizons_server_data", "voxelmap", "voxelmaps", "plugins",
}
MAIN_WORLD = "world"


class LauncherError(ValueError):
    """The instance can't be a server. The message is safe to show."""


class Instance(NamedTuple):
    """What the launcher's files say."""
    name: str
    mc_version: str
    # The server's TYPE, and its loader's version
    type: str
    loader_version: str
    icon: Optional[str]
    # What to call it
    label: str


class Taken(NamedTuple):
    """What went into the server."""
    mods: int
    turned_off: List[str]
    # Their names in the game, the one played last first
    worlds: List[str]


def find(folder: str) -> Optional[str]:
    """The folder of an instance in an extracted zip, or None. The zip can have it in a folder of its own."""
    found = [root for root, _dirs, files in os.walk(folder) if PACK_FILE in files or CONFIG_FILE in files]
    return min(found, key=lambda path: (path.count(os.sep), path)) if found else None


def _text(folder: str, name: str) -> str:
    with safe_files.open_inside(folder, os.path.join(folder, name)) as f:
        raw = f.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise LauncherError(f"The instance's {name} is too large.")
    return raw.decode("utf-8-sig", "replace")


def _config(text: str) -> Dict[str, str]:
    """instance.cfg: an INI file, with a section since Prism Launcher 8 and without one before."""
    values = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if not sep or line.lstrip().startswith(("#", ";", "[")):
            continue
        value = value.strip()
        if len(value) > 1 and value[0] == value[-1] == '"':
            value = value[1:-1]
        # Older versions of Qt write other letters than ASCII as \x and their number
        value = re.sub(r"\\(?:x([0-9a-fA-F]{1,4})|(.))",
                       lambda m: chr(int(m[1], 16)) if m[1] else {"n": " ", "t": " ", "r": ""}.get(m[2], m[2]), value)
        # Two halves of one character
        values.setdefault(key.strip(), value.encode("utf-16", "surrogatepass").decode("utf-16", "replace"))
    return values


def read(folder: str) -> Instance:
    if not os.path.isfile(os.path.join(folder, PACK_FILE)):
        raise LauncherError(f"This looks like an instance from Prism Launcher or MultiMC, but its {PACK_FILE} is missing. "
                            "Open it in Prism Launcher, start it once, and export it again.")
    try:
        components = json.loads(_text(folder, PACK_FILE))["components"]
        versions = {c["uid"]: str(c.get("version") or c.get("cachedVersion") or "") for c in components if not c.get("disabled")}
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError, OSError) as e:
        raise LauncherError(f"The instance's {PACK_FILE} can't be read. Export it again.") from e
    mc_version = versions.get("net.minecraft", "")
    if not VERSION_RE.fullmatch(mc_version):
        raise LauncherError(f"The instance's {PACK_FILE} doesn't say which Minecraft version it has.")
    config = {}
    try:
        config = _config(_text(folder, CONFIG_FILE))
    except (OSError, ValueError) as e:
        print(f"Couldn't read the {CONFIG_FILE} of an import: {e}")
    kind, loader, label = "VANILLA", "", f"Minecraft {mc_version}"
    for uid, (loader_type, called) in LOADERS.items():
        if uid in versions:
            if not VERSION_RE.fullmatch(versions[uid]):
                raise LauncherError(f"The instance's {PACK_FILE} doesn't say which {called} version it has.")
            kind, loader, label = loader_type, versions[uid], f"{called} {versions[uid]} for Minecraft {mc_version}"
            break
    return Instance(config.get("name", ""), mc_version, kind, loader, _icon(folder, config.get("iconKey", "")), label)


def _icon(folder: str, key: str) -> Optional[str]:
    """The instance's own icon. The launchers' built-in ones aren't in the export."""
    for name in os.listdir(folder) if key else ():
        stem, ending = os.path.splitext(name)
        if key in (stem, name) and ending.lower() in (".png", ".jpg", ".jpeg", ".webp", ".ico"):
            return os.path.join(folder, name)
    return None


def _game_folder(folder: str) -> Optional[str]:
    # The launchers look for them in this order
    return next((path for path in (os.path.join(folder, n) for n in ("minecraft", ".minecraft")) if os.path.isdir(path)), None)


def _launcher_sides(mods: str) -> Set[str]:
    """Files of mods the launcher downloaded that Modrinth or CurseForge says are only for the game."""
    index = os.path.join(mods, ".index")
    found = set()
    for name in os.listdir(index) if os.path.isdir(index) else ():
        if not name.endswith(".pw.toml"):
            continue
        try:
            mod = tomllib.loads(_text(index, name))
        except (OSError, ValueError, RecursionError):
            continue
        if mod.get("side") == "client" and isinstance(mod.get("filename"), str):
            found.add(mod["filename"])
    return found


def _says_client(z: zipfile.ZipFile) -> bool:
    """Whether a mod says itself that it's only for the game."""
    names = set(z.namelist())

    def member(name: str) -> str:
        with z.open(name) as f:
            return f.read(content_limits.JAR_MAX_METADATA_BYTES).decode("utf-8", "ignore")
    if "fabric.mod.json" in names:
        meta = json.loads(member("fabric.mod.json"), strict=False)
        # "side" is from before the file had a version
        return meta.get("environment" if meta.get("schemaVersion") else "side") == "client"
    if "quilt.mod.json" in names:
        return (json.loads(member("quilt.mod.json"), strict=False).get("minecraft") or {}).get("environment") == "client"
    for name in ("META-INF/neoforge.mods.toml", "META-INF/mods.toml"):
        if name in names:
            return re.search(r"^\s*clientSideOnly\s*=\s*true\b", member(name), re.MULTILINE) is not None
    return False


def client_mods(mods: str) -> List[str]:
    """The jars in a mods folder that a server can't or needn't run. One that another mod needs stays."""
    jars = {name: os.path.join(mods, name) for name in sorted(os.listdir(mods)) if name.lower().endswith(".jar")}
    listed = _launcher_sides(mods)
    says, info = set(), {}
    for name, path in jars.items():
        try:
            with safe_files.open_mod(path) as f:
                if os.fstat(f.fileno()).st_size > content_limits.MAX_MOD_JAR_BYTES:
                    continue
                with zipfile.ZipFile(f) as z:
                    if _says_client(z):
                        says.add(name)
                info[name] = rollback.read_jar(f, name)
        except (OSError, ValueError, TypeError, AttributeError, KeyError, RuntimeError, NotImplementedError, RecursionError, zipfile.BadZipFile):
            continue
    out = says | {name for name in jars if name in listed or modpacks.is_client_only_mod(name)}
    while True:
        needed = {mod for name, found in info.items() if name not in out for mod in found["depends"]}
        back = {name for name in out - says if name in info and needed & {info[name]["id"], *info[name]["provides"]}}
        if not back:
            return [name for name in jars if name in out]
        out -= back


def _saves(game: str) -> List[Tuple[str, str]]:
    """(name, folder) of each world, the one played last first."""
    saves = os.path.join(game, "saves")
    found = []
    for name in os.listdir(saves) if os.path.isdir(saves) else ():
        level = os.path.join(saves, name, "level.dat")
        if not os.path.isfile(level):
            continue
        played = 0
        try:
            played = level_dat.read(level, saves).number(("Data", "LastPlayed")) or 0
        except level_dat.LevelDatError:
            pass
        found.append((played, name))
    return [(name, os.path.join(saves, name)) for _, name in sorted(found, key=lambda w: (-w[0], w[1].lower()))]


def _world_name(data: str, name: str) -> str:
    """A folder name for another world, like the one it had."""
    plain = re.sub(r"[^\w .-]+", "_", name).strip(" ._-")[:50] or "world"
    for wanted in (plain, *(f"{plain}-{n}" for n in range(2, 1000))):
        try:
            return worlds.check_new_name(data, wanted, False)
        except worlds.WorldError:
            continue
    raise LauncherError("The instance has too many worlds.")


def take(folder: str, data: str) -> Taken:
    """Move what a server needs from the instance's folder into the server's new data folder."""
    game = _game_folder(folder)
    turned_off: List[str] = []
    os.makedirs(data, exist_ok=True)
    if not game:
        return Taken(0, [], [])
    mods = os.path.join(game, "mods")
    if os.path.isdir(mods):
        turned_off = client_mods(mods)
        for name in turned_off:
            off, n = f"{name}.disabled", 2
            # The instance can have another version that's already off
            while os.path.lexists(os.path.join(mods, off)):
                off, n = f"{name[:-4]}-{n}.jar.disabled", n + 1
            os.rename(os.path.join(mods, name), os.path.join(mods, off))
        # The launcher's and mod loaders' notes
        for name in os.listdir(mods):
            if name.startswith("."):
                path = os.path.join(mods, name)
                shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
    for name in os.listdir(game):
        path = os.path.join(game, name)
        if os.path.isdir(path) and not name.startswith(".") and name.lower() not in SKIPPED_FOLDERS | worlds.SERVER_FILES:
            shutil.move(path, os.path.join(data, name))
    moved = []
    for name, path in _saves(game):
        shutil.move(path, os.path.join(data, _world_name(data, name) if moved else MAIN_WORLD))
        moved.append(name)
    installed = os.path.join(data, "mods")
    count = sum(name.lower().endswith(rollback.MOD_TYPES) for _root, _dirs, files in os.walk(installed) for name in files)
    return Taken(count, turned_off, moved)


def describe(instance: Instance, taken: Taken) -> str:
    """What the user should know about the new server."""
    said = [f"It runs {instance.label}."]
    off = [re.sub(r"\.jar$", "", name, flags=re.IGNORECASE) for name in taken.turned_off]
    if off:
        shown = ", ".join(off[:5]) + (f" and {len(off) - 5} more" if len(off) > 5 else "")
        said.append(f"{len(off)} mod{'s' if len(off) > 1 else ''} that only work{'' if len(off) > 1 else 's'} in the game "
                    f"{'are' if len(off) > 1 else 'is'} turned off: {shown}. You can turn mods on again in the Mods tab.")
    if len(taken.worlds) > 1:
        said.append(f"It uses the world {taken.worlds[0]}, which was played last. The World tab shows it as {MAIN_WORLD}, next to the others.")
    return " ".join(said)
