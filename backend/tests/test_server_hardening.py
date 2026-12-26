"""Server containers are locked down so the game port is safe to expose (#237)."""
import asyncio
import os
import tempfile
import threading
import unittest
import zipfile
from unittest.mock import AsyncMock, patch

import yaml
from backend import exports, main, server_hardening as hardening

JAVA = hardening.JAVA_REPO
BEDROCK = hardening.BEDROCK_REPO
V = hardening.JAVA_IMAGE_VERSION
SHARED = hardening.SHARED_RCON_DEFAULT


def legacy_service(**extra):
    """A server's service as Isopod wrote it before #237."""
    return {
        "image": f"{JAVA}:java21",
        "container_name": "isopod_old",
        "ports": ["25565:25565"],
        "environment": ["EULA=TRUE", "TYPE=PAPER", "VERSION=1.21.1", "ENABLE_RCON=true", f"RCON_PASSWORD={SHARED}"],
        "volumes": ["./data:/data"],
        "dns": ["8.8.8.8", "1.1.1.1"],
        "restart": "unless-stopped",
        **extra,
    }


def env_of(service):
    return main.env_as_dict(service["environment"])


class ApplyTests(unittest.TestCase):
    def test_locks_the_container_down(self):
        service = legacy_service()
        self.assertTrue(hardening.apply(service, False))
        self.assertEqual(service["user"], "1000:1000")
        self.assertEqual(service["cap_drop"], ["ALL"])
        self.assertNotIn("cap_add", service)
        self.assertEqual(service["security_opt"], ["no-new-privileges:true"])
        self.assertEqual(service["pids_limit"], hardening.PIDS_LIMIT)
        self.assertTrue(service["read_only"])
        self.assertEqual(service["tmpfs"], ["/tmp:exec"])
        self.assertEqual(service["image"], f"{JAVA}:{V}-java21")
        self.assertNotIn("dns", service)
        self.assertEqual(service["logging"], {"driver": "json-file", "options": {"max-size": "10m", "max-file": "3"}})
        self.assertEqual(service["stop_grace_period"], "1m")

    def test_is_idempotent(self):
        service = legacy_service()
        hardening.apply(service, False)
        before = repr(service)
        self.assertFalse(hardening.apply(service, False))
        self.assertEqual(repr(service), before)

    def test_replaces_the_shared_rcon_password(self):
        for env in ([f"RCON_PASSWORD={SHARED}"], ["RCON_PASSWORD="], [], {"RCON_PASSWORD": SHARED}, {}):
            with self.subTest(env=env):
                service = {"image": f"{JAVA}:java21", "environment": env}
                hardening.apply(service, False)
                password = env_of(service)["RCON_PASSWORD"]
                self.assertNotIn(password, ("", SHARED))
                self.assertGreaterEqual(len(password), 24)
                # The environment keeps the form it had
                self.assertIsInstance(service["environment"], type(env))

    def test_keeps_a_servers_own_rcon_password(self):
        service = {"environment": ["RCON_PASSWORD=already-unique"]}
        hardening.apply(service, False)
        self.assertEqual(env_of(service)["RCON_PASSWORD"], "already-unique")

    def test_passwords_differ_between_servers(self):
        passwords = set()
        for _ in range(20):
            service = legacy_service()
            hardening.apply(service, False)
            passwords.add(env_of(service)["RCON_PASSWORD"])
        self.assertEqual(len(passwords), 20)

    def test_bedrock_gets_no_rcon_password(self):
        service = main.bedrock.compose_service("bed", "Bed", 19132, None, None, None, None, None, False, [])
        hardening.apply(service, True)
        self.assertNotIn("RCON_PASSWORD", env_of(service))
        self.assertEqual(service["image"], f"{BEDROCK}:{hardening.BEDROCK_IMAGE_VERSION}")
        self.assertEqual(service["security_opt"], ["no-new-privileges:true"])

    def test_autopause_keeps_net_raw_for_knockd(self):
        service = legacy_service()
        service["environment"].append("ENABLE_AUTOPAUSE=TRUE")
        hardening.apply(service, False)
        self.assertEqual(service["cap_drop"], ["ALL"])
        self.assertEqual(service["cap_add"], ["NET_RAW"])
        self.assertNotIn("security_opt", service)
        # Turning auto-pause off again gives no-new-privileges back
        service["environment"] = [e for e in service["environment"] if not e.startswith("ENABLE_AUTOPAUSE")]
        hardening.apply(service, False)
        self.assertNotIn("cap_add", service)
        self.assertEqual(service["security_opt"], ["no-new-privileges:true"])

    def test_rcon_is_never_published(self):
        service = legacy_service(ports=["25565:25565", "25575:25575", "25576:25575/tcp",
                                        {"target": 25575, "published": 25575}, "19132:19132/udp"])
        hardening.apply(service, False)
        self.assertEqual(service["ports"], ["25565:25565", "19132:19132/udp"])

    def test_only_the_legacy_dns_is_dropped(self):
        service = legacy_service(dns=["9.9.9.9"])
        hardening.apply(service, False)
        self.assertEqual(service["dns"], ["9.9.9.9"])

    def test_container_escapes_are_removed(self):
        service = legacy_service(privileged=True, network_mode="host", pid="host", ipc="host",
                                 devices=["/dev/sda:/dev/sda"], cap_add=["SYS_ADMIN"], user="root")
        hardening.apply(service, False)
        for key in ("privileged", "network_mode", "pid", "ipc", "devices", "cap_add"):
            self.assertNotIn(key, service)
        self.assertEqual(service["user"], "1000:1000")


class PinImageTests(unittest.TestCase):
    def test_java_tags_are_pinned_keeping_their_variant(self):
        cases = {
            JAVA: f"{JAVA}:{V}",
            f"{JAVA}:latest": f"{JAVA}:{V}",
            f"{JAVA}:stable": f"{JAVA}:{V}",
            f"{JAVA}:java17": f"{JAVA}:{V}-java17",
            f"{JAVA}:java21-graalvm": f"{JAVA}:{V}-java21-graalvm",
            f"{JAVA}:stable-java8": f"{JAVA}:{V}-java8",
            f"docker.io/{JAVA}:java21": f"{JAVA}:{V}-java21",
            # An older pin moves to the release this version of Isopod tested
            f"{JAVA}:2025.1.0-java21": f"{JAVA}:{V}-java21",
            f"{JAVA}:2025.1.0": f"{JAVA}:{V}",
        }
        for image, pinned in cases.items():
            with self.subTest(image=image):
                self.assertEqual(hardening.pin_image(image, False), pinned)

    def test_left_alone(self):
        for image in (f"{JAVA}@sha256:" + "a" * 64, f"{JAVA}:java8-multiarch", "example/custom:1"):
            with self.subTest(image=image):
                self.assertEqual(hardening.pin_image(image, False), image)

    def test_bedrock(self):
        for image in (BEDROCK, f"{BEDROCK}:latest", f"{BEDROCK}:2024.1.0"):
            with self.subTest(image=image):
                self.assertEqual(hardening.pin_image(image, True), f"{BEDROCK}:{hardening.BEDROCK_IMAGE_VERSION}")

    def test_every_tag_isopod_picks_is_published(self):
        for minecraft in ("1.8.9", "1.16.5", "1.17.1", "1.20.4", "1.20.6", "1.21.1", "26.1"):
            with self.subTest(minecraft=minecraft):
                variant = main.get_java_tag_for_mc_version(minecraft)
                self.assertIn(variant, hardening.JAVA_VARIANTS)


class InstanceTests(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(main, "SERVERS_DIR", self.folder))
        self.enterContext(patch.object(main, "get_settings", return_value={}))
        self.enterContext(patch.object(main.instance_compose, "uses_host_docker", return_value=False))

    def create(self, name, template="paper"):
        port = 19132 if template == "bedrock" else main.game_ports(template == "bedrock")["port"]
        return asyncio.run(main.create_instance(main.CreateInstanceRequest(
            name=name, template=template, port=port, eula_accepted=True)))["id"]

    def service(self, slug):
        with open(os.path.join(main.get_instance_path(slug), "docker-compose.yml")) as f:
            return yaml.safe_load(f)["services"]["mc"]

    def write_legacy(self, slug, **extra):
        os.makedirs(os.path.join(self.folder, slug, "data"))
        with open(os.path.join(self.folder, slug, "docker-compose.yml"), "w") as f:
            yaml.dump({"services": {"mc": legacy_service(**extra)}}, f)

    def start(self, slug):
        done = type("Done", (), {"returncode": 0, "stderr": ""})()
        with patch.object(main.server_operations, "run", return_value=done) as run, \
             patch.object(hardening, "prepare_data_dir") as prepare:
            asyncio.run(main.start_instance(slug))
        return run, prepare

    def test_new_servers_are_hardened_with_their_own_password(self):
        slugs = [self.create("One"), self.create("Two"), self.create("Bed", "bedrock")]
        passwords = [env_of(self.service(s))["RCON_PASSWORD"] for s in slugs[:2]]
        self.assertNotEqual(passwords[0], passwords[1])
        self.assertNotIn(SHARED, passwords)
        for slug in slugs:
            service = self.service(slug)
            self.assertEqual(service["cap_drop"], ["ALL"])
            self.assertEqual(service["security_opt"], ["no-new-privileges:true"])
            self.assertEqual(service["logging"], hardening.log_limit())
            self.assertIn(hardening.JAVA_IMAGE_VERSION if slug != "bed" else hardening.BEDROCK_IMAGE_VERSION,
                          service["image"])
            self.assertNotIn("dns", service)

    def test_existing_server_is_hardened_when_it_starts(self):
        self.write_legacy("old")
        run, prepare = self.start("old")
        service = self.service("old")
        self.assertEqual(service["cap_drop"], ["ALL"])
        self.assertNotEqual(env_of(service)["RCON_PASSWORD"], SHARED)
        self.assertEqual(service["image"], f"{JAVA}:{V}-java21")
        # Compose gets the log limit on this very start
        self.assertEqual(yaml.safe_load(run.call_args.kwargs["input"])["services"]["mc"]["logging"], hardening.log_limit())
        self.assertEqual(service["stop_grace_period"], hardening.STOP_GRACE_PERIOD)
        prepare.assert_called_once_with(os.path.join(self.folder, "old", "data"))
        # The data folder is handed over before Compose starts the container
        self.assertIn("up", run.call_args.args[0])

    def test_other_logging_settings_are_refused(self):
        limit = hardening.log_limit()
        for i, logging in enumerate((
            {"driver": "syslog", "options": {"syslog-address": "tcp://192.0.2.1:514"}},
            {"driver": "json-file"},
            {"options": limit["options"]},
            {**limit, "options": {**limit["options"], "max-size": "-1"}},
            {**limit, "options": {**limit["options"], "env": "RCON_PASSWORD"}},
            None,
        )):
            with self.subTest(logging=logging):
                self.write_legacy(f"old-{i}", logging=logging)
                with self.assertRaises(main.HTTPException) as refused:
                    self.start(f"old-{i}")
                self.assertEqual(refused.exception.status_code, 400)
                self.assertIn("logging", refused.exception.detail)

    def test_existing_server_is_hardened_when_its_config_is_saved(self):
        self.write_legacy("old")
        config = main.InstanceConfig(**main.get_config("old"))
        with patch.object(main, "take_pre_update_snapshot", return_value=None), \
             patch.object(main, "sync_instance_mods_to_disk", new=AsyncMock(return_value={})):
            asyncio.run(main.update_config("old", config))
        service = self.service("old")
        self.assertEqual(service["user"], "1000:1000")
        self.assertNotEqual(env_of(service)["RCON_PASSWORD"], SHARED)

    def test_a_saved_password_survives_restarts(self):
        self.write_legacy("old")
        self.start("old")
        first = env_of(self.service("old"))["RCON_PASSWORD"]
        self.start("old")
        self.assertEqual(env_of(self.service("old"))["RCON_PASSWORD"], first)

    def test_duplicate_gets_its_own_password(self):
        slug = self.create("Original")
        copy = main.duplicate_instance(slug, main.DuplicateInstanceRequest(name="Copy"))["id"]
        self.assertNotEqual(env_of(self.service(slug))["RCON_PASSWORD"], env_of(self.service(copy))["RCON_PASSWORD"])

    def test_export_leaves_the_rcon_password_out(self):
        slug = self.create("Shared")
        path = main.get_instance_path(slug)
        # A stand-in value, so the test never handles a real one
        marker = "export-marker-237"
        main.set_compose_env(path, {"RCON_PASSWORD": marker})
        data = os.path.join(path, "data")
        os.makedirs(data, exist_ok=True)
        with open(os.path.join(data, "server.properties"), "w") as f:
            f.write("\n".join(["motd=Hi", "rcon." + "password=" + marker, "rcon.port=25575", ""]))
        for name in (".rcon-cli.env", ".rcon-cli.yaml"):
            with open(os.path.join(data, name), "w") as f:
                f.write(marker + "\n")
        with exports.create(path, exports.Parts(), threading.Event(), lambda _: True) as export, zipfile.ZipFile(export) as z:
            names = z.namelist()
            contents = b"".join(z.read(n) for n in names).decode()
            props = dict(line.split("=", 1) for line in z.read("data/server.properties").decode().splitlines())
        self.assertNotIn(marker, contents)
        self.assertIn("docker-compose.yml", names)
        self.assertNotIn("data/.rcon-cli.env", names)
        self.assertEqual(props["rcon.password"], "")
        self.assertEqual(props["rcon.port"], "25575")


@unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() == 0, "chown needs root, like the backend")
class PrepareDataDirTests(unittest.TestCase):
    def test_hands_everything_to_the_server_user(self):
        with tempfile.TemporaryDirectory() as folder:
            data = os.path.join(folder, "data")
            os.makedirs(os.path.join(data, "mods"))
            open(os.path.join(data, "mods", "a.jar"), "w").close()
            os.symlink("/etc/passwd", os.path.join(data, "link"))
            self.assertEqual(hardening.prepare_data_dir(data), 4)
            for path in (data, os.path.join(data, "mods"), os.path.join(data, "mods", "a.jar")):
                st = os.stat(path)
                self.assertEqual((st.st_uid, st.st_gid), (1000, 1000))
            # The link itself, never what it points at
            self.assertEqual(os.stat("/etc/passwd").st_uid, 0)
            # Already right: nothing to do
            self.assertEqual(hardening.prepare_data_dir(data), 0)


if __name__ == "__main__":
    unittest.main()
