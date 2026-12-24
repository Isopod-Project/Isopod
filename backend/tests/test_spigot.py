"""Spigot servers, which the server image builds from source (#45)."""
import asyncio
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import httpx
from fastapi import HTTPException

from backend import instance_compose, main, server_hardening, spigot


class VersionTests(unittest.TestCase):
    def test_the_image_has_a_compiler_and_a_java_that_buildtools_takes(self):
        for version, tag in {"latest": "java25-jdk", None: "java25-jdk", "": "java25-jdk", "26.4.1": "java25-jdk", "26.1": "java25-jdk",
                             "1.21.11": "java21-jdk", "1.20": "java21-jdk", "1.19.4": None, "1.17": None, "1.16.5": "java8-jdk",
                             "1.8.8": "java8-jdk", "26w01a": None, "1." + "9" * 5000: None, "1.21-pre1": None, "SNAPSHOT": None}.items():
            with self.subTest(version):
                self.assertEqual(spigot.java_tag(version), tag)
                self.assertTrue(tag is None or tag in server_hardening.JAVA_VARIANTS)

    def offered(self, version, answer):
        async def get(client, url, **_):
            self.asked.append(url)
            if isinstance(answer, Exception):
                raise answer
            return httpx.Response(answer, json={}, request=httpx.Request("GET", url))
        self.asked = []
        with mock.patch.object(httpx.AsyncClient, "get", get), \
                mock.patch.object(main, "get_mc_versions", mock.AsyncMock(return_value={"latest": {"release": "26.5"}})):
            return bool(asyncio.run(main.get_loader_versions("SPIGOT", version)))

    def test_versions_that_spigot_does_not_have_are_not_offered(self):
        self.assertTrue(self.offered("1.21.11", 200))
        self.assertFalse(self.offered("1.21.99", 404))
        self.assertFalse(self.offered("1.18.2", 200))
        self.assertFalse(self.offered(None, 404))
        self.assertEqual(self.asked, ["https://hub.spigotmc.org/versions/26.5.json"])

    def test_no_answer_does_not_count_as_missing(self):
        self.assertTrue(self.offered("1.21.11", httpx.ConnectError("offline")))
        self.assertTrue(self.offered("1.21.11", 503))


class ServerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name
        self.enterContext(mock.patch.object(main, "SERVERS_DIR", tmp.name))
        self.enterContext(mock.patch.object(main, "validate_game_port", return_value=None))
        self.enterContext(mock.patch.object(main, "sync_instance_mods_to_disk", mock.AsyncMock(return_value={})))
        self.enterContext(mock.patch.object(main, "take_pre_update_snapshot", return_value=None))

    def service(self, name="srv"):
        with open(os.path.join(self.folder, name, "docker-compose.yml")) as f:
            service = instance_compose.read_yaml(f)["services"]["mc"]
        return service, main.env_as_dict(service["environment"])

    def create(self, version, template="spigot"):
        return asyncio.run(main.create_instance(main.CreateInstanceRequest(
            name="srv", template=template, port=25565, version=version, eula_accepted=True)))

    def save(self, **changes):
        service, env = self.service()
        return asyncio.run(main.update_config("srv", main.InstanceConfig(image=service["image"], environment={**env, **changes})))

    def test_a_new_server_builds_from_source_with_room_for_it(self):
        self.create("1.16.5")
        service, env = self.service()
        self.assertEqual((env["TYPE"], env["VERSION"], env["BUILD_FROM_SOURCE"]), ("SPIGOT", "1.16.5", "true"))
        self.assertTrue(service["image"].endswith("-java8-jdk"))
        self.assertEqual(service["mem_limit"], server_hardening.SPIGOT_BUILD_MEMORY)

    def test_a_version_that_cannot_be_built_leaves_nothing_behind(self):
        with self.assertRaises(HTTPException) as caught:
            self.create("1.18.2")
        self.assertEqual(caught.exception.status_code, 400)
        self.assertIn("Spigot for Minecraft 1.18.2", caught.exception.detail)
        self.assertEqual(os.listdir(self.folder), [])

    def test_changing_the_type_or_version_changes_the_image(self):
        self.create("1.21.11", "paper")
        self.assertNotIn("BUILD_FROM_SOURCE", self.service()[1])
        self.save(TYPE="SPIGOT")
        service, env = self.service()
        self.assertEqual(env["BUILD_FROM_SOURCE"], "true")
        self.assertTrue(service["image"].endswith("-java21-jdk"))
        self.save(VERSION="latest")
        self.assertTrue(self.service()[0]["image"].endswith("-java25-jdk"))
        before = self.service()
        with self.assertRaises(HTTPException) as caught:
            self.save(VERSION="1.17.1")
        self.assertEqual(caught.exception.status_code, 400)
        self.assertEqual(self.service(), before)

    def test_a_save_from_a_copy_of_the_old_settings_keeps_the_build(self):
        self.create("1.21.11", "paper")
        service, env = self.service()

        def save(**changes):
            asyncio.run(main.update_config("srv", main.InstanceConfig(image=service["image"], environment={**env, **changes})))
        save(TYPE="SPIGOT")
        save(TYPE="SPIGOT", MOTD="Hi")
        saved, now = self.service()
        self.assertTrue(saved["image"].endswith("-java21-jdk"))
        self.assertEqual((now["BUILD_FROM_SOURCE"], now["MOTD"]), ("true", "Hi"))

    def test_leaving_spigot_brings_back_the_right_java(self):
        self.create("1.16.5")
        old, old_env = self.service()
        for _ in range(2):  # The second one again from the copy of the old settings
            asyncio.run(main.update_config("srv", main.InstanceConfig(
                image=old["image"], environment={**old_env, "TYPE": "VANILLA", "VERSION": "1.21.11"})))
            service, env = self.service()
            self.assertTrue(service["image"].endswith("-java21"), service["image"])
            self.assertNotIn("BUILD_FROM_SOURCE", env)

    def test_a_server_that_downloads_spigot_itself_is_left_alone(self):
        self.create("1.18.2", "paper")
        path = os.path.join(self.folder, "srv", "docker-compose.yml")
        with open(path) as f:
            text = f.read()
        with open(path, "w") as f:
            f.write(text.replace("TYPE=PAPER", "TYPE=SPIGOT"))
        image = self.service()[0]["image"]
        self.save(MOTD="Hi")
        service, env = self.service()
        self.assertEqual((service["image"], env["MOTD"]), (image, "Hi"))
        self.assertNotIn("BUILD_FROM_SOURCE", env)

    def test_a_refused_change_keeps_the_cross_play_files(self):
        self.create("1.19.4", "paper")
        self.save(ISOPOD_CROSSPLAY="true")
        with mock.patch.object(main.bedrock, "apply_crossplay") as crossplay, self.assertRaises(HTTPException):
            self.save(TYPE="SPIGOT", ISOPOD_CROSSPLAY="false")
        crossplay.assert_not_called()

    def test_the_image_can_have_the_registry_in_its_name(self):
        service, env = {"image": "docker.io/itzg/minecraft-server:java21"}, {"VERSION": "1.21.11"}
        spigot.set_up(service, env)
        self.assertTrue(service["image"].endswith("-java21-jdk"))

    def test_the_status_says_it_is_being_built(self):
        self.create("1.21.11")
        container = mock.Mock(status="running", short_id="1", attrs={"State": {"StartedAt": "2026-12-24T14:00:00Z"}})
        container.image.tags = ["itzg/minecraft-server"]
        log = "mc-1  | [init] Resolved version given 1.21.11 into 1.21.11\nmc-1  | [init] Building Spigot  from source, might take a while\nmc-1  | [init] ....."
        with mock.patch.object(main, "instance_containers", return_value=[container]), \
                mock.patch.object(main.subprocess, "run", return_value=SimpleNamespace(stdout=log)):
            self.assertIn("Building Spigot", main.read_instance_status("srv")["startup_status"])


if __name__ == "__main__":
    unittest.main()
