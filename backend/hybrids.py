"""Hybrid servers, which run mods and plugins together (#87): Mohist and Ketting for Forge, Youer for NeoForge.

Their mods work as on the loader they're built on, through the server's settings. Plugins can't: the server image
only installs mods for these types. So Isopod puts the plugins' files in data/plugins itself.
"""
import os
import secrets
import stat
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from typing import Dict, Iterable, Iterator, List, Optional, Tuple

import httpx

from . import safe_files

MOHIST_API = "https://api.mohistmc.com/project"


@dataclass(frozen=True)
class Hybrid:
    name: str
    # Whose mods it runs
    mod_loader: str
    # Modrinth's names for the plugins it runs, all in one search
    plugin_loaders: Tuple[str, ...]
    # What `latest` stands for. They're years behind Minecraft, and their newest version isn't the one they maintain.
    default_version: str
    # The only versions there are, or None to ask MohistMC which builds it has
    versions: Optional[Tuple[str, ...]] = None


HYBRIDS: Dict[str, Hybrid] = {
    "MOHIST": Hybrid("Mohist", "FORGE", ("paper", "spigot", "bukkit"), "1.20.1"),
    "YOUER": Hybrid("Youer", "NEOFORGE", ("paper", "spigot", "bukkit"), "1.21.1"),
    "KETTING": Hybrid("Ketting", "FORGE", ("spigot", "bukkit"), "1.20.1", ("1.20.1", "1.20.2", "1.20.4")),
}


def get(server_type: Optional[str]) -> Optional[Hybrid]:
    return HYBRIDS.get((server_type or "").strip().upper())


def real_version(server_type: Optional[str], version: Optional[str]) -> str:
    """The Minecraft version to write in a hybrid's settings. The image would take `latest` for Minecraft's newest."""
    version = (version or "").strip()
    return get(server_type).default_version if version.lower() in ("", "latest") else version


async def builds(client: httpx.AsyncClient, server_type: str, version: Optional[str]) -> List[dict]:
    """The builds for a Minecraft version, newest first. Empty if there are none, HTTPError if nobody can tell."""
    hybrid = get(server_type)
    version = real_version(server_type, version)
    if hybrid.versions is not None:
        # Its launcher downloads the newest build, and there's no public list to pick another from
        return [{"id": "latest", "stable": True}] if version in hybrid.versions else []
    project = f"{MOHIST_API}/{hybrid.name.lower()}"
    res = await client.get(f"{project}/versions")
    res.raise_for_status()
    # Their own name for it goes in the address, not what someone typed
    known = next((v["name"] for v in res.json() if v["name"] == version), None)
    if known is None:
        return []
    res = await client.get(f"{project}/{known}/builds")
    res.raise_for_status()
    return [{"id": str(build["id"]), "stable": True} for build in res.json()]


async def missing(server_type: str, version: Optional[str]) -> Optional[str]:
    """Why a server can't run this Minecraft version, or None if it can or nobody can tell."""
    hybrid = get(server_type)
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            if await builds(client, server_type, version):
                return None
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as e:
        print(f"Couldn't check whether there's a {hybrid.name} {version}: {type(e).__name__}")
        return None
    return f"{hybrid.name} has no builds for Minecraft {version}. Its best supported version is {hybrid.default_version}."


class PluginFolder:
    """A server's plugins folder, held open: a server that swaps it for a link can't send changes somewhere else."""

    def __init__(self, path: str, at: Optional[int]):
        self.path = path
        self.at = at  # None on Windows, which can't hold a folder open (development only)

    def _entry(self, name: str) -> str:
        folder = os.path.normpath(self.path) + os.sep
        path = os.path.normpath(os.path.join(folder, name))
        # Only a name directly in this folder, spelled as it is
        if "\0" in name or not path.startswith(folder) or path[len(folder):] != name or os.path.basename(path) != name:
            raise FileNotFoundError(name)
        return os.path.basename(path) if self.at is not None else path

    def taken(self, name: str) -> bool:
        """Whether anything has this name."""
        try:
            os.stat(self._entry(name), dir_fd=self.at, follow_symlinks=False)
            return True
        except FileNotFoundError:
            return False

    def is_plugin(self, name: str) -> bool:
        if not name.lower().endswith((".jar", ".jar.disabled")):
            return False
        try:
            return stat.S_ISREG(os.stat(self._entry(name), dir_fd=self.at, follow_symlinks=False).st_mode)
        except FileNotFoundError:
            return False

    def rename(self, name: str, to: str) -> None:
        os.replace(self._entry(name), self._entry(to), src_dir_fd=self.at, dst_dir_fd=self.at)

    def move_in(self, source: str, name: str) -> None:
        """Move something on the same disk, also a folder, in here."""
        os.rename(source, self._entry(name), dst_dir_fd=self.at)

    def move_out(self, name: str, target: str) -> None:
        os.rename(self._entry(name), target, src_dir_fd=self.at)

    def remove(self, name: str) -> None:
        os.remove(self._entry(name), dir_fd=self.at)

    def add(self, files: Dict[str, str]) -> None:
        """Put files (name: where it is now) in the folder, replacing those with the same names. All are copied before
        the first one gets its name, so a full disk leaves the folder as it was."""
        with self._copied(files) as copies:
            for name in files:
                self.rename(copies[name], name)
                del copies[name]

    @contextmanager
    def swap(self, files: Dict[str, str], old: Iterable[str]) -> Iterator[Dict[str, str]]:
        """Like add, but the old files go. Gives the hidden names they have meanwhile. They're only deleted after what's
        done with this: if that fails, everything is put back as it was."""
        aside: Dict[str, str] = {}
        placed: List[str] = []
        with self._copied(files) as copies:
            try:
                for name in old:
                    # Not a name a server loads
                    hidden = f".{secrets.token_hex(8)}.old"
                    self.rename(name, hidden)
                    aside[name] = hidden
                for name in files:
                    if self.taken(name):
                        raise FileExistsError(name)
                    self.rename(copies[name], name)
                    del copies[name]
                    placed.append(name)
                yield aside
            except BaseException:
                for name in placed:
                    with suppress(OSError):
                        self.remove(name)
                for name, hidden in aside.items():
                    # Someone put a new file there meanwhile, which replaces the old one
                    if self.taken(name):
                        self.remove(hidden)
                    else:
                        self.rename(hidden, name)
                raise
        for hidden in aside.values():
            with suppress(OSError):
                self.remove(hidden)

    @contextmanager
    def _copied(self, files: Dict[str, str]) -> Iterator[Dict[str, str]]:
        """Copies files (name: where it is now) into the folder under hidden names, which it gives. Those left at the end are deleted."""
        copies: Dict[str, str] = {}
        try:
            for name, source in files.items():
                copy = f".{secrets.token_hex(8)}.part"
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
                fd = os.open(self._entry(copy), flags, 0o600, dir_fd=self.at)
                copies[name] = copy
                with os.fdopen(fd, "wb") as out, safe_files.open_file(source) as data:
                    while chunk := data.read(1 << 20):
                        out.write(chunk)
                    if self.at is not None:
                        owner = os.fstat(self.at)
                        try:
                            os.fchown(out.fileno(), owner.st_uid, owner.st_gid)
                        except OSError:
                            pass
                        os.fchmod(out.fileno(), 0o644)
            yield copies
        finally:
            for copy in copies.values():
                try:
                    self.remove(copy)
                except OSError:
                    pass


@contextmanager
def plugin_folder(instance_path: str) -> Iterator[PluginFolder]:
    """The server's plugins folder, made if it isn't there. An UnsafePathError if it leads outside the server's data."""
    data = os.path.join(instance_path, "data")
    with mod_folder(data, os.path.join(data, "plugins")) as folder:
        yield folder


@contextmanager
def mod_folder(root: str, path: str) -> Iterator[PluginFolder]:
    """The same for any folder with mods or plugins inside root."""
    with safe_files.open_folder(root, path, create=True) as at:
        yield PluginFolder(path, at)
