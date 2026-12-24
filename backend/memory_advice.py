"""How much RAM (Java heap) to give a server, suggested from the mods it runs (#284).

Every server used to get the Settings default of 1G. Modded servers load every mod's classes,
registries and recipes into the heap before the world starts, so a pack with hundreds of mods
ran out of memory during loading and crash-looped.

A modpack that states its own recommended RAM (CurseForge's manifest.json can carry
`minecraft.recommendedRam`, in MB) gets that. Otherwise the suggestion grows with the number
of server-side mods. It is capped to the memory Docker has, leaving room for the JVM's own
memory outside the heap and for Isopod, so it never suggests more than the machine can start.
"""
import asyncio
import io
import json
import math
import time
import zipfile
from typing import Any, Callable, Optional, Tuple, TypeVar

import httpx

from . import content_limits

T = TypeVar("T")

GIB = 1024 ** 3
MIB = 1024 ** 2

# (fewer than this many mods, heap in GB). Server-side mod counts from popular packs:
# small Fabric packs 30-80, kitchen-sink packs like All the Mods 300-500.
MOD_COUNT_STEPS = [(1, 2), (50, 3), (150, 4), (300, 6)]
LARGEST_PACK_GB = 8

# The heap is not all the memory Java uses; metaspace, threads and native buffers come on top,
# and Isopod and the OS need some too.
HOST_RESERVE_GB = 2
MIN_GB = 1

# Without range requests the whole archive is downloaded; past this it isn't worth it.
MAX_ARCHIVE_BYTES = content_limits.MAX_MRPACK_BYTES
MAX_RANGE_READ_BYTES = content_limits.MODPACK_MAX_METADATA_BYTES
MAX_RANGE_REQUESTS = 64

# (source, version id) -> (mod count, recommended MB or None)
_pack_cache = {}


def gb_for_mods(mod_count: int) -> int:
    for below, gb in MOD_COUNT_STEPS:
        if mod_count < below:
            return gb
    return LARGEST_PACK_GB


def host_limit_gb(host_memory: Optional[int]) -> Optional[int]:
    """The largest heap, in whole GB, that still fits on a Docker host with this much memory."""
    if not host_memory:
        return None
    return max(MIN_GB, math.floor(host_memory / GIB) - HOST_RESERVE_GB)


def suggest(mod_count: int, recommended_mb: Optional[int] = None, host_memory: Optional[int] = None) -> dict:
    """The RAM to suggest, as a MEMORY value like "6G", and why."""
    if recommended_mb and recommended_mb > 0:
        # Packs write 8 GB as 8192 or as 8196 and the like; don't round that up to 9G
        wanted = max(MIN_GB, math.ceil(recommended_mb / 1024 - 0.05))
        basis = "pack"
    else:
        wanted = gb_for_mods(mod_count)
        basis = "mods"
    limit = host_limit_gb(host_memory)
    gb = min(wanted, limit) if limit else wanted
    return {
        "memory": f"{gb}G",
        "wanted": f"{wanted}G",
        "capped": gb < wanted,
        "mods": mod_count,
        "basis": basis,
        "host_memory": host_memory,
    }


def _zip(data):
    return zipfile.ZipFile(io.BytesIO(data) if isinstance(data, (bytes, bytearray)) else data)


def mrpack_counts(data) -> Tuple[int, Optional[int]]:
    """Server-side mods in a Modrinth .mrpack. Modrinth packs don't state a recommended RAM."""
    budget = content_limits.ArchiveBudget(
        max_members=content_limits.MODPACK_MAX_MEMBERS,
        max_member_bytes=content_limits.MODPACK_MAX_METADATA_BYTES,
        max_total_bytes=content_limits.MODPACK_MAX_METADATA_BYTES,
        deadline_seconds=content_limits.DEFAULT_METADATA_DEADLINE,
        label="Modpack archive",
    )
    with _zip(data) as z:
        for info in z.infolist():
            budget.count_member(info, check_declared_size=False)
        index_info = z.getinfo("modrinth.index.json")
        raw = content_limits.read_zip_member(z, index_info, budget, max_bytes=content_limits.MODPACK_MAX_METADATA_BYTES)
        index = json.loads(raw.decode("utf-8"))
    count = 0
    for entry in index.get("files") or []:
        path = str(entry.get("path") or "")
        server = (entry.get("env") or {}).get("server")
        if path.startswith("mods/") and server != "unsupported":
            count += 1
    return count, None


def cf_manifest_counts(data) -> Tuple[int, Optional[int]]:
    """Mods in a CurseForge modpack zip, and its recommendedRam in MB when it has one."""
    budget = content_limits.ArchiveBudget(
        max_members=content_limits.MODPACK_MAX_MEMBERS,
        max_member_bytes=content_limits.MODPACK_MAX_METADATA_BYTES,
        max_total_bytes=content_limits.MODPACK_MAX_METADATA_BYTES,
        deadline_seconds=content_limits.DEFAULT_METADATA_DEADLINE,
        label="CurseForge modpack",
    )
    with _zip(data) as z:
        infos = z.infolist()
        for info in infos:
            budget.count_member(info, check_declared_size=False)
        manifest_info = z.getinfo("manifest.json")
        raw = content_limits.read_zip_member(z, manifest_info, budget, max_bytes=content_limits.MODPACK_MAX_METADATA_BYTES)
        manifest = json.loads(raw.decode("utf-8"))
        overrides = str(manifest.get("overrides") or "overrides").strip("/")
        bundled = sum(1 for info in infos
                      if info.filename.startswith(f"{overrides}/mods/") and info.filename.lower().endswith(".jar"))
    files = manifest.get("files") or []
    recommended = (manifest.get("minecraft") or {}).get("recommendedRam")
    try:
        recommended = int(recommended) if recommended else None
    except (TypeError, ValueError):
        recommended = None
    return len(files) + bundled, recommended


class RangeFile(io.RawIOBase):
    """A remote file read with bounded HTTP range requests, so zipfile can pull one entry out of a
    large archive without buffering an unbounded response or making unbounded requests (#222)."""

    def __init__(
        self,
        client: httpx.Client,
        url: str,
        size: int,
        *,
        max_total_bytes: Optional[int] = None,
        max_requests: int = MAX_RANGE_REQUESTS,
        deadline_seconds: Optional[float] = None,
    ):
        self.client, self.url, self.size, self.pos = client, url, size, 0
        self.max_total_bytes = MAX_RANGE_READ_BYTES if max_total_bytes is None else max_total_bytes
        self.max_requests = max_requests
        self.total_read = 0
        self.requests = 0
        effective_deadline = content_limits.DEFAULT_DOWNLOAD_DEADLINE if deadline_seconds is None else deadline_seconds
        self._deadline = time.monotonic() + effective_deadline

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=io.SEEK_SET):
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self.pos, io.SEEK_END: self.size}[whence]
        self.pos = max(0, base + offset)
        return self.pos

    def readinto(self, buffer):
        if self.pos >= self.size or not len(buffer):
            return 0
        if time.monotonic() > self._deadline:
            raise content_limits.ContentLimitError("Modpack inspection timed out.", status_code=504)
        self.requests += 1
        if self.requests > self.max_requests:
            raise content_limits.ContentLimitError("Modpack archive required too many range requests.", status_code=413)
        requested = min(len(buffer), self.size - self.pos)
        end = self.pos + requested - 1
        remaining_budget = self.max_total_bytes - self.total_read
        if remaining_budget <= 0:
            raise content_limits.ContentLimitError("Modpack inspection exceeded the metadata read budget.", status_code=413)
        read_cap = min(requested, remaining_budget)
        out = bytearray()
        with self.client.stream("GET", self.url, headers={"Range": f"bytes={self.pos}-{end}"}, timeout=30.0) as res:
            if res.status_code != 206:
                raise ValueError(f"range request returned {res.status_code}")
            cl = res.headers.get("content-length")
            if cl and cl.isdigit() and int(cl) > requested:
                raise content_limits.ContentLimitError("Range response exceeded requested byte range.", status_code=413)
            for chunk in res.iter_bytes(content_limits.CHUNK_SIZE):
                if time.monotonic() > self._deadline:
                    raise content_limits.ContentLimitError("Modpack inspection timed out.", status_code=504)
                if len(out) + len(chunk) > read_cap:
                    raise content_limits.ContentLimitError("Modpack inspection exceeded the metadata read budget.", status_code=413)
                out.extend(chunk)
        n = len(out)
        buffer[:n] = out
        self.pos += n
        self.total_read += n
        return n


def _stream_download_sync(
    client: httpx.Client,
    url: str,
    *,
    max_bytes: int,
    deadline_seconds: float,
) -> bytes:
    """Stream an HTTP response synchronously with strict Content-Length, byte, and deadline caps."""
    deadline = time.monotonic() + deadline_seconds
    buf = io.BytesIO()
    total = 0
    with client.stream("GET", url, timeout=min(60.0, deadline_seconds)) as res:
        if res.status_code != 200:
            raise ValueError(f"download returned {res.status_code}")
        cl = res.headers.get("content-length")
        if cl and cl.isdigit() and int(cl) > max_bytes:
            raise content_limits.ContentLimitError("Modpack archive is too large to inspect.", status_code=413)
        for chunk in res.iter_bytes(content_limits.CHUNK_SIZE):
            if time.monotonic() > deadline:
                raise content_limits.ContentLimitError("Modpack download timed out.", status_code=504)
            total += len(chunk)
            if total > max_bytes:
                raise content_limits.ContentLimitError("Modpack archive is too large to inspect.", status_code=413)
            buf.write(chunk)
    return buf.getvalue()


def read_archive(url: str, reader: Callable[[Any], T], *, transport: Optional[httpx.BaseTransport] = None, max_read_bytes: Optional[int] = None,
                 buffer_size: int = 256 * 1024, on_size: Callable[[int], object] = lambda size: None) -> T:
    """reader(zip bytes or file) for the archive at url, fetching only what it needs under hard bounds.
    `on_size` gets the archive's size, or 0 if its host doesn't say."""
    with httpx.Client(headers={"User-Agent": "Isopod-Project/Isopod"}, follow_redirects=True, transport=transport) as client:
        # Some CDNs refuse ranges on the address they redirect from, so ask where it lands first
        head = client.head(url, timeout=20.0)
        if head.status_code != 200:
            raise ValueError(f"download returned {head.status_code}")
        final_url = str(head.url)
        size = int(head.headers.get("content-length") or 0)
        on_size(size)
        if size and "bytes" in head.headers.get("accept-ranges", "").lower():
            return reader(io.BufferedReader(RangeFile(client, final_url, size, max_total_bytes=max_read_bytes), buffer_size=buffer_size))
        if size > MAX_ARCHIVE_BYTES:
            raise content_limits.ContentLimitError("Modpack archive is too large to inspect.", status_code=413)
        raw = _stream_download_sync(
            client,
            final_url,
            max_bytes=MAX_ARCHIVE_BYTES,
            deadline_seconds=content_limits.DEFAULT_DOWNLOAD_DEADLINE,
        )
        return reader(io.BytesIO(raw))


async def modrinth_pack(client: httpx.AsyncClient, version_id: str) -> Tuple[int, Optional[int]]:
    key = ("modrinth", version_id)
    if key not in _pack_cache:
        res = await client.get(f"https://api.modrinth.com/v2/version/{version_id}", timeout=20.0)
        if res.status_code != 200:
            raise ValueError(f"Modrinth returned {res.status_code}")
        files = res.json().get("files") or []
        url = next((f.get("url") for f in files if str(f.get("filename", "")).lower().endswith(".mrpack")), None)
        if not url:
            raise ValueError("this version has no .mrpack file")
        _pack_cache[key] = await content_limits.run_bounded(
            read_archive,
            url,
            mrpack_counts,
            timeout=content_limits.DEFAULT_DOWNLOAD_DEADLINE,
        )
    return _pack_cache[key]


async def curseforge_pack(client: httpx.AsyncClient, api_base: str, headers: dict,
                          project_id: int, file_id: int) -> Tuple[int, Optional[int]]:
    key = ("curseforge", str(file_id))
    if key not in _pack_cache:
        res = await client.get(f"{api_base}/mods/{project_id}/files/{file_id}/download-url",
                               headers=headers, timeout=20.0)
        if res.status_code != 200:
            raise ValueError(f"CurseForge returned {res.status_code}")
        url = res.json().get("data")
        if not url:
            raise ValueError("CurseForge gave no download link for this file")
        _pack_cache[key] = await content_limits.run_bounded(
            read_archive,
            url,
            cf_manifest_counts,
            timeout=content_limits.DEFAULT_DOWNLOAD_DEADLINE,
        )
    return _pack_cache[key]
