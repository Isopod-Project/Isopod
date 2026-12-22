"""Isopod's own JSON files: server metadata and settings (#320).

A file is replaced in one step, so a save that is cut off leaves the previous one in place. One
that can't be understood is never silently lost: reading it is logged, and saving over it first
puts a copy next to it, as `<name>.damaged-<time>`.
"""
import contextlib
import json
import os
import shutil
import tempfile
import threading
import time
from typing import Callable, Dict, Optional, Tuple

_locks: Dict[str, threading.RLock] = {}
_locks_guard = threading.Lock()
# The damaged files already logged, so the dashboard's polling doesn't repeat the message
_reported: Dict[str, Tuple] = {}


class DamagedFile(ValueError):
    """The file exists, but doesn't hold a JSON object."""


def _lock(path: str) -> threading.RLock:
    with _locks_guard:
        return _locks.setdefault(os.path.abspath(path), threading.RLock())


def _load(path: str) -> Optional[dict]:
    """What the file holds, or None if there is no file."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return None
    except (ValueError, RecursionError) as e:
        raise DamagedFile(str(e)) from e
    if not isinstance(data, dict):
        raise DamagedFile("it doesn't hold a JSON object")
    return data


def _report(path: str, problem: Exception) -> None:
    try:
        info = os.stat(path)
        seen = (type(problem), info.st_mtime_ns, info.st_size)
    except OSError:
        seen = (type(problem),)
    if _reported.get(path) != seen:
        _reported[path] = seen
        print(f"Warning: can't read {path}, so its defaults are used: {problem}")


def read(path: str) -> Optional[dict]:
    """What the file holds, or None if there is no file or it can't be read, which is logged."""
    try:
        return _load(path)
    except (OSError, DamagedFile) as e:
        _report(path, e)
        return None


def is_leftover(name: str) -> bool:
    """Whether a file is a damaged copy, or the temporary file of a save that was cut off."""
    return ".damaged-" in name or (name.startswith(".") and name.endswith(".tmp"))


def _keep_damaged(path: str, problem: Exception) -> None:
    base = f"{path}.damaged-{time.strftime('%Y%m%d-%H%M%S')}"
    kept, n = base, 1
    while os.path.lexists(kept):
        n += 1
        kept = f"{base}-{n}"
    shutil.copy2(path, kept)
    print(f"Warning: {path} was damaged ({problem}). It is being replaced; the damaged file was kept as {kept}")


def write(path: str, data: dict, indent: int = 2) -> None:
    """Replace the file in one step. If that fails, the previous file is untouched."""
    fd, tmp = tempfile.mkstemp(prefix=f".{os.path.basename(path)}.", suffix=".tmp", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=indent)
            f.flush()
            # Or a power cut could leave the new name on a file whose contents never reached the disk
            os.fsync(f.fileno())
        # mkstemp makes the file private; keep the mode people could already read it with
        if os.path.exists(path):
            shutil.copymode(path, tmp)
        else:
            os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def update(path: str, change: Callable[[Optional[dict]], Optional[dict]], indent: int = 2) -> bool:
    """Save what `change` makes of the file's current contents, one caller at a time per file.

    `change` gets None if there is no file or it is damaged, and returns None to save nothing.
    A file that can't be opened at all raises OSError and is left alone: it may be fine."""
    with _lock(path):
        problem = None
        try:
            current = _load(path)
        except DamagedFile as e:
            current, problem = None, e
        data = change(current)
        if data is None:
            return False
        if problem is not None:
            _keep_damaged(path, problem)
        write(path, data, indent)
        return True
