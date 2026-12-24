"""Free disk space: what the dashboard shows, and work that stops before it fills the disk (#325).

Run from the repo root: python -m unittest discover backend/tests
"""
import asyncio
import errno
import io
import os
import tempfile
import threading
import unittest
import zipfile
from collections import namedtuple
from unittest import mock

import httpx
import yaml

from backend import backups, content_limits, disk_space, main, safe_files

Usage = namedtuple("Usage", "total used free")
GB = 1024 ** 3
MB = 1024 ** 2


def write(path, size):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(os.urandom(size))


class DiskCase(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.object(main, "SERVERS_DIR", self.folder))
        self.enterContext(mock.patch.object(main, "get_settings", return_value={}))
        self.enterContext(mock.patch.object(main, "is_instance_idle", return_value=True))
        self.enterContext(mock.patch.object(main, "is_instance_running", return_value=False))
        self.free = 100 * GB
        self.total = 200 * GB
        self.enterContext(mock.patch.object(disk_space.shutil, "disk_usage",
                                            side_effect=lambda path: Usage(self.total, 0, self.free)))
        disk_space._sizes.clear()
        self.addCleanup(disk_space._sizes.clear)
        self.path = os.path.join(self.folder, "one")
        write(os.path.join(self.path, "data", "world", "level.dat"), 1000)
        write(os.path.join(self.path, "data", "world", "region", "r.0.0.mca"), 3 * MB)
        write(os.path.join(self.path, "data", "mods", "a.jar"), 500)
        with open(os.path.join(self.path, "docker-compose.yml"), "w") as f:
            yaml.safe_dump({"services": {"mc": {"image": "itzg/minecraft-server", "ports": ["25565:25565"],
                                                "environment": ["TYPE=PAPER"], "volumes": ["./data:/data"]}}}, f)

    def archives(self):
        folder = backups.backups_dir(self.path)
        return os.listdir(folder) if os.path.isdir(folder) else []


class OverviewTests(DiskCase):
    def test_low_needs_little_space_and_a_small_share(self):
        for total, free, low in ((2000, 6, False), (2000, 4, True), (20, 4, False), (20, 1.9, True), (500, 100, False)):
            with self.subTest(total=total, free=free):
                self.total, self.free = total * GB, free * GB
                disk = disk_space.overview(self.folder, None)["disks"][0]
                self.assertEqual((disk["low"], bool(disk["message"])), (low, low))

    def test_a_backup_folder_on_the_same_disk_isnt_listed_twice(self):
        for root in (None, self.folder, os.path.join(self.folder, "not-connected")):
            with self.subTest(root=root):
                self.assertEqual([d["name"] for d in disk_space.overview(self.folder, root)["disks"]], ["servers"])

    def test_a_separate_backup_disk_is_listed(self):
        with tempfile.TemporaryDirectory() as other:
            real = os.stat
            with mock.patch.object(disk_space.os, "stat", side_effect=lambda p, *a, **k: mock.Mock(st_dev=2) if p == other else real(p, *a, **k)), \
                    mock.patch.object(disk_space.os.path, "isdir", return_value=True):
                disks = disk_space.overview(self.folder, other)["disks"]
        self.assertEqual([d["name"] for d in disks], ["servers", "backups"])

    def test_the_endpoint_answers_without_docker(self):
        with mock.patch.object(main, "get_docker_client", return_value=None):
            data = asyncio.run(main.get_disk_space())
        self.assertEqual(data["disks"][0]["free"], 100 * GB)
        self.assertEqual(data["max_upload"], (100 * GB - disk_space.RESERVE_BYTES) // 2)


class ServerSizeTests(DiskCase):
    def test_a_servers_files_and_backups_are_counted_apart(self):
        backups.create_backup(self.path)
        size = os.path.getsize(os.path.join(backups.backups_dir(self.path), self.archives()[0]))
        use = asyncio.run(main.get_instance_disk_use("one"))
        self.assertEqual(use["backups"], size)
        self.assertEqual(use["server"], 1000 + 3 * MB + 500 + os.path.getsize(os.path.join(self.path, "docker-compose.yml")))

    def test_the_folder_is_measured_once_in_a_while(self):
        with mock.patch.object(safe_files, "tree_size", return_value=5) as measure:
            for _ in range(3):
                self.assertEqual(asyncio.run(main.get_instance_disk_use("one"))["server"], 5)
            self.assertEqual(measure.call_count, 1)
            with mock.patch.object(disk_space, "SIZE_SECONDS", -1):
                asyncio.run(main.get_instance_disk_use("one"))
            self.assertEqual(measure.call_count, 2)

    def test_a_disk_that_hangs_times_out_without_using_up_the_status_threads(self):
        released = threading.Event()
        self.addCleanup(released.set)

        async def ask():
            started = [main.get_instance_disk_use("one") for _ in range(10)]
            answers = await asyncio.gather(*started, return_exceptions=True)
            released.set()
            return answers
        with mock.patch.object(main, "STATUS_TIMEOUT", 0.2), \
                mock.patch.object(safe_files, "tree_size", side_effect=lambda *a: released.wait(10) and 5) as measure, \
                mock.patch.object(main._status_threads, "submit", side_effect=AssertionError("wrong threads")):
            answers = asyncio.run(ask())
        self.assertEqual([a.status_code for a in answers], [504] * 10)
        self.assertEqual(measure.call_count, 1)

    def test_links_count_for_nothing(self):
        before = safe_files.tree_size(self.path, self.path)
        os.symlink("/etc", os.path.join(self.path, "data", "etc"))
        os.symlink("/etc/passwd", os.path.join(self.path, "data", "passwd"))
        self.assertEqual(safe_files.tree_size(self.path, self.path), before)


class NoRoomTests(DiskCase):
    def test_a_backup_that_cant_fit_doesnt_start(self):
        self.free = disk_space.RESERVE_BYTES + 1 * MB
        with self.assertRaises(disk_space.NotEnoughSpace) as refused:
            asyncio.run(main.create_backup("one"))
        self.assertIn("isn't enough disk space for the backup", str(refused.exception))
        self.assertEqual(self.archives(), [])

    def test_a_backup_that_might_fit_is_tried(self):
        self.free = disk_space.RESERVE_BYTES + 2 * MB
        self.assertTrue(asyncio.run(main.create_backup("one")))

    def test_the_error_is_a_507_with_the_message(self):
        response = asyncio.run(main.not_enough_space(None, disk_space.NotEnoughSpace("No room.")))
        self.assertEqual((response.status_code, response.body), (507, b'{"detail":"No room."}'))
        self.assertIs(main.app.exception_handlers[disk_space.NotEnoughSpace], main.not_enough_space)

    def filling_up(self):
        """The disk is fine when the work starts and almost full right after."""
        sizes = iter([100 * GB])
        return mock.patch.multiple(disk_space, CHECK_SECONDS=0, _usage=lambda p: Usage(200 * GB, 0, next(sizes, 10 * MB)))

    def test_a_backup_stops_before_the_disk_is_full_and_leaves_nothing(self):
        for make in (lambda: backups.create_backup(self.path), lambda: backups.create_snapshot(self.path, "test")):
            with self.filling_up(), self.assertRaises(disk_space.NotEnoughSpace) as stopped:
                make()
            self.assertIn("almost full", str(stopped.exception))
            self.assertEqual(self.archives(), [])

    def test_a_failed_write_says_the_disk_is_full(self):
        with self.assertRaises(disk_space.NotEnoughSpace), disk_space.guard(self.folder, "the backup"):
            raise OSError(errno.ENOSPC, "No space left on device")
        with self.assertRaises(PermissionError), disk_space.guard(self.folder, "the backup"):
            raise PermissionError(errno.EACCES, "Permission denied")

    def test_a_scheduled_backup_records_why_it_failed(self):
        self.free = disk_space.RESERVE_BYTES + 1 * MB
        saved = {}
        meta = {"backups": {"enabled": True, "interval_hours": 1, "keep": 3}}
        with mock.patch.dict(backups._last_attempt, clear=True):
            backups._run_if_due(self.path, meta, lambda path, change: saved.update(change), lambda path: True)
        self.assertEqual(saved[backups.STATUS_KEY]["result"], "failed")
        self.assertIn("enough disk space", saved[backups.STATUS_KEY]["error"])

    def test_a_duplicate_that_cant_fit_leaves_nothing(self):
        self.free = disk_space.RESERVE_BYTES + 2 * MB
        with self.assertRaises(disk_space.NotEnoughSpace):
            main.duplicate_instance("one", main.DuplicateInstanceRequest(name="Two"))
        self.assertEqual(os.listdir(self.folder), ["one"])
        with self.filling_up(), self.assertRaises(disk_space.NotEnoughSpace):
            main.duplicate_instance("one", main.DuplicateInstanceRequest(name="Two"))
        self.assertEqual(os.listdir(self.folder), ["one"])

    def test_a_duplicates_size_leaves_out_the_backups(self):
        backups.create_backup(self.path)
        self.free = disk_space.RESERVE_BYTES + 4 * MB
        self.assertEqual(main.duplicate_instance("one", main.DuplicateInstanceRequest(name="Two"))["id"], "two")

    def test_an_import_is_checked_for_its_unpacked_size(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("world/level.dat", b"0" * (5 * MB))
        data.seek(0)
        self.free = disk_space.RESERVE_BYTES + 1 * MB
        upload = main.UploadFile(file=data, filename="world.zip")
        with self.assertRaises(main.HTTPException) as refused:
            asyncio.run(main.import_instance(file=upload, name="World", eula_accepted="true"))
        self.assertEqual(refused.exception.status_code, 507)
        self.assertIn("isn't enough disk space for this import", refused.exception.detail)
        self.assertEqual(os.listdir(self.folder), ["one"])

    def test_an_upload_that_doesnt_fit_in_the_temporary_folder_is_refused(self):
        self.free = disk_space.RESERVE_BYTES + 1 * MB
        for size in (2 * MB, None):
            with self.subTest(size=size), mock.patch.object(disk_space, "CHECK_SECONDS", 0):
                if size is None:  # Not known before, so it's stopped while it's written
                    self.free = disk_space.RESERVE_BYTES - 1
                upload = main.UploadFile(file=io.BytesIO(b"0" * 2 * MB), filename="world.zip", size=size)
                with mock.patch.object(disk_space, "require", side_effect=disk_space.require if size else lambda *a: None), \
                        self.assertRaises(main.HTTPException) as refused:
                    asyncio.run(main.import_instance(file=upload, name="World", eula_accepted="true"))
                self.assertEqual(refused.exception.status_code, 507)
                self.assertIn("this import archive", refused.exception.detail)
                self.assertEqual(os.listdir(self.folder), ["one"])

    def test_unpacking_many_small_files_stops_before_the_disk_is_full(self):
        archive = os.path.join(self.folder, "many.zip")
        with zipfile.ZipFile(archive, "w") as z:
            for i in range(300):
                z.writestr(f"{i}.txt", "x")
        # Each file takes a whole block, which the sizes in the archive don't show
        free = iter(range(disk_space.RESERVE_BYTES + 1 * MB, 0, -4096))
        budget = content_limits.ArchiveBudget(max_members=1000, max_member_bytes=MB, max_total_bytes=MB, label="Import archive")
        target = os.path.join(self.folder, "out")
        os.makedirs(target)
        with mock.patch.multiple(disk_space, CHECK_SECONDS=0, _usage=lambda p: Usage(200 * GB, 0, next(free))), \
                self.assertRaises(content_limits.ContentLimitError) as stopped:
            content_limits.extract_zip_archive(archive, target, budget)
        self.assertEqual(stopped.exception.status_code, 507)
        self.assertLess(len(os.listdir(target)), 300)

    def test_a_server_is_measured_before_its_saving_is_paused(self):
        paused, measured = [], []
        real_pause, real_size = backups.saving_paused, safe_files.tree_size

        def pause(*args, **kwargs):
            paused.append(1)
            return real_pause(*args, **kwargs)

        def size(*args, **kwargs):
            measured.append(len(paused))
            return real_size(*args, **kwargs)
        for make in (lambda: backups.create_backup(self.path), lambda: backups.create_snapshot(self.path, "test"),
                     lambda: main.duplicate_instance("one", main.DuplicateInstanceRequest(name="Two"))):
            paused.clear()
            measured.clear()
            with mock.patch.object(backups, "saving_paused", pause), mock.patch.object(safe_files, "tree_size", size):
                make()
            self.assertTrue(measured)
            self.assertEqual((set(measured), len(paused)), ({0}, 1))

    def test_measuring_can_be_stopped(self):
        with self.assertRaises(InterruptedError):
            safe_files.tree_size(self.path, self.path, check=mock.Mock(side_effect=InterruptedError))
        folders = os.path.join(self.folder, "folders")
        for i in range(5):
            os.makedirs(os.path.join(folders, str(i)))
        check = mock.Mock()
        safe_files.tree_size(folders, folders, check=check)
        self.assertEqual(check.call_count, 6)

    def test_a_disk_too_full_for_a_folder_or_an_empty_file_says_so(self):
        full = OSError(errno.ENOSPC, "No space left on device")
        with mock.patch.object(backups.os, "makedirs", side_effect=full), self.assertRaises(disk_space.NotEnoughSpace):
            backups.create_backup(self.path)
        upload = main.UploadFile(file=io.BytesIO(b"0"), filename="world.zip")
        with mock.patch.object(main.tempfile, "mkstemp", side_effect=full), self.assertRaises(main.HTTPException) as refused:
            asyncio.run(main.import_instance(file=upload, name="World", eula_accepted="true"))
        self.assertEqual(refused.exception.status_code, 507)

    def test_a_snapshots_other_files_count(self):
        write(os.path.join(self.path, "data", "server.properties"), 8 * MB)
        self.free = disk_space.RESERVE_BYTES + 3 * MB
        with self.assertRaises(disk_space.NotEnoughSpace):
            backups.create_snapshot(self.path, "test")

    def test_a_change_is_called_off_when_its_snapshot_doesnt_fit(self):
        self.free = disk_space.RESERVE_BYTES
        with self.assertRaises(main.HTTPException) as refused:
            main.take_pre_update_snapshot(self.path, "Before changing mods")
        self.assertEqual(refused.exception.status_code, 507)
        self.assertIn("nothing was changed: There isn't enough disk space", refused.exception.detail)
        self.assertNotIn("..", refused.exception.detail)


class UploadTests(DiskCase):
    """Real requests, because FastAPI saves the upload before import_instance runs."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(main.auth_store, "user_for", return_value=main.access.ISOPOD))
        self.enterContext(mock.patch.object(disk_space, "CHECK_SECONDS", 0))
        self.sent = 0

    async def body(self, size):
        yield (b'--x\r\nContent-Disposition: form-data; name="file"; filename="world.zip"\r\n'
               b"Content-Type: application/zip\r\n\r\n")
        for _ in range(size // 65536):
            self.sent += 65536
            self.free -= 65536
            yield b"0" * 65536
        yield b"\r\n--x--\r\n"

    def upload(self, size, **headers):
        async def send():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
                return await client.post("/api/instances/import", content=self.body(size),
                                         headers={"content-type": "multipart/form-data; boundary=x", **headers})
        return asyncio.run(send())

    def test_an_upload_of_a_known_size_is_refused_before_its_read(self):
        self.free = disk_space.RESERVE_BYTES + 2 * MB
        response = self.upload(3 * MB, **{"content-length": str(3 * MB)})
        self.assertEqual((response.status_code, self.sent), (507, 0))
        self.assertIn("isn't enough disk space for this import", response.json()["detail"])

    def test_an_upload_of_an_unknown_size_stops_before_the_disk_is_full(self):
        self.free = disk_space.RESERVE_BYTES + 2 * MB
        response = self.upload(8 * MB)
        self.assertEqual(response.status_code, 507, response.text)
        self.assertIn("this import was stopped", response.json()["detail"])
        self.assertLess(self.sent, 3 * MB)

    def test_several_small_files_in_the_file_manager_arent_refused(self):
        self.free = disk_space.RESERVE_BYTES - 1

        async def send():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
                files = [("files", (name, b"0" * 600 * 1024)) for name in ("a.txt", "b.txt")]
                return await client.post("/api/instances/one/files/upload", files=files)
        response = asyncio.run(send())
        self.assertEqual(response.status_code, 200, response.text)

    def test_uploads_that_fit_and_small_ones_reach_the_endpoint(self):
        for size, free in ((3 * MB, 100 * GB), (65536, 10 * MB)):
            with self.subTest(size=size):
                self.free = free
                response = self.upload(size)
                self.assertEqual((response.status_code, "EULA" in response.text), (400, True))


if __name__ == "__main__":
    unittest.main()
