"""Server settings and the file editor's save endpoint (#89)."""
import asyncio
import json
import os
import tempfile
import unittest
from unittest.mock import patch

import yaml
from fastapi import HTTPException
from backend import main, server_properties


def write_compose(folder, slug, env):
    os.makedirs(os.path.join(folder, slug, "data"), exist_ok=True)
    with open(os.path.join(folder, slug, "docker-compose.yml"), "w") as f:
        yaml.dump({"services": {"mc": {"image": "itzg/minecraft-server", "environment": env}}}, f)


def compose_env(folder, slug):
    with open(os.path.join(folder, slug, "docker-compose.yml")) as f:
        return main.env_as_dict(yaml.safe_load(f)["services"]["mc"]["environment"])


class ParseTests(unittest.TestCase):
    def test_separators_comments_and_escapes(self):
        props = server_properties.parse(
            "#Minecraft server properties\n! also a comment\n"
            "motd=\\u00A7aHello\\: world\nmax-players = 8\nview-distance:12\npvp false\nlevel-name=\n")
        self.assertEqual(props["motd"], "§aHello: world")
        self.assertEqual(props["max-players"], "8")
        self.assertEqual(props["view-distance"], "12")
        self.assertEqual(props["pvp"], "false")
        self.assertEqual(props["level-name"], "")

    def test_env_updates_only_for_variables_that_are_set(self):
        content = "max-players=8\nview-distance=12\ndifficulty=HARD\npvp=true\n"
        env = {"MAX_PLAYERS": "20", "DIFFICULTY": "hard", "PVP": "true"}
        # VIEW_DISTANCE isn't set, so the image leaves the file's value alone
        self.assertEqual(server_properties.env_updates(content, env, "VANILLA"), {"MAX_PLAYERS": "8"})

    def test_a_second_motd_line_and_capitals_are_kept(self):
        self.assertEqual(server_properties.env_updates("motd=\\u00a7aOne\\ntwo\n", {"MOTD": "One"}, "VANILLA"), {"MOTD": "\u00a7aOne\\ntwo"})
        self.assertEqual(server_properties.env_updates("motd=one\\ntwo\n", {"MOTD": "one\\ntwo"}, "VANILLA"), {})
        self.assertEqual(server_properties.env_updates("motd=HELLO\n", {"MOTD": "hello"}, "VANILLA"), {"MOTD": "HELLO"})

    def test_bedrock_uses_its_own_names(self):
        content = "server-name=Cave\ngamemode=creative\n"
        env = {"SERVER_NAME": "Old", "GAMEMODE": "survival", "MODE": "survival"}
        self.assertEqual(server_properties.env_updates(content, env, "BEDROCK"),
                         {"SERVER_NAME": "Cave", "GAMEMODE": "creative"})


class ValidateTests(unittest.TestCase):
    def test_normalises_and_drops_blanks(self):
        self.assertEqual(
            server_properties.validate({"MAX_PLAYERS": " 12 ", "PVP": "FALSE", "DIFFICULTY": "Hard", "MOTD": ""}, "VANILLA"),
            {"MAX_PLAYERS": "12", "PVP": "false", "DIFFICULTY": "hard"})

    def test_rejects_bad_values(self):
        for values in ({"MAX_PLAYERS": "0"}, {"VIEW_DISTANCE": "ten"}, {"PVP": "maybe"},
                       {"MODE": "hardcore"}, {"MOTD": "a\nb"}, {"JVM_OPTS": "-Xmx99G"},
                       {"GAMEMODE": "creative"}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                server_properties.validate(values, "VANILLA")

    def test_bedrock_fields(self):
        self.assertEqual(server_properties.validate({"TICK_DISTANCE": "6"}, "BEDROCK"), {"TICK_DISTANCE": "6"})
        with self.assertRaises(ValueError):
            server_properties.validate({"MODE": "creative"}, "BEDROCK")

    def test_fields_send_the_limits_that_are_checked(self):
        for server_type in ("VANILLA", "BEDROCK", "PUMPKIN"):
            for field in server_properties.fields(server_type):
                with self.subTest(env=field["env"], server_type=server_type):
                    if field["type"] == "number":
                        self.assertIsNotNone(field["min"])
                        self.assertIsNotNone(field["max"])
                    self.assertEqual(field["max_length"],
                                     server_properties.MAX_TEXT_LENGTH if field["type"] == "text" else None)


class InstanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = self.tmp.name
        self.patches = [patch.object(main, "SERVERS_DIR", self.folder),
                        patch.object(main, "get_settings", return_value={}),
                        patch.object(main, "instance_is_running", return_value=False),
                        patch.object(main.instance_compose, "uses_host_docker", return_value=False)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def save(self, path, content, slug="srv"):
        return main.save_file_content(slug, main.FileWriteRequest(path=path, content=content))

    def test_saves_a_file_inside_the_instance(self):
        write_compose(self.folder, "srv", ["TYPE=PAPER"])
        target = os.path.join(self.folder, "srv", "data", "ops.json")
        with open(target, "w") as f:
            f.write("[]")
        os.chmod(target, 0o700)
        result = self.save("data/ops.json", '[{"name": "Steve"}]')
        with open(target) as f:
            self.assertEqual(json.load(f), [{"name": "Steve"}])
        self.assertEqual(os.stat(target).st_mode & 0o777, 0o700)
        self.assertEqual(result, {"message": "Saved", "restart_required": False, "synced_env": [], "environment": {}})

    def test_refuses_paths_outside_the_instance(self):
        write_compose(self.folder, "srv", ["TYPE=PAPER"])
        write_compose(self.folder, "other", ["TYPE=PAPER"])
        with open(os.path.join(self.folder, "other", "data", "server.properties"), "w") as f:
            f.write("pvp=true\n")
        os.symlink(os.path.join(self.folder, "other", "data"), os.path.join(self.folder, "srv", "data", "link"))
        for path in ("../other/data/server.properties", "/../other/data/server.properties",
                     "data/link/server.properties"):
            with self.subTest(path=path), self.assertRaises(HTTPException) as caught:
                self.save(path, "pvp=false\n")
            self.assertEqual(caught.exception.status_code, 403)
        with open(os.path.join(self.folder, "other", "data", "server.properties")) as f:
            self.assertEqual(f.read(), "pvp=true\n")

    def test_refuses_compose_files_and_missing_or_large_files(self):
        write_compose(self.folder, "srv", ["TYPE=PAPER"])
        with open(os.path.join(self.folder, "srv", ".env"), "w") as f:
            f.write("")
        for path, code in (("docker-compose.yml", 400), ("./docker-compose.yml", 400), (".env", 400),
                           ("data/missing.txt", 404), ("data", 404)):
            with self.subTest(path=path), self.assertRaises(HTTPException) as caught:
                self.save(path, "x")
            self.assertEqual(caught.exception.status_code, code)
        with open(os.path.join(self.folder, "srv", "data", "big.txt"), "w") as f:
            f.write("")
        with self.assertRaises(HTTPException) as caught:
            self.save("data/big.txt", "x" * (main.MAX_EDIT_BYTES + 1))
        self.assertEqual(caught.exception.status_code, 413)

    def test_server_properties_edit_updates_env_vars_that_are_set(self):
        write_compose(self.folder, "srv", ["TYPE=PAPER", "MAX_PLAYERS=20", "MOTD=Old", "DIFFICULTY=easy"])
        target = os.path.join(self.folder, "srv", "data", "server.properties")
        with open(target, "w") as f:
            f.write("max-players=20\nmotd=Old\ndifficulty=easy\n")
        result = self.save("data/server.properties", "max-players=8\nmotd=Cost $5\ndifficulty=easy\nview-distance=4\n")
        self.assertEqual(result["synced_env"], ["MAX_PLAYERS", "MOTD"])
        self.assertEqual(result["environment"], {"MAX_PLAYERS": "8", "MOTD": "Cost $5"})
        env = compose_env(self.folder, "srv")
        self.assertEqual(env["MAX_PLAYERS"], "8")
        self.assertEqual(env["MOTD"], "Cost $$5")
        self.assertNotIn("VIEW_DISTANCE", env)
        # Saving the same file again changes nothing: $$ in the compose file is a single $
        self.assertEqual(self.save("data/server.properties", "max-players=8\nmotd=Cost $5\n")["synced_env"], [])

    def test_instance_server_properties_reads_current_values(self):
        write_compose(self.folder, "bed", ["TYPE=BEDROCK", "SERVER_NAME=Cave"])
        with open(os.path.join(self.folder, "bed", "data", "server.properties"), "w") as f:
            f.write("server-name=Cave\ntick-distance=6\n")
        result = main.instance_server_properties("bed")
        self.assertTrue(result["bedrock"])
        self.assertEqual(result["current"], {"SERVER_NAME": "Cave", "TICK_DISTANCE": "6"})
        self.assertIn("TICK_DISTANCE", [f["env"] for f in result["fields"]])

    def test_create_applies_advanced_settings(self):
        asyncio.run(main.create_instance(main.CreateInstanceRequest(
            name="Props", template="vanilla", port=25565, eula_accepted=True,
            properties={"MAX_PLAYERS": "5", "MOTD": "Hi $USER", "DIFFICULTY": "hard", "PVP": ""})))
        env = compose_env(self.folder, "props")
        self.assertEqual(env["MAX_PLAYERS"], "5")
        self.assertEqual(env["MOTD"], "Hi $$USER")
        self.assertEqual(env["DIFFICULTY"], "hard")
        self.assertNotIn("PVP", env)

    def test_create_and_config_keep_literal_environment(self):
        name = "Lobby ${SERVERS_DIR}"
        seed = "cost $$5"
        result = asyncio.run(main.create_instance(main.CreateInstanceRequest(
            name=name, template="vanilla", port=25565, eula_accepted=True, seed=seed)))
        slug = result["id"]
        self.assertEqual(compose_env(self.folder, slug)["MOTD"], "Lobby $${SERVERS_DIR} Hosted by Isopod")
        self.assertEqual(compose_env(self.folder, slug)["SEED"], "cost $$$$5")
        for _ in range(2):
            config = main.get_config(slug)
            env = config["environment"]
            self.assertEqual(env["SEED"], seed)
            self.assertEqual(env["MOTD"], name + " Hosted by Isopod")
            env["CUSTOM"] = "${CF_API_KEY} $$ $HOME"
            asyncio.run(main.update_config(slug, main.InstanceConfig(**config)))
            self.assertEqual(compose_env(self.folder, slug)["CUSTOM"], "$${CF_API_KEY} $$$$ $$HOME")
            self.assertEqual(main.get_config(slug)["environment"]["CUSTOM"], env["CUSTOM"])

    def test_create_bedrock_applies_its_settings(self):
        asyncio.run(main.create_instance(main.CreateInstanceRequest(
            name="Bed", template="bedrock", port=19132, eula_accepted=True,
            properties={"ALLOW_CHEATS": "true"})))
        self.assertEqual(compose_env(self.folder, "bed")["ALLOW_CHEATS"], "true")

    def test_create_with_a_bad_setting_writes_nothing(self):
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(main.create_instance(main.CreateInstanceRequest(
                name="Bad", template="vanilla", port=25565, eula_accepted=True,
                properties={"VIEW_DISTANCE": "99"})))
        self.assertEqual(caught.exception.status_code, 400)
        self.assertFalse(os.path.exists(os.path.join(self.folder, "bad")))

    def test_import_applies_advanced_settings(self):
        import io, zipfile
        from fastapi import UploadFile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("world/level.dat", b"x")
        buf.seek(0)
        result = asyncio.run(main.import_instance(
            file=UploadFile(file=buf, filename="world.zip"), name="Imported", port=None, difficulty=None,
            gamemode=None, seed=None, level_type=None, generate_structures=None, memory=None, group=None,
            eula_accepted="true", properties=json.dumps({"MAX_PLAYERS": "3", "HARDCORE": "true"})))
        env = compose_env(self.folder, result["id"])
        self.assertEqual((env["MAX_PLAYERS"], env["HARDCORE"]), ("3", "true"))


if __name__ == "__main__":
    unittest.main()


class UpdateConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = self.tmp.name
        self.patches = [patch.object(main, "SERVERS_DIR", self.folder),
                        patch.object(main.instance_compose, "uses_host_docker", return_value=False)]
        for p in self.patches:
            p.start()
        write_compose(self.folder, "srv", ["TYPE=VANILLA", "MODE=0", "MAX_PLAYERS=20"])

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def update(self, env):
        return asyncio.run(main.update_config("srv", main.InstanceConfig(image="itzg/minecraft-server", environment=env)))

    def test_changed_settings_are_checked_and_unchanged_ones_kept(self):
        # MODE=0 isn't a value the form offers, but it's unchanged, so saving still works
        self.update({"TYPE": "VANILLA", "MODE": "0", "MAX_PLAYERS": "12"})
        self.assertEqual(compose_env(self.folder, "srv")["MAX_PLAYERS"], "12")
        with self.assertRaises(HTTPException) as caught:
            self.update({"TYPE": "VANILLA", "MODE": "0", "MAX_PLAYERS": "-5"})
        self.assertEqual(caught.exception.status_code, 400)
        self.assertEqual(compose_env(self.folder, "srv")["MAX_PLAYERS"], "12")
