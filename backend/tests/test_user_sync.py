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

    def test_pumpkins_words_for_an_operator_who_is_one_already(self):
        self.rcon_handler = lambda p, cmd: (
            (False, "Nothing changed. The player is already an operator") if cmd == "op Alice" else (True, "Done"))
        result = self.save([{"name": "Alice", "whitelisted": True, "is_op": True, "level": 4}], enabled=True)
        self.assertEqual(result["live_sync"]["status"], user_sync.STATUS_APPLIED)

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

    def test_empty_users_json_remains_authoritative_after_last_operator_deleted(self):
        self.save([{"name": "Alice", "whitelisted": True, "is_op": True, "level": 4}], enabled=True)
        self.rcon_handler = lambda p, cmd: (False, "Couldn't reach the server console.") if cmd == "deop Alice" else (True, "Done")
        res = self.save([], enabled=True)
        self.assertEqual(res["live_sync"]["status"], user_sync.STATUS_PENDING_RETRY)
        self.assertIn("Alice", res["live_sync"]["removed_op_names"])

        # Simulate stale ops.json and whitelist.json rewritten by the running server
        with open(os.path.join(self.data_dir, "ops.json"), "w") as f:
            json.dump([{"uuid": "00000000-0000-3000-8000-000000000005", "name": "Alice", "level": 4, "bypassesPlayerLimit": False}], f)
        with open(os.path.join(self.data_dir, "whitelist.json"), "w") as f:
            json.dump([{"uuid": "00000000-0000-3000-8000-000000000005", "name": "Alice"}], f)

        # Reading users must not resurrect Alice from stale ops.json/whitelist.json
        users, _ = main.get_instance_users_internal("java1")
        self.assertEqual(users, [])

        # Retry live sync must keep Alice removed and deop her
        self.rcon_calls.clear()
        self.rcon_handler = lambda p, cmd: (True, "Made Alice no longer a server operator") if cmd == "deop Alice" else (True, "Done")
        retried = main.reconcile_instance_users_sync("java1")
        self.assertEqual(retried["live_sync"]["status"], user_sync.STATUS_APPLIED)
        self.assertIn("deop Alice", self.rcon_calls)
        self.assertEqual(self.read_ops(), [])

        # Even if stale ops.json reappears before restart, start reconciliation strips Alice
        self.rcon_handler = lambda p, cmd: (False, "timeout") if cmd == "deop Alice" else (True, "Done")
        self.save([{"name": "Alice", "whitelisted": True, "is_op": True, "level": 4}], enabled=True)
        self.save([], enabled=True)
        with open(os.path.join(self.data_dir, "ops.json"), "w") as f:
            json.dump([{"uuid": "00000000-0000-3000-8000-000000000005", "name": "Alice", "level": 4, "bypassesPlayerLimit": False}], f)
        main.reconcile_user_files_for_start("java1", self.path, main.read_compose_env(self.path))
        self.assertEqual(self.read_ops(), [])

    def test_start_reconciliation_preserves_unmanaged_ingame_java_ops_and_whitelist(self):
        self.save([{"name": "Alice", "whitelisted": True, "is_op": True, "level": 4}], enabled=True)
        self.rcon_handler = lambda p, cmd: (False, "Couldn't reach the server console.") if cmd == "deop Alice" else (True, "Done")
        # Remove Alice completely so Alice is a pending removal and users.json is empty
        self.save([], enabled=True)

        # In-game admin added Bob as op and Charlie to whitelist; server also rewrote stale Alice
        with open(os.path.join(self.data_dir, "ops.json"), "w") as f:
            json.dump([
                {"uuid": "00000000-0000-3000-8000-000000000005", "name": "Alice", "level": 4, "bypassesPlayerLimit": False},
                {"uuid": "00000000000030008000000000000003", "name": "Bob", "level": 4, "bypassesPlayerLimit": False},
            ], f)
        with open(os.path.join(self.data_dir, "whitelist.json"), "w") as f:
            json.dump([
                {"uuid": "00000000-0000-3000-8000-000000000005", "name": "Alice"},
                {"uuid": "00000000000030008000000000000007", "name": "Charlie"},
            ], f)

        main.reconcile_user_files_for_start("java1", self.path, main.read_compose_env(self.path))
        ops = self.read_ops()
        self.assertEqual([e["name"] for e in ops], ["Bob"])
        self.assertEqual(ops[0]["uuid"], "00000000-0000-3000-8000-000000000003")
        with open(os.path.join(self.data_dir, "whitelist.json")) as f:
            wl = json.load(f)
        self.assertEqual([e["name"] for e in wl], ["Charlie"])
        self.assertEqual(wl[0]["uuid"], "00000000-0000-3000-8000-000000000007")

    def test_unexpected_and_internal_java_error_replies_are_caught_as_failures(self):
        for err_text in (
            "An unexpected error occurred trying to execute that command",
            "An internal error occurred while attempting to perform this command",
            "I'm sorry, but you do not have permission to perform this command.",
        ):
            ok, detail = user_sync.evaluate_java_result("op Alice", True, err_text)
            self.assertFalse(ok, err_text)
            self.assertEqual(detail, err_text)

        # A player literally named "Error" or "Unknown" must not false-positive on normal success text
        ok, _ = user_sync.evaluate_java_result("op Error", True, "Made Error a server operator")
        self.assertTrue(ok)
        ok, _ = user_sync.evaluate_java_result("op Unknown", True, "Made Unknown a server operator")
        self.assertTrue(ok)

    def test_docker_status_timeout_and_nonzero_exit_handled_honestly(self):
        self.save([{"name": "Alice", "whitelisted": True, "is_op": True, "level": 4}], enabled=True)
        with mock.patch.object(main, "is_instance_running", side_effect=main.DockerStatusTimeout("Docker didn't answer in time while checking server status.")):
            res = self.save([{"name": "Alice", "whitelisted": True, "is_op": False, "level": 0}], enabled=True)
            sync = res["live_sync"]
            self.assertEqual(sync["status"], user_sync.STATUS_PENDING_RETRY)
            self.assertTrue(sync["saved"])
            self.assertFalse(sync["applied_live"])
            self.assertTrue(sync["retry_recommended"])
            self.assertTrue(sync["restart_required"])
            self.assertIn("deop Alice", sync["pending_commands"])
            self.assertIn("Alice", sync["removed_op_names"])
            self.assertIn("Docker didn't answer in time", sync["summary"])

            # GET sync and POST retry must neither crash nor falsely report saved_stopped/cleared
            status = main.get_instance_users_sync("java1")
            self.assertEqual(status["status"], user_sync.STATUS_PENDING_RETRY)
            retried = main.reconcile_instance_users_sync("java1")
            self.assertEqual(retried["live_sync"]["status"], user_sync.STATUS_PENDING_RETRY)
            self.assertIn("deop Alice", retried["live_sync"]["pending_commands"])
            self.assertIsNotNone(main.get_instance_meta(self.path).get(user_sync.META_KEY))

        with mock.patch.object(main, "is_instance_running", side_effect=subprocess.TimeoutExpired(cmd="docker", timeout=10)):
            running, err = main.probe_instance_running(self.path)
            self.assertIsNone(running)
            self.assertIn("in time", err)

    def test_private_docker_errors_stay_out_of_sync_responses(self):
        for error in (main.DockerStatusError("private path"), OSError("private path")):
            with mock.patch.object(main, "is_instance_running", side_effect=error):
                result = self.save([], enabled=True)
                self.assertNotIn("private path", str(result))
                self.assertIn("Docker", result["live_sync"]["summary"])

    def test_legacy_whitelist_endpoints_return_sync_results(self):
        from fastapi import Response
        self.save([], enabled=True)
        self.rcon_handler = lambda p, cmd: (False, "Couldn't reach the server console.") if cmd == "whitelist reload" else (True, "Done")
        put_res = main.update_legacy_whitelist("java1", ["Alice"], Response())
        self.assertEqual(put_res["live_sync"]["status"], user_sync.STATUS_PENDING_RETRY)
        self.assertTrue(put_res["restart_required"])
        self.assertIn("failed", put_res["message"].lower())

        del_res = main.delete_legacy_whitelist_user("java1", "Alice", Response())
        self.assertEqual(del_res["live_sync"]["status"], user_sync.STATUS_PENDING_RETRY)
        self.assertTrue(del_res["restart_required"])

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

    def test_bedrock_run_command_subprocess_timeout_is_classified_as_failure(self):
        with mock.patch("backend.bedrock.log_lines_after", return_value=[]), \
                mock.patch("backend.bedrock.subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="send-command", timeout=10)):
            ok, out = bedrock.run_command("/tmp/bedrock", 'deop "Blocky Builder"')
        self.assertFalse(ok)
        eval_ok, detail = user_sync.evaluate_bedrock_result('deop "Blocky Builder"', ok, out)
        self.assertFalse(eval_ok)
        self.assertIn("in time", detail)

    def test_is_instance_running_raises_docker_status_error_on_nonzero_or_timeout(self):
        with mock.patch("backend.main.subprocess.run", return_value=subprocess.CompletedProcess(["docker"], 1, "", "daemon down")):
            with self.assertRaises(main.DockerStatusError) as ctx:
                main.is_instance_running("/tmp/inst")
            self.assertNotIn("daemon down", str(ctx.exception))
        with mock.patch("backend.main.subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="docker", timeout=10)):
            with self.assertRaises(main.DockerStatusError):
                main.is_instance_running("/tmp/inst")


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
        self.run_handler = self._default_reply

        patches = [
            mock.patch.object(main, "get_instance_path", return_value=self.path),
            mock.patch.object(main, "is_instance_running", side_effect=lambda p: self.running),
            mock.patch.object(main.bedrock, "run_command", side_effect=self._fake_run),
            mock.patch.object(main.bedrock_users, "lookup_xuid", return_value=None),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def _default_reply(self, path, cmd):
        if cmd.startswith("allowlist add "):
            return True, "Player added to allowlist"
        if cmd.startswith("allowlist remove "):
            return True, "Player removed from allowlist"
        if cmd.startswith("op "):
            return True, f"Opped: {cmd[3:].strip().strip(chr(34))}"
        if cmd.startswith("deop "):
            return True, f"De-opped: {cmd[5:].strip().strip(chr(34))}"
        return True, "Done"

    def _fake_run(self, path, cmd):
        self.sent.append(cmd)
        return self.run_handler(path, cmd)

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
        self.run_handler = lambda p, cmd: (False, "The server didn't accept the command in time.") if cmd.startswith("deop ") else self._default_reply(p, cmd)
        res = self.save([{"name": "Blocky Builder", "xuid": XUID_BUILDER, "whitelisted": True, "is_op": False}], enabled=True)
        sync = res["live_sync"]
        self.assertEqual(sync["status"], user_sync.STATUS_PENDING_RETRY)
        self.assertTrue(sync["saved"])
        self.assertFalse(sync["applied_live"])
        self.assertTrue(sync["retry_recommended"])
        self.assertEqual(sync["failed_commands"], [{"command": 'deop "Blocky Builder"', "error": "The server didn't accept the command in time."}])
        # Persisted state updated despite live command failure
        self.assertEqual([e["xuid"] for e in self.read_permissions()], [XUID_HAND_ADDED])

        # Retry recovers once run_command confirms deop
        self.sent.clear()
        self.run_handler = self._default_reply
        recovered = main.reconcile_instance_users_sync("pocket")
        self.assertIn('deop "Blocky Builder"', self.sent)
        self.assertEqual(recovered["live_sync"]["status"], user_sync.STATUS_APPLIED)
        self.assertTrue(recovered["live_sync"]["applied_live"])

    def test_bedrock_offline_op_requires_restart_and_persists_across_repeated_saves(self):
        self.run_handler = lambda p, cmd: (True, "No targets matched selector") if cmd == 'op "Offline Player"' else self._default_reply(p, cmd)
        res = self.save([
            {"name": "Blocky Builder", "xuid": XUID_BUILDER, "whitelisted": True, "is_op": True},
            {"name": "Offline Player", "whitelisted": True, "is_op": True},
        ], enabled=True)
        self.assertEqual(res["live_sync"]["status"], user_sync.STATUS_RESTART_REQUIRED)
        self.assertTrue(res["restart_required"])
        self.assertFalse(res["live_sync"]["applied_live"])
        self.assertIn("restart", res["live_sync"]["summary"].lower())

        # Saving again without restarting must preserve restart_required
        self.sent.clear()
        self.run_handler = self._default_reply
        second = self.save([
            {"name": "Blocky Builder", "xuid": XUID_BUILDER, "whitelisted": True, "is_op": True},
            {"name": "Offline Player", "whitelisted": True, "is_op": True},
            {"name": "Friend", "whitelisted": True, "is_op": False},
        ], enabled=True)
        self.assertEqual(second["live_sync"]["status"], user_sync.STATUS_RESTART_REQUIRED)
        self.assertTrue(second["restart_required"])

    def test_bedrock_unconfirmed_empty_and_internal_error_replies_fail(self):
        self.run_handler = lambda p, cmd: (True, "") if cmd.startswith("allowlist add ") else self._default_reply(p, cmd)
        res = self.save([
            {"name": "Blocky Builder", "xuid": XUID_BUILDER, "whitelisted": True, "is_op": True},
            {"name": "Ghost", "whitelisted": True, "is_op": False},
        ], enabled=True)
        self.assertEqual(res["live_sync"]["status"], user_sync.STATUS_PENDING_RETRY)
        self.assertEqual(res["live_sync"]["failed_commands"][0]["command"], 'allowlist add "Ghost"')

        outcome, _ = user_sync.classify_bedrock_result('allowlist add "Ghost"', True, "An unexpected error occurred")
        self.assertEqual(outcome, user_sync.OUTCOME_FAILED)
        outcome, _ = user_sync.classify_bedrock_result('allowlist add "Ghost"', True, "Internal error executing command")
        self.assertEqual(outcome, user_sync.OUTCOME_FAILED)

    def test_bedrock_restart_required_preserved_on_repeated_saves_after_allowlist_toggle(self):
        res1 = self.save([{"name": "Blocky Builder", "xuid": XUID_BUILDER, "whitelisted": True, "is_op": True}], enabled=False)
        self.assertEqual(res1["live_sync"]["status"], user_sync.STATUS_RESTART_REQUIRED)
        self.assertTrue(res1["restart_required"])

        # Repeated save with allowlist still False must keep restart_required True
        res2 = self.save([{"name": "Blocky Builder", "xuid": XUID_BUILDER, "whitelisted": True, "is_op": True}], enabled=False)
        self.assertEqual(res2["live_sync"]["status"], user_sync.STATUS_RESTART_REQUIRED)
        self.assertTrue(res2["restart_required"])

    def test_deleted_managed_bedrock_operator_stays_removed_after_restart(self):
        # Delete Blocky Builder completely while live deop fails
        self.run_handler = lambda p, cmd: (False, "Couldn't send the command to the server.") if cmd.startswith("deop ") else self._default_reply(p, cmd)
        res = self.save([], enabled=True)
        self.assertEqual(res["live_sync"]["status"], user_sync.STATUS_PENDING_RETRY)
        self.assertIn(XUID_BUILDER, res["live_sync"]["removed_op_xuids"])

        # Simulate BDS rewriting stale permissions.json and allowlist.json containing Blocky Builder on shutdown
        with open(os.path.join(self.data_dir, "permissions.json"), "w") as f:
            json.dump([
                {"permission": "operator", "xuid": XUID_BUILDER},
                {"permission": "operator", "xuid": XUID_HAND_ADDED},
            ], f)
        with open(os.path.join(self.data_dir, "allowlist.json"), "w") as f:
            json.dump([{"name": "Blocky Builder", "xuid": XUID_BUILDER, "ignoresPlayerLimit": False}], f)

        # Pre-start reconciliation strips Blocky Builder while preserving hand-added unknown XUID
        main.reconcile_user_files_for_start("pocket", self.path, main.read_compose_env(self.path))
        self.assertEqual(self.read_permissions(), [{"permission": "operator", "xuid": XUID_HAND_ADDED}])
        with open(os.path.join(self.data_dir, "allowlist.json")) as f:
            self.assertEqual(json.load(f), [])


if __name__ == "__main__":
    unittest.main()
