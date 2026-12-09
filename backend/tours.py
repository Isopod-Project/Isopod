"""Store dashboard tour state for #302 in .isopod_tours.json under SERVERS_DIR."""
import json
import os
import re
import threading
from typing import Callable, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

TOURS_FILE = ".isopod_tours.json"
PRE_TOURS_VERSION = "v0.5.0"
MAX_SEEN = 200
TOUR_ID_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{0,63}$")
VERSION_RE = re.compile(r"^v?\d+\.\d+\.\d+([-+.][A-Za-z0-9.-]+)?$")


def _valid_id(value):
    return isinstance(value, str) and TOUR_ID_RE.fullmatch(value) is not None


def _valid_version(value):
    return isinstance(value, str) and len(value) <= 32 and VERSION_RE.fullmatch(value) is not None


class TourStore:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()

    def load(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict) or not isinstance(data.get("seen"), list) or "last_version" not in data:
                raise ValueError("unexpected tour state format")
            seen = dict.fromkeys(item for item in data["seen"] if _valid_id(item))
            version = data["last_version"]
            return {"seen": list(seen)[-MAX_SEEN:], "last_version": version if _valid_version(version) else None}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, RecursionError) as exc:
            print(f"Could not read dashboard tour state: {exc}")
        return {"seen": [], "last_version": None}

    def _save(self, state):
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        with open(self.path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(state, f)
        os.replace(self.path + ".tmp", self.path)

    def mark_existing_install(self, admin_exists: bool) -> None:
        with self._lock:
            if admin_exists and not os.path.exists(self.path):
                self._save({"seen": [], "last_version": PRE_TOURS_VERSION})

    def update(self, add_seen: list[str] | None, last_version: str | None) -> dict:
        ids = add_seen or []
        if len(ids) > MAX_SEEN:
            raise HTTPException(400, "Too many tour IDs.")
        if any(not _valid_id(item) for item in ids):
            raise HTTPException(400, "Invalid tour ID.")
        if last_version is not None and not _valid_version(last_version):
            raise HTTPException(400, "Invalid version.")
        with self._lock:
            state = self.load()
            state["seen"] = list(dict.fromkeys(state["seen"] + ids))[-MAX_SEEN:]
            if last_version is not None:
                state["last_version"] = last_version
            self._save(state)
            return state


class TourUpdate(BaseModel):
    seen: List[str] = []
    last_version: Optional[str] = None


def create_router(store: TourStore, current_version: Callable[[], str]) -> APIRouter:
    router = APIRouter(prefix="/api/tours")

    @router.get("")
    def get_tours():
        return {**store.load(), "current_version": current_version()}

    @router.put("")
    def update_tours(body: TourUpdate):
        return {**store.update(body.seen, body.last_version), "current_version": current_version()}

    return router
