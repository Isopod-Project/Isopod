"""Discord messages about servers (#55)."""
import asyncio
import io
import json
import os
import stat
import threading
import time
import unittest
import zipfile
from unittest import mock

import httpx
from fastapi import HTTPException

from backend import crashes, exports, main, notifications, server_operations
from backend.tests.test_exports import ExportCase

URL = "https://discord.com/api/webhooks/123456789012345678/abcDEF_-ghijklmnopqrstuvwxyz"
OTHER = "https://discord.com/api/webhooks/999999999999999999/zyxwvutsrqponmlkjihgfedcba"
GOOD = {**notifications.DEFAULTS, "url": URL}


class SettingsTests(unittest.TestCase):
    def test_only_discord_webhooks(self):
        for url in (URL, URL + "/", URL.replace("discord.com", "ptb.discord.com"), URL.replace("discord.com/api", "discordapp.com/api/v10")):
            self.assertEqual(notifications.validate({**GOOD, "url": f" {url}\n"})["url"], url)
        for url in ("http" + URL[5:], URL.replace("discord.com", "discord.com.evil.example"), URL.replace("discord.com", "evil.example"),
                    "https://discord.com@evil.example/api/webhooks/123456789012345678/abcdefghijklmnopqrstuvwxyz", URL + "?x=1", URL + "/../../x",
                    "https://discord.com/api/webhooks/1/x", "nonsense", ""):
            with self.subTest(url), self.assertRaises(ValueError):
                notifications.validate({**GOOD, "url": url})

    def test_other_mistakes(self):
        for change in ({"name": "x" * 81}, {"name": "My Discord bot"}, {"avatar_url": "javascript:alert(1)"}, {"avatar_url": "https://x"},
                       {"events": ["reboot"]}, {"events": None}):
            with self.subTest(change), self.assertRaises(ValueError):
                notifications.validate({**GOOD, **change})

    def test_the_secret_is_never_shown(self):
        shown = notifications.shown({**GOOD, "mode": "own"})
        self.assertNotIn("abcDEF", json.dumps(shown))
        self.assertEqual(shown["webhook"], "123456789012345678")


class MessageTests(unittest.TestCase):
    def embed(self, event, settings=GOOD, **server):
        return notifications.message(event, settings, {"name": "One", "at": 1000, **server})["embeds"][0]

    def test_what_they_say(self):
        facts = {"version": "1.21.1", "address": "203.0.113.5:25565", "ran": 3 * 3600 + 120}
        online = self.embed("online", **facts)
        self.assertEqual(online["title"], "One is online")
        self.assertEqual([f["name"] for f in online["fields"]], ["Address", "Version"])
        self.assertEqual(online["timestamp"], "1970-01-01T00:16:40+00:00")
        offline = self.embed("offline", **facts)
        self.assertEqual({f["name"]: f["value"] for f in offline["fields"]}, {"Version": "1.21.1", "Was up for": "3 hours, 2 minutes"})
        self.assertEqual(self.embed("offline", restarting=True)["title"], "One is restarting")
        self.assertNotIn("Address", str(self.embed("online", {**GOOD, "show_address": False}, **facts)))

    def test_crashes(self):
        crash = {"exit_code": 1, "count": 3}
        self.assertEqual(self.embed("crashed", crash=crash, restarts=True)["description"], "It stopped unexpectedly (exit code 1). It's being restarted.")
        self.assertIn("3 times now, so Isopod won't restart it", self.embed("crashed", crash=crash, halted=True)["description"])
        self.assertIn("ran out of memory", self.embed("crashed", crash={**crash, "oom_killed": True})["description"])
        self.assertIn("before it had finished", self.embed("crashed", crash={**crash, "failed_start": True})["description"])
        with_log = self.embed("crashed", crash=crash, log=[f"line {n}" for n in range(20)] + ["```@everyone"])["description"]
        self.assertNotIn("line 10\n", with_log)
        self.assertIn("line 12", with_log)
        self.assertEqual(with_log.count("```"), 2)
        self.assertLess(len(self.embed("crashed", crash=crash, log=["x" * 5000] * 10)["description"]), 4096)
        self.assertNotIn("line", self.embed("crashed", {**GOOD, "show_log": False}, crash=crash, log=["line"])["description"])

    def test_a_name_cannot_ping_or_format(self):
        body = notifications.message("online", GOOD, {"name": "**@everyone** [x](http://x)"})
        self.assertEqual(body["allowed_mentions"], {"parse": []})
        self.assertIn("\\*\\*@everyone\\*\\*", body["embeds"][0]["title"])

    def test_durations(self):
        self.assertEqual([notifications.duration(s) for s in (5, 60, 3600, 90061)], ["less than a minute", "1 minute", "1 hour", "1 day, 1 hour"])


class PostTests(unittest.TestCase):
    def setUp(self):
        self.sleep = self.enterContext(mock.patch.object(notifications.time, "sleep"))

    def post(self, *answers, retries=notifications.RETRIES):
        self.requests, left = [], list(answers)

        def answer(request):
            self.requests.append(request)
            found = left.pop(0)
            if isinstance(found, Exception):
                raise found
            return found
        notifications.post(URL.replace("discord.com", "canary.discord.com"), {"a": 1}, retries, httpx.MockTransport(answer))

    def test_it_goes_to_discord(self):
        self.post(httpx.Response(204))
        self.assertEqual(str(self.requests[0].url), URL)
        self.assertEqual(json.loads(self.requests[0].content), {"a": 1})

    def test_it_tries_again(self):
        self.post(httpx.ConnectError("offline"), httpx.Response(502), httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(204))
        self.assertEqual([c.args[0] for c in self.sleep.call_args_list], [2, 10, 7])
        self.post(httpx.Response(429, headers={"Retry-After": "9999"}), httpx.Response(204))
        self.assertEqual(self.sleep.call_args.args[0], notifications.MAX_RETRY_AFTER)

    def test_it_gives_up(self):
        for answers, retries, message in (([httpx.Response(404)], (1, 2), "doesn't know this webhook"), ([httpx.Response(400)], (1,), "refused"),
                                          ([httpx.ConnectError("x")] * 2, (1,), "Couldn't reach"), ([httpx.Response(429)], (), "too many"),
                                          ([httpx.Response(302, headers={"Location": "http://127.0.0.1/"})], (1,), "error 302")):
            with self.subTest(message), self.assertRaisesRegex(notifications.SendError, message):
                self.post(*answers, retries=retries)
            self.assertEqual(len(self.requests), len(answers))


class SenderTests(unittest.TestCase):
    def test_one_server_in_order_and_others_meanwhile(self):
        go_on, sent, done = threading.Event(), [], threading.Event()

        def send(path, event):
            if event == "a1":
                go_on.wait(5)
            if event == "a2":
                raise RuntimeError("this one fails")
            sent.append(event)
            if event == "a3":
                done.set()
            if event == "b1":
                go_on.set()
        sender = notifications.Sender(send)
        for path, event in (("a", "a1"), ("a", "a2"), ("a", "a3"), ("b", "b1")):
            sender.add(path, event)
        self.assertTrue(done.wait(5))
        self.assertEqual(sent, ["b1", "a1", "a3"])


class ServerTests(ExportCase):
    def setUp(self):
        super().setUp()
        self.posted = []
        self.enterContext(mock.patch.object(notifications, "post", lambda url, body, *_: self.posted.append((url, body["embeds"][0]["title"]))))
        # Right away instead of in the background
        self.enterContext(mock.patch.object(main.discord_sender, "add", main._send_discord))
        self.enterContext(mock.patch.object(main, "_wait_until_ready"))
        self.enterContext(mock.patch.object(main, "_last_log_lines", return_value=["Boom"]))
        self.enterContext(mock.patch.dict(main._starting_runs, clear=True))
        self.name = main.server_name(self.path)

    def tell(self, event="offline", **details):
        main.notify_discord(self.path, event, {"container": "c1", "began": 100.0, "at": 200.0, **details})

    def save(self, server="one", **values):
        req = main.DiscordRequest(**{"url": URL, **values})
        return main.save_discord(server, req) if server else main.save_shared_discord(req)

    def test_nothing_is_sent_without_settings(self):
        self.tell()
        self.assertEqual(self.posted, [])

    def test_a_server_follows_the_shared_settings_has_its_own_or_none(self):
        self.save(None)
        self.tell()
        self.save(url=OTHER)
        self.tell()
        self.save(mode="off")
        self.tell()
        self.save(mode="inherit")
        self.tell()
        self.assertEqual([url for url, _ in self.posted], [URL, OTHER, URL])
        self.assertNotIn("url", main.state_files.read(os.path.join(self.path, "discord.json")))

    def test_only_the_chosen_events(self):
        self.save(events=["online"])
        self.tell("starting")
        self.tell("online")
        self.tell()
        self.assertEqual([title for _, title in self.posted], [f"{self.name} is online"])

    def events(self):
        return [title.rsplit(" ", 1)[1] for _, title in self.posted]

    def test_online_is_told_once_per_run_and_never_after_its_end(self):
        self.save()
        for event, began in (("starting", 100.0), ("online", 100.0), ("online", 100.0), ("offline", 100.0), ("online", 100.0),
                             ("starting", 300.0), ("online", 100.0), ("crashed", 300.0), ("online", 300.0), ("starting", 400.0), ("online", 400.0)):
            self.tell(event, began=began)
        self.assertEqual(self.events(), ["starting", "online", "offline", "starting", "crashed", "starting", "online"])

    def test_a_damaged_file_does_not_send_to_the_shared_channel(self):
        self.save(None)
        for text in ('{"mode": "off"', '{"mode": "own", "url": "x"}', '{"mode": 5}', "[]"):
            with self.subTest(text):
                self.write("discord.json", text)
                self.tell()
                self.assertEqual(self.posted, [])
        self.save(mode="inherit")
        self.tell()
        self.assertEqual(len(self.posted), 1)

    def test_a_waiting_message_never_goes_somewhere_else(self):
        self.save(None)
        waiting = []
        for change in (lambda: os.rename(self.path, self.path + "2"), lambda: self.save(url=URL), lambda: self.save(mode="inherit")):
            self.save(url=OTHER)
            with mock.patch.object(main.discord_sender, "add", lambda *item: waiting.append(item)):
                self.tell()
            change()
            main._send_discord(*waiting.pop())
            if not os.path.isdir(self.path):
                os.rename(self.path + "2", self.path)
        self.assertEqual(self.posted, [])

    def test_a_removed_webhook_does_not_come_back(self):
        self.save(None)
        checked, go_on = threading.Event(), threading.Event()
        real = notifications.validate

        def slow(*args):
            result = real(*args)
            checked.set()
            go_on.wait(5)
            return result
        with mock.patch.object(notifications, "validate", slow):
            saving = threading.Thread(target=lambda: self.save(None, url="", name="Bot"))
            saving.start()
            checked.wait(5)
            removing = threading.Thread(target=main.remove_shared_discord)
            removing.start()
            removing.join(0.1)
            go_on.set()
            saving.join()
            removing.join()
        self.assertIsNone(main.get_shared_discord()["webhook"])

    def test_a_restart_says_so(self):
        self.save()
        with server_operations.restarting(self.path):
            self.tell()
        self.assertEqual(self.posted[0][1], f"{self.name} is restarting")

    def test_the_url_stays_secret(self):
        shown = self.save()
        file = os.path.join(self.path, "discord.json")
        self.assertNotIn("abcDEF", json.dumps([shown, main.get_discord("one")]))
        self.assertEqual(stat.S_IMODE(os.stat(file).st_mode), 0o600)
        # Saving other settings keeps it
        self.save(url="", name="Bot")
        self.assertEqual(notifications.load(file)["url"], URL)
        self.write("data/plugins/Example/discord.json", "{}")
        main.duplicate_instance("one", main.DuplicateInstanceRequest(name="Two"))
        found = [folder for folder, _, files in os.walk(self.servers) if "discord.json" in files]
        # The original's, and the plugin's in both
        self.assertEqual((len(found), len([f for f in found if not f.endswith("Example")])), (3, 1))
        os.link(file, os.path.join(self.path, "data", "other.json"))
        export = asyncio.run(main.prepare_export(mock.Mock(is_disconnected=mock.AsyncMock(return_value=False)), self.path, exports.Parts()))
        with zipfile.ZipFile(io.BytesIO(export.read())) as archive:
            # Only the plugin's own
            self.assertEqual([name for name in archive.namelist() if name.endswith(("discord.json", "other.json"))], ["data/plugins/Example/discord.json"])

    def test_requests(self):
        for call in (lambda: self.save(url=""), lambda: self.save(None, url="x"), lambda: self.save(mode="x"), lambda: main.test_discord("one", main.DiscordRequest())):
            with self.assertRaises(HTTPException) as caught:
                call()
            self.assertEqual(caught.exception.status_code, 400)
        self.assertFalse(main.get_discord("one")["shared"])
        self.save(None)
        self.assertTrue(main.get_discord("one")["shared"])
        main.test_shared_discord(main.DiscordRequest())
        main.test_discord("one", main.DiscordRequest(url=OTHER))
        self.assertEqual([url for url, _ in self.posted], [URL, OTHER])
        self.assertIsNone(main.remove_shared_discord()["webhook"])
        main.remove_shared_discord()

    def test_a_failed_message_is_remembered_until_the_next(self):
        self.save(None)
        with mock.patch.object(notifications, "post", side_effect=notifications.SendError("Gone.")):
            self.tell()
            with self.assertRaises(HTTPException):
                main.test_shared_discord(main.DiscordRequest())
        self.assertEqual(main.get_shared_discord()["last"]["error"], "Gone.")
        self.tell()
        self.assertIsNone(main.get_shared_discord()["last"]["error"])


class WatchdogTests(unittest.TestCase):
    def setUp(self):
        self.told = []
        self.policy = "always"
        self.watchdog = crashes.CrashWatchdog(
            resolve_instance=lambda project: "/servers/one", save_meta=lambda *_: None, get_policy=lambda _: self.policy, halt=lambda *_: None,
            got_ready=lambda *_: True, notify=lambda path, event, details: self.told.append((event, details)))

    def send(self, action, at, **attributes):
        self.watchdog.handle_event({"Type": "container", "Action": action, "timeNano": int(at * 1e9),
                                    "Actor": {"ID": "c1", "Attributes": {"com.docker.compose.project": "one", **attributes}}}, now=at)

    def test_a_run_from_start_to_stop(self):
        self.send("start", 100)
        self.send("health_status: healthy", 130)
        self.send("health_status: unhealthy", 140)
        self.send("health_status: healthy", 150)
        self.send("kill", 200)
        self.send("die", 201, exitCode="143")
        self.assertEqual([event for event, _ in self.told], ["starting", "online", "offline"])
        self.assertEqual((self.told[-1][1]["began"], self.told[-1][1]["at"]), (100, 201))

    def test_a_server_that_was_running_before_isopod_is_not_news(self):
        self.send("health_status: healthy", 130)
        self.assertEqual(self.told, [])

    def test_crashes_until_isopod_stops_it(self):
        for n in range(crashes.CRASH_LOOP_LIMIT):
            self.send("start", 100 + n * 10)
            self.send("die", 105 + n * 10, exitCode="1")
        crashed = [details for event, details in self.told if event == "crashed"]
        self.assertEqual([(d["restarts"], d["halted"]) for d in crashed], [(True, False)] * (crashes.CRASH_LOOP_LIMIT - 1) + [(False, True)])
        self.policy = "never"
        self.send("die", 900, exitCode="1")
        self.assertFalse(self.told[-1][1]["restarts"])

    def test_another_project_with_the_same_name_is_not_the_server(self):
        self.send("start", 100, **{"com.docker.compose.project.working_dir": "/home/me/one"})
        self.assertEqual(self.told, [])
        self.send("start", 100, **{"com.docker.compose.project.working_dir": "/servers/one"})
        self.assertEqual(len(self.told), 1)

    def test_a_message_that_fails_does_not_stop_the_watchdog(self):
        self.watchdog.notify = mock.Mock(side_effect=RuntimeError("no"))
        self.assertIsNone(self.send("start", 100))


class LogTests(unittest.TestCase):
    def follow(self, output):
        """Run the real loop over what a fake docker prints."""
        with mock.patch.object(main, "notify_discord") as told, mock.patch.object(main.subprocess, "Popen") as popen:
            process = popen.return_value.__enter__.return_value
            process.stdout = io.BytesIO(output)
            main._wait_until_ready("/servers/one", {"container": "c1", "began": 100.0, "at": 100.0})
        return [call.args[1] for call in told.call_args_list]

    def test_ready_is_read_from_the_log(self):
        self.assertEqual(self.follow(b'loading\n[Server thread/INFO]: Done (3.1s)! For help, type "help"\nmore\n'), ["online"])
        self.assertEqual(self.follow(b"[INFO] Server started.\n"), ["online"])
        self.assertEqual(self.follow(b"loading\nfailed\n"), [])

    def test_log_lines_hide_addresses(self):
        done = mock.Mock(returncode=0, stdout=b"\x1b[31mAlex[/93.184.216.34:5000] logged in\n\nrcon.password=hunter22\nhttps://discord.com/api/v10/webhooks/123456/secrettoken\n"
                         b"2026-12-24T16:22:23Z\tWARN\tmc-server-runner\tMinecraft server failed.\n")
        with mock.patch.object(main.subprocess, "run", return_value=done), mock.patch.object(main, "_server_secrets", return_value=[]):
            lines = main._last_log_lines("/servers/one", "c1", time.time())
        self.assertEqual(len(lines), 3)
        self.assertNotRegex(" ".join(lines), "93.184|hunter22|secrettoken|\x1b")


if __name__ == "__main__":
    unittest.main()
