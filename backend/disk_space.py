"""Free disk space, what each server uses, and stopping work that would fill a disk (#325).

A full disk can damage the worlds of running servers. Backups, duplicates and imports
check for room before they start and stop before the disk is full.
"""
import contextlib
import errno
import os
import re
import shutil
import tempfile
import time
from typing import Callable, Dict, Iterable, Iterator, List, Optional, Tuple

from fastapi import HTTPException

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


class UploadSpaceMiddleware:
    """Refuse an import or datapack that doesn't fit in the temporary folder, or is too large. The upload is saved there
    before the endpoint sees it, so the endpoint itself would be too late."""
    IN_MEMORY = 1024 ** 2  # A smaller file isn't written to the disk

    def __init__(self, app, uploads: Dict[str, Tuple[str, Optional[int]]]):
        """uploads: what a path's uploads are called, and the most bytes one may have. The paths are regular expressions."""
        self.app = app
        self.uploads = [(re.compile(path), what, most) for path, (what, most) in uploads.items()]

    async def __call__(self, scope, receive, send):
        found = [(what, most) for path, what, most in self.uploads if scope["type"] == "http" and path.fullmatch(scope["path"])]
        if not found:
            await self.app(scope, receive, send)
            return
        what, most = found[0]
        folder = tempfile.gettempdir()
        length = dict(scope["headers"]).get(b"content-length", b"")
        received = 0
        with guard(folder, what) as check:
            async def checked_receive():
                nonlocal received
                if most is not None and max(received, int(length) if length.isdigit() else 0) > most:
                    raise HTTPException(status_code=413, detail=f"The upload is larger than {readable(most)}.")
                try:
                    if not received and length.isdigit() and int(length) > self.IN_MEMORY:
                        require(folder, int(length), what)
                    message = await receive()
                    received += len(message.get("body", b""))
                    if received > self.IN_MEMORY:
                        check()
                except NotEnoughSpace as e:
                    # The one kind of error FastAPI passes on while it reads an upload
                    raise HTTPException(status_code=507, detail=str(e)) from e
                return message
            await self.app(scope, checked_receive, send)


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
    room = min((_usage(tempfile.gettempdir()).free - RESERVE_BYTES) // 2, disks[0]["free"] - RESERVE_BYTES)
    return {"disks": disks, "max_upload": max(0, room)}


_sizes: Dict[Tuple[str, Tuple[str, ...]], Tuple[float, int]] = {}


def folder_size(folder: str, skip: Iterable[str] = ()) -> int:
    """How big a server's folder is, without the names in skip. Up to SIZE_SECONDS old."""
    key = (folder, tuple(skip))
    measured, size = _sizes.get(key, (None, 0))
    if measured is None or time.monotonic() - measured > SIZE_SECONDS:
        size = safe_files.tree_size(folder, folder, skip)
        _sizes[key] = time.monotonic(), size
    return size


def forget_sizes(folder: str) -> None:
    """Measure everything inside folder again, and folder itself, the next time it's asked for."""
    for key in [key for key in _sizes if key[0] == folder or key[0].startswith(folder.rstrip(os.sep) + os.sep)]:
        _sizes.pop(key, None)


def files_size(folder: str, names: Iterable[str]) -> int:
    """The size of these files together. Ones that are gone, and links, count for next to nothing."""
    total = 0
    for name in names:
        with contextlib.suppress(FileNotFoundError):
            total += os.lstat(os.path.join(folder, name)).st_size
    return total
