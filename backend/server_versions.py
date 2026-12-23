"""The newest Minecraft version each server software has (#371).

A server on `latest` runs this, which can be older than Minecraft's newest release. The rules are those of
the server image: Paper and Folia need a stable build and NeoForge one that isn't a beta, while Purpur and
Forge take what's newest. Vanilla, Fabric and Quilt always follow Minecraft.
"""
import asyncio
import re
import time
from typing import Awaitable, Callable, Dict, Optional, Tuple

import httpx

# For all the requests of a lookup together: a server that's starting waits for it
TIMEOUT = 10.0
KEEP = 3600
RETRY = 300
# How long an old answer is a better guess than Minecraft's newest release
STALE = 24 * 3600
# How many versions without a stable build to go back
LOOK_BACK = 8
RELEASE = re.compile(r"\d+(\.\d+){1,3}")


def _order(version: str) -> Tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


async def _json(client: httpx.AsyncClient, url: str):
    response = await client.get(url)
    response.raise_for_status()
    return response.json()


async def _paper(client: httpx.AsyncClient, project: str) -> Optional[str]:
    url = f"https://fill.papermc.io/v3/projects/{project}"
    versions = [v for group in (await _json(client, url))["versions"].values() for v in group]
    for version in [v for v in versions if RELEASE.fullmatch(v)][:LOOK_BACK]:
        if any(build.get("channel") == "STABLE" for build in await _json(client, f"{url}/versions/{version}/builds")):
            return version
    return None


async def _purpur(client: httpx.AsyncClient) -> Optional[str]:
    # Its "current" version can be older than the last one, which is what the image takes
    return (await _json(client, "https://api.purpurmc.org/v2/purpur"))["versions"][-1]


async def _forge(client: httpx.AsyncClient) -> Optional[str]:
    promotions = (await _json(client, "https://files.minecraftforge.net/net/minecraftforge/forge/promotions_slim.json"))["promos"]
    versions = {name.rsplit("-", 1)[0] for name in promotions}
    return max((v for v in versions if RELEASE.fullmatch(v)), key=_order, default=None)


async def _neoforge(client: httpx.AsyncClient) -> Optional[str]:
    versions = (await _json(client, "https://maven.neoforged.net/api/maven/versions/releases/net/neoforged/neoforge"))["versions"]
    newest = max((v for v in versions if RELEASE.fullmatch(v)), key=_order, default=None)
    if newest is None:
        return None
    # 26.3.0.119 is for Minecraft 26.3 and 26.1.2.7 for 26.1.2. Before that, 21.1.77 was for 1.21.1 and 21.0.5 for 1.21.
    minecraft = newest.split(".")[:-1]
    if len(minecraft) == 2:
        minecraft = ["1", *minecraft]
    return ".".join(minecraft[:-1] if minecraft[-1] == "0" else minecraft)


_LOOKUPS: Dict[str, Callable[[httpx.AsyncClient], Awaitable[Optional[str]]]] = {
    "PAPER": lambda client: _paper(client, "paper"),
    "FOLIA": lambda client: _paper(client, "folia"),
    "PURPUR": _purpur,
    "FORGE": _forge,
    "NEOFORGE": _neoforge,
}
# Type: the version, until when it's good, and until when it's better than none
_known: Dict[str, Tuple[Optional[str], float, float]] = {}


async def newest(server_type: Optional[str]) -> Optional[str]:
    """The Minecraft version a server of this type runs on `latest`. None if it's Minecraft's newest release,
    or can't be found out."""
    server_type = (server_type or "").upper()
    lookup = _LOOKUPS.get(server_type)
    if lookup is None:
        return None
    version, until, stale = _known.get(server_type, (None, 0.0, 0.0))
    now = time.monotonic()
    if now < until:
        return version
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
            found = await asyncio.wait_for(lookup(client), TIMEOUT)
        if not isinstance(found, str) or not RELEASE.fullmatch(found):
            raise ValueError("no version in the answer")
        _known[server_type] = found, now + KEEP, now + STALE
        return found
    except (httpx.HTTPError, asyncio.TimeoutError, ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
        print(f"Couldn't look up the newest Minecraft version for {server_type}: {type(e).__name__}: {e}")
        # Another request may have got an answer meanwhile
        version, until, stale = _known.get(server_type, (None, 0.0, 0.0))
        if now < until:
            return version
        if now >= stale:
            version = None
        _known[server_type] = version, now + RETRY, stale
        return version
