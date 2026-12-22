"""Deleted servers, kept for a while so that a wrong click can be undone (#323).

Deleting a server moves its folder to <servers>/.isopod-trash/<token>/server, which takes no time or
space, and entry.json next to it says what it was. Backups in the server's folder go along. Backups in
a global backup folder are moved to a folder next to theirs, so a new server with the same name doesn't
get them.

Isopod can be stopped at any point, so what's on disk says what's left to do:
- entry.json became removing.json: it's being removed for good, which can only go on.
- `server` is there: it's deleted, and can be restored.
- `server` isn't there: the server is at its place, under the entry's "home". Backups that are still
  here belong to it, and `settle` gives them back.
So the backups go before the server when deleting, and after it when restoring.
"""
import contextlib
import errno
import json
import os
import re
import secrets
import shutil
import threading
import time
from typing import Callable, Dict, Iterator, List, Optional

from . import backups

TRASH_DIR = ".isopod-trash"
KEEP_DAYS = 7
TOKEN_RE = re.compile(r"[0-9a-f]{16}")
ENTRY = "entry.json"
REMOVING = "removing.json"
# In front of the folder with a deleted server's backups, in the global backup folder
_BACKUPS_PREFIX = ".isopod-trash-"

_busy: set = set()
_busy_guard = threading.Lock()


class TrashError(Exception):
    """Something the user should read."""


class NotFound(TrashError):
    pass


class Busy(TrashError):
    pass


def _entry_dir(servers_dir: str, token: str) -> str:
    if not TOKEN_RE.fullmatch(token):
        raise NotFound("This deleted server isn't there any more.")
    return os.path.join(servers_dir, TRASH_DIR, token)


@contextlib.contextmanager
def _claim(token: str) -> Iterator[None]:
    """One restore or removal of a deleted server at a time."""
    with _busy_guard:
        if token in _busy:
            raise Busy("This server is being restored or removed already.")
        _busy.add(token)
    try:
        yield
    finally:
        with _busy_guard:
            _busy.discard(token)


def _read(folder: str) -> Optional[dict]:
    for name in (REMOVING, ENTRY):
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                entry = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(entry, dict) and isinstance(entry.get("id"), str):
            return {**entry, "removing": name == REMOVING}
    return None


def _write(folder: str, entry: dict) -> None:
    path = os.path.join(folder, REMOVING if entry.get("removing") else ENTRY)
    with open(path + ".new", "w", encoding="utf-8") as f:
        json.dump(entry, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + ".new", path)


def _forget(folder: str) -> None:
    """Remove an entry that has nothing left in it. Never removes a server: rmdir needs an empty folder."""
    for name in (ENTRY, ENTRY + ".new", REMOVING, REMOVING + ".new"):
        with contextlib.suppress(FileNotFoundError):
            os.remove(os.path.join(folder, name))
    os.rmdir(folder)


def _reason(error: OSError) -> str:
    return error.strerror or str(error)


def _size(folder: str) -> int:
    total = 0
    for root, _dirs, files in os.walk(folder):
        for name in files:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(root, name)).st_size
    return total


def _move_archive(source: str, folder: str) -> None:
    """Move a backup into a folder, without replacing one that's there."""
    name = os.path.basename(source)
    base = re.match(r"[a-z]+-\d{8}-\d{6}", name).group()
    counter = 1
    while os.path.lexists(os.path.join(folder, name)):
        name = f"{base}-{counter}.zip"
        counter += 1
    target = os.path.join(folder, name)
    try:
        os.rename(source, target)
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
        # The backup folder was changed to one on another disk meanwhile
        try:
            shutil.copy2(source, target + ".partial")
            os.replace(target + ".partial", target)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.remove(target + ".partial")
        os.remove(source)


def _give_back(servers_dir: str, folder: str, entry: dict) -> None:
    """Move the backups in an entry to the server they belong to, and forget the entry."""
    kept = entry.get("backups_path")
    if kept and os.path.isdir(kept):
        home = os.path.join(servers_dir, entry["home"])
        archives = backups.archives_in(kept)
        if archives and not os.path.isdir(home):
            raise TrashError(f"The server {entry['home']} isn't there any more. Its backups are in {kept}.")
        lock = backups.archive_lock(home)
        if not lock.acquire(blocking=False):
            raise Busy("A backup of this server is being made. Try again when it's done.")
        try:
            target = backups.backups_dir(home)
            if archives:
                os.makedirs(target, exist_ok=True)
            for name in archives:
                _move_archive(os.path.join(kept, name), target)
            os.rmdir(kept)
        except OSError as e:
            raise TrashError(f"The backups of {entry['home']} couldn't be moved back ({_reason(e)}). They're in {kept}.") from e
        finally:
            lock.release()
    _forget(folder)


def put(servers_dir: str, instance_path: str) -> str:
    """Move a stopped server here and return its token.

    If that fails, the server is where it was. The caller holds its archive lock."""
    token = secrets.token_hex(8)
    folder = _entry_dir(servers_dir, token)
    server_id = os.path.basename(instance_path)
    stored = backups.backups_dir(instance_path)
    archives, inside = [], os.path.realpath(instance_path) + os.sep
    if stored != os.path.join(instance_path, backups.BACKUPS_DIR_NAME):
        if (os.path.realpath(os.path.dirname(stored)) + os.sep).startswith(inside):
            raise TrashError("The global backup folder is inside this server's folder, so other servers' backups would go too. "
                             "Choose another backup folder in Settings first.")
        # Only what Isopod made. The folder is the user's, and can hold anything else.
        archives = backups.archives_in(stored)
    entry = {"id": server_id, "home": server_id, "deleted_at": time.time(), "backups": sum(backups.count_archives(instance_path)),
             "backups_path": os.path.join(os.path.dirname(stored), _BACKUPS_PREFIX + token) if archives else None}
    with _claim(token):
        os.makedirs(folder)
        try:
            # First, so that there's never a folder here that nobody knows the name of
            _write(folder, entry)
            if archives:
                os.mkdir(entry["backups_path"])
                for name in archives:
                    os.rename(os.path.join(stored, name), os.path.join(entry["backups_path"], name))
            os.rename(instance_path, os.path.join(folder, "server"))
        except OSError as e:
            try:
                _give_back(servers_dir, folder, entry)
            except (TrashError, OSError) as left:
                print(f"Couldn't undo deleting {server_id}: {left}")
                if archives:
                    raise TrashError(f"Couldn't move the server's folder ({_reason(e)}). The server is still there, but some of its "
                                     f"backups may be in {entry['backups_path']}. Isopod keeps trying to move them back.") from e
            raise
        if archives:
            # Stays if there's something else in it
            with contextlib.suppress(OSError):
                os.rmdir(stored)
    return token


def _problem(folder: str, entry: dict) -> Optional[str]:
    """Why this isn't just a deleted server that can be restored."""
    if entry["removing"]:
        return entry.get("error") or "Removing it didn't finish."
    if not os.path.isdir(os.path.join(folder, "server")):
        return f"The server is at its place, but its backups weren't moved back yet. They're in {entry['backups_path']}."
    return None


def entries(servers_dir: str) -> List[dict]:
    """The deleted servers, the latest first."""
    root = os.path.join(servers_dir, TRASH_DIR)
    found = []
    with contextlib.suppress(FileNotFoundError):
        for token in os.listdir(root):
            folder = os.path.join(root, token)
            entry = _read(folder) if TOKEN_RE.fullmatch(token) else None
            if entry is None:
                continue
            kept = entry.get("backups_path")
            here = os.path.isdir(os.path.join(folder, "server"))
            only_backups = not here and not entry["removing"]
            # One that's being deleted or restored right now has its server elsewhere too
            if only_backups and (token in _busy or not (kept and os.path.isdir(kept))):
                continue
            found.append({
                "token": token, "id": entry["id"], "deleted_at": entry["deleted_at"], "backups": entry["backups"],
                "removed_at": entry["deleted_at"] + KEEP_DAYS * 86400,
                "size": _size(os.path.join(folder, "server")) + (_size(kept) if kept else 0),
                "restorable": not entry["removing"],
                "error": None if token in _busy else _problem(folder, entry),
            })
    return sorted(found, key=lambda e: e["deleted_at"], reverse=True)


def restore(servers_dir: str, token: str, place: Callable[[str, str, Callable[[str], None]], None]) -> str:
    """Bring a deleted server back and return its id.

    `place(folder, id, going_to)` moves the folder to its place, under the old id if that's free. It calls
    `going_to` with the id it chose right before it does."""
    folder = _entry_dir(servers_dir, token)
    with _claim(token):
        entry = _read(folder)
        if entry is None:
            raise NotFound("This deleted server isn't there any more.")
        if entry["removing"]:
            raise TrashError("Parts of this server are removed already, so it can't be restored.")

        def going_to(server_id: str) -> None:
            entry["home"] = server_id
            _write(folder, entry)
        server = os.path.join(folder, "server")
        if os.path.isdir(server):
            place(server, entry["id"], going_to)
        try:
            _give_back(servers_dir, folder, entry)
        except TrashError as e:
            raise type(e)(f"The server is back. {e}") from e
        except OSError as e:
            # Nothing is in it any more, and `settle` tidies up
            print(f"Couldn't remove {folder}: {e}")
        return entry["home"]


def remove(servers_dir: str, token: str) -> None:
    """Remove a deleted server for good. A TrashError says what couldn't be removed."""
    folder = _entry_dir(servers_dir, token)
    with _claim(token):
        entry = _read(folder)
        if entry is None:
            raise NotFound("This deleted server isn't there any more.")
        if not entry["removing"]:
            # Said before anything is gone, in case Isopod is stopped in the middle. Renaming works on a full disk too.
            try:
                os.replace(os.path.join(folder, ENTRY), os.path.join(folder, REMOVING))
            except OSError as e:
                raise TrashError(f"Couldn't start removing it: {_reason(e)}.") from e
            entry["removing"] = True
        failed: Dict[str, str] = {}
        where = {os.path.join(folder, "server"): ""}
        if entry.get("backups_path"):
            where[entry["backups_path"]] = "backups"
        for start, label in where.items():
            def note(_function, path, error, start=start, label=label):
                # A folder that isn't empty only repeats what's wrong inside it
                if not isinstance(error, FileNotFoundError) and not (os.path.isdir(path) and failed):
                    failed[os.path.join(label, os.path.relpath(path, start))] = getattr(error, "strerror", None) or str(error)
            shutil.rmtree(start, onexc=note)
        left = [start for start in where if os.path.lexists(start)]
        if left:
            names = [f"{name} ({reason})" for name, reason in failed.items()] or left
            more = f" and {len(names) - 3} more" if len(names) > 3 else ""
            entry["error"] = f"Couldn't remove {', '.join(names[:3])}{more}."
            with contextlib.suppress(OSError):
                _write(folder, entry)
            raise TrashError(entry["error"])
        shutil.rmtree(folder, ignore_errors=True)


def settle(servers_dir: str, now: Optional[float] = None) -> None:
    """Finish what Isopod was stopped in the middle of, and remove the servers whose time is up."""
    root = os.path.join(servers_dir, TRASH_DIR)
    if not os.path.isdir(root):
        return
    now = time.time() if now is None else now
    for token in os.listdir(root):
        folder = os.path.join(root, token)
        entry = _read(folder) if TOKEN_RE.fullmatch(token) else None
        if entry is None:
            continue
        try:
            if not entry["removing"] and not os.path.isdir(os.path.join(folder, "server")):
                with _claim(token):
                    # Again, because a delete or restore may have ended just now
                    entry = _read(folder)
                    if entry and not entry["removing"] and not os.path.isdir(os.path.join(folder, "server")):
                        _give_back(servers_dir, folder, entry)
            # One that couldn't be removed is left to the user, instead of failing every minute
            elif not entry.get("error") and (entry["removing"] or now - entry["deleted_at"] > KEEP_DAYS * 86400):
                remove(servers_dir, token)
                print(f"Removed the deleted server {entry['id']}.")
        except Busy:
            pass
        except (TrashError, OSError) as e:
            print(f"Couldn't finish with the deleted server {entry['id']}: {e}")
