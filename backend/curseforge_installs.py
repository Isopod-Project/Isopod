"""Settings that keep CurseForge modpack installs and Java 8 servers starting (#182).

The itzg image's CurseForge installer stops at the first CF_EXCLUDE_MODS slug it can't find, so
Isopod excludes client-only mods by project ID instead. Servers made before that, and servers on
Java 8 that were given a Java 9+ JVM option, are put right when they next start.
"""
import json
import os
import shutil
from typing import Dict, List, Optional

from . import safe_files

# Client-only mods a modpack server shouldn't download, by CurseForge project ID. A library that also
# runs on servers doesn't belong here: a mod that needs it then stops the server from starting (#50).
CLIENT_ONLY_MOD_IDS: Dict[int, str] = {
    394468: "sodium",
    574856: "rubidium",
    908741: "embeddium",
    455508: "irisshaders",
    581495: "oculus",
    308702: "modmenu",
    531351: "continuity",
    448233: "entityculling",
    686911: "immediatelyfast",
    335493: "dynamic-fps",
    849519: "e4mc",
    835847: "controlify",
    511319: "reeses-sodium-options",
    447673: "sodium-extra",
    1026394: "bettergrassify",
    975120: "cubes-without-borders",
    533006: "animatica",
    1301799: "skyboxify",
    563977: "puzzle",
    334259: "presence-footsteps",
    535489: "sound-physics-remastered",
    227441: "fullscreen-windowed-borderless-for-minecraft",
    527334: "language-reload",
    518319: "morechathistory",
    618812: "main-menu-credits",
    1154099: "crash-assistant",
    475358: "better-mount-hud",
    1291862: "cape-provider",
    574741: "zoomify",
    596224: "debugify",
    708967: "fastquit",
    634062: "no-chat-reports",
    619986: "optigui",
    308892: "litematica",
    244260: "minihud",
    297344: "tweakeroo",
    393442: "lambdynamiclights",
    409301: "bobby",
    508933: "distant-horizons",
    367706: "fancymenu",
    250398: "controlling",
    858542: "searchables",
    286924: "customskinloader",
    404870: "fabrishot",
    720811: "chunks-fade-in",
    315811: "shulkerboxtooltip",
    270441: "itemphysic-lite",
    238120: "ambience-music-mod",
    521126: "visuality",
    521480: "skin-layers-3d",
    532127: "legendary-tooltips",
}

# Isopod's own list had Konkrete right after FancyMenu before #50
FANCYMENU, KONKRETE = "367706", "410295"

# The slugs older Isopod versions wrote, and the project each one meant. None marks a slug with no
# CurseForge project, which is dropped.
LEGACY_SLUGS: Dict[str, Optional[int]] = {
    **{slug: mod_id for mod_id, slug in CLIENT_ONLY_MOD_IDS.items()},
    "konkrete": 410295,
    "iris-shaders": 455508,
    "borderlessfullscreen": 227441,
    "mainmenucredits": 618812,
    "crashassistant": 1154099,
    "custom-skin-loader": 286924,
    "perspectivemod": None,
    "chunk-fade": 720811,
    "shulbox-tooltip": 315811,
    "itemphysics-lite": 270441,
    "ambience": 238120,
    "skinlayers-3d": 521480,
    "wavesurfer": None,
}

# Java 9+ option older Isopod versions gave every server. Java 8 refuses to start with it.
ADD_OPENS = "--add-opens java.base/sun.misc=ALL-UNNAMED"

# Where the image's installer caches CurseForge API answers, under the server's data folder
CACHE_DIR = os.path.join(".cache", "curseforge")
CACHE_INDEX = "cache-index.json"


def exclude_mods_value() -> str:
    """CF_EXCLUDE_MODS for a new CurseForge modpack server."""
    return ",".join(str(mod_id) for mod_id in CLIENT_ONLY_MOD_IDS)


def migrate_exclude_mods(value: str) -> str:
    """CF_EXCLUDE_MODS with the slugs older Isopod versions wrote swapped for project IDs.

    Entries a user added themselves are kept as they are. Konkrete is dropped only where Isopod itself
    put it, in a list that still has all of Isopod's entries. Added by somebody, it's at another place.
    """
    result: List[str] = []
    for entry in (part.strip() for part in value.split(",")):
        if not entry:
            continue
        if entry.lower() in LEGACY_SLUGS:
            mod_id = LEGACY_SLUGS[entry.lower()]
            if mod_id is None:
                continue
            entry = str(mod_id)
        if entry not in result:
            result.append(entry)
    if {str(mod_id) for mod_id in CLIENT_ONLY_MOD_IDS} <= set(result):
        after_fancymenu = result.index(FANCYMENU) + 1
        if result[after_fancymenu:after_fancymenu + 1] == [KONKRETE]:
            del result[after_fancymenu]
    return ",".join(result)


def is_java8(java_variant: Optional[str]) -> bool:
    """Whether an itzg image variant (java8, java8-jdk...) runs Java 8."""
    return bool(java_variant) and java_variant.startswith("java8")


def without_add_opens(jvm_opts: str) -> str:
    """JVM_OPTS without the Java 9+ --add-opens option Isopod added."""
    return " ".join(jvm_opts.replace(ADD_OPENS, " ").split())


def repair_env(env: Dict[str, str], java_variant: Optional[str]) -> List[str]:
    """Fix the settings older Isopod versions gave a server, in place. Returns the keys it changed.

    java_variant is the server image's, from server_hardening.java_variant, or None for an image
    that isn't Java.
    """
    changed = []
    if env.get("TYPE", "").upper() == "AUTO_CURSEFORGE" and env.get("CF_EXCLUDE_MODS"):
        migrated = migrate_exclude_mods(env["CF_EXCLUDE_MODS"])
        if migrated != env["CF_EXCLUDE_MODS"]:
            env["CF_EXCLUDE_MODS"] = migrated
            changed.append("CF_EXCLUDE_MODS")
    if is_java8(java_variant) and ADD_OPENS in env.get("JVM_OPTS", ""):
        opts = without_add_opens(env["JVM_OPTS"])
        if opts:
            env["JVM_OPTS"] = opts
        else:
            del env["JVM_OPTS"]
        changed.append("JVM_OPTS")
    return changed


def clear_broken_cache(data_dir: str) -> bool:
    """Delete the installer's CurseForge cache if its index isn't whole JSON.

    An install that stops partway can leave the index cut short, and the next install then
    fails reading it. The cache only saves API calls, so it's safe to drop. Returns whether
    it was deleted.
    """
    cache_dir = os.path.join(data_dir, CACHE_DIR)
    index_path = os.path.join(cache_dir, CACHE_INDEX)
    if os.path.islink(cache_dir) or not os.path.isfile(index_path):
        return False
    try:
        with safe_files.open_inside(data_dir, index_path) as f:
            raw = f.read()
    except OSError:
        return False
    try:
        if isinstance(json.loads(raw), dict):
            return False
    except ValueError:
        pass
    shutil.rmtree(cache_dir, ignore_errors=True)
    return not os.path.exists(cache_dir)
