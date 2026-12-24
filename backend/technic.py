"""Technic modpacks (#44).

A Technic pack can have a server pack: a zip that its author made for servers, with the mod loader's server jar
and usually its libraries. Isopod only installs packs that have one. The server image runs the jar as it is
(TYPE=CUSTOM), because the packs are for Minecraft versions whose loaders the image can't install.

Isopod unpacks the zip before the server's first start, with the code for CurseForge's server packs: what was
unpacked is in server_packs.STATE_FILE. Technic only has the newest version of a pack. So the address of the one a
server uses is in the server's metadata, to get lost mods back without changing the version.
"""
import asyncio
import io
import json
import os
import re
import time
import zipfile
from typing import Any, Callable, Dict, Iterable, List, NamedTuple, Optional, Tuple

import httpx

from . import content_limits, memory_advice, public_http, server_packs
from .published_files import PublishedFile

API = "https://api.technicpack.net"
# The API answers only with a launcher's build number, and doesn't care which
BUILD = {"build": "999"}
HEADERS = {"User-Agent": "Isopod-Project/Isopod"}
SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{0,99}")
SITE = "https://www.technicpack.net/modpack/"
MAX_ANSWER_BYTES = 4 * 1024 * 1024
REMEMBER_SECONDS = 10 * 60
MAX_REMEMBERED = 500
AT_ONCE = 6
# Technic's own packs that have a server pack, for the list before anything is searched
OFFICIAL = ("tekkit-2", "tekkit-smp", "hexxit-ii", "tekkitmain", "tekkit", "tekkit-legends", "hexxit", "attack-of-the-bteam",
            "blightfall", "tekkitlite", "voltz", "bigdig", "the-1122-pack", "the-1710-pack")

PACK, VERSION, SOURCE = "ISOPOD_TECHNIC", "ISOPOD_TECHNIC_VERSION", "technic_pack"
MAX_JAR_BYTES = 48 * 1024 * 1024
MAX_SCRIPT_BYTES = 64 * 1024
MAX_SCRIPTS = 50
MAX_DIRECTORY_BYTES = 16 * 1024 * 1024
MAX_JAR_DIRECTORY_BYTES = 4 * 1024 * 1024
MAX_READ_BYTES = 64 * 1024 * 1024

NO_ANSWER = "Technic didn't answer. Try again later."
UNKNOWN_PACK = "Technic has no modpack with this name."
NO_SERVER_PACK = "This pack has no server pack, so Isopod can't make a server from it."
UNREADABLE = "This pack's server pack can't be downloaded or read."
NO_JAR = "This pack's server pack has no server jar that Isopod can start."
NO_MODS = "This pack's server pack doesn't contain its mods."

# Forge for these versions downloads its libraries from an address that's gone. The names and hashes are the ones it
# looks for, the mirror is the one Technic's launcher uses. https://github.com/TechnicPack/LauncherV3 FmlLibsManager.java
LIBRARY_MIRROR = "https://mirror.technicpack.net/Technic/lib/fml/"
_LIBRARIES_13 = {"argo-2.25.jar": "bb672829fde76cb163004752b86b0484bd0a7f4b", "guava-12.0.1.jar": "b8e78b9af7bf45900e14c6f958486b6ca682195f",
                 "asm-all-4.0.jar": "98308890597acb64047f7e896638e0d98753ae82"}
_LIBRARIES_14 = {**_LIBRARIES_13, "bcprov-jdk15on-147.jar": "b6f5d9926b0afbde9f4dbe3db88c5247be7794bb"}
_LIBRARIES_15 = {"argo-small-3.2.jar": "58912ea2858d168c50781f956fa5b59f0f7c6b51", "guava-14.0-rc3.jar": "931ae21fa8014c3ce686aaa621eae565fefb1a6a",
                 "asm-all-4.1.jar": "054986e962b88d8660ae4566475658469595ef58", "bcprov-jdk15on-148.jar": "960dea7c9181ba0b17e8bab0c06a43f0a5f04e65",
                 "scala-library.jar": "458d046151ad179c85429ed7420ffb1eaf6ddf85"}
LIBRARIES: Dict[str, Dict[str, str]] = {
    "1.3.2": _LIBRARIES_13,
    **{version: _LIBRARIES_14 for version in ("1.4", *(f"1.4.{n}" for n in range(1, 8)))},
    "1.5": {**_LIBRARIES_15, "deobfuscation_data_1.5.zip": "5f7c142d53776f16304c0bbe10542014abad6af8"},
    "1.5.1": {**_LIBRARIES_15, "deobfuscation_data_1.5.1.zip": "22e221a0d89516c1f721d6cab056a7e37471d0a6"},
    "1.5.2": {**_LIBRARIES_15, "deobfuscation_data_1.5.2.zip": "446e55cd986582c70fcf12cb27bc00114c5adfd9"},
}

_MC = r"1\.\d{1,2}(?:\.\d{1,2})?|[2-9]\d\.\d{1,2}(?:\.\d{1,2})?"
_VANILLA_JAR = re.compile(rf"minecraft_server\.({_MC})\.jar", re.IGNORECASE)
_FORGE_JAR = re.compile(rf"forge-({_MC})-.*\.jar", re.IGNORECASE)
_FABRIC_LIBRARY = re.compile(rf"libraries/net/fabricmc/intermediary/({_MC})/")
_STARTED_JAR = re.compile(r"""\s-jar\s+["']?(?:\./)?([^"'\s/\\]+\.jar)["']?""", re.IGNORECASE)
# The only options worth taking from a start script. Big Dig's mods refuse to start without the first one, and the second
# answers a question that Forge would wait for. Paths are plain names, so they stay in the server's folder.
_JAVA_OPTIONS = re.compile(r"""\s-D(java\.security\.properties|fml\.queryResult)=["']?([A-Za-z0-9_][A-Za-z0-9._-]{0,63})["']?(?=\s)""")
_SCRIPTS = (".sh", ".bat", ".cmd", ".command")


class TechnicError(ValueError):
    """The message is a sentence for the user."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


class ServerPack(NamedTuple):
    # The folder in the zip that everything is in, with a slash, or nothing
    base: str
    jar: str
    mc_version: str
    # "FORGE", "FABRIC" or nothing
    loader: str
    java_options: Tuple[str, ...]
    mods: int
    size: Optional[int]


_packs: Dict[str, Tuple[float, dict]] = {}
_server_packs: Dict[str, Tuple[float, ServerPack]] = {}


def _remembered(cache: Dict[str, Tuple[float, Any]], key: str) -> Optional[Any]:
    saved = cache.get(key)
    return saved[1] if saved and time.monotonic() - saved[0] < REMEMBER_SECONDS else None


def _remember(cache: Dict[str, Tuple[float, Any]], key: str, value: Any) -> None:
    cache.pop(key, None)
    cache[key] = (time.monotonic(), value)
    while len(cache) > MAX_REMEMBERED:
        cache.pop(next(iter(cache)))


def valid_slug(slug: str) -> str:
    # In the form CodeQL recognizes as a check of the address
    if slug and SLUG.fullmatch(slug):
        return slug
    raise TechnicError(UNKNOWN_PACK, 404)


async def _ask(client: httpx.AsyncClient, path: str, **params: str) -> dict:
    try:
        raw = await content_limits.stream_download_bytes(client, f"{API}{path}?{httpx.QueryParams({**BUILD, **params})}", max_bytes=MAX_ANSWER_BYTES,
                                                         deadline_seconds=20, follow_redirects=False, headers=HEADERS, label="Technic's answer")
        answer = json.loads(raw)
    except (httpx.HTTPError, content_limits.ContentLimitError, ValueError) as e:
        print(f"Technic didn't answer {path}: {e!r}")
        raise TechnicError(NO_ANSWER) from e
    if not isinstance(answer, dict):
        raise TechnicError(NO_ANSWER)
    return answer


def _server_pack_url(pack: dict) -> Optional[str]:
    url = pack.get("serverPackUrl")
    if not isinstance(url, str) or len(url) > 2000:
        return None
    # The pack is code, so it never comes unencrypted
    url = re.sub(r"^http://", "https://", url.strip(), flags=re.IGNORECASE)
    return url if url.lower().startswith("https://") else None


async def pack(client: httpx.AsyncClient, slug: str) -> dict:
    """What Technic says about a pack."""
    slug = valid_slug(slug)
    if (saved := _remembered(_packs, slug)) is not None:
        return saved
    answer = await _ask(client, f"/modpack/{slug}")
    if answer.get("error") or not answer.get("name"):
        raise TechnicError(UNKNOWN_PACK, 404)
    _remember(_packs, slug, answer)
    return answer


def _image(value: Any) -> Optional[str]:
    url = value.get("url") if isinstance(value, dict) else value
    return url if isinstance(url, str) and url.startswith("https://") else None


def _hit(slug: str, found: dict, icon: Optional[str]) -> dict:
    return {"id": slug, "name": str(found.get("displayName") or slug), "summary": str(found.get("description") or "")[:500],
            "author": str(found.get("user") or "Unknown"), "downloads": found["installs"] if isinstance(found.get("installs"), int) else 0,
            "icon_url": _image(found.get("icon")) or icon, "url": f"{SITE}{slug}", "provider": "technic"}


async def search(query: str) -> List[dict]:
    """Packs with a server pack, in the shape of the other searches. Without a query, Technic's own and what's popular now."""
    async with httpx.AsyncClient(timeout=20.0) as client:
        answer = await _ask(client, "/search", q=query) if query else await _ask(client, "/trending")
        entries = answer.get("modpacks")
        icons: Dict[str, Optional[str]] = {} if query else {slug: None for slug in OFFICIAL}
        for entry in entries if isinstance(entries, list) else []:
            slug = entry.get("slug") if isinstance(entry, dict) else None
            if isinstance(slug, str) and SLUG.fullmatch(slug):
                icons[slug] = _image(entry.get("iconUrl"))
        limit = asyncio.Semaphore(AT_ONCE)

        async def details(slug: str) -> Optional[dict]:
            async with limit:
                try:
                    return await pack(client, slug)
                except TechnicError:
                    return None
        found = await asyncio.gather(*(details(slug) for slug in icons))
    if icons and not any(found):
        raise TechnicError(NO_ANSWER)
    return [_hit(slug, one, icons[slug]) for slug, one in zip(icons, found) if one and _server_pack_url(one)]


def _read(z: zipfile.ZipFile, name: str, limit: int) -> bytes:
    info = z.getinfo(name)
    if info.file_size > limit:
        raise TechnicError(UNREADABLE, 422)
    return z.read(info)


def _properties(z: zipfile.ZipFile, name: str) -> Dict[str, str]:
    if name not in z.namelist():
        return {}
    lines = _read(z, name, MAX_SCRIPT_BYTES).decode("utf-8", "replace").splitlines()
    return {key.strip(): value.strip() for key, sep, value in (line.partition("=") for line in lines) if sep}


def _inside(jar: bytes) -> Tuple[str, str]:
    """The Minecraft version and loader a server jar says it's for."""
    with content_limits.open_zip(io.BytesIO(jar), max_directory_bytes=MAX_JAR_DIRECTORY_BYTES, label="Server jar") as z:
        fabric = _properties(z, "install.properties")
        if "fabric-loader-version" in fabric:
            return fabric.get("game-version", ""), "FABRIC"
        names = z.namelist()
        if "fabric-server-launch.properties" in names:
            return "", "FABRIC"
        version = _properties(z, "fmlversion.properties").get("fmlbuild.mcversion", "")
        is_forge = bool(version) or any(name.startswith(("cpw/mods/fml/", "net/minecraftforge/")) for name in names)
        return version, "FORGE" if is_forge else ""


def _started(z: zipfile.ZipFile, scripts: Iterable[str], jars: Dict[str, str]) -> Tuple[str, str]:
    """The jar that a start script runs, and the script. One script is in memory at a time."""
    for name in scripts:
        if z.getinfo(name).file_size <= MAX_SCRIPT_BYTES:
            script = _read(z, name, MAX_SCRIPT_BYTES).decode("utf-8", "replace")
            for match in _STARTED_JAR.finditer(script):
                if match[1].lower() in jars:
                    return jars[match[1].lower()], script
    return "", ""


def layout(data, fallback_version: str = "") -> ServerPack:
    """What's in a server pack. fallback_version is what Technic says, which is wrong for many old packs."""
    budget = content_limits.ArchiveBudget(
        max_members=content_limits.IMPORT_MAX_MEMBERS, max_member_bytes=content_limits.IMPORT_MAX_MEMBER_BYTES,
        max_total_bytes=content_limits.IMPORT_MAX_EXPANDED_BYTES, deadline_seconds=content_limits.DEFAULT_METADATA_DEADLINE, label="Server pack")
    with content_limits.open_zip(data, max_directory_bytes=MAX_DIRECTORY_BYTES, label="Server pack") as z:
        # By the name to use, as some zips have backslashes
        members: Dict[str, str] = {}
        for info in z.infolist():
            budget.count_member(info)
            if not info.is_dir():
                members[info.filename.replace("\\", "/")] = info.filename
        found = [match for name in members if (match := re.match(r"((?:[^/]+/){0,2})mods/.", name))]
        if not found:
            raise TechnicError(NO_MODS, 422)
        base = min((match[1] for match in found), key=lambda folder: folder.count("/"))
        mods = sum(name.startswith(f"{base}mods/") and name.lower().endswith(server_packs.MOD_TYPES) for name in members)
        if not mods:
            raise TechnicError(NO_MODS, 422)
        top = [name[len(base):] for name in members if name.startswith(base) and "/" not in name[len(base):]]
        jars = {name.lower(): name for name in top if name.lower().endswith(".jar") and "installer" not in name.lower()}
        scripts = [members[base + name] for name in sorted(top, key=lambda n: not n.lower().endswith(".sh")) if name.lower().endswith(_SCRIPTS)]
        others = [name for name in jars.values() if not _VANILLA_JAR.fullmatch(name) and name.lower() != "minecraft_server.jar"]
        jar, script = _started(z, scripts[:MAX_SCRIPTS], jars)
        if not jar and len(others) == 1:
            jar = others[0]
        # It goes into the server's settings
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._+()-]{0,150}\.jar", jar, re.IGNORECASE):
            raise TechnicError(NO_JAR, 422)
        version, loader = _inside(_read(z, members[base + jar], MAX_JAR_BYTES))
        installed = next((match[1] for name in members if (match := _FABRIC_LIBRARY.match(name[len(base):]))), "")
        by_name = installed or next((match[1] for name in (jar, *sorted(jars.values())) if (match := _FORGE_JAR.fullmatch(name) or _VANILLA_JAR.fullmatch(name))), "")
        version = next((v for v in (version, by_name, fallback_version) if re.fullmatch(_MC, v or "")), "")
        if not version:
            raise TechnicError(NO_JAR, 422)
        options = dict(_JAVA_OPTIONS.findall(f"{script} ".replace("\r", " ")))
        return ServerPack(base, jar, version, loader, tuple(f"-D{key}={value}" for key, value in sorted(options.items())), mods, None)


def _look(url: str, fallback_version: str) -> ServerPack:
    sizes: List[int] = []
    result = memory_advice.read_archive(url, lambda data: layout(data, fallback_version), transport=public_http.PublicTransport(),
                                        max_read_bytes=MAX_READ_BYTES, buffer_size=1024 * 1024, on_size=sizes.append)
    return result._replace(size=sizes[0] if sizes and sizes[0] else None)


async def look(url: str, fallback_version: str = "", again: bool = False) -> ServerPack:
    """layout() of the server pack at url, without downloading all of it if its host allows that. `again` if the
    author may have replaced it."""
    if not again and (saved := _remembered(_server_packs, url)) is not None:
        return saved
    try:
        result = await asyncio.to_thread(_look, url, fallback_version)
    except TechnicError:
        raise
    except (httpx.HTTPError, httpx.InvalidURL, content_limits.ContentLimitError, zipfile.BadZipFile, ValueError, OSError, RuntimeError, EOFError,
            NotImplementedError, zipfile.LargeZipFile) as e:
        print(f"Couldn't read the server pack at {url}: {e!r}")
        raise TechnicError(UNREADABLE, 422) from e
    _remember(_server_packs, url, result)
    return result


async def newest(slug: str) -> Tuple[dict, str, ServerPack]:
    """The pack, its version, and its server pack."""
    async with httpx.AsyncClient(timeout=20.0) as client:
        found = await pack(client, slug)
    url = _server_pack_url(found)
    if not url:
        raise TechnicError(NO_SERVER_PACK, 422)
    return found, source_of(slug, found)["version"], await look(url, str(found.get("minecraft") or ""))


def source_of(slug: str, found: dict) -> dict:
    """What the server's metadata keeps about where its pack is from."""
    version = re.sub(r"[^A-Za-z0-9 ._+()-]", "", str(found.get("version") or ""))[:60].strip()
    return {"slug": slug, "version": version or "unknown", "url": _server_pack_url(found), "minecraft": str(found.get("minecraft") or "")}


def settings(slug: str, version: str, pack_: ServerPack) -> Dict[str, Optional[str]]:
    """The server's environment for a pack, besides JVM_OPTS. None removes a variable."""
    values: Dict[str, Optional[str]] = {"TYPE": "CUSTOM", "CUSTOM_SERVER": f"/data/{pack_.jar}", "VERSION": pack_.mc_version, PACK: slug, VERSION: version}
    # For mods that are added. The image can't tell what a custom server runs.
    values.update({"ISOPOD_MODPACK_LOADER": pack_.loader or None, "MODRINTH_LOADER": pack_.loader.lower() or None, "HYBRIDTYPE": pack_.loader.lower() or None})
    return values


def java_options(jvm_opts: str, before: Iterable[str], after: Iterable[str]) -> str:
    """JVM_OPTS with the options that one version's start script had swapped for another's."""
    before, after = list(before), list(after)
    if before == after:
        return jvm_opts
    kept = [option for option in jvm_opts.split() if option not in before]
    return " ".join([*kept, *(option for option in after if option not in kept)])


def is_pack(env: dict) -> bool:
    return (env.get("TYPE") or "").strip().upper() == "CUSTOM" and bool(env.get(PACK))


def key_of(env: dict) -> str:
    return f"technic:{env.get(PACK)}@{env.get(VERSION)}"


def _wanted(rel: str) -> bool:
    top, _, rest = rel.partition("/")
    if rest:
        return top.lower() not in {"logs", "crash-reports", "__macosx"}
    # The server's jars are here, unlike in CurseForge's server packs
    return server_packs.wanted_file(top, allow_jars=True)


def unpack(archive: str, folder: str, check: Callable[[], None], fallback_version: str) -> Tuple[ServerPack, List[str]]:
    """Unpack a downloaded server pack. Its settings have to come from this file: its author can replace it at any time."""
    found = layout(archive, fallback_version)
    return found, server_packs.unpack(archive, folder, check, base=found.base, wanted=_wanted)


async def add_libraries(folder: str, mc_version: str, files: List[str], check: Callable[[], None]) -> None:
    """Put the libraries that old Forge can't get anymore with the unpacked files, and in their list."""
    async with httpx.AsyncClient(timeout=30.0, headers=HEADERS) as client:
        for name, sha1 in LIBRARIES.get(mc_version, {}).items():
            rel = f"lib/{name}"
            if rel in files:
                continue
            check()
            await content_limits.stream_download_to_file(
                client, LIBRARY_MIRROR + name, os.path.join(folder, "lib", name), max_bytes=32 * 1024 * 1024, follow_redirects=False,
                label="A library", published=PublishedFile("Technic", None, {"sha1": sha1}), on_progress=lambda _: check())
            files.append(rel)
