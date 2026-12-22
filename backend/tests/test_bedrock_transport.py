"""Bedrock servers and cross-play run on NetherNet, which 26.60 clients need (#176)."""
import asyncio
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import yaml
from fastapi import HTTPException
from backend import bedrock, main


def bedrock_service(port=19140, version="LATEST", extra_env=()):
    service = bedrock.compose_service("srv", "Srv", port, version, None, None, None, None, False, [])
    service["environment"] += list(extra_env)
    return service


class TransportTests(unittest.TestCase):
    def test_versions(self):
        for version in (None, "LATEST", "PREVIEW", "1.26.50.1", "1.26.66.1", "1.27.0", "26.70"):
            self.assertTrue(bedrock.uses_nethernet(version), version)
        for version in ("1.26.31", "1.21.130.4", "1.20"):
            self.assertFalse(bedrock.uses_nethernet(version), version)

    def test_new_server_publishes_tcp_and_udp(self):
        service = bedrock_service()
        self.assertEqual(service["ports"], ["19140:19132/udp", "19140:19132/tcp"])
        self.assertIn("TRANSPORT=nethernet", service["environment"])
        self.assertIn("TRANSPORT=raknet", bedrock_service(version="1.21.130.4")["environment"])

    def test_old_server_moves_to_nethernet(self):
        service = {"ports": ["19140:19132/udp"],
                   "environment": ["TYPE=BEDROCK", "VERSION=LATEST", "TRANSPORT=raknet"]}
        self.assertTrue(bedrock.apply_transport(service, "203.0.113.5"))
        self.assertEqual(service["ports"], ["19140:19132/udp", "19140:19132/tcp"])
        env = main.env_as_dict(service["environment"])
        self.assertEqual(env["TRANSPORT"], "nethernet")
        self.assertEqual(env["SERVER_UDP_PORTS"], "203.0.113.5:19140:19132")
        # Nothing to change the second time
        self.assertFalse(bedrock.apply_transport(service, "203.0.113.5"))

    def test_address_and_port_follow_changes(self):
        service = bedrock_service()
        bedrock.apply_transport(service, "203.0.113.5")
        service["ports"][0] = "19145:19132/udp"
        self.assertTrue(bedrock.apply_transport(service, "192.168.1.20"))
        self.assertEqual(service["ports"], ["19145:19132/udp", "19145:19132/tcp"])
        self.assertEqual(main.env_as_dict(service["environment"])["SERVER_UDP_PORTS"], "192.168.1.20:19145:19132")

    def test_unknown_address_and_ipv6(self):
        service = bedrock_service()
        bedrock.apply_transport(service, None)
        self.assertEqual(main.env_as_dict(service["environment"])["SERVER_UDP_PORTS"], "19140:19132")
        bedrock.apply_transport(service, "2001:db8::5")
        self.assertEqual(main.env_as_dict(service["environment"])["SERVER_UDP_PORTS"], "[2001:db8::5]:19140:19132")

    def test_allowlist_is_always_set(self):
        self.assertIn("ALLOW_LIST=false", bedrock_service()["environment"])

    def test_missing_allowlist_setting_is_turned_off(self):
        service = {"environment": ["TYPE=BEDROCK", "VERSION=LATEST"]}
        self.assertTrue(bedrock.repair_allow_list(service))
        self.assertEqual(main.env_as_dict(service["environment"])["ALLOW_LIST"], "false")
        self.assertFalse(bedrock.repair_allow_list(service))
        for env in (["TYPE=BEDROCK", "ALLOW_LIST=true"], ["TYPE=BEDROCK", "ALLOW_LIST_USERS=Alex"], ["TYPE=PAPER"]):
            self.assertFalse(bedrock.repair_allow_list({"environment": list(env)}), env)

    def test_pinned_old_version_stays_on_raknet(self):
        service = bedrock_service(version="1.21.130.4", extra_env=["SERVER_UDP_PORTS=1.2.3.4:1:1"])
        bedrock.apply_transport(service, "203.0.113.5")
        env = main.env_as_dict(service["environment"])
        self.assertEqual(env["TRANSPORT"], "raknet")
        self.assertNotIn("SERVER_UDP_PORTS", env)

    def test_mapping_environment_keeps_its_form(self):
        service = {"ports": ["19140:19132/udp"], "environment": {"TYPE": "BEDROCK", "VERSION": "LATEST"}}
        bedrock.apply_transport(service, "203.0.113.5")
        self.assertEqual(service["environment"]["SERVER_UDP_PORTS"], "203.0.113.5:19140:19132")

    def test_crossplay_sets_geyser_options(self):
        service = {"ports": ["25565:25565", "19133:19132/udp"],
                   "environment": ["TYPE=PAPER", "ISOPOD_CROSSPLAY=true", "JVM_DD_OPTS=foo:bar"]}
        self.assertTrue(bedrock.apply_transport(service, "203.0.113.5"))
        self.assertEqual(service["ports"], ["25565:25565", "19133:19132/udp", "19133:19132/tcp"])
        self.assertEqual(main.env_as_dict(service["environment"])["JVM_DD_OPTS"],
                         "foo:bar geyserTransport:nethernet geyserAdvertiseAddresses:203.0.113.5:19133")
        self.assertFalse(bedrock.apply_transport(service, "203.0.113.5"))
        # Without an address Geyser finds its own through STUN
        bedrock.apply_transport(service, None)
        self.assertEqual(main.env_as_dict(service["environment"])["JVM_DD_OPTS"], "foo:bar geyserTransport:nethernet")

    def test_crossplay_off_removes_geyser_options(self):
        service = {"ports": ["25565:25565", "19133:19132/tcp"],
                   "environment": ["TYPE=PAPER", "ISOPOD_CROSSPLAY=false",
                                   "JVM_DD_OPTS=geyserTransport:nethernet geyserAdvertiseAddresses:1.2.3.4:19133"]}
        self.assertTrue(bedrock.apply_transport(service, "203.0.113.5"))
        self.assertEqual(service["ports"], ["25565:25565"])
        self.assertNotIn("JVM_DD_OPTS", main.env_as_dict(service["environment"]))
        # A Java server without cross-play is left alone
        plain = {"ports": ["25565:25565"], "environment": ["TYPE=PAPER"]}
        self.assertFalse(bedrock.apply_transport(plain, "203.0.113.5"))

    def test_toggling_crossplay_keeps_one_tcp_mapping(self):
        service = {"ports": ["25565:25565"], "environment": {}}
        env = {"TYPE": "PAPER", "ISOPOD_CROSSPLAY": "true", "ISOPOD_BEDROCK_PORT": "19134"}
        with tempfile.TemporaryDirectory() as data:
            bedrock.apply_crossplay(service, env, data, False)
            self.assertEqual(service["ports"], ["25565:25565", "19134:19132/udp", "19134:19132/tcp"])
            env["ISOPOD_BEDROCK_PORT"] = "19135"
            bedrock.apply_crossplay(service, env, data, True)
            self.assertEqual(service["ports"], ["25565:25565", "19135:19132/udp", "19135:19132/tcp"])
            env["ISOPOD_CROSSPLAY"] = "false"
            bedrock.apply_crossplay(service, env, data, True)
            self.assertEqual(service["ports"], ["25565:25565"])

    def test_reassigned_ports_keep_tcp_with_udp(self):
        service = bedrock_service(port=19132)
        bedrock.reassign_ports(service, {19132, 19133})
        self.assertEqual(service["ports"], ["19134:19132/udp", "19134:19132/tcp"])
        crossplay = {"ports": ["25565:25565", "19132:19132/udp", "19132:19132/tcp"]}
        bedrock.reassign_ports(crossplay, {25565, 19132})
        self.assertEqual(crossplay["ports"], ["25566:25565", "19133:19132/udp", "19133:19132/tcp"])


class EndpointTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(main, "SERVERS_DIR", directory))
        self.enterContext(patch.object(main.instance_compose, "uses_host_docker", return_value=False))
        self.enterContext(patch.object(main, "get_public_ipv4", AsyncMock(return_value="203.0.113.5")))

    def compose(self, slug):
        with open(os.path.join(main.SERVERS_DIR, slug, "docker-compose.yml")) as f:
            return yaml.safe_load(f)["services"]["mc"]

    def test_settings_take_only_an_ip(self):
        for bad in ("my.ddns.net", "192.168.1", "http://1.2.3.4"):
            with self.assertRaises(HTTPException) as caught:
                main.update_settings({"bedrockAddress": bad})
            self.assertEqual(caught.exception.status_code, 400)
        main.update_settings({"bedrockAddress": " 192.168.1.20 "})
        self.assertEqual(main.get_settings()["bedrockAddress"], "192.168.1.20")
        self.assertEqual(asyncio.run(main.bedrock_advertise_address()), "192.168.1.20")
        main.update_settings({"bedrockAddress": ""})
        self.assertEqual(asyncio.run(main.bedrock_advertise_address()), "203.0.113.5")

    def test_start_moves_an_old_server_to_nethernet(self):
        request = main.CreateInstanceRequest(name="Old", template="BEDROCK", port=19140, eula_accepted=True)
        asyncio.run(main.create_instance(request))
        path = os.path.join(main.SERVERS_DIR, "old", "docker-compose.yml")
        with open(path) as f:
            config = yaml.safe_load(f)
        # What servers made before #176 look like
        service = config["services"]["mc"]
        service["ports"] = ["19140:19132/udp"]
        service["environment"] = [e.replace("nethernet", "raknet") for e in service["environment"]
                                  if not e.startswith("ALLOW_LIST=")]
        main.instance_compose.write_yaml(path, config)

        done = SimpleNamespace(returncode=0, stdout="", stderr="")
        with patch.object(main.server_operations, "run", return_value=done), \
                patch.object(main.server_hardening, "prepare_data_dir"):
            asyncio.run(main.start_instance("old"))
        service = self.compose("old")
        self.assertEqual(service["ports"], ["19140:19132/udp", "19140:19132/tcp"])
        env = main.env_as_dict(service["environment"])
        self.assertEqual(env["TRANSPORT"], "nethernet")
        self.assertEqual(env["SERVER_UDP_PORTS"], "203.0.113.5:19140:19132")
        self.assertEqual(env["ALLOW_LIST"], "false")

    def test_port_change_moves_the_tcp_mapping(self):
        request = main.CreateInstanceRequest(name="Srv", template="BEDROCK", port=19140, eula_accepted=True)
        asyncio.run(main.create_instance(request))
        config = main.InstanceConfig(**main.get_config("srv"))
        config.port = 19141
        asyncio.run(main.update_config("srv", config))
        self.assertEqual(self.compose("srv")["ports"], ["19141:19132/udp", "19141:19132/tcp"])


if __name__ == "__main__":
    unittest.main()
