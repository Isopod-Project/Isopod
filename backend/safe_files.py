"""File access for folders a server can write to.

A server's mods and plugins can put anything in its data folder, including links to files
that only Isopod should reach, such as its login file or another server. Isopod runs as
root, so it must not follow those links. Checking a path first isn't enough on its own: a
running server can swap a file or folder for a link between the check and the open. Reads
here open each part of the path without following links; writes go to a new file that then
takes the target's place.
"""
import errno
import io
import json
import os
import secrets
import shutil
import stat
import time
import zipfile
from contextlib import contextmanager
from typing import IO, Any, BinaryIO, Callable, Container, Iterable, Iterator, List, Optional, TextIO, Tuple

_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_BINARY = getattr(os, "O_BINARY", 0)
# O_NONBLOCK keeps a planted named pipe from hanging the open
_READ = os.O_RDONLY | _NOFOLLOW | _BINARY | getattr(os, "O_NONBLOCK", 0)
_DIR = os.O_RDONLY | _NOFOLLOW | getattr(os, "O_DIRECTORY", 0)
_HAS_DIR_FD = os.open in os.supports_dir_fd


class UnsafePathError(OSError):
    """The path leads outside the folder it belongs to, or isn't a regular file."""


def _parts_inside(base: str, real: str) -> List[str]:
    """The names leading from folder base to real, both already resolved.

    Purely textual, so what was checked is exactly what gets opened: resolving links a second
    time could give another answer if the server swapped something in between.
    """
    if real == base:
        return []
    prefix = base.rstrip(os.sep) + os.sep
    parts = real[len(prefix):].split(os.sep) if real.startswith(prefix) else [".."]
    if any(p in ("", ".", "..") for p in parts):
        raise UnsafePathError(f"{os.path.basename(real)} is outside this server's folder.")
    return parts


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


def _unsafe(e: OSError, name: str) -> OSError:
    """e, or an UnsafePathError if it means a link, a socket or a non-folder is in the way."""
    if e.errno in (errno.ELOOP, errno.ENOTDIR, errno.ENXIO):
        return UnsafePathError(f"{name} is a link or a special file.")
    return e


@contextmanager
def open_folder(root: str, path: str, create: bool = False) -> Iterator[Optional[int]]:
    """A descriptor for folder path, reached from root without following a link that leaves it.

    Use it as dir_fd, so a server swapping the folder for a link can't redirect what follows.
    With create, missing folders are made and given root's owner, so the server can write to
    them (#202). The descriptor is None on Windows, which has no dir_fd (development only).
    """
    base = os.path.realpath(root)
    real = os.path.realpath(path)
    parts = _parts_inside(base, real)
    if create:
        # A server that has never started may not have its data folder yet
        os.makedirs(base, exist_ok=True)
    if not _HAS_DIR_FD:
        if create:
            os.makedirs(real, exist_ok=True)
        yield None
        return
    folder = os.open(base, os.O_RDONLY | os.O_DIRECTORY)
    try:
        owner = os.fstat(folder)
        for part in parts:
            made = False
            if create:
                try:
                    os.mkdir(part, 0o755, dir_fd=folder)
                    made = True
                except FileExistsError:
                    pass
            try:
                child = os.open(part, _DIR, dir_fd=folder)
            except OSError as e:
                raise _unsafe(e, part) from e
            os.close(folder)
            folder = child
            if made:
                os.fchown(folder, owner.st_uid, owner.st_gid)
        yield folder
    finally:
        os.close(folder)


def _open_beneath(root: str, rel: str) -> BinaryIO:
    """Open root/rel for reading without following a link in any part of rel."""
    parts = _parts_inside(root, os.path.join(root, rel))
    if not parts:
        raise UnsafePathError("That's a folder, not a file.")
    *folders, name = parts
    try:
        if not _HAS_DIR_FD:
            return _regular(os.open(os.path.join(root, rel), _READ), name)
        folder = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            for part in folders:
                child = os.open(part, _DIR, dir_fd=folder)
                os.close(folder)
                folder = child
            return _regular(os.open(name, _READ, dir_fd=folder), name)
        finally:
            os.close(folder)
    except UnsafePathError:
        raise
    except OSError as e:
        raise _unsafe(e, name) from e


def open_inside(root: str, path: str) -> BinaryIO:
    """Open path for reading bytes. A link is followed only if it stays inside root."""
    base = os.path.realpath(root)
    real = os.path.realpath(path)
    try:
        return _open_beneath(base, os.sep.join(_parts_inside(base, real)))
    except UnsafePathError as e:
        raise UnsafePathError(f"{os.path.basename(path)} is a link to somewhere outside this server's folder, or a special file.") from e


def open_file(path: str) -> BinaryIO:
    """Open path for reading bytes, refusing a link or anything but a regular file at the end of it."""
    return _open_beneath(os.path.dirname(os.path.abspath(path)), os.path.basename(path))


def open_mod(path: str) -> BinaryIO:
    """Open a file directly in a mods or plugins folder. The server can swap that folder for a
    link, but not the one it's in (data/, or the instance's own folder)."""
    return open_inside(os.path.dirname(os.path.dirname(os.path.abspath(path))), path)


def open_text(path: str, root: Optional[str] = None, encoding: str = "utf-8") -> TextIO:
    """Open a text file for reading. Pass root when path is deeper than a folder the server can't swap."""
    return io.TextIOWrapper(open_inside(root, path) if root else open_file(path), encoding=encoding, errors="replace")


def read_json(path: str) -> Any:
    """Parse a JSON file, refusing a link. Raises OSError or ValueError."""
    with open_file(path) as f:
        return json.loads(f.read())


def open_new(path: str) -> BinaryIO:
    """Create path for writing bytes. Fails if anything, even a link, is already there."""
    return open(path, "xb")


def write_text(path: str, text: str, root: Optional[str] = None) -> None:
    write_bytes(path, text.encode("utf-8"), root)


def write_bytes(path: str, data: bytes, root: Optional[str] = None) -> None:
    """Replace path in one step. A link there is replaced itself, never written through.

    Pass root when path is deeper than a folder the server can't swap: missing folders are
    made, and none of them may lead outside root. The file keeps its mode and owner, and a new
    one gets its folder's owner: the server runs as the image's UID and must still be able to
    rewrite it (#202).
    """
    folder, name = os.path.split(os.path.abspath(path))
    tmp = f".isopod-edit.{secrets.token_hex(8)}"
    with open_folder(root or folder, folder, create=root is not None) as at:
        def entry(n: str) -> str:
            return n if at is not None else os.path.join(folder, n)

        try:
            old = os.stat(entry(name), dir_fd=at, follow_symlinks=False)
            if not stat.S_ISREG(old.st_mode):
                old = None
        except FileNotFoundError:
            old = None
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _BINARY
        fd = os.open(entry(tmp), flags, 0o600, dir_fd=at)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
                # On the open file, so a link swapped in at tmp's name isn't touched
                if at is not None:
                    owner = old or os.fstat(at)
                    try:
                        os.fchown(f.fileno(), owner.st_uid, owner.st_gid)
                    except OSError:
                        pass
                    os.fchmod(f.fileno(), stat.S_IMODE(old.st_mode) if old else 0o644)
            os.replace(entry(tmp), entry(name), src_dir_fd=at, dst_dir_fd=at)
        except BaseException:
            try:
                os.remove(entry(tmp), dir_fd=at)
            except OSError:
                pass
            raise


def write_json(path: str, data: Any, root: Optional[str] = None) -> None:
    write_text(path, json.dumps(data, indent=2), root)


def walk_error(e: OSError) -> None:
    """For os.walk, which otherwise skips a folder it can't read without a word. A folder the
    server just deleted is fine; anything else would leave a copy or backup incomplete."""
    if not isinstance(e, FileNotFoundError):
        raise e


def walk(root: str, folder: str) -> Iterator[Tuple[str, List[str], List[str], Callable[[str], str], Optional[int]]]:
    """Like os.walk for a folder inside root, but holding each folder open while it's listed.

    Yields (path from folder, folder names, file names, entry, dir_fd). Reach an entry with
    entry(name) and that dir_fd: whatever the server swaps meanwhile, it's still the folder that
    was listed. Links to folders are listed as folders but never entered.
    """
    with open_folder(root, folder) as at:
        if at is None:
            top = os.path.realpath(folder)
            for current, dirs, files in os.walk(top, onerror=walk_error):
                yield os.path.relpath(current, top), dirs, files, lambda n, c=current: os.path.join(c, n), None
        else:
            for current, dirs, files, fd in os.fwalk(".", onerror=walk_error, dir_fd=at):
                yield os.path.normpath(current), dirs, files, lambda n: n, fd


def _open_entry(entry: str, dir_fd: Optional[int]) -> BinaryIO:
    """Open a file listed by walk(), refusing links and special files."""
    try:
        return _regular(os.open(entry, _READ, dir_fd=dir_fd), os.path.basename(entry))
    except UnsafePathError:
        raise
    except OSError as e:
        raise _unsafe(e, os.path.basename(entry)) from e


FileId = Tuple[int, int]


def file_id(path: str) -> Optional[FileId]:
    """What tells a file apart from others, whatever name or link leads to it. None if it isn't there."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_dev, st.st_ino


def _zip(zipf: zipfile.ZipFile, open_source: Callable[[], BinaryIO], arcname: str, never: Container[FileId] = (),
         check: Callable[[], None] = lambda: None) -> bool:
    try:
        try:
            src = open_source()
        except FileNotFoundError:
            # Files saved by renaming can be missing for a moment
            time.sleep(0.05)
            src = open_source()
    except (UnsafePathError, FileNotFoundError) as e:
        print(f"Left {arcname} out of the archive: {e}")
        return False
    with src:
        st = os.fstat(src.fileno())
        # Asked of the open file, so the server can't swap it after the check
        if (st.st_dev, st.st_ino) in never:
            print(f"Left {arcname} out of the archive: it's a link to a file that must stay out")
            return False
        # Zip can't store dates before 1980
        info = zipfile.ZipInfo(arcname.replace(os.sep, "/"), max(time.localtime(st.st_mtime)[:6], (1980, 1, 1, 0, 0, 0)))
        info.compress_type = zipf.compression
        info.external_attr = (st.st_mode & 0xFFFF) << 16
        info.file_size = st.st_size
        with zipf.open(info, "w", force_zip64=st.st_size > 1 << 30) as out:
            while chunk := src.read(1 << 20):
                check()
                out.write(chunk)
    return True


def zip_file(zipf: zipfile.ZipFile, root: str, path: str, arcname: str, never: Container[FileId] = (),
             check: Callable[[], None] = lambda: None) -> bool:
    """Add a file to zipf. Returns False, adding nothing, for a link out of root, a special file,
    or one that's gone: a running server deletes temporary files while they're being archived.
    The files in `never` are left out under any name. `check` is called all the time and can raise an
    error to stop."""
    return _zip(zipf, lambda: open_inside(root, path), arcname, never, check)


def _tree_files(root: str, folder: str, prefix: str, skip: Iterable[str], skip_at_top: Container[str] = ()) -> Iterator[Tuple[Callable[[], BinaryIO], str]]:
    """How to open each file in a folder, and its path after prefix. Open it before asking for the next."""
    for rel, dirs, files, entry, at in walk(root, folder):
        if rel == ".":
            dirs[:] = [name for name in dirs if name not in skip_at_top]
        for name in files:
            if name in skip:
                continue

            def source() -> BinaryIO:
                try:
                    return _open_entry(entry(name), at)
                except UnsafePathError:
                    # A link to one of the server's own files is fine
                    return open_inside(root, os.path.join(folder, rel, name))

            yield source, os.path.normpath(os.path.join(prefix, rel, name))


def zip_tree(zipf: zipfile.ZipFile, root: str, folder: str, arc_root: str, skip: Iterable[str] = (),
             check: Callable[[], None] = lambda: None, never: Container[FileId] = (), to: Optional[str] = None,
             skip_at_top: Container[str] = ()) -> None:
    """Add folder's files to zipf under their path from arc_root, or in the folder `to`, leaving out links that lead
    outside root, the files in `never` under any name, and the folders in skip_at_top directly in this one.
    `check` is called all the time and can raise an error to stop."""
    try:
        for source, arcname in _tree_files(root, folder, to or os.path.relpath(folder, arc_root), skip, skip_at_top):
            _zip(zipf, source, arcname, never, check)
    except UnsafePathError as e:
        print(f"Left {os.path.basename(folder)} out of the archive: {e}")


def tree_size(root: str, folder: str, skip: Iterable[str] = (), check: Callable[[], None] = lambda: None) -> int:
    """The size of folder's files together. Names in skip are left out at every level, and links count for nothing.
    `check` is called all the time and can raise an error to stop."""
    skip = set(skip)
    total = 0
    try:
        for _rel, dirs, files, entry, at in walk(root, folder):
            check()
            dirs[:] = [name for name in dirs if name not in skip]
            for name in files:
                check()
                if name in skip:
                    continue
                try:
                    st = os.stat(entry(name), dir_fd=at, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if stat.S_ISREG(st.st_mode):
                    total += st.st_size
    except UnsafePathError:
        pass
    return total


def trees_match_zip(zipf: zipfile.ZipFile, root: str, folders: Iterable[str], arc_root: str, skip: Iterable[str] = (),
                    check: Callable[[], None] = lambda: None) -> bool:
    """Whether zipping these folders again would give the files zipf already has.

    Names and sizes are compared first, so a changed world is usually found without reading it.
    The contents are read from the archive too, not just its checksums, so a match also means
    the archive is intact. A damaged one raises zipfile.BadZipFile or another error.
    `check` is called all the time and can raise an error to stop.
    """
    archived = {info.filename: info for info in zipf.infolist() if not info.is_dir()}
    for read_contents in (False, True):
        found = set()
        for folder in folders:
            for source, arcname in _tree_files(root, folder, os.path.relpath(folder, arc_root), skip):
                check()
                try:
                    src = source()
                except (UnsafePathError, FileNotFoundError):
                    # Left out when zipping too; if the archive has it, the names won't match
                    continue
                with src:
                    name = arcname.replace(os.sep, "/")
                    info = archived.get(name)
                    if info is None or os.fstat(src.fileno()).st_size != info.file_size:
                        return False
                    if read_contents:
                        with zipf.open(info) as copy:
                            if not _same_contents(src, copy, check):
                                return False
                found.add(name)
        if found != archived.keys():
            return False
    return True


def _same_contents(a: IO[bytes], b: IO[bytes], check: Callable[[], None]) -> bool:
    while True:
        check()
        chunk = a.read(1 << 20)
        if chunk != b.read(1 << 20):
            return False
        if not chunk:
            return True


def copy_tree(src: str, dst: str, skip: Iterable[str] = (), check: Callable[[], None] = lambda: None) -> None:
    """Copy folder src to the new folder dst. Links are copied as links, never as what they point to.

    Names in skip are left out at every level, and so are special files such as named pipes.
    If something can't be read, dst is removed again and the error raised. `check` is called all
    the time and can raise an error to stop.
    """
    os.makedirs(dst)
    try:
        _copy_into(src, dst, set(skip), check)
    except BaseException:
        shutil.rmtree(dst, ignore_errors=True)
        raise


def _copy_into(src: str, dst: str, skip: set, check: Callable[[], None]) -> None:
    folders = []
    for rel, dirs, files, entry, at in walk(src, src):
        target = os.path.normpath(os.path.join(dst, rel))
        if rel != ".":
            os.mkdir(target)
        folders.append((target, os.stat(entry("."), dir_fd=at)))
        names = [n for n in dirs + files if n not in skip]
        enter = []
        for name in names:
            check()
            copied = os.path.join(target, name)
            try:
                st = os.stat(entry(name), dir_fd=at, follow_symlinks=False)
                if stat.S_ISLNK(st.st_mode):
                    os.symlink(os.readlink(entry(name), dir_fd=at), copied)
                elif stat.S_ISDIR(st.st_mode):
                    if name in dirs:
                        enter.append(name)
                else:
                    with _open_entry(entry(name), at) as source, open_new(copied) as out:
                        while chunk := source.read(1 << 20):
                            check()
                            out.write(chunk)
                        st = os.fstat(source.fileno())
                    os.chmod(copied, stat.S_IMODE(st.st_mode))
                    os.utime(copied, ns=(st.st_atime_ns, st.st_mtime_ns))
            except (UnsafePathError, FileNotFoundError) as e:
                print(f"Not copied: {os.path.join(rel, name)}: {e}")
        # Never a name copied as a link: if the server puts a real folder there now, what's in
        # it would be written through the copied link
        dirs[:] = enter
    # Last and deepest first, since adding files changes a folder's time
    for target, st in reversed(folders):
        os.chmod(target, stat.S_IMODE(st.st_mode))
        os.utime(target, ns=(st.st_atime_ns, st.st_mtime_ns))


def create_dir(root: str, path: str) -> None:
    """Create folder path inside root without following any link outside root."""
    folder, name = os.path.split(os.path.abspath(path))
    if name in ("", ".", ".."):
        raise FileExistsError(path)
    with open_folder(root, folder, create=True) as at:
        entry = name if at is not None else os.path.join(folder, name)
        try:
            os.mkdir(entry, 0o755, dir_fd=at)
        except OSError as e:
            raise _unsafe(e, name) from e
        if at is not None:
            try:
                owner = os.fstat(at)
                child = os.open(entry, _DIR, dir_fd=at)
                try:
                    os.fchown(child, owner.st_uid, owner.st_gid)
                except OSError:
                    pass
                finally:
                    os.close(child)
            except OSError:
                pass


def _share_new_file(fd: int, folder: Optional[int]) -> None:
    """Give a new file its folder's owner and the usual permissions, so the server can use it."""
    if folder is not None:
        owner = os.fstat(folder)
        try:
            os.fchown(fd, owner.st_uid, owner.st_gid)
        except OSError:
            pass
    if hasattr(os, "fchmod"):
        os.fchmod(fd, 0o644)


def create_file(root: str, path: str) -> None:
    """Create an empty regular file at path inside root, failing if anything already exists there."""
    folder, name = os.path.split(os.path.abspath(path))
    if name in ("", ".", ".."):
        raise FileExistsError(path)
    with open_folder(root, folder, create=True) as at:
        entry = name if at is not None else os.path.join(folder, name)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _BINARY
        try:
            fd = os.open(entry, flags, 0o600, dir_fd=at)
        except OSError as e:
            raise _unsafe(e, name) from e
        try:
            _share_new_file(fd, at)
        finally:
            os.close(fd)


def write_stream(root: str, path: str, stream: BinaryIO) -> None:
    """Write stream to path inside root, refusing a link in any part of the path."""
    folder, name = os.path.split(os.path.abspath(path))
    if name in ("", ".", ".."):
        raise UnsafePathError(f"{name or path} isn't a regular file.")
    with open_folder(root, folder, create=True) as at:
        entry = name if at is not None else os.path.join(folder, name)
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | _NOFOLLOW | _BINARY
        try:
            os.stat(entry, dir_fd=at, follow_symlinks=False)
            new = False
        except FileNotFoundError:
            new = True
        try:
            fd = os.open(entry, flags, 0o600, dir_fd=at)
        except OSError as e:
            raise _unsafe(e, name) from e
        with os.fdopen(fd, "wb") as out:
            # A file that was already there keeps its owner and permissions
            if new:
                _share_new_file(out.fileno(), at)
            shutil.copyfileobj(stream, out)


def copy_file(root: str, src: str, dst: str) -> None:
    """Copy a single regular file from src to dst inside root without following unsafe links."""
    folder, name = os.path.split(os.path.abspath(dst))
    if name in ("", ".", ".."):
        raise UnsafePathError(f"{name or dst} isn't a regular file.")
    with open_inside(root, src) as source, open_folder(root, folder, create=False) as at:
        entry = name if at is not None else os.path.join(folder, name)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _BINARY
        try:
            fd = os.open(entry, flags, 0o600, dir_fd=at)
        except OSError as e:
            raise _unsafe(e, name) from e
        try:
            with os.fdopen(fd, "wb") as out:
                while chunk := source.read(1 << 20):
                    out.write(chunk)
                out.flush()
                st = os.fstat(source.fileno())
                if hasattr(os, "fchmod"):
                    try:
                        os.fchmod(out.fileno(), stat.S_IMODE(st.st_mode))
                    except OSError:
                        pass
                try:
                    os.utime(out.fileno(), ns=(st.st_atime_ns, st.st_mtime_ns))
                except (OSError, TypeError, NotImplementedError):
                    pass
        except BaseException:
            try:
                os.remove(entry, dir_fd=at)
            except OSError:
                pass
            raise
