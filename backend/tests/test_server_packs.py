"""CurseForge server packs instead of client packs (#240)."""
import asyncio
import hashlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
import yaml
from backend import disk_space, main, memory_advice, server_operations, server_packs

CDN = "https://edge.forgecdn.net/files"
FILES_ENV = {"ISOPOD_SERVER_PACK": "files", "CF_EXCLUDE_ALL_MODS": "true", "CF_OVERRIDES_EXCLUSIONS": "**"}


def make_zip(files):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        for name, content in files.items():
            z.writestr(name, content)
    return data.getvalue()


def manifest(mods):
    return json.dumps({"manifestType": "minecraftModpack", "overrides": "overrides",
                       "files": [{"projectID": n, "fileID": n} for n in range(1, mods + 1)]})


COMPLETE = {"Pack/mods/a.jar": "a1", "Pack/mods/b.jar": "b1", "Pack/config/a.toml": "x=1", "Pack/run.sh": "no", "Pack/forge-installer.jar": "no",
            "Pack/eula.txt": "eula=true", "Pack/ops.json": "[]", "Pack/libraries/x/y.jar": "no", "Pack/.hidden": "no", "readme.txt": "outside",
            "Pack/server.properties": "allow-flight=true\nserver-port=1234\nrcon.password=secret\nenable-rcon=true\nmotd=Pack\n"}


class CurseForge:
    """CurseForge's API and CDN. `files` has a client file's server pack, or None."""

    def __init__(self, files, client_mods=2, project="77", slug="my-pack"):
        self.client_files, self.client_mods, self.project, self.slug = files, client_mods, project, slug
        self.requests, self.down, self.broken_downloads, self.no_link = [], None, 0, False
        self.corrupt, self.missing_mods = False, []

    def _file(self, file_id):
        client = {str(k): v for k, v in self.client_files.items()}
        if file_id in client:
            return {"id": int(file_id), "gameVersions": ["1.20.1"], "isServerPack": False,
                    "serverPackFileId": int(file_id) + 1000 if client[file_id] else None}
        data = client[str(int(file_id) - 1000)]
        return {"id": int(file_id), "isServerPack": True, "parentProjectFileId": int(file_id) - 1000, "downloadUrl": None if self.no_link else f"{CDN}/{file_id}.zip", "fileLength": len(data),
                "hashes": [{"algo": 1, "value": hashlib.sha1(data, usedforsecurity=False).hexdigest()}]}

    def __call__(self, request):
        path = request.url.path
        self.requests.append((request.method, path))
        if request.url.host == "api.curseforge.com":
            if self.down:
                status, text = self.down if isinstance(self.down, tuple) else (self.down, "")
                return httpx.Response(status, text=text)
            if path.endswith("/download-url"):
                return httpx.Response(200, json={"data": f"{CDN}/client.zip"})
            if path.endswith("/mods/files"):
                # File 1 is tagged Client, 2 both, and the others nothing
                tags = {1: ["Client"], 2: ["Client", "Server"]}
                return httpx.Response(200, json={"data": [{"id": n, "modId": n + 100, "gameVersions": ["1.20.1", *tags.get(n, [])]}
                                                          for n in json.loads(request.content)["fileIds"] if n not in self.missing_mods]})
            if "/files/" in path:
                try:
                    return httpx.Response(200, json={"data": self._file(path.rpartition("/")[2])})
                except KeyError:
                    return httpx.Response(404)
            if path.endswith("/search"):
                return httpx.Response(200, json={"data": [{"id": 5, "slug": "my-pack-2"}, {"id": int(self.project), "slug": self.slug}]})
            return httpx.Response(200, json={"data": {"slug": self.slug, "latestFiles": []}})
        name = path.rpartition("/")[2]
        data = make_zip({"manifest.json": manifest(self.client_mods)}) if name == "client.zip" else self.client_files[int(name[:-4]) - 1000]
        if request.method == "GET" and self.broken_downloads:
            self.broken_downloads -= 1
            return httpx.Response(500)
        if self.corrupt and "range" not in request.headers and request.method == "GET":
            data = data[:-1] + b"?"
        return httpx.Response(200, content=data)


class ServerPackTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.servers = folder.name
        server_packs._layouts.clear()
        memory_advice._pack_cache.clear()
        self.result = MagicMock(returncode=0, stderr="", stdout="")
        self.cf = CurseForge({})
        factory, sync_factory = httpx.AsyncClient, httpx.Client

        def transport():
            return httpx.MockTransport(lambda request: self.cf(request))
        for patcher in (
            patch.object(main, "SERVERS_DIR", self.servers), patch.object(main, "get_settings", return_value={}),
            patch.object(main, "cf_api_key", return_value="key"), patch.object(main, "cf_api_headers", return_value={}),
            patch.object(main.instance_compose, "uses_host_docker", return_value=False),
            patch.object(main.server_hardening, "prepare_data_dir"),
            patch.object(main.server_operations, "run", side_effect=lambda *a, **k: self.result),
            patch.object(main.httpx, "AsyncClient", side_effect=lambda **kw: factory(**{**kw, "transport": transport()})),
            patch.object(memory_advice.httpx, "Client", side_effect=lambda **kw: sync_factory(**{**kw, "transport": transport()})),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def create(self, version="1", name="Pack", port=25565):
        asyncio.run(main.create_instance(main.CreateInstanceRequest(
            name=name, template="AUTO_CURSEFORGE", port=port, version=None, cf_id="77", modpack_version=version, eula_accepted=True)))
        self.path = Path(self.servers, name.lower())
        self.data = self.path / "data"
        return self.env()

    def env(self):
        return main.read_compose_env(str(self.path))

    def start(self):
        return asyncio.run(main.start_instance(self.path.name))

    def set_version(self, version):
        main.set_compose_env(str(self.path), {"CF_FILE_ID": version})

    def files(self):
        return {str(p.relative_to(self.data)) for p in self.data.rglob("*") if p.is_file()} - {".isopod-server-pack.json", "whitelist.json"}

    def source(self):
        return main.get_modpack_source(self.path.name)

    def assertNoLeftovers(self):
        self.assertEqual([p.name for p in self.path.iterdir() if p.name.startswith(".server-pack-")], [])

    def check(self, version="1"):
        return asyncio.run(main.check_server_pack("77", version))

    # What a server pack is

    def test_layouts(self):
        for files, expected in [
            ({"mods/a.jar": "", "config/x": ""}, ("files", "", 1, ())),
            (COMPLETE, ("files", "Pack/", 2, ())),
            ({"manifest.json": manifest(3), "mods/a.jar": ""}, ("files", "", 1, ())),
            ({"manifest.json": manifest(3), "overrides/mods/a.jar": ""}, ("list", "", 3, (1, 2, 3))),
            ({"Pack\\mods\\a.JAR": ""}, ("files", "Pack/", 1, ())),
        ]:
            with self.subTest(files=list(files)):
                self.assertEqual(server_packs.layout(io.BytesIO(make_zip(files))), expected)
        for files in ({"config/x": "", "start.sh": ""}, {"manifest.json": manifest(0)}, {"manifest.json": "[]"}, {"manifest.json": "{"},
                      {"P/overrides/mods/a.jar": ""}, {"a/b/c/mods/a.jar": ""}, {"mods/readme.txt": ""}):
            with self.subTest(files=list(files)), self.assertRaises(server_packs.Unusable):
                server_packs.layout(io.BytesIO(make_zip(files)))

    # Before creating

    def test_notice_says_what_will_be_used(self):
        pack = make_zip(COMPLETE)
        self.cf = CurseForge({1: pack, 2: None, 3: make_zip({"start.sh": ""}), 4: b"not a zip"})
        self.assertEqual(self.check(), {"source": "server", "reason": None, "size": len(pack)})
        for version, reason in (("2", server_packs.NO_SERVER_PACK), ("3", server_packs.NO_MODS), ("4", server_packs.UNREADABLE), ("9", server_packs.UNCHECKED)):
            with self.subTest(version=version):
                self.assertEqual(self.check(version), {"source": "client", "reason": reason, "size": None})

    def test_notice_when_the_author_blocks_downloads(self):
        self.cf = CurseForge({1: make_zip(COMPLETE)})
        self.cf.no_link = True
        self.assertEqual(self.check()["reason"], server_packs.APP_ONLY)

    def test_server_pack_with_a_few_of_the_mods_is_not_used(self):
        self.cf = CurseForge({1: make_zip(COMPLETE)}, client_mods=11)
        self.assertEqual(self.check()["reason"], server_packs.SOME_MODS)

    def test_notice_needs_a_key_and_ids(self):
        with patch.object(main, "cf_api_key", return_value=""), self.assertRaises(main.HTTPException) as e:
            self.check()
        self.assertEqual(e.exception.status_code, 503)
        with self.assertRaises(main.HTTPException) as e:
            self.check("../1")
        self.assertEqual(e.exception.status_code, 400)

    # Creating

    def test_new_server_with_a_complete_pack(self):
        self.cf = CurseForge({1: make_zip(COMPLETE)})
        env = self.create()
        self.assertEqual({key: env.get(key) for key in FILES_ENV}, FILES_ENV)
        self.assertEqual((env["CF_FILE_ID"], env["TYPE"]), ("1", "AUTO_CURSEFORGE"))
        self.assertEqual(self.source(), {"source": "server", "reason": None})

    def test_new_server_with_a_list_lets_the_image_install_it(self):
        self.cf = CurseForge({1: make_zip({"manifest.json": manifest(2)})})
        env = self.create()
        self.assertEqual((env["ISOPOD_SERVER_PACK"], env["CF_FILE_ID"]), ("list:1001", "1001"))
        self.assertNotIn("CF_EXCLUDE_ALL_MODS", env)
        # All of the author's list, also what's only tagged Client
        self.assertNotIn("CF_EXCLUDE_MODS", env)
        self.assertEqual((env["CF_EXCLUDE_INCLUDE_FILE"], env["CF_FORCE_INCLUDE_MODS"]), ("", "101"))
        self.cf.requests.clear()
        self.start()
        self.assertEqual(self.cf.requests, [])
        self.assertEqual(self.source(), {"source": "server", "reason": None})

    def test_new_server_without_a_server_pack(self):
        self.cf = CurseForge({1: None})
        env = self.create()
        self.assertFalse(set(FILES_ENV) & set(env))
        self.assertEqual(env["CF_FILE_ID"], "1")
        self.start()
        self.assertEqual(self.source(), {"source": "client", "reason": server_packs.NO_SERVER_PACK})
        # The reason was about version 1
        self.set_version("2")
        self.assertEqual(self.source(), {"source": "client", "reason": None})

    def test_other_servers_have_no_source(self):
        self.path = Path(self.servers, "plain")
        self.path.mkdir()
        (self.path / "docker-compose.yml").write_text(yaml.safe_dump({"services": {"mc": {"environment": {"TYPE": "PAPER"}}}}))
        self.assertEqual(self.source(), {"source": None, "reason": None})

    # Starting

    def test_first_start_unpacks_what_a_server_needs(self):
        self.cf = CurseForge({1: make_zip(COMPLETE)})
        self.create()
        self.assertEqual(self.start()["message"], "Started")
        self.assertEqual(self.files(), {"mods/a.jar", "mods/b.jar", "config/a.toml", "server.properties"})
        self.assertEqual((self.data / "server.properties").read_text(), "allow-flight=true\n")
        self.assertNoLeftovers()
        self.cf.requests.clear()
        self.start()
        self.assertEqual(self.cf.requests, [])

    def test_owner_settings_and_world_stay(self):
        self.cf = CurseForge({1: make_zip({"mods/a.jar": "", "server.properties": "pvp=false", "server-icon.png": "theirs",
                                           "world/level.dat": "theirs", "world/region/r": "theirs"})})
        self.create()
        (self.data / "world").mkdir(parents=True)
        (self.data / "world" / "level.dat").write_text("mine")
        (self.data / "server.properties").write_text("pvp=true")
        (self.data / "server-icon.png").write_text("mine")
        self.start()
        self.assertEqual((self.data / "world" / "level.dat").read_text(), "mine")
        self.assertFalse((self.data / "world" / "region").exists())
        self.assertEqual((self.data / "server.properties").read_text(), "pvp=true")
        self.assertEqual((self.data / "server-icon.png").read_text(), "mine")

    def test_new_version_replaces_the_old_one(self):
        self.cf = CurseForge({1: make_zip({"mods/a-1.jar": "", "mods/b.jar": "1", "config/old": "", "config/b": "1", "world/level.dat": "pack"}),
                              2: make_zip({"mods/a-2.jar": "", "mods/b.jar": "2", "config/b": "2"})})
        self.create()
        self.start()
        (self.data / "mods" / "mine.jar").touch()
        os.rename(self.data / "mods" / "b.jar", self.data / "mods" / "b.jar.disabled")
        os.rename(self.data / "mods" / "a-1.jar", self.data / "mods" / "a-1.jar.disabled")
        self.set_version("2")
        self.start()
        self.assertEqual(self.files(), {"mods/a-2.jar.disabled", "mods/b.jar.disabled", "mods/mine.jar", "config/b", "world/level.dat"})
        self.assertEqual((self.data / "mods" / "b.jar.disabled").read_text(), "2")
        self.assertEqual((self.data / "config" / "b").read_text(), "2")

    def test_mods_the_pack_brings_turned_off(self):
        self.cf = CurseForge({1: make_zip({"mods/a.jar": "", "mods/off.jar.disabled": "1", "mods/on.jar.disabled": "1", "mods/later.jar.disabled": "1"}),
                              2: make_zip({"mods/a.jar": "", "mods/off.jar.disabled": "2", "mods/on.jar.disabled": "2", "mods/later.jar": "2"})})
        self.create()
        self.start()
        os.rename(self.data / "mods" / "on.jar.disabled", self.data / "mods" / "on.jar")
        self.set_version("2")
        self.start()
        self.assertEqual(self.files(), {"mods/a.jar", "mods/off.jar.disabled", "mods/on.jar", "mods/later.jar"})
        self.assertEqual((self.data / "mods" / "on.jar").read_text(), "2")
        self.set_version("1")
        self.cf.client_files[1] = None
        self.start()
        self.assertEqual(self.files(), set())

    def test_new_version_without_a_server_pack_uses_the_client_pack(self):
        self.cf = CurseForge({1: make_zip({"mods/a.jar": "", "config/a": ""}), 2: None})
        self.create()
        self.start()
        (self.data / "mods" / "mine.jar").touch()
        (self.data / ".curseforge-manifest.json").touch()
        self.set_version("2")
        self.start()
        env = self.env()
        self.assertFalse(set(FILES_ENV) & set(env))
        self.assertEqual((env["CF_FILE_ID"], env["CF_SLUG"]), ("2", "my-pack"))
        self.assertIn("CF_EXCLUDE_MODS", env)
        # The image would skip the install with its note about the loader
        self.assertEqual(self.files(), {"mods/mine.jar", "config/a"})
        self.assertFalse((self.data / ".isopod-server-pack.json").exists())
        self.assertEqual(self.source(), {"source": "client", "reason": server_packs.NO_SERVER_PACK})

    def test_changing_between_the_kinds(self):
        listed = make_zip({"manifest.json": manifest(2)})
        self.cf = CurseForge({1: make_zip({"mods/a.jar": ""}), 2: listed, 3: listed, 4: make_zip({"mods/a.jar": ""})})
        self.create()
        self.start()
        for version, server_file in (("2", "1002"), ("3", "1003")):
            self.set_version(version)
            self.start()
            env = self.env()
            self.assertEqual((env["ISOPOD_SERVER_PACK"], env["CF_FILE_ID"]), (f"list:{server_file}", server_file))
            self.assertNotIn("CF_EXCLUDE_ALL_MODS", env)
            self.assertEqual((env.get("CF_EXCLUDE_MODS"), env["CF_FORCE_INCLUDE_MODS"]), (None if version == "2" else "123456", "101"))
            self.assertEqual(self.files(), set())
            # The owner's own
            main.set_compose_env(str(self.path), {"CF_EXCLUDE_MODS": "123456"})
        self.set_version("4")
        self.start()
        self.assertFalse({"CF_EXCLUDE_INCLUDE_FILE", "CF_FORCE_INCLUDE_MODS"} & set(self.env()))
        self.assertEqual(self.env()["CF_EXCLUDE_MODS"], main.curseforge_installs.exclude_mods_value() + ",123456")
        self.assertNotIn("ISOPOD_SERVER_PACK", self.env())
        self.assertEqual(self.env()["CF_FILE_ID"], "4")
        self.assertEqual(self.source()["reason"], server_packs.OTHER_KIND)

    def test_failed_downloads_fall_back_after_a_second_try(self):
        self.cf = CurseForge({1: make_zip(COMPLETE)})
        self.create()
        self.create(name="Other", port=25566)
        self.cf.broken_downloads = 1
        self.start()
        self.assertEqual(self.source()["source"], "server")
        self.path, self.data = Path(self.servers, "pack"), Path(self.servers, "pack", "data")
        self.cf.broken_downloads = 2
        self.start()
        self.assertEqual(self.source(), {"source": "client", "reason": server_packs.DOWNLOAD_FAILED})
        self.assertNotIn("CF_EXCLUDE_ALL_MODS", self.env())
        self.assertNoLeftovers()

    def test_damaged_download_is_not_used(self):
        self.cf = CurseForge({1: make_zip(COMPLETE)})
        self.create()
        self.cf.corrupt = True
        self.start()
        self.assertEqual(self.source()["reason"], server_packs.DOWNLOAD_FAILED)

    def test_pack_that_cannot_be_unpacked(self):
        self.cf = CurseForge({1: make_zip(COMPLETE)})
        self.create()
        with patch.object(server_packs.content_limits, "IMPORT_MAX_EXPANDED_BYTES", 5):
            self.start()
        self.assertEqual(self.source()["reason"], server_packs.UNREADABLE)
        self.assertNoLeftovers()

    def test_curseforge_down_or_key_refused_changes_nothing(self):
        self.cf = CurseForge({1: make_zip(COMPLETE)})
        self.create()
        for status in (403, 429, 503):
            self.cf.down = status
            with self.subTest(status=status), self.assertRaises(main.HTTPException) as e:
                self.start()
            self.assertEqual(e.exception.status_code, 502)
            self.assertIn("refused the API key", e.exception.detail)
        self.cf.down = 403, "<H1>403 ERROR</H1> Request blocked."
        with self.assertRaises(main.HTTPException) as e:
            self.start()
        self.assertEqual(e.exception.detail, main.curseforge_key.BLOCKED)
        with patch.object(main, "cf_api_key", return_value=""), self.assertRaises(main.HTTPException) as e:
            self.start()
        self.assertEqual(e.exception.status_code, 503)
        self.assertEqual(self.env()["ISOPOD_SERVER_PACK"], "files")

    def test_full_disk_stops_the_start(self):
        self.cf = CurseForge({1: make_zip(COMPLETE)})
        self.create()
        with patch.object(disk_space, "_usage", return_value=MagicMock(free=0)), self.assertRaises(main.HTTPException) as e:
            self.start()
        self.assertEqual(e.exception.status_code, 507)
        self.assertEqual(self.env()["ISOPOD_SERVER_PACK"], "files")
        self.assertNoLeftovers()

    def test_stop_during_the_download(self):
        self.cf = CurseForge({1: make_zip(COMPLETE)})
        self.create()
        real = server_packs.download

        async def download(client, file, folder, progress):
            server_operations.current(str(self.path)).cancel()
            return await real(client, file, folder, progress)
        with patch.object(server_packs, "download", download), self.assertRaises(main.HTTPException) as e:
            self.start()
        self.assertEqual(e.exception.status_code, 409)
        self.assertEqual(self.env()["ISOPOD_SERVER_PACK"], "files")
        self.assertNoLeftovers()
        self.start()
        self.assertIn("mods/a.jar", self.files())

    def test_modpack_changed_during_the_start(self):
        self.cf = CurseForge({1: make_zip(COMPLETE), 2: None})
        self.create()
        real = server_packs.download

        async def download(*args):
            self.set_version("2")
            return await real(*args)
        with patch.object(server_packs, "download", download), self.assertRaises(main.HTTPException) as e:
            self.start()
        self.assertEqual(e.exception.status_code, 409)
        self.assertEqual(self.env()["CF_FILE_ID"], "2")
        self.assertEqual(self.files(), set())

    def test_modpack_changed_while_the_old_mods_are_removed(self):
        self.cf = CurseForge({1: make_zip(COMPLETE), 2: make_zip({"manifest.json": manifest(2)}), 3: None})
        self.create()
        self.start()
        self.set_version("2")
        real = server_packs.remove

        def remove(data_dir):
            real(data_dir)
            self.set_version("3")
        with patch.object(server_packs, "remove", remove), self.assertRaises(main.HTTPException) as e:
            self.start()
        self.assertEqual(e.exception.status_code, 409)
        self.assertEqual((self.env()["CF_FILE_ID"], self.env()["ISOPOD_SERVER_PACK"]), ("3", "files"))

    def test_existing_world_is_safe_from_packs_with_parts_of_one(self):
        self.cf = CurseForge({1: make_zip({"mods/a.jar": "", "world/datapacks/d.zip": "1"}),
                              2: make_zip({"mods/a.jar": "", "world/region/r.0.0.mca": "pack"}), 3: make_zip({"mods/a.jar": ""})})
        self.create()
        self.start()
        (self.data / "world" / "region").mkdir()
        (self.data / "world" / "level.dat").write_text("mine")
        (self.data / "world" / "region" / "r.0.0.mca").write_text("mine")
        for version in ("2", "3"):
            self.set_version(version)
            self.start()
            self.assertEqual((self.data / "world" / "region" / "r.0.0.mca").read_text(), "mine")
            self.assertTrue((self.data / "world" / "datapacks" / "d.zip").exists())

    def test_failed_update_puts_everything_back(self):
        self.cf = CurseForge({1: make_zip({"mods/a.jar": "1", "config/a": "1", "config/old": "1"}),
                              2: make_zip({"mods/a.jar": "2", "config/a": "2", "config/b": "2", "config/z": "2"})})
        self.create()
        self.start()
        (self.data / "config" / "a").write_text("edited")
        (self.data / "config" / "z").mkdir()
        (self.data / "config" / "z" / "mine").touch()
        before = (self.data / ".isopod-server-pack.json").read_text()
        with patch.object(server_packs, "remove"):
            self.set_version("2")
            self.start()
        self.assertEqual(self.files(), {"mods/a.jar", "config/a", "config/old", "config/z/mine"})
        self.assertEqual((self.data / "config" / "a").read_text(), "edited")
        self.assertEqual((self.data / "mods" / "a.jar").read_text(), "1")
        self.assertEqual((self.data / ".isopod-server-pack.json").read_text(), before)
        self.assertEqual(self.source()["reason"], server_packs.NOT_INSTALLED)

    def test_stop_during_the_unpacking_puts_everything_back(self):
        self.cf = CurseForge({1: make_zip({"mods/a-1.jar": "1"}), 2: make_zip({"mods/a-2.jar": "2", "mods/b.jar": "2"})})
        self.create()
        self.start()
        self.set_version("2")
        real = server_packs._Moves.put

        def put(moves, source, rel):
            real(moves, source, rel)
            server_operations.current(str(self.path)).cancel()
        with patch.object(server_packs._Moves, "put", put), self.assertRaises(main.HTTPException) as e:
            self.start()
        self.assertEqual(e.exception.status_code, 409)
        self.assertEqual(self.files(), {"mods/a-1.jar"})
        self.start()
        self.assertEqual(self.files(), {"mods/a-2.jar", "mods/b.jar"})

    def test_mods_missing_after_an_import_are_unpacked_again(self):
        self.cf = CurseForge({1: make_zip({"mods/a.jar": "1", "config/a": "1", "config/b": "1"})})
        self.create()
        self.start()
        (self.data / "mods" / "a.jar").unlink()
        (self.data / "config" / "a").write_text("edited")
        self.start()
        self.assertEqual(self.files(), {"mods/a.jar", "config/a", "config/b"})
        self.assertEqual((self.data / "config" / "a").read_text(), "edited")
        self.cf.client_files[2] = make_zip({"mods/a.jar": "2"})
        self.set_version("2")
        self.start()
        self.assertEqual(self.files(), {"mods/a.jar"})

    def test_switched_mods_are_recognized_under_a_new_filename(self):
        def jar(mod_id):
            return make_zip({"fabric.mod.json": json.dumps({"schemaVersion": 1, "id": mod_id, "version": "1"})})
        self.cf = CurseForge({1: make_zip({"mods/a-1.jar": jar("a"), "mods/b-1.jar": jar("b"), "mods/c-1.jar.disabled": jar("c"), "mods/d-1.jar.disabled": jar("d")}),
                              2: make_zip({"mods/a-2.jar": jar("a"), "mods/b-2.jar": jar("b"), "mods/c-2.jar.disabled": jar("c"), "mods/d-2.jar.disabled": jar("d")})})
        self.create()
        self.start()
        os.rename(self.data / "mods" / "a-1.jar", self.data / "mods" / "a-1.jar.disabled")
        os.rename(self.data / "mods" / "c-1.jar.disabled", self.data / "mods" / "c-1.jar")
        self.set_version("2")
        self.start()
        self.assertEqual(self.files(), {"mods/a-2.jar.disabled", "mods/b-2.jar", "mods/c-2.jar", "mods/d-2.jar.disabled"})

    def test_server_file_picked_by_its_own_id(self):
        self.cf = CurseForge({1: make_zip(COMPLETE)})
        env = self.create(version="1001")
        self.assertEqual((env["ISOPOD_SERVER_PACK"], env["CF_FILE_ID"]), ("files", "1"))
        self.start()
        self.set_version("1001")
        self.start()
        self.assertEqual(self.env()["CF_FILE_ID"], "1")
        self.cf.requests.clear()
        self.start()
        self.assertEqual(self.cf.requests, [])

    def test_server_files_are_not_versions_to_pick(self):
        files = [{"id": 2, "isServerPack": True, "displayName": "Server"}, {"id": 1, "displayName": "Client", "gameVersions": ["1.20.1"]}]
        self.cf = lambda request: httpx.Response(200, json={"data": files})
        self.assertEqual([v["id"] for v in asyncio.run(main.get_curseforge_project_versions("77"))], ["1"])

    def test_list_with_mods_that_are_gone(self):
        self.cf = CurseForge({1: make_zip({"manifest.json": manifest(3)})})
        self.cf.missing_mods = [3]
        self.assertEqual(self.check(), {"source": "client", "reason": server_packs.MISSING_MODS, "size": None})

    def test_start_that_was_cut_off_is_done_again(self):
        self.cf = CurseForge({1: make_zip({"mods/a.jar": "", "mods/b.jar": ""})})
        self.create()
        (self.path / ".server-pack-old").mkdir()
        real = os.rename

        def rename(source, *args, **kwargs):
            if str(source).endswith("b.jar"):
                raise KeyboardInterrupt
            return real(source, *args, **kwargs)
        work = self.path / "unpacked"
        (work / "mods").mkdir(parents=True)
        (work / "mods" / "a.jar").touch()
        (work / "mods" / "b.jar").touch()
        with patch.object(os, "rename", rename), self.assertRaises(KeyboardInterrupt):
            server_packs.place(str(work), ["mods/a.jar", "mods/b.jar"], str(self.data), "1", lambda: None)
        self.assertTrue(server_packs.is_due(self.env(), str(self.data)))
        self.start()
        self.assertEqual(self.files(), {"mods/a.jar", "mods/b.jar"})
        self.assertNoLeftovers()

    @unittest.skipUnless(os.name == "posix", "uses symlinks")
    def test_server_cannot_make_it_touch_files_outside(self):
        outside = Path(self.servers, "outside")
        outside.mkdir()
        (outside / "a.jar").write_text("keep")
        self.cf = CurseForge({1: make_zip({"mods/a.jar": "new"})})
        self.create()
        self.data.mkdir()
        state = {"pack": "0", "files": ["../../outside/a.jar", "/etc/x", "mods/a.jar", "mods/../../../outside/a.jar", 5, ""]}
        (self.data / ".isopod-server-pack.json").write_text(json.dumps(state))
        (self.data / "mods").symlink_to(outside, target_is_directory=True)
        self.start()
        self.assertEqual((outside / "a.jar").read_text(), "keep")

    def test_zip_entries_that_lead_outside_are_left_out(self):
        self.cf = CurseForge({1: make_zip({"mods/a.jar": "", "../evil": "", "config/../../evil": ""})})
        self.create()
        self.start()
        self.assertEqual(self.files(), {"mods/a.jar"})
        self.assertFalse(Path(self.path, "evil").exists())

    def test_placeholder_versions_come_from_the_manifest(self):
        toml = '[[mods]]\nmodId="controlling"\ndisplayName="Controlling"\nversion="${file.jarVersion}"\n'
        for files, expected in ((({"META-INF/MANIFEST.MF": "Manifest-Version: 1.0\nImplementation-Version: 12.0.2\n"}), "12.0.2"), ({}, "")):
            jar = Path(self.servers, "controlling.jar")
            jar.write_bytes(make_zip({"META-INF/mods.toml": toml, **files}))
            with self.subTest(expected=expected):
                self.assertEqual(main.parse_mod_jar_metadata(str(jar))["version"], expected)


if __name__ == "__main__":
    unittest.main()
