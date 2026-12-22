"""Runs the Docker commands that change a server, one at a time per server.

Starting a server can take many minutes when its image has to be downloaded, so it runs off
the event loop with everything else still answering (#317). That makes it possible for a
second request to arrive in the middle, so each server has at most one operation going:

- a second start, or a rename during a start, is refused with a clear message
- Stop, Force Kill and Delete interrupt a start, so a slow download can be called off
- Force Kill also interrupts a stop that hangs
"""
import asyncio
import contextlib
import os
import signal
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, Iterable, Iterator, List, Optional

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
    "rollback": "A mod is being rolled back on this server. Try again when it's done.",
}

# Starts get their own threads: downloads that take an hour mustn't use up the ones other work needs
_start_threads = ThreadPoolExecutor(max_workers=32, thread_name_prefix="server-start")


class Operation:
    def __init__(self, kind: str):
        self.kind = kind
        # What the dashboard shows meanwhile, when there's more to say than the kind
        self.detail: Optional[str] = None
        # Whether this operation called off another one to run
        self.interrupted_another = False
        self._cancelled = threading.Event()

    def cancel(self) -> None:
        self._cancelled.set()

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
_changed = threading.Condition()


def _key(instance_path: str) -> str:
    return os.path.normcase(os.path.abspath(instance_path))


def current(instance_path: str) -> Optional[Operation]:
    with _changed:
        return _active.get(_key(instance_path))


@contextlib.contextmanager
def operation(instance_path: str, kind: str, interrupts: Iterable[str] = ()) -> Iterator[Operation]:
    """Claim the server for one operation, or raise a 409 if another one has it.

    Operations named in `interrupts` are called off instead. That waits for them to end, so
    don't use it on the event loop.
    """
    key = _key(instance_path)
    op = Operation(kind)
    deadline = time.monotonic() + INTERRUPT_TIMEOUT
    with _changed:
        while (other := _active.get(key)) is not None:
            left = deadline - time.monotonic()
            if other.kind not in interrupts or left <= 0:
                raise HTTPException(status_code=409, detail=_BUSY[other.kind])
            other.cancel()
            op.interrupted_another = True
            _changed.wait(left)
        _active[key] = op
    try:
        yield op
    finally:
        with _changed:
            del _active[key]
            _changed.notify_all()


async def run_start(op: Operation, func, *args):
    """Run the slow part of a start in a thread, and call it off if the request itself is cancelled."""
    task = asyncio.get_running_loop().run_in_executor(_start_threads, func, *args)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        op.cancel()
        # The server stays claimed until the command has really ended
        await asyncio.wait([task])
        raise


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


def _end(process: subprocess.Popen) -> None:
    for force, wait in ((False, 10), (True, 5)):
        _signal(process, force)
        try:
            process.communicate(timeout=wait)
            return
        except subprocess.TimeoutExpired:
            continue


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
