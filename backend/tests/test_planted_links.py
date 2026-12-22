"""Links a server plants in its data folder never lead Isopod to files outside it.

Run from the repo root: python -m unittest discover backend/tests
"""
import errno
import io
import json
import os
import socket
import subprocess
import tempfile
import unittest
import zipfile
from unittest import mock

from fastapi import HTTPException

from backend import backups, bedrock, bedrock_addons, bedrock_users, crashes, instance_compose, main, players, rollback, safe_files

SECRET = '[{"name": "SECRET"}]'


class PlantedLinksTestCase(unittest.TestCase):
    """servers/inst is the attacker's server. servers/.secret.json and servers/victim are off limits to it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.servers = os.path.join(os.path.realpath(tmp.name), "servers")
        self.inst = os.path.join(self.servers, "inst")
        self.data = os.path.join(self.inst, "data")
        self.victim = os.path.join(self.servers, "victim")
        self.secret = os.path.join(self.servers, ".secret.json")
        os.makedirs(os.path.join(self.data, "world"))
        os.makedirs(os.path.join(self.victim, "world"))
        self.write(self.secret, SECRET)
        self.write(os.path.join(self.victim, "world", "level.dat"), "SECRET world")
        self.write(os.path.join(self.data, "world", "level.dat"), "level")
        self.set_type("PAPER")
        for patcher in (
            mock.patch.object(main, "SERVERS_DIR", self.servers),
            mock.patch.object(main, "get_instance_path", side_effect=lambda i: os.path.join(self.servers, i)),
            mock.patch.object(main, "get_minecraft_uuid", return_value="u"),
            mock.patch.object(subprocess, "run", side_effect=lambda c, **k: subprocess.CompletedProcess(c, 1, "", "")),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def set_type(self, kind):
        instance_compose.write_yaml(os.path.join(self.inst, "docker-compose.yml"), {"services": {"mc": {
            "image": "itzg/minecraft-server", "ports": ["25565:25565"], "environment": {"TYPE": kind},
            "volumes": ["./data:/data"]}}})

    def write(self, path, text):
        with open(path, "w") as f:
            f.write(text)

    def read(self, path):
        with open(path) as f:
            return f.read()

    def link(self, target, *parts):
        path = os.path.join(self.data, *parts)
        os.symlink(target, path)
        return path

    def assert_secret_untouched(self):
        self.assertEqual(self.read(self.secret), SECRET)

    def assert_no_secret_in(self, zip_path):
        with zipfile.ZipFile(zip_path) as z:
            for name in z.namelist():
                self.assertNotIn(b"SECRET", z.read(name), name)
            return z.namelist()


class ReadTests(PlantedLinksTestCase):
    def setUp(self):
        super().setUp()
        self.link(self.secret, "world", "stolen.dat")
        self.link(os.path.join(self.inst, "docker-compose.yml"), "world", "compose.dat")
        self.link(os.path.join(self.victim, "world"), "world2")
        self.link(self.secret, "server.properties")
        self.link("/data/nowhere", "world", "container-link")
        self.link("level.dat", "world", "own-link.dat")

    def test_duplicate_copies_links_as_links(self):
        new = os.path.join(self.servers, main.duplicate_instance("inst", main.DuplicateInstanceRequest(name="copy"))["id"])
        self.assertTrue(os.path.islink(os.path.join(new, "data", "world", "stolen.dat")))
        self.assertTrue(os.path.islink(os.path.join(new, "data", "world2")))
        self.assertEqual(self.read(os.path.join(new, "data", "world", "own-link.dat")), "level")

    def test_duplicate_keeps_files_modes_and_times_but_not_backups(self):
        script = os.path.join(self.data, "run.sh")
        self.write(script, "hi")
        os.chmod(script, 0o755)
        os.utime(script, (1_000_000_000, 1_000_000_000))
        os.makedirs(os.path.join(self.inst, "backups"))
        os.makedirs(os.path.join(self.data, "empty"))
        os.chmod(os.path.join(self.data, "empty"), 0o2750)
        new = os.path.join(self.servers, main.duplicate_instance("inst", main.DuplicateInstanceRequest(name="copy"))["id"])
        copied = os.stat(os.path.join(new, "data", "run.sh"))
        self.assertEqual((copied.st_mode & 0o777, copied.st_mtime), (0o755, 1_000_000_000))
        self.assertEqual(os.stat(os.path.join(new, "data", "empty")).st_mode & 0o7777, 0o2750)
        self.assertFalse(os.path.exists(os.path.join(new, "backups")))

    def test_export_leaves_out_what_links_lead_to(self):
        response = main.export_instance("inst")
        self.addCleanup(os.remove, response.path)
        names = self.assert_no_secret_in(response.path)
        self.assertIn("data/world/level.dat", names)
        self.assertIn("data/world/own-link.dat", names)
        self.assertNotIn("data/world/compose.dat", names)

    def test_backup_and_snapshot_leave_out_what_links_lead_to(self):
        for archive in (backups.create_backup(self.inst), backups.create_snapshot(self.inst, "test")):
            names = self.assert_no_secret_in(os.path.join(self.inst, "backups", archive["name"]))
            self.assertTrue(any(n.endswith("world/level.dat") for n in names), names)
            self.assertFalse(any("world2" in n or n.endswith("compose.dat") for n in names), names)

    def test_snapshot_leaves_out_a_linked_mods_folder(self):
        self.write(os.path.join(self.victim, "x.jar"), "SECRET")
        self.link(self.victim, "mods")
        snapshot = backups.create_snapshot(self.inst, "test")
        self.assert_no_secret_in(os.path.join(self.inst, "backups", snapshot["name"]))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs named pipes")
    def test_named_pipe_does_not_hang(self):
        os.mkfifo(os.path.join(self.data, "world", "pipe"))
        backups.create_backup(self.inst)
        main.duplicate_instance("inst", main.DuplicateInstanceRequest(name="copy"))

    @unittest.skipUnless(hasattr(socket, "AF_UNIX"), "needs Unix sockets")
    def test_socket_is_left_out(self):
        with socket.socket(socket.AF_UNIX) as s:
            s.bind(os.path.join(self.data, "world", "sock"))
            backups.create_backup(self.inst)
            new = main.duplicate_instance("inst", main.DuplicateInstanceRequest(name="copy"))["id"]
        self.assertFalse(os.path.lexists(os.path.join(self.servers, new, "data", "world", "sock")))

    def test_unreadable_folder_fails_instead_of_leaving_it_out(self):
        real = os.scandir

        def scandir(path="."):
            if str(path).endswith("world"):
                raise OSError(errno.EIO, "I/O error")
            return real(path)

        with mock.patch.object(os, "scandir", side_effect=scandir):
            with self.assertRaises(HTTPException):
                main.duplicate_instance("inst", main.DuplicateInstanceRequest(name="copy"))
            with self.assertRaises(OSError):
                backups.create_backup(self.inst)
            with self.assertRaises(HTTPException):
                main.export_instance("inst")
        self.assertEqual(sorted(os.listdir(self.servers)), [".secret.json", "inst", "victim"])
        self.assertEqual(os.listdir(os.path.join(self.inst, "backups")), [])

    def test_file_deleted_while_copying_is_left_out(self):
        gone = os.path.join(self.data, "world", "temp.dat")
        for run in (lambda: backups.create_backup(self.inst),
                    lambda: main.duplicate_instance("inst", main.DuplicateInstanceRequest(name="copy"))):
            self.write(gone, "x")
            real = safe_files._open_beneath

            def beneath(root, rel):
                if rel.endswith("level.dat") and os.path.exists(gone):
                    os.remove(gone)
                return real(root, rel)

            # level.dat is listed with temp.dat, so whichever comes first, nothing may fail
            with mock.patch.object(safe_files, "_open_beneath", side_effect=beneath):
                run()

    def test_folder_swapped_for_a_link_while_copying(self):
        """The server swaps a folder for a link after it was listed and before its files are opened."""
        for run in (lambda: zipfile.ZipFile(os.path.join(self.inst, "backups", backups.create_backup(self.inst)["name"])).close(),
                    lambda: main.duplicate_instance("inst", main.DuplicateInstanceRequest(name="copy"))):
            world, aside = os.path.join(self.data, "world"), os.path.join(self.data, "aside")
            real = safe_files._open_beneath

            def beneath(root, rel):
                if not os.path.exists(aside):
                    os.rename(world, aside)
                    os.symlink(os.path.join(self.victim, "world"), world)
                return real(root, rel)

            os.remove(os.path.join(self.data, "server.properties")) if os.path.lexists(os.path.join(self.data, "server.properties")) else None
            with mock.patch.object(safe_files, "_open_beneath", side_effect=beneath):
                run()
            os.remove(world)
            os.rename(aside, world)
        for root, _dirs, files in os.walk(self.servers):
            for name in files:
                path = os.path.join(root, name)
                if path.startswith(self.victim) or path == self.secret or os.path.islink(path):
                    continue
                if name.endswith(".zip"):
                    self.assert_no_secret_in(path)
                else:
                    self.assertNotIn("SECRET", self.read(path), path)

    def test_no_descriptors_leak(self):
        if not os.path.isdir("/proc/self/fd"):
            self.skipTest("needs /proc")
        before = len(os.listdir("/proc/self/fd"))
        for _ in range(50):
            backups.create_backup(self.inst)
            safe_files.write_json(os.path.join(self.data, "a", "b", "c.json"), {}, root=self.data)
            with self.assertRaises(OSError):
                safe_files.open_file(os.path.join(self.data, "server.properties"))
        self.assertEqual(len(os.listdir("/proc/self/fd")), before)

    def test_backup_restores_a_large_tree_unchanged(self):
        blob = os.urandom(3_000_000)
        with open(os.path.join(self.data, "world", "r.0.0.mca"), "wb") as f:
            f.write(blob)
        name = backups.create_backup(self.inst)["name"]
        self.write(os.path.join(self.data, "world", "r.0.0.mca"), "broken")
        backups.restore_backup(self.inst, name)
        with open(os.path.join(self.data, "world", "r.0.0.mca"), "rb") as f:
            self.assertEqual(f.read(), blob)


class WriteTests(PlantedLinksTestCase):
    @unittest.skipUnless(os.open in os.supports_dir_fd, "needs dir_fd")
    def test_folder_swapped_for_a_link_while_writing(self):
        """The server swaps the world folder right before the new file takes its place."""
        level = os.path.join(self.data, "worlds", "W")
        os.makedirs(level)
        real = os.replace

        def swap(*args, **kwargs):
            os.rename(level, level + "-aside")
            os.symlink(self.victim, level)
            return real(*args, **kwargs)

        with mock.patch.object(os, "replace", side_effect=swap):
            bedrock_addons.write_world_packs(self.data, "W", "behavior", [{"pack_id": "x"}])
        self.assertEqual(os.listdir(self.victim), ["world"])
        self.assertEqual(os.listdir(level + "-aside"), ["world_behavior_packs.json"])

    @unittest.skipUnless(os.open in os.supports_dir_fd, "needs dir_fd")
    def test_folder_swapped_while_its_path_is_checked(self):
        """Whatever a path resolves to is checked itself, however often the server swaps it."""
        level = os.path.join(self.data, "worlds")
        os.makedirs(level)
        real, seen = os.path.realpath, []

        def realpath(path, **kwargs):
            result = real(path, **kwargs)
            if path == level:
                seen.append(path)
                return result if len(seen) == 1 else self.victim
            return result

        with mock.patch.object(os.path, "realpath", side_effect=realpath):
            for _ in range(3):
                try:
                    safe_files.write_text(os.path.join(level, "x.json"), "x", root=self.data)
                except safe_files.UnsafePathError:
                    pass
        self.assertEqual(os.listdir(self.victim), ["world"])
        for rel in ("../victim/world/level.dat", "world/../../../victim/world/level.dat", "/etc/passwd"):
            with self.assertRaises(safe_files.UnsafePathError):
                safe_files._open_beneath(self.data, rel)

    def test_linked_text_files_are_not_read(self):
        pack = os.path.join(self.data, "behavior_packs", "p")
        os.makedirs(os.path.join(pack, "texts"))
        self.write(os.path.join(pack, "manifest.json"), json.dumps({
            "format_version": 2, "header": {"name": "pack.name", "uuid": "11111111-1111-1111-1111-111111111111", "version": [1, 0, 0]},
            "modules": [{"type": "data", "uuid": "21111111-1111-1111-1111-111111111111", "version": [1, 0, 0]}]}))
        source = os.path.join(self.victim, "text")
        self.write(source, "pack.name=SECRET\nlevel-name=SECRET\nmax-players=77\n")
        os.symlink(source, os.path.join(pack, "texts", "en_US.lang"))
        self.link(source, "server.properties")
        listed = bedrock_addons.list_addons(self.data)
        self.assertNotIn("SECRET", json.dumps(listed))
        self.assertEqual(listed["addons"][0]["name"], "pack.name")
        self.assertNotEqual(bedrock.read_max_players(self.data), 77)
        for folder, name in (("logs", "latest.log"), ("crash-reports", "crash.txt")):
            os.makedirs(os.path.join(self.data, folder))
            self.write(source, crashes.HEAP_OOM)
            self.link(source, folder, name)
        self.assertFalse(crashes.heap_exhausted(self.inst))
        self.assertIsNone(crashes.latest_crash_report(self.inst))

    def test_linked_world_packs_file_is_an_addon_error(self):
        level = os.path.join(self.data, "worlds", "W")
        os.makedirs(level)
        os.symlink(self.secret, os.path.join(level, "world_behavior_packs.json"))
        with self.assertRaises(bedrock_addons.AddonError):
            bedrock_addons.read_world_packs(self.data, "W", "behavior")

    def test_saving_java_players_replaces_the_links(self):
        paths = [self.link(self.secret, n) for n in ("users.json", "whitelist.json", "ops.json")]
        main.update_instance_users("inst", [main.WhitelistUser(name="Steve", is_op=True, level=4)])
        self.assert_secret_untouched()
        for path in paths:
            self.assertFalse(os.path.islink(path))
            self.assertEqual([e["name"] for e in json.loads(self.read(path))], ["Steve"])

    def test_starting_replaces_the_links(self):
        self.write(os.path.join(self.data, "users.json"), '[{"name": "Steve", "uuid": "u", "whitelisted": true}]')
        for name in ("whitelist.json", "ops.json"):
            self.link(self.secret, name)
        main.reconcile_user_files_for_start("inst", self.inst, {"TYPE": "PAPER"})
        self.assert_secret_untouched()
        self.assertNotIn("SECRET", self.read(os.path.join(self.data, "ops.json")))

    def test_bedrock_access_files(self):
        for name in ("allowlist.json", "permissions.json"):
            self.link(self.secret, name)
        bedrock_users.write_access_files(self.data, [], [])
        self.assert_secret_untouched()

    def test_unban_refuses_a_link(self):
        self.link(self.secret, "banned-players.json")
        self.assertFalse(players.remove_ban(self.data, "SECRET"))
        self.assertEqual(players.read_bans(self.data), [])
        self.assert_secret_untouched()

    def test_linked_mods_folder_is_refused(self):
        for kind, folder in (("PAPER", "plugins"), ("FABRIC", "mods")):
            self.set_type(kind)
            self.link(self.victim, folder)
            with self.assertRaises(HTTPException) as caught:
                main.get_instance_mods_dir("inst")
            self.assertEqual(caught.exception.status_code, 403)

    def test_cross_play_cleanup_ignores_a_linked_folder(self):
        jar = os.path.join(self.victim, "geyser.jar")
        self.write(jar, "x")
        self.link(self.victim, "plugins")
        self.assertEqual(bedrock.remove_crossplay_jars(self.data), [])
        self.assertTrue(os.path.exists(jar))

    def test_rollback_does_not_write_through_its_temporary_name(self):
        mods = os.path.join(self.data, "mods")
        os.makedirs(mods)
        self.link(self.secret, "mods", "a.jar.isopod-rollback")
        rollback.swap_jars(mods, [{"id": "a", "previous_file": "a.jar"}], {}, {"a": b"jar"})
        self.assert_secret_untouched()
        self.assertEqual(self.read(os.path.join(mods, "a.jar")), "jar")

    def test_bedrock_world_and_pack_folders(self):
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("manifest.json", json.dumps({
                "format_version": 2, "header": {"name": "P", "uuid": "11111111-1111-1111-1111-111111111111", "version": [1, 0, 0]},
                "modules": [{"type": "data", "uuid": "21111111-1111-1111-1111-111111111111", "version": [1, 0, 0]}]}))
        path = os.path.join(self.servers, "p.mcpack")
        with open(path, "wb") as f:
            f.write(archive.getvalue())
        for folder in ("behavior_packs", "worlds"):
            planted = self.link(self.victim, folder)
            before = sorted(os.listdir(self.victim))
            with self.assertRaises(bedrock_addons.AddonError):
                bedrock_addons.install_addon(self.data, path, "p.mcpack")
            self.assertEqual(sorted(os.listdir(self.victim)), before)
            os.remove(planted)
        bedrock_addons.install_addon(self.data, path, "p.mcpack")
        self.assertEqual(len(bedrock_addons.list_addons(self.data)["addons"]), 1)

    @unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() == 0, "needs root")
    def test_new_and_replaced_files_stay_owned_by_the_server(self):
        os.chown(self.data, 1000, 1000)
        for _ in range(2):
            main.update_instance_users("inst", [main.WhitelistUser(name="Steve")])
            st = os.stat(os.path.join(self.data, "whitelist.json"))
            self.assertEqual((st.st_uid, st.st_gid, st.st_mode & 0o777), (1000, 1000, 0o644))
        bedrock_addons.write_world_packs(self.data, "W", "behavior", [])
        for parts in (("worlds",), ("worlds", "W"), ("worlds", "W", "world_behavior_packs.json")):
            self.assertEqual(os.stat(os.path.join(self.data, *parts)).st_uid, 1000)


if __name__ == "__main__":
    unittest.main()
