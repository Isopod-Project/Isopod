"""The Diagnostics panel: why a server stopped, and a download without secrets (#212)."""
import io
import json
import logging
import logging.handlers
import os
import sys
import tempfile
import time
import unittest
import zipfile
from datetime import datetime, timezone
from unittest import mock

from backend import crashes, diagnostics, main, state_files

IDLE = {"Status": "exited", "ExitCode": 0, "OOMKilled": False}


def docker_time(at: float) -> str:
    return datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class FakeContainer:
    def __init__(self, status="running", log=b"", **state):
        self.status = status
        self.attrs = {"State": {"Status": status, **state}, "RestartCount": 2}
        self._log = log

    def logs(self, since=None, **_):
        self.asked_since = since
        return self._log


class RunsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, diagnostics.RUNS_FILE)

    def runs(self, at, container="box"):
        runs = diagnostics.Runs(self.path)
        with mock.patch.object(diagnostics.time, "time", return_value=at), \
             mock.patch.object(diagnostics.socket, "gethostname", return_value=container):
            runs.start()
        return runs

    def test_restarts_are_counted_until_the_container_is_replaced(self):
        self.assertEqual([self.runs(t).restarts for t in (100, 200, 300)], [0, 1, 2])
        self.assertEqual(self.runs(400, "new").restarts, 0)

    def test_the_time_between_the_last_sign_of_life_and_the_start_counts_as_down(self):
        first = self.runs(1000)
        with mock.patch.object(diagnostics.time, "time", return_value=1060):
            first.alive()
        second = self.runs(1200)
        self.assertEqual([second.was_down(t) for t in (1030, 1060, 1150, 1200, 1230)], [False, True, True, True, False])
        self.assertTrue(self.runs(5000).was_down(1150), "forgot the earlier gap")

    def test_servers_that_stop_slowly_before_an_update_stopped_with_isopod(self):
        first = self.runs(1000)
        for at, call in ((1010, first.stopping), (1070, first.alive), (1080, first.stopping)):
            with mock.patch.object(diagnostics.time, "time", return_value=at):
                call()
        self.assertTrue(self.runs(1100).was_down(1040))

    def test_a_damaged_file_does_not_stop_isopod_from_starting(self):
        state_files.write(self.path, {"alive": "x", "gaps": [[1], "a", [1, "b"], None], "container": 3})
        self.assertEqual(self.runs(100).gaps, [])


class OwnLogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "isopod.log")
        streams = sys.stdout, sys.stderr
        sys.stdout = self.screen = io.StringIO()

        def restore():
            sys.stdout, sys.stderr = streams
            for name in ("isopod.output", "uvicorn.error"):
                log = logging.getLogger(name)
                for handler in log.handlers[:]:
                    if isinstance(handler, logging.handlers.RotatingFileHandler):
                        log.removeHandler(handler)
                        handler.close()
        self.addCleanup(restore)
        diagnostics.keep_own_log(self.path)

    def test_what_isopod_prints_is_kept_and_still_printed(self):
        print("first", 1)
        print("half ", end="")
        print("line")
        logging.getLogger("uvicorn.error").error("it broke")
        kept = diagnostics.own_log(self.path)
        self.assertRegex(kept, r"(?m)^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d UTC first 1$")
        self.assertIn(" half line\n", kept)
        self.assertIn(" it broke\n", kept)
        self.assertEqual(self.screen.getvalue(), "first 1\nhalf line\n")

    def test_the_file_stays_small(self):
        for _ in range(60):
            print("x" * 100_000)
        size = sum(os.path.getsize(os.path.join(self.tmp.name, name)) for name in os.listdir(self.tmp.name))
        self.assertLessEqual(size, 2 * diagnostics.OWN_LOG_BYTES)

    def test_a_log_that_cannot_be_written_does_not_stop_printing(self):
        with mock.patch.object(logging.FileHandler, "emit", side_effect=OSError("full")):
            print("still here")
        self.assertIn("still here", self.screen.getvalue())


class RedactTests(unittest.TestCase):
    def test_secrets_are_hidden(self):
        for text in (
            "rcon.password=hunter22", "RCON_PASSWORD: hunter22", '"RCON_PASSWORD": "hunter22"', "CF_API_KEY=hunter22",
            "management-server-secret='hunter22'", "x-api-key: hunter22", "Authorization: Bearer hunter22hunter22",
            "https://discord.com/api/webhooks/1/hunter22", "https://me:hunter22@example.com/x", "accessToken = hunter22",
            "Cookie: isopod_session=hunter22; isopod_device=hunter22", '"cookie": "a=hunter22"', "isopod_session=hunter22",
            '{"name":"RCON_PASSWORD","value":"hunter22"}', '{"name": "RCON_PASSWORD",\n  "value": "hunter22"}',
            '2026-12-23T13:48:00.1Z   "name": "RCON_PASSWORD",\n2026-12-23T13:48:00.2Z   "value": "hunter22"',
            r'{"message":"{\"cookie\":\"isopod_session=hunter22\"}"}', r'{"m":"{\"password\":\"a hunter22\"}"}',
            r'"password": "a\"b hunter22"', json.dumps(json.dumps({"password": 'z"3 hunter22', "a": 1})),
            json.dumps({"m": json.dumps({"m": json.dumps({"password": 'z"3 hunter22'})})}),
            "password: 'a hunter22", "token=\"" + "a" * 5000 + ' hunter22"',
            "Alex issued server command: /register hunter22 hunter22", "Alex issued server command: /authme:l hunter22",
            "/changepassword old hunter22",
            r'{"m":"{\"name\":\"API_KEY\",\"value\":\"hunter22\"}"}',
            "Isopod setup code: hunter22 (also saved in /servers/x).",
        ):
            with self.subTest(text):
                self.assertNotIn("hunter22", diagnostics.redact(text))

    def test_colours_do_not_split_a_secret(self):
        self.assertEqual(diagnostics.redact("\x1b[0;31mhun\x1b[0mter22 rcon.password\x1b[1m=other", ["hunter22"]), "<hidden> rcon.password=<hidden>")

    def test_known_values_are_hidden_wherever_they_are(self):
        self.assertEqual(diagnostics.redact("a s3cr3t! b", ["s3cr3t!", "", None]), "a <hidden> b")

    def test_public_addresses_are_hidden_but_versions_and_home_networks_are_not(self):
        hidden = diagnostics.redact("Steve[/8.8.4.4:5123] logged in; listening on 8.8.8.8:25565 and [2001:4860:4860::8888]")
        self.assertNotRegex(hidden, r"8\.8|4860")
        for text in ("Steve connected from 8.8.8.8", "Steve logged in with IP 8.8.8.8.", "banned 1.21.50.10:5123", "(/1.21.50.10)", "ip=8.8.8.8", "ip=1.18.123.123",
                     "banned IP 1.21.50.10", '"address": "1.21.50.10"', "Steve connected from 1.18.123.123",
                     r'{"m":"{\"ip\":\"1.18.123.123\"}"}', "from 2600::1", "[/2600::1]:5123", "ip:2600::1", "/2600:1:2:3:4:5:6:7:5123", "2600::1: timed out"):
            self.assertIn("<public address>", diagnostics.redact(text))
            self.assertNotRegex(diagnostics.redact(text), r"2600|1\.18|1\.21")
        self.assertNotIn("8.8.8", diagnostics.redact("8.8.8.8-8.8.8.9"))
        for text in ("ip=8.8.8.8+1.1.1.1", "8.8.8.8+2", "VM 8.8.8.8+1.1.1.1"):
            self.assertNotIn("8.8.8", diagnostics.redact(text))
        self.assertNotIn("1.18", diagnostics.redact("version\n1.18.123.123"))
        self.assertNotIn("1.18", diagnostics.redact("ip=1.18.123.123-1.18.123.124"))
        self.assertEqual(diagnostics._redact_values({"mc_version": "1.21.50.10", "ip": "1.21.50.10"}, []), {"mc_version": "1.21.50.10", "ip": "<public address>"})
        for text in ("Version 1.21.50.10", "(OpenJDK 64-Bit Server VM 25.0.5.1+2-LTS; Eclipse Adoptium Temurin-25.0.5.1+2)", "bedrock-server-1.21.50.10.zip", "bedrock-server-26.1.5.2.zip", "Version: 1.21.50.10", '"version": "1.21.50.10"', "::1", "fe80::1", "Foo::bar", "abc::add", "dec::feed", "aa:bb:cc:dd:ee:ff", "Alex[/192.168.1.20:5123]", "12:30:45 [Server thread/INFO]: Done (5.1s)!"):
            self.assertEqual(diagnostics.redact(text), text)

    def test_a_password_java_wrote_with_backslashes(self):
        self.assertIn("hunter:22", diagnostics.secrets_in_properties("rcon.password=hunter\\:22\n"))
        self.assertIn("hunter\u00e9", diagnostics.secrets_in_properties("rcon.password=hunter\\u00E9\n"))
        self.assertIn("hello\U0001F980world", diagnostics.secrets_in_properties("rcon.password=hello\\uD83E\\uDD80world\n"))
        self.assertEqual(diagnostics.redact("a\U0001F600b", ["a\U0001F600b"]), "<hidden>")

    def test_a_line_made_to_be_slow_is_not(self):
        # Something that takes the square of the length would still need minutes for this
        length = diagnostics.TAIL_BYTES // 4
        started = time.monotonic()
        for part in ("a", "token", "password ", "://", "a:", "1.", "token=\"", "bearer ", "\x1b[", "://a:", "setup code: ", "cookie", "secret\", ", "secret\\\\\\\"", "\\\\\\", "ip ", "isopod_session", "token=\\\"", "token=\\\"a\n", "/l ", "::", "a::", "2600::1 "):
            diagnostics.redact(part * (length // len(part)))
        self.assertLess(time.monotonic() - started, 20)


class ExplainTests(unittest.TestCase):
    def test_every_way_to_stop_has_its_own_reason(self):
        exited = {"Status": "exited", "ExitCode": 1}
        reasons = [
            diagnostics.explain({"Status": "running"}, None, True),
            diagnostics.explain(None, None, False),
            diagnostics.explain(None, None, True),
            diagnostics.explain(exited, None, True, manual_stop_at=20, finished=10),
            diagnostics.explain(IDLE, None, True, finished=10),
            diagnostics.explain(exited, {"state": "crashed", "exit_code": 1}, True),
            diagnostics.explain(exited, {"state": "crashed", "exit_code": 137, "oom_killed": True}, True),
            diagnostics.explain(exited, {"state": "halted", "exit_code": 1, "count": 3}, True),
            diagnostics.explain(exited, {"state": "isopod"}, True),
        ]
        for reason, part in zip(reasons, ("Running", "never been started", "stopping it from Isopod", "killed from Isopod",
                                          "shut down normally", "exit code 1", "ran out of memory", "3 times", "Isopod restarted")):
            self.assertIn(part, reason)
        self.assertEqual(len(set(reasons)), len(reasons))


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # get_instance_path resolves links, and the temporary folder may be behind one
        self.servers = os.path.realpath(self.tmp.name)
        self.path = os.path.join(self.servers, "srv")
        os.makedirs(os.path.join(self.path, "data", "crash-reports"))
        with open(os.path.join(self.path, "docker-compose.yml"), "w") as f:
            f.write("services:\n  mc:\n    image: itzg/minecraft-server\n    environment:\n      RCON_PASSWORD: rcon-in-compose\n")
        self.now = time.time()
        self.runs = diagnostics.Runs(os.path.join(self.servers, "runs.json"))
        self.runs.gaps = [[self.now - 100, self.now - 50]]
        self.containers = []
        self.client = mock.Mock()
        self.client.info.return_value = {"ServerVersion": "29.0", "CgroupVersion": "2", "Driver": "overlay2", "NCPU": 4, "MemTotal": 8 << 30}
        for patch in (
            mock.patch.object(main, "SERVERS_DIR", self.servers),
            mock.patch.object(main, "isopod_runs", self.runs),
            mock.patch.object(main, "get_docker_client", return_value=self.client),
            mock.patch.object(main, "instance_containers", side_effect=lambda _: self.containers),
            mock.patch.object(diagnostics, "runs_own_docker", return_value=True),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def stopped(self, ago, code=0, oom=False, log=b""):
        self.containers = [FakeContainer("exited", log, ExitCode=code, OOMKilled=oom,
                                         StartedAt=docker_time(self.now - 1000), FinishedAt=docker_time(self.now - ago))]

    def crash(self):
        return main.current_crash_state(self.path, self.containers, False)

    def server(self):
        return main.get_diagnostics()["servers"][0]

    def test_a_server_that_stopped_with_isopod_is_not_shown_as_crashed(self):
        for code in (0, 137, 143, 255):
            self.stopped(ago=80, code=code)
            self.assertEqual(self.crash()["state"], "isopod", code)
        self.assertIn("because Isopod restarted", self.server()["reason"])

    def test_running_out_of_memory_or_crashing_at_another_time_still_is(self):
        self.stopped(ago=80, code=137, oom=True)
        self.assertEqual((self.crash()["state"], self.crash()["oom_killed"]), ("crashed", True))
        self.stopped(ago=300, code=1)
        self.assertEqual(self.crash()["state"], "crashed")
        self.stopped(ago=300)
        self.assertIsNone(self.crash())

    def test_servers_on_the_computers_own_docker_do_not_stop_with_isopod(self):
        with mock.patch.object(diagnostics, "runs_own_docker", return_value=False):
            self.stopped(ago=80, code=1)
            self.assertEqual(self.crash()["state"], "crashed")

    def test_dismissing_hides_it_on_the_dashboard_but_not_the_reason(self):
        for ago, code, reason in ((80, 0, "Isopod restarted"), (300, 1, "exit code 1")):
            self.stopped(ago=ago, code=code)
            main.dismiss_crash("srv")
            self.assertIsNone(self.crash())
            self.assertIn(reason, self.server()["reason"])

    def test_a_crash_right_before_isopod_stopped_stays_a_crash(self):
        self.stopped(ago=80, code=1)
        main.save_instance_meta(self.path, {"last_crash": {"time": self.now - 80, "exit_code": 1}})
        self.assertEqual(self.crash()["state"], "crashed")
        main.save_instance_meta(self.path, {"last_crash": None})
        os.makedirs(os.path.join(self.path, "data", "logs"))
        with open(os.path.join(self.path, "data", "logs", "latest.log"), "w") as f:
            f.write("java.lang.OutOfMemoryError: Java heap space\n")
        self.assertEqual((self.crash()["state"], self.crash()["oom_killed"]), ("crashed", True))
        os.remove(os.path.join(self.path, "data", "logs", "latest.log"))
        self.stopped(ago=80, code=1, log=b"java.lang.OutOfMemoryError: Java heap space\n")
        self.assertEqual((self.crash()["state"], self.crash()["oom_killed"]), ("crashed", True))

    def test_only_what_a_container_printed_since_its_last_start_counts(self):
        container = FakeContainer("exited", b"x", StartedAt="2026-12-23T10:00:00.123456789Z")
        self.assertEqual(main._safe_logs(container), "x")
        self.assertAlmostEqual(container.asked_since, main._docker_time("2026-12-23T10:00:00") + 0.123456, places=5)
        self.assertEqual(main._safe_logs(FakeContainer("created", b"x", StartedAt="0001-01-01T00:00:00Z")), "x")

    def test_a_container_that_never_ran_has_no_times(self):
        never = "0001-01-01T00:00:00Z"
        self.containers = [FakeContainer("created", ExitCode=0, OOMKilled=False, StartedAt=never, FinishedAt=never)]
        server = self.server()
        self.assertEqual((server["started"], server["finished"], server["exit_code"]), (None, None, None))
        self.assertIn("never ran", server["reason"])

    def test_a_server_cannot_slow_the_download_down(self):
        self.stopped(ago=300, code=1, log=b"x" * diagnostics.TAIL_BYTES)
        data = os.path.join(self.path, "data")
        with open(os.path.join(data, "server.properties"), "w") as f:
            f.writelines(f"password{i}=value{i}\n" for i in range(50_000))
        with open(os.path.join(data, "crash-reports", "crash-1.txt"), "w") as f:
            f.write("a" * 200_000)
        started = time.monotonic()
        main.download_diagnostics()
        crashes.latest_crash_report(self.path)
        self.assertLess(time.monotonic() - started, 10)

    def test_a_kill_that_took_a_moment_is_not_a_crash(self):
        def kill(*_args, **_kwargs):
            time.sleep(1.1)
            self.now = time.time()
            self.stopped(ago=0, code=137)
            return mock.Mock(returncode=0)
        with mock.patch.object(main.server_operations, "run", side_effect=kill), mock.patch.object(main, "repair_compose_service"):
            main.kill_instance("srv")
        self.assertIsNone(self.crash())
        self.assertIn("killed from Isopod", self.server()["reason"])

    def test_the_report_has_what_a_bug_report_needs(self):
        self.stopped(ago=300, code=1)
        report = main.get_diagnostics()
        self.assertEqual(report["docker"]["version"], "29.0")
        self.assertEqual((report["host"]["cpus"], report["host"]["memory"]), (4, 8 << 30))
        server = report["servers"][0]
        self.assertEqual((server["state"], server["exit_code"], server["restarts"]), ("exited", 1, 2))
        self.assertAlmostEqual(server["started"], self.now - 1000, delta=1)

    def test_it_also_works_without_docker(self):
        self.client.info.side_effect = OSError("no such file")
        report = main.get_diagnostics()
        self.assertFalse(report["docker"]["running"])
        self.assertIn("Docker isn't running", report["servers"][0]["reason"])
        with mock.patch.object(main, "get_docker_client", return_value=None):
            self.assertFalse(main.get_diagnostics()["docker"]["running"])

    def test_the_download_has_the_logs_and_no_secrets(self):
        self.stopped(ago=300, code=1, log=b"bye rcon-in-compose\nrcon-in-properties\nenv-key-1234\n")
        data = os.path.join(self.path, "data")
        with open(os.path.join(data, "server.properties"), "w") as f:
            f.write("motd=hi\nrcon.password=rcon-in-properties\n")
        with open(os.path.join(data, "crash-reports", "crash-1.txt"), "w") as f:
            f.write("---- Minecraft Crash Report ----\nenv-key-1234\n")
        with mock.patch.object(main, "cf_api_key", return_value="env-key-1234"), \
             mock.patch.object(diagnostics, "own_log", return_value="own output env-key-1234\n"):
            answer = main.download_diagnostics()
        with zipfile.ZipFile(io.BytesIO(answer.body)) as zipf:
            files = {name: zipf.read(name).decode() for name in zipf.namelist()}
        self.assertLessEqual({"README.txt", "diagnostics.json", "isopod.log", "servers/srv/output.log", "servers/srv/crash-report.txt"}, set(files))
        self.assertIn("bye <hidden>", files["servers/srv/output.log"])
        self.assertEqual(json.loads(files["diagnostics.json"])["servers"][0]["exit_code"], 1)
        for secret in ("rcon-in-compose", "rcon-in-properties", "env-key-1234"):
            self.assertNotIn(secret, "".join(files.values()))

    def test_a_server_name_that_looks_like_a_secret_keeps_the_json_valid(self):
        main.save_instance_meta(self.path, {"name": "Cookie: Survival"})
        with zipfile.ZipFile(io.BytesIO(main.download_diagnostics().body)) as zipf:
            self.assertEqual(json.loads(zipf.read("diagnostics.json"))["servers"][0]["name"], "Cookie: <hidden>")

    def test_a_server_without_a_container_gives_its_own_log_file(self):
        os.makedirs(os.path.join(self.path, "data", "logs"))
        with open(os.path.join(self.path, "data", "logs", "latest.log"), "w") as f:
            f.write("Stopping the server\n")
        self.assertEqual(main._server_output("srv", self.path), "Stopping the server\n")


if __name__ == "__main__":
    unittest.main()
