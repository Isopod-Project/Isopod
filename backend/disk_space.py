"""Free disk space, what each server uses, and stopping work that would fill a disk (#325).

A full disk can damage the worlds of running servers. Backups and duplicates check for room
before they start and stop before the disk is full. Imports know their size, so they only check.
"""
import contextlib
import errno
import os
import shutil
import tempfile
import threading
import time
from typing import Callable, Dict, Iterable, Iterator, List, Optional, Tuple

from . import safe_files

GIB = 1024 ** 3
# A disk is low on space when it has less than both of these free
LOW_BYTES = 5 * GIB
LOW_SHARE = 0.10
# Copies leave this much free for the servers that are running
RESERVE_BYTES = 256 * 1024 ** 2
# How often a running copy looks at the free space
CHECK_SECONDS = 0.1
# How long a server's measured size is good for. Measuring reads the whole folder tree.
SIZE_SECONDS = 300


class NotEnoughSpace(RuntimeError):
    pass


def readable(size: float) -> str:
    return f"{size / GIB:.1f} GB" if size >= GIB else f"{max(size, 0) / 1024 ** 2:.0f} MB"


def _usage(folder: str):
    """Total and free space where folder is, or will be once it's made."""
    folder = os.path.abspath(folder)
    while not os.path.isdir(folder) and os.path.dirname(folder) != folder:
        folder = os.path.dirname(folder)
    return shutil.disk_usage(folder)


def require(folder: str, needed: float, what: str) -> None:
    """Raise NotEnoughSpace if `needed` bytes clearly don't fit in folder."""
    free = _usage(folder).free
    if needed > free - RESERVE_BYTES:
        raise NotEnoughSpace(f"There isn't enough disk space for {what}. It needs at least {readable(needed)}, and "
                             f"Isopod keeps {readable(RESERVE_BYTES)} free, but only {readable(free)} is left. "
                             "Free up some space and try again.")


@contextlib.contextmanager
def guard(folder: str, what: str) -> Iterator[Callable[[], None]]:
    """Gives a check to call all the time while writing to folder. It raises NotEnoughSpace before the disk is full."""
    full = NotEnoughSpace(f"The disk is almost full, so {what} was stopped. Free up some space and try again.")
    looked = 0.0

    def check() -> None:
        nonlocal looked
        now = time.monotonic()
        if now - looked >= CHECK_SECONDS:
            looked = now
            if _usage(folder).free < RESERVE_BYTES:
                raise full
    try:
        yield check
    except OSError as e:
        if e.errno in (errno.ENOSPC, errno.EDQUOT):
            raise full from e
        raise


def _disk(name: str, folder: str, what: str, advice: str) -> dict:
    usage = _usage(folder)
    low = usage.free < min(LOW_BYTES, usage.total * LOW_SHARE)
    message = (f"The disk with {what} is almost full: {readable(usage.free)} of {readable(usage.total)} is free. {advice}") if low else ""
    return {"name": name, "total": usage.total, "free": usage.free, "low": low, "message": message}


def overview(servers_dir: str, backup_root: Optional[str]) -> dict:
    """The disk with the servers, the one with the backups if that's another, and the largest upload that fits."""
    disks = [_disk("servers", servers_dir, "your servers",
                   "Free up some space before worlds stop saving: delete old backups, or remove servers under Settings → Deleted Servers.")]
    # A missing backup folder may be a disk that isn't connected
    if backup_root and os.path.isdir(backup_root) and os.stat(backup_root).st_dev != os.stat(servers_dir).st_dev:
        disks.append(_disk("backups", backup_root, "your backups", "New backups may fail until you delete old ones."))
    # An upload is in the temporary folder twice for a moment, then it's unpacked next to the servers
    room = min(_usage(tempfile.gettempdir()).free // 2, disks[0]["free"])
    return {"disks": disks, "max_upload": max(0, room - RESERVE_BYTES)}


_sizes: Dict[Tuple[str, Tuple[str, ...]], Tuple[float, int]] = {}
_measuring = threading.Lock()


def folder_size(folder: str, skip: Iterable[str] = ()) -> int:
    """How big a server's folder is, without the names in skip. Up to SIZE_SECONDS old."""
    key = (folder, tuple(skip))
    # One at a time, so clicking through the servers doesn't keep the disk busy
    with _measuring:
        measured, size = _sizes.get(key, (None, 0))
        if measured is None or time.monotonic() - measured > SIZE_SECONDS:
            size = safe_files.tree_size(folder, folder, skip)
            _sizes[key] = time.monotonic(), size
        return size


def files_size(folder: str, names: List[str]) -> int:
    total = 0
    for name in names:
        with contextlib.suppress(FileNotFoundError):
            total += os.path.getsize(os.path.join(folder, name))
    return total
