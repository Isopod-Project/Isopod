"""Exports leave nothing behind and pause the server's saving, like backups (#322)."""
import asyncio
import io
import os
import socket
import subprocess
import tempfile
import threading
import time
import unittest
import zipfile
from types import SimpleNamespace
from unittest import mock

import uvicorn
from fastapi import HTTPException

from backend import backups, exports, main


class ExportCase(unittest.TestCase):
    def setUp(self):
        self.servers = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.object(main, "SERVERS_DIR", self.servers))
        self.enterContext(mock.patch.object(backups, "_backup_root", lambda: None))
        self.commands = []
        # What the server does with a command: True, False (it isn't running) or None (no answer)
        self.answers = {}
        self.enterContext(mock.patch.object(backups, "_rcon", self.command))
        self.enterContext(mock.patch.object(backups.bedrock, "hold_saving", lambda path: self.command(path, "save hold")))
        self.enterContext(mock.patch.object(backups.bedrock, "resume_saving", lambda path: self.command(path, "save resume")))
        self.path = os.path.join(self.servers, "one")
        self.marker = os.path.join(self.path, backups.SAVING_MARKER)
        self.write("docker-compose.yml", "services: {mc: {image: itzg/minecraft-server}}")
        for world in ("world", "survival"):
            self.write(f"data/{world}/level.dat", "level")
        self.write("data/survival/session.lock", "lock")
        self.write("data/survival_nether/region.mca", "nether")
        self.write("data/world_nether/region.mca", "nether")
        self.write("data/mods/a.jar", "mod")
        self.write("data/server.properties", "motd=Hi\n")
        self.write("backups/backup-20260101-000000.zip", "old")

    def write(self, name, text):
        path = os.path.join(self.path, *name.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def command(self, path, command, expect=""):
        self.commands.append(command)
        return self.answers.get(command, False)

    def names(self, **parts):
        with exports.create(self.path, exports.Parts(**parts), threading.Event()) as file, zipfile.ZipFile(file) as zipf:
            self.assertIsNone(zipf.testzip())
            return set(zipf.namelist())


class ContentTests(ExportCase):
    WORLDS = {"data/world/level.dat", "data/survival/level.dat", "data/survival_nether/region.mca", "data/world_nether/region.mca"}

    def test_worlds_with_any_name_belong_to_the_world_option(self):
        nothing = dict(world=False, mods=False, configs=False, plugins=False, logs=False)
        self.assertEqual(self.names(**{**nothing, "world": True}), self.WORLDS)
        self.assertEqual(self.names(**{**nothing, "configs": True}), {"docker-compose.yml", "data/server.properties"})
        self.assertEqual(self.names(**{**nothing, "mods": True}), {"data/mods/a.jar"})
        self.assertEqual(self.names(), self.WORLDS | {"docker-compose.yml", "data/server.properties", "data/mods/a.jar"})


class SavingTests(ExportCase):
    def copies(self):
        yield "export", lambda: exports.create(self.path, exports.Parts(), threading.Event()).close()
        yield "duplicate", lambda: main.duplicate_instance("one", main.DuplicateInstanceRequest(name=f"Copy {len(os.listdir(self.servers))}"))

    def test_a_running_server_pauses_and_resumes(self):
        java = {"save-off": True, "save-all flush": True, "save-on": True}
        bedrock = {"save hold": True, "save resume": True}
        for answers, expected in ((java, ["save-off", "save-all flush", "save-on"]),
                                  (bedrock, ["save-off", "save hold", "save-on", "save resume"])):
            self.answers = answers
            for name, copy in self.copies():
                with self.subTest(name, expected=expected):
                    self.commands.clear()
                    copy()
                    self.assertEqual(self.commands, expected)
                    self.assertFalse(os.path.exists(self.marker))

    def test_saving_resumes_after_a_failure(self):
        self.answers = {"save-off": True, "save-all flush": True, "save-on": True}
        with mock.patch.object(exports.safe_files, "zip_file", side_effect=OSError(28, "No space left on device")), \
                mock.patch.object(exports.safe_files, "copy_tree", side_effect=OSError(28, "No space left on device")):
            for name, copy in self.copies():
                with self.subTest(name):
                    self.commands.clear()
                    with self.assertRaises((OSError, HTTPException)):
                        copy()
                    self.assertEqual(self.commands[-1], "save-on")

    def test_saving_resumes_when_pausing_got_no_answer(self):
        self.answers = {"save-off": None, "save-on": True}
        self.names()
        self.assertEqual(self.commands, ["save-off", "save-on"])

    def test_a_stopped_server_is_left_alone(self):
        self.names()
        self.assertEqual(self.commands, ["save-off", "save hold"])
        self.assertFalse(os.path.exists(self.marker))

    def run_schedule(self, idle=False):
        backups.run_due_backups(self.servers, main.get_instance_meta, main.try_save_instance_meta, lambda _: idle, lambda _: False)

    def test_a_missed_resume_is_made_up_for(self):
        self.answers = {"save-off": True, "save-all flush": True}
        self.assertNotIn(backups.SAVING_MARKER, self.names())
        self.assertTrue(os.path.exists(self.marker))
        self.run_schedule()
        self.assertTrue(os.path.exists(self.marker))
        self.answers["save-on"] = True
        self.run_schedule()
        self.assertFalse(os.path.exists(self.marker))
        self.commands.clear()
        self.run_schedule()
        self.assertEqual(self.commands, [])

    def test_a_server_stopped_meanwhile_needs_no_resume(self):
        open(self.marker, "w").close()
        self.run_schedule(idle=True)
        self.assertFalse(os.path.exists(self.marker))


class NoAnswerTests(unittest.TestCase):
    def test_no_answer_in_time_is_told_apart_from_not_running(self):
        with mock.patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("docker", 10)):
            self.assertIsNone(backups._rcon("/servers/one", "save-off"))
            self.assertIsNone(backups.bedrock.hold_saving("/servers/one"))
        with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=1, stdout="", stderr="not running")):
            self.assertIs(backups._rcon("/servers/one", "save-off"), False)
            self.assertIs(backups.bedrock.hold_saving("/servers/one"), False)


class RequestTests(ExportCase):
    def setUp(self):
        super().setUp()
        self.request = SimpleNamespace(receive=self.receive)
        self.files = []
        real = exports.create

        def create(*args):
            self.files.append(real(*args))
            return self.files[-1]
        self.enterContext(mock.patch.object(exports, "create", create))
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.object(tempfile, "tempdir", self.temp))

    async def receive(self):
        await asyncio.sleep(60)

    async def send(self, response, fail_after=None):
        sent = []

        async def send(message):
            if fail_after is not None and len(sent) > fail_after:
                raise OSError("the browser went away")
            sent.append(message)

        async def receive():
            await asyncio.sleep(10)
        await response({"type": "http", "asgi": {"spec_version": "2.4"}}, receive, send)
        headers = dict(sent[0]["headers"])
        return headers, b"".join(m.get("body", b"") for m in sent)

    def assert_nothing_left(self):
        self.assertTrue(all(f.closed for f in self.files))
        self.assertEqual(os.listdir(self.temp), [])

    def start(self):
        return main.start_export("one", self.request, exports.Parts())

    def test_a_finished_download_leaves_nothing_and_works_once(self):
        async def flow():
            token = (await self.start())["download"].rsplit("/", 1)[1]
            headers, body = await self.send(await main.download_export("one", token))
            self.assertEqual(int(headers[b"content-length"]), len(body))
            self.assertIn(b"one.zip", headers[b"content-disposition"])
            self.assertIn("data/survival/level.dat", zipfile.ZipFile(io.BytesIO(body)).namelist())
            with self.assertRaises(HTTPException) as again:
                await main.download_export("one", token)
            self.assertEqual(again.exception.status_code, 404)
        asyncio.run(flow())
        self.assert_nothing_left()

    def test_two_at_once_are_both_valid(self):
        async def flow():
            first, second = await asyncio.gather(self.start(), self.start())
            for ready in (first, second):
                _, body = await self.send(await main.download_export("one", ready["download"].rsplit("/", 1)[1]))
                self.assertIsNone(zipfile.ZipFile(io.BytesIO(body)).testzip())
        asyncio.run(flow())
        self.assertEqual(len(self.files), 2)
        self.assert_nothing_left()

    def test_a_download_cancelled_halfway_leaves_nothing(self):
        async def flow():
            with self.assertRaises(Exception):
                await self.send(await main.export_instance("one", self.request, exports.Parts()), fail_after=0)
        asyncio.run(flow())
        self.assert_nothing_left()

    def test_an_export_nobody_downloads_expires(self):
        async def flow():
            token = (await self.start())["download"].rsplit("/", 1)[1]
            await asyncio.sleep(0.2)
            with self.assertRaises(HTTPException):
                await main.download_export("one", token)
        with mock.patch.object(exports, "DOWNLOAD_WAIT", 0.05):
            asyncio.run(flow())
        self.assert_nothing_left()

    def test_a_token_only_works_for_its_server(self):
        async def flow():
            token = (await self.start())["download"].rsplit("/", 1)[1]
            with self.assertRaises(HTTPException):
                await main.download_export("two", token)
            (await main.download_export("one", token))._file.close()
        asyncio.run(flow())

    def test_leaving_calls_the_export_off(self):
        """Over a real connection: the app's middlewares sit between the export and the browser."""
        self.answers = {"save-off": True, "save-all flush": True, "save-on": True}
        started, cancelled_file = threading.Event(), []
        real = exports.safe_files.zip_file

        def endless(zipf, root, path, arcname):
            started.set()
            with zipf.open("big.bin", "w") as out:
                for _ in range(1000):
                    out.write(os.urandom(100_000))
                    time.sleep(0.01)
            cancelled_file.append("finished")
            return real(zipf, root, path, arcname)

        server = uvicorn.Server(uvicorn.Config(main.app, port=0, log_level="error", lifespan="off"))
        with mock.patch.object(exports.safe_files, "zip_file", endless), \
                mock.patch.object(main.auth.AuthMiddleware, "__call__", lambda self, *args: self.app(*args)):
            thread = threading.Thread(target=server.run)
            thread.start()
            try:
                while not server.started:
                    time.sleep(0.01)
                port = server.servers[0].sockets[0].getsockname()[1]
                with socket.create_connection(("127.0.0.1", port)) as browser:
                    browser.sendall(b"POST /api/instances/one/export HTTP/1.1\r\nHost: localhost\r\nContent-Length: 0\r\n\r\n")
                    self.assertTrue(started.wait(10))
                deadline = time.monotonic() + 5
                while self.commands[-1] != "save-on" and time.monotonic() < deadline:
                    time.sleep(0.02)
            finally:
                server.should_exit = True
                thread.join(10)
        self.assertEqual(self.commands[-1], "save-on")
        self.assertEqual(cancelled_file, [])
        self.assertEqual(main.prepared_exports._waiting, {})
        self.assert_nothing_left()

    def test_a_failure_says_why(self):
        with mock.patch.object(exports.safe_files, "zip_file", side_effect=OSError(28, "No space left on device", "/tmp/x")), \
                self.assertRaises(HTTPException) as error:
            asyncio.run(self.start())
        self.assertEqual(error.exception.detail, "Couldn't export the server: No space left on device")
        self.assert_nothing_left()


if __name__ == "__main__":
    unittest.main()
