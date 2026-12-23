"""Deleted servers, kept for a while so that a wrong click can be undone (#323).

Deleting a server moves its folder to <servers>/.isopod-trash/<token>/server, which takes no time or
space, and entry.json next to it says what it was. Backups in the server's folder go along. Backups in
a global backup folder are moved to a folder next to theirs, so a new server with the same name doesn't
get them.

Isopod can be stopped at any point, so what's on disk says what's left to do:
- entry.json became removing.json: it's being removed for good, which can only go on.
- `server` is there: it's deleted, and can be restored.
- `server` isn't there: the server is at its place. Backups that are still here belong to it, and
  `settle` gives them back. The server is the one with this entry's marker file in it, whatever its
  name is by then.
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
# In front of the token in the name of the marker file. Not the same as above: the global backup
# folder can be next to the servers.
MARKER_PREFIX = ".isopod-backups-in-"
# How long a restore waits for a backup or rename of the server to end
WAIT = 30

_busy: set = set()
_busy_guard = threading.Lock()


class TrashError(Exception):
    """Something the user should read."""


class NotFound(TrashError):
    pass


class Busy(TrashError):
    pass


def _entry_dir(servers_dir: str, token: str) -> str:
    """The folder of an entry. Its name is the token, checked, so take that instead of what was asked for."""
    root = os.path.realpath(os.path.join(servers_dir, TRASH_DIR))
    path = os.path.realpath(os.path.join(root, token))
    # The containment check is also what CodeQL recognizes as a path-injection sanitizer
    if not TOKEN_RE.fullmatch(token) or not path.startswith(root + os.sep):
        raise NotFound("This deleted server isn't there any more.")
    return path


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


def _tidy(remove: Callable[[str], None], path: str) -> None:
    with contextlib.suppress(OSError):
        remove(path)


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


def _home(servers_dir: str, token: str) -> Optional[str]:
    """The folder of the server that the backups in an entry belong to."""
    for server in os.scandir(servers_dir):
        if os.path.isfile(os.path.join(server.path, MARKER_PREFIX + token)):
            return server.path
    return None


def server_around(servers_dir: str, folder: str) -> Optional[str]:
    """The id of the server that a folder is in, if any."""
    first = os.path.relpath(os.path.realpath(folder), os.path.realpath(servers_dir)).split(os.sep)[0]
    for server in os.scandir(servers_dir):
        if server.name == first and os.path.exists(os.path.join(server.path, "docker-compose.yml")):
            return server.name
    return None


def check_backup_folder(servers_dir: str) -> None:
    """Raise a TrashError if backups can't be moved safely from or to the global backup folder."""
    root = backups.backup_root()
    # The server could put links there that lead anywhere, and all backups would go when it's deleted
    around = root and server_around(servers_dir, root)
    if around:
        raise TrashError(f"The global backup folder is inside the server {around}. Choose another one in Settings first.")
    if root and not os.path.isdir(root):
        # A server's backups would look like there are none, and come up again when the disk is back
        raise TrashError(f"The global backup folder {root} can't be found, so this server's backups can't be either. "
                         "Connect it, or choose another one in Settings.")


def _give_back(servers_dir: str, token: str, entry: dict, wait: float = 0) -> Optional[str]:
    """Move the backups in an entry to the server they belong to, and forget the entry.

    Returns the server's id if it had backups here. A TrashError means that some may still be here."""
    folder = _entry_dir(servers_dir, token)
    kept, home = entry.get("backups_path"), None
    if kept:
        try:
            archives = sorted(name for name in os.listdir(kept) if backups.ARCHIVE_NAME_RE.match(name))
        except OSError as e:
            raise TrashError(f"Its backups can't be reached in {kept} ({_reason(e)}).") from e
        home = _home(servers_dir, token)
        if archives:
            if home is None:
                raise TrashError(f"Its backups are in {kept}, but the server they belong to isn't there any more.")
            check_backup_folder(servers_dir)
            lock = backups.archive_lock(home)
            if not lock.acquire(timeout=wait):
                raise Busy("Its backups weren't moved back yet, because the server is being backed up or renamed. Try again when that's done.")
            try:
                if _home(servers_dir, token) != home:
                    raise Busy("Its backups weren't moved back yet, because the server was renamed or deleted. Try again.")
                target = backups.backups_dir(home)
                os.makedirs(target, exist_ok=True)
                for name in archives:
                    _move_archive(os.path.join(kept, name), target)
            except OSError as e:
                raise TrashError(f"Its backups couldn't be moved back ({_reason(e)}). They're in {kept}.") from e
            finally:
                lock.release()
    # Nothing is here any more. Without its entry, what's left to tidy up means nothing.
    with contextlib.suppress(FileNotFoundError):
        os.remove(os.path.join(folder, ENTRY))
    if kept:
        _tidy(os.rmdir, kept)
    if home:
        _tidy(os.remove, os.path.join(home, MARKER_PREFIX + token))
    _tidy(os.remove, os.path.join(folder, ENTRY + ".new"))
    # Never removes a server, because the folder has to be empty
    _tidy(os.rmdir, folder)
    return home and os.path.basename(home)


def put(servers_dir: str, instance_path: str, name: Optional[str] = None) -> str:
    """Move a stopped server here and return its token.

    If that fails, the server is where it was. The caller holds its archive lock."""
    token = secrets.token_hex(8)
    folder = _entry_dir(servers_dir, token)
    server_id = os.path.basename(instance_path)
    stored = backups.backups_dir(instance_path)
    archives: List[str] = []
    if stored != os.path.join(instance_path, backups.BACKUPS_DIR_NAME):
        check_backup_folder(servers_dir)
        # Only what Isopod made. The folder is the user's, and can hold anything else.
        archives = backups.archives_in(stored)
    kept = os.path.join(os.path.dirname(stored), _BACKUPS_PREFIX + token) if archives else None
    entry = {"id": server_id, "name": name, "deleted_at": time.time(), "backups": sum(backups.count_archives(instance_path)), "backups_path": kept}
    with _claim(token):
        try:
            os.makedirs(folder)
            if kept:
                os.mkdir(kept)
            # Before anything is moved, so that it's always known whose it is
            _write(folder, entry)
            if kept:
                open(os.path.join(instance_path, MARKER_PREFIX + token), "w").close()
                for name in archives:
                    os.rename(os.path.join(stored, name), os.path.join(kept, name))
            os.rename(instance_path, os.path.join(folder, "server"))
        except OSError as e:
            try:
                _give_back(servers_dir, token, entry)
            except (TrashError, OSError) as left:
                print(f"Couldn't undo deleting {server_id}: {left}")
                if kept and os.path.isdir(kept):
                    raise TrashError(f"Couldn't move the server's folder ({_reason(e)}). The server is still there, but some of its "
                                     f"backups may be in {kept}. Isopod keeps trying to move them back.") from e
            raise
        if kept:
            # Stays if there's something else in it
            _tidy(os.rmdir, stored)
    return token


def _problem(folder: str, entry: dict) -> Optional[str]:
    """Why this isn't just a deleted server that can be restored."""
    if entry["removing"]:
        return entry.get("error") or "Removing it didn't finish."
    if not os.path.isdir(os.path.join(folder, "server")):
        return f"The server isn't deleted, but its backups weren't moved back yet. They're in {entry['backups_path']}."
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
            # Its server is at its place. That's so while it's being deleted or restored, too.
            if not here and not entry["removing"] and (token in _busy or not kept):
                continue
            found.append({
                "token": token, "id": entry["id"], "name": entry.get("name"), "deleted_at": entry["deleted_at"], "backups": entry["backups"],
                "removed_at": entry["deleted_at"] + KEEP_DAYS * 86400,
                "size": _size(os.path.join(folder, "server")) + (_size(kept) if kept else 0),
                "restorable": not entry["removing"],
                "error": None if token in _busy else _problem(folder, entry),
            })
    return sorted(found, key=lambda e: e["deleted_at"], reverse=True)


def restore(servers_dir: str, token: str, place: Callable[[str, str], str]) -> str:
    """Bring a deleted server back and return its id.

    `place(folder, id)` moves the folder to its place, under the old id if that's free, and returns its new id."""
    folder = _entry_dir(servers_dir, token)
    token = os.path.basename(folder)
    with _claim(token):
        entry = _read(folder)
        if entry is None:
            raise NotFound("This deleted server isn't there any more.")
        if entry["removing"]:
            raise TrashError("Parts of this server are removed already, so it can't be restored.")
        server, placed = os.path.join(folder, "server"), None
        if os.path.isdir(server):
            placed = place(server, entry["id"])
        try:
            home = _give_back(servers_dir, token, entry, WAIT)
        except TrashError as e:
            raise type(e)(f"The server is back. {e}" if placed else str(e)) from e
        except OSError as e:
            # Nothing is in it any more, and `settle` tidies up
            print(f"Couldn't remove {folder}: {e}")
            home = None
        return placed or home or entry["id"]


def remove(servers_dir: str, token: str) -> None:
    """Remove a deleted server for good. A TrashError says what couldn't be removed."""
    folder = _entry_dir(servers_dir, token)
    token = os.path.basename(folder)
    with _claim(token):
        entry = _read(folder)
        if entry is None:
            raise NotFound("This deleted server isn't there any more.")
        _remove(folder, entry)


def _remove(folder: str, entry: dict) -> None:
    if not entry["removing"]:
        # Said before anything is gone, in case Isopod is stopped in the middle. Renaming works on a full disk too.
        try:
            os.replace(os.path.join(folder, ENTRY), os.path.join(folder, REMOVING))
        except OSError as e:
            raise TrashError(f"Couldn't start removing it: {_reason(e)}.") from e
        entry["removing"] = True
    failed: Dict[str, str] = {}
    server, kept = os.path.join(folder, "server"), entry.get("backups_path")
    # Perhaps on a disk that isn't connected. Said once, in case it's gone for good.
    unreachable = kept and not os.path.lexists(kept) and not entry.get("unreachable")
    for start, label in ((server, ""), (kept, "backups")):
        def note(_function, path, error, start=start, label=label):
            # A folder that isn't empty only repeats what's wrong inside it
            if not isinstance(error, FileNotFoundError) and not (os.path.isdir(path) and failed):
                failed[os.path.join(label, os.path.relpath(path, start))] = getattr(error, "strerror", None) or str(error)
        if start:
            shutil.rmtree(start, onexc=note)
    left = [start for start in (server, kept) if start and os.path.lexists(start)]
    if not left and not unreachable:
        shutil.rmtree(folder, ignore_errors=True)
        return
    problems = []
    if left:
        names = [f"{name} ({reason})" for name, reason in failed.items()] or left
        more = f" and {len(names) - 3} more" if len(names) > 3 else ""
        problems.append(f"Couldn't remove {', '.join(names[:3])}{more}.")
    if unreachable:
        entry["unreachable"] = True
        problems.append(f"Its backups in {kept} can't be reached. Connect that folder and try again, or try again without it to take this off the list.")
    elif kept not in left:
        entry["backups_path"] = None
    entry["error"] = " ".join(problems)
    with contextlib.suppress(OSError):
        _write(folder, entry)
    raise TrashError(entry["error"])


def settle(servers_dir: str, now: Optional[float] = None, removing: bool = True) -> None:
    """Finish what Isopod was stopped in the middle of, and remove the servers whose time is up.

    Without `removing`, only give backups back, which is quick."""
    root = os.path.join(servers_dir, TRASH_DIR)
    if not os.path.isdir(root):
        return
    now = time.time() if now is None else now
    for token in os.listdir(root):
        if not TOKEN_RE.fullmatch(token):
            continue
        folder = os.path.join(root, token)
        try:
            # Nothing else changes it from here on, so what's read stays true
            with _claim(token):
                entry = _read(folder)
                if entry is None:
                    # Only if it's empty
                    _tidy(os.rmdir, folder)
                elif entry["removing"] or os.path.isdir(os.path.join(folder, "server")):
                    # One that couldn't be removed is left to the user, instead of failing every minute
                    if removing and not entry.get("error") and (entry["removing"] or now - entry["deleted_at"] > KEEP_DAYS * 86400):
                        _remove(folder, entry)
                        print(f"Removed the deleted server {entry['id']}.")
                else:
                    _give_back(servers_dir, token, entry)
        except Busy:
            pass
        except (TrashError, OSError) as e:
            print(f"Couldn't finish with the deleted server {token}: {e}")
