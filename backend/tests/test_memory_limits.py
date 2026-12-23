import unittest
from unittest.mock import Mock, patch

from backend import resource_usage, server_hardening


class MemoryLimits(unittest.TestCase):
    def test_limits_follow_heap_on_every_write(self):
        for env, mib in [
            ({"MEMORY": "4g"}, 5120), (["MEMORY=512m"], 1024),
            (["MEMORY=1G", "MAX_MEMORY=3072M"], 3840), ({}, 1536),
        ]:
            with self.subTest(env=env):
                service = {"environment": env}
                server_hardening.apply(service, False)
                self.assertEqual(service["mem_limit"], mib * 1024 ** 2)
                self.assertEqual(service["memswap_limit"], service["mem_limit"])
                self.assertFalse(server_hardening.apply(service, False))
                service["environment"] = ["MEMORY=unknown"]
                server_hardening.apply(service, False)
                self.assertNotIn("mem_limit", service)
                self.assertNotIn("memswap_limit", service)

    def test_native_bedrock(self):
        service = {"environment": ["TYPE=BEDROCK"]}
        server_hardening.apply_to_compose({"services": {"mc": service}})
        self.assertNotIn("mem_limit", service)

    @patch.object(resource_usage, "host_memory", return_value=10 * 1024 ** 3)
    def test_create_edit_and_dashboard(self, _host):
        gib = 1024 ** 3
        running = {
            Mock(attrs={"HostConfig": {"Memory": 5 * gib}}): "alpha",
            Mock(attrs={"Config": {"Env": ["MEMORY=4G"]}}): "beta",
            Mock(attrs={"Config": {"Env": ["TYPE=BEDROCK"]}}): "bed",
        }
        self.assertTrue(resource_usage.memory_check(running)["overcommitted"])
        self.assertTrue(resource_usage.memory_check(running, "2G")["overcommitted"])
        check = resource_usage.memory_check(running, "2G", "alpha")
        self.assertEqual(check["allocated"], 5 * gib)
        self.assertEqual(check["requested"], 5 * gib // 2)
        self.assertFalse(check["overcommitted"])
