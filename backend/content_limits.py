"""Shared content processing budgets, safe streaming, bounded archive/image helpers, and worker pools (#222).

Enforces explicit, configurable limits across downloads, uploads, archive decompression
(including nested archives and merged packs sharing one aggregate budget), JAR/modpack
metadata, and image decoding. Heavy blocking work runs in dedicated bounded worker pools
(separating long extractions from fast metadata/icon jobs) with execution-based deadlines,
queue-expiration dropping, commit gates, and worker-exit synchronization before cleanup.
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import contextlib
import io
import os
import secrets
import stat
import struct
import threading
import time
import zipfile
from typing import Any, Callable, Iterator, Optional, Tuple, TypeVar

import httpx

from . import disk_space, safe_files
from .published_files import PublishedFile

T = TypeVar("T")

CHUNK_SIZE = 64 * 1024


def _env_int(name: str, default: int, *, minimum: int = 1) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        return default
    return max(minimum, value)


def _env_float(name: str, default: float, *, minimum: float = 1.0) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw.strip())
    except ValueError:
        return default
    return max(minimum, value)


# Transfer / download / upload limits (configurable via ISOPOD_* env vars, always bounded)
MAX_IMAGE_BYTES = _env_int("ISOPOD_MAX_IMAGE_BYTES", 5 * 1024 * 1024)                          # 5 MiB
MAX_MRPACK_BYTES = _env_int("ISOPOD_MAX_MRPACK_BYTES", 256 * 1024 * 1024)                      # 256 MiB
MAX_MOD_JAR_BYTES = _env_int("ISOPOD_MAX_MOD_JAR_BYTES", 512 * 1024 * 1024)                    # 512 MiB
MAX_RESOURCE_PACK_DOWNLOAD_BYTES = _env_int("ISOPOD_MAX_RESOURCE_PACK_DOWNLOAD_BYTES", 512 * 1024 * 1024)  # 512 MiB
MAX_ADDON_UPLOAD_BYTES = _env_int("ISOPOD_MAX_ADDON_UPLOAD_BYTES", 512 * 1024 * 1024)          # 512 MiB
MAX_IMPORT_ARCHIVE_BYTES = _env_int("ISOPOD_MAX_IMPORT_ARCHIVE_BYTES", 10 * 1024 * 1024 * 1024)  # 10 GiB

# Archive expansion limits
IMPORT_MAX_MEMBERS = _env_int("ISOPOD_IMPORT_MAX_MEMBERS", 250_000)
IMPORT_MAX_MEMBER_BYTES = _env_int("ISOPOD_IMPORT_MAX_MEMBER_BYTES", 2 * 1024 * 1024 * 1024)   # 2 GiB
IMPORT_MAX_EXPANDED_BYTES = _env_int("ISOPOD_IMPORT_MAX_EXPANDED_BYTES", 20 * 1024 * 1024 * 1024)  # 20 GiB

RESOURCE_PACK_MAX_MEMBERS = _env_int("ISOPOD_RESOURCE_PACK_MAX_MEMBERS", 100_000)
RESOURCE_PACK_MAX_MEMBER_BYTES = _env_int("ISOPOD_RESOURCE_PACK_MAX_MEMBER_BYTES", 128 * 1024 * 1024)  # 128 MiB
RESOURCE_PACK_MAX_EXPANDED_BYTES = _env_int("ISOPOD_RESOURCE_PACK_MAX_EXPANDED_BYTES", 2 * 1024 * 1024 * 1024)  # 2 GiB

MODPACK_MAX_MEMBERS = _env_int("ISOPOD_MODPACK_MAX_MEMBERS", 50_000)
MODPACK_MAX_METADATA_BYTES = _env_int("ISOPOD_MODPACK_MAX_METADATA_BYTES", 32 * 1024 * 1024)   # 32 MiB

JAR_MAX_MEMBERS = _env_int("ISOPOD_JAR_MAX_MEMBERS", 50_000)
JAR_MAX_METADATA_BYTES = _env_int("ISOPOD_JAR_MAX_METADATA_BYTES", 4 * 1024 * 1024)            # 4 MiB
JAR_MAX_ICON_BYTES = _env_int("ISOPOD_JAR_MAX_ICON_BYTES", 4 * 1024 * 1024)                    # 4 MiB
JAR_MAX_TOTAL_READ_BYTES = _env_int("ISOPOD_JAR_MAX_TOTAL_READ_BYTES", 16 * 1024 * 1024)       # 16 MiB

ROLLBACK_NESTED_JAR_MAX_BYTES = _env_int("ISOPOD_ROLLBACK_NESTED_JAR_MAX_BYTES", 64 * 1024 * 1024)   # 64 MiB
ROLLBACK_MAX_TOTAL_READ_BYTES = _env_int("ISOPOD_ROLLBACK_MAX_TOTAL_READ_BYTES", 128 * 1024 * 1024)  # 128 MiB
ROLLBACK_MAX_NESTED_JARS = _env_int("ISOPOD_ROLLBACK_MAX_NESTED_JARS", 128)

# Image decoding limits
MAX_IMAGE_DIMENSION = _env_int("ISOPOD_MAX_IMAGE_DIMENSION", 4096)
MAX_IMAGE_PIXELS = _env_int("ISOPOD_MAX_IMAGE_PIXELS", 4096 * 4096)
ALLOWED_IMAGE_FORMATS = {"PNG", "JPEG", "WEBP", "GIF", "BMP", "ICO"}

# Bounded worker pools & execution deadlines
CONTENT_WORKER_CONCURRENCY = _env_int("ISOPOD_CONTENT_WORKER_CONCURRENCY", 4)
CONTENT_WORKER_MAX_PENDING = _env_int("ISOPOD_CONTENT_WORKER_MAX_PENDING", 24)
EXTRACT_WORKER_CONCURRENCY = _env_int("ISOPOD_EXTRACT_WORKER_CONCURRENCY", 2)
EXTRACT_WORKER_MAX_PENDING = _env_int("ISOPOD_EXTRACT_WORKER_MAX_PENDING", 8)
DEFAULT_DOWNLOAD_DEADLINE = _env_float("ISOPOD_DOWNLOAD_DEADLINE_SECONDS", 300.0)
DEFAULT_METADATA_DEADLINE = _env_float("ISOPOD_METADATA_DEADLINE_SECONDS", 60.0)
DEFAULT_IMAGE_DEADLINE = _env_float("ISOPOD_IMAGE_DEADLINE_SECONDS", 30.0)
DEFAULT_EXTRACT_DEADLINE = _env_float("ISOPOD_EXTRACT_DEADLINE_SECONDS", 600.0)


def format_limit(num_bytes: int) -> str:
    if num_bytes >= 1024 * 1024 * 1024 and num_bytes % (1024 * 1024 * 1024) == 0:
        return f"{num_bytes // (1024 * 1024 * 1024)} GB"
    if num_bytes >= 1024 * 1024:
        return f"{max(1, num_bytes // (1024 * 1024))} MB"
    if num_bytes >= 1024:
        return f"{max(1, num_bytes // 1024)} KB"
    return f"{num_bytes} bytes"


class ContentLimitError(ValueError):
    """Raised when a transfer, archive, metadata entry, image, or worker exceeds its budget."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


class ArchiveBudget:
    """Aggregate budget shared across an archive and any nested archives or merged packs.

    Enforces member count, per-member expanded size (verified against actual decompressed
    chunks), total expanded bytes, nesting depth, execution deadlines, cooperative cancellation,
    and a thread-safe commit gate so timed-out jobs cannot commit after timeout is reported.
    """

    def __init__(
        self,
        *,
        max_members: int,
        max_member_bytes: int,
        max_total_bytes: int,
        max_depth: int = 2,
        deadline_seconds: Optional[float] = None,
        label: str = "Archive",
    ):
        self.max_members = max_members
        self.max_member_bytes = max_member_bytes
        self.max_total_bytes = max_total_bytes
        self.max_depth = max_depth
        self.deadline_seconds = deadline_seconds
        self.label = label
        self.members = 0
        self.declared_bytes = 0
        self.total_bytes = 0
        self._state_lock = threading.Lock()
        self._deadline = (time.monotonic() + deadline_seconds) if deadline_seconds is not None else None
        self._cancelled = threading.Event()
        self._committing = False
        self._committed = False

    def start_execution(self, deadline_seconds: Optional[float] = None) -> None:
        """Reset the execution deadline when the worker actually begins executing."""
        duration = self.deadline_seconds if deadline_seconds is None else deadline_seconds
        with self._state_lock:
            if duration is not None:
                self._deadline = time.monotonic() + duration

    def cancel(self) -> bool:
        """Cancel work if it has not yet entered commit. Returns False if already committing/committed."""
        with self._state_lock:
            if self._committing or self._committed:
                return False
            self._cancelled.set()
            return True

    def begin_commit(self) -> None:
        """Enter the irreversible commit phase; fails if cancelled or timed out beforehand."""
        with self._state_lock:
            if self._cancelled.is_set():
                raise ContentLimitError(f"{self.label} processing was cancelled.", status_code=499)
            if self._deadline is not None and time.monotonic() > self._deadline:
                self._cancelled.set()
                raise ContentLimitError(f"{self.label} processing timed out.", status_code=504)
            self._committing = True

    def mark_committed(self) -> None:
        with self._state_lock:
            self._committed = True

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()

    @property
    def committing(self) -> bool:
        with self._state_lock:
            return self._committing

    @property
    def committed(self) -> bool:
        with self._state_lock:
            return self._committed

    def check_deadline(self) -> None:
        if self._cancelled.is_set():
            raise ContentLimitError(f"{self.label} processing was cancelled.", status_code=499)
        if self._deadline is not None and time.monotonic() > self._deadline:
            raise ContentLimitError(f"{self.label} processing timed out.", status_code=504)

    def enter_nested(self, depth: int) -> None:
        self.check_deadline()
        if depth > self.max_depth:
            raise ContentLimitError(
                f"{self.label} exceeds maximum nesting depth ({self.max_depth}).",
                status_code=400,
            )

    def count_member(self, info: zipfile.ZipInfo, *, check_declared_size: bool = True) -> None:
        self.check_deadline()
        self.members += 1
        if self.members > self.max_members:
            raise ContentLimitError(
                f"{self.label} has more than {self.max_members:,} entries.",
                status_code=400,
            )
        if check_declared_size:
            if info.file_size > self.max_member_bytes:
                raise ContentLimitError(
                    f"{self.label} entry '{info.filename}' exceeds the {format_limit(self.max_member_bytes)} per-file limit.",
                    status_code=400,
                )
            self.declared_bytes += info.file_size
            if self.declared_bytes > self.max_total_bytes:
                raise ContentLimitError(
                    f"{self.label} unpacks to more than {format_limit(self.max_total_bytes)}.",
                    status_code=400,
                )

    def consume_bytes(self, n: int, member_so_far: int, filename: str, member_limit: Optional[int] = None) -> None:
        self.check_deadline()
        effective_limit = self.max_member_bytes if member_limit is None else min(self.max_member_bytes, member_limit)
        if member_so_far > effective_limit:
            raise ContentLimitError(
                f"{self.label} entry '{filename}' exceeds the {format_limit(effective_limit)} per-file limit.",
                status_code=400,
            )
        self.total_bytes += n
        if self.total_bytes > self.max_total_bytes:
            raise ContentLimitError(
                f"{self.label} unpacks to more than {format_limit(self.max_total_bytes)}.",
                status_code=400,
            )


class _SmallReads:
    """A file that refuses to read more than `limit` bytes at once."""

    def __init__(self, file: Any, limit: int, label: str):
        self._file, self.limit, self._label = file, limit, label

    def read(self, size: int = -1) -> bytes:
        if self.limit and not 0 <= size <= self.limit:
            raise ContentLimitError(f"{self._label} has too many files.", status_code=413)
        return self._file.read(size)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._file, name)


@contextlib.contextmanager
def open_zip(data: Any, *, max_directory_bytes: int, label: str) -> Iterator[zipfile.ZipFile]:
    """A zip from a path or file. ZipFile makes an object for each file it lists before any of them can be counted, so
    a list that's too long is refused before it's read."""
    with contextlib.ExitStack() as stack:
        file = _SmallReads(stack.enter_context(open(data, "rb")) if isinstance(data, str) else data, max_directory_bytes, label)
        z = stack.enter_context(zipfile.ZipFile(file))
        file.limit = 0
        yield z


def is_zip_symlink(info: zipfile.ZipInfo) -> bool:
    return stat.S_ISLNK(info.external_attr >> 16)


def safe_extract_target(root: str, member_name: str) -> Optional[str]:
    """Return a normalized path strictly inside root, or None on traversal / absolute paths."""
    normalized = member_name.replace("\\", "/")
    parts = [p for p in normalized.split("/") if p not in ("", ".")]
    if normalized.startswith("/") or (parts and ":" in parts[0]) or ".." in parts:
        return None
    if not parts:
        return None
    base = os.path.realpath(root)
    target = os.path.realpath(os.path.join(base, *parts))
    return target if target.startswith(base + os.sep) else None


def read_zip_member(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    budget: ArchiveBudget,
    *,
    max_bytes: Optional[int] = None,
) -> bytes:
    """Stream-read one zip member while enforcing actual decompressed byte budgets."""
    budget.check_deadline()
    effective_limit = budget.max_member_bytes if max_bytes is None else min(budget.max_member_bytes, max_bytes)
    if info.file_size > effective_limit:
        raise ContentLimitError(
            f"{budget.label} entry '{info.filename}' exceeds the {format_limit(effective_limit)} per-file limit.",
            status_code=400,
        )
    buf = io.BytesIO()
    member_bytes = 0
    with zf.open(info, "r") as src:
        while True:
            chunk = src.read(CHUNK_SIZE)
            if not chunk:
                break
            member_bytes += len(chunk)
            budget.consume_bytes(len(chunk), member_bytes, info.filename, member_limit=effective_limit)
            buf.write(chunk)
    return buf.getvalue()


def extract_zip_member(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    target_path: str,
    budget: ArchiveBudget,
    check: Callable[[], None] = lambda: None,
) -> int:
    """Stream-extract one zip member to target_path while enforcing actual decompressed byte budgets.
    `check` is called all the time and can raise an error to stop."""
    check()
    budget.check_deadline()
    os.makedirs(os.path.dirname(target_path), exist_ok=True)
    member_bytes = 0
    with zf.open(info, "r") as src, open(target_path, "wb") as out:
        while True:
            chunk = src.read(CHUNK_SIZE)
            if not chunk:
                break
            member_bytes += len(chunk)
            budget.consume_bytes(len(chunk), member_bytes, info.filename)
            check()
            out.write(chunk)
    return member_bytes


def extract_zip_archive(
    archive_path: str,
    extract_dir: str,
    budget: ArchiveBudget,
    *,
    reject_symlinks: bool = True,
) -> None:
    """Safely extract a zip archive into extract_dir while enforcing ArchiveBudget."""
    budget.check_deadline()
    extract_root = os.path.realpath(extract_dir)
    os.makedirs(extract_root, exist_ok=True)
    with zipfile.ZipFile(archive_path, "r") as zipf:
        infos = zipf.infolist()
        for info in infos:
            budget.count_member(info)
            if reject_symlinks and is_zip_symlink(info):
                raise ContentLimitError(
                    f"{budget.label} contains a symbolic link ({info.filename}).",
                    status_code=400,
                )
        what = f"this {budget.label.lower()}"
        try:
            disk_space.require(extract_root, sum(info.file_size for info in infos), what)
            # Small files take more room than their size, and other work may be using the disk too
            with disk_space.guard(extract_root, what) as check:
                for info in infos:
                    budget.check_deadline()
                    target_file = safe_extract_target(extract_root, info.filename)
                    if target_file is None:
                        continue
                    if info.is_dir():
                        check()
                        os.makedirs(target_file, exist_ok=True)
                    else:
                        extract_zip_member(zipf, info, target_file, budget, check)
        except disk_space.NotEnoughSpace as e:
            raise ContentLimitError(str(e), status_code=507) from e


def _check_ico_entry_sizes(img: Any, dim_limit: int, pixel_limit: int, label: str) -> None:
    """Check embedded ICO frame sizes before decoding so oversized frames are rejected early."""
    ico = getattr(img, "ico", None)
    entries = getattr(ico, "entry", None) if ico is not None else None
    if not entries:
        return
    for entry in entries:
        w = getattr(entry, "width", 0) or 0
        h = getattr(entry, "height", 0) or 0
        if w <= 0 or h <= 0 or w > dim_limit or h > dim_limit or w * h > pixel_limit:
            raise ContentLimitError(
                f"{label} dimensions exceed the maximum allowed ({dim_limit}x{dim_limit}).",
                status_code=400,
            )


def _validate_ico_before_open(raw_bytes: bytes, dim_limit: int, pixel_limit: int, label: str) -> None:
    """Inspect ICO directory and embedded PNG/BMP frame headers before Pillow decodes anything (#223).

    Pillow's IcoImageFile._open() decodes an embedded frame during Image.open(), before
    callers can inspect img.size. Pre-checking directory entries and embedded PNG IHDR /
    BMP DIB headers rejects oversized or malformed ICO files before any pixel allocation.
    """
    if len(raw_bytes) < 6 or raw_bytes[:4] != b"\x00\x00\x01\x00":
        return
    count = struct.unpack_from("<H", raw_bytes, 4)[0]
    if count == 0 or count > 64 or 6 + count * 16 > len(raw_bytes):
        raise ContentLimitError(f"Invalid {label.lower()} data.", status_code=400)

    data_start = 6 + count * 16
    for i in range(count):
        w_byte, h_byte, _colors, _reserved, _planes, _bpp, size_bytes, offset = struct.unpack_from(
            "<BBBBHHII", raw_bytes, 6 + i * 16
        )
        width = 256 if w_byte == 0 else w_byte
        height = 256 if h_byte == 0 else h_byte
        if width <= 0 or height <= 0 or width > dim_limit or height > dim_limit or width * height > pixel_limit:
            raise ContentLimitError(
                f"{label} dimensions exceed the maximum allowed ({dim_limit}x{dim_limit}).",
                status_code=400,
            )
        if size_bytes == 0 or offset < data_start or offset + size_bytes > len(raw_bytes):
            raise ContentLimitError(f"Invalid {label.lower()} data.", status_code=400)
        frame = raw_bytes[offset:offset + size_bytes]
        if frame.startswith(b"\x89PNG\r\n\x1a\n"):
            if len(frame) < 24 or frame[12:16] != b"IHDR":
                raise ContentLimitError(f"Invalid {label.lower()} data.", status_code=400)
            pw, ph = struct.unpack_from(">II", frame, 16)
            if pw <= 0 or ph <= 0 or pw > dim_limit or ph > dim_limit or pw * ph > pixel_limit:
                raise ContentLimitError(
                    f"{label} dimensions exceed the maximum allowed ({dim_limit}x{dim_limit}).",
                    status_code=400,
                )
        elif len(frame) >= 12:
            dib_size = struct.unpack_from("<I", frame, 0)[0]
            if dib_size >= 40:
                bw, bh_raw = struct.unpack_from("<ii", frame, 4)
                bh = abs(bh_raw) // 2
                if bw <= 0 or bh <= 0 or bw > dim_limit or bh > dim_limit or bw * bh > pixel_limit:
                    raise ContentLimitError(
                        f"{label} dimensions exceed the maximum allowed ({dim_limit}x{dim_limit}).",
                        status_code=400,
                    )


def validate_image_bytes(
    raw_bytes: bytes,
    *,
    max_bytes: Optional[int] = None,
    max_dimension: Optional[int] = None,
    max_pixels: Optional[int] = None,
    label: str = "Image",
) -> Tuple[str, Tuple[int, int]]:
    """Validate image bytes (size, allowed decoders, pre-ICO size checks, dimensions, pixel count, full decode)."""
    from PIL import Image, UnidentifiedImageError

    byte_limit = MAX_IMAGE_BYTES if max_bytes is None else max_bytes
    dim_limit = MAX_IMAGE_DIMENSION if max_dimension is None else max_dimension
    pixel_limit = MAX_IMAGE_PIXELS if max_pixels is None else max_pixels

    if not raw_bytes:
        raise ContentLimitError(f"{label} is empty.", status_code=400)
    if len(raw_bytes) > byte_limit:
        raise ContentLimitError(
            f"{label} exceeds the {format_limit(byte_limit)} size limit.",
            status_code=413,
        )
    if raw_bytes[:4] == b"\x00\x00\x01\x00":
        _validate_ico_before_open(raw_bytes, dim_limit, pixel_limit, label)

    allowed_list = sorted(ALLOWED_IMAGE_FORMATS)
    try:
        with Image.open(io.BytesIO(raw_bytes), formats=allowed_list) as img:
            fmt = (img.format or "").upper()
            if fmt not in ALLOWED_IMAGE_FORMATS:
                raise ContentLimitError(
                    f"Unsupported {label.lower()} format. Allowed: PNG, JPEG, WebP, GIF, BMP, ICO.",
                    status_code=400,
                )
            if fmt == "ICO":
                _check_ico_entry_sizes(img, dim_limit, pixel_limit, label)
            width, height = img.size
            if (
                width <= 0
                or height <= 0
                or width > dim_limit
                or height > dim_limit
                or width * height > pixel_limit
            ):
                raise ContentLimitError(
                    f"{label} dimensions exceed the maximum allowed ({dim_limit}x{dim_limit}).",
                    status_code=400,
                )
            img.load()
            return fmt, (width, height)
    except ContentLimitError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning, OSError, ValueError, SyntaxError) as e:
        raise ContentLimitError(f"Invalid {label.lower()} data.", status_code=400) from e


def decode_icon_png(
    raw_bytes: bytes,
    *,
    size: Tuple[int, int] = (64, 64),
    max_bytes: Optional[int] = None,
    max_dimension: Optional[int] = None,
    max_pixels: Optional[int] = None,
    label: str = "Icon",
) -> bytes:
    """Validate, decode, and canonicalize an image into a bounded PNG."""
    from PIL import Image, UnidentifiedImageError

    validate_image_bytes(
        raw_bytes,
        max_bytes=max_bytes,
        max_dimension=max_dimension,
        max_pixels=max_pixels,
        label=label,
    )
    allowed_list = sorted(ALLOWED_IMAGE_FORMATS)
    try:
        with Image.open(io.BytesIO(raw_bytes), formats=allowed_list) as img:
            rgba = img.convert("RGBA")
            resized = rgba.resize(size, Image.Resampling.LANCZOS)
            out = io.BytesIO()
            resized.save(out, format="PNG")
            return out.getvalue()
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as e:
        raise ContentLimitError(f"Invalid {label.lower()} data.", status_code=400) from e


def _part_path(dest_path: str) -> str:
    parent = os.path.dirname(os.path.abspath(dest_path))
    base = os.path.basename(dest_path)
    return os.path.join(parent, f".{base}.{secrets.token_hex(6)}.part")


def _cleanup_quietly(path: Optional[str]) -> None:
    if not path:
        return
    try:
        if os.path.lexists(path):
            os.remove(path)
    except OSError:
        pass


def _safe_call(fn: Optional[Callable[[], Any]]) -> None:
    if fn is None:
        return
    try:
        fn()
    except Exception:
        pass


async def save_upload_bounded(
    upload_file: Any,
    dest_path: str,
    *,
    max_bytes: int,
    label: str = "Upload",
    check: Callable[[], None] = lambda: None,
) -> int:
    """Stream an UploadFile to dest_path atomically with a hard byte budget and cleanup on failure.
    `check` is called all the time and can raise an error to stop."""
    os.makedirs(os.path.dirname(os.path.abspath(dest_path)), exist_ok=True)
    if os.path.islink(dest_path):
        raise ContentLimitError(f"Refusing to overwrite symlinked path for {label.lower()}.", status_code=400)
    tmp_path = _part_path(dest_path)
    written = 0
    try:
        with safe_files.open_new(tmp_path) as out:
            while True:
                chunk = await upload_file.read(CHUNK_SIZE)
                if not chunk:
                    break
                written += len(chunk)
                if written > max_bytes:
                    raise ContentLimitError(
                        f"{label} exceeds the {format_limit(max_bytes)} upload limit.",
                        status_code=413,
                    )
                check()
                out.write(chunk)
        os.replace(tmp_path, dest_path)
        tmp_path = None
        return written
    finally:
        _cleanup_quietly(tmp_path)


async def stream_download_bytes(
    client: httpx.AsyncClient,
    url: str,
    *,
    max_bytes: int,
    deadline_seconds: Optional[float] = None,
    follow_redirects: bool = True,
    headers: Optional[dict] = None,
    label: str = "Download",
) -> bytes:
    """Download an HTTP response into memory with Content-Length, byte-budget, and deadline checks."""
    effective_deadline = DEFAULT_DOWNLOAD_DEADLINE if deadline_seconds is None else deadline_seconds
    deadline = time.monotonic() + effective_deadline
    buf = io.BytesIO()
    total = 0
    kwargs: dict = {"follow_redirects": follow_redirects}
    if headers is not None:
        kwargs["headers"] = headers
    async with client.stream("GET", url, **kwargs) as response:
        if response.status_code != 200:
            raise ContentLimitError(
                f"{label} failed with HTTP {response.status_code}.",
                status_code=502,
            )
        cl = response.headers.get("content-length")
        if cl and cl.isdigit() and int(cl) > max_bytes:
            raise ContentLimitError(
                f"{label} exceeds the {format_limit(max_bytes)} download limit.",
                status_code=413,
            )
        async for chunk in response.aiter_bytes(CHUNK_SIZE):
            if time.monotonic() > deadline:
                raise ContentLimitError(f"{label} timed out.", status_code=504)
            total += len(chunk)
            if total > max_bytes:
                raise ContentLimitError(
                    f"{label} exceeds the {format_limit(max_bytes)} download limit.",
                    status_code=413,
                )
            buf.write(chunk)
    return buf.getvalue()


async def stream_download_to_file(
    client: httpx.AsyncClient,
    url: str,
    dest_path: str,
    *,
    max_bytes: int,
    deadline_seconds: Optional[float] = None,
    follow_redirects: bool = True,
    headers: Optional[dict] = None,
    label: str = "Download",
    published: Optional[PublishedFile] = None,
    on_progress: Callable[[int], None] = lambda total: None,
) -> int:
    """Download an HTTP response to dest_path atomically, deleting partial files on any error.
    With `published`, a download that isn't that file raises MismatchError and dest_path stays as it was.
    `on_progress` gets the bytes so far all the time, and can raise an error to stop."""
    os.makedirs(os.path.dirname(os.path.abspath(dest_path)), exist_ok=True)
    if os.path.islink(dest_path):
        raise ContentLimitError(f"Refusing to overwrite symlinked path for {label.lower()}.", status_code=400)
    tmp_path = _part_path(dest_path)
    effective_deadline = DEFAULT_DOWNLOAD_DEADLINE if deadline_seconds is None else deadline_seconds
    deadline = time.monotonic() + effective_deadline
    total = 0
    checker = published.checker() if published else None
    kwargs: dict = {"follow_redirects": follow_redirects}
    if headers is not None:
        kwargs["headers"] = headers
    try:
        async with client.stream("GET", url, **kwargs) as response:
            if response.status_code != 200:
                raise ContentLimitError(
                    f"{label} failed with HTTP {response.status_code}.",
                    status_code=502,
                )
            cl = response.headers.get("content-length")
            if cl and cl.isdigit() and int(cl) > max_bytes:
                raise ContentLimitError(
                    f"{label} exceeds the {format_limit(max_bytes)} download limit.",
                    status_code=413,
                )
            with safe_files.open_new(tmp_path) as out:
                async for chunk in response.aiter_bytes(CHUNK_SIZE):
                    if time.monotonic() > deadline:
                        raise ContentLimitError(f"{label} timed out.", status_code=504)
                    total += len(chunk)
                    if total > max_bytes:
                        raise ContentLimitError(
                            f"{label} exceeds the {format_limit(max_bytes)} download limit.",
                            status_code=413,
                        )
                    if checker:
                        checker.update(chunk)
                    on_progress(total)
                    out.write(chunk)
        if checker:
            checker.finish()
        os.replace(tmp_path, dest_path)
        tmp_path = None
        return total
    finally:
        _cleanup_quietly(tmp_path)


class BoundedWorkerPool:
    """Bounded thread pool for blocking content work with admission cap, queue drop,
    execution-based deadlines, commit awareness, and worker-exit wait on cancellation."""

    def __init__(
        self,
        max_workers: int = CONTENT_WORKER_CONCURRENCY,
        max_pending: int = CONTENT_WORKER_MAX_PENDING,
        *,
        thread_name_prefix: str = "isopod-content",
        cancel_grace: float = 5.0,
    ):
        self.max_workers = max(1, max_workers)
        self.max_pending = max(self.max_workers, max_pending)
        self.cancel_grace = cancel_grace
        self._executor = ThreadPoolExecutor(
            max_workers=self.max_workers,
            thread_name_prefix=thread_name_prefix,
        )
        self._lock = threading.Lock()
        self._inflight = 0

    @property
    def inflight(self) -> int:
        with self._lock:
            return self._inflight

    async def run(
        self,
        fn: Callable[..., T],
        *args: Any,
        timeout: Optional[float] = None,
        queue_timeout: Optional[float] = None,
        budget: Optional[ArchiveBudget] = None,
        cancel_grace: Optional[float] = None,
        on_late_cleanup: Optional[Callable[[], Any]] = None,
        **kwargs: Any,
    ) -> T:
        with self._lock:
            if self._inflight >= self.max_pending:
                raise ContentLimitError(
                    "Isopod is busy processing other files. Try again in a moment.",
                    status_code=503,
                )
            self._inflight += 1

        loop = asyncio.get_running_loop()
        started_fut: asyncio.Future = loop.create_future()
        state_lock = threading.Lock()
        started = False
        dropped = False
        label = budget.label if budget is not None else "Content"
        grace = self.cancel_grace if cancel_grace is None else cancel_grace

        def _mark_started_on_loop() -> None:
            if not started_fut.done():
                started_fut.set_result(True)

        def _task() -> T:
            nonlocal started
            try:
                with state_lock:
                    if dropped or (budget is not None and budget.cancelled):
                        raise ContentLimitError(f"{label} processing timed out while queued.", status_code=504)
                    started = True
                try:
                    loop.call_soon_threadsafe(_mark_started_on_loop)
                except RuntimeError:
                    pass
                if budget is not None:
                    exec_deadline = timeout if timeout is not None else budget.deadline_seconds
                    budget.start_execution(exec_deadline)
                return fn(*args, **kwargs)
            finally:
                with self._lock:
                    self._inflight -= 1

        fut = loop.run_in_executor(self._executor, _task)

        def _swallow_bg(f: asyncio.Future) -> None:
            if not f.cancelled():
                try:
                    f.exception()
                except Exception:
                    pass
            _safe_call(on_late_cleanup)

        # Phase 1: wait for a worker thread to pick up the job; drop it cleanly if it expires in queue.
        q_wait = queue_timeout if queue_timeout is not None else timeout
        if q_wait is not None:
            try:
                await asyncio.wait_for(asyncio.shield(started_fut), timeout=q_wait)
            except asyncio.TimeoutError:
                with state_lock:
                    if not started:
                        dropped = True
                        if budget is not None:
                            budget.cancel()
                        fut.cancel()
                        fut.add_done_callback(_swallow_bg)
                        raise ContentLimitError(f"{label} processing timed out while queued.", status_code=504)
            except asyncio.CancelledError:
                with state_lock:
                    if not started:
                        dropped = True
                        if budget is not None:
                            budget.cancel()
                        fut.cancel()
                        fut.add_done_callback(_swallow_bg)
                        raise
                # Job already started on worker thread; cancel cooperatively and wait for exit below.
                if budget is not None:
                    budget.cancel()
                try:
                    await asyncio.wait_for(asyncio.shield(fut), timeout=grace)
                except Exception:
                    fut.add_done_callback(_swallow_bg)
                raise

        # Phase 2: worker is executing; apply execution deadline and synchronize exit/commit on timeout.
        try:
            if timeout is not None:
                return await asyncio.wait_for(asyncio.shield(fut), timeout=timeout)
            return await fut
        except asyncio.TimeoutError:
            cancelled = budget.cancel() if budget is not None else True
            if not cancelled:
                # Worker already entered commit (or committed); wait for commit and return truthfully.
                return await asyncio.shield(fut)
            # Worker was cancelled before commit; wait for it to exit so caller cleanup never races.
            try:
                result = await asyncio.wait_for(asyncio.shield(fut), timeout=grace)
                if budget is not None and budget.committed:
                    return result
            except asyncio.TimeoutError:
                fut.add_done_callback(_swallow_bg)
            except Exception:
                pass
            raise ContentLimitError(f"{label} processing timed out.", status_code=504)
        except asyncio.CancelledError:
            if budget is not None:
                budget.cancel()
            try:
                await asyncio.wait_for(asyncio.shield(fut), timeout=grace)
            except Exception:
                fut.add_done_callback(_swallow_bg)
            raise

    def shutdown(self, wait: bool = False) -> None:
        self._executor.shutdown(wait=wait)


small_worker_pool = BoundedWorkerPool(
    max_workers=CONTENT_WORKER_CONCURRENCY,
    max_pending=CONTENT_WORKER_MAX_PENDING,
    thread_name_prefix="isopod-content-fast",
)
extract_worker_pool = BoundedWorkerPool(
    max_workers=EXTRACT_WORKER_CONCURRENCY,
    max_pending=EXTRACT_WORKER_MAX_PENDING,
    thread_name_prefix="isopod-content-extract",
)
# Backward-compatible alias for small/default jobs
default_worker_pool = small_worker_pool


async def run_bounded(
    fn: Callable[..., T],
    *args: Any,
    timeout: Optional[float] = None,
    queue_timeout: Optional[float] = None,
    budget: Optional[ArchiveBudget] = None,
    pool: str = "fast",
    cancel_grace: Optional[float] = None,
    on_late_cleanup: Optional[Callable[[], Any]] = None,
    **kwargs: Any,
) -> T:
    """Run blocking content parsing/extraction/decoding in the appropriate bounded worker pool."""
    target_pool = extract_worker_pool if pool == "extract" else small_worker_pool
    return await target_pool.run(
        fn,
        *args,
        timeout=timeout,
        queue_timeout=queue_timeout,
        budget=budget,
        cancel_grace=cancel_grace,
        on_late_cleanup=on_late_cleanup,
        **kwargs,
    )
