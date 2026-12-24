"""Exporting a server as a .zip to download (#322).

An export is prepared first, so the dashboard can show that it's being worked on and what went
wrong. The finished file waits a few minutes for its download. It is a temporary file without a
name, which the system removes as soon as it's closed or Isopod ends, so nothing is left behind.
"""
import asyncio
import os
import secrets
import tempfile
import threading
import urllib.parse
import zipfile
from dataclasses import dataclass
from typing import BinaryIO, Callable, Dict, Iterator, List, Optional, Set

import yaml
from starlette.responses import StreamingResponse

from . import backups, instance_compose, notifications, safe_files, server_hardening, state_files

# How long a prepared export waits to be downloaded
DOWNLOAD_WAIT = 300

# Files itzg writes into /data with the RCON password in them, for rcon-cli
RCON_SECRET_FILES = {os.path.join("data", ".rcon-cli.env"), os.path.join("data", ".rcon-cli.yaml")}


class ExportCancelled(Exception):
    pass


@dataclass
class Parts:
    """What to include. Anything that fits no other part, such as other mod folders, counts as configs."""
    world: bool = True
    mods: bool = True
    configs: bool = True
    plugins: bool = True
    logs: bool = True

    def includes(self, rel_path: str, worlds: List[str]) -> bool:
        parts = rel_path.split(os.sep)
        # Stored backups would bloat the export; they stay with the original instance
        if parts[0] == backups.BACKUPS_DIR_NAME or parts[-1] == "session.lock" or rel_path in (*RCON_SECRET_FILES, notifications.SERVER_FILE):
            return False
        if len(parts) == 1:
            return self.configs and parts[0] != backups.SAVING_MARKER and not state_files.is_leftover(parts[0])
        if parts[0] == "data" and len(parts) > 2:
            if _is_world(parts[1], worlds):
                return self.world
            return {"mods": self.mods, "plugins": self.plugins, "logs": self.logs}.get(parts[1], self.configs)
        return self.configs


def _is_world(folder: str, worlds: List[str]) -> bool:
    # A dimension Paper keeps next to its world may not have a level.dat of its own
    return folder in worlds or folder.startswith("world") or any(
        folder in (f"{world}_nether", f"{world}_the_end") for world in worlds)


def exported_compose_text(compose_path: str) -> str:
    """The instance's docker-compose.yml without its RCON password. An import makes a new one."""
    with open(compose_path, "r") as f:
        config = instance_compose.read_yaml(f) or {}
    for service in (config.get("services") or {}).values():
        if isinstance(service, dict):
            server_hardening.forget_rcon_password(service)
    return yaml.dump(instance_compose.environment_values(config, encode=True), default_flow_style=False)


def exported_properties_text(properties_path: str) -> str:
    """server.properties with rcon.password blanked. The server writes its own back on start."""
    with safe_files.open_text(properties_path) as f:
        lines = f.read().splitlines(keepends=True)
    return "".join("rcon.password=\n" if line.split("=", 1)[0].strip() == "rcon.password" else line
                   for line in lines)


class _StoppableFile:
    """Refuses to be written to once the export is cancelled, so even a huge file stops halfway."""

    def __init__(self, file: BinaryIO, cancelled: threading.Event):
        self._file = file
        self._cancelled = cancelled

    def write(self, data) -> int:
        if self._cancelled.is_set():
            raise ExportCancelled()
        return self._file.write(data)

    def __getattr__(self, name):
        return getattr(self._file, name)


def create(path: str, parts: Parts, cancelled: threading.Event, is_idle: Callable[[str], bool]) -> BinaryIO:
    """The export as an open file without a name. Raises ExportCancelled soon after `cancelled` is set.

    `is_idle` says whether a server is stopped or asleep. A running one has to confirm that its
    world is saved, or this raises backups.NotSavedError."""
    return write(path, lambda zipf: _fill(zipf, path, parts, cancelled), cancelled, is_idle, has_world=parts.world)


def write(path: str, fill: Callable[[zipfile.ZipFile], None], cancelled: threading.Event, is_idle: Callable[[str], bool],
          has_world: bool = True) -> BinaryIO:
    """What fill puts in a zip while the server doesn't save. Otherwise like create."""
    out = tempfile.TemporaryFile()
    try:
        # Also waits for a backup or restore of this server to end
        with backups.saving_paused(path, cancelled) as is_saved:
            if has_world:
                backups.require_saved(path, is_saved, is_idle)
            with zipfile.ZipFile(_StoppableFile(out, cancelled), "w", zipfile.ZIP_DEFLATED) as zipf:
                fill(zipf)
        out.seek(0)
        return out
    except BaseException as e:
        out.close()
        # Closing the unfinished archive raises errors of its own
        if cancelled.is_set() and isinstance(e, Exception):
            raise ExportCancelled() from e
        raise


def secret_files(path: str) -> Set[Optional[safe_files.FileId]]:
    """The server's files with secrets in them. A link to one of them under another name would bring those along."""
    return {safe_files.file_id(os.path.join(path, f))
            for f in (*RCON_SECRET_FILES, notifications.SERVER_FILE, os.path.join("data", "server.properties"))}


def _fill(zipf: zipfile.ZipFile, path: str, parts: Parts, cancelled: threading.Event) -> None:
    worlds = backups.find_world_dirs(path)
    data_dir = os.path.join(path, "data")
    name = os.path.basename(path)
    never = secret_files(path)
    for root, _dirs, files in os.walk(path, onerror=safe_files.walk_error):
        for file in files:
            if cancelled.is_set():
                raise ExportCancelled()
            file_path = os.path.join(root, file)
            rel_path = os.path.relpath(file_path, path)
            if not parts.includes(rel_path, worlds):
                continue
            # Exports are shared; the server's RCON password stays with it (#237)
            if rel_path == "docker-compose.yml":
                try:
                    zipf.writestr(rel_path, exported_compose_text(file_path))
                except yaml.YAMLError as e:
                    print(f"Left docker-compose.yml out of the {name} export: {e}")
            elif rel_path == os.path.join("data", "server.properties"):
                try:
                    zipf.writestr(rel_path, exported_properties_text(file_path))
                except OSError as e:
                    print(f"Left server.properties out of the {name} export: {e}")
            else:
                # Links in data/ may only point to the server's own files
                in_data = rel_path.startswith("data" + os.sep)
                safe_files.zip_file(zipf, data_dir if in_data else path, file_path, rel_path, never=never)


class ExportDownload(StreamingResponse):
    """Sends an export and closes it, which removes it, also when the download is cancelled."""

    def __init__(self, file: BinaryIO, filename: str):
        self._file = file
        size = os.fstat(file.fileno()).st_size
        super().__init__(_chunks(file), media_type="application/zip", headers={
            "Content-Length": str(size),
            "Content-Disposition": f"attachment; filename*=UTF-8''{urllib.parse.quote(filename)}",
        })

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._file.close()


def _chunks(file: BinaryIO) -> Iterator[bytes]:
    while chunk := file.read(1 << 20):
        yield chunk


class PreparedExports:
    """Finished exports waiting to be downloaded, once each. Used on the event loop only."""

    def __init__(self) -> None:
        self._waiting: Dict[str, tuple] = {}

    def add(self, instance: str, file: BinaryIO, filename: str) -> str:
        token = secrets.token_urlsafe(16)
        timer = asyncio.get_running_loop().call_later(DOWNLOAD_WAIT, self._expire, token)
        self._waiting[token] = (instance, file, filename, timer)
        return token

    def take(self, instance: str, token: str) -> tuple[BinaryIO, str] | None:
        """The file and what to call it. The server can have another name by now."""
        found = self._waiting.get(token)
        if not found or found[0] != instance:
            return None
        del self._waiting[token]
        found[3].cancel()
        return found[1], found[2]

    def _expire(self, token: str) -> None:
        self._waiting.pop(token)[1].close()
