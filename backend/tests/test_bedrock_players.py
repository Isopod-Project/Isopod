"""Online players on a Bedrock server, rebuilt from the Bedrock Dedicated Server log.

Run from the repo root: python -m unittest discover backend/tests
"""
import os
import subprocess
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from backend import bedrock, players

XUID_TACO = "2535400000000001"
XUID_ALEX = "2535400000000002"

START = """\
[2026-10-28 12:00:00:001 INFO] Starting Server
[2026-10-28 12:00:00:002 INFO] Version: 1.21.120.4
[2026-10-28 12:00:03:000 INFO] Server started.
"""


def connected(name, xuid):
    return f"[2026-10-28 12:01:00:000 INFO] Player connected: {name}, xuid: {xuid}\n"


def spawned(name, xuid):
    return f"[2026-10-28 12:01:02:000 INFO] Player Spawned: {name} xuid: {xuid}, pfid: 7f3c0000aaaa0001\n"


def disconnected(name, xuid):
    return f"[2026-10-28 12:30:00:000 INFO] Player disconnected: {name}, xuid: {xuid}, pfid: 7f3c0000aaaa0001\n"


def listed(*names):
    """What BDS logs for `list`: only the first line has the usual prefix."""
    return f"[2026-10-28 12:40:00:000 INFO] There are {len(names)}/10 players online:\r\n{', '.join(names)}\r\n"


class ParseOnlinePlayersTests(unittest.TestCase):
    def test_connected_players_are_online_with_their_xuids(self):
        log = START + connected("Tacoz YouTube", XUID_TACO) + spawned("Tacoz YouTube", XUID_TACO) + connected("Alex", XUID_ALEX)
        self.assertEqual(bedrock.parse_online_players(log), {"Tacoz YouTube": XUID_TACO, "Alex": XUID_ALEX})

    def test_disconnected_players_are_removed(self):
        log = START + connected("Tacoz YouTube", XUID_TACO) + connected("Alex", XUID_ALEX) + disconnected("Tacoz YouTube", XUID_TACO)
        self.assertEqual(bedrock.parse_online_players(log), {"Alex": XUID_ALEX})

    def test_a_player_who_rejoins_is_listed_once(self):
        log = START + connected("Alex", XUID_ALEX) + disconnected("Alex", XUID_ALEX) + connected("alex", XUID_ALEX)
        self.assertEqual(bedrock.parse_online_players(log), {"alex": XUID_ALEX})

    def test_a_restart_forgets_players_from_the_previous_run(self):
        # The server stopped (or crashed) without logging Alex's disconnect
        log = START + connected("Alex", XUID_ALEX) + START + connected("Tacoz YouTube", XUID_TACO)
        self.assertEqual(bedrock.parse_online_players(log), {"Tacoz YouTube": XUID_TACO})

    def test_nobody_online_after_a_restart(self):
        self.assertEqual(bedrock.parse_online_players(START + connected("Alex", XUID_ALEX) + START), {})

    def test_a_missing_xuid_is_none(self):
        log = START + "[2026-10-28 12:01:00:000 INFO] Player connected: Alex, xuid: \n"
        self.assertEqual(bedrock.parse_online_players(log), {"Alex": None})

    def test_tty_carriage_returns_and_other_lines_are_ignored(self):
        log = (START + connected("Alex", XUID_ALEX)).replace("\n", "\r\n") + "[INFO] Running AutoCompaction...\r\n"
        self.assertEqual(bedrock.parse_online_players(log), {"Alex": XUID_ALEX})

    def test_a_log_without_the_servers_start_cant_tell_who_is_online(self):
        for log in ("", None, connected("Alex", XUID_ALEX)):
            with self.subTest(log=log):
                self.assertIsNone(bedrock.parse_online_players(log))

    def test_a_list_reply_names_everyone_who_joined_before_the_log_begins(self):
        log = connected("Alex", XUID_ALEX) + listed("Tacoz YouTube", "Alex")
        self.assertEqual(bedrock.parse_online_players(log), {"Tacoz YouTube": None, "Alex": XUID_ALEX})

    def test_joins_and_leaves_after_a_list_reply_count(self):
        log = listed("Tacoz YouTube", "Alex") + disconnected("Tacoz YouTube", XUID_TACO) + connected("Steve", "1")
        self.assertEqual(bedrock.parse_online_players(log), {"Alex": None, "Steve": "1"})

    def test_an_empty_list_reply_means_nobody_is_online(self):
        log = connected("Alex", XUID_ALEX) + listed()
        self.assertEqual(bedrock.parse_online_players(log), {})

    def test_an_unfinished_list_reply_changes_nothing(self):
        header = listed("Tacoz YouTube").splitlines(keepends=True)[0]
        self.assertEqual(bedrock.parse_online_players(START + connected("Alex", XUID_ALEX) + header), {"Alex": XUID_ALEX})
        self.assertIsNone(bedrock.parse_online_players(header))

    def test_a_list_reply_with_something_in_between_is_ignored(self):
        header, names = listed("Alex").splitlines(keepends=True)
        for between in (disconnected("Alex", XUID_ALEX), "list\r\n", "save hold\r\n", "[2026-10-28 12:40:00:000 INFO] Running AutoCompaction...\r\n",
                        "\r\n", "one, two\r\n"):
            with self.subTest(between=between):
                self.assertIsNone(bedrock.parse_online_players(header + between + names))
        # What came in between still counts
        log = START + connected("Alex", XUID_ALEX) + header + disconnected("Alex", XUID_ALEX) + names
        self.assertEqual(bedrock.parse_online_players(log), {})

    def test_a_player_can_be_called_list(self):
        self.assertEqual(bedrock.parse_online_players(listed("list") + connected("Alex", XUID_ALEX)),
                         {"list": None, "Alex": XUID_ALEX})

    def test_a_player_can_be_called_starting_server(self):
        log = listed("Alex", "Starting Server") + connected("Starting Server", "1")
        self.assertEqual(bedrock.parse_online_players(log), {"Alex": None, "Starting Server": "1"})

    def test_an_add_on_quoting_a_list_reply_changes_nothing(self):
        log = START + connected("Alex", XUID_ALEX)
        for quote in ("[2026-10-28 12:40:00:000 INFO] [Scripting] There are 0/10 players online:\n",
                      "[2026-10-28 12:40:00:000 INFO] There are 0/10 players online: really\n"):
            with self.subTest(quote=quote):
                self.assertEqual(bedrock.parse_online_players(log + quote), {"Alex": XUID_ALEX})


class MaxPlayersTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def write_properties(self, text):
        with open(os.path.join(self.dir.name, "server.properties"), "w") as f:
            f.write(text)

    def test_reads_max_players(self):
        self.write_properties("server-name=Test\nmax-players=25\nonline-mode=true\n")
        self.assertEqual(bedrock.read_max_players(self.dir.name), 25)

    def test_falls_back_to_the_bds_default(self):
        self.assertEqual(bedrock.read_max_players(self.dir.name), bedrock.DEFAULT_MAX_PLAYERS)
        self.write_properties("max-players=lots\n")
        self.assertEqual(bedrock.read_max_players(self.dir.name), bedrock.DEFAULT_MAX_PLAYERS)


class OnlinePlayersTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        os.makedirs(os.path.join(self.dir.name, "data"))
        with open(os.path.join(self.dir.name, "data", "server.properties"), "w") as f:
            f.write("max-players=12\n")
        players.forget("bedrock-test")
        self.addCleanup(players.forget, "bedrock-test")

    def logs(self, stdout, returncode=0):
        return mock.patch("backend.bedrock.subprocess.run", return_value=subprocess.CompletedProcess([], returncode, stdout, ""))

    def test_players_endpoint_result_for_a_running_server(self):
        with self.logs(START + connected("Tacoz YouTube", XUID_TACO)):
            result = players.online_players("bedrock-test", self.dir.name, is_bedrock=True)
        self.assertEqual(result, {
            "available": True, "online": 1, "max": 12,
            "players": ["Tacoz YouTube"], "xuids": {"Tacoz YouTube": XUID_TACO},
        })

    def test_unavailable_when_the_log_cant_be_read(self):
        with self.logs("", returncode=1):
            result = players.online_players("bedrock-test", self.dir.name, is_bedrock=True)
        self.assertFalse(result["available"])

    def test_a_server_that_is_still_starting_has_nobody_online(self):
        with self.logs("Downloading Bedrock server...\n"), mock.patch.object(bedrock, "run_command") as run:
            self.assertEqual(bedrock.online_players(self.dir.name)["players"], [])
        run.assert_not_called()

    def rotated(self, answer):
        """A server whose log lost its start. `answer` is what `list` adds to the log."""
        log = ["[2026-10-28 12:35:00:000 INFO] A noisy add-on\n" * 10_000]
        sent = []

        def run_command(path, command):
            time.sleep(0.05)
            sent.append(command)
            log.append(answer)
            return True, ""
        for name, stand_in in (("_read_log", lambda path: "".join(log)), ("run_command", run_command)):
            patcher = mock.patch.object(bedrock, name, stand_in)
            patcher.start()
            self.addCleanup(patcher.stop)
        return sent

    def test_a_rotated_log_is_filled_in_with_list_once(self):
        sent = self.rotated(listed("Tacoz YouTube"))
        for _ in range(3):
            self.assertEqual(bedrock.online_players(self.dir.name)["players"], ["Tacoz YouTube"])
        self.assertEqual(sent, ["list"])

    def test_requests_at_the_same_time_send_list_once(self):
        sent = self.rotated(listed("Tacoz YouTube"))
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(bedrock.online_players, [self.dir.name] * 4))
        self.assertEqual([r["players"] for r in results], [["Tacoz YouTube"]] * 4)
        self.assertEqual(sent, ["list"])

    def test_a_stuck_server_doesnt_hold_up_another(self):
        self.rotated(listed("Tacoz YouTube"))
        with bedrock._list_locks.setdefault("/servers/stuck", threading.Lock()), ThreadPoolExecutor(1) as pool:
            result = pool.submit(bedrock.online_players, self.dir.name).result(timeout=5)
        self.assertEqual(result["players"], ["Tacoz YouTube"])

    def test_a_server_that_doesnt_answer_list_is_asked_again_later(self):
        sent = self.rotated("")
        for _ in range(3):
            self.assertIsNone(bedrock.online_players(self.dir.name))
        self.assertEqual(sent, ["list"])
        with mock.patch.object(bedrock, "LIST_RETRY_SECONDS", 0):
            self.assertIsNone(bedrock.online_players(self.dir.name))
        self.assertEqual(sent, ["list", "list"])


if __name__ == "__main__":
    unittest.main()
