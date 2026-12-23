"""Servers are called what was typed, whatever their folder is called (#332)."""
import asyncio
import contextlib
import io
import json
import os
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

import yaml
from fastapi import HTTPException, UploadFile

from backend import main
from backend.tests.test_server_operations import SERVICE, ServerCase

NAME = "McDonald's SMP (1.21)"
SLUG = "mcdonald-s-smp-1-21"


class ServerNameTests(ServerCase):
    def setUp(self):
        super().setUp()
        self.port = 25565
        self.enterContext(mock.patch.object(main.instance_compose, "uses_host_docker", return_value=False))
        self.enterContext(mock.patch.object(main.backups, "backups_dir", side_effect=lambda path: os.path.join(path, "backups")))

    def names(self):
        return {i.id: i.name for i in main.list_instances()}

    def env(self, slug):
        with open(os.path.join(main.get_instance_path(slug), "docker-compose.yml")) as f:
            return main.env_as_dict(yaml.safe_load(f)["services"]["mc"]["environment"])

    def create(self, name, **more):
        self.port += 1
        return asyncio.run(main.create_instance(main.CreateInstanceRequest(
            name=name, template="PAPER", port=self.port, eula_accepted=True, **more)))["id"]

    def rename(self, slug, name):
        return main.rename_instance(slug, main.RenameInstanceRequest(name=name))["id"]

    def import_zip(self, entries, filename="export.zip", name=None):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for path, content in entries.items():
                z.writestr(path, content)
        buf.seek(0)
        fields = dict.fromkeys(("port", "difficulty", "gamemode", "seed", "level_type", "generate_structures", "memory", "group"))
        return asyncio.run(main.import_instance(
            file=UploadFile(file=buf, filename=filename), name=name, eula_accepted="true", **fields))["id"]

    def test_older_servers_keep_the_name_they_had(self):
        self.add_server("my-old-smp")
        self.assertEqual(self.names(), {"one": "One", "my-old-smp": "My Old Smp"})

    def test_create_keeps_the_name(self):
        for template, port in (("PAPER", 25570), ("BEDROCK", 19132)):
            with self.subTest(template=template):
                slug = asyncio.run(main.create_instance(main.CreateInstanceRequest(
                    name=f"  {NAME} {template} ", template=template, port=port, eula_accepted=True, group="Friends")))["id"]
                self.assertEqual(slug, f"{SLUG}-{template.lower()}")
                self.assertEqual(self.names()[slug], f"{NAME} {template}")
                self.assertEqual(main.get_instance_meta(os.path.join(self.folder, slug))["group"], "Friends")

    def test_rename_moves_the_folder_and_keeps_the_name(self):
        self.assertEqual(self.rename("one", NAME), SLUG)
        self.assertEqual(self.names(), {SLUG: NAME})

    def test_changing_only_capitals_or_punctuation_leaves_the_folder(self):
        slug = self.create("smp")
        inode = os.stat(os.path.join(self.folder, slug)).st_ino
        for name in ("SMP", "SMP!", "(Smp)"):
            with self.subTest(name=name):
                self.assertEqual(self.rename(slug, name), slug)
                self.assertEqual(self.names()[slug], name)
                self.assertEqual(self.env(slug)["MOTD"], f"{name} Hosted by Isopod")
        self.assertEqual(os.stat(os.path.join(self.folder, slug)).st_ino, inode)

    def test_a_running_server_is_not_renamed(self):
        self.docker.containers.list.return_value = [mock.Mock(status="running", labels={"com.docker.compose.project.working_dir": self.path})]
        for name in ("ONE", "Two"):
            with self.subTest(name=name), self.assertRaises(HTTPException) as refused:
                self.rename("one", name)
            self.assertEqual(refused.exception.status_code, 409)
            self.assertEqual(self.names(), {"one": "One"})

    def test_a_message_changed_by_hand_survives_a_rename_and_a_copy(self):
        slug = self.create("smp", properties={"MOTD": "Welcome!"})
        self.rename(slug, "SMP")
        copy = main.duplicate_instance(slug, main.DuplicateInstanceRequest())["id"]
        self.assertEqual((self.env(slug)["MOTD"], self.env(copy)["MOTD"]), ("Welcome!", "Welcome!"))

    def test_duplicate_keeps_the_name_and_numbers_one_that_is_taken(self):
        slug = self.create(NAME)
        copy = main.duplicate_instance(slug, main.DuplicateInstanceRequest())["id"]
        self.assertEqual(self.names()[copy], f"Copy of {NAME}")
        copy = main.duplicate_instance(slug, main.DuplicateInstanceRequest(name=NAME))["id"]
        self.assertEqual((copy, self.names()[copy]), (f"{SLUG}-1", f"{NAME} 1"))

    def test_import_keeps_the_typed_name_or_the_one_in_the_export(self):
        export = {"docker-compose.yml": yaml.dump({"services": {"mc": SERVICE}}), "isopod-meta.json": json.dumps({"name": NAME, "group": "Friends"})}
        typed = self.import_zip(export, name="Bob's SMP")
        self.assertEqual(self.names()[typed], "Bob's SMP")
        own = self.import_zip(export)
        self.assertEqual((own, self.names()[own]), ("export", NAME))
        again = self.import_zip(export)
        self.assertEqual((again, self.names()[again]), ("export-1", f"{NAME} 1"))
        world = self.import_zip({"level.dat": b"x"}, filename="Bob's World.zip")
        self.assertEqual((world, self.names()[world]), ("bob-s-world", "Bob's World"))

    def test_names_in_an_export_are_not_trusted(self):
        for name, expected in (([1], "Server"), ({"a": 1}, "Server"), ("", "Server"), ("a\nb\u202e", "a b"), ("x" * 500, "x" * 100), ("\ud800hi", "hi")):
            with self.subTest(name=name):
                slug = self.import_zip({"docker-compose.yml": yaml.dump({"services": {"mc": SERVICE}}),
                                        "isopod-meta.json": json.dumps({"name": name})}, filename="Server.zip")
                self.assertEqual(self.names()[slug].removesuffix(slug.removeprefix("server").replace("-", " ")), expected)

    def test_names_that_are_too_long_are_refused(self):
        for work in (lambda: self.create("x" * 101), lambda: self.rename("one", "x" * 101),
                     lambda: main.duplicate_instance("one", main.DuplicateInstanceRequest(name="x" * 101))):
            with self.assertRaises(HTTPException) as refused:
                work()
            self.assertEqual(refused.exception.status_code, 400)
        self.assertEqual(self.names(), {"one": "One"})

    def test_deleted_servers_keep_their_name(self):
        slug = self.create(NAME)
        main.delete_instance(slug)
        [entry] = main.list_deleted_servers()["servers"]
        self.assertEqual(entry["name"], NAME)
        self.create(NAME)
        restored = main.restore_deleted_server(entry["token"])
        self.assertEqual((restored["id"], restored["name"]), (f"{SLUG}-1", f"{NAME} 1"))
        self.assertEqual(self.names()[restored["id"]], f"{NAME} 1")

    def test_exports_are_named_after_the_server(self):
        for name, expected in ((NAME, f"{NAME}.zip"), ('SMP: a/b "c"?', "SMP_ a_b _c_.zip"), ("Ends in dots...", "Ends in dots.zip")):
            with self.subTest(name=name):
                self.assertEqual(main.export_filename(os.path.join(self.folder, self.create(name))), expected)

    def test_an_export_keeps_the_name_it_had_when_it_was_made(self):
        slug = self.create("Mine")

        async def export():
            request = mock.Mock(receive=lambda: asyncio.sleep(60))
            url = (await main.start_export(slug, request, main.exports.Parts(True, True, True, True, True)))["download"]
            await asyncio.to_thread(self.rename, slug, "MINE!")
            return await main.download_export(slug, url.rsplit("/", 1)[1])
        response = asyncio.run(export())
        self.addCleanup(response._file.close)
        self.assertIn("filename*=UTF-8''Mine.zip", response.headers["content-disposition"])

    def test_the_number_of_a_long_name_stays(self):
        name = "x" * 100
        slug = self.create(name)
        numbered = "x" * 98 + " 1"
        copy = main.duplicate_instance(slug, main.DuplicateInstanceRequest(name=name))["id"]
        self.assertEqual(self.names()[copy], numbered)
        main.delete_instance(copy)
        [entry] = main.list_deleted_servers()["servers"]
        imported = self.import_zip({"level.dat": b"x"}, filename=f"{name}.zip")
        self.assertEqual(self.names()[imported], numbered)
        restored = main.restore_deleted_server(entry["token"])
        self.assertEqual(restored["name"], "x" * 98 + " 1")

    def test_an_export_that_a_browser_numbered_does_not_get_a_name_twice(self):
        self.create(NAME)
        slug = self.import_zip({"docker-compose.yml": yaml.dump({"services": {"mc": SERVICE}}),
                                "isopod-meta.json": json.dumps({"name": NAME})}, filename=f"{NAME} (1).zip")
        self.assertEqual((slug, self.names()[slug]), (f"{SLUG}-1", f"{NAME} 1"))

    def test_imports_at_the_same_time_get_different_names(self):
        export = {"docker-compose.yml": yaml.dump({"services": {"mc": SERVICE}}), "isopod-meta.json": json.dumps({"name": NAME})}
        # Both have their files before either is a server
        together = threading.Barrier(2, timeout=10)
        publishing = mock.MagicMock()
        lock = main._publishing

        def enter(_):
            with contextlib.suppress(threading.BrokenBarrierError):
                together.wait()
            lock.acquire()
        publishing.__enter__ = enter
        publishing.__exit__ = lambda *_: lock.release()
        with mock.patch.object(main, "_publishing", publishing), ThreadPoolExecutor(2) as pool:
            slugs = list(pool.map(lambda file: self.import_zip(export, filename=file), ("a.zip", "b.zip")))
        self.assertEqual({self.names()[slug] for slug in slugs}, {NAME, f"{NAME} 1"})

    def test_a_server_that_exists_is_not_removed_when_the_rest_fails(self):
        makedirs = os.makedirs

        def full(path, **options):
            if os.path.basename(path) == "data":
                raise OSError(28, "No space left on device")
            makedirs(path, **options)
        with mock.patch.object(main.os, "makedirs", full), self.assertRaises(OSError):
            self.create(NAME, whitelist_users=["Steve"])
        self.assertEqual(self.names()[SLUG], NAME)

    def test_a_server_that_could_not_be_created_leaves_its_name_free(self):
        full = OSError(28, "No space left on device")
        for broken in ("save_instance_meta", "apply_env_overrides"):
            with self.subTest(broken=broken), mock.patch.object(main, broken, side_effect=full), self.assertRaises(OSError):
                self.create(NAME)
            self.assertFalse(os.path.exists(os.path.join(self.folder, SLUG)))
        self.assertEqual(self.create(NAME), SLUG)

    def test_a_restore_that_fails_changes_nothing(self):
        slug = self.create(NAME)
        main.delete_instance(slug)
        [entry] = main.list_deleted_servers()["servers"]
        self.create(NAME)
        full = OSError(28, "No space left on device")
        for target, broken in ((main, "save_instance_meta"), (main.os, "rename")):
            with self.subTest(broken=broken), mock.patch.object(target, broken, side_effect=full), self.assertRaises(HTTPException):
                main.restore_deleted_server(entry["token"])
            self.assertEqual(self.names(), {"one": "One", SLUG: NAME})
        self.assertEqual(main.restore_deleted_server(entry["token"])["name"], f"{NAME} 1")
