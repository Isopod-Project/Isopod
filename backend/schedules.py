"""Schedules: start, stop or restart a server, or send it a console command, at set times (#63).

A server's own schedules live in its isopod-meta.json under "schedules". Those for all servers are in
isopod_schedules.json next to the servers. A schedule runs at `next_at`, which is moved on before the
action starts, so that nothing runs twice when Isopod is stopped in the middle.
"""
import asyncio
import re
import time
import uuid
import zoneinfo
from datetime import datetime, timedelta
from typing import Awaitable, Callable, Dict, List, NamedTuple, Optional, Set, Tuple

META_KEY = "schedules"
ACTIONS = ("restart", "stop", "start", "command")
UNITS = {"minutes": 60, "hours": 3600, "days": 86400}
MAX_SCHEDULES = 50
MAX_NAME = 60
MAX_COMMAND = 1000
MAX_CRON = 200
MAX_INTERVAL = 366 * 86400
# How late a schedule may still run, for example after an update of Isopod. A nightly restart mustn't come at noon.
GRACE = 5 * 60
# All servers are restarted one after another, so the last ones may be later than that
GRACE_IN_LINE = 60 * 60
# February 29 can be 8 years away
MAX_DAYS_AHEAD = 366 * 8 + 1

DONE, SKIPPED, FAILED = "done", "skipped", "failed"

_MONTHS = {name: n for n, name in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_WEEKDAYS = {name: n for n, name in enumerate("sun mon tue wed thu fri sat".split())}
_FIELDS = (("minute", 0, 59, {}), ("hour", 0, 23, {}), ("day of the month", 1, 31, {}),
           ("month", 1, 12, _MONTHS), ("day of the week", 0, 7, _WEEKDAYS))
_ALIASES = {"@hourly": "0 * * * *", "@daily": "0 0 * * *", "@midnight": "0 0 * * *", "@weekly": "0 0 * * 0",
            "@monthly": "0 0 1 * *", "@yearly": "0 0 1 1 *", "@annually": "0 0 1 1 *"}
_CRON_PART = re.compile(r"(?:(\*)|([0-9]{1,2}|[a-z]{3})(?:-([0-9]{1,2}|[a-z]{3}))?)(?:/([0-9]{1,2}))?")


class Cron(NamedTuple):
    minutes: Set[int]
    hours: Set[int]
    days: Set[int]
    months: Set[int]
    weekdays: Set[int]  # 0 is Sunday
    # With both kinds of day given, cron runs on days that match either
    either_day: bool

    def on(self, day) -> bool:
        if day.month not in self.months:
            return False
        in_month, in_week = day.day in self.days, day.isoweekday() % 7 in self.weekdays
        return (in_month or in_week) if self.either_day else (in_month and in_week)


def _field(text: str, label: str, low: int, high: int, names: Dict[str, int]) -> Set[int]:
    def number(value: str) -> int:
        n = names.get(value, -1) if value.isalpha() else int(value)
        if not low <= n <= high:
            raise ValueError(f"{value} isn't a valid {label} in a cron expression.")
        return n

    found: Set[int] = set()
    for part in text.split(","):
        match = _CRON_PART.fullmatch(part)
        if not match:
            raise ValueError(f"Isopod doesn't understand “{part}” as the {label} of a cron expression.")
        star, first, last, step = match.groups()
        start = low if star else number(first)
        end = high if star or (step and not last) else number(last) if last else start
        if end < start:
            raise ValueError(f"The range {part} for the {label} runs backwards.")
        if step and int(step) == 0:
            raise ValueError(f"The step in {part} for the {label} must be at least 1.")
        found.update(range(start, end + 1, int(step or 1)))
    return found


def parse_cron(text: str) -> Cron:
    text = " ".join(text.lower().split())
    if len(text) > MAX_CRON:
        raise ValueError("This cron expression is too long.")
    parts = _ALIASES.get(text, text).split(" ")
    if len(parts) != 5:
        raise ValueError("A cron expression has five parts: minute, hour, day of the month, month, and day of the week.")
    minutes, hours, days, months, weekdays = (_field(part, *field) for part, field in zip(parts, _FIELDS))
    return Cron(minutes, hours, days, months, {d % 7 for d in weekdays},
                not parts[2].startswith("*") and not parts[4].startswith("*"))


def _zone(name: str) -> zoneinfo.ZoneInfo:
    try:
        return zoneinfo.ZoneInfo(name)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError, OSError) as e:
        raise ValueError("Isopod doesn't know this time zone.") from e


def next_cron(cron: Cron, zone: zoneinfo.ZoneInfo, after: float) -> Optional[float]:
    """The first time after `after` that matches, or None if there is none."""
    today = datetime.fromtimestamp(after, zone).date()
    # When the clocks change, "every 5 minutes" goes on without a gap, while "at 2:30" runs once that
    # night: at 3:30 if 2:30 is skipped, and the first time if there are two.
    every_hour = len(cron.hours) == 24
    for ahead in range(MAX_DAYS_AHEAD):
        day = today + timedelta(days=ahead)
        if not cron.on(day):
            continue
        times = []
        for hour in cron.hours:
            for minute in cron.minutes:
                for fold in ((0, 1) if every_hour else (0,)):
                    local = datetime(day.year, day.month, day.day, hour, minute, tzinfo=zone, fold=fold)
                    at = local.timestamp()
                    if at <= after:
                        continue
                    if every_hour and datetime.fromtimestamp(at, zone).replace(tzinfo=None) != local.replace(tzinfo=None):
                        continue
                    times.append(at)
        if times:
            return min(times)
    return None


def next_run(schedule: dict, after: float) -> Optional[float]:
    if schedule["cron"]:
        return next_cron(parse_cron(schedule["cron"]), _zone(schedule["timezone"]), after)
    # On a whole minute, which is when schedules are looked at
    return -(-after // 60) * 60 + schedule["every"] * UNITS[schedule["unit"]]


def next_runs(schedule: dict, after: float, count: int) -> List[float]:
    found: List[float] = []
    while len(found) < count and (at := next_run(schedule, found[-1] if found else after)) is not None:
        found.append(at)
    return found


def _one_line(value: str, label: str, longest: int) -> str:
    value = value.strip()
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError(f"The {label} must be a single line of text.")
    if len(value) > longest:
        raise ValueError(f"The {label} can have at most {longest} characters.")
    return value


def validate_times(data: dict) -> dict:
    """Just when a schedule runs, checked: either `cron` with its time zone, or `every` and `unit`."""
    cron = " ".join(str(data.get("cron") or "").split())
    if cron:
        zone = str(data.get("timezone") or "UTC")
        times = {"cron": cron, "timezone": zone, "every": None, "unit": None}
        parse_cron(cron), _zone(zone)
        if next_run(times, time.time()) is None:
            raise ValueError("This cron expression never comes up: there's no such date.")
        return times
    every, unit = data.get("every"), data.get("unit")
    if type(every) is not int or every < 1 or unit not in UNITS:
        raise ValueError("Say how often it should run, as a whole number of minutes, hours or days.")
    if every * UNITS[unit] > MAX_INTERVAL:
        raise ValueError("A schedule has to run at least once a year.")
    return {"cron": None, "timezone": None, "every": every, "unit": unit}


def validate(data: dict, previous: Optional[dict] = None) -> dict:
    """The schedule to save, or a ValueError that says what's wrong. When it runs next only changes with
    its times, or when it's turned on."""
    action = data.get("action")
    if action not in ACTIONS:
        raise ValueError("Choose what the schedule does: restart, stop, start, or a console command.")
    command = _one_line(str(data.get("command") or ""), "command", MAX_COMMAND) if action == "command" else ""
    if action == "command" and not command:
        raise ValueError("Type the command to run.")
    times = validate_times(data)
    schedule = {
        "id": previous["id"] if previous else uuid.uuid4().hex,
        "name": _one_line(str(data.get("name") or ""), "name", MAX_NAME),
        "action": action, "command": command, **times,
        "enabled": data.get("enabled") is not False,
        "last": previous["last"] if previous else None,
    }
    same = previous and previous["enabled"] and all(previous[key] == value for key, value in times.items())
    schedule["next_at"] = None if not schedule["enabled"] else previous["next_at"] if same else next_run(schedule, time.time())
    return schedule


def _loaded(data) -> Optional[dict]:
    """A saved schedule, or None if it can't be used. An imported server's could hold anything."""
    try:
        next_at, last, saved_id = data.get("next_at"), data.get("last"), data.get("id")
        if not isinstance(saved_id, str) or not re.fullmatch(r"[0-9a-f]{32}", saved_id):
            return None
        usable = isinstance(last, dict) and last.get("result") in (DONE, SKIPPED, FAILED) and type(last.get("time")) in (int, float)
        previous = {"id": saved_id, "enabled": False, "next_at": None,
                    "last": {"time": last["time"], "result": last["result"], "text": str(last.get("text") or "")} if usable else None}
        schedule = validate({**data, "enabled": False}, previous)
        schedule["enabled"] = data.get("enabled") is True
        if schedule["enabled"]:
            schedule["next_at"] = next_at if type(next_at) in (int, float) and 0 < next_at < 253402300800 else next_run(schedule, time.time())
        return schedule
    except (AttributeError, ValueError, OverflowError):
        return None


def load(saved: Optional[dict]) -> List[dict]:
    """The schedules in a server's metadata, or in the file for all servers."""
    found = (saved or {}).get(META_KEY)
    if not isinstance(found, list):
        return []
    return [s for s in map(_loaded, found[:MAX_SCHEDULES]) if s]


def turned_off(saved: dict) -> Optional[dict]:
    """The change to the metadata of a copied or imported server, which mustn't start by itself or run
    commands before its owner has looked at the schedules that came with it."""
    if META_KEY not in saved:
        return None
    return {META_KEY: [{**s, "enabled": False, "next_at": None, "last": None} for s in load(saved)]}


def _is_due(schedule: dict, now: float) -> bool:
    return schedule["enabled"] and schedule["next_at"] is not None and schedule["next_at"] <= now


def _too_far(schedule: dict, now: float) -> bool:
    """Whether its next time was worked out while the computer's clock was ahead."""
    if not schedule["enabled"] or schedule["next_at"] is None or schedule["next_at"] - now <= 3600:
        return False
    expected = next_run(schedule, now)
    return expected is not None and schedule["next_at"] > expected


def take_due(saved: Optional[dict], now: float) -> Tuple[Optional[dict], List[dict]]:
    """The change that moves the due schedules on to their next time (None if there are none), and those to run now."""
    schedules, to_run, changed = load(saved), [], False
    for schedule in schedules:
        due = _is_due(schedule, now)
        if not due and not _too_far(schedule, now):
            continue
        changed = True
        if due and now - schedule["next_at"] <= GRACE:
            to_run.append(dict(schedule))
        elif due:
            schedule["last"] = {"time": schedule["next_at"], "result": SKIPPED, "text": "Isopod wasn't running at that time."}
        if schedule["cron"] or not due:
            schedule["next_at"] = next_run(schedule, now)
        else:
            step = schedule["every"] * UNITS[schedule["unit"]]
            schedule["next_at"] += ((now - schedule["next_at"]) // step + 1) * step
    return ({META_KEY: schedules} if changed else None), to_run


def is_wanted(saved: Optional[dict], schedule: dict) -> bool:
    """Whether a schedule that's waiting for its turn is still there, turned on, and says the same. A new server
    in the folder of a deleted one doesn't have it."""
    return any(s["enabled"] and all(s[key] == schedule[key] for key in ("id", "action", "command")) for s in load(saved))


def with_result(saved: Optional[dict], schedule_id: str, result: dict) -> Optional[dict]:
    schedules = load(saved)
    for schedule in schedules:
        if schedule["id"] == schedule_id:
            schedule["last"] = result
            return {META_KEY: schedules}
    return None  # Deleted meanwhile


def summary(results: List[Tuple[str, str, str]]) -> Tuple[str, str]:
    """One result for a schedule that ran on several servers, from each one's (name, result, text)."""
    if not results:
        return SKIPPED, "There are no servers."
    done = [name for name, result, _ in results if result == DONE]
    lines = [f"Done on {len(done)} of {len(results)} servers."] if len(results) > 1 or done else []
    lines += [f"{name}: {text}" for wanted in (FAILED, SKIPPED) for name, result, text in results if result == wanted]
    kinds = {result for _, result, _ in results}
    return FAILED if FAILED in kinds else DONE if done else SKIPPED, " ".join(lines)


# Changes the metadata of the server with this folder, or the file for all servers (None)
Update = Callable[[Optional[str], Callable[[Optional[dict]], Optional[dict]]], object]


class Scheduler:
    def __init__(self, servers: Callable[[], List[Tuple[str, str]]], read: Callable[[Optional[str]], Optional[dict]],
                 update: Update, run_on: Callable[[str, dict, Callable[[], bool]], Awaitable[Tuple[str, str]]]):
        """`servers` lists (folder, name). `run_on` does what a schedule says to one server and tells how it went.
        Right before that, it asks its last argument whether the schedule is still wanted."""
        self._servers, self._read, self._update, self._run_on = servers, read, update, run_on
        self._tasks: Set[asyncio.Task] = set()
        # Those that haven't ended yet, so that a slow one isn't started again on top
        self._running: Set[Tuple[Optional[str], str]] = set()
        # What's due on a server at the same time goes one after another
        self._turns: Dict[str, asyncio.Lock] = {}

    def _take_due(self) -> List[Tuple[Optional[str], dict]]:
        now, found = time.time(), []
        for scope in (None, *(path for path, _ in self._servers())):
            try:
                if take_due(self._read(scope), now)[0] is None:
                    continue
                to_run: List[dict] = []

                def change(saved: Optional[dict]) -> Optional[dict]:
                    changes, to_run[:] = take_due(saved, now)
                    return changes
                self._update(scope, change)
                found += [(scope, schedule) for schedule in to_run]
            except Exception as e:
                # Not run: if its next time can't be saved, it would run again every minute
                print(f"Couldn't check the schedules of {scope or 'all servers'}: {e!r}")
        return found

    async def run_due(self) -> None:
        """Start what's due, without waiting for it."""
        commands: List[Tuple[Optional[str], asyncio.Task]] = []
        due = await asyncio.to_thread(self._take_due)
        # A warning to the players comes before the restart it's about
        for scope, schedule in sorted(due, key=lambda item: item[1]["action"] != "command"):
            key = (scope, schedule["id"])
            if key in self._running:
                print(f"The schedule “{schedule['name'] or schedule['action']}” is still busy, so it doesn't run again now")
                continue
            self._running.add(key)
            is_command = schedule["action"] == "command"
            before = [] if is_command else [task for other, task in commands if None in (scope, other) or scope == other]
            task = asyncio.create_task(self._run(scope, schedule, before))
            if is_command:
                commands.append((scope, task))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
            task.add_done_callback(lambda _, key=key: self._running.discard(key))

    async def finished(self) -> None:
        while self._tasks:
            await asyncio.wait(set(self._tasks))

    async def _on_server(self, scope: Optional[str], path: str, schedule: dict) -> Tuple[str, str]:
        async with self._turns.setdefault(path, asyncio.Lock()):
            if time.time() - schedule["next_at"] > (GRACE_IN_LINE if scope is None else GRACE):
                return SKIPPED, "Its turn came too late, because what was before it took too long."
            try:
                return await self._run_on(path, schedule, lambda: is_wanted(self._read(scope), schedule))
            except Exception as e:
                print(f"A schedule failed on {path}: {e!r}")
                return FAILED, "Something went wrong. Isopod's log says more."

    async def _run(self, scope: Optional[str], schedule: dict, before: List[asyncio.Task]) -> None:
        began = time.time()
        if before:
            await asyncio.wait(before)
        if scope is not None:
            result, text = await self._on_server(scope, scope, schedule)
        else:
            servers = await asyncio.to_thread(self._servers)
            if schedule["action"] == "command":
                answers = await asyncio.gather(*(self._on_server(None, path, schedule) for path, _ in servers))
            else:
                # Servers that all start at once can be too much for the computer
                answers = [await self._on_server(None, path, schedule) for path, _ in servers]
            result, text = summary([(name, *answer) for (_, name), answer in zip(servers, answers)])
        print(f"Schedule “{schedule['name'] or schedule['action']}” ({scope or 'all servers'}): {result}. {text}")
        outcome = {"time": began, "result": result, "text": text[:1000]}
        try:
            await asyncio.to_thread(self._update, scope, lambda saved: with_result(saved, schedule["id"], outcome))
        except OSError as e:
            print(f"Couldn't save how a schedule went: {e}")

    async def loop(self) -> None:
        while True:
            # Just after each whole minute, so that 4:00 means 4:00
            await asyncio.sleep(60 - time.time() % 60 + 0.2)
            try:
                await self.run_due()
            except Exception as e:
                print(f"Scheduler error: {e!r}")
