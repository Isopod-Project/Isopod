"""Docker log replay and follow events for the dashboard console.

Run from the repo root: python -m unittest discover backend/tests
"""
import asyncio
import threading
import unittest
from unittest import mock

import anyio

from backend import console_stream


START = "2026-12-07T10:00:00.123456789Z"
NEXT = "2026-12-07T10:01:00Z"
# Midnight UTC on 1970-01-02 has a known Unix timestamp.
SECOND_DAY = "1970-01-02T00:00:00"


class FakeLog:
    def __init__(self, chunks, hold_open):
        self.chunks = chunks
        self.hold_open = hold_open
        self.closed = threading.Event()

    def __iter__(self):
        yield from self.chunks
        if self.hold_open:
            self.closed.wait(3)

    def close(self):
        self.closed.set()


class FakeContainer:
    def __init__(self, status="running", start=START, chunks=(), hold_open=False):
        self.id = "server"
        self.status = status
        self.attrs = {"State": {"StartedAt": start}}
        self.chunks = chunks
        self.hold_open = hold_open
        self.calls = []
        self.streams = []

    def logs(self, stream, follow, since, tail):
        assert tail == console_stream.TAIL_LINES
        self.calls.append((stream, follow, since))
        result = FakeLog(self.chunks, self.hold_open and follow)
        self.streams.append(result)
        return result


def parse_event(frame):
    if frame.startswith(":"):
        return None
    name = "message"
    data = []
    for line in frame.removesuffix("\n\n").split("\n"):
        if line.startswith("event: "):
            name = line[7:]
        elif line.startswith("data: "):
            data.append(line[6:])
        else:
            raise AssertionError(f"Unexpected SSE field {line!r}")
    return name, "\n".join(data)


class FormatTests(unittest.TestCase):
    def test_started_at(self):
        container = FakeContainer()
        for attrs, expected in [
            ({"State": {"StartedAt": SECOND_DAY + ".123456789Z"}}, 86400.123456),
            ({"State": {"StartedAt": SECOND_DAY + "Z"}}, 86400.0),
            ({}, 0.0),
            ({"State": {"StartedAt": "garbage"}}, 0.0),
        ]:
            with self.subTest(attrs=attrs):
                container.attrs = attrs
                self.assertAlmostEqual(console_stream.started_at(container), expected, delta=0.000001)

    def test_event(self):
        self.assertEqual(console_stream.event("hello"), "data: hello\n\n")
        self.assertEqual(console_stream.event("running", "status"), "event: status\ndata: running\n\n")
        self.assertEqual(console_stream.event("a\n\nb"), "data: a\ndata: \ndata: b\n\n")


class StreamTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        settings = mock.patch.multiple(console_stream, POLL_SECONDS=0.002, HEARTBEAT_SECONDS=0.02)
        settings.start()
        self.addCleanup(settings.stop)

    async def collect(self, *polls):
        find = mock.Mock(side_effect=polls)

        async def disconnected():
            return find.call_count >= len(polls)

        async def read():
            frames = console_stream.stream(find, disconnected)
            try:
                self.assertEqual(await anext(frames), "retry: 2000\n\n")
                events = []
                async for frame in frames:
                    parsed = parse_event(frame)
                    if parsed is None:
                        continue
                    name, data = parsed
                    # Docker can deliver several complete output lines in a single SSE.
                    if name == "message":
                        events.extend((name, line) for line in data.split("\n"))
                    else:
                        events.append(parsed)
                return events
            finally:
                await frames.aclose()

        return await asyncio.wait_for(read(), 2)

    async def test_running_then_exited(self):
        running = FakeContainer(chunks=[b"first\n", b"second\n"])
        exited = FakeContainer(status="exited")
        self.assertEqual(await self.collect(running, exited, exited), [
            ("reset", "server:" + START), ("status", "running"),
            ("message", "first"), ("message", "second"), ("status", "stopped"),
        ])
        self.assertEqual(running.calls, [(True, True, int(console_stream.started_at(running)))])
        self.assertEqual(exited.calls, [])

    async def test_output_that_arrives_byte_by_byte_goes_out_as_whole_lines(self):
        text = "héllo\r\nworld\r\nlast".encode()
        container = FakeContainer(status="exited", chunks=[bytes([b]) for b in text])
        with mock.patch.object(asyncio.Queue, "put_nowait", autospec=True, side_effect=asyncio.Queue.put_nowait) as put:
            events = await self.collect(container, container, container)
        self.assertEqual([data for name, data in events if name == "message"], ["héllo\r", "world\r", "last"])
        self.assertLessEqual(put.call_count, 5)

    async def test_stopped_run_is_replayed_once(self):
        exited = FakeContainer(status="exited", chunks=[b"previous run\n"])
        self.assertEqual(await self.collect(exited, exited, exited), [
            ("reset", "server:" + START), ("message", "previous run"), ("status", "stopped"),
        ])
        self.assertEqual(exited.calls, [(True, False, int(console_stream.started_at(exited)))])

    async def test_absent_container_reports_stopped_once(self):
        self.assertEqual(await self.collect(None, None, None), [("status", "stopped")])

    async def test_restart_while_following(self):
        first = FakeContainer(chunks=[b"old\n"])
        second = FakeContainer(start=NEXT, chunks=[b"new\n"])
        self.assertEqual(await self.collect(first, second, second, None), [
            ("reset", "server:" + START), ("status", "running"), ("message", "old"),
            ("reset", "server:" + NEXT), ("status", "running"), ("message", "new"),
            ("status", "stopped"),
        ])

    async def test_dropped_follow_replays_same_run(self):
        running = FakeContainer(chunks=[b"ready\n"])
        events = await self.collect(running, running, running, None)
        self.assertEqual([pair for pair in events if pair[0] != "status"], [
            ("reset", "server:" + START), ("message", "ready"),
            ("reset", "server:" + START), ("message", "ready"),
        ])
        self.assertEqual(events[-1], ("status", "stopped"))
        self.assertEqual(len(running.calls), 2)

    async def test_split_lines_utf8_and_unterminated_tail(self):
        # Wait for the consumer between halves so the reader cannot batch them together.
        resume = threading.Event()
        self.addCleanup(resume.set)

        def chunks():
            yield b"line one\nli"
            if resume.wait(2):
                yield b"ne two\n\xc3"
                if finish.wait(2):
                    yield b"\xa9\nlast"

        finish = threading.Event()
        self.addCleanup(finish.set)
        container = FakeContainer(status="exited", chunks=chunks())
        frames = console_stream.stream(lambda: container, mock.AsyncMock(return_value=False))
        self.addAsyncCleanup(frames.aclose)

        async def next_data():
            async for frame in frames:
                parsed = parse_event(frame)
                if parsed is not None:
                    return parsed

        self.assertEqual(await asyncio.wait_for(anext(frames), 1), "retry: 2000\n\n")
        for expected, gate in [
            (("reset", "server:" + START), None), (("message", "line one"), resume),
            (("message", "line two"), finish), (("message", "é"), None),
            (("message", "last"), None), (("status", "stopped"), None),
        ]:
            self.assertEqual(await asyncio.wait_for(next_data(), 1), expected)
            if gate is not None:
                gate.set()

    async def test_close_during_follow_closes_docker_log(self):
        container = FakeContainer(chunks=[b"ready\n"], hold_open=True)
        frames = console_stream.stream(lambda: container, mock.AsyncMock(return_value=False))
        self.addAsyncCleanup(frames.aclose)

        async def until_ready():
            async for frame in frames:
                if frame == "data: ready\n\n":
                    return

        await asyncio.wait_for(until_ready(), 2)
        log = container.streams[0]
        self.addCleanup(log.close)
        self.assertFalse(log.closed.is_set())
        await asyncio.wait_for(frames.aclose(), 1)
        self.assertTrue(await asyncio.to_thread(log.closed.wait, 1))


class WhileAllowedTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_quiet_console_ends_soon_after_its_login(self):
        closed = []
        allowed = [True]

        async def events():
            try:
                yield "one"
                await asyncio.Event().wait()
            finally:
                closed.append(True)

        with mock.patch.object(console_stream, "ACCESS_CHECK_SECONDS", 0.02):
            stream = console_stream.while_allowed(events(), mock.AsyncMock(side_effect=lambda: allowed[0]))
            self.assertEqual(await anext(stream), "one")
            asyncio.get_running_loop().call_later(0.1, allowed.__setitem__, 0, False)
            self.assertIsNone(await asyncio.wait_for(anext(stream, None), 5))
        self.assertEqual(closed, [True])

    async def test_a_busy_console_ends_too(self):
        async def events():
            while True:
                await asyncio.sleep(0)
                yield "line"

        with mock.patch.object(console_stream, "ACCESS_CHECK_SECONDS", 0.02):
            async with asyncio.timeout(5):
                self.assertTrue([e async for e in console_stream.while_allowed(events(), mock.AsyncMock(return_value=False))])

    async def test_closes_the_source_when_its_request_is_cancelled(self):
        closed = []

        async def events(scope):
            try:
                yield "one"
                scope.cancel()
                yield "two"
                await asyncio.Event().wait()
            finally:
                await asyncio.sleep(0)
                closed.append(True)

        with anyio.CancelScope() as scope:
            async for _ in console_stream.while_allowed(events(scope), mock.AsyncMock(return_value=True)):
                pass
        self.assertEqual(closed, [True])

    async def test_passes_everything_on_and_closes_the_source_when_the_viewer_leaves(self):
        closed = []

        async def events():
            try:
                for i in range(5):
                    yield str(i)
            finally:
                closed.append(True)

        self.assertEqual([e async for e in console_stream.while_allowed(events(), mock.AsyncMock(return_value=True))], list("01234"))
        stream = console_stream.while_allowed(events(), mock.AsyncMock(return_value=True))
        await anext(stream)
        await stream.aclose()
        self.assertEqual(closed, [True, True])


if __name__ == "__main__":
    unittest.main()
