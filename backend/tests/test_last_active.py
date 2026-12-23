"""Last Activity is when a server last ran, whatever else changed (#334)."""
import asyncio
import json
import os
import subprocess
import time
from unittest import mock

import yaml

from backend import crashes, main
from backend.tests import test_server_names
from backend.tests.test_server_operations import SERVICE, ServerCase

DAY = "2026-12-07T10:00:00.5Z"
DAY_SECONDS = 1796637600


class LastActiveTests(ServerCase):
    def setUp(self):
        super().setUp()
        self.docker.containers.list.side_effect = lambda **_: self.containers
        self.containers = []

    def container(self, status="exited", finished=DAY, started="2026-12-07T09:00:00Z"):
        container = mock.Mock(id="c1", short_id="c1", status=status, attrs={"State": {"StartedAt": started, "FinishedAt": finished}})
        container.name, container.image.tags = "isopod_one", ["itzg/minecraft-server"]
        return container

    def last_online(self):
        with mock.patch.object(main.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")):
            return main.read_instance_status("one")["last_online"]

    def write(self, *path, at):
        file = os.path.join(self.path, "data", *path)
        os.makedirs(os.path.dirname(file), exist_ok=True)
        open(file, "w").close()
        os.utime(file, (at, at))

    def die(self, at, **attributes):
        watchdog = crashes.CrashWatchdog(main._instance_path_for_project, main.try_save_instance_meta, lambda _: "never",
                                         mock.Mock(), stopped=main.record_active)
        event = {"Type": "container", "Actor": {"ID": "c1", "Attributes": {"com.docker.compose.project": "one", "exitCode": "0", **attributes}}}
        watchdog.handle_event({**event, "Action": "kill"}, now=at)
        watchdog.handle_event({**event, "Action": "die", "timeNano": at * 10**9}, now=at + 5)

    def test_a_server_that_never_ran(self):
        self.assertIsNone(self.last_online())
        self.containers = [self.container("created", finished="0001-01-01T00:00:00Z", started="0001-01-01T00:00:00Z")]
        self.assertIsNone(self.last_online())

    def test_the_status_says_what_a_modpack_runs_on(self):
        for env, expected in (({"TYPE": "MODRINTH", "ISOPOD_MODPACK_LOADER": "FABRIC"}, ("MODRINTH", "FABRIC")), ({"TYPE": "MODRINTH"}, ("MODRINTH", None)),
                              ({"TYPE": "PAPER", "ISOPOD_MODPACK_LOADER": "FABRIC"}, ("PAPER", None))):
            with open(os.path.join(self.path, "docker-compose.yml"), "w") as f:
                yaml.safe_dump({"services": {"mc": {**SERVICE, "environment": env}}}, f)
            with mock.patch.object(main.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")):
                status = main.read_instance_status("one")
            self.assertEqual((status["type"], status["modpack_loader"]), expected)

    def test_a_running_server_is_active_now(self):
        self.containers = [self.container("running")]
        self.assertAlmostEqual(self.last_online(), time.time(), delta=30)

    def test_a_stop_is_remembered_and_settings_do_not_change_it(self):
        self.die(5000)
        self.assertEqual(self.last_online(), 5000)
        os.utime(os.path.join(self.path, "docker-compose.yml"), (9000, 9000))
        self.assertEqual(self.last_online(), 5000)
        self.die(7000, exitCode="1")
        self.assertEqual(self.last_online(), 7000)
        # Events that arrive late don't move it back
        self.die(6000)
        self.assertEqual(self.last_online(), 7000)

    def test_a_stop_that_isopod_missed(self):
        main.record_active(self.path, 5000)
        self.containers = [self.container()]
        self.assertEqual(self.last_online(), DAY_SECONDS)

    def test_a_rename_keeps_a_stop_that_isopod_missed(self):
        main.record_active(self.path, 5000)
        container = self.container()
        container.labels = {"com.docker.compose.project.working_dir": self.path}
        self.containers = [container]
        slug = main.rename_instance("one", main.RenameInstanceRequest(name="Two"))["id"]
        container.remove.assert_called_once()
        self.assertEqual(main.last_active(os.path.join(self.folder, slug), []), DAY_SECONDS)

    def test_servers_from_before_go_by_the_files_they_wrote(self):
        self.write("logs", "latest.log", at=4000)
        self.assertEqual(self.last_online(), 4000)
        self.write("worlds", "Bedrock level", "level.dat", at=4500)
        self.assertEqual(self.last_online(), 4500)
        main.record_active(self.path, 4200)
        self.assertEqual(self.last_online(), 4200)

    def test_a_time_that_cannot_be_right_is_ignored(self):
        for value in ("true", "1e309", "NaN", "-5", '"5000"', "[]"):
            with self.subTest(value=value):
                with open(main.instance_meta_path(self.path), "w") as f:
                    f.write('{"last_active": %s}' % value)
                self.assertIsNone(self.last_online())
                main.record_active(self.path, 5000)
                self.assertEqual(self.last_online(), 5000)

    def test_other_containers_are_forgotten(self):
        watchdog = crashes.CrashWatchdog(lambda _: None, mock.Mock(), lambda _: "never", mock.Mock())
        for action in ("kill", "oom", "die"):
            watchdog.handle_event({"Type": "container", "Action": action, "Actor": {"ID": "x", "Attributes": {"com.docker.compose.project": "other"}}})
        self.assertEqual((watchdog._kills, watchdog._ooms), ({}, {}))

    def test_a_copy_never_ran(self):
        self.write("logs", "latest.log", at=4000)
        main.record_active(self.path, 5000)
        copy = main.duplicate_instance("one", main.DuplicateInstanceRequest(name="Copy"))["id"]
        self.assertIsNone(main.last_active(os.path.join(self.folder, copy), []))
        self.assertEqual(self.last_online(), 5000)

    def test_an_import_never_ran(self):
        slug = test_server_names.ServerNameTests.import_zip(self, {
            "docker-compose.yml": yaml.dump({"services": {"mc": SERVICE}}), "data/logs/latest.log": "x",
            "isopod-meta.json": json.dumps({"name": "One", "last_active": 5000})}, name="Other")
        self.assertIsNone(main.last_active(os.path.join(self.folder, slug), []))

    def test_a_new_server_never_ran(self):
        slug = asyncio.run(main.create_instance(main.CreateInstanceRequest(name="New", template="PAPER", port=25566, eula_accepted=True)))["id"]
        self.assertIsNone(main.last_active(os.path.join(self.folder, slug), []))
        self.assertEqual(main.get_instance_meta(os.path.join(self.folder, slug))["last_active"], 0)
