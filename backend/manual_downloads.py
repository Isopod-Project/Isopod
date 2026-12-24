"""Mods of a CurseForge pack that someone has to download by hand (#421).

Some authors don't allow automated downloads. The image's installer then stops the server and lists those
mods in data/MODS_NEED_DOWNLOAD.txt. It takes them from the folder in CF_DOWNLOADS_REPO instead, if they're there.
"""
import os
import re
from typing import List, Optional

from . import safe_files

LIST_NAME = "MODS_NEED_DOWNLOAD.txt"
# In the server's data folder, which is the only one its container can see
FOLDER = "downloads"
ENV_KEY = "CF_DOWNLOADS_REPO"
CONTAINER_FOLDER = f"/data/{FOLDER}"

MAX_BYTES = 256 * 1024
MAX_MODS = 500
# The installer writes the list right before it gives up
SAME_CRASH_SECONDS = 60
PAGE = "https://www.curseforge.com/"


def parse(text: str) -> List[dict]:
    """The mods in the installer's table: name, version, file name and download page, with two or more spaces between."""
    mods = []
    for line in text.splitlines():
        cells = re.split(r" {2,}|\t", line.strip())
        if len(cells) < 3:
            continue
        name, file, url = cells[0], cells[-2], cells[-1]
        # The server can write to this file, so only what can be one of these mods
        if url.startswith(PAGE) and file.lower().endswith((".jar", ".zip")) and not re.search(r"[/\\\x00-\x1f]", file):
            mods.append({"name": name, "file": file, "url": url})
        if len(mods) == MAX_MODS:
            break
    return mods


def _is_here(data: str, file: str) -> bool:
    for folder in (FOLDER, os.path.join(FOLDER, "mods")):
        path = os.path.join(data, folder, file)
        if safe_files.is_inside(data, path) and os.path.isfile(path):
            return True
    return False


def needed(path: str, crashed_at: Optional[float]) -> List[dict]:
    """The mods that made a server's start fail at crashed_at, and whether each has been added since.

    The list stays behind after an install that worked, so one from another time doesn't count."""
    data = os.path.join(path, "data")
    try:
        with safe_files.open_inside(data, os.path.join(data, LIST_NAME)) as f:
            if not crashed_at or abs(os.fstat(f.fileno()).st_mtime - crashed_at) > SAME_CRASH_SECONDS:
                return []
            text = f.read(MAX_BYTES).decode("utf-8", errors="replace")
    except OSError:
        return []
    return [{**mod, "added": _is_here(data, mod["file"])} for mod in parse(text)]


def set_folder(env: dict, path: str) -> bool:
    """Tell the installer about the folder while there is one. It stops if the folder it's told doesn't exist.

    Changes env in place, except for a folder the user chose. Returns whether it changed."""
    data = os.path.join(path, "data")
    folder = os.path.join(data, FOLDER)
    is_there = (env.get("TYPE") or "").upper() == "AUTO_CURSEFORGE" and os.path.isdir(folder) and safe_files.is_inside(data, folder)
    if is_there and not env.get(ENV_KEY):
        env[ENV_KEY] = CONTAINER_FOLDER
        return True
    if not is_there and env.get(ENV_KEY) == CONTAINER_FOLDER:
        del env[ENV_KEY]
        return True
    return False
