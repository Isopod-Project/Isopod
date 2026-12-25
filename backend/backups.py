"""Scheduled and on-demand world backups for Isopod instances.

Backups are zip files of an instance's world folders (any folder under data/ that
contains a level.dat, or data/worlds/ on Bedrock), stored in <instance>/backups/, or in <root>/<instance id>/ when a
backup folder is set in the global settings. Per-instance schedule settings live in
isopod-meta.json under the "backups" key, and how the last scheduled backup went under
"backup_status". A server can also be backed up each time it starts ("on_start").

Snapshots are taken automatically before mod, loader, and version changes. They live
next to backups but also hold the mods/config/plugins folders and the server config, so
restoring one rolls the whole instance back. Their members are stored relative to the
instance folder, and an isopod-snapshot.json manifest records why each was taken.
"""
import contextlib
import functools
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import zipfile
from datetime import datetime
from typing import Callable, Dict, Iterator, List, Optional, Tuple

from . import instance_compose

from . import bedrock
from . import disk_space
from . import pumpkin
from . import safe_files

BACKUPS_DIR_NAME = "backups"
STATUS_KEY = "backup_status"
# How the last backup before a start went
START_STATUS_KEY = "start_backup_status"
# session.lock is held open by the running server and isn't needed to restore.
SKIPPED_FILES = ("session.lock",)
# In the instance folder while its server's saving is paused, so that it's turned back on even if
# Isopod is stopped or updated in between
SAVING_MARKER = ".isopod-saving-paused"
ARCHIVE_NAME_RE = re.compile(r"^(backup|snapshot)-\d{8}-\d{6}(-\d+)?(-start)?\.zip$")

SNAPSHOT_MANIFEST = "isopod-snapshot.json"
# Folders under data/ that a mod, loader, or version change can rewrite.
SNAPSHOT_DATA_DIRS = ["mods", "config", "plugins"]
SNAPSHOT_FILES = ["docker-compose.yml", "data/server.properties", "data/pumpkin.toml"]
# Several changes in a row (e.g. toggling mods one by one) share the first snapshot.
SNAPSHOT_MIN_INTERVAL = 600
# A server that is restarted several times in a row doesn't get a backup each time.
START_MIN_INTERVAL = 600

DEFAULT_SETTINGS = {
    "enabled": False,
    "on_start": False,
    "interval_hours": 24,
    "keep": 7,
    "snapshot_keep": 3,
}


def get_settings(meta: dict) -> dict:
    settings = dict(DEFAULT_SETTINGS)
    settings.update(meta.get("backups") or {})
    return settings


def validate_settings(enabled: bool, interval_hours: float, keep: int, snapshot_keep: int = DEFAULT_SETTINGS["snapshot_keep"],
                      on_start: bool = False) -> dict:
    if interval_hours <= 0:
        raise ValueError("Backup interval must be greater than zero.")
    if keep < 1:
        raise ValueError("Must keep at least one backup.")
    if snapshot_keep < 0:
        raise ValueError("Snapshots to keep can't be negative.")
    return {
        "enabled": bool(enabled),
        "on_start": bool(on_start),
        "interval_hours": float(interval_hours),
        "keep": int(keep),
        "snapshot_keep": int(snapshot_keep),
    }


# Returns the global backup folder, or None to keep backups inside each instance.
_backup_root: Callable[[], Optional[str]] = lambda: None


def set_backup_root_provider(provider: Callable[[], Optional[str]]) -> None:
    global _backup_root
    _backup_root = provider


def backup_root() -> Optional[str]:
    return _backup_root()


def backups_dir(instance_path: str) -> str:
    root = _backup_root()
    if root:
        return os.path.join(root, os.path.basename(os.path.normpath(instance_path)))
    return os.path.join(instance_path, BACKUPS_DIR_NAME)


def backup_file_path(instance_path: str, name: str) -> str:
    """Resolve a backup or snapshot file name, rejecting anything that isn't one of ours."""
    if not ARCHIVE_NAME_RE.match(name):
        raise ValueError("Invalid backup name.")
    folder = os.path.realpath(backups_dir(instance_path))
    path = os.path.realpath(os.path.join(folder, name))
    if not path.startswith(folder + os.sep):
        raise ValueError("Invalid backup name.")
    if not os.path.isfile(path):
        raise FileNotFoundError(name)
    return path


def find_world_dirs(instance_path: str) -> List[str]:
    """Return world folder names under data/ (any folder holding a level.dat, or Bedrock's worlds/)."""
    data_dir = os.path.join(instance_path, "data")
    if not os.path.isdir(data_dir):
        return []
    return sorted(
        [entry.name for entry in os.scandir(data_dir)
         if entry.is_dir() and safe_files.is_inside(data_dir, entry.path)
         and os.path.isfile(os.path.join(entry.path, "level.dat"))]
        + [w for w in bedrock.find_world_dirs(data_dir) if safe_files.is_inside(data_dir, os.path.join(data_dir, w))]
    )


def _list_archives(instance_path: str, kind: str) -> List[dict]:
    bdir = backups_dir(instance_path)
    if not os.path.isdir(bdir):
        return []
    items = []
    for entry in os.scandir(bdir):
        if entry.is_file() and entry.name.startswith(f"{kind}-") and ARCHIVE_NAME_RE.match(entry.name):
            stat = entry.stat()
            items.append({"name": entry.name, "size": stat.st_size, "created": stat.st_mtime})
    items.sort(key=lambda b: (b["created"], b["name"]), reverse=True)
    return items


def archives_in(folder: str) -> List[str]:
    """The names of the backups and snapshots in a folder."""
    if not os.path.isdir(folder):
        return []
    return sorted(e.name for e in os.scandir(folder) if e.is_file() and ARCHIVE_NAME_RE.match(e.name))


def count_archives(instance_path: str) -> Tuple[int, int]:
    """How many backups and snapshots a server has, with those from before a global backup folder was set."""
    folders = {backups_dir(instance_path), os.path.join(instance_path, BACKUPS_DIR_NAME)}
    names = [name for folder in folders for name in archives_in(folder)]
    saved = sum(name.startswith("backup-") for name in names)
    return saved, len(names) - saved


def archives_size(instance_path: str) -> int:
    """How much space a server's backups and snapshots take, in the same folders as count_archives."""
    folders = {backups_dir(instance_path), os.path.join(instance_path, BACKUPS_DIR_NAME)}
    return sum(disk_space.files_size(folder, archives_in(folder)) for folder in folders)


def list_backups(instance_path: str) -> List[dict]:
    """The newest first. `on_start` marks those made because the server was about to start."""
    return [{**b, "on_start": b["name"].endswith("-start.zip")} for b in _list_archives(instance_path, "backup")]


def _read_manifest(zip_path: str) -> dict:
    try:
        with zipfile.ZipFile(zip_path, "r") as zipf:
            return json.loads(zipf.read(SNAPSHOT_MANIFEST))
    except Exception:
        return {}


def list_snapshots(instance_path: str) -> List[dict]:
    items = _list_archives(instance_path, "snapshot")
    for item in items:
        manifest = _read_manifest(os.path.join(backups_dir(instance_path), item["name"]))
        item["reason"] = manifest.get("reason") or "Before an update"
    return items


_archive_locks: Dict[str, threading.RLock] = {}
_archive_locks_guard = threading.Lock()


def archive_lock(instance_path: str) -> threading.RLock:
    """Held while an instance's worlds are archived or restored. Two archives at once would turn
    each other's saving pause off, and a restore would swap the world out from under one."""
    # The schedule and the API can name the same folder differently
    key = os.path.normcase(os.path.realpath(instance_path))
    with _archive_locks_guard:
        return _archive_locks.setdefault(key, threading.RLock())


def is_archiving(instance_path: str) -> bool:
    """Whether another thread is making or restoring an archive of this server."""
    lock = archive_lock(instance_path)
    if not lock.acquire(blocking=False):
        return True
    lock.release()
    return False


def _with_archive_lock(work):
    """Take the lock before looking at the worlds, so what's found is what gets archived or replaced."""
    @functools.wraps(work)
    def wrapper(instance_path: str, *args, **kwargs):
        with archive_lock(instance_path):
            return work(instance_path, *args, **kwargs)
    return wrapper


def _rcon(instance_path: str, command: str, expect: str = "") -> Optional[bool]:
    """Whether the server took the command, and answered with `expect` if given. None if it didn't
    answer in time and may still carry it out."""
    if pumpkin.runs_in(instance_path):
        try:
            ok, output = pumpkin.run_command(instance_path, command, until=expect, timeout=30)
        except TimeoutError:
            return None
        return ok and expect in output
    try:
        result = subprocess.run(
            instance_compose.command(instance_path, "exec", "-T", "mc", "rcon-cli", command),
            cwd=instance_path, capture_output=True, text=True, timeout=30,
        )
        return result.returncode == 0 and expect in result.stdout
    except subprocess.TimeoutExpired:
        return None
    except Exception:
        return False


def _new_archive_path(instance_path: str, kind: str, label: str = "") -> str:
    bdir = backups_dir(instance_path)
    os.makedirs(bdir, exist_ok=True)
    base = f"{kind}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    name = f"{base}{label}.zip"
    counter = 1
    while os.path.exists(os.path.join(bdir, name)):
        name = f"{base}-{counter}{label}.zip"
        counter += 1
    return os.path.join(bdir, name)


def _zip_tree(zipf: zipfile.ZipFile, data_dir: str, folder: str, relative_to: str, check: Callable[[], None]) -> None:
    safe_files.zip_tree(zipf, data_dir, folder, relative_to, skip=SKIPPED_FILES, check=check)


class CopyCancelled(Exception):
    pass


class NotSavedError(RuntimeError):
    pass


@contextlib.contextmanager
def _archive_lock_unless(instance_path: str, cancelled: Optional[threading.Event]) -> Iterator[None]:
    """Hold the archive lock, or raise CopyCancelled if `cancelled` is set before it's free."""
    lock = archive_lock(instance_path)
    while not lock.acquire(timeout=0.25):
        if cancelled and cancelled.is_set():
            raise CopyCancelled()
    try:
        if cancelled and cancelled.is_set():
            raise CopyCancelled()
        yield
    finally:
        lock.release()


@contextlib.contextmanager
def saving_paused(instance_path: str, cancelled: Optional[threading.Event] = None) -> Iterator[Callable[[], bool]]:
    """Keep a running server from writing its world while it is copied, and always let it go on after.

    Yields a function that says whether the server confirms that everything is on disk. A stopped
    server's files are left as they are. Holds the archive lock; raises CopyCancelled if `cancelled`
    is set while waiting for it."""
    with _archive_lock_unless(instance_path, cancelled):
        marker = os.path.join(instance_path, SAVING_MARKER)
        # An earlier copy may have paused saving and not been able to turn it back on
        still_paused = os.path.exists(marker)
        open(marker, "w").close()
        # "Saved the game", or "Saved the world" before Minecraft 1.13. Both fail harmlessly when the server is stopped. Bedrock servers have no RCON; they pause
        # saving through the console instead.
        java = _rcon(instance_path, "save-off")
        flushed = java and not (cancelled and cancelled.is_set()) and _rcon(instance_path, "save-all flush", expect="Saved the ")
        held = bedrock.hold_saving(instance_path) if java is False else False
        try:
            yield lambda: bool(flushed or held and bedrock.saving_finished(instance_path))
        finally:
            if java is False and held is False and not still_paused:
                _remove_marker(marker)
            else:
                _resume_saving(instance_path)


def require_saved(instance_path: str, is_saved: Callable[[], bool], is_idle: Callable[[str], bool]) -> None:
    """Raise NotSavedError if a running server's worlds may be incomplete on disk.

    `is_saved` comes from saving_paused. `is_idle` says whether a server is stopped or asleep."""
    if find_world_dirs(instance_path) and not is_idle(instance_path) and not is_saved():
        raise NotSavedError("The server didn't confirm that its world is saved. "
                            "If it's still starting, try again in a moment. Otherwise, stop it first.")


def _resume_saving(instance_path: str) -> bool:
    if not (_rcon(instance_path, "save-on") or bedrock.resume_saving(instance_path)):
        # run_due_backups tries again
        print(f"Couldn't turn saving back on for {os.path.basename(instance_path)} yet.")
        return False
    _remove_marker(os.path.join(instance_path, SAVING_MARKER))
    return True


def _remove_marker(marker: str) -> None:
    with contextlib.suppress(OSError):
        os.remove(marker)


def _resume_if_left_paused(instance_path: str, is_idle: Callable[[str], bool], is_stopped: Callable[[str], bool]) -> None:
    marker = os.path.join(instance_path, SAVING_MARKER)
    if not os.path.exists(marker):
        return
    if is_stopped(instance_path):
        # It saves again once it's started
        _remove_marker(marker)
    elif not is_idle(instance_path):
        # One that's asleep can't answer, and still doesn't save when it wakes up
        _resume_saving(instance_path)


# Zipping shrinks a world a little, but rarely to less than this. A world that might still fit is
# tried: disk_space.guard stops it before the disk is full.
SMALLEST_SHARE = 0.5


def _data_size(instance_path: str, folders: List[str], check: Callable[[], None] = lambda: None) -> int:
    """How big these folders in data/ are, without the files backups leave out."""
    data_dir = os.path.join(instance_path, "data")
    return sum(safe_files.tree_size(data_dir, os.path.join(data_dir, f), SKIPPED_FILES, check) for f in folders)


@_with_archive_lock
def _write_archive(instance_path: str, kind: str, size: int, fill: Callable[[zipfile.ZipFile, Callable[[], None]], None],
                   unneeded: Optional[Callable[[], bool]] = None, label: str = "",
                   cancelled: Optional[threading.Event] = None) -> Optional[dict]:
    """Write an archive via fill(zipf, check). If the server is running, flush and pause saving while copying.

    size is what goes in, before zipping, to tell if there's room. fill calls check all the time,
    which raises disk_space.NotEnoughSpace if the disk is getting full.

    `unneeded` is asked once a running server confirms it has saved everything. If it says so,
    nothing is written and the result is None. `label` goes at the end of the name. Raises CopyCancelled
    once `cancelled` is set."""
    with disk_space.guard(backups_dir(instance_path), f"the {kind}"):
        zip_path = _new_archive_path(instance_path, kind, label)
    tmp_path = zip_path + ".partial"
    try:
        with saving_paused(instance_path, cancelled) as is_saved:
            if unneeded and is_saved() and unneeded():
                return None
            disk_space.require(os.path.dirname(zip_path), size * SMALLEST_SHARE, f"the {kind}")
            with disk_space.guard(os.path.dirname(zip_path), f"the {kind}") as has_room, \
                    zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zipf:
                def check() -> None:
                    if cancelled and cancelled.is_set():
                        raise CopyCancelled()
                    has_room()

                fill(zipf, check)
        os.replace(tmp_path, zip_path)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

    stat = os.stat(zip_path)
    return {"name": os.path.basename(zip_path), "size": stat.st_size, "created": stat.st_mtime}


class NoWorldError(ValueError):
    pass


class IncompleteWorldError(ValueError):
    pass


def _linked_levels(data_dir: str) -> List[str]:
    """Each level.dat that's a link. Backups leave links out, and a world like that may not even count as one."""
    found = []
    for parent in ("", "worlds/"):
        folder = os.path.join(data_dir, parent)
        if os.path.isdir(folder) and safe_files.is_inside(data_dir, folder):
            found += [f"{parent}{e.name}/level.dat" for e in os.scandir(folder)
                      if e.is_dir(follow_symlinks=False) and os.path.islink(os.path.join(e.path, "level.dat"))]
    return sorted(found)


def _matches_newest_backup(instance_path: str, data_dir: str, worlds: List[str], check: Callable[[], None]) -> bool:
    try:
        newest = list_backups(instance_path)[0]["name"]
        with zipfile.ZipFile(os.path.join(backups_dir(instance_path), newest)) as zipf:
            return safe_files.trees_match_zip(
                zipf, data_dir, [os.path.join(data_dir, w) for w in worlds], data_dir, skip=SKIPPED_FILES, check=check)
    except CopyCancelled:
        raise
    except Exception:
        # No backup yet, or something can't be read. Making a backup will say what's wrong.
        return False


@_with_archive_lock
def create_backup(instance_path: str, skip_unchanged: bool = False, server_idle: bool = False, label: str = "",
                  cancelled: Optional[threading.Event] = None) -> Optional[dict]:
    """Zip all world folders.

    With skip_unchanged, returns None instead if the newest backup already holds the same files.
    server_idle says the server is stopped or asleep, so its files are complete as they are and
    there's no need to wake it for that check."""
    worlds = find_world_dirs(instance_path)
    if not worlds:
        raise NoWorldError("No world folders found to back up.")
    data_dir = os.path.join(instance_path, "data")

    # A Java world is a folder of its own, also if it's called worlds. Bedrock's are inside that one.
    whole_worlds = [w for w in worlds if os.path.isfile(os.path.join(data_dir, w, "level.dat"))]
    if "worlds" in worlds:
        whole_worlds += [f"worlds/{name}" for name in bedrock.world_names(data_dir)]

    linked = _linked_levels(data_dir)
    if linked:
        raise IncompleteWorldError(f"{linked[0]} is a link to another file, so its world can't be backed up.")

    def check_cancelled() -> None:
        if cancelled and cancelled.is_set():
            raise CopyCancelled()

    def unchanged() -> bool:
        return _matches_newest_backup(instance_path, data_dir, worlds, check_cancelled)

    if skip_unchanged and server_idle and unchanged():
        return None

    def fill(zipf: zipfile.ZipFile, check: Callable[[], None]) -> None:
        for world in worlds:
            _zip_tree(zipf, data_dir, os.path.join(data_dir, world), data_dir, check)
        # Links are left out. Without its level.dat a world is lost, so this may not replace a good backup.
        archived = set(zipf.namelist())
        for world in whole_worlds:
            if f"{world}/level.dat" not in archived:
                raise IncompleteWorldError(f"The level.dat of {world} can't be backed up. It may be a link to another file.")

    return _write_archive(instance_path, "backup", _data_size(instance_path, worlds, check_cancelled), fill,
                          unneeded=unchanged if skip_unchanged else None, label=label, cancelled=cancelled)


def back_up_now(instance_path: str, keep: int) -> dict:
    """The backup someone asked for. One at a time: two could each remove the other's as an old one."""
    with archive_lock(instance_path):
        backup = create_backup(instance_path)
        prune_backups(instance_path, keep, backup["name"])
    return backup


def back_up_before_start(instance_path: str, keep: int, is_stopped: Callable[[str], bool],
                         cancelled: Optional[threading.Event] = None) -> Optional[dict]:
    """The backup for a server that is about to start, while its files are complete as they are.

    Returns None if there's nothing to do: no world yet, a backup from the last few minutes or one of
    the same world, or a server that is up already. Raises CopyCancelled once `cancelled` is set."""
    with _archive_lock_unless(instance_path, cancelled):
        newest = list_backups(instance_path)
        if newest and 0 <= time.time() - newest[0]["created"] < START_MIN_INTERVAL:
            return None
        if not find_world_dirs(instance_path) or not is_stopped(instance_path):
            return None
        backup = create_backup(instance_path, skip_unchanged=True, server_idle=True, label="-start", cancelled=cancelled)
        if backup:
            prune_backups(instance_path, keep, backup["name"])
        return backup


@_with_archive_lock
def create_snapshot(instance_path: str, reason: str) -> dict:
    """Zip the worlds, mods/config/plugins folders, and server config, so the instance can be rolled back."""
    data_dir = os.path.join(instance_path, "data")
    worlds = find_world_dirs(instance_path)
    data_dirs = [d for d in SNAPSHOT_DATA_DIRS if os.path.isdir(os.path.join(data_dir, d))
                 and safe_files.is_inside(data_dir, os.path.join(data_dir, d))]
    files = [f for f in SNAPSHOT_FILES if os.path.isfile(os.path.join(instance_path, f))]
    manifest = {
        "reason": reason,
        "created": time.time(),
        "worlds": worlds,
        "data_dirs": data_dirs,
        "files": files,
    }

    def fill(zipf: zipfile.ZipFile, check: Callable[[], None]) -> None:
        for folder in worlds + data_dirs:
            _zip_tree(zipf, data_dir, os.path.join(data_dir, folder), instance_path, check)
        for file in files:
            root = data_dir if file.startswith("data/") else instance_path
            safe_files.zip_file(zipf, root, os.path.join(instance_path, file), file, check=check)
        zipf.writestr(SNAPSHOT_MANIFEST, json.dumps(manifest, indent=2))

    size = _data_size(instance_path, worlds + data_dirs) + disk_space.files_size(instance_path, files)
    snapshot = _write_archive(instance_path, "snapshot", size, fill)
    snapshot["reason"] = reason
    return snapshot


def recent_snapshot(instance_path: str, within_seconds: float = SNAPSHOT_MIN_INTERVAL) -> Optional[dict]:
    snapshots = list_snapshots(instance_path)
    if snapshots and time.time() - snapshots[0]["created"] < within_seconds:
        return snapshots[0]
    return None


def _prune(instance_path: str, items: List[dict], keep: int) -> None:
    for old in items[keep:]:
        try:
            os.remove(os.path.join(backups_dir(instance_path), old["name"]))
        except OSError as e:
            print(f"Failed to prune {old['name']}: {e}")


def prune_backups(instance_path: str, keep: int, made: str) -> None:
    """Keep the backup that was just made and the newest others. After the clock was set back, older ones
    can look newer than it."""
    _prune(instance_path, sorted(list_backups(instance_path), key=lambda b: b["name"] != made), keep)


def prune_snapshots(instance_path: str, keep: int) -> None:
    _prune(instance_path, _list_archives(instance_path, "snapshot"), keep)


def _check_members(members: List[str], base: str) -> None:
    for member in members:
        target = os.path.realpath(os.path.join(base, member))
        if not target.startswith(base + os.sep):
            raise ValueError("Backup contains an unsafe path.")


def _top_level(member: str, nested: str = "") -> str:
    """The folder or file a member belongs to, e.g. "data/world" for "data/world/level.dat" when nested is "data"."""
    parts = member.replace("\\", "/").strip("/").split("/")
    if nested and parts[0] == nested and len(parts) > 1:
        return f"{parts[0]}/{parts[1]}"
    return parts[0]


def _staged_restore(zipf: zipfile.ZipFile, members: List[str], base: str, replace: List[str]) -> None:
    """Extract members under base, replacing each path in replace (relative to base).

    Everything is extracted to a staging folder first, so a corrupt archive fails before
    anything live is touched. Current copies are then moved aside and only deleted once
    every staged path is in place; any failure along the way puts the old ones back.
    """
    os.makedirs(base, exist_ok=True)
    staging = tempfile.mkdtemp(prefix=".isopod-restore-", dir=base)
    aside = tempfile.mkdtemp(prefix=".isopod-previous-", dir=base)
    moved_aside: List[str] = []
    moved_in: List[str] = []
    try:
        zipf.extractall(staging, members=members)
        for rel in replace:
            live = os.path.join(base, rel)
            if os.path.lexists(live):
                os.makedirs(os.path.dirname(os.path.join(aside, rel)), exist_ok=True)
                os.replace(live, os.path.join(aside, rel))
                moved_aside.append(rel)
        for rel in replace:
            staged = os.path.join(staging, rel)
            if os.path.lexists(staged):
                os.makedirs(os.path.dirname(os.path.join(base, rel)), exist_ok=True)
                os.replace(staged, os.path.join(base, rel))
                moved_in.append(rel)
    except BaseException:
        for rel in moved_in:
            live = os.path.join(base, rel)
            if os.path.isdir(live) and not os.path.islink(live):
                shutil.rmtree(live, ignore_errors=True)
            else:
                try:
                    os.remove(live)
                except OSError:
                    pass
        for rel in moved_aside:
            os.replace(os.path.join(aside, rel), os.path.join(base, rel))
        # Only reached once everything is back; if a move above failed, the old copies stay in aside.
        shutil.rmtree(aside, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    shutil.rmtree(aside, ignore_errors=True)


@_with_archive_lock
def restore_snapshot(instance_path: str, name: str) -> List[str]:
    """Put the worlds, mod folders, and server config back as they were. Caller must ensure the server is stopped."""
    zip_path = backup_file_path(instance_path, name)
    base = os.path.realpath(instance_path)
    with zipfile.ZipFile(zip_path, "r") as zipf:
        try:
            manifest = json.loads(zipf.read(SNAPSHOT_MANIFEST))
        except (KeyError, ValueError):
            raise ValueError("Snapshot is missing its manifest.")
        members = [m for m in zipf.namelist() if m != SNAPSHOT_MANIFEST]
        _check_members(members, base)
        # Replace every snapshot-managed folder, so mods added after the snapshot don't linger.
        replace = set()
        for folder in set(manifest.get("worlds", [])) | set(SNAPSHOT_DATA_DIRS):
            if not folder or "/" in folder or "\\" in folder or folder in (".", ".."):
                continue
            replace.add(f"data/{folder}")
        replace.update(_top_level(m, "data") for m in members if m.strip("/"))
        _staged_restore(zipf, members, base, sorted(replace))
    return list(manifest.get("worlds", [])) + list(manifest.get("data_dirs", [])) + list(manifest.get("files", []))


@_with_archive_lock
def restore_backup(instance_path: str, name: str) -> List[str]:
    """Replace the world folders contained in the backup. Caller must ensure the server is stopped."""
    if name.startswith("snapshot-"):
        return restore_snapshot(instance_path, name)
    zip_path = backup_file_path(instance_path, name)
    data_dir = os.path.realpath(os.path.join(instance_path, "data"))
    with zipfile.ZipFile(zip_path, "r") as zipf:
        members = zipf.namelist()
        worlds = sorted({_top_level(m) for m in members if m.strip("/")})
        _check_members(members, data_dir)
        _staged_restore(zipf, members, data_dir, worlds)
    return worlds


# Last scheduled attempt per instance path, so a failing instance isn't retried every tick.
_last_attempt: Dict[str, float] = {}


def last_scheduled(meta: dict) -> Optional[dict]:
    """How the last scheduled backup went: its time and a result, which is "created", "unchanged",
    "failed" (with an error) or "no_world" (the server hasn't made one yet)."""
    status = meta.get(STATUS_KEY)
    return status if isinstance(status, dict) else None


def current_failure(meta: dict) -> Optional[dict]:
    """The latest failed scheduled backup, or one before a start, to warn about, or None. A later
    backup that works settles it."""
    settings = get_settings(meta)
    failed = [{"time": status.get("time"), "error": status.get("error"), "on_start": key == START_STATUS_KEY}
              for key, status in _unsettled(meta).items()
              if settings["on_start" if key == START_STATUS_KEY else "enabled"]]
    return max(failed, key=lambda f: f["time"] or 0, default=None)


def _unsettled(meta: dict) -> Dict[str, dict]:
    statuses = {key: meta.get(key) for key in (STATUS_KEY, START_STATUS_KEY)}
    return {key: status for key, status in statuses.items()
            if isinstance(status, dict) and status.get("result") == "failed" and not status.get("settled")}


def settle_failure(meta: dict) -> Optional[dict]:
    """The metadata change for a backup that worked, or None if there's no failure to settle."""
    return {key: {**status, "settled": True} for key, status in _unsettled(meta).items()} or None


def error_text(error: Exception) -> str:
    if isinstance(error, OSError) and error.strerror:
        return f"{error.strerror}: {error.filename}" if error.filename else error.strerror
    return str(error) or type(error).__name__


def _run_if_due(path: str, meta: dict, save_meta: Callable[[str, dict], None], is_idle: Callable[[str], bool]) -> None:
    """Caller holds the instance's archive lock."""
    settings = get_settings(meta)
    if not settings["enabled"]:
        return
    name = os.path.basename(path)
    now = time.time()
    previous = last_scheduled(meta) or {}
    interval = settings["interval_hours"] * 3600
    # An unchanged world leaves no newer backup to go by, so its check counts, also after a restart
    checked = previous.get("time", 0) if previous.get("result") == "unchanged" else 0
    if now - max(_last_attempt.get(path, 0), checked) < interval:
        return
    status = {"time": now, "result": "created"}
    try:
        existing = list_backups(path)
        if existing and now - existing[0]["created"] < interval:
            return
        if not existing and not find_world_dirs(path):
            # Not a failure, and the first backup shouldn't have to wait another interval
            if previous.get("result") != "no_world":
                save_meta(path, {STATUS_KEY: {"time": now, "result": "no_world"}})
            return
        _last_attempt[path] = now
        backup = create_backup(path, skip_unchanged=True, server_idle=is_idle(path))
        if backup:
            print(f"Scheduled backup created for {name}: {backup['name']}")
            prune_backups(path, settings["keep"], backup["name"])
        else:
            status["result"] = "unchanged"
    except Exception as e:
        _last_attempt[path] = now
        print(f"Scheduled backup failed for {name}: {e}")
        status = {"time": now, "result": "failed", "error": error_text(e)}
    settled = settle_failure(meta) if status["result"] == "created" else None
    save_meta(path, {**(settled or {}), STATUS_KEY: status})


def run_due_backups(servers_dir: str, get_meta: Callable[[str], Dict], save_meta: Callable[[str, dict], None],
                    is_idle: Callable[[str], bool], is_stopped: Callable[[str], bool],
                    is_busy: Callable[[str], bool]) -> None:
    """Back up every instance whose schedule is enabled and whose newest backup is older than its interval,
    unless its world is the same as in that backup. Also turns saving back on where that was missed.

    `is_idle` tells whether a server is certainly stopped or asleep, `is_stopped` whether it's stopped. One that `is_busy`, for example
    starting or being restored, or that is being archived already, gets its turn in a later run."""
    if not os.path.isdir(servers_dir):
        return
    for entry in os.scandir(servers_dir):
        if not entry.is_dir() or not os.path.exists(os.path.join(entry.path, "docker-compose.yml")):
            continue
        lock = archive_lock(entry.path)
        if not lock.acquire(blocking=False):
            continue
        try:
            if not is_busy(entry.path):
                _resume_if_left_paused(entry.path, is_idle, is_stopped)
                _run_if_due(entry.path, get_meta(entry.path), save_meta, is_idle)
        except Exception as e:
            print(f"Couldn't check the backup schedule of {entry.name}: {e}")
        finally:
            lock.release()
