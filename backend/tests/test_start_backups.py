"""A server can be backed up right before each start (#218)."""
import asyncio
import contextlib
import os
import threading
import time
import unittest
import zipfile
from unittest import mock

from fastapi import HTTPException

from backend import backups, main, server_operations
from backend.tests import test_scheduled_backups

MINUTE = 60


class StartBackupCase(test_scheduled_backups.ScheduleCase):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(main, "is_instance_stopped", lambda path: self.idle))
        self.use(on_start=True, enabled=False)

    def use(self, **settings):
        main.save_instance_meta(self.server, {"backups": {**test_scheduled_backups.SETTINGS, **settings}})

    def start(self, minutes=0, operation=None):
        """Let time pass and do what a start does first. Returns the warning, if any."""
        self.now += minutes * MINUTE
        before = set(self.names())
        warning = main._back_up_before_start(self.server, operation or server_operations.Operation("start"))
        for name in set(self.names()) - before:
            os.utime(os.path.join(backups.backups_dir(self.server), name), (self.now, self.now))
        return warning


class StartBackupTests(StartBackupCase):
    def test_a_start_makes_one_backup_of_the_world_as_it_was(self):
        self.assertIsNone(self.start())
        backup, = backups.list_backups(self.server)
        self.assertTrue(backup["on_start"])
        with zipfile.ZipFile(backups.backup_file_path(self.server, backup["name"])) as zipf:
            self.assertEqual(zipf.read("world/region/r.0.0.mca"), b"region")

    def test_it_is_off_unless_chosen(self):
        self.use()
        self.start()
        self.assertEqual(self.names(), [])
        self.assertFalse(backups.get_settings({})["on_start"])

    def test_restarts_within_ten_minutes_share_one(self):
        self.start()
        for text in "abc":
            self.change_world(text)
            self.start(minutes=3)
        self.assertEqual(len(self.names()), 1)
        self.change_world("later")
        self.start(minutes=2)
        self.assertEqual(len(self.names()), 2)

    def test_a_recent_backup_of_another_kind_counts_too(self):
        backups.create_backup(self.server)
        os.utime(os.path.join(backups.backups_dir(self.server), self.names()[0]), (self.now, self.now))
        self.change_world("new")
        self.start(minutes=5)
        self.assertEqual(len(self.names()), 1)

    def test_the_same_world_is_not_backed_up_twice(self):
        self.start()
        self.start(minutes=60)
        self.assertEqual(len(self.names()), 1)

    def test_retention_counts_all_backups(self):
        self.use(on_start=True, enabled=True)  # Keeps 2
        self.now -= 24 * test_scheduled_backups.HOUR  # Files are made in real time, and pruning needs those newest
        for i in range(5):
            self.change_world(f"day {i}")
            if i % 2:
                self.run_due(hours=2)
            else:
                self.start(minutes=120)
        kept = backups.list_backups(self.server)
        self.assertEqual([b["on_start"] for b in kept], [True, False])

    def test_the_new_backup_stays_after_the_clock_was_set_back(self):
        self.use(on_start=True, keep=1)
        self.start()
        old = self.names()[0]
        future = time.time() + 24 * test_scheduled_backups.HOUR
        os.utime(os.path.join(backups.backups_dir(self.server), old), (future, future))
        self.change_world("new")
        self.start()
        self.assertEqual(len(self.names()), 1)
        self.assertNotEqual(self.names(), [old])

    @unittest.skipIf(os.name == "nt", "needs links")
    def test_a_world_without_its_level_does_not_replace_a_good_backup(self):
        self.use(on_start=True, keep=1)
        self.start()
        good = self.names()
        level = os.path.join(self.server, "data", "world", "level.dat")
        os.remove(level)
        os.symlink("/etc/hostname", level)
        self.assertIn("level.dat", self.start(minutes=60))
        self.assertEqual(self.names(), good)

    @unittest.skipIf(os.name == "nt", "needs links")
    def test_a_java_world_called_worlds_needs_its_level_too(self):
        data = os.path.join(self.server, "data")
        os.rename(os.path.join(data, "world"), os.path.join(data, "worlds"))
        self.start()
        good = self.names()
        self.assertEqual(len(good), 1)
        level = os.path.join(data, "worlds", "level.dat")
        os.remove(level)
        os.symlink("/etc/hostname", level)
        self.assertIn("level.dat", self.start(minutes=60))
        self.assertEqual(self.names(), good)

    @unittest.skipIf(os.name == "nt", "needs links")
    def test_one_of_several_worlds_without_its_level(self):
        for parent in ("", "worlds"):
            for target in ("/etc/hostname", "/missing"):
                with self.subTest(parent=parent, target=target):
                    self.server = self.add_server(f"several{len(parent)}{len(target)}", world=False)
                    self.use(on_start=True, keep=1)
                    worlds = [os.path.join(self.server, "data", parent, name) for name in ("one", "two")]
                    for world in worlds:
                        os.makedirs(world)
                        with open(os.path.join(world, "level.dat"), "w", encoding="utf-8") as f:
                            f.write("level")
                    self.start()
                    good = self.names()
                    self.assertEqual(len(good), 1)
                    os.remove(os.path.join(worlds[1], "level.dat"))
                    os.symlink(target, os.path.join(worlds[1], "level.dat"))
                    self.assertIn("two/level.dat", self.start(minutes=60))
                    self.assertEqual(self.names(), good)

    def test_two_backups_at_once_leave_the_newest(self):
        real, both = backups._prune, threading.Barrier(2)

        def prune_together(*args):
            with contextlib.suppress(threading.BrokenBarrierError):
                both.wait(0.5)
            real(*args)

        with mock.patch.object(backups, "_prune", prune_together):
            threads = [threading.Thread(target=backups.back_up_now, args=(self.server, 1)) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(len(self.names()), 1)

    def test_nothing_to_back_up(self):
        self.server = self.add_server("empty", world=False)
        self.use(on_start=True)
        self.assertIsNone(self.start())
        self.assertEqual(self.names(), [])

    def test_a_server_that_is_up_already_is_left_alone(self):
        self.idle = False
        self.assertIsNone(self.start())
        self.assertEqual(self.names(), [])
        self.rcon.assert_not_called()

    def test_a_marked_backup_can_be_restored(self):
        self.start()
        self.change_world("broken")
        backups.restore_backup(self.server, self.names()[0])
        with open(os.path.join(self.server, "data", "world", "region", "r.0.0.mca"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "region")


class FailedStartBackupTests(StartBackupCase):
    def fail(self):
        with mock.patch.object(backups, "create_backup", side_effect=OSError(28, "No space left on device")):
            return self.start()

    def test_the_server_still_starts_and_the_failure_shows(self):
        self.assertIn("No space left on device", self.fail())
        self.assertEqual(self.failure(), {"time": self.now, "error": "No space left on device", "on_start": True})

    def test_a_later_backup_settles_it(self):
        for settle in ("start", "schedule"):
            with self.subTest(settle):
                self.use(on_start=True, enabled=True)
                self.fail()
                self.change_world(settle)
                if settle == "start":
                    self.start(minutes=20)
                else:
                    self.run_due(hours=3)
                self.assertIsNone(self.failure())

    def test_switching_it_off_ends_the_warning(self):
        self.fail()
        self.use(on_start=False)
        self.assertIsNone(self.failure())

    def test_stopping_the_server_meanwhile_calls_it_off(self):
        operation = server_operations.Operation("start")
        real = backups.safe_files.zip_tree

        def stop_then_zip(*args, **kwargs):
            operation.cancel()
            return real(*args, **kwargs)

        with mock.patch.object(backups.safe_files, "zip_tree", stop_then_zip), self.assertRaises(HTTPException) as raised:
            self.start(operation=operation)
        self.assertEqual(raised.exception.status_code, 409)
        self.assertEqual(os.listdir(backups.backups_dir(self.server)), [])
        self.assertIsNone(self.failure())

    def test_stopping_works_while_it_compares_the_world(self):
        self.start()
        operation = server_operations.Operation("start")
        real, compared = backups.safe_files._same_contents, []

        def stop_then_compare(*args):
            compared.append(args)
            operation.cancel()
            return real(*args)

        with mock.patch.object(backups.safe_files, "_same_contents", stop_then_compare), self.assertRaises(HTTPException):
            self.start(minutes=60, operation=operation)
        self.assertEqual(len(compared), 1)

    def test_stopping_works_while_it_waits_for_another_backup(self):
        operation = server_operations.Operation("start")
        holding, done = threading.Event(), threading.Event()

        def hold():
            with backups.archive_lock(self.server):
                holding.set()
                done.wait(10)

        other = threading.Thread(target=hold)
        other.start()
        try:
            self.assertTrue(holding.wait(5))
            threading.Timer(0.3, operation.cancel).start()
            with self.assertRaises(HTTPException):
                self.start(operation=operation)
        finally:
            done.set()
            other.join()


class WholeStartTests(StartBackupCase):
    """Through the function behind the Start button, with only Docker pretended."""

    def start_server(self):
        self.docker_ran_with = None

        def compose(command, **_):
            if "up" in command:
                self.docker_ran_with = self.names()
            return mock.Mock(returncode=0, stdout="", stderr="")

        with open(os.path.join(self.server, "docker-compose.yml"), "w", encoding="utf-8") as f:
            f.write("services:\n  mc:\n    image: itzg/minecraft-server\n    environment:\n      EULA: 'TRUE'\n    volumes:\n      - ./data:/data\n")
        with mock.patch.object(main, "get_instance_path", return_value=self.server), \
             mock.patch.object(main, "bedrock_advertise_address", mock.AsyncMock(return_value=None)), \
             mock.patch.object(main.server_operations, "run", side_effect=compose):
            return asyncio.run(main.start_instance(os.path.basename(self.server)))

    def test_the_backup_is_there_before_docker_starts_the_server(self):
        self.assertNotIn("warning", self.start_server())
        self.assertEqual(len(self.docker_ran_with), 1)

    def test_a_failed_backup_is_reported_and_the_server_still_starts(self):
        with mock.patch.object(backups, "create_backup", side_effect=OSError(28, "No space left on device")):
            answer = self.start_server()
        self.assertEqual(self.docker_ran_with, [])
        self.assertIn("No space left on device", answer["warning"])
