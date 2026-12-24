"""Crash detection, crash-loop protection, and crash report parsing.

The watchdog follows Docker's container events. `docker compose stop/down/kill` send a
`kill` through the Docker API before the container dies, so a container that dies
without one, with a non-zero exit code, after running out of memory, or before it had
finished starting, has crashed.
Docker's restart policy restarts it, waiting longer after each quick failure; if it
crashes CRASH_LOOP_LIMIT times within CRASH_LOOP_WINDOW seconds, or fails to start that many
times in a row, the watchdog stops the server instead of letting it bootloop.
"""
import os
import re
import time
from typing import Callable, Dict, List, Optional, Set

from . import safe_files

# Isopod's restart policy names -> the compose `restart:` value. "always" keeps
# unless-stopped so servers still come back after the machine restarts.
RESTART_POLICIES = {"always": "unless-stopped", "on-failure": "on-failure", "never": "no"}
DEFAULT_RESTART_POLICY = "always"

CRASH_LOOP_LIMIT = 3
CRASH_LOOP_WINDOW = 120
# A container that dies this soon after an API kill was stopped on purpose.
KILL_GRACE_SECONDS = 60


def policy_from_compose(value) -> str:
    value = str(value or "no").lower()
    if value in ("unless-stopped", "always"):
        return "always"
    if value.startswith("on-failure"):
        return "on-failure"
    return "never"


class CrashWatchdog:
    def __init__(
        self,
        resolve_instance: Callable[[str], Optional[str]],
        save_meta: Callable[[str, dict], None],
        get_policy: Callable[[str], str],
        # Gets the folder, when the crash happened, and the metadata to save if it does stop the server
        halt: Callable[[str, float, dict], None],
        container_log: Optional[Callable[[str], str]] = None,
        # Gets the folder, when its server stopped, for whatever reason, and when it had started, if known
        stopped: Callable[[str, float, Optional[float]], None] = lambda path, at, began: None,
        # Gets a container and when its run began and ended. Whether the server finished starting in it,
        # or None if that isn't clear.
        got_ready: Callable[[str, float, float], Optional[bool]] = lambda container_id, began, ended: None,
        # Gets the folder, what happened (starting, online, offline or crashed) and the details. Mustn't take long.
        notify: Callable[[str, str, dict], None] = lambda path, event, details: None,
    ):
        self.resolve_instance = resolve_instance
        self.save_meta = save_meta
        self.get_policy = get_policy
        self.halt = halt
        # The end of a container's own output. With EXIT_ON_OOM, Java exits before the game log
        # records the error, so only the container output says it ran out of heap.
        self.container_log = container_log
        self.stopped = stopped
        self.got_ready = got_ready
        self.notify = notify
        self._starts: Dict[str, float] = {}
        self._healthy: Set[str] = set()
        self._kills: Dict[str, float] = {}
        self._ooms: Dict[str, float] = {}
        self._crashes: Dict[str, List[float]] = {}
        # Crashes in a row before the server had finished starting. A big modpack can take a minute to
        # fail, so these count however long they take.
        self._failed_starts: Dict[str, List[float]] = {}

    def handle_event(self, event: dict, now: Optional[float] = None) -> Optional[dict]:
        """Process one Docker event. Returns the crash it recorded, if any."""
        now = time.time() if now is None else now
        if event.get("Type") != "container":
            return None
        actor = event.get("Actor") or {}
        attrs = actor.get("Attributes") or {}
        container_id = actor.get("ID") or event.get("id") or ""
        project = attrs.get("com.docker.compose.project")
        if not project:
            return None
        action = event.get("Action") or event.get("status")
        if action == "kill":
            self._kills[container_id] = now
            return None
        if action == "oom":
            self._ooms[container_id] = now
            return None
        at = min(now, (event.get("timeNano") or now * 1e9) / 1e9)
        if action == "start":
            self._starts[container_id] = at
            self._healthy.discard(container_id)
            self._tell(self.resolve_instance(project), "starting", attrs, container_id, at, at)
            return None
        if action == "health_status: healthy":
            # Only the first time in a run that began while Isopod watched: a busy server can seem unhealthy for a moment
            if container_id in self._starts and container_id not in self._healthy:
                self._tell(self.resolve_instance(project), "online", attrs, container_id, self._starts[container_id], at)
            self._healthy.add(container_id)
            return None
        if action == "destroy":
            for seen in (self._kills, self._ooms, self._starts):
                seen.pop(container_id, None)
            self._healthy.discard(container_id)
            return None
        if action != "die":
            return None
        stopped_on_purpose = now - self._kills.pop(container_id, 0) < KILL_GRACE_SECONDS
        out_of_memory = now - self._ooms.pop(container_id, 0) < KILL_GRACE_SECONDS
        began = self._starts.pop(container_id, None)
        was_healthy = container_id in self._healthy
        self._healthy.discard(container_id)
        path = self.resolve_instance(project)
        if not path:
            return None
        stopped_at = at
        self.stopped(path, stopped_at, began)

        try:
            exit_code = int(attrs.get("exitCode", 0))
        except (TypeError, ValueError):
            exit_code = 0
        # Forge exits with 0 when it can't start, just like after /stop. That only works once a server has started (#67).
        failed_start = not stopped_on_purpose and not was_healthy and self._failed_to_start(container_id, began, stopped_at)
        if stopped_on_purpose or (exit_code == 0 and not out_of_memory and not failed_start):
            self._failed_starts.pop(path, None)
            self._tell(path, "offline", attrs, container_id, began, stopped_at)
            return None
        # Java running out of heap exits with code 1; only the log says why (#284)
        out_of_memory = out_of_memory or heap_exhausted(path) or self._log_says_oom(container_id)

        history = [t for t in self._crashes.get(path, []) if now - t < CRASH_LOOP_WINDOW] + [now]
        self._crashes[path] = history
        streak = self._failed_starts.pop(path, [])
        # Docker waits a minute at most, so after longer than that someone started it again
        if not failed_start or (streak and began - streak[-1] > CRASH_LOOP_WINDOW):
            streak = []
        if failed_start:
            streak = self._failed_starts[path] = [*streak, now]
        count = max(len(history), len(streak))
        crash = {"time": now, "exit_code": exit_code, "oom_killed": out_of_memory, "count": count}
        if failed_start:
            crash["failed_start"] = True
        name = os.path.basename(path)
        print(f"[watchdog] {name} {'failed to start' if failed_start else 'crashed'} "
              f"(exit code {exit_code}{', out of memory' if out_of_memory else ''}).")

        policy = self.get_policy(path)
        halted = policy != "never" and count >= CRASH_LOOP_LIMIT
        # on-failure only restarts a server that ended with an error
        restarts = not halted and (policy == "always" or (policy == "on-failure" and exit_code != 0))
        self._tell(path, "crashed", attrs, container_id, began, stopped_at, crash=crash, halted=halted, restarts=restarts)
        if halted:
            self._crashes[path] = []
            self._failed_starts.pop(path, None)
            how = "in a row" if len(streak) == count else f"within {CRASH_LOOP_WINDOW} seconds"
            print(f"[watchdog] {name} crashed {count} times {how}; stopping it instead of restarting it again.")
            self.halt(path, stopped_at, {"last_crash": crash, "crash_loop_halted": {
                "time": now, "count": count, "failed_starts": len(streak) == count}})
        else:
            self.save_meta(path, {"last_crash": crash})
        return crash

    def _tell(self, path: Optional[str], event: str, attrs: dict, container_id: str, began: Optional[float], at: float, **details) -> None:
        # Another program's project can have the same name as a server
        if not path or attrs.get("com.docker.compose.project.working_dir", path) != path:
            return
        try:
            self.notify(path, event, {"container": container_id, "began": began, "at": at, **details})
        except Exception as e:
            print(f"[watchdog] Couldn't pass on that {os.path.basename(path)} is {event}: {e}")

    def forget_runs(self) -> None:
        """For when events may have been missed: servers can have stopped and started in the meantime."""
        self._starts.clear()
        self._healthy.clear()
        self._failed_starts.clear()

    def _failed_to_start(self, container_id: str, began: Optional[float], ended: float) -> bool:
        # Without its start there's no telling which run the output is from
        if began is None:
            return False
        try:
            return self.got_ready(container_id, began, ended) is False
        except Exception:
            return False

    def _log_says_oom(self, container_id: str) -> bool:
        if not self.container_log or not container_id:
            return False
        try:
            return HEAP_OOM in (self.container_log(container_id) or "")
        except Exception:
            return False

    def run(self, get_client: Callable[[], object]) -> None:
        """Follow Docker events forever, reconnecting when the stream drops."""
        while True:
            client = get_client()
            if client is None:
                time.sleep(30)
                continue
            self.forget_runs()
            try:
                events = client.events(decode=True, filters={"type": "container", "event": ["start", "health_status", "die", "kill", "oom", "destroy"]})
                for event in events:
                    try:
                        self.handle_event(event)
                    except Exception as e:
                        print(f"[watchdog] Failed to handle Docker event: {e}")
            except Exception as e:
                print(f"[watchdog] Docker event stream ended ({e}); reconnecting.")
            time.sleep(5)


# Java's heap filling up. Docker's OOM kill is the other way a server runs out of memory.
HEAP_OOM = "java.lang.OutOfMemoryError"
LOG_TAIL_BYTES = 512 * 1024


# Java keeps running after a thread runs out of heap, and the server can sit at
# "Preparing spawn area: 0%" forever without crashing. This makes it exit instead, so the
# watchdog sees the crash and the dashboard can say it ran out of memory (#284).
EXIT_ON_OOM = "-XX:+ExitOnOutOfMemoryError"


def exit_on_oom(env: dict) -> bool:
    """Add EXIT_ON_OOM to a Java server's JVM_XX_OPTS. Returns whether env changed."""
    opts = str(env.get("JVM_XX_OPTS") or "")
    if EXIT_ON_OOM in opts.split():
        return False
    env["JVM_XX_OPTS"] = f"{opts} {EXIT_ON_OOM}".strip()
    return True


def heap_exhausted(instance_path: str) -> bool:
    """Whether the server's latest log ends in Java running out of heap."""
    log = os.path.join(instance_path, "data", "logs", "latest.log")
    try:
        with safe_files.open_inside(os.path.join(instance_path, "data"), log) as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - LOG_TAIL_BYTES))
            tail = f.read().decode("utf-8", errors="replace")
    except OSError:
        return False
    return HEAP_OOM in tail


# --- Crash reports ------------------------------------------------------------------

MAX_REPORT_CHARS = 200_000
EXCEPTION_RE = re.compile(r"^[\w$.]+(?:Exception|Error|Throwable)\b")
# Only from the start of a word. A long one without .jar would be tried again from each letter.
JAR_RE = re.compile(r"(?<![\w.+\-])[\w.+\-]+\.jar")


def latest_crash_report(instance_path: str, mod_files: List[str] = ()) -> Optional[dict]:
    """The newest report in data/crash-reports, with what analyze_report finds in it."""
    report = read_latest_report(instance_path)
    return report and {**report, **analyze_report(report["text"], mod_files)}


def read_latest_report(instance_path: str) -> Optional[dict]:
    report_dir = os.path.join(instance_path, "data", "crash-reports")
    data_dir = os.path.join(instance_path, "data")
    try:
        with safe_files.open_folder(data_dir, report_dir) as at:
            reports = [(e.stat(follow_symlinks=False).st_mtime, e.name) for e in os.scandir(report_dir if at is None else at)
                       if e.is_file(follow_symlinks=False) and e.name.endswith(".txt")]
        if not reports:
            return None
        created, name = max(reports)
        with safe_files.open_text(os.path.join(report_dir, name), data_dir) as f:
            text = f.read(MAX_REPORT_CHARS)
    except (FileNotFoundError, safe_files.UnsafePathError):
        return None
    return {"name": name, "created": created, "text": text}


def _suspected_mods(lines: List[str]) -> List[str]:
    """Forge/NeoForge list suspects as 'Suspected Mods: Name (id), Version: x', inline or on indented lines."""
    suspects: List[str] = []
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not re.match(r"^Suspected Mods?:", stripped):
            continue
        rest = stripped.split(":", 1)[1].strip()
        entries = [rest] if rest else []
        if not rest:
            indent = len(line) - len(line.lstrip())
            for follow in lines[i + 1:]:
                if not follow.strip() or len(follow) - len(follow.lstrip()) <= indent:
                    break
                if "Issue tracker" not in follow and not follow.strip().startswith("at "):
                    entries.append(follow.strip())
        for entry in entries:
            for part in entry.split(","):
                name = part.strip()
                if name and not name.lower().startswith(("version", "issue tracker")) and name.upper() not in ("NONE", "UNKNOWN"):
                    suspects.append(name)
    return list(dict.fromkeys(suspects))


def analyze_report(text: str, mod_files: List[str] = ()) -> dict:
    lines = text.splitlines()
    description = next((l.split(":", 1)[1].strip() for l in lines if l.startswith("Description:")), None)
    caused_by = [l.strip()[len("Caused by:"):].strip() for l in lines if l.strip().startswith("Caused by:")]
    root_cause = caused_by[-1] if caused_by else next((l.strip() for l in lines if EXCEPTION_RE.match(l.strip())), None)

    suspects = _suspected_mods(lines)
    # System Details lists every installed jar, so only look for jar names above it
    head = text.split("-- System Details --", 1)[0]
    installed = {os.path.basename(f).lower().replace(".disabled", ""): f for f in mod_files}
    for jar in JAR_RE.findall(head):
        if jar.lower() in installed and installed[jar.lower()] not in suspects:
            suspects.append(installed[jar.lower()])
    return {"description": description, "root_cause": root_cause, "suspects": suspects}
