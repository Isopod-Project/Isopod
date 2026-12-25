"""Pumpkin servers, which run their own image instead of itzg's (#88)."""
import asyncio
import json
import os
import subprocess
import tempfile
import tomllib
import unittest
from unittest import mock

from fastapi import HTTPException

from backend import backups, bedrock, exported_compose, instance_compose, main, players, pumpkin, server_hardening, server_properties

# From pumpkin.toml as Pumpkin 0.3.0 writes it
CONFIG = '''seed = "99162322"
default_difficulty = "Hard"
allow_nether = false
hardcore = false
default_gamemode = "Creative"
default_level_name = "world"
white_list = true
enforce_whitelist = true
spawn_protection = 16

# My own note
[logging]
enabled = true
color = true
file = "latest.log"

[networking.query]
enabled = false

[networking.java]
enabled = true
address = "0.0.0.0:25565"
encryption = true
online_mode = true
max_players = 7
motd = "Hi"

[networking.java.compression]
enabled = true

[pvp]
enabled = true
hurt_animation = true
'''


class ConfigTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = tmp.name

    def written(self, env, before=None):
        path = os.path.join(self.data, "pumpkin.toml")
        if before is not None:
            with open(path, "w", encoding="utf-8") as f:
                f.write(before)
        pumpkin.write_config(self.data, env)
        with open(path, encoding="utf-8") as f:
            return f.read()

    def test_a_first_start_gets_the_settings_and_what_isopod_needs(self):
        config = tomllib.loads(self.written({
            "MOTD": '§aHi "you" \\nsecond \\ line', "MAX_PLAYERS": "20", "DIFFICULTY": "hard", "MODE": "creative", "PVP": "false",
            "ENABLE_WHITELIST": "true", "SEED": "", "TYPE": "PUMPKIN"}))
        java = config["networking"]["java"]
        self.assertEqual((java["motd"], java["max_players"]), ('§aHi "you" \nsecond \\ line', 20))
        self.assertEqual((config["default_difficulty"], config["default_gamemode"]), ("Hard", "Creative"))
        self.assertEqual((config["white_list"], config["enforce_whitelist"], config["pvp"]["enabled"]), (True, True, False))
        self.assertIs(java["encryption"], True)
        self.assertIs(config["telemetry"]["enabled"], False)
        self.assertIs(config["networking"]["bedrock"]["enabled"], False)
        # Pumpkin picks one itself
        self.assertNotIn("seed", config)

    def test_everything_else_in_the_file_stays(self):
        after = self.written({"MAX_PLAYERS": "30", "ONLINE_MODE": "false", "ALLOW_FLIGHT": "true"}, CONFIG)
        self.assertIn("# My own note\n", after)
        old, new = tomllib.loads(CONFIG), tomllib.loads(after)
        self.assertEqual((new["networking"]["java"]["max_players"], new["networking"]["java"]["online_mode"]), (30, False))
        self.assertIs(new["allow_flight"], True)
        self.assertIs(new["networking"]["java"]["encryption"], False)
        self.assertEqual(new["networking"]["java"]["compression"], {"enabled": True})
        self.assertEqual(new["networking"]["query"], {"enabled": False})
        self.assertEqual((new["pvp"], new["seed"], new["default_difficulty"]), (old["pvp"], "99162322", "Hard"))
        self.assertEqual((new["logging"]["file"], new["logging"]["color"]), ("latest.log", False))
        # Nothing left to change at the next start
        self.assertEqual(self.written({"MAX_PLAYERS": "30", "ONLINE_MODE": "false", "ALLOW_FLIGHT": "true"}), after)

    def test_a_file_that_cannot_be_changed_safely_is_left_alone(self):
        for before in ("motd = [", 'networking = { java = { motd = "Hi" } }\n', '[networking.java]\nmotd = """\nHi"""\n', "[networking]\njava.motd = 'Hi'\n"):
            with self.subTest(before):
                with self.assertRaisesRegex(ValueError, "Files tab"):
                    self.written({"MOTD": "New"}, before)
                with open(os.path.join(self.data, "pumpkin.toml")) as f:
                    self.assertEqual(f.read(), before)

    def test_a_link_that_the_server_planted_is_not_written_through(self):
        outside = tempfile.NamedTemporaryFile("w", delete=False)
        self.addCleanup(os.remove, outside.name)
        outside.write("mine = 1\n")
        outside.close()
        os.symlink(outside.name, os.path.join(self.data, "pumpkin.toml"))
        with self.assertRaises(ValueError):
            pumpkin.write_config(self.data, {"MOTD": "x"})
        with open(outside.name) as f:
            self.assertEqual(f.read(), "mine = 1\n")

    def test_values_typed_into_the_environment_are_checked(self):
        for env in ({"MAX_PLAYERS": "many"}, {"PVP": "yes"}, {"MODE": "god"}, {"VIEW_DISTANCE": "9" * 5000}):
            with self.subTest(str(env)[:40]), self.assertRaises(ValueError):
                pumpkin.wanted(env)

    def test_the_server_icon_is_used_if_there_is_one(self):
        self.assertNotIn("favicon_path", self.written({}))
        open(os.path.join(self.data, "server-icon.png"), "wb").close()
        self.assertEqual(tomllib.loads(self.written({}))["favicon_path"], "server-icon.png")

    def test_the_settings_form_and_the_file_editor_read_the_file(self):
        current = server_properties.current_values(CONFIG, "PUMPKIN")
        self.assertEqual((current["MOTD"], current["MAX_PLAYERS"], current["DIFFICULTY"], current["PVP"], current["ALLOW_NETHER"]),
                         ("Hi", "7", "hard", "true", "false"))
        self.assertNotIn("SEED", current)
        self.assertEqual(server_properties.env_updates(CONFIG, {"MAX_PLAYERS": "20", "DIFFICULTY": "hard", "MODE": "survival"}, "PUMPKIN"),
                         {"MAX_PLAYERS": "7", "MODE": "creative"})
        self.assertEqual(server_properties.current_values("not [toml", "PUMPKIN"), {})
        self.assertNotIn("SPAWN_MONSTERS", {f["env"] for f in server_properties.fields("pumpkin")})


class FakeServer:
    """Its log, and what it answers to commands."""

    def __init__(self, replies):
        self.replies, self.typed, self.log = replies, [], [("2026-12-25T00:00:00.000000000Z", "00:00:00  INFO Started server; took 30ms")]

    def write(self, text):
        self.log.append((f"2026-12-25T00:00:{len(self.log):02}.000000000Z", text))

    def lines_after(self, _path, after):
        return self.log[-1:] if after is None else [line for line in self.log if line[0] > after]

    def run(self, args, **_):
        self.typed.append(args[-1])
        for text in self.replies.get(args[-1], []):
            self.write(text)
        return subprocess.CompletedProcess(args, 0, "", "")


class ConsoleTests(unittest.TestCase):
    def server(self, replies):
        fake = FakeServer(replies)
        self.enterContext(mock.patch.object(bedrock, "log_lines_after", fake.lines_after))
        self.enterContext(mock.patch.object(pumpkin.subprocess, "run", fake.run))
        self.enterContext(mock.patch.multiple(pumpkin, POLL_INTERVAL=0.001, REPLY_QUIET=0.003, REPLY_WAIT=0.03))
        self.enterContext(mock.patch.object(pumpkin, "runs_in", return_value=True))
        return fake

    def test_the_reply_is_told_from_the_log(self):
        self.server({"seed": ["00:21:19  INFO Steve joined the game", "Seed: [42]", ""]})
        self.assertEqual(pumpkin.run_command("/srv", "seed"), (True, "Seed: [42]"))
        self.assertEqual(pumpkin.run_command("/srv", "say hi"), (True, ""))

    def test_only_one_line_is_typed(self):
        fake = self.server({})
        pumpkin.run_command("/srv", "say hi\nstop\r\nop Bob")
        self.assertEqual(fake.typed, ["say hi stop op Bob"])

    def test_players_commands_say_when_they_did_nothing(self):
        self.server({"kick Bob": ["No player was found"], "op Bob": ["Made Bob a server operator"],
                     "deop Bob": ["Nothing changed. The player is not an operator"], "tell Bob hi": ["00:21:24  INFO You whisper to Bob: hi"]})
        self.assertEqual(players.rcon("/srv", "kick Bob"), (False, "No player was found"))
        self.assertEqual(players.rcon("/srv", "op Bob"), (True, "Made Bob a server operator"))
        self.assertFalse(players.rcon("/srv", "deop Bob")[0])
        self.assertTrue(players.rcon("/srv", "tell Bob hi")[0])
        # Still starting: it takes the line and says nothing
        self.assertEqual(players.rcon("/srv", "whitelist on"), (False, pumpkin.NOT_ANSWERED))

    def test_a_backup_waits_until_the_world_is_saved(self):
        fake = self.server({"save-off": ["Automatic saving is now disabled"], "save-on": ["Automatic saving is now enabled"],
                            "save-all flush": ["Saving the game (this may take a moment!)"]})
        lines_after, asked = fake.lines_after, []

        def slowly(path, after):
            asked.append(after)
            if len(asked) == 30:
                fake.write("Saved the game")
            return lines_after(path, after)
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(bedrock, "log_lines_after", slowly):
            with backups.saving_paused(folder) as is_saved:
                self.assertTrue(is_saved())
            self.assertEqual(fake.typed, ["save-off", "save-all flush", "save-on"])
            self.assertEqual(os.listdir(folder), [])

    def test_who_is_online(self):
        status = {"version": {"name": "26.4", "protocol": 778}, "players": {"max": 7, "online": 2, "sample": [
            {"name": "Steve", "id": "5627dd98-e6be-3c21-b8a8-e92344183641"}, {"name": "Alex_9", "id": "x"}]}, "description": {"text": "{é"}}
        answer = b"\xca\x50\x00\xc7\x50" + json.dumps(status, ensure_ascii=False).encode() + b"\x09\x01" + bytes(8)
        self.assertEqual(pumpkin.parse_status(answer), {"online": 2, "max": 7, "players": ["Steve", "Alex_9"]})
        for bad in (b"", b"\x00{", b"{}", b'{"players": 3}', b'{"players": {"online": "x", "max": 1}}', b'{"players": {"online": 1, "max": 1, "sample": [1]}}'):
            with self.subTest(bad):
                self.assertIsNone(pumpkin.parse_status(bad))


class ServerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name
        self.enterContext(mock.patch.object(main, "SERVERS_DIR", tmp.name))
        self.enterContext(mock.patch.object(main, "validate_game_port", return_value=None))
        self.enterContext(mock.patch.object(main, "take_pre_update_snapshot", return_value=None))
        self.enterContext(mock.patch.object(main, "probe_instance_running", return_value=(False, None)))
        self.enterContext(mock.patch.object(main, "_containers_up", return_value=False))
        self.enterContext(mock.patch.object(main, "get_minecraft_uuid", side_effect=lambda name: f"id-of-{name}"))

    def service(self):
        with open(os.path.join(self.folder, "srv", "docker-compose.yml")) as f:
            service = instance_compose.read_yaml(f)["services"]["mc"]
        return service, main.env_as_dict(service["environment"])

    def create(self, version="latest", **more):
        return asyncio.run(main.create_instance(main.CreateInstanceRequest(
            **{"name": "srv", "template": "pumpkin", "port": 25565, "version": version, "eula_accepted": True, **more})))

    def save(self, image=None, **changes):
        service, env = self.service()
        return asyncio.run(main.update_config("srv", main.InstanceConfig(image=image or service["image"], environment={**env, **changes})))

    def data(self, *parts):
        return os.path.join(self.folder, "srv", "data", *parts)

    def start(self):
        done = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.object(main, "_compose_up", return_value=done), mock.patch.object(main, "_back_up_before_start", return_value=None), \
                mock.patch.object(main, "bedrock_advertise_address", mock.AsyncMock(return_value=None)):
            return asyncio.run(main.start_instance("srv"))

    def test_a_new_server_runs_the_pinned_image_locked_down(self):
        self.create(memory="2G", properties={"MAX_PLAYERS": "5"})
        service, env = self.service()
        self.assertEqual(service["image"], server_hardening.pumpkin_image("latest"))
        self.assertRegex(service["image"], r"^ghcr\.io/pumpkin-mc/pumpkin:\d+\.\d+\.\d+$")
        self.assertEqual((service["working_dir"], service["stdin_open"], service["read_only"], service["cap_drop"], service["user"]),
                         ("/data", True, True, ["ALL"], "1000:1000"))
        self.assertGreater(service["mem_limit"], 2 * 1024 ** 3)
        self.assertEqual((env["TYPE"], env["MAX_PLAYERS"], env["VIEW_DISTANCE"], env["MOTD"]), ("PUMPKIN", "5", "10", "srv Hosted by Isopod"))
        self.assertNotIn("RCON_PASSWORD", env)
        main.validate_start_compose({"services": {"mc": service}}, os.path.join(self.folder, "srv"))

    def test_a_server_without_a_data_folder_yet_starts(self):
        self.create()
        self.assertFalse(os.path.exists(self.data()))
        self.start()
        self.assertTrue(os.path.isfile(self.data("pumpkin.toml")))

    def test_start_writes_the_settings_and_who_may_join(self):
        self.create(whitelist_enabled=True, whitelist_users=["Steve"])
        self.start()
        with open(self.data("pumpkin.toml"), "rb") as f:
            config = tomllib.load(f)
        self.assertEqual((config["white_list"], config["networking"]["java"]["max_players"]), (True, 20))
        with open(self.data("data", "whitelist.json")) as f:
            self.assertEqual(json.load(f), [{"uuid": "id-of-Steve", "name": "Steve"}])
        # Where the other servers have it
        self.assertFalse(os.path.exists(self.data("whitelist.json")))

    def test_every_entry_gets_an_id(self):
        self.create()
        os.makedirs(self.data("data"))
        with open(self.data("data", "ops.json"), "w") as f:
            json.dump([{"uuid": "", "name": "InGame", "level": 4}], f)
        with open(self.data("users.json"), "w") as f:
            json.dump([{"name": "Alex", "uuid": None, "level": 4, "is_op": True, "whitelisted": True, "active": True}], f)
        self.start()
        for file, names in (("ops.json", ["InGame", "Alex"]), ("whitelist.json", ["Alex"])):
            with open(self.data("data", file)) as f:
                self.assertEqual([(e["name"], e["uuid"]) for e in json.load(f)], [(n, f"id-of-{n}") for n in names])

    def test_player_changes_and_bans_use_its_own_folder(self):
        self.create()
        main.update_instance_users("srv", [main.WhitelistUser(name="Steve", uuid="069a79f444e94726a5befca90e38aaf5", is_op=True)], whitelist_enabled=True)
        with open(self.data("data", "ops.json")) as f:
            self.assertEqual(json.load(f)[0]["uuid"], "069a79f4-44e9-4726-a5be-fca90e38aaf5")
        self.assertEqual(self.service()[1]["ENABLE_WHITELIST"], "true")
        with open(self.data("data", "banned-players.json"), "w") as f:
            json.dump([{"uuid": "x", "name": "Bob", "reason": "rude"}], f)
        self.assertEqual([ban["name"] for ban in main.get_banned_players("srv")], ["Bob"])
        main.player_action("srv", "Bob", main.PlayerActionRequest(action="pardon"))
        self.assertEqual(main.get_banned_players("srv"), [])

    def test_a_planted_link_does_not_get_the_access_files(self):
        self.create()
        os.makedirs(self.data())
        with tempfile.TemporaryDirectory() as outside:
            os.symlink(outside, self.data("data"))
            with self.assertRaises(HTTPException):
                main.update_instance_users("srv", [main.WhitelistUser(name="Steve", uuid="x")], whitelist_enabled=True)
            self.start()
            self.assertEqual(os.listdir(outside), [])

    def test_versions_and_packs_it_does_not_have_are_refused(self):
        for more in ({"version": "1.21.4"}, {"modrinth_id": "abc"}):
            with self.subTest(more), self.assertRaises(HTTPException) as caught:
                self.create(**more)
            self.assertEqual(caught.exception.status_code, 400)
        self.assertEqual(os.listdir(self.folder), [])
        self.create("26.4")
        with self.assertRaises(HTTPException) as caught:
            self.save(VERSION="1.8")
        self.assertIn("no Pumpkin for Minecraft 1.8", caught.exception.detail)
        offered = asyncio.run(main.get_loader_versions("PUMPKIN"))
        self.assertEqual([entry["minecraft"] for entry in offered], list(server_hardening.PUMPKIN_RELEASES))

    def test_it_stays_a_pumpkin_server(self):
        self.create()
        for changes in ({"TYPE": "PAPER"}, {"TYPE": ""}):
            with self.subTest(changes), self.assertRaises(HTTPException):
                self.save(**changes)
        for image in ("itzg/minecraft-server", "evil/pumpkin", "ghcr.io/pumpkin-mc/pumpkin@sha256:" + "0" * 64):
            with self.subTest(image), self.assertRaises(HTTPException):
                self.save(image=image)
        self.save(image="ghcr.io/pumpkin-mc/pumpkin:nightly", MAX_PLAYERS="9")
        service, env = self.service()
        self.assertEqual((service["image"], env["MAX_PLAYERS"]), (server_hardening.pumpkin_image("latest"), "9"))
        self.assertNotIn("MODRINTH_ALLOWED_VERSION_TYPE", env)

    def test_another_server_does_not_become_one(self):
        self.create(template="vanilla")
        with self.assertRaises(HTTPException):
            self.save(TYPE="PUMPKIN")

    def test_an_export_comes_back_with_the_pinned_image(self):
        config, dropped = exported_compose.rebuild({"services": {"mc": {
            "image": "ghcr.io/pumpkin-mc/pumpkin:nightly", "environment": {"TYPE": "PUMPKIN", "VERSION": "latest"}, "working_dir": "/data",
            "stdin_open": True, "volumes": ["./data:/data"], "ports": ["25570:25565"]}}}, "srv", main.default_java_image, lambda _: (1, 65535))
        service = config["services"]["mc"]
        server_hardening.apply(service, False)
        self.assertEqual((service["image"], service["working_dir"], dropped), (server_hardening.pumpkin_image("latest"), "/data", []))
        stolen, dropped = exported_compose.rebuild({"services": {"mc": {
            "image": "evil/x", "environment": {"TYPE": "PUMPKIN"}, "working_dir": "/"}}}, "srv", main.default_java_image, lambda _: (1, 65535))
        self.assertEqual(stolen["services"]["mc"]["image"], server_hardening.pumpkin_image("latest"))
        self.assertEqual(dropped, ["image evil/x", "working_dir"])

    def test_the_world_it_runs_is_the_one_in_its_config(self):
        self.create()
        os.makedirs(self.data())
        with open(self.data("pumpkin.toml"), "w") as f:
            f.write('default_level_name = "Cave"\n')
        path = os.path.join(self.folder, "srv")
        self.assertEqual(main.world_env(path)["LEVEL"], "Cave")
        self.save(LEVEL="Next")
        self.assertEqual(main.world_env(path)["LEVEL"], "Next")
        with mock.patch.object(main, "_containers_up", return_value=True):
            self.assertEqual(main.world_env(path)["LEVEL"], "Cave")

    def test_its_ready_line_counts(self):
        self.assertTrue(main._is_ready_line(b"00:14:01  INFO Server is now running. Connect using port: Java Edition: 0.0.0.0:25565"))
        self.assertFalse(main._is_ready_line(b"00:14:01  INFO <chat> Bob: Server is now running. Connect using port:"))

    def test_its_memory_is_no_java_heap(self):
        self.create()
        with mock.patch.object(main, "get_docker_client"), mock.patch.object(main.resource_usage, "collect") as collect, \
                mock.patch.object(main, "list_instances", return_value=[mock.Mock(id="srv", path=os.path.join(self.folder, "srv"))]):
            main.read_resource_usage()
        self.assertEqual(collect.call_args.args[2], {"srv": None})

    def test_mods_are_refused(self):
        self.create()
        with self.assertRaises(HTTPException):
            main._java_env("srv")


if __name__ == "__main__":
    unittest.main()
