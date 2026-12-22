import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from backend import main, modpacks, state_files

BACKUPS = {"enabled": True, "interval_hours": 6}


class StateFileCase(unittest.TestCase):
    def setUp(self):
        self.servers = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.object(main, "SERVERS_DIR", self.servers))
        self.log = self.enterContext(mock.patch.object(state_files, "print", create=True))
        self.server = self.make_server("one")
        self.meta_path = main.instance_meta_path(self.server)
        self.settings_path = main.get_settings_path()

    def make_server(self, name, **meta):
        path = os.path.join(self.servers, name)
        os.makedirs(path)
        if meta:
            main.save_instance_meta(path, meta)
        return path

    def cut_short(self, path):
        with open(path, "r+", encoding="utf-8") as f:
            text = f.read()
            f.truncate(len(text) // 2)
        return text[:len(text) // 2]

    def kept(self, path):
        folder, name = os.path.split(path)
        return sorted(os.path.join(folder, f) for f in os.listdir(folder) if f.startswith(name + ".damaged-"))

    def text(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def logged(self):
        return [call.args[0] for call in self.log.call_args_list]


class DamagedFileTests(StateFileCase):
    def test_cut_short_metadata_is_kept_and_reported_when_saved_again(self):
        main.save_instance_meta(self.server, {"group": "Friends", "backups": BACKUPS})
        damaged = self.cut_short(self.meta_path)

        self.assertEqual(main.get_instance_meta(self.server), {"group": "No group"})
        self.assertEqual(self.text(self.meta_path), damaged, "reading must not touch the file")
        self.assertEqual(self.kept(self.meta_path), [])

        main.save_instance_meta(self.server, {"last_crash": None})
        [copy] = self.kept(self.meta_path)
        self.assertEqual(self.text(copy), damaged)
        self.assertEqual(json.loads(self.text(self.meta_path)), {"group": "No group", "last_crash": None})
        self.assertIn(copy, self.logged()[-1])

        main.save_instance_meta(self.server, {"group": "Friends"})
        self.assertEqual(self.kept(self.meta_path), [copy])

    def test_cut_short_settings_are_kept_when_saved_again(self):
        main.update_settings({"backupsPath": os.path.abspath(self.servers), "layout": "console"})
        damaged = self.cut_short(self.settings_path)
        self.assertEqual(main.get_settings(), main.DEFAULT_SETTINGS)
        main.update_settings({"layout": "instance"})
        [copy] = self.kept(self.settings_path)
        self.assertEqual(self.text(copy), damaged)
        self.assertEqual(json.loads(self.text(self.settings_path)), {"layout": "instance"})

    def test_other_kinds_of_damage(self):
        for content in (b"", b"\0" * 40, b"\xff\xfe{}", b"[]", b"null", b"[" * 100_000):
            with self.subTest(content=content[:10]):
                with open(self.meta_path, "wb") as f:
                    f.write(content)
                before = self.kept(self.meta_path)
                self.assertEqual(main.get_instance_meta(self.server), {"group": "No group"})
                main.save_instance_meta(self.server, {"a": 1})
                [copy] = set(self.kept(self.meta_path)) - set(before)
                with open(copy, "rb") as f:
                    self.assertEqual(f.read(), content)
                self.assertEqual(main.get_instance_meta(self.server), {"group": "No group", "a": 1})

    def test_a_damaged_file_is_reported_once(self):
        main.save_instance_meta(self.server, {"backups": BACKUPS})
        self.cut_short(self.meta_path)
        for _ in range(5):
            main.get_instance_meta(self.server)
        self.assertEqual(len([line for line in self.logged() if self.meta_path in line]), 1)

    def test_a_missing_file_is_not_damage(self):
        self.assertEqual(main.get_instance_meta(self.server), {"group": "No group"})
        self.assertEqual(main.get_settings(), main.DEFAULT_SETTINGS)
        main.save_instance_meta(self.server, {"a": 1})
        self.assertEqual(self.kept(self.meta_path), [])
        self.log.assert_not_called()

    def test_a_file_that_cannot_be_opened_is_not_replaced(self):
        main.save_instance_meta(self.server, {"backups": BACKUPS})
        before = self.text(self.meta_path)
        with mock.patch.object(state_files, "open", side_effect=PermissionError("no"), create=True):
            self.assertEqual(main.get_instance_meta(self.server), {"group": "No group"})
            with self.assertRaises(PermissionError):
                main.save_instance_meta(self.server, {"a": 1})
        self.assertEqual(self.text(self.meta_path), before)

    def test_nothing_is_replaced_if_the_damaged_file_cannot_be_kept(self):
        main.save_instance_meta(self.server, {"backups": BACKUPS})
        damaged = self.cut_short(self.meta_path)
        with mock.patch.object(state_files.shutil, "copy2", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                main.save_instance_meta(self.server, {"a": 1})
        self.assertEqual(self.text(self.meta_path), damaged)


class InterruptedSaveTests(StateFileCase):
    def assert_save_keeps_previous(self, path, save):
        before = self.text(path)

        def half_written(data, f, **_):
            f.write('{"group": "Fr')
            raise OSError("disk full")

        with mock.patch.object(state_files.json, "dump", half_written), self.assertRaises(OSError):
            save()
        self.assertEqual(self.text(path), before)
        self.assertEqual([f for f in os.listdir(os.path.dirname(path)) if f.endswith(".tmp")], [])

    def test_metadata(self):
        main.save_instance_meta(self.server, {"backups": BACKUPS})
        self.assert_save_keeps_previous(self.meta_path, lambda: main.save_instance_meta(self.server, {"a": 1}))

    def test_settings(self):
        main.update_settings({"layout": "console"})
        self.assert_save_keeps_previous(self.settings_path, lambda: main.update_settings({"layout": "instance"}))

    def test_modpack_mod_list(self):
        modpacks.save(self.server, "pack", "v1", [])
        self.assert_save_keeps_previous(os.path.join(self.server, modpacks.INDEX_FILENAME),
                                        lambda: modpacks.save(self.server, "pack", "v2", []))

    @unittest.skipUnless(os.name == "posix", "needs file modes")
    def test_new_files_are_private_and_existing_ones_keep_their_mode(self):
        mode = lambda: os.stat(self.meta_path).st_mode & 0o777
        main.save_instance_meta(self.server, {"a": 1})
        self.assertEqual(mode(), 0o600)
        os.chmod(self.meta_path, 0o640)
        main.save_instance_meta(self.server, {"a": 2})
        self.assertEqual(mode(), 0o640)

    @unittest.skipUnless(os.name == "posix", "needs SIGKILL")
    def test_killing_isopod_mid_save(self):
        main.save_instance_meta(self.server, {"backups": BACKUPS})
        code = ("import sys\nfrom backend import state_files\nn = 0\n"
                "while True:\n    n += 1\n"
                "    state_files.update(sys.argv[1], lambda m: {**m, 'n': n, 'pad': 'x' * 200_000})\n"
                "    n == 1 and print('go', flush=True)\n")
        for _ in range(5):
            process = subprocess.Popen([sys.executable, "-c", code, self.meta_path], stdout=subprocess.PIPE)
            self.assertEqual(process.stdout.readline(), b"go\n")
            threading.Event().wait(0.1)
            process.send_signal(signal.SIGKILL)
            process.communicate()
            self.assertEqual(process.returncode, -signal.SIGKILL)
            self.assertEqual(json.loads(self.text(self.meta_path))["backups"], BACKUPS)


class ConcurrentSaveTests(StateFileCase):
    def test_curseforge_records_saved_at_once_are_all_kept(self):
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda n: main.record_cf_file(self.server, str(n), {"file": f"{n}.jar"}), range(40)))
        self.assertEqual(set(main.cf_installed_files(self.server)), {str(n) for n in range(40)})
        main.record_cf_file(self.server, "3", None)
        self.assertNotIn("3", main.cf_installed_files(self.server))
        self.assertEqual(len(main.cf_installed_files(self.server)), 39)

    def change_during(self, action, changes):
        """Save `changes` between the moment `action` reads the metadata and the moment it saves."""
        real, once = main.get_instance_meta, []

        def read_then_other_save(path):
            meta = real(path)
            if not once:
                once.append(True)
                main.save_instance_meta(path, changes)
            return meta

        with mock.patch.object(main, "get_instance_meta", read_then_other_save):
            return action()

    def test_group_changes_keep_what_was_saved_meanwhile(self):
        main.save_instance_meta(self.server, {"group": "Friends", "backups": {"enabled": False}})
        result = self.change_during(
            lambda: main.rename_group("Friends", main.RenameGroupRequest(new_name="Family")), {"backups": BACKUPS})
        self.assertEqual(result["count"], 1)
        self.assertEqual(main.get_instance_meta(self.server), {"group": "Family", "backups": BACKUPS})

        self.change_during(lambda: main.delete_group("Family"), {"backups": {"enabled": False}})
        self.assertEqual(main.get_instance_meta(self.server), {"group": "No group", "backups": {"enabled": False}})

    def test_a_server_moved_meanwhile_stays_in_its_new_group(self):
        main.save_instance_meta(self.server, {"group": "Friends"})
        result = self.change_during(lambda: main.delete_group("Friends"), {"group": "Work"})
        self.assertEqual(result["count"], 0)
        self.assertEqual(main.get_instance_meta(self.server)["group"], "Work")

    def test_a_newer_snapshot_offer_is_not_cleared(self):
        older, newer = {"name": "a.zip", "changed": 1}, {"name": "a.zip", "changed": 2}
        main.save_instance_meta(self.server, {"pending_snapshot": older})
        # The snapshot file is gone, so the older offer is dropped
        self.assertIsNone(self.change_during(
            lambda: main.current_pending_snapshot(self.server, [], False), {"pending_snapshot": newer}))
        self.assertEqual(main.get_instance_meta(self.server)["pending_snapshot"], newer)
        self.change_during(lambda: main.clear_pending_snapshot(self.server, "a.zip"), {"pending_snapshot": older})
        self.assertEqual(main.get_instance_meta(self.server)["pending_snapshot"], older)
        main.clear_pending_snapshot(self.server, "a.zip")
        self.assertIsNone(main.get_instance_meta(self.server)["pending_snapshot"])

    def test_a_retry_does_not_erase_a_removal_that_failed_meanwhile(self):
        os.makedirs(os.path.join(self.server, "data"))
        with open(os.path.join(self.server, "docker-compose.yml"), "w") as f:
            f.write("services: {mc: {image: itzg/minecraft-server, environment: {TYPE: PAPER}}}\n")
        alex = main.WhitelistUser(name="Alex", uuid="00000000-0000-0000-0000-000000000001", level=4, is_op=True)
        retrying, removed = threading.Event(), threading.Event()

        def rcon(path, command):
            if threading.current_thread().name == "retry":
                retrying.set()
                removed.wait(0.5)
                return True, "Opped Alex"
            if command.startswith("deop"):
                return False, "timed out"
            return True, "ok"

        with mock.patch.object(main, "probe_instance_running", return_value=(True, None)), \
                mock.patch.object(main.players, "rcon", side_effect=rcon):
            main.update_instance_users("one", [alex], whitelist_enabled=False)
            retry = threading.Thread(target=main.reconcile_instance_users_sync, args=("one",), name="retry")
            retry.start()
            self.assertTrue(retrying.wait(5))
            main.update_instance_users("one", [], whitelist_enabled=False)
            removed.set()
            retry.join(10)
        pending = main.get_instance_meta(self.server)[main.user_sync.META_KEY]
        self.assertEqual(pending["removed_op_names"], ["Alex"])


class StopWithUnsavableMetadataTests(StateFileCase):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(main, "save_instance_meta", side_effect=PermissionError("no")))
        self.enterContext(mock.patch.object(main, "repair_compose_service"))
        self.run_command = self.enterContext(mock.patch.object(
            main.server_operations, "run", return_value=mock.Mock(returncode=0, stdout="", stderr="")))

    def test_force_kill(self):
        self.assertEqual(main.kill_instance("one"), {"message": "Killed"})
        self.assertIn("kill", self.run_command.call_args.args[0])

    def test_crash_loop(self):
        main._halt_crash_loop(self.server, main.time.time(), {"crash_loop_halted": {}})
        self.assertIn("stop", self.run_command.call_args.args[0])


class ExportTests(unittest.TestCase):
    def test_leftovers(self):
        for name in ("isopod-meta.json.damaged-20261222-101500", ".isopod-meta.json.ab12.tmp"):
            self.assertTrue(state_files.is_leftover(name))
        for name in ("isopod-meta.json", "docker-compose.yml", "icon.png", ".env"):
            self.assertFalse(state_files.is_leftover(name))


if __name__ == "__main__":
    unittest.main()
