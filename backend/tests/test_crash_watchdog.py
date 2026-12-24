"""Servers that stop before they finished starting count as crashed, whatever their exit code (#67)."""
import time
import unittest
from unittest import mock

from backend import crashes, diagnostics, main
from backend.tests.test_server_operations import ServerCase

EVENT = {"Type": "container", "Actor": {"ID": "c1", "Attributes": {"com.docker.compose.project": "one"}}}
LIMIT = crashes.CRASH_LOOP_LIMIT


class FailedStartTests(unittest.TestCase):
    def setUp(self):
        self.got_ready = mock.Mock(return_value=False)
        self.saved, self.halted = [], []
        self.policy = "always"
        self.watchdog = crashes.CrashWatchdog(
            resolve_instance=lambda project: "/servers/one", save_meta=lambda path, meta: self.saved.append(meta["last_crash"]),
            get_policy=lambda path: self.policy, halt=lambda path, at, meta: self.halted.append(meta), got_ready=self.got_ready)

    def send(self, action, at, **attributes):
        actor = {**EVENT["Actor"], "Attributes": {**EVENT["Actor"]["Attributes"], **attributes}}
        return self.watchdog.handle_event({**EVENT, "Actor": actor, "Action": action, "timeNano": int(at * 1e9)}, now=at)

    def run_once(self, start, end, code="0"):
        self.send("start", start)
        return self.send("die", end, exitCode=code)

    def test_exit_code_0_before_it_was_ready_is_a_crash(self):
        crash = self.run_once(1000, 1060)
        self.assertEqual((crash["exit_code"], crash["failed_start"], crash["count"]), (0, True, 1))
        self.assertEqual(self.saved, [crash])
        self.got_ready.assert_called_once_with("c1", 1000, 1060)

    def test_exit_code_0_after_it_was_ready_is_not(self):
        self.got_ready.return_value = True
        self.assertIsNone(self.run_once(1000, 1060))
        self.assertEqual(self.saved, [])

    def test_when_in_doubt_exit_code_0_is_a_clean_stop(self):
        self.got_ready.return_value = None
        self.assertIsNone(self.run_once(1000, 1060))
        self.got_ready.side_effect = OSError("no log")
        self.assertIsNone(self.run_once(2000, 2060))
        self.got_ready.side_effect, self.got_ready.return_value = None, False
        self.assertIsNone(self.send("die", 3000, exitCode="0"))  # Isopod didn't see it start
        self.assertIsNone(self.run_once(4000, 4000 + crashes.LONGEST_START + 1))
        self.send("start", 9000)
        self.send("health_status: healthy", 9030)  # The log says nothing, but the server answered
        self.assertIsNone(self.send("die", 9060, exitCode="0"))

    def test_stopping_it_while_it_starts_is_not_a_crash(self):
        self.run_once(1000, 1060)
        self.run_once(1061, 1121)
        self.send("start", 1122)
        self.send("kill", 1130)
        self.assertIsNone(self.send("die", 1131, exitCode="0"))
        self.run_once(1140, 1300)
        self.assertEqual((self.halted, self.saved[-1]["count"]), ([], 1))

    def test_slow_failures_in_a_row_stop_the_loop(self):
        for i in range(LIMIT):
            self.assertEqual(self.halted, [])
            self.run_once(1000 + i * 200, 1190 + i * 200, code="1")
        self.assertEqual(self.halted[0]["crash_loop_halted"], {"time": 1000 + (LIMIT - 1) * 200 + 190, "count": LIMIT, "failed_starts": True})
        self.assertTrue(self.halted[0]["last_crash"]["failed_start"])
        # The next loop is counted from the start
        self.run_once(3000, 3190)
        self.assertEqual(len(self.halted), 1)

    def test_a_start_in_between_ends_the_row(self):
        for i, ready in enumerate((False, False, True, False, False)):
            self.got_ready.return_value = ready
            self.run_once(1000 + i * 200, 1190 + i * 200, code="1")
        self.assertEqual(self.halted, [])

    def test_failures_someone_started_much_later_are_not_a_loop(self):
        for i in range(LIMIT + 1):
            self.run_once(1000 + i * 1000, 1060 + i * 1000)
        self.assertEqual(self.halted, [])

    def test_never_restarting_means_nothing_to_stop(self):
        self.policy = "never"
        for i in range(LIMIT + 1):
            self.run_once(1000 + i * 70, 1060 + i * 70)
        self.assertEqual((self.halted, len(self.saved)), ([], LIMIT + 1))

    def test_quick_crashes_of_a_ready_server_still_count_by_time(self):
        self.got_ready.return_value = True
        for i in range(LIMIT):
            self.run_once(1000 + i * 20, 1010 + i * 20, code="1")
        self.assertEqual(self.halted[0]["crash_loop_halted"]["failed_starts"], False)
        self.assertNotIn("failed_start", self.halted[0]["last_crash"])


class GotReadyTests(unittest.TestCase):
    def ready(self, *chunks):
        output = mock.MagicMock()
        output.__iter__.return_value = iter(chunks)
        client = mock.Mock()
        client.containers.get.return_value.logs.return_value = output
        with mock.patch.object(main, "get_docker_client", return_value=client):
            result = main._got_ready("c1", 10.5, 20.5)
        client.containers.get.return_value.logs.assert_called_once_with(stream=True, follow=False, since=10.5, until=20.5)
        output.close.assert_called_once()
        return result

    def test_reads_the_ready_line_also_across_chunks(self):
        self.assertTrue(self.ready(b"Preparing level\n", b"[Server thread/INFO]: Done (4.", b"123s)! For help, type\n"))
        self.assertTrue(self.ready(b"[INFO] Server started.\n"))

    def test_no_ready_line(self):
        self.assertIs(self.ready(b"[mc-image-helper] Done!\n", b"Failed to start the minecraft server\nmc-server-runner Done\n"), False)
        self.assertIsNone(self.ready())
        with mock.patch.object(main, "MAX_START_LOG", 5):
            self.assertIsNone(self.ready(b"a lot of output"))


class CrashStateTests(ServerCase):
    def test_a_failed_start_with_exit_code_0_is_shown(self):
        now = int(time.time())
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
        container = mock.Mock(attrs={"State": {"Status": "exited", "ExitCode": 0, "FinishedAt": stamp}})
        self.assertIsNone(main.current_crash_state(self.path, [container], False))
        crash = {"time": now + 0.5, "exit_code": 0, "oom_killed": False, "count": 1, "failed_start": True}
        main.save_instance_meta(self.path, {"last_crash": crash})
        self.assertEqual(main.current_crash_state(self.path, [container], False), {"state": "crashed", **crash})
        # Started again since, and shut down from inside the game
        main.save_instance_meta(self.path, {"last_crash": {**crash, "time": now - 600}})
        self.assertIsNone(main.current_crash_state(self.path, [container], False))

    def test_diagnostics_explains_it(self):
        crash = {"state": "halted", "exit_code": 0, "failed_start": True, "failed_starts": True, "count": 3}
        self.assertEqual(diagnostics.explain(None, crash, True),
                         "It failed to start, with exit code 0. That happened 3 times in a row, so Isopod stopped restarting it.")


if __name__ == "__main__":
    unittest.main()
