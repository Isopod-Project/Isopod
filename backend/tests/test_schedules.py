"""Schedules start, stop and restart servers and send them commands at set times (#63)."""
import asyncio
import io
import os
import shutil
import tempfile
import unittest
from datetime import datetime
from unittest import mock
from zoneinfo import ZoneInfo

from fastapi import HTTPException, UploadFile

from backend import exports, main, schedules, server_operations
from backend.tests.test_exports import ExportCase

NEW_YORK = "America/New_York"


def at(text, zone="UTC", fold=0):
    return datetime.fromisoformat(text).replace(tzinfo=ZoneInfo(zone), fold=fold).timestamp()


def local(moment, zone="UTC"):
    return datetime.fromtimestamp(moment, ZoneInfo(zone)).strftime("%Y-%m-%d %H:%M")


class CronTests(unittest.TestCase):
    def runs(self, cron, after, count=1, zone="UTC"):
        found = schedules.next_runs({"cron": cron, "timezone": zone}, at(after, zone), count)
        return [local(moment, zone) for moment in found]

    def test_next_times(self):
        # 2026-12-24 is a Thursday
        for cron, expected in {
            "0 4 * * *": "2026-12-25 04:00",
            "30 12 * * *": "2026-12-25 12:30",
            "*/15 * * * *": "2026-12-24 12:45",
            "5/20 * * * *": "2026-12-24 12:45",
            "0 18-20 * * *": "2026-12-24 18:00",
            "0 4 * * sun": "2026-12-27 04:00",
            "0 4 * * 7": "2026-12-27 04:00",
            "0 4 * * 5-7": "2026-12-25 04:00",
            "0 0 1 JAN *": "2027-01-01 00:00",
            "0 0 29 2 *": "2028-02-29 00:00",
            "0 0 1,28 * *": "2026-12-28 00:00",
            # Either kind of day will do when both are given
            "0 0 31 * fri": "2026-12-25 00:00",
            "@weekly": "2026-12-27 00:00",
            "  @Hourly ": "2026-12-24 13:00",
        }.items():
            with self.subTest(cron):
                self.assertEqual(self.runs(cron, "2026-12-24 12:30"), [expected])

    def test_a_time_that_is_now_is_not_next(self):
        self.assertEqual(self.runs("30 12 * * *", "2026-12-24 12:30", 2), ["2026-12-25 12:30", "2026-12-26 12:30"])

    def test_the_time_zone_counts(self):
        self.assertEqual(schedules.next_runs({"cron": "0 4 * * *", "timezone": NEW_YORK}, at("2026-12-24 12:00"), 1), [at("2026-12-25 09:00")])

    def test_when_the_clocks_go_forward(self):
        # 2:30 doesn't exist on March 14, 2027. It still runs that night, once.
        self.assertEqual(self.runs("30 2 * * *", "2027-03-13 12:00", 2, NEW_YORK), ["2027-03-14 03:30", "2027-03-15 02:30"])
        self.assertEqual(self.runs("*/30 * * * *", "2027-03-14 01:00", 3, NEW_YORK), ["2027-03-14 01:30", "2027-03-14 03:00", "2027-03-14 03:30"])

    def test_when_the_clocks_go_back(self):
        # 1:30 comes twice on November 7, 2027. It runs once, but every half hour goes on through both.
        self.assertEqual(self.runs("30 1 * * *", "2027-11-06 12:00", 2, NEW_YORK), ["2027-11-07 01:30", "2027-11-08 01:30"])
        found = schedules.next_runs({"cron": "*/30 * * * *", "timezone": NEW_YORK}, at("2027-11-07 00:30", NEW_YORK), 5)
        self.assertEqual({b - a for a, b in zip(found, found[1:])}, {1800})

    def test_mistakes_are_explained(self):
        for cron in ("* * * *", "* * * * * *", "60 * * * *", "* 24 * * *", "* * 0 * *", "* * * 13 *", "* * * * 8", "*/0 * * * *",
                     "5-1 * * * *", "a * * * *", "* * * * foo", "1,,2 * * * *", "@reboot", "-1 * * * *", "٣ * * * *", "* " * 200, "0 0 31 2 *"):
            with self.subTest(cron), self.assertRaises(ValueError):
                schedules.validate_times({"cron": cron, "timezone": "UTC"})

    def test_time_zones(self):
        # Browsers still use older names, which the image's own list doesn't have
        for zone in ("UTC", NEW_YORK, "Asia/Calcutta", "Europe/Kiev", "US/Eastern"):
            schedules.validate_times({"cron": "@daily", "timezone": zone})
        for zone in ("Mars/Olympus", "../../etc/passwd", "/etc/localtime", "America"):
            with self.subTest(zone), self.assertRaises(ValueError):
                schedules.validate_times({"cron": "@daily", "timezone": zone})


class ValidateTests(unittest.TestCase):
    def test_what_is_refused(self):
        good = {"action": "command", "command": "say hi", "every": 5, "unit": "minutes"}
        self.assertEqual(schedules.validate(good)["command"], "say hi")
        for change in ({"action": "delete"}, {"command": " "}, {"command": "say a\nstop"}, {"command": "x" * 1001}, {"name": "x" * 61},
                       {"every": 0}, {"every": None}, {"unit": "weeks"}, {"every": True}, {"every": 367, "unit": "days"}):
            with self.subTest(change), self.assertRaises(ValueError):
                schedules.validate({**good, **change})

    def test_only_new_times_or_turning_it_on_move_the_next_run(self):
        hourly = {"action": "restart", "every": 1, "unit": "hours"}
        with mock.patch.object(schedules.time, "time", return_value=600.0):
            first = schedules.validate(hourly)
        self.assertEqual(first["next_at"], 600 + 3600)
        with mock.patch.object(schedules.time, "time", return_value=1801.0):
            renamed = schedules.validate({**hourly, "name": "Nightly"}, first)
            slower = schedules.validate({**hourly, "every": 2}, first)
            off = schedules.validate({**hourly, "enabled": False}, first)
            on = schedules.validate(hourly, off)
        self.assertEqual((renamed["next_at"], renamed["id"]), (4200, first["id"]))
        self.assertEqual(slower["next_at"], 1860 + 7200)
        self.assertIsNone(off["next_at"])
        self.assertEqual(on["next_at"], 1860 + 3600)

    def test_loading_drops_what_cannot_be_used(self):
        good = schedules.validate({"action": "stop", "every": 1, "unit": "days"})
        bad = [None, 5, {}, {**good, "id": "../x"}, {**good, "action": "rm"}, {**good, "every": "1"}, {**good, "cron": "x"},
               {**good, "every": 10 ** 400}]
        self.assertEqual(schedules.load({"schedules": [*bad, good]}), [good])
        self.assertEqual([schedules.load(saved) for saved in (None, {}, {"schedules": 5})], [[], [], []])
        odd = schedules.load({"schedules": [{**good, "last": {"result": "x"}, "next_at": float("nan")}]})[0]
        self.assertIsNone(odd["last"])
        self.assertGreater(odd["next_at"], 0)


class ScheduleCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.servers = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.object(main, "SERVERS_DIR", self.servers))
        self.now = at("2026-12-24 12:00")
        self.enterContext(mock.patch.object(schedules.time, "time", lambda: self.now))
        self.enterContext(mock.patch.object(main, "SCHEDULE_RETRY", 0.01))
        self.up = {"one"}
        self.asleep = set()
        self.did = []
        self.enterContext(mock.patch.object(main, "is_instance_up", lambda path: os.path.basename(path) in self.up))
        self.enterContext(mock.patch.object(main, "is_instance_idle", lambda path: os.path.basename(path) in self.asleep))
        self.answer = {"output": "", "success": True}

        def stop(instance_id, expected_stops=None, polite=False):
            self.did.append(("stop", instance_id))
            self.up.discard(instance_id)

        async def start(instance_id, expected_stops=None, polite=False):
            self.did.append(("start", instance_id))
            self.up.add(instance_id)
            return {"message": "Started"}

        async def restart(instance_id, polite=False):
            self.did.append(("restart", instance_id))
            return {"message": "Started"}

        def command(instance_id, req):
            self.did.append((req.command, instance_id))
            return self.answer
        for name, fake in (("stop_server", stop), ("start_server", start), ("restart_server", restart), ("execute_command", command)):
            self.enterContext(mock.patch.object(main, name, fake))
        self.scheduler = schedules.Scheduler(main._scheduled_servers, main.read_schedules, main.change_schedules, main.run_schedule)
        self.path = self.add_server("one")

    def add_server(self, name):
        path = os.path.join(self.servers, name)
        os.makedirs(path)
        with open(os.path.join(path, "docker-compose.yml"), "w") as f:
            f.write("services: {}")
        main.save_instance_meta(path, {"name": name.title()})
        return path

    def add(self, server="one", **values):
        req = main.ScheduleRequest(**{"action": "restart", "every": 1, "unit": "hours", **values})
        return main.add_schedule(server, req) if server else main.add_shared_schedule(req)

    async def after(self, minutes):
        self.now += minutes * 60
        await self.scheduler.run_due()
        await self.scheduler.finished()

    def last(self, shared=False):
        saved = main.get_schedules("one")["all" if shared else "server"][0]["last"]
        return saved and (saved["result"], saved["text"])


class RunTests(ScheduleCase):
    async def test_it_runs_when_due_and_again_after_the_interval(self):
        self.add()
        await self.after(59)
        self.assertEqual((self.did, self.last()), ([], None))
        await self.after(1)
        self.assertEqual((self.did, self.last()), ([("restart", "one")], ("done", "")))
        await self.after(0)
        await self.after(59)
        self.assertEqual(len(self.did), 1)
        await self.after(1)
        self.assertEqual(len(self.did), 2)

    async def test_one_that_is_off_or_deleted_does_not_run(self):
        off, gone = self.add(enabled=False), self.add()
        self.assertIsNone(off["next_at"])
        main.delete_schedule("one", gone["id"])
        await self.after(600)
        self.assertEqual(self.did, [])

    async def test_a_missed_time_is_skipped_and_the_next_one_kept(self):
        self.add(every=None, unit=None, cron="0 13 * * *", timezone="UTC")
        self.add(every=1, unit="hours", action="stop")
        await self.after(66)
        self.assertEqual(self.did, [])
        saved = main.get_schedules("one")["server"]
        self.assertEqual({s["last"]["text"] for s in saved}, {"Isopod wasn't running at that time."})
        self.assertEqual([local(s["next_at"]) for s in saved], ["2026-12-25 13:00", "2026-12-24 14:00"])

    async def test_a_little_late_still_runs(self):
        self.add()
        await self.after(64)
        self.assertEqual(self.did, [("restart", "one")])
        self.assertEqual(local(main.get_schedules("one")["server"][0]["next_at"]), "2026-12-24 14:00")

    async def test_it_does_not_run_if_its_next_time_cannot_be_saved(self):
        self.add()
        with mock.patch.object(main.state_files, "write", side_effect=OSError("disk full")):
            await self.after(60)
        self.assertEqual(self.did, [])

    async def test_a_clock_that_was_ahead_does_not_silence_it(self):
        self.now += 400 * 86400
        self.add()
        self.now -= 400 * 86400
        await self.after(0)
        self.assertEqual(local(main.get_schedules("one")["server"][0]["next_at"]), "2026-12-24 13:00")

    async def test_what_there_is_nothing_to_do_for(self):
        for action, up, text in (("restart", False, "It wasn't running."), ("stop", False, "It wasn't running."),
                                 ("command", False, "It wasn't running."), ("start", True, "It was already running.")):
            with self.subTest(action):
                self.up = {"one"} if up else set()
                added = self.add(action=action, command="say hi")
                await self.after(60)
                self.assertEqual((self.did, self.last()), ([], ("skipped", text)))
                main.delete_schedule("one", added["id"])

    async def test_a_sleeping_server_is_not_sent_commands(self):
        self.asleep = {"one"}
        self.add(action="command", command="save-all")
        await self.after(60)
        self.assertEqual((self.did, self.last()[0]), ([], "skipped"))

    async def test_the_answer_to_a_command_is_kept(self):
        self.add(action="command", command="list")
        self.answer = {"output": "\x1b[0m§aThere are 0\nplayers", "success": True}
        await self.after(60)
        self.assertEqual(self.last(), ("done", "The server answered: There are 0 players"))
        self.answer = {"output": "connection refused", "success": False}
        await self.after(60)
        self.assertEqual(self.last(), ("failed", "The server didn't take the command. connection refused"))
        self.answer = {"output": "2026/12/24 15:45:01 Failed to connect to RCON serverdial tcp [::1]:25575", "success": False}
        await self.after(60)
        self.assertEqual(self.last(), ("failed", "The server didn't answer. It may still have been starting."))

    async def test_a_warning_comes_before_the_restart(self):
        self.add()
        self.add(action="command", command="say bye")
        await self.after(60)
        self.assertEqual([what for what, _ in self.did], ["say bye", "restart"])

    async def test_a_warning_on_all_servers_comes_before_the_restart_of_one_and_the_other_way_around(self):
        for warned, restarted in ((None, "one"), ("one", None)):
            with self.subTest(warned):
                self.did.clear()
                added = [self.add(restarted), self.add(warned, action="command", command="say bye")]
                await self.after(60)
                self.assertEqual([what for what, _ in self.did], ["say bye", "restart"])
                for server, schedule in zip((restarted, warned), added):
                    main._delete_schedule(self.path if server else None, schedule["id"])

    async def test_it_waits_for_an_export_instead_of_calling_it_off(self):
        self.add()
        with server_operations.copying(self.path, cancelled := main.threading.Event()):
            self.now += 3600
            await self.scheduler.run_due()
            await asyncio.sleep(0.1)
            self.assertEqual(self.did, [])
        await self.scheduler.finished()
        self.assertEqual((self.did, cancelled.is_set()), ([("restart", "one")], False))

    async def test_it_gives_up_on_a_server_that_stays_busy(self):
        self.add()
        with mock.patch.object(main, "SCHEDULE_PATIENCE", 0), server_operations.operation(self.path, "restore"):
            await self.after(60)
        self.assertEqual((self.did, self.last()[0]), ([], "failed"))

    async def test_it_waits_for_a_backup(self):
        self.add(action="command", command="save-on")
        lock, made, go_on = main.backups.archive_lock(self.path), main.threading.Event(), main.threading.Event()

        def back_up():
            with lock:
                made.set()
                go_on.wait(5)
        backup = main.threading.Thread(target=back_up)
        backup.start()
        made.wait(5)
        self.now += 3600
        await self.scheduler.run_due()
        await asyncio.sleep(0.1)
        self.assertEqual(self.did, [])
        with self.assertRaises(HTTPException):
            main._scheduled_command("one", self.path, "save-on")
        go_on.set()
        await self.scheduler.finished()
        backup.join()
        self.assertEqual(self.did, [("save-on", "one")])

    async def test_one_turned_off_or_changed_while_it_waits_does_not_run(self):
        for change in ({"enabled": False}, {"action": "start"}):
            with self.subTest(change):
                added = self.add()
                with server_operations.operation(self.path, "restore"):
                    self.now += 3600
                    await self.scheduler.run_due()
                    await asyncio.sleep(0.03)
                    main.update_schedule("one", added["id"], main.ScheduleRequest(**{"action": "restart", "every": 1, "unit": "hours", **change}))
                await self.scheduler.finished()
                self.assertEqual((self.did, self.last()[0]), ([], "skipped"))
                main.delete_schedule("one", added["id"])

    async def test_a_new_server_in_the_same_folder_is_left_alone(self):
        self.add(action="start")
        self.up = set()
        with server_operations.operation(self.path, "delete"):
            self.now += 3600
            await self.scheduler.run_due()
            await asyncio.sleep(0.03)
            shutil.rmtree(self.path)
            self.add_server("one")
        await self.scheduler.finished()
        self.assertEqual(self.did, [])

    async def test_servers_that_wait_too_long_in_line_are_skipped(self):
        for name in ("two", "three"):
            self.add_server(name)
        self.up = {"one", "two", "three"}
        self.add(None)

        async def restart(instance_id, polite=False):
            self.did.append(instance_id)
            self.now += 31 * 60
            return {}
        with mock.patch.object(main, "restart_server", restart):
            await self.after(60)
        self.assertEqual(self.did, ["one", "three"])
        self.assertIn("Two: Its turn came too late", self.last(shared=True)[1])

    async def test_an_odd_server_does_not_hold_up_the_others(self):
        two = self.add_server("two")
        main.save_instance_meta(two, {"group": None, "name": 5})
        self.add()
        await self.after(60)
        self.assertEqual(self.did, [("restart", "one")])
        self.assertEqual({i.group for i in main.list_instances()}, {"No group"})

    async def test_a_slow_one_does_not_pile_up(self):
        self.add(every=1, unit="minutes", action="command", command="list")
        with server_operations.operation(self.path, "restore"):
            for _ in range(3):
                self.now += 60
                await self.scheduler.run_due()
        await self.scheduler.finished()
        self.assertEqual(len(self.did), 1)
        await self.after(1)
        self.assertEqual(len(self.did), 2)

    async def test_failures_say_why(self):
        self.add()
        for error, expected in ((HTTPException(400, "Docker Compose failed: no"), ("failed", "Docker Compose failed: no")),
                                (HTTPException(409, "x", {server_operations.INTERRUPTED_HEADER: "start"}), ("skipped", "Someone called it off.")),
                                (main.DockerStatusError("No Docker"), ("failed", "No Docker")),
                                (RuntimeError("odd"), ("failed", "Something went wrong. Isopod's log says more."))):
            with self.subTest(repr(error)), mock.patch.object(main, "restart_server", side_effect=error):
                await self.after(60)
                self.assertEqual(self.last(), expected)

    async def test_one_deleted_while_it_runs_stays_deleted(self):
        added = self.add()

        async def restart(_, polite=False):
            main.delete_schedule("one", added["id"])
            return {}
        with mock.patch.object(main, "restart_server", restart):
            await self.after(60)
        self.assertEqual(main.get_schedules("one")["server"], [])

    async def test_all_servers(self):
        self.add_server("two")
        self.up = {"one", "two"}
        self.add(None)
        await self.after(60)
        self.assertEqual(self.did, [("restart", "one"), ("restart", "two")])
        self.assertEqual(self.last(shared=True), ("done", "Done on 2 of 2 servers."))
        self.up = {"two"}
        await self.after(60)
        self.assertEqual(self.last(shared=True), ("done", "Done on 1 of 2 servers. One: It wasn't running."))
        self.up = set()
        await self.after(60)
        self.assertEqual(self.last(shared=True)[0], "skipped")
        self.up = {"one", "two"}
        with mock.patch.object(main, "restart_server", side_effect=[{}, HTTPException(400, "No port")]):
            await self.after(60)
        self.assertEqual(self.last(shared=True), ("failed", "Done on 1 of 2 servers. Two: No port"))

    async def test_a_damaged_server_does_not_hold_up_the_others(self):
        two = self.add_server("two")
        self.up.add("two")
        with open(os.path.join(two, "isopod-meta.json"), "w") as f:
            f.write("{")
        self.add()
        await self.after(60)
        self.assertEqual(self.did, [("restart", "one")])


class PoliteTests(ScheduleCase):
    """An export or a start that begins after the check whether the server is busy isn't called off either."""
    def setUp(self):
        self.real = main.stop_server, main.restart_server, main.start_server
        super().setUp()

    async def test_stop_restart_and_start_are_refused_without_a_trace(self):
        stop, restart, start = self.real
        stops = server_operations.stop_requests(self.path)
        with server_operations.copying(self.path, cancelled := main.threading.Event()):
            for call in (lambda: asyncio.to_thread(stop, "one", polite=True), lambda: restart("one", polite=True), lambda: start("one", polite=True)):
                with self.assertRaises(HTTPException) as caught:
                    await call()
                self.assertEqual(caught.exception.status_code, 409)
        self.assertFalse(cancelled.is_set())
        with server_operations.restarting(self.path), self.assertRaises(HTTPException):
            stop("one", polite=True)
        with server_operations.operation(self.path, "start") as starting, self.assertRaises(HTTPException):
            stop("one", polite=True)
        self.assertFalse(starting.cancelled)
        # A refused stop doesn't count, or it would call off a restart that's going on
        self.assertEqual(server_operations.stop_requests(self.path), stops)

    async def test_an_export_right_after_the_stop_does_not_leave_the_server_off(self):
        started = []

        def stop(*_, **__):
            self.export = server_operations.copying(self.path, main.threading.Event())
            self.export.__enter__()

        async def start(instance_id, polite, **_):
            with server_operations.operation(self.path, "start", expected_stops=0, polite=polite):
                started.append(instance_id)
            return {}
        with mock.patch.object(main, "stop_server", stop), mock.patch.object(main, "start_server", start):
            restart = asyncio.create_task(self.real[1]("one", polite=True))
            await asyncio.sleep(0.1)
            self.assertEqual(started, [])
            self.export.__exit__(None, None, None)
            await restart
        self.assertEqual(started, ["one"])


class RequestTests(ScheduleCase):
    def test_add_change_and_delete(self):
        added = self.add(name=" Nightly ")
        self.assertEqual(added["name"], "Nightly")
        shared = self.add(None, action="command", command="save-all")
        self.assertEqual(main.get_schedules("one"), {"server": [added], "all": [shared]})
        changed = main.update_schedule("one", added["id"], main.ScheduleRequest(action="stop", every=2, unit="days"))
        self.assertEqual((changed["id"], changed["action"]), (added["id"], "stop"))
        self.assertEqual(main.get_schedules("one")["server"], [changed])
        self.assertEqual(main.get_instance_meta(self.path)["name"], "One")
        main.delete_shared_schedule(shared["id"])
        main.delete_schedule("one", added["id"])
        self.assertEqual(main.get_schedules("one"), {"server": [], "all": []})

    def test_what_is_refused(self):
        for status, call in ((400, lambda: self.add(action="nope")),
                             (404, lambda: self.add("nowhere")),
                             (404, lambda: main.update_schedule("one", "0" * 32, main.ScheduleRequest(action="stop", every=1, unit="days"))),
                             (400, lambda: main.preview_schedule(main.ScheduleTimes(cron="nope")))):
            with self.subTest(status), self.assertRaises(HTTPException) as caught:
                call()
            self.assertEqual(caught.exception.status_code, status)
        with mock.patch.object(schedules, "MAX_SCHEDULES", 1):
            self.add()
            with self.assertRaises(HTTPException):
                self.add()

    def test_preview(self):
        times = main.preview_schedule(main.ScheduleTimes(cron="0 4 * * *", timezone="UTC"))["next"]
        self.assertEqual([local(t) for t in times], ["2026-12-25 04:00", "2026-12-26 04:00", "2026-12-27 04:00"])


class CopyTests(ExportCase):
    """A copied or imported server doesn't start by itself."""
    def setUp(self):
        super().setUp()
        main.add_schedule("one", main.ScheduleRequest(action="start", every=1, unit="hours"))

    def check(self, instance_id):
        found = main.get_schedules(instance_id)["server"]
        self.assertEqual([(s["action"], s["enabled"], s["next_at"]) for s in found], [("start", False, None)])
        self.assertTrue(main.get_schedules("one")["server"][0]["enabled"])

    def test_a_duplicate_has_them_turned_off(self):
        self.check(main.duplicate_instance("one", main.DuplicateInstanceRequest(name="Two"))["id"])

    def test_an_import_has_them_turned_off(self):
        file = asyncio.run(main.prepare_export(mock.Mock(is_disconnected=mock.AsyncMock(return_value=False)), self.path, exports.Parts()))
        self.check(asyncio.run(main.import_instance(UploadFile(io.BytesIO(file.read()), filename="one.zip"), name="Three", port=None, difficulty=None, gamemode=None,
            seed=None, level_type=None, generate_structures=None, memory=None, group=None, eula_accepted="true"))["id"])


if __name__ == "__main__":
    unittest.main()
