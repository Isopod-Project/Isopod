"""File routes and mod writes stay inside their folder, even through symlinks a server plants (#221).

Run from the repo root: python -m unittest discover backend/tests
"""
import asyncio
import hashlib
import io
import os
import stat
import tempfile
import unittest
import zipfile
from unittest import mock

import httpx
from fastapi import BackgroundTasks, FastAPI, HTTPException, UploadFile

from backend import main


def upload(name, data=b"data"):
    return UploadFile(file=io.BytesIO(data), filename=name)


class FilePathTestCase(unittest.TestCase):
    """servers/inst is the instance, servers/inst2 a sibling, outside/ is beyond SERVERS_DIR."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.servers = os.path.join(self.root, "servers")
        self.inst = os.path.join(self.servers, "inst")
        self.sibling = os.path.join(self.servers, "inst2")
        self.outside = os.path.join(self.root, "outside")
        for d in (os.path.join(self.inst, "data", "mods"), self.sibling, self.outside):
            os.makedirs(d)
        self.write(os.path.join(self.inst, "data", "server.properties"), "motd=hi\n")
        self.write(os.path.join(self.sibling, "secret.txt"), "sibling secret")
        self.write(os.path.join(self.outside, "secret.txt"), "outside secret")
        # What a server could create in its own data folder
        os.symlink(self.outside, os.path.join(self.inst, "data", "out-dir"))
        os.symlink(os.path.join(self.outside, "secret.txt"), os.path.join(self.inst, "data", "out-file"))

        for patcher in (
            mock.patch.object(main, "SERVERS_DIR", self.servers),
            mock.patch.object(main, "get_instance_path", side_effect=self.instance_path),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def instance_path(self, instance_id):
        return os.path.join(self.servers, instance_id)

    def write(self, path, text):
        with open(path, "w") as f:
            f.write(text)

    def read(self, path):
        with open(path) as f:
            return f.read()

    def assert_status(self, status, fn, *args, **kwargs):
        with self.assertRaises(HTTPException) as caught:
            fn(*args, **kwargs)
        self.assertEqual(caught.exception.status_code, status)


class ListAndReadTests(FilePathTestCase):
    def test_ordinary_paths_still_work(self):
        names = [i["name"] for i in main.list_instance_files("inst", "data")["items"]]
        self.assertIn("server.properties", names)
        self.assertIn("out-file", names)  # A link is listed, just not followed
        self.assertEqual(main.get_file_content("inst", "data/server.properties")["content"], "motd=hi\n")
        self.assertIn("inst", [i["name"] for i in main.list_global_files(".")["items"]])
        self.assertEqual(main.get_global_file_content("inst/data/server.properties")["content"], "motd=hi\n")

    def test_link_inside_the_folder_is_followed(self):
        os.symlink(os.path.join(self.inst, "data", "mods"), os.path.join(self.inst, "data", "mods-link"))
        self.assertEqual(main.list_instance_files("inst", "data/mods-link")["items"], [])

    def test_symlinks_out_are_refused(self):
        self.assert_status(403, main.list_instance_files, "inst", "data/out-dir")
        self.assert_status(403, main.get_file_content, "inst", "data/out-file")
        self.assert_status(403, main.get_file_content, "inst", "data/out-dir/secret.txt")
        os.symlink(self.outside, os.path.join(self.servers, "out-dir"))
        self.assert_status(403, main.list_global_files, "out-dir")
        self.assert_status(403, main.get_global_file_content, "inst/data/out-file")

    def test_traversal_and_sibling_folders_are_refused(self):
        for path in ("..", "../inst2", "../inst2/secret.txt", "data/../../inst2", "/../inst2"):
            with self.subTest(path=path):
                self.assert_status(403, main.list_instance_files, "inst", path)
                self.assert_status(403, main.get_file_content, "inst", path)
        self.assert_status(403, main.list_global_files, "../outside")
        self.assert_status(403, main.get_global_file_content, "../outside/secret.txt")

    def test_listing_a_file_is_a_400(self):
        self.assert_status(400, main.list_instance_files, "inst", "data/server.properties")
        self.assert_status(400, main.list_global_files, "inst/data/server.properties")
        self.assert_status(404, main.list_instance_files, "inst", "missing")

    def test_links_out_do_not_show_their_target_details(self):
        items = {i["name"]: i for i in main.list_instance_files("inst", "data")["items"]}
        self.assertFalse(items["out-dir"]["is_dir"])
        self.assertEqual(items["out-file"]["size"], os.lstat(os.path.join(self.inst, "data", "out-file")).st_size)
        self.assertEqual(items["out-file"]["ext"], "")

    def test_dangling_link_does_not_break_the_listing(self):
        os.symlink(os.path.join(self.root, "gone"), os.path.join(self.inst, "data", "dangling"))
        names = [i["name"] for i in main.list_instance_files("inst", "data")["items"]]
        self.assertIn("dangling", names)


class MutationTests(FilePathTestCase):
    def test_upload_writes_ordinary_files(self):
        res = main.instance_upload_files("inst", [upload("a.txt", b"one")], "data", "overwrite")
        self.assertEqual(res["uploaded"], ["a.txt"])
        self.assertEqual(self.read(os.path.join(self.inst, "data", "a.txt")), "one")
        res = main.instance_upload_files("inst", [upload("a.txt", b"two")], "data", "rename_new")
        self.assertEqual(res["uploaded"], ["a (1).txt"])

    def test_upload_keeps_only_the_base_name(self):
        main.instance_upload_files("inst", [upload("../../inst2/x.txt"), upload("..\\..\\y.txt")], "data", "overwrite")
        self.assertTrue(os.path.isfile(os.path.join(self.inst, "data", "x.txt")))
        self.assertTrue(os.path.isfile(os.path.join(self.inst, "data", "y.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.sibling, "x.txt")))

    def test_upload_refuses_bad_names_and_links_out(self):
        for name in ("..", ".", "dir/"):
            with self.subTest(name=name):
                self.assert_status(400, main.instance_upload_files, "inst", [upload(name)], "data", "overwrite")
        self.assert_status(403, main.instance_upload_files, "inst", [upload("out-file", b"pwned")], "data", "overwrite")
        self.assert_status(403, main.instance_upload_files, "inst", [upload("x.txt")], "data/out-dir", "overwrite")
        self.assert_status(403, main.instance_upload_files, "inst", [upload("x.txt")], "../inst2", "overwrite")
        self.assertEqual(self.read(os.path.join(self.outside, "secret.txt")), "outside secret")
        self.assertEqual(os.listdir(self.outside), ["secret.txt"])

    def test_upload_does_not_write_through_a_dangling_link(self):
        os.symlink(os.path.join(self.outside, "new.txt"), os.path.join(self.inst, "data", "new.txt"))
        self.assert_status(403, main.instance_upload_files, "inst", [upload("new.txt")], "data", "overwrite")
        self.assertFalse(os.path.exists(os.path.join(self.outside, "new.txt")))

    def test_create_rename_move_copy_refuse_escapes(self):
        self.assert_status(403, main.instance_create_file, "inst", main.FileCreateRequest(path="data/out-dir", name="x"))
        self.assert_status(403, main.instance_create_file, "inst", main.FileCreateRequest(path="..", name="inst2/x"))
        self.assert_status(403, main.instance_rename_file, "inst", main.FileRenameRequest(path="data/server.properties", new_name="../../inst2/p"))
        self.assert_status(403, main.instance_move_files, "inst", main.FileMoveCopyRequest(source_paths=["data/server.properties"], destination_dir="data/out-dir"))
        self.assert_status(403, main.instance_copy_files, "inst", main.FileMoveCopyRequest(source_paths=["data/out-file"], destination_dir="."))
        self.assert_status(403, main.instance_copy_files, "inst", main.FileMoveCopyRequest(source_paths=["../inst2/secret.txt"], destination_dir="."))
        self.assertEqual(os.listdir(self.outside), ["secret.txt"])

    def test_create_rename_move_copy_still_work(self):
        main.instance_create_file("inst", main.FileCreateRequest(path="data", name="notes", is_dir=True))
        main.instance_rename_file("inst", main.FileRenameRequest(path="data/server.properties", new_name="old.properties"))
        main.instance_copy_files("inst", main.FileMoveCopyRequest(source_paths=["data/old.properties"], destination_dir="data/notes"))
        main.instance_move_files("inst", main.FileMoveCopyRequest(source_paths=["data/old.properties"], destination_dir="."))
        self.assertTrue(os.path.isfile(os.path.join(self.inst, "data", "notes", "old.properties")))
        self.assertTrue(os.path.isfile(os.path.join(self.inst, "old.properties")))

    def test_copying_a_folder_keeps_links_as_links(self):
        main.instance_copy_files("inst", main.FileMoveCopyRequest(source_paths=["data"], destination_dir=".", collision_strategy="rename_new"))
        copied = os.path.join(self.inst, "data (1)", "out-file")
        self.assertTrue(os.path.islink(copied))
        self.assert_status(403, main.get_file_content, "inst", "data (1)/out-file")

    def test_delete_and_rename_act_on_the_link_not_its_target(self):
        main.instance_rename_file("inst", main.FileRenameRequest(path="data/out-file", new_name="renamed"))
        self.assertTrue(os.path.islink(os.path.join(self.inst, "data", "renamed")))
        res = main.instance_delete_files("inst", main.FileDeleteRequest(paths=["data/renamed", "data/out-dir"]))
        self.assertEqual(res["deleted"], ["data/renamed", "data/out-dir"])
        self.assertFalse(os.path.lexists(os.path.join(self.inst, "data", "out-dir")))
        self.assertEqual(sorted(os.listdir(self.outside)), ["secret.txt"])
        self.assertEqual(self.read(os.path.join(self.outside, "secret.txt")), "outside secret")

    def test_delete_refuses_the_base_folder_and_escapes(self):
        for path in (".", "", "/"):
            with self.subTest(path=path):
                self.assert_status(400, main.instance_delete_files, "inst", main.FileDeleteRequest(paths=[path]))
        self.assert_status(403, main.instance_delete_files, "inst", main.FileDeleteRequest(paths=["../inst2/secret.txt"]))
        self.assert_status(403, main.instance_delete_files, "inst", main.FileDeleteRequest(paths=["data/out-dir/secret.txt"]))
        self.assertTrue(os.path.isdir(self.inst))
        self.assertTrue(os.path.isfile(os.path.join(self.sibling, "secret.txt")))
        self.assertTrue(os.path.isfile(os.path.join(self.outside, "secret.txt")))


class DownloadTests(FilePathTestCase):
    def zip_names(self, response):
        with zipfile.ZipFile(response.path) as z:
            return z.namelist()

    def test_folder_zip_leaves_out_links_that_point_outside(self):
        names = self.zip_names(main.instance_download_files("inst", BackgroundTasks(), "data"))
        self.assertIn("server.properties", names)
        self.assertNotIn("out-file", names)
        self.assertFalse(any(n.startswith("out-dir") for n in names))

    def test_multi_item_zip_leaves_them_out_too(self):
        names = self.zip_names(main.instance_download_files("inst", BackgroundTasks(), ".", ["data"]))
        self.assertIn("data/server.properties", names)
        self.assertNotIn("data/out-file", names)

    def test_names_with_commas_and_spaces(self):
        names = ["a, b.txt", "c,d", " e", "100%&paths=x#.txt"]
        os.makedirs(os.path.join(self.inst, "data", "c,d"))
        for name in names:
            path = os.path.join(self.inst, "data", name)
            self.write(os.path.join(path, "in.txt") if os.path.isdir(path) else path, name)

        async def get(url):
            app = FastAPI()
            app.get("/instances/{instance_id}")(main.instance_download_files)
            app.get("/all")(main.global_download_files)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                return await client.get(url[0], params={"paths": url[1]})
        for url, prefix in (("/instances/inst", "data/"), ("/all", "inst/data/")):
            with self.subTest(url=url):
                response = asyncio.run(get((url, [prefix + name for name in names])))
                self.assertEqual(response.status_code, 200)
                with zipfile.ZipFile(io.BytesIO(response.content)) as z:
                    self.assertEqual(sorted(z.namelist()), sorted(["a, b.txt", "c,d/in.txt", " e", "100%&paths=x#.txt"]))
                    self.assertEqual(z.read("a, b.txt"), b"a, b.txt")
                # An empty name isn't the whole folder
                with zipfile.ZipFile(io.BytesIO(asyncio.run(get((url, [prefix + "a, b.txt", "", " "]))).content)) as z:
                    self.assertEqual(z.namelist(), ["a, b.txt"])
                self.assertEqual(asyncio.run(get((url, ["", ""]))).status_code, 400)

    def test_single_link_download_is_refused(self):
        self.assert_status(403, main.instance_download_files, "inst", BackgroundTasks(), "data/out-file")
        self.assert_status(403, main.instance_download_files, "inst", BackgroundTasks(), "../inst2/secret.txt")

    def test_single_file_download_streams_content_and_headers(self):
        async def get(path):
            app = FastAPI()
            app.get("/instances/{instance_id}")(main.instance_download_files)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                return await client.get("/instances/inst", params={"path": path})
        res = asyncio.run(get("data/server.properties"))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.text, "motd=hi\n")
        self.assertIn("server.properties", res.headers.get("content-disposition", ""))
        self.assertEqual(res.headers.get("content-length"), str(len("motd=hi\n")))

        # Non-Latin-1 Unicode filename must encode cleanly in Content-Disposition
        uni_name = "日本語-世界.txt"
        self.write(os.path.join(self.inst, "data", uni_name), "hello")
        res_uni = asyncio.run(get(f"data/{uni_name}"))
        self.assertEqual(res_uni.status_code, 200)
        self.assertEqual(res_uni.text, "hello")
        disp = res_uni.headers.get("content-disposition", "")
        disp.encode("latin-1")
        self.assertIn("filename*=utf-8''", disp)

    def test_copy_overwrite_onto_self_does_not_delete_source(self):
        # Copying a directory onto itself with overwrite must not delete it
        main.instance_copy_files("inst", main.FileMoveCopyRequest(
            source_paths=["data"], destination_dir=".", collision_strategy="overwrite"
        ))
        self.assertTrue(os.path.isfile(os.path.join(self.inst, "data", "server.properties")))
        # Copying a file onto itself with overwrite must not delete it
        main.instance_copy_files("inst", main.FileMoveCopyRequest(
            source_paths=["data/server.properties"], destination_dir="data", collision_strategy="overwrite"
        ))
        self.assertEqual(self.read(os.path.join(self.inst, "data", "server.properties")), "motd=hi\n")
        # Copying data/data into . with overwrite must not delete ancestor data/ or its siblings
        nested = os.path.join(self.inst, "data", "data")
        os.makedirs(nested)
        self.write(os.path.join(nested, "inner.txt"), "keep")
        main.instance_copy_files("inst", main.FileMoveCopyRequest(
            source_paths=["data/data"], destination_dir=".", collision_strategy="overwrite"
        ))
        self.assertEqual(self.read(os.path.join(nested, "inner.txt")), "keep")
        self.assertEqual(self.read(os.path.join(self.inst, "data", "server.properties")), "motd=hi\n")

        # Case-insensitive filesystem identity: Data/data copied into . resolves target "data"
        # whose inode matches ancestor "Data" even though the strings differ in case
        upper = os.path.join(self.inst, "Data")
        os.makedirs(os.path.join(upper, "data"), exist_ok=True)
        self.write(os.path.join(upper, "data", "nested.txt"), "upper-keep")
        self.write(os.path.join(upper, "sibling.txt"), "sibling-keep")
        real_lstat = os.lstat
        data_lower = os.path.join(self.inst, "data")
        with mock.patch("backend.main.os.lstat", side_effect=lambda p: real_lstat(upper) if p == data_lower else real_lstat(p)):
            res = main.instance_copy_files("inst", main.FileMoveCopyRequest(
                source_paths=["Data/data"], destination_dir=".", collision_strategy="overwrite"
            ))
        self.assertEqual(res["copied"], [])
        self.assertEqual(self.read(os.path.join(upper, "data", "nested.txt")), "upper-keep")
        self.assertEqual(self.read(os.path.join(upper, "sibling.txt")), "sibling-keep")

    @unittest.skipUnless(hasattr(os, "fchmod"), "needs Unix permissions")
    def test_new_files_are_readable_and_replaced_ones_keep_their_permissions(self):
        def mode(name):
            return stat.S_IMODE(os.stat(os.path.join(self.inst, "data", name)).st_mode)
        old_umask = os.umask(0o077)
        self.addCleanup(os.umask, old_umask)
        main.instance_create_file("inst", main.FileCreateRequest(path="data", name="made.txt"))
        main.instance_upload_files("inst", [upload("sent.txt")], "data", "overwrite")
        self.assertEqual((mode("made.txt"), mode("sent.txt")), (0o644, 0o644))
        for kept in (0o600, 0o755):
            os.chmod(os.path.join(self.inst, "data", "sent.txt"), kept)
            main.instance_upload_files("inst", [upload("sent.txt", b"new")], "data", "overwrite")
            self.assertEqual(mode("sent.txt"), kept)
        self.assertEqual(self.read(os.path.join(self.inst, "data", "sent.txt")), "new")

    def test_copy_file_preserves_mtime_and_handles_missing_fchmod(self):
        from backend import safe_files
        src = os.path.join(self.inst, "data", "server.properties")
        dst = os.path.join(self.inst, "data", "copied.properties")
        os.utime(src, (1_000_000_000, 1_000_000_000))
        real_hasattr = hasattr
        with mock.patch("builtins.hasattr", side_effect=lambda obj, name: False if (obj is safe_files.os and name == "fchmod") else real_hasattr(obj, name)):
            safe_files.copy_file(self.inst, src, dst)
        self.assertEqual(self.read(dst), "motd=hi\n")
        self.assertEqual(int(os.stat(dst).st_mtime), 1_000_000_000)


class SwappedLinkRaceTests(FilePathTestCase):
    """Simulate a server swapping a file or folder for a symlink after get_safe_target_path()."""

    def _swap_after_check(self, swap_path, link_target):
        real_check = main.get_safe_target_path
        swapped = False

        def wrapped(base_path, rel_path):
            nonlocal swapped
            result = real_check(base_path, rel_path)
            if not swapped and os.path.realpath(result) == os.path.realpath(swap_path):
                swapped = True
                if os.path.isdir(swap_path) and not os.path.islink(swap_path):
                    os.rmdir(swap_path)
                elif os.path.lexists(swap_path):
                    os.remove(swap_path)
                os.symlink(link_target, swap_path)
            return result

        return mock.patch.object(main, "get_safe_target_path", side_effect=wrapped)

    def test_read_refuses_swapped_symlink_and_fifo(self):
        target = os.path.join(self.inst, "data", "server.properties")
        with self._swap_after_check(target, os.path.join(self.outside, "secret.txt")):
            self.assert_status(403, main.get_file_content, "inst", "data/server.properties")
        fifo = os.path.join(self.inst, "data", "pipe")
        os.mkfifo(fifo)
        self.assert_status(403, main.get_file_content, "inst", "data/pipe")

    def test_create_refuses_swapped_parent_symlink(self):
        sub = os.path.join(self.inst, "data", "sub")
        os.makedirs(sub)
        with self._swap_after_check(sub, self.outside):
            self.assert_status(403, main.instance_create_file, "inst", main.FileCreateRequest(path="data/sub", name="pwned.txt"))
        self.assertFalse(os.path.exists(os.path.join(self.outside, "pwned.txt")))

    def test_upload_refuses_swapped_symlink(self):
        target = os.path.join(self.inst, "data", "upload.txt")
        self.write(target, "orig")
        with self._swap_after_check(target, os.path.join(self.outside, "secret.txt")):
            self.assert_status(403, main.instance_upload_files, "inst", [upload("upload.txt", b"pwned")], "data", "overwrite")
        self.assertEqual(self.read(os.path.join(self.outside, "secret.txt")), "outside secret")

    def test_download_refuses_swapped_symlink(self):
        target = os.path.join(self.inst, "data", "server.properties")
        with self._swap_after_check(target, os.path.join(self.outside, "secret.txt")):
            self.assert_status(403, main.instance_download_files, "inst", BackgroundTasks(), "data/server.properties")

    def test_multi_download_skips_swapped_symlink(self):
        target = os.path.join(self.inst, "data", "server.properties")
        with self._swap_after_check(target, os.path.join(self.outside, "secret.txt")):
            res = main.instance_download_files("inst", BackgroundTasks(), ".", ["data/server.properties"])
            with zipfile.ZipFile(res.path) as z:
                self.assertEqual(z.namelist(), [])

    def test_copy_refuses_swapped_source_symlink(self):
        target = os.path.join(self.inst, "data", "server.properties")
        with self._swap_after_check(target, os.path.join(self.outside, "secret.txt")):
            self.assert_status(403, main.instance_copy_files, "inst", main.FileMoveCopyRequest(source_paths=["data/server.properties"], destination_dir="."))
        self.assertFalse(os.path.exists(os.path.join(self.inst, "server.properties")))


class ModFilenameTests(FilePathTestCase):
    def setUp(self):
        super().setUp()
        self.mods = os.path.join(self.inst, "data", "mods")
        for patcher in (
            mock.patch.object(main, "get_instance_mods_dir", return_value=self.mods),
            mock.patch.object(main, "take_pre_update_snapshot"),
            mock.patch.object(main, "parse_mod_jar_metadata", return_value={"name": None, "version": None, "id": None}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def upload_mod(self, name):
        return asyncio.run(main.upload_instance_mod("inst", upload(name, b"jar")))

    def test_ordinary_mod_upload(self):
        self.assertEqual(self.upload_mod("sodium.jar")["filename"], "sodium.jar")
        self.assertTrue(os.path.isfile(os.path.join(self.mods, "sodium.jar")))

    def test_mod_upload_keeps_only_the_base_name(self):
        self.assertEqual(self.upload_mod("../../../inst2/evil.jar")["filename"], "evil.jar")
        self.assertTrue(os.path.isfile(os.path.join(self.mods, "evil.jar")))
        self.assertFalse(os.path.exists(os.path.join(self.sibling, "evil.jar")))

    def test_mod_upload_refuses_links_out(self):
        os.symlink(os.path.join(self.outside, "planted.jar"), os.path.join(self.mods, "planted.jar"))
        with self.assertRaises(HTTPException) as caught:
            self.upload_mod("planted.jar")
        self.assertEqual(caught.exception.status_code, 400)
        self.assertFalse(os.path.exists(os.path.join(self.outside, "planted.jar")))

    def sync_modrinth(self, filename):
        def handler(request):
            if request.url.host == "cdn.modrinth.com":
                return httpx.Response(200, content=b"jar")
            return httpx.Response(200, json=[{"files": [{"primary": True, "url": "https://cdn.modrinth.com/x.jar", "filename": filename,
                                                              "hashes": {"sha1": hashlib.sha1(b"jar", usedforsecurity=False).hexdigest()}}]}])
        factory = httpx.AsyncClient
        with mock.patch.object(main.httpx, "AsyncClient", side_effect=lambda **kw: factory(transport=httpx.MockTransport(handler), **kw)):
            return asyncio.run(main.sync_instance_mods_to_disk("inst", {"TYPE": "FABRIC", "MODRINTH_PROJECTS": "somemod"}))

    def test_modrinth_file_name_is_used_inside_the_mods_folder(self):
        self.assertEqual(self.sync_modrinth("somemod-1.0.jar")["downloaded"], ["somemod"])
        self.assertTrue(os.path.isfile(os.path.join(self.mods, "somemod-1.0.jar")))

    def test_modrinth_file_name_cannot_leave_the_mods_folder(self):
        for name in ("../../../inst2/evil.jar", "/etc/evil.jar", "..", "sub/evil.jar"):
            with self.subTest(name=name):
                self.assertEqual(self.sync_modrinth(name)["failed"], ["somemod"])
        self.assertEqual(os.listdir(self.mods), [])
        self.assertEqual(os.listdir(self.sibling), ["secret.txt"])


class IconTests(FilePathTestCase):
    def test_icon_does_not_write_through_a_planted_link(self):
        os.symlink(os.path.join(self.outside, "victim.png"), os.path.join(self.inst, "data", "server-icon.png"))
        from PIL import Image
        icon = io.BytesIO()
        Image.new("RGB", (1, 1)).save(icon, "PNG")
        with self.assertRaises(main.HTTPException) as rejected:
            asyncio.run(main.upload_icon("inst", upload("icon.png", icon.getvalue())))
        self.assertEqual(rejected.exception.status_code, 400)
        self.assertIn('symlink', rejected.exception.detail)
        self.assertFalse(os.path.exists(os.path.join(self.outside, "victim.png")))


if __name__ == "__main__":
    unittest.main()
