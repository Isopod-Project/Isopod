"""Instance and global file operations share the Compose write boundary."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml
from fastapi.testclient import TestClient

from backend import main


class ComposeGuardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name, "test")
        (self.root / "data").mkdir(parents=True)
        for p in (patch.object(main, "SERVERS_DIR", tmp.name),
                  patch.object(main.auth_store, "user_for", return_value=main.access.ISOPOD)):
            p.start()
            self.addCleanup(p.stop)
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)

    def test_protected_destinations(self):
        for url, prefix in (("/api/files/", "test/"), ("/api/instances/test/files/", "")):
            for name in main.COMPOSE_FILES:
                root = prefix or "."
                source = prefix + "data/" + name
                (self.root / "data" / name).write_text("ordinary game file")
                (self.root / name).write_text("original")
                transfer = {"source_paths": [source], "destination_dir": root,
                            "collision_strategy": "overwrite"}
                requests = {
                    "upload": {"files": {"files": (name, b"new")}, "data": {"path": root}},
                    "create": {"json": {"path": root, "name": name}},
                    "rename": {"json": {"path": source, "new_name": "../" + name}},
                    "move": {"json": transfer},
                    "copy": {"json": transfer},
                }
                for action, args in requests.items():
                    with self.subTest(url=url, name=name, action=action):
                        response = self.client.post(url + action, **args)
                        self.assertEqual(response.status_code, 400, response.text)
                        self.assertEqual(response.json()["detail"], main.COMPOSE_FILE_ERROR)
                        self.assertEqual((self.root / name).read_text(), "original")
                response = self.client.post(url + "upload", data={"path": prefix + "data"},
                                            files={"files": (name, b"updated")})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual((self.root / "data" / name).read_bytes(), b"updated")

    def test_start_rejects_invalid_compose_before_docker(self):
        valid = {"image": "itzg/minecraft-server", "volumes": ["./data:/data"]}
        for changes, detail in (({"image": "example.invalid/test"}, "image"),
                                ({"volumes": ["./other:/data"]}, "volume"),
                                ({"volumes": []}, "volume"),
                                ({"extends": "other"}, "unsupported")):
            with self.subTest(changes=changes), patch.object(main.server_operations, "run") as run:
                (self.root / "docker-compose.yml").write_text(
                    yaml.safe_dump({"services": {"mc": {**valid, **changes}}}))
                response = self.client.post("/api/instances/test/start")
                self.assertEqual(response.status_code, 400, response.text)
                self.assertIn(detail, response.json()["detail"])
                run.assert_not_called()

    def test_start_hands_compose_escaped_settings(self):
        # Start reads settings as typed (#289) and must escape them again for Compose
        stored = {"services": {"mc": {"image": "itzg/minecraft-server", "volumes": ["./data:/data"],
                                      "environment": ["EULA=TRUE", "MOTD=Lobby $${SERVERS_DIR}"]}}}
        (self.root / "docker-compose.yml").write_text(yaml.safe_dump(stored))
        with patch.object(main.server_operations, "run") as run:
            run.return_value.returncode = 0
            response = self.client.post("/api/instances/test/start")
        self.assertEqual(response.status_code, 200, response.text)
        up = [c for c in run.call_args_list if "up" in c.args[0]]
        self.assertEqual(len(up), 1)
        env = yaml.safe_load(up[0].kwargs["input"])["services"]["mc"]["environment"]
        self.assertIn("MOTD=Lobby $${SERVERS_DIR}", env)
