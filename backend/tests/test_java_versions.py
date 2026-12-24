"""Each Minecraft version runs on the Java it needs, also without a pack (#426)."""
import asyncio
import unittest

from backend import main
from backend.server_hardening import java_image
from backend.tests import test_hybrids

LATEST = java_image("latest")


class JavaVersionTests(test_hybrids.ServerCase):
    def create(self, template, version, **options):
        asyncio.run(main.create_instance(main.CreateInstanceRequest(name="srv", template=template, port=25565, version=version, eula_accepted=True, **options)))
        return self.image()

    def image(self):
        return self.service()[0]["image"]

    def save(self, image=None, **changes):
        service, env = self.service()
        return asyncio.run(main.update_config("srv", main.InstanceConfig(image=image or service["image"], environment={**env, **changes})))

    def test_new_servers(self):
        for number, (template, version, java) in enumerate([
            ("forge", "1.12.2", "java8"), ("forge", "1.16.5", "java11"), ("paper", "1.20.1", "java17"), ("vanilla", "1.21.1", "java21"), ("fabric", "26.3", "java25"),
            ("vanilla", "latest", "latest"), ("vanilla", "", "latest"), ("vanilla", "25w46a", "latest"),
        ]):
            with self.subTest(template=template, version=version):
                asyncio.run(main.create_instance(main.CreateInstanceRequest(name=f"s{number}", template=template, port=25565, version=version, eula_accepted=True)))
                with open(f"{self.folder}/s{number}/docker-compose.yml") as f:
                    service = main.instance_compose.read_yaml(f)["services"]["mc"]
                env = main.env_as_dict(service["environment"])
                self.assertEqual((service["image"], env["VERSION"]), (java_image(java), version or "latest"))
                # Java 8 refuses to start with it
                self.assertEqual("--add-opens" in env.get("JVM_OPTS", ""), java != "java8")

    def test_a_pack_does_not_take_the_version_from_the_custom_tab(self):
        self.assertEqual(self.create("forge", "1.12.2", modrinth_id="abc", modpack_version="v1"), LATEST)

    def test_changing_the_version_changes_the_java(self):
        self.create("forge", "1.12.2")
        for version, java in [("1.20.1", "java17"), ("1.18.2", "java17"), ("latest", "latest"), ("1.16.5", "java11"), ("26.3", "java25")]:
            with self.subTest(version):
                self.assertEqual(self.save(VERSION=version)["image"], java_image(java))

    def test_what_the_owner_chose_stays(self):
        self.create("paper", "1.21.1")
        self.save(image="itzg/minecraft-server:java21-graalvm")
        graalvm = self.image()
        self.save(VERSION="1.21.4")
        self.assertEqual(self.image(), graalvm)
        self.save(DIFFICULTY="hard", image="itzg/minecraft-server:java25")
        self.save(DIFFICULTY="easy")
        self.assertIn("java25", self.image())
        # Both at once
        self.save(image="itzg/minecraft-server:java17", VERSION="1.21.5")
        self.assertIn("java17", self.image())

    def test_packs_and_own_jars_are_left_alone(self):
        self.create("vanilla", "1.21.1")
        self.save(TYPE="CUSTOM", CUSTOM_SERVER="/data/x.jar")
        self.save(VERSION="1.12.2")
        self.assertEqual(self.image(), java_image("java21"))

    def test_old_servers_are_repaired_if_they_do_not_start(self):
        def config(image=LATEST, **env):
            return {"services": {"mc": {"image": image, "environment": {"TYPE": "FORGE", "VERSION": "1.12.2", **env}}}}
        failed = {"last_crash": {"failed_start": True}}
        for name, before, meta, java in [
            ("failed", config(), failed, "java8"), ("runs", config(), {}, "latest"), ("crashed later", config(), {"last_crash": {"exit_code": 1}}, "latest"),
            ("chosen", config(java_image("java17")), failed, "java17"), ("pack", config(TYPE="MODRINTH"), failed, "latest"), ("latest", config(VERSION="latest"), failed, "latest"),
        ]:
            with self.subTest(name):
                self.assertEqual(main.repair_java(before, meta), name == "failed")
                self.assertEqual(before["services"]["mc"]["image"], java_image(java))
        other = config("example/image:1")
        self.assertFalse(main.repair_java(other, failed))


if __name__ == "__main__":
    unittest.main()
