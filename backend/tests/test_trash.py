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
        self.containers = self.enterContext(mock.patch.object(main, "instance_containers", return_value=[]))
        self.run_docker = self.enterContext(mock.patch.object(server_operations, "run", return_value=mock.Mock(returncode=0, stderr="")))
        self.add("one", 25565)

    def add(self, name, port):
        if self.backup_root:
            os.makedirs(self.backup_root, exist_ok=True)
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

                self.assertEqual(main.restore_deleted_server(entry["token"]), {"id": "two", "name": "Two", "moved_ports": []})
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
        self.assertEqual(main.restore_deleted_server(entry["token"]), {"id": "one-1", "name": "One 1", "moved_ports": [[25565, 25566]]})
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
                if failing in dst.split(os.sep)[-1 if failing == "server" else -2]:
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
        path = os.path.join(self.servers, "one")
        ours = {"com.docker.compose.project.working_dir": path}
        for answer, status in (
            ({"return_value": [mock.Mock(status="running", labels={})]}, 500),
            ({"return_value": [mock.Mock(status="exited", labels=ours)]}, 500),
            # Docker can't tell, and `docker compose down` failed as well
            ({"side_effect": HTTPException(status_code=503)}, 503),
        ):
            self.containers.configure_mock(**answer)
            self.run_docker.return_value = mock.Mock(returncode=1, stderr="no daemon")
            for permanent in (False, True):
                with self.subTest(answer, permanent=permanent), self.assertRaises(HTTPException) as error:
                    main.delete_instance("one", permanent=permanent)
                self.assertEqual(error.exception.status_code, status)
                self.assertIn("wasn't deleted", error.exception.detail)
                self.assertTrue(os.path.exists(os.path.join(path, "docker-compose.yml")))
                self.assertEqual(self.deleted(), [])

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


class CrashTests(TrashCase):
    """Isopod can be stopped, and a disk can fail, between any two steps."""
    def setUp(self):
        super().setUp()
        self.backup_root = os.path.join(self.root, "backups")
        self.path = self.add("two", 25570)
        self.write(os.path.join(self.backup_root, "two", "snapshot-20260101-000000.zip"), "x")

    def saved(self, name="two"):
        return sum(backups.count_archives(os.path.join(self.servers, name)))

    def stop_at(self, step):
        """End like a killed process at the given rename: nothing after it runs, no clean-up either."""
        real, steps = os.rename, iter(range(step))

        def rename(src, dst):
            if next(steps, None) is None:
                raise KeyboardInterrupt
            real(src, dst)
        return mock.patch.object(os, "rename", rename)

    def backups_stuck(self):
        """The kept backups can't be moved back."""
        real = os.rename

        def rename(src, dst):
            if trash._BACKUPS_PREFIX in src:
                raise OSError(5, "Input/output error")
            real(src, dst)
        return mock.patch.object(os, "rename", rename)

    def test_a_server_that_is_back_does_not_expire(self):
        main.delete_instance("two")
        [entry] = self.deleted()
        real, late = trash._claim, entry["removed_at"] + 60

        # A restore that fails halfway, right after the expiry looked at the entry
        def claim(token):
            with mock.patch.object(trash, "_claim", real), self.backups_stuck(), self.assertRaises(HTTPException):
                main.restore_deleted_server(token)
            return real(token)
        with mock.patch.object(trash, "_claim", claim):
            trash.settle(self.servers, late)
        self.assertEqual((self.ids(), self.saved(), self.deleted()), (["one", "two"], 2, []))

    def test_a_new_server_with_the_name_does_not_get_the_backups(self):
        with self.stop_at(2), self.assertRaises(KeyboardInterrupt):
            main.delete_instance("two")
        # Deleted again before the backups were given back, and then made anew
        shutil.rmtree(self.path)
        self.add("two", 25570)
        trash.settle(self.servers)
        self.assertEqual(self.saved(), 1)
        self.assertIn("weren't moved back", self.deleted()[0]["error"])

    def test_backups_find_a_server_that_was_renamed(self):
        with self.stop_at(2), self.assertRaises(KeyboardInterrupt):
            main.delete_instance("two")
        main.rename_instance("two", main.RenameInstanceRequest(name="other"))
        self.add("two", 25571)
        trash.settle(self.servers)
        self.assertEqual((self.saved("other"), self.saved("two"), self.deleted()), (2, 1, []))
        self.assertFalse([n for n in os.listdir(os.path.join(self.servers, "other")) if n.startswith(trash.MARKER_PREFIX)])

    def test_restoring_waits_until_a_rename_has_moved_its_backups(self):
        main.delete_instance("two")
        [entry] = self.deleted()
        self.add("two", 25570)
        real, restored = shutil.move, []
        thread = threading.Thread(target=lambda: restored.append(main.restore_deleted_server(entry["token"])))

        def move(src, dst):
            thread.start()
            thread.join(0.3)
            return real(src, dst)
        with mock.patch.object(shutil, "move", move):
            main.rename_instance("two", main.RenameInstanceRequest(name="other"))
        thread.join(10)
        self.assertEqual(restored, [{"id": "two", "name": "Two", "moved_ports": [[25570, 25571]]}])
        self.assertEqual((self.saved("other"), self.saved("two")), (1, 2))

    def test_a_backup_folder_that_is_not_connected(self):
        away = self.backup_root + "-away"
        main.delete_instance("two")
        [entry] = self.deleted()
        os.rename(self.backup_root, away)
        with self.assertRaises(HTTPException) as error:
            main.restore_deleted_server(entry["token"])
        self.assertIn("The server is back. Its backups can't be reached", error.exception.detail)
        trash.settle(self.servers)
        self.assertEqual(len(self.deleted()), 1)
        os.rename(away, self.backup_root)
        self.assertEqual(main.restore_deleted_server(entry["token"])["id"], "two")
        self.assertEqual((self.saved(), self.deleted()), (2, []))

        main.delete_instance("two")
        [entry] = self.deleted()
        os.rename(self.backup_root, away)
        with self.assertRaises(HTTPException) as error:
            main.remove_deleted_server(entry["token"])
        self.assertIn("can't be reached", error.exception.detail)
        self.assertEqual(len(self.deleted()), 1)
        # The disk is gone for good
        main.remove_deleted_server(entry["token"])
        self.assertEqual(self.deleted(), [])

    def test_nothing_is_deleted_while_the_backup_folder_is_not_connected(self):
        away = self.backup_root + "-away"
        os.rename(self.backup_root, away)
        self.assertIsNone(main.get_backups("two")["deleted_with_server"])
        self.run_docker.reset_mock()
        for permanent in (False, True):
            with self.assertRaises(HTTPException) as error:
                main.delete_instance("two", permanent=permanent)
            self.assertIn("can't be found", error.exception.detail)
        # It isn't stopped for nothing either
        self.run_docker.assert_not_called()
        self.assertEqual(self.ids(), ["one", "two"])
        os.rename(away, self.backup_root)
        main.delete_instance("two", permanent=True)
        self.assertEqual(os.listdir(self.backup_root), [])

    def test_a_backup_folder_next_to_the_servers(self):
        self.backup_root = os.path.join(self.servers, "backups")
        main.update_settings({"backupsPath": self.backup_root})
        self.assertTrue(os.path.isdir(self.backup_root))
        self.add("three", 25571)
        main.delete_instance("three")
        real = os.scandir
        # Whichever folder the disk lists first
        for reverse in (False, True):
            def scandir(path):
                found = real(path)
                return iter(sorted(found, key=lambda e: e.name, reverse=reverse)) if path == self.servers else found
            with self.subTest(reverse), mock.patch.object(trash.os, "scandir", scandir):
                main.restore_deleted_server(self.deleted()[0]["token"])
            self.assertEqual((self.saved("three"), os.listdir(self.backup_root)), (1, ["three"]))
            main.delete_instance("three")

    def test_backups_that_cannot_be_listed_are_not_forgotten(self):
        main.delete_instance("two")
        [entry] = self.deleted()
        real = os.listdir

        def listdir(path):
            if trash._BACKUPS_PREFIX in path:
                raise PermissionError(13, "Permission denied")
            return real(path)
        with mock.patch.object(os, "listdir", listdir), self.assertRaises(HTTPException) as error:
            main.restore_deleted_server(entry["token"])
        self.assertIn("Permission denied", error.exception.detail)
        self.assertEqual(len(self.deleted()), 1)

    def test_a_copy_does_not_get_the_backups(self):
        with self.stop_at(2), self.assertRaises(KeyboardInterrupt):
            main.delete_instance("two")
        with mock.patch.object(backups, "_rcon", return_value=False), mock.patch.object(main, "is_instance_idle", return_value=True):
            main.duplicate_instance("two", main.DuplicateInstanceRequest(name="a copy"))
        self.assertIn("a-copy", self.ids())
        marked = [i for i in self.ids() for name in os.listdir(os.path.join(self.servers, i)) if name.startswith(trash.MARKER_PREFIX)]
        self.assertEqual(marked, ["two"])

    def test_stopped_while_deleting(self):
        # Two backups and then the server are moved
        for step in range(3):
            with self.subTest(step):
                with self.stop_at(step), self.assertRaises(KeyboardInterrupt):
                    main.delete_instance("two")
                self.assertEqual(self.ids(), ["one", "two"])
                late = trash.time.time() + 30 * DAY
                trash.settle(self.servers, late)
                self.assertEqual((self.ids(), self.saved(), self.deleted()), (["one", "two"], 2, []))
                self.assertEqual(os.listdir(self.backup_root), ["two"])

    def test_starting_up_gives_backups_back_but_leaves_the_slow_work(self):
        main.delete_instance("one")
        with self.stop_at(2), self.assertRaises(KeyboardInterrupt):
            main.delete_instance("two")
        trash.settle(self.servers, trash.time.time() + 30 * DAY, removing=False)
        self.assertEqual((self.saved(), [e["id"] for e in self.deleted()]), (2, ["one"]))

    def test_stopped_while_restoring(self):
        for step in range(3):
            with self.subTest(step):
                main.delete_instance("two")
                [entry] = self.deleted()
                with self.stop_at(step), self.assertRaises(KeyboardInterrupt):
                    main.restore_deleted_server(entry["token"])
                self.assertEqual(len(self.deleted()), 1)
                if step == 0:
                    self.assertEqual(self.ids(), ["one"])
                    main.restore_deleted_server(entry["token"])
                else:
                    self.assertIn("weren't moved back", self.deleted()[0]["error"])
                    # Even after its time is up, they belong to the server that's back
                    trash.settle(self.servers, entry["removed_at"] + 60)
                self.assertEqual((self.ids(), self.saved(), self.deleted()), (["one", "two"], 2, []))

    def test_a_server_is_never_lost_when_undoing_a_delete_fails_too(self):
        real, broken = os.rename, []

        def rename(src, dst):
            if "snapshot" in src or broken:
                broken.append(src)
                raise OSError(5, "Input/output error")
            real(src, dst)
        with mock.patch.object(os, "rename", rename), self.assertRaises(HTTPException) as error:
            main.delete_instance("two", permanent=True)
        self.assertIn("The server is still there, but some of its backups may be in", error.exception.detail)
        self.assertEqual(self.ids(), ["one", "two"])
        self.assertIn("weren't moved back", self.deleted()[0]["error"])
        trash.settle(self.servers)
        self.assertEqual((self.saved(), self.deleted()), (2, []))

    def test_backups_that_cannot_be_moved_back_can_be_restored_again(self):
        main.delete_instance("two")
        self.add("two", 25571)
        [entry] = self.deleted()
        with self.backups_stuck(), self.assertRaises(HTTPException) as error:
            main.restore_deleted_server(entry["token"])
        self.assertIn("The server is back.", error.exception.detail)
        self.assertTrue(self.deleted()[0]["restorable"])
        self.assertEqual(main.restore_deleted_server(entry["token"])["id"], "two-1")
        self.assertEqual((self.saved("two-1"), self.saved("two"), self.deleted()), (2, 1, []))

    def test_backups_without_their_server_are_not_given_to_another(self):
        with self.stop_at(2), self.assertRaises(KeyboardInterrupt):
            main.delete_instance("two")
        shutil.rmtree(self.path)
        trash.settle(self.servers)
        [entry] = self.deleted()
        with self.assertRaises(HTTPException) as error:
            main.restore_deleted_server(entry["token"])
        self.assertIn("isn't there any more", error.exception.detail)
        self.assertEqual(self.saved(), 0)
        entry_backups = os.path.join(self.backup_root, trash._BACKUPS_PREFIX + entry["token"])
        self.assertEqual(len(backups.archives_in(entry_backups)), 2)
        main.remove_deleted_server(entry["token"])
        self.assertEqual((self.deleted(), backups.archives_in(entry_backups)), ([], []))

    def test_a_restored_backup_does_not_replace_one_with_the_same_name(self):
        with self.stop_at(2), self.assertRaises(KeyboardInterrupt):
            main.delete_instance("two")
        self.write(os.path.join(self.backup_root, "two", "backup-20260101-000000.zip"), "newer")
        trash.settle(self.servers)
        folder = os.path.join(self.backup_root, "two")
        self.assertEqual(sorted(os.listdir(folder)), ["backup-20260101-000000-1.zip", "backup-20260101-000000.zip", "snapshot-20260101-000000.zip"])
        with open(os.path.join(folder, "backup-20260101-000000.zip")) as f:
            self.assertEqual(f.read(), "newer")

    def test_backups_can_go_to_another_disk(self):
        main.delete_instance("two")
        self.backup_root = os.path.join(self.root, "other")
        os.mkdir(self.backup_root)
        real = os.rename

        def rename(src, dst):
            if trash._BACKUPS_PREFIX in src:
                raise OSError(18, "Invalid cross-device link")
            real(src, dst)
        with mock.patch.object(os, "rename", rename):
            main.restore_deleted_server(self.deleted()[0]["token"])
        self.assertEqual(len(os.listdir(os.path.join(self.root, "other", "two"))), 2)
        self.assertEqual(os.listdir(os.path.join(self.root, "backups")), [])

    def test_other_files_in_the_backup_folder_stay(self):
        notes = os.path.join(self.backup_root, "two", "notes.txt")
        self.write(notes, "mine")
        main.delete_instance("two", permanent=True)
        self.assertEqual(os.listdir(self.backup_root), ["two"])
        self.assertEqual(os.listdir(os.path.dirname(notes)), ["notes.txt"])

    def test_a_backup_folder_inside_a_server_is_refused(self):
        for server in ("one", "two"):
            self.backup_root = os.path.join(self.servers, server, "data", "all")
            with self.subTest(server), self.assertRaises(HTTPException) as error:
                main.delete_instance("two")
            self.assertIn("Choose another one in Settings", error.exception.detail)
            with self.assertRaises(HTTPException) as error:
                main.update_settings({"backupsPath": self.backup_root})
            self.assertEqual(error.exception.status_code, 400)
        self.assertEqual(self.ids(), ["one", "two"])
        # One that can't be made isn't saved
        self.write(os.path.join(self.root, "file"), "x")
        with self.assertRaises(HTTPException) as error:
            main.update_settings({"backupsPath": os.path.join(self.root, "file", "backups"), "defaultPort": "1"})
        self.assertIn("Couldn't create", error.exception.detail)
        self.assertNotIn("defaultPort", main.state_files.read(main.get_settings_path()))
        # Next to the servers is fine
        main.update_settings({"backupsPath": os.path.join(self.servers, "backups")})

    def test_backups_from_before_the_global_folder_are_counted(self):
        self.write(os.path.join(self.path, "backups", "backup-20250101-000000.zip"), "x")
        self.assertEqual(main.get_backups("two")["deleted_with_server"], {"backups": 2, "snapshots": 1})
        main.delete_instance("two")
        self.assertEqual(self.deleted()[0]["backups"], 3)

    def test_a_full_disk(self):
        full = mock.patch.object(trash, "_write", side_effect=OSError(28, "No space left on device"))
        with full, self.assertRaises(HTTPException) as error:
            main.delete_instance("two")
        self.assertIn("No space left on device", error.exception.detail)
        self.assertEqual((self.ids(), self.deleted()), (["one", "two"], []))
        main.delete_instance("two")
        [entry] = self.deleted()
        # Removing is what makes room again
        with full:
            main.remove_deleted_server(entry["token"])
        self.assertEqual(self.deleted(), [])


class PlaceTests(TrashCase):
    def test_a_restored_server_gets_a_port_that_players_can_reach(self):
        self.add("last", 25585)
        main.delete_instance("last")
        self.add("new", 25585)
        [entry] = self.deleted()
        self.assertEqual(main.restore_deleted_server(entry["token"])["moved_ports"], [[25585, 25566]])

    def test_restoring_waits_for_a_free_port(self):
        main.delete_instance("one")
        for port in range(25565, 25586):
            self.add(f"s{port}", port)
        [entry] = self.deleted()
        with self.assertRaises(HTTPException) as error:
            main.restore_deleted_server(entry["token"])
        self.assertIn("Every port from 25565 to 25585 is used", error.exception.detail)
        self.assertTrue(self.deleted()[0]["restorable"])
        shutil.rmtree(os.path.join(self.servers, "s25570"))
        self.assertEqual(main.restore_deleted_server(entry["token"]), {"id": "one", "name": "One", "moved_ports": [[25565, 25570]]})

    def test_a_server_that_is_being_created_keeps_its_name(self):
        main.delete_instance("one")
        os.mkdir(os.path.join(self.servers, "one"))
        self.assertEqual(main.restore_deleted_server(self.deleted()[0]["token"])["id"], "one-1")
        self.assertEqual(os.listdir(os.path.join(self.servers, "one")), [])

    def test_names_and_ports_are_taken_one_at_a_time(self):
        main.delete_instance("one")
        token = self.deleted()[0]["token"]
        done = threading.Event()
        with main._publishing:
            thread = threading.Thread(target=lambda: (main.restore_deleted_server(token), done.set()))
            thread.start()
            self.assertFalse(done.wait(0.2))
            self.assertEqual(self.ids(), [])
        self.assertTrue(done.wait(5))
        thread.join()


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
            trash.settle(self.servers)
        self.assertEqual(self.deleted(), [])

    def test_servers_are_removed_when_their_time_is_up(self):
        main.delete_instance("one")
        [entry] = self.deleted()
        for late, left in ((-60, 1), (60, 0)):
            with mock.patch.object(trash.time, "time", return_value=entry["removed_at"] + late):
                trash.settle(self.servers)
            self.assertEqual(len(self.deleted()), left)

    def test_one_that_is_stuck_does_not_keep_others_from_expiring(self):
        self.add("two", 25570)
        self.write(os.path.join(self.servers, "two", "data", "stuck"), "x")
        main.delete_instance("two")
        main.delete_instance("one")
        late = self.deleted()[0]["removed_at"] + 60
        with self.stuck("stuck"), mock.patch.object(trash.time, "time", return_value=late):
            trash.settle(self.servers)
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
