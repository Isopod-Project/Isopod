"""How long servers have run, and the most players they had at once (#58).

Kept in a server's metadata: the seconds it has run, and the moment up to which that's counted. A run is
counted as it goes, so a crash of Isopod or the computer loses a minute at most, and counting the same
run again, from a stop event or from what Docker remembers, adds only what's missing.
"""
import re
from typing import Iterable, Optional

UPTIME = "uptime"
PEAK_PLAYERS = "peak_players"
# How often running servers are counted
INTERVAL = 60
# The image's health check runs mc-monitor, which prints: version=1.21.4 online=2 max=20 motd='...', on Bedrock without motd
ONLINE_RE = re.compile(r"\bonline=(\d{1,6}) max=\d+")


def _number(value) -> float:
    # Up to the year 9999. Not a boolean, and NaN isn't between anything.
    return value if type(value) in (int, float) and 0 <= value < 253402300800 else 0


def _saved(meta: dict) -> tuple:
    saved = meta.get(UPTIME)
    saved = saved if isinstance(saved, dict) else {}
    return _number(saved.get("seconds")), _number(saved.get("until"))


def add_run(meta: dict, began: Optional[float], ended: float) -> Optional[dict]:
    """What to change in the metadata for a server that ran from began to ended, or None for nothing.
    began is None if it isn't known; then only the time since a recent count is added."""
    seconds, until = _saved(meta)
    if not began:
        if not 0 < ended - until <= 2 * INTERVAL:
            return None
        began = until
    if until > ended + 24 * 3600:
        until = 0  # The computer's clock was wrong when that was saved
    if ended <= max(began, until):
        return None
    return {UPTIME: {"seconds": seconds + ended - max(began, until), "until": ended}}


def total(meta: dict, began: Optional[float] = None, now: float = 0) -> int:
    """All the seconds a server has run, including the run that's going on since began."""
    current = add_run(meta, began, now) if began else None
    return int(_saved({**meta, **(current or {})})[0])


def players_online(state: dict) -> int:
    """The most players in the container's last health checks, from its State. 0 if they don't say."""
    checks: Iterable = ((state.get("Health") or {}).get("Log") or [])
    found = (ONLINE_RE.search(check.get("Output") or "") for check in checks if isinstance(check, dict))
    return max((int(match[1]) for match in found if match), default=0)


def peak(meta: dict) -> int:
    return int(_number(meta.get(PEAK_PLAYERS)))


def add_players(meta: dict, online: int) -> Optional[dict]:
    return {PEAK_PLAYERS: online} if online > peak(meta) else None
