"""How long servers have run and the most players they had (#58)."""
import subprocess
import time
from unittest import TestCase, mock

from backend import crashes, main, uptime
from backend.tests.test_server_operations import ServerCase


class CountTests(TestCase):
    def count(self, *runs, meta=None):
        meta = dict(meta or {})
        for began, ended in runs:
            meta.update(uptime.add_run(meta, began, ended) or {})
        return uptime.total(meta)

    def test_runs_add_up_and_the_same_time_counts_once(self):
        self.assertEqual(self.count((1000, 1600), (2000, 2300)), 900)
        # The loop during a run, its stop event, and Docker's memory of it
        self.assertEqual(self.count((1000, 1060), (1000, 1120), (1000, 1130), (1000, 1130)), 130)
        self.assertEqual(self.count((1000, 1600), (2000, 2300), (1000, 1600)), 900)

    def test_a_stop_without_its_start_adds_to_a_recent_count_only(self):
        self.assertEqual(self.count((1000, 1060), (None, 1100)), 100)
        self.assertEqual(self.count((1000, 1060), (None, 9000)), 60)
        self.assertEqual(self.count((None, 9000)), 0)

    def test_the_run_going_on_is_part_of_the_total(self):
        meta = uptime.add_run({}, 1000, 1600)
        self.assertEqual(uptime.total(meta, 2000, 2050), 650)
        self.assertEqual(uptime.total({}, 2000, 2050), 50)
        self.assertEqual(uptime.total(meta), 600)

    def test_damaged_or_future_metadata(self):
        for saved in (None, 5, [], {"seconds": "x"}, {"seconds": True, "until": float("nan")}, {"seconds": -4}):
            self.assertEqual(self.count((1000, 1010), meta={"uptime": saved}), 10)
        # Saved while the clock was a year ahead
        self.assertEqual(self.count((1000, 1010), meta={"uptime": {"seconds": 5, "until": 32_000_000}}), 15)

    def test_players_from_the_health_check(self):
        def state(*outputs):
            return {"Health": {"Log": [{"Output": o} for o in outputs]}}
        java = "localhost:25565 : version=Paper 1.21.4 online=3 max=20 motd='online=99 max=1'\n"
        self.assertEqual(uptime.players_online(state(java, java.replace("=3", "=2"), "connection refused")), 3)
        self.assertEqual(uptime.players_online(state("127.0.0.1:19132 : version=1.26.71 online=4 max=10\n")), 4)
        for nothing in ({}, {"Health": None}, {"Health": {"Log": None}}, state("Java process suspended by Autopause function")):
            self.assertEqual(uptime.players_online(nothing), 0)
        self.assertEqual(uptime.add_players({"peak_players": 3}, 2), None)
        self.assertEqual(uptime.add_players({"peak_players": 3}, 4), {"peak_players": 4})


def docker_time(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


class ServerUptimeTests(ServerCase):
    def setUp(self):
        super().setUp()
        self.containers = []
        self.docker.containers.list.side_effect = lambda **_: self.containers
        self.now = int(time.time())

    def container(self, status, began, finished=0, code=0, health=""):
        container = mock.Mock(id="c1", short_id="c1", status=status, labels={"com.docker.compose.project": "one"}, attrs={"State": {
            "StartedAt": docker_time(self.now - began), "FinishedAt": docker_time(self.now - finished) if finished else "0001-01-01T00:00:00Z",
            "ExitCode": code, "Health": {"Log": [{"Output": health}]}}})
        container.name, container.image.tags = "isopod_one", ["itzg/minecraft-server"]
        return container

    def uptime(self):
        with mock.patch.object(main.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")):
            return main.read_instance_status("one")["uptime"]

    def test_a_new_server(self):
        self.assertEqual(self.uptime(), {"session_seconds": None, "total_seconds": 0, "peak_players": 0})

    def test_runs_across_stops_and_starts(self):
        self.containers = [self.container("running", 500, health="v : version=1 online=2 max=20 motd='x'")]
        self.assertAlmostEqual(self.uptime()["session_seconds"], 500, delta=5)
        main.record_running_servers()
        watchdog = crashes.CrashWatchdog(main._instance_path_for_project, main.try_save_instance_meta, lambda _: "never",
                                         mock.Mock(), stopped=main.record_stop)
        event = {"Type": "container", "Actor": {"ID": "c1", "Attributes": {"com.docker.compose.project": "one", "exitCode": "0"}}}
        # Isopod didn't see it start
        watchdog.handle_event({**event, "Action": "kill"}, now=self.now + 20)
        watchdog.handle_event({**event, "Action": "die"}, now=self.now + 20)
        self.containers = []
        stopped = self.uptime()
        self.assertEqual((stopped["session_seconds"], stopped["peak_players"]), (None, 2))
        self.assertAlmostEqual(stopped["total_seconds"], 520, delta=5)
        # A run it saw from start to end
        for action, at in (("start", 100), ("kill", 400), ("die", 400)):
            watchdog.handle_event({**event, "Action": action}, now=self.now + at)
        self.assertAlmostEqual(self.uptime()["total_seconds"], 820, delta=5)

    def test_a_stop_that_isopod_missed(self):
        self.containers = [self.container("exited", 1000, finished=400)]
        for _ in range(2):
            self.assertEqual(self.uptime()["total_seconds"], 600)

    def test_time_after_a_power_cut_does_not_count(self):
        self.containers = [self.container("exited", 9000, finished=10, code=255)]
        main.record_run(self.path, self.now - 9000, self.now - 8000)
        self.assertEqual(self.uptime()["total_seconds"], 1000)


if __name__ == "__main__":
    import unittest
    unittest.main()
