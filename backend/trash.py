"""Deleted servers, kept for a while so that a wrong click can be undone (#323).

Deleting a server moves its folder to <servers>/.isopod-trash/<token>/server, which takes no time or
space, and entry.json next to it says what it was. Backups in the server's folder go along. Backups in
a global backup folder are renamed where they are, so a new server with the same name doesn't get them.

Removing one for good starts the same way, so a server is never half deleted: what can't be removed
stays listed here, with the reason.
"""
import contextlib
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
# In front of a deleted server's folder in the global backup folder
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
    try:
        with open(os.path.join(folder, "entry.json"), encoding="utf-8") as f:
            entry = json.load(f)
        return entry if isinstance(entry, dict) and isinstance(entry.get("id"), str) else None
    except (OSError, ValueError):
        return None


def _write(folder: str, entry: dict) -> None:
    path = os.path.join(folder, "entry.json")
    with open(path + ".new", "w", encoding="utf-8") as f:
        json.dump(entry, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + ".new", path)


def _size(folder: str) -> int:
    total = 0
    for root, _dirs, files in os.walk(folder):
        for name in files:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(root, name)).st_size
    return total


def put(servers_dir: str, instance_path: str) -> str:
    """Move a stopped server here and return its token. If that fails, the server is as it was."""
    token = secrets.token_hex(8)
    folder = _entry_dir(servers_dir, token)
    os.makedirs(folder)
    stored = backups.backups_dir(instance_path)
    count = len(backups.list_backups(instance_path)) + len(backups.list_snapshots(instance_path))
    entry = {"id": os.path.basename(instance_path), "deleted_at": time.time(), "backups": count, "backups_path": None}
    elsewhere = not stored.startswith(instance_path + os.sep) and os.path.isdir(stored)
    if elsewhere:
        entry["backups_path"] = os.path.join(os.path.dirname(stored), _BACKUPS_PREFIX + token)
    server = os.path.join(folder, "server")
    try:
        # First, so that there's never a folder here that nobody knows the name of
        _write(folder, entry)
        os.rename(instance_path, server)
        try:
            if elsewhere:
                os.rename(stored, entry["backups_path"])
        except OSError:
            os.rename(server, instance_path)
            raise
    except OSError:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return token


def _unfinished(entry: dict) -> Optional[str]:
    """Why a server whose removal was started is still here."""
    return entry.get("error") or ("Removing it didn't finish." if entry.get("removing") else None)


def entries(servers_dir: str) -> List[dict]:
    """The deleted servers, the latest first."""
    root = os.path.join(servers_dir, TRASH_DIR)
    found = []
    with contextlib.suppress(FileNotFoundError):
        for token in os.listdir(root):
            entry = _read(os.path.join(root, token)) if TOKEN_RE.fullmatch(token) else None
            # Without its folder, Isopod was stopped before the server was moved
            if entry and (_unfinished(entry) or os.path.isdir(os.path.join(root, token, "server"))):
                size = _size(os.path.join(root, token, "server"))
                if entry.get("backups_path"):
                    size += _size(entry["backups_path"])
                found.append({
                    "token": token, "id": entry["id"], "deleted_at": entry["deleted_at"], "backups": entry["backups"],
                    "removed_at": entry["deleted_at"] + KEEP_DAYS * 86400, "size": size,
                    "error": None if token in _busy else _unfinished(entry),
                })
    return sorted(found, key=lambda e: e["deleted_at"], reverse=True)


def restore(servers_dir: str, token: str, place: Callable[[str, str], str]) -> str:
    """Bring a deleted server back and return its id.

    `place(folder, id)` moves the folder to its place, under the old id if that's free, and returns
    its new path."""
    folder = _entry_dir(servers_dir, token)
    with _claim(token):
        entry = _read(folder)
        if entry is None:
            raise NotFound("This deleted server isn't there any more.")
        if _unfinished(entry):
            raise TrashError("Parts of this server are removed already, so it can't be restored.")
        path = place(os.path.join(folder, "server"), entry["id"])
        kept = entry.get("backups_path")
        if kept and os.path.isdir(kept):
            target = backups.backups_dir(path)
            try:
                if os.path.exists(target):
                    raise FileExistsError(f"{target} exists")
                os.makedirs(os.path.dirname(target), exist_ok=True)
                shutil.move(kept, target)
            except OSError as e:
                # The server is back. Its backups stay where they are rather than being removed with the entry.
                print(f"Couldn't move the backups of {entry['id']} back from {kept}: {e}")
                raise TrashError(f"The server is back, but its backups couldn't be moved. They're in {kept}.") from e
            finally:
                shutil.rmtree(folder, ignore_errors=True)
        else:
            shutil.rmtree(folder, ignore_errors=True)
        return os.path.basename(path)


def remove(servers_dir: str, token: str) -> None:
    """Remove a deleted server for good. A TrashError says what couldn't be removed."""
    folder = _entry_dir(servers_dir, token)
    with _claim(token):
        entry = _read(folder)
        if entry is None:
            raise NotFound("This deleted server isn't there any more.")
        failed: Dict[str, str] = {}
        where = {os.path.join(folder, "server"): ""}
        if entry.get("backups_path"):
            where[entry["backups_path"]] = "backups"
        # Said before anything is gone, in case Isopod is stopped in the middle
        entry.update(removing=True, error=None)
        _write(folder, entry)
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
            _write(folder, entry)
            raise TrashError(entry["error"])
        shutil.rmtree(folder, ignore_errors=True)


def remove_expired(servers_dir: str) -> None:
    root = os.path.join(servers_dir, TRASH_DIR)
    if not os.path.isdir(root):
        return
    for token in os.listdir(root):
        entry = _read(os.path.join(root, token)) if TOKEN_RE.fullmatch(token) else None
        # One that couldn't be removed is left to the user, instead of failing every minute
        if entry and not entry.get("error") and time.time() - entry["deleted_at"] > KEEP_DAYS * 86400:
            try:
                remove(servers_dir, token)
                print(f"Removed {entry['id']}, which was deleted {KEEP_DAYS} days ago.")
            except TrashError as e:
                print(f"Couldn't remove the deleted server {entry['id']}: {e}")
