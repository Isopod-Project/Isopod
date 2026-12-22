"""Links a server plants in its data folder never lead Isopod to files outside it.

Run from the repo root: python -m unittest discover backend/tests
"""
import io
import json
import os
import subprocess
import tempfile
import unittest
import zipfile
from unittest import mock

from fastapi import HTTPException

from backend import backups, bedrock, bedrock_addons, bedrock_users, instance_compose, main, players, rollback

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
        new = os.path.join(self.servers, main.duplicate_instance("inst", main.DuplicateInstanceRequest(name="copy"))["id"])
        copied = os.stat(os.path.join(new, "data", "run.sh"))
        self.assertEqual((copied.st_mode & 0o777, copied.st_mtime), (0o755, 1_000_000_000))
        self.assertTrue(os.path.isdir(os.path.join(new, "data", "empty")))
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


if __name__ == "__main__":
    unittest.main()
