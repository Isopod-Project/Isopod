"""File access for folders a server can write to.

A server's mods and plugins can put anything in its data folder, including links to files
that only Isopod should reach, such as its login file or another server. Isopod runs as
root, so it must not follow those links. Checking a path first isn't enough on its own: a
running server can swap a file or folder for a link between the check and the open. Reads
here open each part of the path without following links; writes go to a new file that then
takes the target's place.
"""
import json
import os
import shutil
import stat
import tempfile
import time
import zipfile
from typing import Any, BinaryIO, Iterable

_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_BINARY = getattr(os, "O_BINARY", 0)
# O_NONBLOCK keeps a planted named pipe from hanging the open
_READ = os.O_RDONLY | _NOFOLLOW | _BINARY | getattr(os, "O_NONBLOCK", 0)
_DIR = os.O_RDONLY | _NOFOLLOW | getattr(os, "O_DIRECTORY", 0)
_HAS_DIR_FD = os.open in os.supports_dir_fd


class UnsafePathError(OSError):
    """The path leads outside the folder it belongs to, or isn't a regular file."""


def is_inside(root: str, path: str) -> bool:
    """Whether path, with links resolved, is root or something below it."""
    base = os.path.realpath(root)
    real = os.path.realpath(path)
    return real == base or real.startswith(base.rstrip(os.sep) + os.sep)


def require_inside(root: str, path: str) -> str:
    """path, or an UnsafePathError if a link takes it outside root."""
    if not is_inside(root, path):
        raise UnsafePathError(f"{os.path.basename(path)} is a link to somewhere outside this server's folder.")
    return path


def _regular(fd: int, name: str) -> BinaryIO:
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise UnsafePathError(f"{name} isn't a regular file.")
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


def _open_beneath(root: str, rel: str) -> BinaryIO:
    """Open root/rel for reading without following a link in any part of rel."""
    if not _HAS_DIR_FD:
        return _regular(os.open(os.path.join(root, rel), _READ), rel)
    parts = rel.split(os.sep)
    folder = os.open(root, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        for part in parts[:-1]:
            child = os.open(part, _DIR, dir_fd=folder)
            os.close(folder)
            folder = child
        return _regular(os.open(parts[-1], _READ, dir_fd=folder), rel)
    finally:
        os.close(folder)


def open_inside(root: str, path: str) -> BinaryIO:
    """Open path for reading bytes. A link is followed only if it stays inside root."""
    base = os.path.realpath(root)
    real = os.path.realpath(path)
    if real == base or not is_inside(base, real):
        raise UnsafePathError(f"{os.path.basename(path)} is outside this server's folder.")
    return _open_beneath(base, os.path.relpath(real, base))


def open_file(path: str) -> BinaryIO:
    """Open path for reading bytes, refusing a link or anything but a regular file at the end of it."""
    return _open_beneath(os.path.dirname(os.path.abspath(path)), os.path.basename(path))


def read_json(path: str) -> Any:
    """Parse a JSON file, refusing a link. Raises OSError or ValueError."""
    with open_file(path) as f:
        return json.loads(f.read())


def open_new(path: str) -> BinaryIO:
    """Create path for writing bytes. Fails if anything, even a link, is already there."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _BINARY, 0o644)
    return os.fdopen(fd, "wb")


def write_text(path: str, text: str) -> None:
    """Replace path in one step. A link there is replaced itself, never written through.

    The file keeps its mode and owner, and a new one gets its folder's owner: the server runs
    as the image's UID and must still be able to rewrite it (#202).
    """
    folder = os.path.dirname(os.path.abspath(path))
    try:
        st = os.lstat(path)
        mode = stat.S_IMODE(st.st_mode) if stat.S_ISREG(st.st_mode) else 0o644
    except FileNotFoundError:
        st, mode = None, 0o644
    owner = st if st is not None and stat.S_ISREG(st.st_mode) else os.stat(folder)
    fd, tmp = tempfile.mkstemp(prefix=".isopod-edit.", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
            # On the open file, so a link swapped in at tmp's name isn't touched
            if hasattr(os, "fchown"):
                try:
                    os.fchown(f.fileno(), owner.st_uid, owner.st_gid)
                except OSError:
                    pass
                os.fchmod(f.fileno(), mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def write_json(path: str, data: Any) -> None:
    write_text(path, json.dumps(data, indent=2))


def zip_file(zipf: zipfile.ZipFile, root: str, path: str, arcname: str) -> bool:
    """Add a file to zipf. Returns False, adding nothing, for a link out of root, a broken link or a special file."""
    try:
        src = open_inside(root, path)
    except UnsafePathError as e:
        print(f"Left {arcname} out of the archive: {e}")
        return False
    except FileNotFoundError:
        if os.path.islink(path):
            return False
        raise
    with src:
        st = os.fstat(src.fileno())
        # Zip can't store dates before 1980
        info = zipfile.ZipInfo(arcname.replace(os.sep, "/"), max(time.localtime(st.st_mtime)[:6], (1980, 1, 1, 0, 0, 0)))
        info.compress_type = zipf.compression
        info.external_attr = (st.st_mode & 0xFFFF) << 16
        info.file_size = st.st_size
        with zipf.open(info, "w", force_zip64=st.st_size > 1 << 30) as out:
            shutil.copyfileobj(src, out, 1 << 20)
    return True


def zip_tree(zipf: zipfile.ZipFile, root: str, folder: str, arc_root: str, skip: Iterable[str] = ()) -> None:
    """Add folder's files to zipf under their path from arc_root, leaving out links that lead outside root."""
    if not is_inside(root, folder):
        print(f"Left {os.path.basename(folder)} out of the archive: it's a link to somewhere outside this server's folder.")
        return
    top = os.path.realpath(folder)
    prefix = os.path.relpath(folder, arc_root)
    for current, _dirs, files in os.walk(top):
        for name in files:
            if name not in skip:
                full = os.path.join(current, name)
                zip_file(zipf, root, full, os.path.normpath(os.path.join(prefix, os.path.relpath(full, top))))


def copy_tree(src: str, dst: str, skip: Iterable[str] = ()) -> None:
    """Copy folder src to the new folder dst. Links are copied as links, never as what they point to.

    Names in skip are left out at every level, and so are special files such as named pipes.
    """
    base = os.path.realpath(src)
    for current, dirs, files in os.walk(base):
        rel = os.path.relpath(current, base)
        target = os.path.normpath(os.path.join(dst, rel))
        os.makedirs(target, exist_ok=current != base)
        dirs[:] = [d for d in dirs if d not in skip]
        for name in dirs + files:
            path = os.path.join(current, name)
            if name in skip:
                continue
            if os.path.islink(path):
                os.symlink(os.readlink(path), os.path.join(target, name))
            elif name in files:
                try:
                    source = _open_beneath(base, os.path.normpath(os.path.join(rel, name)))
                except UnsafePathError as e:
                    print(f"Not copied: {e}")
                    continue
                with source, open_new(os.path.join(target, name)) as out:
                    shutil.copyfileobj(source, out, 1 << 20)
                    st = os.fstat(source.fileno())
                copied = os.path.join(target, name)
                os.chmod(copied, stat.S_IMODE(st.st_mode))
                os.utime(copied, ns=(st.st_atime_ns, st.st_mtime_ns))
