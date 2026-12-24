"""The server image's list of the Modrinth files it downloaded (#392).

At each start the image downloads the newest version of every mod in MODRINTH_PROJECTS, or the one
it's pinned to, and then deletes the files on its list that it didn't get this time. It doesn't
know a file Isopod downloaded, or one that was turned off for a while, so the old version stayed
next to the new one. Putting such a file on the list makes the image replace it, and only once
the new version is there.
"""
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from typing import Callable, Dict, Iterable, Optional

from . import rollback, safe_files

MANIFEST = ".modrinth-manifest.json"
# The same for CURSEFORGE_FILES, which only the image writes
CURSEFORGE_MANIFEST = ".curseforge-files-manifest.json"
MAX_MANIFEST_BYTES = 1024 * 1024  # The server can write anything there; 1,000 mods take about 60 KB


def sha1(path: str) -> str:
    with safe_files.open_mod(path) as f:
        return hashlib.file_digest(f, lambda: hashlib.sha1(usedforsecurity=False)).hexdigest()


def _read(path: str) -> object:
    with safe_files.open_file(path) as f:
        text = f.read(MAX_MANIFEST_BYTES + 1)
    if len(text) > MAX_MANIFEST_BYTES:
        raise ValueError(f"{MANIFEST} is too large")
    return json.loads(text)


def hand_over(data_dir: str, mods_dir: str, records: Dict[str, dict], enabled: Iterable[str],
              jar_id: Callable[[str], Optional[str]]) -> Dict[str, dict]:
    """List the files recorded for these projects as the image's own, if they're still the same: a file the
    user added is never deleted, also under a name that was a mod's before. sha1 is only recorded once Modrinth
    confirmed it, so a mod someone changed isn't either. Returns new records for the mods the image replaced since the last time."""
    path = os.path.join(data_dir, MANIFEST)
    if not records or os.path.dirname(os.path.abspath(mods_dir)) != os.path.abspath(data_dir) or not os.path.isdir(mods_dir):
        return {}
    try:
        manifest = _read(path)
    except FileNotFoundError:
        manifest = {"@type": "me.itzg.helpers.modrinth.ModrinthManifest", "files": [], "projects": []}
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), list):
        return {}
    folder = os.path.basename(mods_dir)
    listed = list(dict.fromkeys(f for f in manifest["files"] if isinstance(f, str)))
    on_disk = {e.name for e in os.scandir(mods_dir) if e.is_file(follow_symlinks=False)}
    here = {re.sub(r"\.disabled$", "", name) for name in on_disk}

    replaced = {}
    recorded = {rec.get("file") for rec in records.values()}
    for name in (f.removeprefix(f"{folder}/") for f in listed if f.startswith(f"{folder}/")):
        if name not in here or name in recorded:
            continue
        mod_id = jar_id(os.path.join(mods_dir, name if name in on_disk else f"{name}.disabled"))
        project = rollback.project_for_file(name, mod_id, records)
        if project and records[project].get("file") not in here:
            replaced[project] = {**records[project], "file": name, "mod_id": mod_id, "sha1": None}

    now = {**records, **replaced}
    ours = {f"{folder}/{now[mid]['file']}": now[mid]["sha1"] for mid in enabled
            if mid in now and now[mid].get("file") in on_disk and now[mid].get("sha1")}
    same = [f for f, published in ours.items() if sha1(os.path.join(data_dir, f)) == published]
    # One that was changed since comes off the list again: the start it was put there for may have failed
    files = [f for f in listed if f not in ours or f in same]
    files += [f for f in same if f not in files]
    if files != listed:
        manifest["files"] = files
        manifest["timestamp"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        safe_files.write_json(path, manifest)
    return replaced
