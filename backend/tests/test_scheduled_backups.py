"""Scheduled backups report how they went and skip worlds that haven't changed (#321)."""
import os
import shutil
import tempfile
import time
import unittest
import zipfile
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException

from backend import backups, main, safe_files

HOUR = 3600
SETTINGS = {"enabled": True, "interval_hours": 1, "keep": 2, "snapshot_keep": 3}


class ScheduleCase(unittest.TestCase):
    def setUp(self):
        self.servers = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.object(main, "SERVERS_DIR", self.servers))
        self.enterContext(mock.patch.object(backups, "_backup_root", lambda: None))
        self.enterContext(mock.patch.dict(backups._last_attempt, clear=True))
        # The server is stopped unless a test says otherwise
        self.rcon = self.enterContext(mock.patch.object(backups, "_rcon", return_value=False))
        self.hold = self.enterContext(mock.patch.object(backups.bedrock, "hold_saving", return_value=False))
        self.enterContext(mock.patch.object(backups.bedrock, "resume_saving"))
        self.idle = True
        self.now = time.time()
        self.enterContext(mock.patch.object(backups.time, "time", lambda: self.now))
        self.server = self.add_server("one")

    def add_server(self, name, world=True):
        path = os.path.join(self.servers, name)
        os.makedirs(os.path.join(path, "data"))
        self.write(os.path.join(path, "docker-compose.yml"), "services: {}")
        if world:
            self.write(os.path.join(path, "data", "world", "level.dat"), "level")
            self.write(os.path.join(path, "data", "world", "region", "r.0.0.mca"), "region")
            self.write(os.path.join(path, "data", "world", "session.lock"), "lock")
        main.save_instance_meta(path, {"backups": SETTINGS})
        return path

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def change_world(self, text):
        self.write(os.path.join(self.server, "data", "world", "region", "r.0.0.mca"), text)

    def run_due(self, hours=0):
        """Let time pass and run the schedule. A new backup gets the pretend time, not the real one."""
        self.now += hours * HOUR
        paths = [os.path.join(self.servers, name) for name in os.listdir(self.servers)]
        before = {path: self.names(path) for path in paths}
        backups.run_due_backups(self.servers, main.get_instance_meta, main.try_save_instance_meta, lambda _: self.idle)
        for path in paths:
            for name in set(self.names(path)) - set(before[path]):
                os.utime(os.path.join(backups.backups_dir(path), name), (self.now, self.now))

    def names(self, path=None):
        return [b["name"] for b in backups.list_backups(path or self.server)]

    def last(self, path=None):
        return backups.last_scheduled(main.get_instance_meta(path or self.server))

    def failure(self):
        return backups.current_failure(main.get_instance_meta(self.server))


class UnchangedWorldTests(ScheduleCase):
    def test_identical_worlds_do_not_push_out_older_backups(self):
        self.run_due()
        self.assertEqual(self.last()["result"], "created")
        self.change_world("built a house")
        self.run_due(2)
        kept = self.names()
        self.assertEqual(len(kept), 2)
        for _ in range(4):
            self.run_due(2)
            self.assertEqual(self.names(), kept)
            self.assertEqual(self.last(), {"time": self.now, "result": "unchanged"})
        self.change_world("built a tower")
        self.run_due(2)
        self.assertEqual(self.last()["result"], "created")
        self.assertEqual(len(self.names()), 2)
        self.assertNotEqual(self.names(), kept)

    def test_any_difference_makes_a_backup(self):
        world = os.path.join(self.server, "data", "world")
        changes = {
            "same size": lambda: self.change_world("REGION"),
            "new file": lambda: self.write(os.path.join(world, "new.dat"), "x"),
            "removed file": lambda: os.remove(os.path.join(world, "new.dat")),
            "new world": lambda: self.write(os.path.join(self.server, "data", "nether", "level.dat"), "x"),
            "removed world": lambda: shutil.rmtree(os.path.join(self.server, "data", "nether")),
        }
        self.run_due()
        for name, change in changes.items():
            with self.subTest(name):
                change()
                self.run_due(2)
                self.assertEqual(self.last()["result"], "created")

    def test_a_restored_world_counts_as_the_backup_it_came_from(self):
        self.run_due()
        backups.restore_backup(self.server, self.names()[0])
        self.run_due(2)
        self.assertEqual(self.last()["result"], "unchanged")

    def test_the_check_is_not_repeated_until_the_next_interval(self):
        self.run_due()
        self.run_due(2)
        with mock.patch.object(backups, "create_backup") as create:
            self.run_due(0.5)
            backups._last_attempt.clear()  # Isopod restarted
            self.run_due()
            create.assert_not_called()

    def test_a_running_server_saves_before_the_check(self):
        self.idle = False
        self.rcon.return_value = True
        self.run_due()
        self.rcon.side_effect = lambda path, command: command != "save-all flush" or self.change_world("unsaved") or True
        self.run_due(2)
        self.assertEqual(self.last()["result"], "created")
        self.assertEqual(self.rcon.call_args.args[1], "save-on")
        self.run_due(2)
        self.assertEqual(self.last()["result"], "unchanged")
        self.assertEqual(self.rcon.call_args.args[1], "save-on")

    def test_a_running_server_that_cannot_save_is_backed_up_anyway(self):
        self.idle = False
        self.run_due()
        for rcon in (lambda *_: False, lambda _, command: command != "save-all flush"):
            self.rcon.side_effect = rcon
            self.run_due(2)
            self.assertEqual(self.last()["result"], "created")

    def test_a_sleeping_server_is_not_woken_for_the_check(self):
        self.run_due()
        self.rcon.reset_mock()
        self.hold.reset_mock()
        self.run_due(2)
        self.rcon.assert_not_called()
        self.hold.assert_not_called()

    def test_back_up_now_always_makes_one(self):
        self.run_due()
        self.assertIsNotNone(backups.create_backup(self.server))
        self.assertEqual(len(self.names()), 2)

    def test_a_damaged_newest_backup_is_replaced(self):
        self.run_due()
        with open(os.path.join(self.server, "backups", self.names()[0]), "wb") as f:
            f.write(b"not a zip")
        os.utime(f.name, (self.now, self.now))
        self.run_due(2)
        self.assertEqual(self.last()["result"], "created")
        self.assertEqual(len(self.names()), 2)

    @unittest.skipUnless(os.name == "posix", "needs symbolic links")
    def test_links_left_out_of_a_backup_do_not_count_as_changes(self):
        world = os.path.join(self.server, "data", "world")
        os.symlink("/etc/hostname", os.path.join(world, "outside"))
        os.symlink("missing", os.path.join(world, "dangling"))
        self.run_due()
        self.run_due(2)
        self.assertEqual(self.last()["result"], "unchanged")


class FailureTests(ScheduleCase):
    def fail(self, error=OSError(28, "No space left on device")):
        with mock.patch.object(backups, "_write_archive", side_effect=error):
            self.run_due(2)

    def test_a_failure_shows_until_a_scheduled_backup_works(self):
        self.fail()
        self.assertEqual(self.failure(), {"time": self.now, "error": "No space left on device"})
        self.run_due(0.5)
        self.assertIsNotNone(self.failure())
        self.run_due(2)
        self.assertIsNone(self.failure())
        self.assertEqual(self.last()["result"], "created")

    def test_back_up_now_settles_a_failure(self):
        self.fail()
        main.change_instance_meta(self.server, backups.settle_failure)
        self.assertIsNone(self.failure())
        self.assertEqual(self.last()["result"], "failed", "the tab still says how the scheduled one went")

    def test_no_warning_once_the_schedule_is_off(self):
        self.fail()
        main.save_instance_meta(self.server, {"backups": {**SETTINGS, "enabled": False}})
        self.assertIsNone(self.failure())

    def test_an_unreadable_backup_folder_does_not_stop_other_servers(self):
        self.write(os.path.join(self.server, "backups"), "a file, not a folder")
        other = self.add_server("two")
        self.run_due()
        self.assertIsNotNone(self.failure())
        self.assertEqual(self.last(other)["result"], "created")

    def test_a_world_that_disappeared_is_a_failure(self):
        self.run_due()
        shutil.rmtree(os.path.join(self.server, "data", "world"))
        self.run_due(2)
        self.assertEqual(self.failure()["error"], "No world folders found to back up.")

    def test_a_server_without_a_world_yet_is_not_a_failure(self):
        new = self.add_server("new", world=False)
        self.run_due()
        self.assertEqual(self.last(new)["result"], "no_world")
        self.assertIsNone(backups.current_failure(main.get_instance_meta(new)))
        # The first backup doesn't wait for the next interval
        self.write(os.path.join(new, "data", "world", "level.dat"), "level")
        self.run_due()
        self.assertEqual(self.last(new)["result"], "created")


class IdleTests(unittest.TestCase):
    def check(self, *containers, sleeping=False):
        found = [SimpleNamespace(status=s, attrs={"State": {"StartedAt": "2026-12-01T00:00:00Z"}}) for s in containers]
        with mock.patch.object(main, "instance_containers", return_value=found), \
                mock.patch.object(main.autopause, "is_sleeping", return_value=sleeping):
            return main.is_instance_idle("/servers/one")

    def test_states(self):
        self.assertTrue(self.check())
        self.assertTrue(self.check("exited"))
        self.assertTrue(self.check("running", sleeping=True))
        self.assertFalse(self.check("running"))
        self.assertFalse(self.check("restarting", sleeping=True))

    def test_unknown_is_not_idle(self):
        with mock.patch.object(main, "instance_containers", side_effect=HTTPException(500, "no Docker")):
            self.assertFalse(main.is_instance_idle("/servers/one"))


class MatchTests(unittest.TestCase):
    def test_an_empty_archive_does_not_match_a_world(self):
        with tempfile.TemporaryDirectory() as root:
            world = os.path.join(root, "world")
            os.makedirs(world)
            with open(os.path.join(world, "level.dat"), "w") as f:
                f.write("x")
            with zipfile.ZipFile(os.path.join(root, "a.zip"), "w") as zipf:
                self.assertFalse(safe_files.trees_match_zip(zipf, root, [world], root))


if __name__ == "__main__":
    unittest.main()
