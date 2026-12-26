"""Starting a server leaves the rest of Isopod answering, and one operation runs per server (#317, #250)."""
import asyncio
import io
import os
import stat
import subprocess
import tempfile
import threading
import time
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest import mock

import httpx
import yaml
from fastapi import HTTPException

from backend.public_address import Address
from backend import main, server_operations

SERVICE = {"image": "itzg/minecraft-server:java21", "ports": ["25565:25565"], "volumes": ["./data:/data"],
           "environment": ["EULA=TRUE", "TYPE=PAPER", "VERSION=1.21.1"]}
# Stands in for the docker command. Like the real one, the work is in a child process, and
# `slow` in the server's folder makes it hang until it's told to stop.
FAKE_DOCKER = """#!/bin/sh
echo "$@" >> "$PWD/calls"
case "$*" in
  *" up "*) [ -e stubborn ] && { sh -c 'trap "" TERM; echo $$ > child; while :; do sleep 0.2; done' > /dev/null 2>&1 & wait; }
    [ -e slow ] && { sleep 60 & echo $! > child; wait; } ;;
  *" kill"*) [ -e no-kill ] && { echo "daemon unavailable" >&2; exit 1; } ;;
  *" ps "*) [ -e has-container ] && echo abc123 ;;
  *" down"*) [ -e slow-stop ] && { sleep 60 & echo $! > child; wait; } ;;
esac
exit 0
"""


async def longest_stall(work):
    """Run `work` and return its result with the longest time the event loop was blocked."""
    longest = 0.0
    task = asyncio.ensure_future(work)
    while not task.done():
        before = time.monotonic()
        await asyncio.sleep(0.01)
        longest = max(longest, time.monotonic() - before)
    return task, longest


class ServerCase(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.object(main, "SERVERS_DIR", self.folder))
        self.enterContext(mock.patch.object(main, "get_settings", return_value={}))
        self.enterContext(mock.patch.object(main.server_hardening, "prepare_data_dir"))
        self.enterContext(mock.patch.object(main.public_address, "known", return_value=Address("203.0.113.5", "203.0.113.5")))
        self.docker = mock.MagicMock()
        self.docker.containers.list.return_value = []
        self.enterContext(mock.patch.object(main, "get_docker_client", return_value=self.docker))
        self.path = self.add_server("one")

    def add_server(self, slug, port=25565):
        path = os.path.join(self.folder, slug)
        os.makedirs(os.path.join(path, "data"))
        with open(os.path.join(path, "docker-compose.yml"), "w") as f:
            yaml.safe_dump({"services": {"mc": {**SERVICE, "ports": [f"{port}:25565"]}}}, f)
        return path

    def meta(self):
        return main.get_instance_meta(self.path)


class ResponsiveTests(ServerCase):
    def test_event_loop_keeps_running_during_a_slow_start(self):
        def slow_up(*args, **kwargs):
            time.sleep(1)
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        async def scenario():
            return await longest_stall(main.start_instance("one"))

        with mock.patch.object(server_operations, "run", side_effect=slow_up):
            task, stall = asyncio.run(scenario())
        self.assertEqual(task.result(), {"message": "Started"})
        self.assertLess(stall, 0.5)

    def test_port_suggestion_answers_during_a_start_and_skips_its_port(self):
        started, finish = threading.Event(), threading.Event()

        def slow_up(*args, **kwargs):
            started.set()
            finish.wait(10)
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        async def scenario():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(main.app), base_url="http://localhost") as client:
                start = asyncio.create_task(client.post("/api/instances/one/start"))
                self.assertTrue(await asyncio.to_thread(started.wait, 10))
                try:
                    # Another port saved now is for the next start, so this one's stays taken
                    config = {"services": {"mc": dict(SERVICE)}}
                    config["services"]["mc"]["ports"] = ["25570:25565"]
                    main.instance_compose.write_yaml(os.path.join(self.path, "docker-compose.yml"), config)
                    ports, mods = await asyncio.wait_for(asyncio.gather(
                        client.get("/api/game-ports"),
                        client.get("/api/mods/search/modrinth", params={"query": "x", "project_type": "modpack"})), 5)
                    self.assertEqual(mods.status_code, 200)
                    self.assertFalse(start.done())
                finally:
                    finish.set()
                self.assertEqual((await start).status_code, 200)
                return ports

        catalog = httpx.MockTransport(lambda request: httpx.Response(200, json={"hits": []}))
        client_class = httpx.AsyncClient
        with mock.patch.object(server_operations, "run", side_effect=slow_up), \
                mock.patch.object(httpx, "AsyncClient", side_effect=lambda **kw: client_class(**{"transport": catalog, **kw})), \
                mock.patch.object(main.auth_store, "user_for", return_value=main.access.ISOPOD):
            ports = asyncio.run(scenario())
        self.assertEqual(ports.json()["port"], 25566)
        self.assertEqual(server_operations.reserved_ports(), set())

    def test_status_checks_stay_off_the_event_loop_and_are_shared(self):
        def slow_list(**kwargs):
            time.sleep(0.6)
            return []
        self.docker.containers.list.side_effect = slow_list

        async def scenario():
            return await longest_stall(asyncio.gather(*(main.get_instance_status("one") for _ in range(5))))

        task, stall = asyncio.run(scenario())
        self.assertLess(stall, 0.4)
        self.assertEqual([s["is_running"] for s in task.result()], [False] * 5)
        self.assertEqual(self.docker.containers.list.call_count, len(main.instance_compose.project_names("one")))

    def test_status_gives_up_on_a_stuck_docker(self):
        release = threading.Event()
        self.addCleanup(release.set)
        self.docker.containers.list.side_effect = lambda **kw: release.wait(5) and []

        async def scenario():
            try:
                with self.assertRaises(HTTPException) as caught:
                    await main.get_instance_status("one")
                # Later requests don't wait again, which would use up the browser's connections
                began = time.monotonic()
                for _ in range(5):
                    with self.assertRaises(HTTPException):
                        await main.get_instance_status("one")
                self.assertLess(time.monotonic() - began, 0.15)
                return caught.exception
            finally:
                release.set()

        with mock.patch.object(main, "STATUS_TIMEOUT", 0.2):
            error = asyncio.run(scenario())
        self.assertEqual(error.status_code, 504)
        self.assertIn("Docker didn't answer in time", error.detail)

    def test_status_says_so_when_docker_is_unreachable(self):
        self.docker.containers.list.side_effect = main.docker.errors.DockerException("no socket")
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(main.get_instance_status("one"))
        self.assertEqual(caught.exception.status_code, 503)


class OnlineStatusTests(ServerCase):
    """A running server's status once "Done" is further back than the part of the log that's read (#324)."""

    def setUp(self):
        super().setUp()
        main._ready_runs.clear()
        self.addCleanup(main._ready_runs.clear)

    def status(self, log, started="2026-12-07T10:00:00Z", health=None):
        state = {"StartedAt": started, **({"Health": {"Status": health}} if health else {})}
        container = mock.Mock(id="c1", short_id="c1", status="running", attrs={"State": state})
        container.name, container.image.tags = "isopod_one", ["itzg/minecraft-server"]
        self.docker.containers.list.side_effect = lambda **kw: [container]
        done = subprocess.CompletedProcess([], 0, log, "")
        with mock.patch.object(main.subprocess, "run", return_value=done) as run:
            status = main.read_instance_status("one")
        # Without this, a restart after a crash would find the last run's "Done"
        args = run.call_args.args[0]
        self.assertEqual(args[args.index("--since") + 1], started)
        return status

    def test_stays_online_after_a_lot_of_output(self):
        self.assertFalse(self.status("Loading properties")["is_ready"])
        self.assertTrue(self.status("Done (5.1s)! For help")["is_ready"])
        for log in ("<Steve> hi\n" * 200, "<Steve> downloading a map"):
            status = self.status(log)
            self.assertTrue(status["is_ready"])
            self.assertEqual((status["startup_status"], status["startup_percent"]), ("Online", 100))

    def test_an_installer_that_is_done_doesnt_count(self):
        status = self.status("Installing Forge\nDone!\nLoading libraries, please wait...")
        self.assertFalse(status["is_ready"])
        self.assertEqual(status["startup_status"], "Starting Minecraft server...")

    def test_a_new_run_starts_over(self):
        self.status("Done (5.1s)! For help")
        self.assertFalse(self.status("Loading properties", started="2026-12-07T11:00:00Z")["is_ready"])

    def test_the_health_check_counts_when_isopod_didnt_see_the_start(self):
        for health, ready in (("starting", False), ("unhealthy", False), ("healthy", True), ("unhealthy", True)):
            with self.subTest(health=health):
                self.assertEqual(self.status("<Steve> hi\n" * 200, health=health)["is_ready"], ready)

    def test_a_stopping_server_isnt_online(self):
        self.status("Done (5.1s)! For help")
        for log in ("Stopping server", "Done (5.1s)!\nStopping server\n<Steve> downloading a map"):
            with self.subTest(log=log):
                status = self.status(log, health="healthy")
                self.assertFalse(status["is_ready"])
                self.assertEqual((status["startup_status"], status["startup_percent"]), ("Stopping...", 0))


class ChangedModsTests(ServerCase):
    """A running server only loads changed mods when it restarts (#106)."""

    def setUp(self):
        super().setUp()
        self.mods = os.path.join(self.path, "data", "plugins")
        os.makedirs(self.mods, exist_ok=True)
        with open(os.path.join(self.mods, "a.jar"), "w"):
            pass
        self.enterContext(mock.patch.object(main, "take_pre_update_snapshot"))
        self.container = mock.Mock(id="c1", short_id="c1", status="running")
        self.container.name, self.container.image.tags = "isopod_one", ["itzg/minecraft-server"]
        self.docker.containers.list.side_effect = lambda **kw: [self.container]
        self.started(ago=60)

    def started(self, ago, status="running"):
        self.container.status = status
        self.container.attrs = {"State": {"StartedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - ago))}}

    def changed(self):
        done = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.object(main.subprocess, "run", return_value=done):
            return main.read_instance_status("one")["mods_changed"]

    def toggle(self, enabled=False):
        main.toggle_instance_mod("one", main.ToggleModRequest(filename="a.jar" + ("" if not enabled else ".disabled"), enabled=enabled))

    def test_from_a_change_until_the_next_start(self):
        self.assertFalse(self.changed())
        self.toggle()
        self.assertTrue(self.changed())
        with server_operations.operation(self.path, "stop"):
            self.assertFalse(self.changed())
        self.started(ago=60, status="exited")
        self.assertFalse(self.changed())
        self.started(ago=-2)
        self.assertFalse(self.changed())

    def test_a_start_in_the_same_second_counts(self):
        main.save_instance_meta(self.path, {"mods_changed_at": main._docker_time("2026-12-23T10:00:00.1Z")})
        self.container.attrs = {"State": {"StartedAt": "2026-12-23T10:00:00.987654321Z"}}
        self.assertFalse(self.changed())

    def test_dismissing_lasts_until_the_next_change(self):
        self.toggle()
        main.dismiss_mods_changed("one")
        self.assertFalse(self.changed())
        self.toggle(enabled=True)
        self.assertTrue(self.changed())

    def test_removing_uploading_and_downloading_count_too(self):
        def upload():
            jar = io.BytesIO()
            with zipfile.ZipFile(jar, "w") as z:
                z.writestr("plugin.yml", "name: B")
            jar.seek(0)
            asyncio.run(main.upload_instance_mod("one", main.UploadFile(jar, filename="b.jar")))

        def sync(downloaded):
            with mock.patch.object(main, "sync_instance_mods_to_disk", return_value={"downloaded": downloaded}):
                asyncio.run(main.sync_instance_mods("one"))

        for change in (lambda: main.delete_instance_mod("one", main.DeleteModRequest(filename="a.jar")), upload, lambda: sync(["b"])):
            change()
            self.assertTrue(self.changed())
            main.dismiss_mods_changed("one")
        sync([])
        self.assertFalse(self.changed())


class StatusDuringOperationTests(ServerCase):
    def test_a_start_without_a_container_shows_as_starting(self):
        with server_operations.operation(self.path, "start") as op:
            self.assertEqual(main.read_instance_status("one")["startup_status"], "Starting...")
            op.detail = "Downloading server image..."
            status = main.read_instance_status("one")
        self.assertTrue(status["is_running"])
        self.assertFalse(status["is_ready"])
        self.assertEqual(status["startup_status"], "Downloading server image...")
        self.assertFalse(main.read_instance_status("one")["is_running"])

    def test_only_a_missing_image_gets_the_long_timeout(self):
        config = {"services": {"mc": SERVICE}}
        for missing, timeout in ((False, server_operations.START_TIMEOUT),
                                 (True, server_operations.START_WITH_DOWNLOAD_TIMEOUT)):
            self.docker.images.get.side_effect = main.docker.errors.ImageNotFound("x") if missing else None
            with self.subTest(missing=missing), mock.patch.object(server_operations, "run") as run:
                op = server_operations.Operation("start")
                main._compose_up(self.path, config, op)
                self.assertEqual(run.call_args.kwargs["timeout"], timeout)
                self.assertEqual(op.detail is not None, missing)


class StopTimeTests(ServerCase):
    """A server gets a minute to save, unless it's still being downloaded (#437)."""

    def container(self, caught, status="running", exit_code=0):
        output = f"Name:\tbash\nSigIgn:\t0000000000000004\nSigCgt:\t{caught}\n".encode()
        return SimpleNamespace(status=status, exec_run=lambda _: SimpleNamespace(exit_code=exit_code, output=output))

    def test_only_a_server_that_isnt_there_yet_gets_less_time(self):
        setup, server = "0000000000010002", "fffffffd7fc1feff"
        short = ["--timeout", "10"]
        for name, containers, expected in (
            ("setup script", [self.container(setup)], short),
            ("server", [self.container(server)], []),
            ("one of each", [self.container(setup), self.container(server)], []),
            ("not running", [self.container(setup, status="exited")], []),
            ("no container", [], []),
            ("couldn't look", [self.container(setup, exit_code=126)], []),
        ):
            with self.subTest(name), mock.patch.object(main, "instance_containers", return_value=containers):
                self.assertEqual(main.stop_time_args(self.path), expected)

    def test_a_problem_with_docker_doesnt_keep_it_from_stopping(self):
        with mock.patch.object(main, "instance_containers", side_effect=main.HTTPException(status_code=500)):
            self.assertEqual(main.stop_time_args(self.path), [])

    def test_stop_uses_it(self):
        done = SimpleNamespace(returncode=0, stdout="", stderr="")
        with mock.patch.object(main, "instance_containers", return_value=[self.container("0000000000010002")]), \
             mock.patch.object(server_operations, "run", return_value=done) as run:
            main.stop_server("one")
        self.assertEqual(run.call_args.args[0][-3:], ["down", "--timeout", "10"])


class RestartTests(ServerCase):
    """Isopod restarts a server itself, so it doesn't matter what happens to the browser (#383)."""

    def setUp(self):
        super().setUp()
        self.calls = []
        self.stopping, self.stopped = threading.Event(), threading.Event()
        self.up = SimpleNamespace(returncode=0, stdout="", stderr="")
        self.enterContext(mock.patch.object(server_operations, "run", side_effect=self.run_docker))

    def run_docker(self, args, op, **_):
        step = next(a for a in args if a in ("down", "up", "kill"))
        self.calls.append(step)
        if step == "down":
            self.stopping.set()
            while not self.stopped.wait(0.02):
                op.raise_if_cancelled()
        return self.up if step == "up" else SimpleNamespace(returncode=0, stdout="", stderr="")

    async def begin(self):
        request = asyncio.create_task(main.restart_instance("one"))
        self.assertTrue(await asyncio.to_thread(self.stopping.wait, 10))
        return request

    async def finish(self):
        self.stopped.set()
        async with asyncio.timeout(10):
            while main._restarts:
                await asyncio.sleep(0.02)

    def test_it_goes_on_when_the_browser_is_gone(self):
        async def scenario():
            request = await self.begin()
            request.cancel()
            await asyncio.wait([request])
            self.assertTrue(request.cancelled())
            await self.finish()
        asyncio.run(scenario())
        self.assertEqual(self.calls, ["down", "up"])
        self.assertFalse(server_operations.is_restarting(self.path))

    def test_every_tab_sees_it_and_nothing_else_starts_meanwhile(self):
        async def scenario():
            request = await self.begin()
            status = main.read_instance_status("one")
            self.assertEqual((status["is_running"], status["is_ready"], status["startup_status"]), (True, False, "Restarting..."))
            for other in (main.restart_instance, main.start_instance):
                with self.assertRaises(HTTPException) as caught:
                    await other("one")
                self.assertEqual((caught.exception.status_code, caught.exception.detail), (409, "This server is already restarting."))
            self.stopped.set()
            return await request
        self.assertEqual(asyncio.run(scenario()), {"message": "Started"})
        self.assertEqual(self.calls, ["down", "up"])

    def test_a_failed_start_says_that_the_server_is_stopped(self):
        self.up = SimpleNamespace(returncode=1, stdout="", stderr="port is taken")
        self.stopped.set()
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(main.restart_instance("one"))
        self.assertRegex(caught.exception.detail, "stopped but did not start again.*port is taken")
        self.assertFalse(server_operations.is_restarting(self.path))

    def test_any_other_error_says_that_too(self):
        self.stopped.set()
        with mock.patch.object(main, "repair_install_settings", side_effect=OSError(28, "No space left on device")), \
                self.assertRaises(HTTPException) as caught:
            asyncio.run(main.restart_instance("one"))
        self.assertRegex(caught.exception.detail, "stopped but did not start again.*No space left")

    def test_stop_while_it_is_stopping_works_and_the_server_stays_stopped(self):
        async def scenario():
            request = await self.begin()
            stop = asyncio.create_task(asyncio.to_thread(main.stop_instance, "one"))
            while server_operations.is_restarting(self.path):
                await asyncio.sleep(0.01)
            self.assertFalse(stop.done())
            self.stopped.set()
            with self.assertRaises(HTTPException) as caught:
                await request
            self.assertIn(server_operations.INTERRUPTED_HEADER, caught.exception.headers)
            return await stop
        self.assertEqual(asyncio.run(asyncio.wait_for(scenario(), 10)), {"message": "Stopped"})
        self.assertEqual(self.calls, ["down", "down"])

    def test_force_kill_calls_it_off_and_the_server_stays_stopped(self):
        async def scenario():
            request = await self.begin()
            await asyncio.to_thread(main.kill_instance, "one")
            with self.assertRaises(HTTPException) as caught:
                await request
            self.assertIn(server_operations.INTERRUPTED_HEADER, caught.exception.headers)
        asyncio.run(scenario())
        self.assertEqual(self.calls, ["down", "kill"])

    def test_a_server_that_is_being_stopped_isnt_restarted(self):
        with server_operations.operation(self.path, "stop"), self.assertRaises(HTTPException) as caught:
            asyncio.run(main.restart_instance("one"))
        self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(self.calls, [])


class RenameTests(ServerCase):
    def rename(self, *containers, slug="one"):
        """Containers belong to their own project, or to `one` if they have none."""
        self.docker.containers.list.side_effect = lambda all, filters: [
            c for c in containers if filters["label"].endswith(f"={c.project}")]
        # Compose picks containers by project name only, so it could remove someone else's
        with mock.patch.object(server_operations, "run", side_effect=AssertionError("no Compose command")):
            return main.rename_instance(slug, main.RenameInstanceRequest(name="Two"))

    def container(self, status, folder=None, project="one"):
        return mock.MagicMock(status=status, project=project, labels={
            "com.docker.compose.project": project,
            "com.docker.compose.project.working_dir": folder or self.path,
        }, attrs={"NetworkSettings": {"Networks": {f"{project}_default": {}, "shared": {}}}})

    def assert_refused(self, code, *containers, slug="one"):
        before = os.listdir(self.folder)
        with self.assertRaises(HTTPException) as caught:
            self.rename(*containers, slug=slug)
        self.assertEqual(caught.exception.status_code, code)
        self.assertEqual(os.listdir(self.folder), before)
        self.assertIsNone(server_operations.current(os.path.join(self.folder, slug)))
        return caught.exception.detail

    def test_active_server_is_not_renamed(self):
        # A sleeping server's container is running too
        for status in ("running", "restarting", "paused"):
            with self.subTest(status=status):
                container = self.container(status)
                self.assertEqual(self.assert_refused(409, container), "Stop the server before renaming it.")
                container.remove.assert_not_called()

    def test_running_container_of_a_project_with_capitals_is_noticed(self):
        path = self.add_server("Old")
        with mock.patch.object(main.instance_compose, "uses_host_docker", return_value=False):
            stopped, running = self.container("exited", path, "old"), self.container("running", path, "Old")
            self.assert_refused(409, stopped, running, slug="Old")
            stopped.remove.assert_not_called()

    def test_stopped_server_loses_its_old_containers(self):
        for host in (True, False):
            with self.subTest(host=host), mock.patch.object(main.instance_compose, "uses_host_docker", return_value=host):
                project = "isopod-instance-one" if host else "one"
                gone = self.container("exited", project=project)
                gone.remove.side_effect = main.docker.errors.NotFound("gone")
                last = self.container("created", project=project)
                last.remove.side_effect = lambda: self.assertTrue(
                    os.path.isdir(self.path), "the folder moved before the container was removed")
                self.docker.networks.get.reset_mock()
                self.assertEqual(self.rename(gone, last)["id"], "two")
                for removed in (gone, last):
                    removed.remove.assert_called_once_with()
                self.docker.networks.get.assert_called_once_with(f"{project}_default")
                self.docker.networks.get.return_value.remove.assert_called_once_with()
                self.assertEqual(os.listdir(self.folder), ["two"])
                os.rename(os.path.join(self.folder, "two"), self.path)

    def test_another_project_with_the_same_name_is_left_alone(self):
        ours, stranger = self.container("exited"), self.container("exited", "/home/user/one")
        with mock.patch.object(main.instance_compose, "uses_host_docker", return_value=False):
            self.assertEqual(self.rename(ours, stranger)["id"], "two")
        ours.remove.assert_called_once_with()
        stranger.remove.assert_not_called()
        self.assert_no_network_touched()

    def test_a_server_that_never_ran_leaves_networks_alone(self):
        self.assertEqual(self.rename()["id"], "two")
        self.assert_no_network_touched()

    def assert_no_network_touched(self):
        self.docker.networks.get.assert_not_called()
        self.docker.networks.list.assert_not_called()

    def test_nothing_moves_when_docker_cannot_say_or_remove(self):
        container = self.container("exited")
        container.remove.side_effect = main.docker.errors.APIError("busy")
        self.assertIn("wasn't renamed", self.assert_refused(503, container))
        with mock.patch.object(main, "instance_containers", side_effect=HTTPException(503, "Docker")):
            self.assert_refused(503)


class OneOperationTests(ServerCase):
    def test_second_operation_is_refused_and_the_claim_ends(self):
        with server_operations.operation(self.path, "start"):
            for action in (lambda: asyncio.run(main.start_instance("one")),
                           lambda: main.rename_instance("one", main.RenameInstanceRequest(name="Two")),
                           lambda: asyncio.run(main.restore_backup("one", "x.zip"))):
                with self.assertRaises(HTTPException) as caught:
                    action()
                self.assertEqual(caught.exception.status_code, 409)
                self.assertEqual(caught.exception.detail, "This server is already starting.")
            # Another server isn't affected
            with server_operations.operation(self.add_server("two"), "start"):
                pass
        self.assertIsNone(server_operations.current(self.path))

    def test_claim_ends_when_the_operation_fails(self):
        with self.assertRaises(RuntimeError):
            with server_operations.operation(self.path, "start"):
                raise RuntimeError
        self.assertIsNone(server_operations.current(self.path))

    def test_cancelled_restore_keeps_the_claim_until_its_files_are_done(self):
        started, finish = threading.Event(), threading.Event()

        def restore(*args):
            started.set()
            finish.wait(10)
            return ["world"]

        async def scenario():
            task = asyncio.create_task(main.restore_backup("one", "x.zip"))
            await asyncio.to_thread(started.wait, 10)
            for _ in range(3):
                task.cancel()
                await asyncio.sleep(0.05)
            try:
                self.assertEqual(server_operations.current(self.path).kind, "restore")
            finally:
                finish.set()
            with self.assertRaises(asyncio.CancelledError):
                await task

        with mock.patch.object(main, "is_instance_running", return_value=False), \
                mock.patch.object(main.backups, "restore_backup", side_effect=restore):
            asyncio.run(scenario())
        self.assertIsNone(server_operations.current(self.path))

    def test_stop_calls_off_a_start_that_waits_for_a_thread(self):
        release = threading.Event()
        with ThreadPoolExecutor(1) as busy, ThreadPoolExecutor(1) as pool, \
                mock.patch.object(server_operations, "_start_threads", busy), \
                mock.patch.object(server_operations, "run", return_value=SimpleNamespace(returncode=0, stdout="", stderr="")) as run:
            busy.submit(release.wait, 10)
            try:
                start = pool.submit(lambda: asyncio.run(main.start_instance("one")))
                deadline = time.monotonic() + 10
                while busy._work_queue.empty() and time.monotonic() < deadline:
                    time.sleep(0.01)
                began = time.monotonic()
                self.assertEqual(main.stop_instance("one"), {"message": "Stopped"})
                self.assertLess(time.monotonic() - began, 3)
                self.assertEqual(start.exception(5).headers, {server_operations.INTERRUPTED_HEADER: "start"})
                self.assertFalse([c for c in run.call_args_list if "up" in c.args[0]])
            finally:
                release.set()

    def test_stop_calls_off_a_start_that_is_still_preparing(self):
        preparing = threading.Event()

        async def slow_address():
            preparing.set()
            await asyncio.sleep(20)

        with ThreadPoolExecutor(1) as pool, mock.patch.object(main, "bedrock_advertise_address", new=slow_address), \
                mock.patch.object(server_operations, "run", return_value=SimpleNamespace(returncode=0, stdout="", stderr="")):
            start = pool.submit(lambda: asyncio.run(main.start_instance("one")))
            preparing.wait(10)
            self.assertEqual(main.stop_instance("one"), {"message": "Stopped"})
            self.assertEqual(start.exception(5).status_code, 409)

    def test_a_save_while_a_start_prepares_is_kept(self):
        compose_path = os.path.join(self.path, "docker-compose.yml")

        def save(port, **env):
            service = {**SERVICE, "ports": [f"{port}:25565"],
                       "environment": {"TYPE": "PAPER", "VERSION": "1.21.1", **env}}
            main.instance_compose.write_yaml(compose_path, {"services": {"mc": service}})

        def saved():
            with open(compose_path) as f:
                return main.instance_compose.read_yaml(f)["services"]["mc"]

        async def address():
            save(25566)
            return None

        async def upload(bundle):
            save(25567, RESOURCE_PACKS_MODRINTH="pack", MOTD="New")
            # The start already read 25566, so that port is taken too
            self.assertEqual(server_operations.reserved_ports(), {25566})
            return "https://example.test/pack.zip", "abc"

        # No EULA key, which the start adds to the file (#217)
        save(25565)
        done = SimpleNamespace(returncode=0, stdout="", stderr="")
        with mock.patch.object(main, "bedrock_advertise_address", new=address), \
                mock.patch.object(server_operations, "run", return_value=done) as run:
            asyncio.run(main.start_instance("one"))
        self.assertEqual(saved()["ports"], ["25566:25565"])
        self.assertIn("25566:25565", run.call_args.kwargs["input"])

        save(25566, RESOURCE_PACKS_MODRINTH="pack")
        with mock.patch.object(main.rp, "download_pack", new=mock.AsyncMock()), \
                mock.patch.object(main.rp, "merge_resource_packs"), \
                mock.patch.object(main.rp, "upload_to_mcpacks", new=upload), \
                mock.patch.object(server_operations, "run", return_value=done) as run:
            asyncio.run(main.start_instance("one"))
        env = main.env_as_dict(saved()["environment"])
        self.assertEqual((saved()["ports"], env["MOTD"], env["RESOURCE_PACK"]),
                         (["25567:25565"], "New", "https://example.test/pack.zip"))
        self.assertIn("25566:25565", run.call_args.kwargs["input"])
        self.assertIn("https://example.test/pack.zip", run.call_args.kwargs["input"])

    def test_crash_loop_is_left_alone_after_a_newer_start(self):
        crashed_at, meta = time.time(), {"crash_loop_halted": {"count": 3}}
        with mock.patch.object(server_operations, "run", return_value=SimpleNamespace(returncode=0, stdout="", stderr="")) as run:
            with server_operations.operation(self.path, "start"):
                main._halt_crash_loop(self.path, crashed_at, meta)
            main._halt_crash_loop(self.path, crashed_at, meta)
            run.assert_not_called()
            self.assertNotIn("crash_loop_halted", self.meta())
            main._halt_crash_loop(self.path, time.time() + 1, meta)
            self.assertIn("stop", run.call_args.args[0])
            self.assertIn("crash_loop_halted", self.meta())

    def test_users_changed_during_a_start_stay_pending(self):
        def up(*args, **kwargs):
            main.save_instance_meta(self.path, {main.user_sync.META_KEY: {"late": True}})
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        with mock.patch.object(server_operations, "run", side_effect=up):
            asyncio.run(main.start_instance("one"))
        self.assertEqual(self.meta()[main.user_sync.META_KEY], {"late": True})

    def test_metadata_saved_from_many_threads_keeps_every_change(self):
        with ThreadPoolExecutor(16) as pool:
            list(pool.map(lambda n: main.save_instance_meta(self.path, {f"k{n}": n}), range(100)))
        self.assertEqual({k: v for k, v in self.meta().items() if k != "group"}, {f"k{n}": n for n in range(100)})
        self.assertEqual([f for f in os.listdir(self.path) if f.endswith(".tmp")], [])


@unittest.skipUnless(os.name == "posix", "the stand-in docker command is a shell script")
class DockerCommandTests(ServerCase):
    def setUp(self):
        super().setUp()
        bin_dir = self.enterContext(tempfile.TemporaryDirectory())
        script = os.path.join(bin_dir, "docker")
        with open(script, "w") as f:
            f.write(FAKE_DOCKER)
        os.chmod(script, stat.S_IRWXU)
        self.enterContext(mock.patch.dict(os.environ, {"PATH": bin_dir + os.pathsep + os.environ["PATH"]}))

    def mark(self, name):
        open(os.path.join(self.path, name), "w").close()

    def wait_for_child(self):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                with open(os.path.join(self.path, "child")) as f:
                    if pid := f.read().strip():
                        return int(pid)
            except OSError:
                pass
            time.sleep(0.02)
        self.fail("the command didn't start")

    def assert_ended(self, pid):
        for _ in range(100):
            try:
                with open(f"/proc/{pid}/stat") as f:
                    if f.read().rsplit(")", 1)[1].split()[0] == "Z":
                        return
            except OSError:
                return
            time.sleep(0.02)
        self.fail("the command's child is still running")

    def start_in_background(self):
        pool = ThreadPoolExecutor(1)
        self.addCleanup(pool.shutdown)
        return pool.submit(lambda: asyncio.run(main.start_instance("one")))

    def test_a_stuck_start_ends_with_a_clear_error(self):
        self.mark("slow")
        with mock.patch.object(server_operations, "START_TIMEOUT", 0.5):
            with self.assertRaises(HTTPException) as caught:
                asyncio.run(main.start_instance("one"))
        self.assertEqual(caught.exception.status_code, 504)
        self.assertIn("Docker didn't finish starting the server within 0.5 seconds", caught.exception.detail)
        self.assert_ended(self.wait_for_child())
        # And the server can be started again
        os.remove(os.path.join(self.path, "slow"))
        self.assertEqual(asyncio.run(main.start_instance("one")), {"message": "Started"})

    def test_stop_kill_and_delete_call_off_a_start(self):
        for action, answer in ((main.stop_instance, "Stopped"), (main.kill_instance, "Killed"),
                               (main.delete_instance, "Instance deleted")):
            with self.subTest(action=action.__name__):
                self.mark("slow")
                start = self.start_in_background()
                child = self.wait_for_child()
                began = time.monotonic()
                self.assertEqual(action("one")["message"], answer)
                self.assertLess(time.monotonic() - began, 5)
                error = start.exception(5)
                self.assertEqual(error.status_code, 409)
                self.assertEqual(error.headers, {server_operations.INTERRUPTED_HEADER: "start"})
                self.assert_ended(child)
                if os.path.exists(self.path):
                    os.remove(os.path.join(self.path, "child"))
        self.assertFalse(os.path.exists(self.path))

    def test_kill_calls_off_a_stop_that_hangs(self):
        self.mark("slow-stop")
        with ThreadPoolExecutor(1) as pool:
            stop = pool.submit(main.stop_instance, "one")
            child = self.wait_for_child()
            self.assertEqual(main.kill_instance("one"), {"message": "Killed"})
            self.assertEqual(stop.exception(5).headers, {server_operations.INTERRUPTED_HEADER: "stop"})
        self.assert_ended(child)

    def test_force_kill_reports_a_docker_failure(self):
        self.mark("no-kill")
        # A start called off before it made a container leaves nothing to kill
        for slow, container, action, fails in (("slow", False, main.start_instance, False),
                                               ("slow", True, main.start_instance, True),
                                               ("slow-stop", False, main.stop_instance, True)):
            with self.subTest(slow=slow, container=container), ThreadPoolExecutor(1) as pool:
                self.mark(slow)
                if container:
                    self.mark("has-container")
                other = pool.submit(lambda: asyncio.run(action("one")) if slow == "slow" else action("one"))
                self.wait_for_child()
                if fails:
                    with self.assertRaises(HTTPException) as caught:
                        main.kill_instance("one")
                    self.assertIn("daemon unavailable", caught.exception.detail)
                else:
                    self.assertEqual(main.kill_instance("one"), {"message": "Killed"})
                self.assertEqual(other.exception(5).status_code, 409)
            for name in (slow, "child", "has-container"):
                if os.path.exists(os.path.join(self.path, name)):
                    os.remove(os.path.join(self.path, name))

    def test_a_child_that_ignores_the_polite_signal_is_ended_too(self):
        self.mark("stubborn")
        with mock.patch.object(server_operations, "START_TIMEOUT", 1):
            with self.assertRaises(HTTPException) as caught:
                asyncio.run(main.start_instance("one"))
        self.assertEqual(caught.exception.status_code, 504)
        self.assert_ended(self.wait_for_child())

    def test_a_stopped_server_folder_is_kept_when_docker_hangs_on_delete(self):
        self.mark("slow-stop")
        with mock.patch.object(server_operations, "STOP_TIMEOUT", 0.3):
            with self.assertRaises(HTTPException) as caught:
                main.delete_instance("one")
        self.assertEqual(caught.exception.status_code, 504)
        self.assertTrue(os.path.exists(os.path.join(self.path, "docker-compose.yml")))

    def test_settings_reach_docker_and_large_output_does_not_block(self):
        op = server_operations.Operation("start")
        done = server_operations.run(["sh", "-c", "cat; head -c 500000 /dev/zero | tr '\\0' x >&2; exit 3"],
                                     cwd=self.path, timeout=20, op=op, doing="testing", input="hello")
        self.assertEqual((done.returncode, done.stdout, len(done.stderr)), (3, "hello", 500000))


if __name__ == "__main__":
    unittest.main()
