"""Runs the Docker commands that change a server, one at a time per server.

Starting a server can take many minutes when its image has to be downloaded, so it runs off
the event loop with everything else still answering (#317). That makes it possible for a
second request to arrive in the middle, so each server has at most one operation going:

- a second start, or a rename during a start, is refused with a clear message
- Stop, Force Kill and Delete interrupt a start, so a slow download can be called off
- Force Kill also interrupts a stop that hangs

Exports and duplicates only read the server's files, so several can go on at once (#322), but
nothing may change the files under them: Stop and Delete call them off, and Force Kill leaves
them be. Everything else has to wait for them.
"""
import asyncio
import contextlib
import os
import signal
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Awaitable, Callable, Dict, Iterable, Iterator, List, Optional, Set

from fastapi import HTTPException

# With the image already here, `up` only has to create a container
START_TIMEOUT = 5 * 60
# Long enough for the image on a slow connection. Stop calls it off sooner.
START_WITH_DOWNLOAD_TIMEOUT = 60 * 60
# Docker gives the server time to save its world first
STOP_TIMEOUT = 5 * 60
KILL_TIMEOUT = 60
# How long Stop waits for an interrupted start to end
INTERRUPT_TIMEOUT = 30
# Set on the answer to a request that another one called off, so the dashboard doesn't show it as a failure
INTERRUPTED_HEADER = "X-Isopod-Interrupted"

_BUSY = {
    "start": "This server is already starting.",
    "stop": "This server is still stopping. Try again when it has stopped.",
    "kill": "This server is being force killed. Try again in a moment.",
    "delete": "This server is being deleted.",
    "rename": "This server is being renamed. Try again in a moment.",
    "restore": "A backup is being restored on this server. Try again when it's done.",
    "copy": "This server is being exported or duplicated. Try again when it's done.",
    "mods": "This server's mods are being updated. Try again in a moment.",
    "world": "This server's world is being changed. Try again when it's done.",
    "rollback": "A mod is being rolled back on this server. Try again when it's done.",
}

_RESTARTING = "This server is already restarting."

# Starts get their own threads: downloads that take an hour mustn't use up the ones other work needs
_start_threads = ThreadPoolExecutor(max_workers=32, thread_name_prefix="server-start")


class Operation:
    def __init__(self, kind: str, cancelled: Optional[threading.Event] = None):
        self.kind = kind
        # What the dashboard shows meanwhile, when there's more to say than the kind
        self.detail: Optional[str] = None
        # Kinds of operation this one called off to run
        self.interrupted: Set[str] = set()
        # Host ports the server is starting with. Its settings may be saved with others meanwhile.
        self.ports: Set[int] = set()
        self._cancelled = cancelled or threading.Event()
        self._on_cancel: Optional[Callable[[], None]] = None

    def cancel(self) -> None:
        if self.cancelled:
            return
        self._cancelled.set()
        if self._on_cancel:
            self._on_cancel()

    @property
    def cancel_event(self) -> threading.Event:
        """Set once it's called off, for work that looks at it now and then."""
        return self._cancelled

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()

    def raise_if_cancelled(self) -> None:
        if self.cancelled:
            raise HTTPException(
                status_code=409,
                detail=f"The {self.kind} was called off by a newer request.",
                headers={INTERRUPTED_HEADER: self.kind},
            )


_active: Dict[str, Operation] = {}
_copies: Dict[str, List[Operation]] = {}
_ended: Dict[str, float] = {}
# How many times each server was asked to stop, counted when the request arrives
_stop_requests: Dict[str, int] = {}
# Servers that a request is stopping to start again
_restarting: Set[str] = set()
_changed = threading.Condition()


def _key(instance_path: str) -> str:
    return os.path.normcase(os.path.abspath(instance_path))


def _refuse_if_busy(key: str) -> None:
    for other in [_active.get(key), *_copies.get(key, [])]:
        if other:
            raise HTTPException(status_code=409, detail=_BUSY[other.kind])


def current(instance_path: str) -> Optional[Operation]:
    with _changed:
        return _active.get(_key(instance_path))


def is_busy(instance_path: str) -> bool:
    """Whether anything is going on with the server that a scheduled action has to wait for."""
    key = _key(instance_path)
    with _changed:
        return key in _active or key in _restarting or bool(_copies.get(key))


def is_restarting(instance_path: str) -> bool:
    with _changed:
        return _key(instance_path) in _restarting


@contextlib.contextmanager
def restarting(instance_path: str, polite: bool = False) -> Iterator[None]:
    """Mark the server as restarting, from before its stop until after its start, or raise a 409 if it is already.
    The stop and the start are operations of their own, so Stop and Force Kill can still call them off."""
    key = _key(instance_path)
    with _changed:
        if key in _restarting:
            raise HTTPException(status_code=409, detail=_RESTARTING)
        if polite:
            _refuse_if_busy(key)
        _restarting.add(key)
    try:
        yield
    finally:
        with _changed:
            _restarting.discard(key)


def reserved_ports(exclude: Optional[str] = None) -> Set[int]:
    """Host ports of servers that are starting now, except the one in the folder named `exclude`."""
    with _changed:
        return {port for key, op in _active.items() for port in op.ports
                if exclude is None or os.path.basename(key) != os.path.normcase(exclude)}


def ended_since(instance_path: str, moment: float) -> bool:
    """Whether an operation on this server ended after `moment` (seconds since the epoch)."""
    with _changed:
        return _ended.get(_key(instance_path), 0) >= moment


def stop_requests(instance_path: str) -> Optional[int]:
    """How many times this server was asked to stop, or None while a request to stop it is going on."""
    key = _key(instance_path)
    with _changed:
        op = _active.get(key)
        # Only a request to stop or delete the server calls off another operation
        if op and (op.cancelled or op.kind in ("stop", "kill", "delete")):
            return None
        return _stop_requests.get(key, 0)


@contextlib.contextmanager
def operation(instance_path: str, kind: str, interrupts: Iterable[str] = (), alongside: Iterable[str] = (),
              expected_stops: Optional[int] = None, polite: bool = False) -> Iterator[Operation]:
    """Claim the server for one operation, or raise a 409 if another one has it.

    Operations named in `interrupts` are called off instead. That waits for them to end, so
    don't use it on the event loop. Those in `alongside` are left to go on.

    With `expected_stops`, a 409 as for an interrupted operation if stop_requests isn't that number
    any more. A restart uses it so that it never brings back a server someone stopped meanwhile.

    A `polite` one is refused if anything at all is going on, and then leaves no trace. Schedules use it.
    """
    key = _key(instance_path)
    op = Operation(kind)
    deadline = time.monotonic() + INTERRUPT_TIMEOUT
    with _changed:
        if expected_stops is not None and _stop_requests.get(key, 0) != expected_stops:
            op.cancel()
            op.raise_if_cancelled()
        if polite:
            # A restart is given expected_stops for its own stop and start
            if key in _restarting and expected_stops is None:
                raise HTTPException(status_code=409, detail=_RESTARTING)
            _refuse_if_busy(key)
        if kind in ("stop", "kill"):
            _stop_requests[key] = _stop_requests.get(key, 0) + 1
        # Stop during a restart that's still stopping: that goes on, and the server stays stopped after it
        stopping = _active.get(key) if kind == "stop" and key in _restarting else None
        if stopping and stopping.kind == "stop":
            _restarting.discard(key)
            deadline = time.monotonic() + STOP_TIMEOUT
        else:
            stopping = None
        while others := [o for o in [_active.get(key), *_copies.get(key, [])] if o and o.kind not in alongside]:
            left = deadline - time.monotonic()
            for other in others:
                if (other.kind not in interrupts and other is not stopping) or left <= 0:
                    raise HTTPException(status_code=409, detail=_BUSY[other.kind])
            for other in others:
                if other is stopping:
                    continue
                other.cancel()
                op.interrupted.add(other.kind)
            _changed.wait(left)
        _active[key] = op
    try:
        yield op
    finally:
        with _changed:
            del _active[key]
            _ended[key] = time.time()
            _changed.notify_all()


@contextlib.contextmanager
def copying(instance_path: str, cancelled: threading.Event) -> Iterator[None]:
    """Keep the server's files from being changed while they are copied, or raise a 409 if something
    is changing them now. Several copies can go on at once.

    `cancelled` is set when the server is to be stopped or deleted. End the copy soon then."""
    key = _key(instance_path)
    op = Operation("copy", cancelled)
    with _changed:
        if other := _active.get(key):
            raise HTTPException(status_code=409, detail="This server is starting. Try again when it's running."
                                if other.kind == "start" else _BUSY[other.kind])
        _copies.setdefault(key, []).append(op)
    try:
        yield
    finally:
        with _changed:
            _copies[key].remove(op)
            if not _copies[key]:
                del _copies[key]
            _changed.notify_all()


async def _finish(task: asyncio.Future, on_cancel: Optional[Callable[[], object]] = None):
    """Await work in a thread. Python can't stop a thread, so if the request is cancelled this still
    waits for the work to end: the server has to stay claimed until then."""
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        if on_cancel:
            on_cancel()
        while not task.done():
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.wait([task])
        if not task.cancelled():
            task.exception()
        raise


async def in_thread(func, *args, **kwargs):
    """asyncio.to_thread for work that changes a claimed server."""
    return await _finish(asyncio.ensure_future(asyncio.to_thread(func, *args, **kwargs)))


async def run_start(op: Operation, func, *args):
    """Run the slow part of a start in one of the start threads."""
    queued = _start_threads.submit(func, *args)

    def call_off():
        op.cancel()
        # Only works while it's still waiting for a thread. Otherwise `run` ends the command.
        queued.cancel()
    return await _finish(asyncio.wrap_future(queued), call_off)


async def interruptible(op: Operation, work: Awaitable):
    """Await `work`, and cancel it when a newer request calls the operation off."""
    loop = asyncio.get_running_loop()
    task = asyncio.ensure_future(work)
    op._on_cancel = lambda: loop.call_soon_threadsafe(task.cancel)
    try:
        return await task
    except asyncio.CancelledError:
        # The request itself being cancelled goes on as usual
        if not asyncio.current_task().cancelling():
            op.raise_if_cancelled()
        raise
    finally:
        op._on_cancel = None


def _signal(process: subprocess.Popen, force: bool) -> None:
    """Signal the command and its children: `docker compose` runs Compose as a separate process."""
    try:
        if hasattr(os, "killpg"):
            os.killpg(process.pid, signal.SIGKILL if force else signal.SIGTERM)
        elif force:
            process.kill()
        else:
            process.terminate()
    except (ProcessLookupError, PermissionError):
        pass


def _group_alive(process: subprocess.Popen) -> bool:
    if not hasattr(os, "killpg"):
        return False
    try:
        os.killpg(process.pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _end(process: subprocess.Popen) -> None:
    """End the command and all its children, politely first."""
    _signal(process, force=False)
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.communicate(timeout=10)
        # A child can outlive the command. Give it a moment to finish too.
        deadline = time.monotonic() + 0.5
        while _group_alive(process) and time.monotonic() < deadline:
            time.sleep(0.05)
    if process.returncode is None or _group_alive(process):
        _signal(process, force=True)
        with contextlib.suppress(subprocess.TimeoutExpired, ValueError):
            process.communicate(timeout=5)


def _duration(seconds: float) -> str:
    if seconds < 120:
        return f"{seconds:g} seconds"
    return f"{seconds / 60:g} minutes"


def run(args: List[str], *, cwd: str, timeout: float, op: Operation, doing: str,
        input: Optional[str] = None) -> subprocess.CompletedProcess:
    """Run a Docker command until it ends, times out, or its operation is called off.

    `doing` completes "Docker didn't finish … in time", e.g. "starting the server".
    """
    op.raise_if_cancelled()
    try:
        process = subprocess.Popen(
            args, cwd=cwd, text=True, start_new_session=True,
            stdin=subprocess.DEVNULL if input is None else subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
    except OSError as e:
        print(f"Couldn't run {args[0]}: {e}")
        raise HTTPException(status_code=500, detail="Couldn't run Docker. Check that it's installed and running.") from e

    deadline = time.monotonic() + timeout
    while True:
        try:
            # A repeated call carries on where the last one left off
            stdout, stderr = process.communicate(input=input, timeout=0.2)
            return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)
        except subprocess.TimeoutExpired:
            input = None
        if op.cancelled:
            _end(process)
            op.raise_if_cancelled()
        if time.monotonic() >= deadline:
            _end(process)
            raise HTTPException(
                status_code=504,
                detail=f"Docker didn't finish {doing} within {_duration(timeout)}, so Isopod gave up on it. "
                       "Check that Docker is running and has free disk space, then try again.",
            )
