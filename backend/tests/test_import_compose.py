"""An imported export's docker-compose.yml is rebuilt, not trusted (#259)."""
import asyncio
import io
import os
import tempfile
import unittest
import zipfile
from unittest.mock import AsyncMock, patch

import yaml
from fastapi import HTTPException, UploadFile
from backend import exports, main


def zip_upload(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)
    buf.seek(0)
    return UploadFile(file=buf, filename="export.zip")


# What every server's service gets from server_hardening.apply (#237)
HARDENING_KEYS = {"user", "cap_drop", "security_opt", "pids_limit", "read_only", "tmpfs", "logging", "stop_grace_period"}


def export(service, **top_level):
    return yaml.dump({"services": {"mc": service}, **top_level})


JAVA = {
    "image": "itzg/minecraft-server:java21",
    "container_name": "isopod_original",
    "ports": ["25565:25565"],
    "environment": ["EULA=TRUE", "TYPE=PAPER", "VERSION=1.21.1", "MEMORY=4G", "MOTD=Original Hosted by Isopod",
                    "ENABLE_RCON=true", "DIFFICULTY=hard", "MODE=creative",
                    "PLUGINS=https://example.com/a.jar", "MODRINTH_ALLOWED_VERSION_TYPE=alpha"],
    "volumes": ["./data:/data"],
    "dns": ["8.8.8.8", "1.1.1.1"],
    "restart": "on-failure",
}

HOSTILE_KEYS = {
    "volumes": ["/:/host", "./data:/data"],
    "privileged": True,
    "cap_add": ["SYS_ADMIN"],
    "devices": ["/dev/sda:/dev/sda"],
    "network_mode": "host",
    "pid": "host",
    "entrypoint": ["/bin/sh", "-c"],
    "command": "cat /host/etc/shadow",
    "image": "alpine:latest",
    "user": "0:0",
    "mem_limit": "64G",
    "read_only": False,
    "env_file": [".env"],
    "extra_hosts": ["x:1.2.3.4"],
}


def without_rcon_password(service):
    """The service's environment, less the RCON password every server gets its own of."""
    env = main.env_as_dict(service["environment"])
    password = env.pop("RCON_PASSWORD")
    assert password and password != main.server_hardening.SHARED_RCON_DEFAULT, password
    return env


class ImportComposeTests(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(main, "SERVERS_DIR", self.folder))
        self.enterContext(patch.object(main, "get_settings", return_value={}))
        self.enterContext(patch.object(main.instance_compose, "uses_host_docker", return_value=False))

    def import_zip(self, entries, name="Imported", **form):
        fields = dict(port=None, difficulty=None, gamemode=None, seed=None, level_type=None,
                      generate_structures=None, memory=None, group=None)
        fields.update(form)
        return asyncio.run(main.import_instance(
            file=zip_upload(entries), name=name, eula_accepted="true", **fields))

    def compose(self, slug):
        with open(os.path.join(self.folder, slug, "docker-compose.yml")) as f:
            return yaml.safe_load(f)

    def service(self, slug):
        return self.compose(slug)["services"]["mc"]

    def test_each_hostile_key_is_dropped(self):
        for key, value in HOSTILE_KEYS.items():
            with self.subTest(key=key):
                result = self.import_zip({"docker-compose.yml": export({**JAVA, key: value})}, name=f"h {key}")
                service = self.service(result["id"])
                self.assertEqual(service["volumes"], ["./data:/data"])
                self.assertTrue(service["image"].startswith("itzg/minecraft-server"))
                self.assertEqual(set(service), {"image", "container_name", "ports", "environment",
                                                "volumes", "restart", "mem_limit", "memswap_limit", *HARDENING_KEYS})
                self.assertEqual(service["user"], main.server_hardening.SERVER_USER)
                self.assertEqual(service["cap_drop"], ["ALL"])
                self.assertIs(service["read_only"], True)
                self.assertEqual(service["mem_limit"], 5 * 1024 ** 3)
                self.assertIn("weren't imported", result["warning"])
                self.assertTrue(any(key in item for item in result["dropped"]), result["dropped"])

    def test_other_services_and_top_level_keys_are_dropped(self):
        compose = yaml.dump({
            "services": {"mc": JAVA, "evil": {"image": "docker:dind", "privileged": True}},
            "volumes": {"root": {"driver_opts": {"device": "/"}}},
        })
        result = self.import_zip({"docker-compose.yml": compose})
        config = self.compose(result["id"])
        self.assertEqual(list(config), ["services"])
        self.assertEqual(list(config["services"]), ["mc"])
        self.assertIn("service evil", result["dropped"])
        self.assertIn("top-level volumes", result["dropped"])

    def test_files_compose_reads_on_its_own_are_dropped(self):
        result = self.import_zip({
            "docker-compose.yml": export(JAVA),
            "compose.yaml": export({**JAVA, **HOSTILE_KEYS}),
            "docker-compose.override.yml": export({"privileged": True}),
            ".env": "COMPOSE_PROJECT_NAME=other-server\n",
            "isopod-meta.json": '{"group": "Friends"}',
            "icon.png": b"png",
            "data/server.properties": "motd=hi\n",
        })
        self.assertEqual(sorted(os.listdir(os.path.join(self.folder, result["id"]))),
                         ["data", "docker-compose.yml", "icon.png", "isopod-meta.json"])
        for name in (".env", "compose.yaml", "docker-compose.override.yml"):
            self.assertIn(f"file {name}", result["dropped"])

    def test_yaml_named_export_is_rebuilt_too(self):
        result = self.import_zip({"server/docker-compose.yaml": export({**JAVA, "privileged": True})})
        folder = os.path.join(self.folder, result["id"])
        self.assertEqual(sorted(os.listdir(folder)), ["docker-compose.yml", "isopod-meta.json"])
        self.assertNotIn("privileged", self.service(result["id"]))

    def test_environment_cannot_read_isopods_own(self):
        service = {**JAVA, "environment": {
            "TYPE": "PAPER", "MOTD": "${CURSEFORGE_API_KEY}", "SEED": "$HOME", "CF_API_KEY": "${CF_API_KEY}",
            "PASSTHROUGH": None, "bad-name": "x", "NESTED": {"a": 1}, "ENABLE_RCON": True}}
        result = self.import_zip({"docker-compose.yml": export(service)})
        env = main.env_as_dict(self.service(result["id"])["environment"])
        self.assertEqual(env["MOTD"], "$${CURSEFORGE_API_KEY}")
        self.assertEqual(env["SEED"], "$$HOME")
        self.assertEqual(env["ENABLE_RCON"], "true")
        # Not a CurseForge server, so it doesn't get the key
        for key in ("CF_API_KEY", "PASSTHROUGH", "bad-name", "NESTED"):
            self.assertNotIn(key, env)
        for key in ("PASSTHROUGH", "bad-name", "NESTED"):
            self.assertIn(f"environment variable {key}", result["dropped"])

    def test_ordinary_java_export_keeps_its_settings(self):
        result = self.import_zip({"docker-compose.yml": export(JAVA), "data/world/level.dat": b"x"})
        self.assertNotIn("warning", result)
        service = self.service(result["id"])
        self.assertEqual(service["image"], main.server_hardening.java_image("java21"))
        self.assertEqual(service["container_name"], f"isopod_{result['id']}")
        self.assertEqual(service["ports"], ["25565:25565"])
        self.assertEqual(service["restart"], "on-failure")
        self.assertEqual(without_rcon_password(service), main.env_as_dict(JAVA["environment"]))
        self.assertTrue(os.path.exists(os.path.join(self.folder, result["id"], "data", "world", "level.dat")))

    def test_hardened_exports_round_trip_without_warnings(self):
        bed = main.bedrock.compose_service("bed", "Bed", 19132, None, None, None, None, None, False, [])
        autopause = {**JAVA, "environment": JAVA["environment"] + ["ENABLE_AUTOPAUSE=true"]}
        for name, service in (("java", JAVA), ("paused", autopause), ("bed", bed)):
            with self.subTest(name=name):
                first = self.import_zip({"docker-compose.yml": export(service)}, name=name)
                path = os.path.join(self.folder, first["id"], "docker-compose.yml")
                second = self.import_zip({"docker-compose.yml": exports.exported_compose_text(path)}, name=name + " copy")
                self.assertNotIn("warning", second)
                if name != "bed":
                    self.assertEqual(self.service(second["id"])["mem_limit"], 5 * 1024 ** 3)

    def test_import_form_overrides_still_apply(self):
        result = self.import_zip({"docker-compose.yml": export(JAVA)}, difficulty="peaceful", memory="6G",
                                 port="25570")
        service = self.service(result["id"])
        env = main.env_as_dict(service["environment"])
        self.assertEqual((env["DIFFICULTY"], env["MEMORY"]), ("peaceful", "6G"))
        self.assertEqual(service["ports"], ["25570:25565"])

    def test_bedrock_export_keeps_its_settings(self):
        service = main.bedrock.compose_service("bed", "Bed", 19132, "LATEST", "123", None, "hard", None, True, ["Steve"])
        result = self.import_zip({"docker-compose.yml": export(service)})
        self.assertNotIn("warning", result)
        rebuilt = self.service(result["id"])
        self.assertEqual(rebuilt["image"], main.server_hardening.pin_image(main.bedrock.BEDROCK_IMAGE, True))
        self.assertEqual(rebuilt["ports"], ["19132:19132/udp", "19132:19132/tcp"])
        self.assertTrue(rebuilt["stdin_open"] and rebuilt["tty"])
        self.assertEqual(main.env_as_dict(rebuilt["environment"]), main.env_as_dict(service["environment"]))

    def test_bedrock_export_cannot_use_the_java_image_or_others(self):
        service = main.bedrock.compose_service("bed", "Bed", 19132, None, None, None, None, None, False, [])
        result = self.import_zip({"docker-compose.yml": export({**service, "image": "itzg/minecraft-server"})})
        self.assertEqual(self.service(result["id"])["image"], main.server_hardening.pin_image(main.bedrock.BEDROCK_IMAGE, True))

    def test_modpack_export_keeps_its_settings(self):
        modrinth = {**JAVA, "environment": ["EULA=TRUE", "TYPE=MODRINTH", "MODRINTH_MODPACK=abc",
                                             "MODRINTH_VERSION=xyz", "ISOPOD_MODPACK_LOADER=fabric",
                                             "MODRINTH_EXCLUDE_FILES=sodium.jar"]}
        curseforge = {**JAVA, "environment": ["EULA=TRUE", "TYPE=AUTO_CURSEFORGE", "CF_SLUG=pack",
                                               "CF_API_KEY=${CF_API_KEY}", "CF_FILE_ID=123"]}
        for name, service in (("modrinth", modrinth), ("curseforge", curseforge)):
            with self.subTest(name=name):
                result = self.import_zip({"docker-compose.yml": export(service), "modpack_mods.json": "[]"}, name=name)
                self.assertNotIn("warning", result)
                rebuilt = self.service(result["id"])
                self.assertEqual(without_rcon_password(rebuilt), main.env_as_dict(service["environment"]))
                self.assertTrue(os.path.exists(os.path.join(self.folder, result["id"], "modpack_mods.json")))

    def test_crossplay_export_keeps_its_bedrock_port(self):
        service = {**JAVA, "ports": ["25565:25565", "19133:19132/udp"],
                   "environment": JAVA["environment"] + ["ISOPOD_CROSSPLAY=true", "ISOPOD_BEDROCK_PORT=19133"]}
        rebuilt = self.service(self.import_zip({"docker-compose.yml": export(service)})["id"])
        self.assertEqual(rebuilt["ports"], ["25565:25565", "19133:19132/udp", "19133:19132/tcp"])
        self.assertEqual(main.env_as_dict(rebuilt["environment"])["ISOPOD_BEDROCK_PORT"], "19133")

    def test_dollars_survive_export_and_import_again(self):
        first = self.import_zip({"docker-compose.yml": export({**JAVA, "environment": ["MOTD=Win $5 or $$$$10"]})}, name="one")
        text = exports.exported_compose_text(os.path.join(self.folder, first["id"], "docker-compose.yml"))
        second = self.import_zip({"docker-compose.yml": text}, name="two")
        self.assertEqual(main.env_as_dict(self.service(second["id"])["environment"])["MOTD"], "Win $$5 or $$$$10")

    def test_world_named_after_a_variable_cannot_read_it(self):
        result = asyncio.run(main.import_instance(
            file=UploadFile(file=zip_upload({"level.dat": b"x"}).file, filename="${CURSEFORGE_API_KEY}.zip"),
            name=None, port=None, difficulty=None, gamemode=None, seed="$HOME", level_type=None,
            generate_structures=None, memory=None, group=None, eula_accepted="true"))
        env = main.env_as_dict(self.service(result["id"])["environment"])
        self.assertTrue(env["MOTD"].startswith("$${CURSEFORGE_API_KEY}"))
        self.assertEqual(env["SEED"], "$$HOME")

    def test_extra_ports_and_dns_are_reported(self):
        service = {**JAVA, "ports": ["25565:25565", "0.0.0.0:2375:2375"], "dns": ["10.0.0.1"]}
        result = self.import_zip({"docker-compose.yml": export(service)})
        self.assertEqual(self.service(result["id"])["ports"], ["25565:25565"])
        self.assertIn("port 0.0.0.0:2375:2375", result["dropped"])
        self.assertIn("dns", result["dropped"])

    def test_form_port_outside_the_range_is_refused(self):
        for entries in ({"docker-compose.yml": export(JAVA)}, {"level.dat": b"x"}):
            with self.subTest(entries=list(entries)):
                with self.assertRaises(HTTPException) as caught:
                    self.import_zip(entries, name="far", port="70000")
                self.assertEqual(caught.exception.status_code, 400)
                self.assertEqual(os.listdir(self.folder), [])

    def test_unreadable_compose_is_refused(self):
        for text in ("services: [", "just text", yaml.dump({"services": {}})):
            with self.subTest(text=text):
                with self.assertRaises(HTTPException) as caught:
                    self.import_zip({"docker-compose.yml": text}, name="bad")
                self.assertEqual(caught.exception.status_code, 400)
                self.assertEqual(os.listdir(self.folder), [])


class ConfigImageTests(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(main, "SERVERS_DIR", self.folder))
        self.enterContext(patch.object(main, "get_settings", return_value={}))
        self.enterContext(patch.object(main.instance_compose, "uses_host_docker", return_value=False))
        self.enterContext(patch.object(main, "sync_instance_mods_to_disk", new=AsyncMock(return_value={})))
        self.enterContext(patch.object(main, "take_pre_update_snapshot", return_value=None))
        asyncio.run(main.create_instance(main.CreateInstanceRequest(
            name="srv", template="paper", port=25565, eula_accepted=True)))

    def save(self, **changes):
        config = main.InstanceConfig(**main.get_config("srv"))
        for key, value in changes.items():
            setattr(config, key, value)
        return asyncio.run(main.update_config("srv", config))

    def test_other_images_are_refused(self):
        for image in ("alpine", "docker:dind", "itzg/minecraft-server-evil", "evil/itzg/minecraft-server",
                      "itzg/minecraft-bedrock-server"):
            with self.subTest(image=image):
                with self.assertRaises(HTTPException) as caught:
                    self.save(image=image)
                self.assertEqual(caught.exception.status_code, 400)
                self.assertEqual(main.get_config("srv")["image"], main.server_hardening.java_image("latest"))

    def test_itzg_tags_are_allowed(self):
        # A tag names the Java variant; Isopod pins it to the release it tested (#237)
        self.save(image="itzg/minecraft-server:java17")
        self.assertEqual(main.get_config("srv")["image"], main.server_hardening.java_image("java17"))

    def test_bad_environment_names_are_refused(self):
        config = main.get_config("srv")
        with self.assertRaises(HTTPException):
            self.save(environment={**config["environment"], "A=B": "x"})


if __name__ == "__main__":
    unittest.main()
