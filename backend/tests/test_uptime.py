"""How long servers have run and the most players they had (#58)."""
import json
import os
import subprocess
import time
from unittest import TestCase, mock

import yaml

from backend import crashes, main, uptime
from backend.tests import test_server_names
from backend.tests.test_server_operations import SERVICE, ServerCase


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

    def test_a_stop_reported_after_the_next_start(self):
        self.assertEqual(self.count((1000, 1060), (1100, 1110), (1000, 1090)), 100)

    def test_an_unknown_start_is_not_guessed(self):
        self.assertEqual(self.count((1000, 1060), (None, 1100)), 60)

    def test_old_runs_seen_again_do_not_count_twice(self):
        day = 24 * 3600
        self.assertEqual(self.count((1000, 1120), (3 * day, 3 * day + 5), (1000, 1120)), 125)
        runs = [(n * day, n * day + 10) for n in range(1, 10)]
        self.assertEqual(self.count(*runs, *runs), 90)

    def test_start_times_that_differ_a_little_are_one_run(self):
        self.assertEqual(self.count((1000, 1060), (1000.4, 1100)), 100)

    def test_the_run_going_on_is_part_of_the_total(self):
        meta = uptime.add_run({}, 1000, 1600)
        self.assertEqual(uptime.total(meta, 2000, 2050), 650)
        self.assertEqual(uptime.total({}, 2000, 2050), 50)
        self.assertEqual(uptime.total(meta), 600)

    def test_damaged_or_future_metadata(self):
        for saved in (None, 5, [], {"seconds": "x"}, {"seconds": True, "until": float("nan")}, {"seconds": -4}):
            self.assertEqual(self.count((1000, 1010), meta={"uptime": saved}), 10)
        for runs in (None, 7, [1], [[1, 2, 3]], [["a", None]], [[5000, 4000]]):
            self.assertEqual(self.count((1000, 1010), meta={"uptime": {"seconds": 5, "runs": runs}}), 15)
        # Saved while the clock was a year ahead
        ahead = [[time.time() + n * 9e6, time.time() + n * 9e6 + 5] for n in range(1, 7)]
        self.assertEqual(self.count((1000, 1010), meta={"uptime": {"seconds": 5, "runs": ahead}}), 15)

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
        main.record_running_servers()
        watchdog = crashes.CrashWatchdog(main._instance_path_for_project, main.try_save_instance_meta, lambda _: "never",
                                         mock.Mock(), stopped=main.record_stop)
        event = {"Type": "container", "Actor": {"ID": "c1", "Attributes": {"com.docker.compose.project": "one", "exitCode": "0"}}}
        # Isopod didn't see it start, so Docker's memory of it counts
        watchdog.handle_event({**event, "Action": "kill"}, now=self.now + 20)
        watchdog.handle_event({**event, "Action": "die"}, now=self.now + 20)
        self.containers = [self.container("exited", 500, finished=-20)]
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

    def test_a_server_that_stops_while_the_loop_looks(self):
        def listing(**_):
            clock.return_value += 30  # Docker is slow, and it stopped meanwhile
            return [self.container("running", 100)]
        self.docker.containers.list.side_effect = listing
        with mock.patch.object(main.time, "time", return_value=self.now) as clock:
            main.record_running_servers()
        self.assertEqual(uptime.total(main.get_instance_meta(self.path)), 100)

    def test_a_copy_starts_from_zero(self):
        main.record_run(self.path, self.now - 500, self.now, online=12)
        original = main.get_instance_meta(self.path)
        self.assertEqual((uptime.total(original), uptime.peak(original)), (500, 12))
        copy = main.duplicate_instance("one", main.DuplicateInstanceRequest(name="Copy"))["id"]
        imported = test_server_names.ServerNameTests.import_zip(self, {
            "docker-compose.yml": yaml.dump({"services": {"mc": SERVICE}}), "isopod-meta.json": json.dumps(original)}, name="Other")
        for slug in (copy, imported):
            meta = main.get_instance_meta(os.path.join(self.folder, slug))
            self.assertEqual((uptime.total(meta), uptime.peak(meta)), (0, 0))
        self.assertEqual(main.get_instance_meta(self.path), original)


if __name__ == "__main__":
    import unittest
    unittest.main()
