"""Hostnames for servers, on one port (#61)."""
import asyncio
import json
import os
import tempfile
import unittest
from unittest.mock import patch

import docker
import yaml
from fastapi import HTTPException

from backend import hostname_proxy, main


class FakeContainer:
    def __init__(self, client, labels, options):
        self.client, self.labels, self.options, self.status, self.signals = client, labels, options, "created", []
        self.id = f"c{client.made}"

    def start(self):
        if self.client.start_error:
            raise docker.errors.APIError(self.client.start_error)
        self.status = "running"

    def reload(self):
        if self.client.stops_at_once:
            self.status = "restarting"

    def remove(self, force=False):
        if self.client.remove_error:
            raise docker.errors.APIError(self.client.remove_error)
        self.client.container = None

    def kill(self, signal):
        self.signals.append(signal)


class FakeDocker:
    """Docker's answers for one container and one image."""
    def __init__(self):
        self.container, self.made, self.has_image, self.pull_error, self.start_error = None, 0, False, None, None
        self.stops_at_once, self.remove_error = False, None
        self.containers = self.images = self
        # The low-level client, which lists the servers that run
        self.api, self.running = self.Api(self), {}

    class Api:
        def __init__(self, client):
            self.client = client

        def containers(self, filters):
            return [{"Labels": {"com.docker.compose.project.working_dir": folder}, "Ports": [
                {"PrivatePort": 19132, "Type": "udp"}, {"PrivatePort": 25565, "PublicPort": port, "Type": "tcp"}]}
                for folder, port in self.client.running.items()]

    def get(self, name):
        if name == hostname_proxy.IMAGE:
            if not self.has_image:
                raise docker.errors.ImageNotFound("no")
        elif self.container is None:
            raise docker.errors.NotFound("no")
        return self.container

    def pull(self, name):
        if self.pull_error:
            raise docker.errors.APIError(self.pull_error)
        self.has_image = True

    def create(self, image, labels, **options):
        self.made += 1
        self.container = FakeContainer(self, labels, options)
        return self.container


class HostnameProxyTests(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(tempfile.TemporaryDirectory())
        self.docker = FakeDocker()
        self.enterContext(patch.object(main, "SERVERS_DIR", self.folder))
        self.enterContext(patch.object(hostname_proxy, "START_SECONDS", 0))
        self.enterContext(patch.object(main, "get_docker_client", return_value=self.docker))
        self.enterContext(patch.object(main.instance_compose, "uses_host_docker", return_value=False))
        self.proxy = hostname_proxy.HostnameProxy(lambda: self.folder, lambda: self.docker, main._hostname_servers)
        self.enterContext(patch.object(main, "hostnames", self.proxy))
        self.server("smp", 25566)
        self.server("creative", 25567)
        self.server("rock", 19132, "BEDROCK")

    def server(self, slug, port, kind="PAPER"):
        path = os.path.join(self.folder, slug)
        os.makedirs(path, exist_ok=True)
        with open(os.path.join(path, "docker-compose.yml"), "w") as f:
            yaml.safe_dump({"services": {"mc": {"image": "itzg/minecraft-server", "ports": [f"{port}:25565"], "environment": [f"TYPE={kind}"]}}}, f)
        main.save_instance_meta(path, {"name": slug.upper()})

    def turn_on(self, port=25565, default=None, enabled=True):
        return main.save_hostname_proxy(main.HostnameProxyRequest(enabled=enabled, port=port, default_server=default))

    def name(self, slug, hostname, on=True):
        return main.save_server_hostname(slug, main.HostnameRequest(on=on, hostname=hostname))

    def routes(self):
        with open(os.path.join(self.folder, ".isopod_hostname_proxy", "routes.json")) as f:
            return json.load(f)

    def refused(self, code, call, *args, **kwargs):
        with self.assertRaises(HTTPException) as e:
            call(*args, **kwargs)
        self.assertEqual(e.exception.status_code, code)
        return e.exception.detail

    def test_it_is_off_until_it_is_turned_on(self):
        self.name("smp", "smp.example.com")
        self.proxy.sync()
        self.assertEqual((self.docker.made, main.get_hostname_proxy()["status"]), (0, "off"))
        self.assertIsNone(self.proxy.address("smp"))
        self.assertNotIn(25565, main.used_host_ports())

    def test_players_reach_servers_by_hostname(self):
        self.assertEqual(self.turn_on(default="creative")["status"], "starting")
        self.name("smp", " SMP.Example.com. ")
        self.name("creative", "off.example.com", on=False)
        self.proxy.sync()
        self.assertEqual(self.routes(), {
            "mappings": {"smp.example.com": "host.docker.internal:25566"}, "default-server": "host.docker.internal:25567"})
        options = self.docker.container.options
        self.assertEqual((options["ports"], options["cap_drop"], options["read_only"]), ({"25565/tcp": 25565}, ["ALL"], True))
        self.assertEqual(main.get_hostname_proxy()["status"], "running")
        self.assertEqual((self.proxy.address("smp"), self.proxy.address("creative")), ("smp.example.com", None))
        # The container's own user can get to the file and read it
        self.assertEqual(options["user"], "1000:1000")
        self.assertEqual(os.stat(os.path.join(self.folder, ".isopod_hostname_proxy")).st_mode & 0o777, 0o755)
        self.assertEqual(os.stat(os.path.join(self.folder, ".isopod_hostname_proxy", "routes.json")).st_mode & 0o444, 0o444)

    def test_a_change_keeps_the_container_and_its_players(self):
        self.turn_on()
        self.proxy.sync()
        container = self.docker.container
        self.proxy.sync()
        self.assertEqual(container.signals, [])
        self.name("smp", "smp.example.com")
        self.proxy.sync()
        self.proxy.sync()
        self.assertEqual((container.signals, self.docker.container), (["SIGHUP"], container))
        # Changed without Isopod's own form
        self.server("smp", 25570)
        self.proxy.sync()
        self.assertEqual(self.routes()["mappings"], {"smp.example.com": "host.docker.internal:25570"})
        self.name("smp", "", on=False)
        self.proxy.sync()
        self.assertEqual((self.routes()["mappings"], len(container.signals)), ({}, 3))

    def test_another_port(self):
        self.turn_on()
        self.name("smp", "smp.example.com")
        self.proxy.sync()
        self.turn_on(port=25580)
        self.assertIsNone(self.proxy.address("smp"))
        self.proxy.sync()
        self.assertEqual((self.docker.made, self.docker.container.options["ports"]), (2, {"25565/tcp": 25580}))
        self.assertEqual(self.proxy.address("smp"), "smp.example.com:25580")
        self.turn_on(port=25580, enabled=False)
        self.proxy.sync()
        self.assertIsNone(self.docker.container)

    def test_a_stopped_container_is_started_again(self):
        self.turn_on()
        self.proxy.sync()
        self.docker.container.status = "exited"
        self.proxy.sync()
        self.assertEqual((self.docker.made, self.docker.container.status), (2, "running"))

    def test_no_server_shares_its_port(self):
        self.assertIn("SMP uses port 25566", self.refused(409, self.turn_on, port=25566))
        self.refused(400, self.turn_on, port=80)
        self.assertEqual(self.proxy.status(), "off")
        self.turn_on()
        self.assertEqual(main.game_ports()["port"], 25568)
        self.assertIn("used for hostnames", self.refused(409, main.validate_game_port, 25565, False))
        # Turning it off works, whatever has the port by now
        self.server("smp", 25565)
        self.turn_on(enabled=False)

    def test_problems(self):
        self.turn_on()
        self.docker.pull_error = "dial tcp"
        self.proxy.sync()
        self.assertIn("couldn't download", main.get_hostname_proxy()["problem"])
        self.docker.pull_error, self.docker.start_error = None, "Bind for 0.0.0.0:25565 failed: port is already allocated"
        self.proxy.sync()
        self.assertEqual((self.proxy.status(), self.proxy.problem, self.docker.container), ("problem", "Another program already uses the port.", None))
        self.docker.start_error, self.docker.stops_at_once = None, True
        self.proxy.sync()
        self.assertEqual((self.proxy.status(), self.docker.container), ("problem", None))
        self.docker.stops_at_once = False
        self.proxy.sync()
        self.assertEqual((self.proxy.status(), self.proxy.problem), ("running", None))
        # Fine a moment ago, but it keeps stopping
        self.docker.container.status, self.docker.stops_at_once = "restarting", True
        self.proxy.sync()
        self.assertEqual(self.proxy.status(), "problem")
        self.docker.stops_at_once = False
        self.proxy.sync()
        # Turned off, but it's still there
        self.docker.remove_error = "busy"
        self.turn_on(enabled=False)
        self.proxy.sync()
        self.assertEqual(self.proxy.status(), "problem")
        self.docker.remove_error = None
        self.proxy.sync()
        self.assertEqual(self.proxy.status(), "off")

    def test_a_running_server_has_its_old_port_until_it_restarts(self):
        path = os.path.join(self.folder, "smp")
        self.docker.running = {path: 25565, "/elsewhere/creative": 1}
        self.turn_on()
        self.name("smp", "smp.example.com")
        self.name("creative", "c.example.com")
        self.proxy.sync()
        self.assertIn("SMP still runs on port 25565. Restart it", self.proxy.problem)
        self.docker.running = {path: 25570}
        self.proxy.sync()
        self.assertEqual(self.routes()["mappings"], {"c.example.com": "host.docker.internal:25567", "smp.example.com": "host.docker.internal:25570"})
        self.docker.running = {}
        self.proxy.sync()
        self.assertEqual(self.routes()["mappings"]["smp.example.com"], "host.docker.internal:25566")

    def test_a_container_of_someone_else_is_left_alone(self):
        theirs = self.docker.create("x", {})
        self.proxy.sync()
        self.turn_on()
        self.proxy.sync()
        self.assertIs(self.docker.container, theirs)
        self.assertIn("already called", self.proxy.problem)

    def test_one_server_for_each_hostname(self):
        self.name("smp", "smp.example.com", on=False)
        self.assertIn("already has", self.refused(409, self.name, "creative", "SMP.example.com"))
        self.assertIn("Bedrock", self.refused(400, self.name, "rock", "rock.example.com"))
        self.refused(400, self.name, "smp", "")
        self.refused(404, self.turn_on, default="gone")
        # After someone edited a file
        self.name("smp", "smp.example.com")
        main.save_instance_meta(os.path.join(self.folder, "creative"), {"hostname_proxy": {"hostname": "smp.example.com", "on": True, "default": True}})
        shown = {s["id"]: s["conflict"] for s in main.get_hostname_proxy()["servers"]}
        self.assertEqual(shown, {"creative": False, "smp": True})
        self.turn_on(default="creative")
        self.proxy.sync()
        self.assertEqual((self.proxy.address("creative"), self.proxy.address("smp")), ("smp.example.com", None))
        # The one that lost can be turned off as it is
        self.assertFalse(self.name("smp", "smp.example.com", on=False)["on"])

    def test_a_restored_server_takes_nothing_back(self):
        self.turn_on(default="creative")
        self.name("creative", "smp.example.com")
        token = main.trash.put(self.folder, os.path.join(self.folder, "creative"))
        self.turn_on(default="smp")
        self.name("smp", "smp.example.com")
        main.restore_deleted_server(token)
        self.assertEqual(main.get_server_hostname("creative")["hostname"], "")
        self.assertEqual(main.get_hostname_proxy()["default_server"], "smp")
        self.assertEqual({s["id"]: s["on"] for s in main.get_hostname_proxy()["servers"]}, {"creative": False, "smp": True})

    def test_nobody_takes_what_a_returning_server_has(self):
        server = hostname_proxy.Server("a", "A", 1, "other.example.com", True, False)
        self.assertIsNone(hostname_proxy.taken_away({"hostname_proxy": {"hostname": "smp.example.com", "on": True, "default": True}}, [server]))

    def test_a_port_that_another_server_still_runs_on_leads_nowhere(self):
        """SMP was moved off 25566 but not restarted, and Creative was given it."""
        self.server("smp", 25568)
        self.server("creative", 25566)
        self.docker.running = {os.path.join(self.folder, "smp"): 25566}
        self.turn_on(default="creative")
        self.name("smp", "smp.example.com")
        self.name("creative", "c.example.com")
        self.proxy.sync()
        self.assertEqual(self.routes(), {"mappings": {"smp.example.com": "host.docker.internal:25566"}})
        self.assertIsNone(self.proxy.address("creative"))

    def test_a_stopped_server_with_its_port_does_not_stop_it(self):
        self.turn_on()
        self.name("creative", "c.example.com")
        self.server("smp", 25565)
        self.name("smp", "smp.example.com")
        self.proxy.sync()
        self.assertEqual((self.proxy.status(), list(self.routes()["mappings"])), ("running", ["c.example.com"]))

    def test_a_restored_snapshot_gets_a_free_port(self):
        self.turn_on()
        path = os.path.join(self.folder, "smp")

        def restore(*_):
            self.server("smp", 25565)
            return ["world"]
        with patch.object(main, "is_instance_running", return_value=False), patch.object(main.backups, "restore_backup", restore):
            answer = asyncio.run(main.restore_backup("smp", "snapshot-1.zip"))
        self.assertEqual(answer["moved_ports"], [[25565, 25566]])
        self.assertEqual(main.get_config("smp")["port"], 25566)
        self.assertTrue(os.path.isdir(path))

    def test_a_port_that_was_taken_while_a_server_was_saved(self):
        config = main.InstanceConfig(image="", environment={"TYPE": "PAPER"}, port=25565)

        async def meanwhile(*_):
            pass
        real = main.describe_update

        def turned_on(*args):
            # Between the first check and the save
            self.assertIsNone(self.proxy.reserved_port())
            return real(*args)

        def apply(env, old):
            self.proxy.save(True, 25565)
        with patch.object(main, "describe_update", turned_on), patch.object(main.jvm_options, "apply_settings", apply), \
                patch.object(main, "sync_instance_mods_to_disk", meanwhile):
            self.refused(409, lambda: asyncio.run(main.update_config("smp", config)))
        self.assertEqual(main.get_config("smp")["port"], 25566)

    def test_an_edited_compose_file_does_not_stop_the_others(self):
        self.turn_on()
        self.name("smp", "smp.example.com")
        for text in ("services: {mc: {environment: {TYPE: true}, ports: [x]}}", "services: {mc: 5}", "services: [1]", "- a", "\x00"):
            with open(os.path.join(self.folder, "creative", "docker-compose.yml"), "w") as f:
                f.write(text)
            self.proxy.sync()
            self.assertEqual((self.proxy.status(), list(self.routes()["mappings"])), ("running", ["smp.example.com"]), text)
            main.get_hostname_proxy()
        with patch.object(self.proxy, "_servers", side_effect=RuntimeError("odd")):
            self.proxy.sync()
        self.assertEqual(self.proxy.status(), "problem")

    def test_the_default_moves(self):
        self.turn_on(default="smp")
        self.assertEqual(self.turn_on(default="creative")["default_server"], "creative")
        self.assertFalse(hostname_proxy.read_meta(main.get_instance_meta(os.path.join(self.folder, "smp")))["default"])
        # Saving the hostname keeps it
        self.name("creative", "c.example.com")
        self.assertEqual(main.get_hostname_proxy()["default_server"], "creative")
        self.assertIsNone(self.turn_on()["default_server"])

    def test_a_copy_has_no_hostname(self):
        self.name("smp", "smp.example.com")
        path = os.path.join(self.folder, "smp")
        main._set_up_copy(path, "smp", "Copy")
        self.assertEqual(main.get_server_hostname("smp")["hostname"], "")

    def test_hostnames(self):
        for typed, clean in (("smp.example.com", "smp.example.com"), ("münchen.example", "xn--mnchen-3ya.example"), ("smp", "smp"), ("a_b.example.com", "a_b.example.com"), ("", "")):
            self.assertEqual(hostname_proxy.clean_hostname(typed), clean)
        for typed in ("192.168.1.20", "2001:db8::1", "smp.example.com:25565", "https://smp.example.com", "a b", "-a.com", "a..b", "x" * 64 + ".com", "1.2.3", "a\nb", "ü" * 70):
            with self.assertRaises(ValueError, msg=typed):
                hostname_proxy.clean_hostname(typed)
        for damaged in (None, 5, {"hostname": 5, "on": "yes"}, {"hostname": "a b", "on": True}):
            self.assertEqual(hostname_proxy.read_meta({"hostname_proxy": damaged})["on"], False)


if __name__ == "__main__":
    unittest.main()
