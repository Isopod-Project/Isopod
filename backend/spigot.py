"""Spigot servers (#45). Spigot can't be downloaded from its makers, so the server image builds it from source with
their BuildTools: at the first start, and again for each other Minecraft version.
"""
import re
from typing import Optional

from . import server_hardening

TYPE = "SPIGOT"
BUILD_ENV = "BUILD_FROM_SOURCE"
VERSIONS_URL = "https://hub.spigotmc.org/versions/{version}.json"


def is_spigot(server_type: Optional[str]) -> bool:
    return (server_type or "").upper() == TYPE


def java_tag(version: Optional[str]) -> Optional[str]:
    """The image variant that can build Spigot for a Minecraft version, or None if none can.

    The build needs a Java compiler, which only the -jdk variants have, and BuildTools refuses a Java that its list
    doesn't name for the version. There's no such variant for Java 17, the only one for 1.17 to 1.19.
    """
    if not version or version.lower() == "latest":
        return "java25-jdk"
    match = re.fullmatch(r"(\d+)\.(\d+)(?:\.\d+)?", version)
    if not match:
        return None  # Spigot doesn't have snapshots
    major, minor = int(match[1]), int(match[2])
    if major > 1:
        return "java25-jdk"
    if minor >= 20:
        return "java21-jdk"
    return "java8-jdk" if minor <= 16 else None


def cannot_build(version: str) -> str:
    return f"Isopod can't build Spigot for Minecraft {version}. Pick 1.16.5 or older, or 1.20 or newer, or use Paper."


def set_up(service: dict, env: dict) -> None:
    """Make a server build Spigot when it starts. Changes both in place; ValueError if the version can't be built."""
    version = env.get("VERSION")
    tag = java_tag(version)
    if tag is None:
        raise ValueError(cannot_build(version))
    env[BUILD_ENV] = "true"
    if str(service.get("image") or "").partition(":")[0] in ("", server_hardening.JAVA_REPO):
        service["image"] = server_hardening.java_image(tag)
