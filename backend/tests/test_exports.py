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

from backend import backups, disk_space, exports, main, server_operations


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
        self.idle = self.enterContext(mock.patch.object(main, "is_instance_idle", return_value=True))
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

    def create(self, cancelled=None, **parts):
        return exports.create(self.path, exports.Parts(**parts), cancelled or threading.Event(), main.is_instance_idle)

    def names(self, **parts):
        with self.create(**parts) as file, zipfile.ZipFile(file) as zipf:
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

    @unittest.skipUnless(os.name == "posix", "needs links")
    def test_links_never_bring_the_rcon_password_along(self):
        self.write("data/server.properties", "rcon.password=sentinel\n")
        self.write("data/.rcon-cli.env", "password=sentinel\n")
        for i, secret in enumerate(("server.properties", ".rcon-cli.env")):
            os.symlink(f"../{secret}", os.path.join(self.path, "data", "world", f"soft{i}"))
            os.link(os.path.join(self.path, "data", secret), os.path.join(self.path, "data", f"hard{i}"))
        os.symlink("mods/a.jar", os.path.join(self.path, "data", "harmless"))
        with self.create() as file, zipfile.ZipFile(file) as zipf:
            self.assertIn("data/harmless", zipf.namelist())
            for name in zipf.namelist():
                self.assertNotIn(b"sentinel", zipf.read(name), name)


    @unittest.skipUnless(os.name == "posix", "needs links")
    def test_a_file_swapped_for_a_link_just_before_it_is_opened(self):
        self.write("data/server.properties", "rcon.password=sentinel\n")
        jar, real = os.path.join(self.path, "data", "mods", "a.jar"), exports.safe_files.open_inside

        def swap_then_open(root, path):
            if path == jar:
                os.remove(jar)
                os.symlink("../server.properties", jar)
            return real(root, path)
        with mock.patch.object(exports.safe_files, "open_inside", swap_then_open):
            self.assertNotIn("data/mods/a.jar", self.names())
        self.assertTrue(os.path.islink(jar))


class SavingTests(ExportCase):
    def copies(self):
        yield "export", lambda: self.create().close()
        yield "duplicate", lambda: main.duplicate_instance("one", main.DuplicateInstanceRequest(name=f"Copy {len(os.listdir(self.servers))}"))

    def test_a_running_server_pauses_and_resumes(self):
        self.idle.return_value = False
        self.enterContext(mock.patch.object(backups.bedrock, "saving_finished", return_value=True))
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
                    with self.assertRaises((OSError, HTTPException, disk_space.NotEnoughSpace)):
                        copy()
                    self.assertEqual(self.commands[-1], "save-on")

    def test_saving_resumes_when_pausing_got_no_answer(self):
        self.answers = {"save-off": None, "save-on": True}
        self.idle.return_value = False
        with self.assertRaises(backups.NotSavedError):
            self.create()
        self.assertEqual(self.commands, ["save-off", "save-on"])

    def test_a_stopped_server_is_left_alone(self):
        self.names()
        self.assertEqual(self.commands, ["save-off", "save hold"])
        self.assertFalse(os.path.exists(self.marker))

    def run_schedule(self, idle=False, stopped=False):
        backups.run_due_backups(self.servers, main.get_instance_meta, main.try_save_instance_meta, lambda _: idle, lambda _: stopped, lambda _: False)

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

    def test_a_later_copy_does_not_forget_a_missed_resume(self):
        self.answers = {"save-off": True, "save-all flush": True}
        self.names()
        self.answers = {}
        self.names()
        self.assertTrue(os.path.exists(self.marker))
        self.answers = {"save-on": True}
        self.run_schedule()
        self.assertFalse(os.path.exists(self.marker))

    def test_a_running_server_that_does_not_confirm_is_not_copied(self):
        self.idle.return_value = False
        for answers in ({}, {"save-off": True, "save-on": True}, {"save hold": True, "save resume": True}):
            self.answers = answers
            for name, copy in self.copies():
                with self.subTest(name, answers=answers), \
                        mock.patch.object(backups.bedrock, "saving_finished", return_value=False), \
                        self.assertRaises((backups.NotSavedError, HTTPException)) as error:
                    copy()
                self.assertIn("didn't confirm", str(getattr(error.exception, "detail", error.exception)))
                self.assertFalse(os.path.exists(self.marker))
        self.assertEqual([i.id for i in main.list_instances()], ["one"])
        # Nothing to wait for without the world
        self.assertIn("data/mods/a.jar", self.names(world=False))

    def test_a_copy_cancelled_while_waiting_leaves_the_server_alone(self):
        cancelled, ended = threading.Event(), []

        def wait():
            with self.assertRaises(exports.ExportCancelled):
                self.create(cancelled)
            ended.append(True)
        with backups.archive_lock(self.path):
            thread = threading.Thread(target=wait)
            thread.start()
            cancelled.set()
            thread.join(5)
            self.assertEqual(ended, [True])
        self.assertEqual(self.commands, [])

    def test_a_server_stopped_meanwhile_needs_no_resume(self):
        open(self.marker, "w").close()
        self.run_schedule(idle=True, stopped=True)
        self.assertFalse(os.path.exists(self.marker))

    def test_a_sleeping_server_resumes_when_it_wakes_up(self):
        open(self.marker, "w").close()
        self.run_schedule(idle=True)
        self.assertEqual(self.commands, [])
        self.assertTrue(os.path.exists(self.marker))
        self.answers = {"save-on": True}
        self.run_schedule()
        self.assertFalse(os.path.exists(self.marker))


class LifecycleTests(ExportCase):
    """What else may happen to a server while it's copied."""

    def setUp(self):
        super().setUp()
        self.copying, self.go_on = threading.Event(), threading.Event()
        self.addCleanup(self.go_on.set)
        for name in ("_zip", "_open_entry"):
            self.enterContext(mock.patch.object(exports.safe_files, name, self.slow(getattr(exports.safe_files, name))))

    def slow(self, real):
        def wrapper(*args):
            self.copying.set()
            # Lets a copy that was called off go on to its next check
            for _ in range(500):
                if self.go_on.wait(0.01) or any(op.cancelled for ops in server_operations._copies.values() for op in ops):
                    break
            return real(*args)
        return wrapper

    def in_background(self, copy):
        results = []

        def run():
            try:
                results.append(copy())
            except Exception as e:
                results.append(e)
        thread = threading.Thread(target=run)
        thread.start()
        self.assertTrue(self.copying.wait(5))

        def result():
            thread.join(10)
            return results[0]
        return result

    def export(self):
        async def receive():
            await asyncio.sleep(60)
        return asyncio.run(main.prepare_export(SimpleNamespace(receive=receive), self.path, exports.Parts()))

    def duplicate(self):
        return main.duplicate_instance("one", main.DuplicateInstanceRequest(name="Copy"))

    def test_changes_wait_for_the_copy(self):
        result = self.in_background(self.export)
        for kind in ("start", "rename", "restore", "rollback"):
            with self.subTest(kind), self.assertRaises(HTTPException) as error:
                with server_operations.operation(self.path, kind):
                    pass
            self.assertIn("exported or duplicated", error.exception.detail)
        with server_operations.operation(self.path, "kill", interrupts=("start", "stop"), alongside=("copy",)):
            pass
        self.go_on.set()
        with result() as file, zipfile.ZipFile(file) as zipf:
            self.assertIn("data/world/level.dat", zipf.namelist())
        with server_operations.operation(self.path, "start"):
            pass

    def test_stop_and_delete_call_the_copy_off(self):
        for copy in (self.export, self.duplicate):
            with self.subTest(copy.__name__):
                self.copying.clear()
                result = self.in_background(copy)
                with server_operations.operation(self.path, "stop", interrupts=("start", "copy")):
                    self.assertEqual(server_operations._copies, {})
                error = result()
                self.assertIsInstance(error, HTTPException)
                self.assertEqual(error.status_code, 409)
                self.assertIn("stopped or deleted", error.detail)
        self.assertEqual([i.id for i in main.list_instances()], ["one"])

    def test_a_duplicate_is_no_server_until_it_is_complete(self):
        self.write("docker-compose.yml", 'services: {mc: {image: itzg/minecraft-server, ports: ["25565:25565"]}}')
        real, seen = main._set_up_copy, []

        def look(path, *args):
            self.assertTrue(os.path.exists(os.path.join(path, "docker-compose.yml")))
            seen.append([i.id for i in main.list_instances()])
            with self.assertRaises(HTTPException):
                main.get_instance_path("copy")
            real(path, *args)
            seen.append([i.id for i in main.list_instances()])
        self.go_on.set()
        with mock.patch.object(main, "_set_up_copy", look):
            self.duplicate()
        self.assertEqual(seen, [["one"], ["one"]])
        self.assertEqual({i.id for i in main.list_instances()}, {"one", "copy"})
        with open(os.path.join(self.servers, "copy", "docker-compose.yml")) as f:
            text = f.read()
        self.assertIn("isopod_copy", text)
        self.assertNotIn("25565:25565", text)

    def test_a_restart_removes_unfinished_duplicates_only(self):
        self.go_on.set()
        os.makedirs(os.path.join(self.servers, main.UNFINISHED_COPY_PREFIX + "ab12", "server", "data"))
        main.remove_unfinished_copies()
        self.assertEqual(os.listdir(self.servers), ["one"])
        self.assertTrue(os.path.exists(os.path.join(self.path, "docker-compose.yml")))

    def test_a_duplicate_that_cannot_be_set_up_leaves_nothing(self):
        self.go_on.set()
        with mock.patch.object(main, "_set_up_copy", side_effect=ValueError("broken")), self.assertRaises(HTTPException):
            self.duplicate()
        self.assertEqual([i.id for i in main.list_instances()], ["one"])
        self.assertEqual(os.listdir(self.servers), ["one"])

    def test_no_copy_of_a_server_that_is_changing(self):
        with server_operations.operation(self.path, "restore"):
            for copy in (self.export, self.duplicate):
                with self.subTest(copy.__name__), self.assertRaises(HTTPException) as error:
                    copy()
                self.assertEqual(error.exception.status_code, 409)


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
            self.assertIn(b"One.zip", headers[b"content-disposition"])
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

        def endless(zipf, root, path, arcname, **_):
            started.set()
            with zipf.open("big.bin", "w") as out:
                for _ in range(1000):
                    out.write(os.urandom(100_000))
                    time.sleep(0.01)
            cancelled_file.append("finished")
            return real(zipf, root, path, arcname, **_)

        server = uvicorn.Server(uvicorn.Config(main.app, port=0, log_level="error", lifespan="off"))
        with mock.patch.object(exports.safe_files, "zip_file", endless), \
                mock.patch.object(main.auth.AuthMiddleware, "__call__", lambda self, *args: self.app(*args)):
            thread = threading.Thread(target=server.run)
            thread.start()
            try:
                deadline = time.monotonic() + 10
                while not server.started and thread.is_alive() and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue(server.started)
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
