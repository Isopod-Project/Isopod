"""A server's live console output, sent to the dashboard as server-sent events (#210).

The stream starts with what the container has printed since it last started (setup, mod
downloads, world loading), up to TAIL_LINES, and then follows new output. When the container restarts or is
recreated, the stream sends `reset` and starts over with the new run.

Events:
- `reset`: a new run begins; the data is the run's id. The dashboard clears its console.
- `status`: `running` or `stopped`.
- unnamed (`message`): console output, one or more lines.
"""
import asyncio
import codecs
import threading
import time
from datetime import datetime, timezone
from typing import AsyncGenerator, Awaitable, Callable, Optional

import anyio

# How often to look for a container that isn't running yet
POLL_SECONDS = 1.0
# A comment line every so often keeps proxies from closing a quiet stream
HEARTBEAT_SECONDS = 15.0
# How often to check that the login that opened the console still counts
ACCESS_CHECK_SECONDS = 2.0
# The dashboard's console doesn't keep more lines than this (CONSOLE_MAX_LINES in lib/console.ts)
TAIL_LINES = 10_000


def started_at(container) -> float:
    """When the container last started, as a Unix time. 0 if Docker doesn't say."""
    value = ((container.attrs or {}).get("State") or {}).get("StartedAt") or ""
    try:
        # Docker gives nanoseconds ("2026-12-07T10:00:00.123456789Z"); datetime takes microseconds
        whole, _, fraction = value.rstrip("Z").partition(".")
        stamp = datetime.strptime(whole, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
        return stamp + float(f"0.{fraction[:6]}") if fraction else stamp
    except ValueError:
        return 0.0


def run_id(container) -> str:
    """Identifies one run of one container: a restart or a recreate gives a new id."""
    return f"{container.id}:{((container.attrs or {}).get('State') or {}).get('StartedAt', '')}"


def event(data: str, name: Optional[str] = None) -> str:
    out = f"event: {name}\n" if name else ""
    for line in data.split("\n"):
        out += f"data: {line}\n"
    return out + "\n"


async def _pump(container, follow: bool):
    """Yield decoded text from the container's log since it started, ending when the log does."""
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    holder = {}
    since = int(started_at(container))  # whole seconds; Docker rounds down anyway

    def read():
        # A container with a terminal (Bedrock) comes in one byte at a time, so pass on whole lines
        unfinished = bytearray()
        try:
            stream = container.logs(stream=True, follow=follow, since=since if since > 0 else None, tail=TAIL_LINES)
            holder["stream"] = stream
            for chunk in stream:
                unfinished += chunk
                if b"\n" in chunk:
                    end = unfinished.rindex(b"\n") + 1
                    loop.call_soon_threadsafe(queue.put_nowait, bytes(unfinished[:end]))
                    del unfinished[:end]
        except Exception:
            pass
        finally:
            if unfinished:
                loop.call_soon_threadsafe(queue.put_nowait, bytes(unfinished))
            loop.call_soon_threadsafe(queue.put_nowait, None)

    threading.Thread(target=read, daemon=True, name="console-stream").start()
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    pending = ""
    try:
        while True:
            try:
                chunk = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SECONDS)
            except asyncio.TimeoutError:
                yield None  # nothing new; lets the caller send a heartbeat
                continue
            if chunk is None:
                break
            # Collect whatever else already arrived, so a burst goes out as one event
            chunks = [chunk]
            while not queue.empty():
                nxt = queue.get_nowait()
                if nxt is None:
                    queue.put_nowait(None)
                    break
                chunks.append(nxt)
            text = pending + decoder.decode(b"".join(chunks))
            complete, sep, pending = text.rpartition("\n")
            if sep:
                yield complete
        tail = pending + decoder.decode(b"", final=True)
        if tail:
            yield tail
    finally:
        stream = holder.get("stream")
        if stream is not None:
            try:
                # Unblocks the reader thread when the dashboard goes away mid-follow
                stream.close()
            except Exception:
                pass


async def while_allowed(events: AsyncGenerator[str, None], allowed: Callable[[], Awaitable[bool]]) -> AsyncGenerator[str, None]:
    """Pass events on until allowed() says no, also when none come. For a login that ends while the console is open (#327)."""
    checked = time.monotonic()
    upcoming = asyncio.ensure_future(anext(events, None))
    try:
        while True:
            await asyncio.wait({upcoming}, timeout=ACCESS_CHECK_SECONDS)
            if time.monotonic() - checked >= ACCESS_CHECK_SECONDS:
                checked = time.monotonic()
                if not await allowed():
                    return
            if upcoming.done():
                item = upcoming.result()
                if item is None:
                    return
                yield item
                upcoming = asyncio.ensure_future(anext(events, None))
    finally:
        # Shielded: when the viewer leaves, Starlette cancels every await in here too
        with anyio.CancelScope(shield=True):
            upcoming.cancel()
            await asyncio.gather(upcoming, return_exceptions=True)
            await events.aclose()


async def stream(find_container: Callable[[], object], is_disconnected: Callable[[], Awaitable[bool]]):
    """Server-sent events for one server's console, until the dashboard disconnects."""
    yield "retry: 2000\n\n"
    shown_run = None
    status = None
    quiet = 0.0
    while not await is_disconnected():
        container = await asyncio.to_thread(find_container)
        running = bool(container) and container.status == "running"
        run = run_id(container) if container else None

        if run and run != shown_run:
            shown_run = run
            yield event(run, "reset")
            # The dashboard starts each run over, status included
            status = None
            if running:
                status = "running"
                yield event("running", "status")
            async for text in _pump(container, follow=running):
                if text is None:
                    yield ": ping\n\n"
                elif text:
                    yield event(text)
            quiet = 0.0
            if running:
                # The follow ended, so the container has stopped (or Docker dropped the stream)
                container = await asyncio.to_thread(find_container)
                if container and container.status == "running" and run_id(container) == shown_run:
                    # Same run still going: Docker dropped the stream. Start this run over.
                    shown_run = None
                    await asyncio.sleep(POLL_SECONDS)
                    continue
            if status != "stopped" and not (container and container.status == "running"):
                status = "stopped"
                yield event("stopped", "status")
            continue

        if not running and status != "stopped":
            status = "stopped"
            yield event("stopped", "status")
        await asyncio.sleep(POLL_SECONDS)
        quiet += POLL_SECONDS
        if quiet >= HEARTBEAT_SECONDS:
            quiet = 0.0
            yield ": ping\n\n"
