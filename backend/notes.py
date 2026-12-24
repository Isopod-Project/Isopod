"""A server's notes: notes.md in its folder, where the server itself can't reach (#53)."""
import hashlib
import io
import os
import threading
from typing import Tuple

from . import safe_files

FILE_NAME = "notes.md"
MAX_LENGTH = 100_000

_saving = threading.Lock()


class ChangedMeanwhile(Exception):
    pass


class TooLong(Exception):
    pass


def read(path: str) -> Tuple[str, str]:
    """The notes and their revision, which is "" if there are none yet."""
    try:
        # Fails on anything but UTF-8, which would be damaged when it's saved again
        with io.TextIOWrapper(safe_files.open_file(os.path.join(path, FILE_NAME)), encoding="utf-8") as f:
            text = f.read(MAX_LENGTH + 1)
    except FileNotFoundError:
        return "", ""
    if len(text) > MAX_LENGTH:
        raise TooLong()
    return text, hashlib.sha256(text.encode()).hexdigest()


def save(path: str, text: str, revision: str) -> str:
    """Replace the notes and return the new revision. Raises ChangedMeanwhile if `revision` isn't the current one."""
    if len(text) > MAX_LENGTH:
        raise TooLong()
    with _saving:
        current, now = read(path)
        if now != revision:
            # The answer to an earlier save can have got lost
            if now and current == text:
                return now
            raise ChangedMeanwhile()
        safe_files.write_text(os.path.join(path, FILE_NAME), text)
        return read(path)[1]
