"""Deleting a server keeps it for a while, and says so when something is left (#323)."""
import json
import os
import shutil
import tempfile
import threading
import unittest
from unittest import mock

from fastapi import HTTPException

from backend import backups, instance_compose, main, server_operations, trash

DAY = 86400


class TrashCase(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.servers = os.path.join(self.root, "servers")
        self.backup_root = None
        self.enterContext(mock.patch.object(main, "SERVERS_DIR", self.servers))
        self.enterContext(mock.patch.object(backups, "_backup_root", lambda: self.backup_root))
        self.enterContext(mock.patch.object(main, "get_docker_client", return_value=None))
        self.enterContext(mock.patch.object(main.instance_compose, "uses_host_docker", return_value=False))
        self.up = self.enterContext(mock.patch.object(main, "_containers_up", return_value=[]))
        self.run_docker = self.enterContext(mock.patch.object(server_operations, "run", return_value=mock.Mock(returncode=0, stderr="")))
        self.add("one", 25565)

    def add(self, name, port):
        path = os.path.join(self.servers, name)
        self.write(os.path.join(path, "data", "world", "level.dat"), f"world of {name}")
        instance_compose.write_yaml(os.path.join(path, "docker-compose.yml"), {"services": {"mc": {
            "image": "itzg/minecraft-server", "container_name": f"isopod_{name}", "ports": [f"{port}:25565"]}}})
        self.write(os.path.join(backups.backups_dir(path), "backup-20260101-000000.zip"), "old backup")
        return path

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def ids(self):
        return sorted(i.id for i in main.list_instances())

    def deleted(self):
        return main.list_deleted_servers()["servers"]

    def compose(self, name):
        with open(os.path.join(self.servers, name, "docker-compose.yml")) as f:
            return instance_compose.read_yaml(f)["services"]["mc"]


class DeleteTests(TrashCase):
    def test_a_deleted_server_can_be_restored_with_its_backups(self):
        for root in (None, os.path.join(self.root, "backups")):
            with self.subTest(root=root):
                self.backup_root = root
                self.add("two", 25570)
                self.assertEqual(main.delete_instance("two")["restorable_days"], trash.KEEP_DAYS)
                self.assertEqual(self.ids(), ["one"])
                [entry] = self.deleted()
                self.assertEqual((entry["id"], entry["backups"], entry["error"]), ("two", 1, None))
                self.assertGreater(entry["size"], 0)
                self.assertEqual(entry["removed_at"] - entry["deleted_at"], 7 * DAY)
                # A new server with this name doesn't get the old one's backups
                self.assertEqual(backups.list_backups(os.path.join(self.servers, "two")), [])

                self.assertEqual(main.restore_deleted_server(entry["token"]), {"id": "two", "moved_ports": []})
                self.assertEqual(self.ids(), ["one", "two"])
                self.assertEqual(self.deleted(), [])
                self.assertEqual(len(backups.list_backups(os.path.join(self.servers, "two"))), 1)
                with open(os.path.join(self.servers, "two", "data", "world", "level.dat")) as f:
                    self.assertEqual(f.read(), "world of two")
                shutil.rmtree(os.path.join(self.servers, "two"))

    def test_restoring_makes_room_for_what_was_created_meanwhile(self):
        main.delete_instance("one")
        self.add("one", 25565)
        [entry] = self.deleted()
        self.assertEqual(main.restore_deleted_server(entry["token"]), {"id": "one-1", "moved_ports": [[25565, 25566]]})
        self.assertEqual(self.compose("one-1")["container_name"], "isopod_one-1")
        self.assertEqual(self.compose("one-1")["ports"], ["25566:25565"])
        self.assertEqual(self.compose("one")["ports"], ["25565:25565"])

    def test_deleting_permanently_leaves_nothing(self):
        self.backup_root = os.path.join(self.root, "backups")
        self.add("two", 25570)
        self.assertEqual(main.delete_instance("two", permanent=True)["restorable_days"], 0)
        self.assertEqual(self.deleted(), [])
        self.assertEqual(os.listdir(self.backup_root), [])
        self.assertEqual(os.listdir(os.path.join(self.servers, trash.TRASH_DIR)), [])

    def test_a_server_that_cannot_be_moved_stays_as_it_was(self):
        self.backup_root = os.path.join(self.root, "backups")
        self.add("two", 25570)
        real = os.rename
        for failing in ("server", trash._BACKUPS_PREFIX):
            def rename(src, dst):
                if failing in os.path.basename(dst):
                    raise OSError(18, "Invalid cross-device link")
                real(src, dst)
            with self.subTest(failing), mock.patch.object(os, "rename", rename), self.assertRaises(HTTPException) as error:
                main.delete_instance("two")
            self.assertIn("still there", error.exception.detail)
            self.assertEqual(self.ids(), ["one", "two"])
            self.assertEqual(len(backups.list_backups(os.path.join(self.servers, "two"))), 1)
            self.assertEqual(self.deleted(), [])

    def test_only_a_restorable_server_gets_the_time_to_save_its_world(self):
        self.add("two", 25570)
        for name, permanent in (("one", False), ("two", True)):
            with mock.patch.object(main.autopause, "wake") as wake:
                main.delete_instance(name, permanent=permanent)
            self.assertEqual("--timeout" in self.run_docker.call_args[0][0], permanent)
            self.assertEqual(wake.called, not permanent)

    def test_a_server_that_does_not_stop_is_not_deleted(self):
        self.up.return_value = ["container"]
        with self.assertRaises(HTTPException) as error:
            main.delete_instance("one")
        self.assertIn("wasn't deleted", error.exception.detail)
        self.assertEqual(self.ids(), ["one"])

    def test_delete_waits_for_a_backup(self):
        held, release = threading.Event(), threading.Event()

        def back_up():
            with backups.archive_lock(os.path.join(self.servers, "one")):
                held.set()
                release.wait(10)
        thread = threading.Thread(target=back_up)
        thread.start()
        held.wait(5)
        with mock.patch.object(main, "DELETE_WAITS_FOR_BACKUP", 0.1), self.assertRaises(HTTPException) as error:
            main.delete_instance("one")
        self.assertEqual(error.exception.status_code, 409)
        release.set()
        main.delete_instance("one")
        thread.join()
        self.assertEqual(self.ids(), [])


class RemoveTests(TrashCase):
    def stuck(self, name):
        """Make a file that can't be removed. The tests run as root, so permissions don't do it."""
        real = os.unlink

        def unlink(path, *args, **kwargs):
            if os.path.basename(os.fspath(path)) == name:
                raise PermissionError(1, "Operation not permitted", path)
            return real(path, *args, **kwargs)
        return mock.patch.object(os, "unlink", unlink)

    def test_what_cannot_be_removed_is_said_and_can_be_tried_again(self):
        with self.stuck("level.dat"), self.assertRaises(HTTPException) as error:
            main.delete_instance("one", permanent=True)
        self.assertIn("level.dat (Operation not permitted)", error.exception.detail)
        self.assertIn("some of its files are left", error.exception.detail)
        self.assertEqual(self.ids(), [])
        [entry] = self.deleted()
        self.assertIn("level.dat", entry["error"])
        with self.assertRaises(HTTPException) as error:
            main.restore_deleted_server(entry["token"])
        self.assertIn("can't be restored", error.exception.detail)
        main.remove_deleted_server(entry["token"])
        self.assertEqual(self.deleted(), [])

    def test_a_removal_that_was_interrupted_is_shown_and_finished_later(self):
        main.delete_instance("one")
        [entry] = self.deleted()
        with mock.patch.object(shutil, "rmtree", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            trash.remove(self.servers, entry["token"])
        self.assertEqual(self.deleted()[0]["error"], "Removing it didn't finish.")
        with mock.patch.object(trash.time, "time", return_value=entry["removed_at"] + 60):
            trash.remove_expired(self.servers)
        self.assertEqual(self.deleted(), [])

    def test_servers_are_removed_when_their_time_is_up(self):
        main.delete_instance("one")
        [entry] = self.deleted()
        for late, left in ((-60, 1), (60, 0)):
            with mock.patch.object(trash.time, "time", return_value=entry["removed_at"] + late):
                trash.remove_expired(self.servers)
            self.assertEqual(len(self.deleted()), left)

    def test_one_that_is_stuck_does_not_keep_others_from_expiring(self):
        self.add("two", 25570)
        self.write(os.path.join(self.servers, "two", "data", "stuck"), "x")
        main.delete_instance("two")
        main.delete_instance("one")
        late = self.deleted()[0]["removed_at"] + 60
        with self.stuck("stuck"), mock.patch.object(trash.time, "time", return_value=late):
            trash.remove_expired(self.servers)
        self.assertEqual([e["id"] for e in self.deleted()], ["two"])

    def test_unknown_and_malformed_tokens(self):
        for token in ("0" * 16, "..", "../../one", "ABC"):
            for action in (main.remove_deleted_server, main.restore_deleted_server):
                with self.subTest(token), self.assertRaises(HTTPException) as error:
                    action(token)
                self.assertEqual(error.exception.status_code, 404)
        self.assertEqual(self.ids(), ["one"])

    def test_only_one_action_at_a_time(self):
        main.delete_instance("one")
        [entry] = self.deleted()
        with trash._claim(entry["token"]), self.assertRaises(HTTPException) as error:
            main.restore_deleted_server(entry["token"])
        self.assertEqual(error.exception.status_code, 409)

    def test_a_link_in_a_deleted_server_is_removed_and_not_followed(self):
        if os.name != "posix":
            self.skipTest("needs symbolic links")
        outside = os.path.join(self.root, "outside", "keep.txt")
        self.write(outside, "keep")
        os.symlink(os.path.dirname(outside), os.path.join(self.servers, "one", "data", "link"))
        main.delete_instance("one", permanent=True)
        self.assertTrue(os.path.exists(outside))

    def test_an_entry_without_its_server_is_not_listed(self):
        folder = os.path.join(self.servers, trash.TRASH_DIR, "a" * 16)
        self.write(os.path.join(folder, "entry.json"), json.dumps({"id": "one", "deleted_at": 1, "backups": 0, "backups_path": None}))
        self.assertEqual(self.deleted(), [])


if __name__ == "__main__":
    unittest.main()
