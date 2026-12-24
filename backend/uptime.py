"""How long servers have run, and the most players they had at once (#58).

Kept in a server's metadata: the seconds it has run, and for its latest runs when each began and up to when
it's counted. A run is counted as it goes, so a crash of Isopod or the computer loses a minute at most.
Counting the same run again, from a stop event or from what Docker remembers, adds only what's missing.
"""
import re
import time
from typing import Iterable, List, Optional

UPTIME = "uptime"
PEAK_PLAYERS = "peak_players"
# For a copied or imported server, which hasn't run yet
NEW = {UPTIME: None, PEAK_PLAYERS: 0}
# How often running servers are counted
INTERVAL = 60
# A server's stop can be reported after its next start, or found again later, but not many runs later
RUNS_KEPT = 5
SAME_START = 1
# The image's health check runs mc-monitor, which prints: version=1.21.4 online=2 max=20 motd='...', on Bedrock without motd
ONLINE_RE = re.compile(r"\bonline=(\d{1,6}) max=\d+")


def _number(value) -> float:
    # Up to the year 9999. Not a boolean, and NaN isn't between anything.
    return value if type(value) in (int, float) and 0 <= value < 253402300800 else 0


def _runs(saved: dict) -> List[tuple]:
    """The latest runs as (began, until), oldest first."""
    runs = saved.get("runs")
    pairs = [r for r in runs if isinstance(r, list) and len(r) == 2] if isinstance(runs, list) else []
    # Runs from when the computer's clock was ahead would hide the ones since
    latest = time.time() + 24 * 3600
    return sorted((_number(b), _number(u)) for b, u in pairs if 0 < _number(b) <= _number(u) < latest)


def _seconds(meta: dict) -> float:
    saved = meta.get(UPTIME)
    return _number(saved.get("seconds")) if isinstance(saved, dict) else 0


def add_run(meta: dict, began: Optional[float], ended: float) -> Optional[dict]:
    """What to change in the metadata for a server that ran from began to ended, or None for nothing.
    A run whose start isn't known isn't counted: it could be from before or after a stop that was missed."""
    if not began or ended <= began:
        return None
    saved = meta.get(UPTIME)
    runs = _runs(saved if isinstance(saved, dict) else {})
    # Docker's event and its container give start times that differ a little
    same = next((r for r in runs if abs(r[0] - began) < SAME_START), None)
    if same:
        added = ended - same[1]
        runs.remove(same)
        began = same[0]
    elif len(runs) == RUNS_KEPT and began < runs[0][0]:
        return None  # Too old to tell whether it was counted
    else:
        added = ended - began
    if added <= 0:
        return None
    runs = sorted([*runs, (began, ended)])[-RUNS_KEPT:]
    return {UPTIME: {"seconds": _seconds(meta) + added, "runs": [list(r) for r in runs]}}


def total(meta: dict, began: Optional[float] = None, now: float = 0) -> int:
    """All the seconds a server has run, including the run that's going on since began."""
    return int(_seconds({**meta, **((began and add_run(meta, began, now)) or {})}))


def players_online(state: dict) -> int:
    """The most players in the container's last health checks, from its State. 0 if they don't say."""
    checks: Iterable = ((state.get("Health") or {}).get("Log") or [])
    found = (ONLINE_RE.search(check.get("Output") or "") for check in checks if isinstance(check, dict))
    return max((int(match[1]) for match in found if match), default=0)


def peak(meta: dict) -> int:
    return int(_number(meta.get(PEAK_PLAYERS)))


def add_players(meta: dict, online: int) -> Optional[dict]:
    return {PEAK_PLAYERS: online} if online > peak(meta) else None
