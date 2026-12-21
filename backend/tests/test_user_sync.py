"""Live player permission sync, failure reporting, retry and restart reconciliation (#224).

Run from the repo root: python -m unittest backend/tests/test_user_sync.py
"""
import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import yaml

from backend import bedrock, bedrock_users, main, players, user_sync

XUID_BUILDER = "2535400000000001"
XUID_HAND_ADDED = "2535400000009999"


class JavaPermissionSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = self.tmp.name
        self.data_dir = os.path.join(self.path, "data")
        os.makedirs(self.data_dir, exist_ok=True)
        compose = {
            "services": {
                "mc": {
                    "image": "itzg/minecraft-server",
                    "environment": ["TYPE=PAPER", "ENABLE_WHITELIST=false", "WHITELIST=", "OPS="],
                }
            }
        }
        with open(os.path.join(self.path, "docker-compose.yml"), "w") as f:
            yaml.safe_dump(compose, f)
        self.running = True
        self.rcon_calls = []
        self.rcon_handler = lambda p, cmd: (True, "Done")

        patches = [
            mock.patch.object(main, "get_instance_path", return_value=self.path),
            mock.patch.object(main, "is_instance_running", side_effect=lambda p: self.running),
            mock.patch.object(main, "get_minecraft_uuid", side_effect=lambda name: f"00000000-0000-3000-8000-{len(name):012d}"),
            mock.patch.object(players, "rcon", side_effect=self._fake_rcon),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def _fake_rcon(self, path, cmd):
        self.rcon_calls.append(cmd)
        return self.rcon_handler(path, cmd)

    def save(self, users, enabled=True):
        payload = main.UpdateUsersPayload(
            users=[main.WhitelistUser(**u) for u in users],
            whitelist_enabled=enabled,
        )
        return main.update_instance_users("java1", payload)

    def read_ops(self):
        with open(os.path.join(self.data_dir, "ops.json")) as f:
            return json.load(f)

    def test_successful_live_application_and_idempotent_replies(self):
        self.rcon_handler = lambda p, cmd: (
            (False, "Nothing changed. The player already is an operator") if cmd == "op Alice" else (True, "Done")
        )
        result = self.save([{"name": "Alice", "whitelisted": True, "is_op": True, "level": 4}], enabled=True)
        self.assertEqual(result["live_sync"]["status"], user_sync.STATUS_APPLIED)
        self.assertTrue(result["live_sync"]["applied_live"])
        self.assertFalse(result["live_sync"]["retry_recommended"])
        self.assertFalse(result["restart_required"])
        self.assertEqual(self.rcon_calls, ["whitelist on", "whitelist reload", "op Alice"])
        self.assertIsNone(main.get_instance_meta(self.path).get(user_sync.META_KEY))

    def test_stopped_server_reports_saved_without_running_rcon(self):
        self.running = False
        result = self.save([{"name": "Alice", "whitelisted": True, "is_op": True, "level": 4}], enabled=True)
        self.assertEqual(result["live_sync"]["status"], user_sync.STATUS_SAVED_STOPPED)
        self.assertTrue(result["live_sync"]["saved"])
        self.assertFalse(result["live_sync"]["applied_live"])
        self.assertEqual(self.rcon_calls, [])

    def test_rcon_failure_and_timeout_preserve_saved_state_and_recover_via_retry(self):
        # Seed Alice as an active operator first
        self.save([{"name": "Alice", "whitelisted": True, "is_op": True, "level": 4}], enabled=True)
        self.rcon_calls.clear()

        # Now remove Alice's operator status while RCON times out on deop
        def timeout_deop(path, cmd):
            if cmd == "deop Alice":
                return False, "The server didn't answer in time."
            return True, "Done"

        self.rcon_handler = timeout_deop
        result = self.save([{"name": "Alice", "whitelisted": True, "is_op": False, "level": 0}], enabled=True)
        sync = result["live_sync"]
        self.assertEqual(sync["status"], user_sync.STATUS_PENDING_RETRY)
        self.assertTrue(sync["saved"])
        self.assertFalse(sync["applied_live"])
        self.assertTrue(sync["retry_recommended"])
        self.assertTrue(sync["restart_required"])
        self.assertEqual(sync["failed_commands"], [{"command": "deop Alice", "error": "The server didn't answer in time."}])
        # Intended persisted state is preserved on disk
        self.assertEqual(self.read_ops(), [])
        self.assertEqual(main.read_compose_env(self.path)["OPS"], "")
        # Sync status endpoint reports pending state
        self.assertEqual(main.get_instance_users_sync("java1")["status"], user_sync.STATUS_PENDING_RETRY)

        # Retry live sync once RCON recovers
        self.rcon_calls.clear()
        self.rcon_handler = lambda p, cmd: (True, "Made Alice no longer a server operator")
        recovered = main.reconcile_instance_users_sync("java1")
        self.assertIn("deop Alice", self.rcon_calls)
        self.assertEqual(recovered["live_sync"]["status"], user_sync.STATUS_APPLIED)
        self.assertTrue(recovered["live_sync"]["applied_live"])
        self.assertEqual(main.get_instance_users_sync("java1")["status"], user_sync.STATUS_APPLIED)

    def test_removed_java_operator_remains_removed_after_restart_reconciliation(self):
        self.save([{"name": "Alice", "whitelisted": True, "is_op": True, "level": 4}], enabled=True)
        self.rcon_handler = lambda p, cmd: (False, "Couldn't reach the server console.") if cmd == "deop Alice" else (True, "Done")
        res = self.save([{"name": "Alice", "whitelisted": True, "is_op": False, "level": 0}], enabled=True)
        self.assertEqual(res["live_sync"]["status"], user_sync.STATUS_PENDING_RETRY)

        # Simulate the running server rewriting stale ops.json with Alice back in it on shutdown
        with open(os.path.join(self.data_dir, "ops.json"), "w") as f:
            json.dump([{"uuid": "00000000-0000-3000-8000-000000000005", "name": "Alice", "level": 4, "bypassesPlayerLimit": False}], f)

        # Pre-start reconciliation rebuilds ops.json from users.json
        main.reconcile_user_files_for_start("java1", self.path, main.read_compose_env(self.path))
        self.assertEqual(self.read_ops(), [])

    def test_player_action_reports_pending_sync_when_rcon_fails(self):
        self.save([{"name": "Alice", "whitelisted": True, "is_op": True, "level": 4}], enabled=True)
        self.rcon_handler = lambda p, cmd: (False, "That player does not exist") if cmd == "deop Alice" else (True, "Done")
        res = main.player_action("java1", "Alice", main.PlayerActionRequest(action="deop"))
        self.assertEqual(res["live_sync"]["status"], user_sync.STATUS_PENDING_RETRY)
        self.assertIn("failed", res["message"].lower())


class CommandTimeoutClassificationTests(unittest.TestCase):
    def test_java_rcon_subprocess_timeout_is_classified_as_failure(self):
        with mock.patch("backend.players.subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="rcon-cli", timeout=5)):
            ok, out = players.rcon("/tmp/java", "deop Alice")
        self.assertFalse(ok)
        eval_ok, detail = user_sync.evaluate_java_result("deop Alice", ok, out)
        self.assertFalse(eval_ok)
        self.assertIn("in time", detail)

    def test_bedrock_send_command_subprocess_timeout_is_classified_as_failure(self):
        with mock.patch("backend.bedrock.subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="send-command", timeout=10)):
            ok, out = bedrock.send_command("/tmp/bedrock", 'deop "Blocky Builder"')
        self.assertFalse(ok)
        eval_ok, detail = user_sync.evaluate_bedrock_result('deop "Blocky Builder"', ok, out)
        self.assertFalse(eval_ok)
        self.assertIn("in time", detail)


class BedrockPermissionSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = self.tmp.name
        self.data_dir = os.path.join(self.path, "data")
        os.makedirs(self.data_dir, exist_ok=True)
        service = bedrock.compose_service("pocket", "Pocket", 19132, None, None, None, None, None, True, ["Blocky Builder"])
        with open(os.path.join(self.path, "docker-compose.yml"), "w") as f:
            yaml.safe_dump({"services": {"mc": service}}, f)
        with open(os.path.join(self.data_dir, "users.json"), "w") as f:
            json.dump([bedrock_users.new_user("Blocky Builder", XUID_BUILDER, whitelisted=True, is_op=True)], f)
        with open(os.path.join(self.data_dir, "permissions.json"), "w") as f:
            json.dump([
                {"permission": "operator", "xuid": XUID_BUILDER},
                {"permission": "operator", "xuid": XUID_HAND_ADDED},
            ], f)
        self.running = True
        self.sent = []
        self.send_handler = lambda p, cmd: (True, "")

        patches = [
            mock.patch.object(main, "get_instance_path", return_value=self.path),
            mock.patch.object(main, "is_instance_running", side_effect=lambda p: self.running),
            mock.patch.object(main.bedrock, "send_command", side_effect=self._fake_send),
            mock.patch.object(main.bedrock_users, "lookup_xuid", return_value=None),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def _fake_send(self, path, cmd):
        self.sent.append(cmd)
        return self.send_handler(path, cmd)

    def save(self, users, enabled=True):
        payload = main.UpdateUsersPayload(
            users=[main.WhitelistUser(**u) for u in users],
            whitelist_enabled=enabled,
        )
        return main.update_instance_users("pocket", payload)

    def read_permissions(self):
        with open(os.path.join(self.data_dir, "permissions.json")) as f:
            return json.load(f)

    def test_bedrock_command_failure_and_timeout_report_pending_and_retry_recovers(self):
        self.send_handler = lambda p, cmd: (False, "The server didn't accept the command in time.") if cmd.startswith("deop ") else (True, "")
        res = self.save([{"name": "Blocky Builder", "xuid": XUID_BUILDER, "whitelisted": True, "is_op": False}], enabled=True)
        sync = res["live_sync"]
        self.assertEqual(sync["status"], user_sync.STATUS_PENDING_RETRY)
        self.assertTrue(sync["saved"])
        self.assertFalse(sync["applied_live"])
        self.assertTrue(sync["retry_recommended"])
        self.assertEqual(sync["failed_commands"], [{"command": 'deop "Blocky Builder"', "error": "The server didn't accept the command in time."}])
        # Persisted state updated despite live command failure
        self.assertEqual([e["xuid"] for e in self.read_permissions()], [XUID_HAND_ADDED])

        # Retry recovers once send-command succeeds
        self.sent.clear()
        self.send_handler = lambda p, cmd: (True, "")
        recovered = main.reconcile_instance_users_sync("pocket")
        self.assertIn('deop "Blocky Builder"', self.sent)
        self.assertEqual(recovered["live_sync"]["status"], user_sync.STATUS_APPLIED)
        self.assertTrue(recovered["live_sync"]["applied_live"])

    def test_bedrock_console_error_output_is_detected_as_failure(self):
        self.send_handler = lambda p, cmd: (True, "No targets matched selector") if cmd.startswith("op ") else (True, "")
        res = self.save([
            {"name": "Blocky Builder", "xuid": XUID_BUILDER, "whitelisted": True, "is_op": True},
            {"name": "Offline Player", "whitelisted": True, "is_op": True},
        ], enabled=True)
        self.assertEqual(res["live_sync"]["status"], user_sync.STATUS_PENDING_RETRY)
        self.assertEqual(res["live_sync"]["failed_commands"][0]["command"], 'op "Offline Player"')

    def test_deleted_managed_bedrock_operator_stays_removed_after_restart(self):
        # Delete Blocky Builder completely while live deop fails
        self.send_handler = lambda p, cmd: (False, "Couldn't send the command to the server.") if cmd.startswith("deop ") else (True, "")
        res = self.save([], enabled=True)
        self.assertEqual(res["live_sync"]["status"], user_sync.STATUS_PENDING_RETRY)
        self.assertIn(XUID_BUILDER, res["live_sync"]["removed_op_xuids"])

        # Simulate BDS rewriting stale permissions.json containing Blocky Builder on shutdown
        with open(os.path.join(self.data_dir, "permissions.json"), "w") as f:
            json.dump([
                {"permission": "operator", "xuid": XUID_BUILDER},
                {"permission": "operator", "xuid": XUID_HAND_ADDED},
            ], f)

        # Pre-start reconciliation strips Blocky Builder while preserving hand-added unknown XUID
        main.reconcile_user_files_for_start("pocket", self.path, main.read_compose_env(self.path))
        self.assertEqual(self.read_permissions(), [{"permission": "operator", "xuid": XUID_HAND_ADDED}])


if __name__ == "__main__":
    unittest.main()
