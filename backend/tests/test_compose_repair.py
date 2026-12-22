"""A server's docker-compose.yml can't lose its image and lock the server out of start and stop (#255)."""
import asyncio
import os
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import yaml
from backend import main, instance_compose


def write(path, data):
    with open(path, "w") as f:
        yaml.dump(data, f, default_flow_style=False)


def read(path):
    with open(path) as f:
        return yaml.safe_load(f)


# What a modpack compose file looks like after a save of a half-read copy: the long
# environment survives, and image, ports, restart and volumes (sorted after it) are gone.
TORN = {"services": {"mc": {
    "container_name": "isopod_create-plus",
    "environment": ["EULA=TRUE", "TYPE=MODRINTH", "VERSION=1.21.1", "MODRINTH_EXCLUDE_FILES=a.jar,b.jar"],
}}}


class WriteYamlTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "docker-compose.yml")

    def tearDown(self):
        self.tmp.cleanup()

    def test_failed_write_leaves_the_old_file_whole(self):
        original = {"services": {"mc": {"image": "itzg/minecraft-server:java21", "environment": ["EULA=TRUE"]}}}
        write(self.path, original)

        def dump_then_fail(data, stream, **kw):
            stream.write("services:\n  mc:\n    environment:\n")
            raise OSError("disk full")

        with patch.object(instance_compose.yaml, "dump", side_effect=dump_then_fail):
            with self.assertRaises(OSError):
                instance_compose.write_yaml(self.path, {"services": {}})

        self.assertEqual(read(self.path), original)
        self.assertEqual(os.listdir(self.tmp.name), ["docker-compose.yml"])

    @unittest.skipUnless(os.name == "posix", "file modes are POSIX-only")
    def test_new_file_is_owner_only_and_existing_file_keeps_its_mode(self):
        instance_compose.write_yaml(self.path, {"services": {}})
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        os.chmod(self.path, 0o700)
        instance_compose.write_yaml(self.path, {"services": {"mc": {}}})
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o700)

    def test_writes_the_data(self):
        data = {"services": {"mc": {"image": "x", "environment": {"B": "1", "A": "2"}}}}
        instance_compose.write_yaml(self.path, data, sort_keys=False)
        self.assertEqual(read(self.path), data)
        with open(self.path) as f:
            text = f.read()
        self.assertLess(text.index("B:"), text.index("A:"))


class RepairTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = self.tmp.name
        self.instance = os.path.join(self.folder, "create-plus")
        os.makedirs(self.instance)
        self.compose = os.path.join(self.instance, "docker-compose.yml")
        self.patches = [patch.object(main, "SERVERS_DIR", self.folder),
                        patch.object(main, "get_settings", return_value={}),
                        patch.object(main.instance_compose, "uses_host_docker", return_value=False)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_legacy_settings_are_escaped_before_compose_runs(self):
        write(self.compose, {"services": {"mc": {"image": "itzg/minecraft-server",
              "environment": ["MOTD=${SERVERS_DIR}", "SEED=Cost $$5"]}}})
        for _ in range(2):
            main.repair_compose_service(self.instance)
            env = main.env_as_dict(read(self.compose)["services"]["mc"]["environment"])
            self.assertEqual(env["MOTD"], "$${SERVERS_DIR}")
            self.assertEqual(env["SEED"], "Cost $$5")

    def test_restores_what_a_torn_save_dropped(self):
        write(self.compose, TORN)
        restored = main.repair_compose_service(self.instance)

        service = read(self.compose)["services"]["mc"]
        self.assertEqual(service["image"], main.server_hardening.java_image("java21"))
        self.assertEqual(service["volumes"], ["./data:/data"])
        self.assertEqual(service["restart"], "unless-stopped")
        self.assertEqual(service["ports"], ["25565:25565"])
        # The variables it had stay, in order; the server also gets its own RCON password (#237)
        self.assertEqual(service["environment"][:-1], TORN["services"]["mc"]["environment"])
        self.assertTrue(service["environment"][-1].startswith("RCON_PASSWORD="))
        self.assertEqual(service["container_name"], "isopod_create-plus")
        self.assertIn("image", restored)

    def test_blank_image_is_replaced_with_one_for_the_version(self):
        data = {"services": {"mc": {"image": "", "environment": ["TYPE=FORGE", "VERSION=1.16.5"],
                                    "ports": ["25570:25565"], "volumes": ["./data:/data"],
                                    "restart": "no", "container_name": "c", "dns": ["1.1.1.1"]}}}
        write(self.compose, data)
        self.assertEqual(main.repair_compose_service(self.instance), ["image"])
        service = read(self.compose)["services"]["mc"]
        self.assertEqual(service["image"], main.server_hardening.java_image("java11"))
        # The user's own choices stay
        self.assertEqual(service["ports"], ["25570:25565"])
        self.assertEqual(service["restart"], "no")

    def test_bedrock_server_gets_the_bedrock_image(self):
        write(self.compose, {"services": {"mc": {"environment": ["TYPE=BEDROCK"]}}})
        main.repair_compose_service(self.instance)
        service = read(self.compose)["services"]["mc"]
        self.assertEqual(service["image"], main.server_hardening.pin_image(main.bedrock.BEDROCK_IMAGE, True))
        self.assertEqual(service["ports"], ["19132:19132/udp", "19132:19132/tcp"])
        self.assertTrue(service["stdin_open"])

    def test_healthy_file_is_left_untouched(self):
        asyncio.run(main.create_instance(main.CreateInstanceRequest(
            name="Healthy", template="vanilla", port=25565, eula_accepted=True)))
        path = os.path.join(self.folder, "healthy", "docker-compose.yml")
        with open(path) as f:
            before = f.read()
        self.assertEqual(main.repair_compose_service(os.path.dirname(path)), [])
        with open(path) as f:
            self.assertEqual(f.read(), before)

    def test_file_with_an_image_keeps_its_own_shape(self):
        # Hand-made or imported files may leave out ports, restart and the rest on purpose
        minimal = {"services": {"mc": {"image": "itzg/minecraft-server", "environment": ["TYPE=VANILLA"]}}}
        write(self.compose, minimal)
        self.assertEqual(main.repair_compose_service(self.instance), [])
        self.assertEqual(read(self.compose), minimal)

    def test_latest_version_gets_the_untagged_image(self):
        write(self.compose, {"services": {"mc": {"environment": ["TYPE=VANILLA", "VERSION=latest"]}}})
        main.repair_compose_service(self.instance)
        self.assertEqual(read(self.compose)["services"]["mc"]["image"], main.server_hardening.java_image("latest"))

    def test_stop_and_kill_repair_before_calling_compose(self):
        for endpoint in (main.stop_instance, main.kill_instance):
            with self.subTest(endpoint=endpoint.__name__):
                write(self.compose, TORN)
                seen = {}

                def run(cmd, **kw):
                    seen["image"] = read(self.compose)["services"]["mc"].get("image")
                    return MagicMock(returncode=0, stderr="")

                with patch.object(main.server_operations, "run", side_effect=run), \
                     patch.object(main.autopause, "wake"):
                    endpoint("create-plus")
                self.assertEqual(seen["image"], main.server_hardening.java_image("java21"))

    def test_saving_settings_with_a_blank_image_keeps_the_old_one(self):
        good = {"services": {"mc": {"image": "itzg/minecraft-server:java21", "environment": ["TYPE=PAPER", "VERSION=1.21.1", "EULA=TRUE"],
                                    "ports": ["25565:25565"], "volumes": ["./data:/data"]}}}
        write(self.compose, good)
        config = main.InstanceConfig(image="", environment={"TYPE": "PAPER", "VERSION": "1.21.1", "EULA": "TRUE"})
        with patch.object(main, "take_pre_update_snapshot", return_value=None), \
             patch.object(main, "sync_instance_mods_to_disk", new=AsyncMock(return_value={})):
            asyncio.run(main.update_config("create-plus", config))
        self.assertEqual(read(self.compose)["services"]["mc"]["image"], main.server_hardening.java_image("java21"))


if __name__ == "__main__":
    unittest.main()
