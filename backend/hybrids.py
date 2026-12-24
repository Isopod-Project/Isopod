"""Hybrid servers, which run mods and plugins together (#87): Mohist and Ketting for Forge, Youer for NeoForge.

Their mods work as on the loader they're built on, through the server's settings. Plugins can't: the server image
only installs mods for these types. So Isopod puts the plugins' files in data/plugins itself.
"""
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import httpx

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
    known = await client.get(f"{MOHIST_API}/{server_type.lower()}/versions")
    known.raise_for_status()
    if version not in [v.get("name") for v in known.json()]:
        return []
    res = await client.get(f"{MOHIST_API}/{server_type.lower()}/{version}/builds")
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
