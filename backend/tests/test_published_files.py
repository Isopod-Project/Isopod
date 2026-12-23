"""Downloads are checked against what Modrinth and CurseForge published before they're used (#326).

Run from the repo root: python -m unittest discover backend/tests
"""
import asyncio
import hashlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from types import SimpleNamespace
from unittest import mock

import httpx
import yaml

from backend import main, resource_packs, rollback, server_operations
from backend.published_files import MismatchError, PublishedFile

JAR = b"the real jar" * 100


def sha(data, name="sha512"):
    return hashlib.new(name, data).hexdigest()


class Broken(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield JAR[:100]
        raise httpx.ReadError("connection dropped")


class PublishedFileTests(unittest.TestCase):
    def check(self, published, data=JAR):
        checker = published.checker()
        checker.update(data[:7])
        checker.update(data[7:])
        checker.finish()

    def test_the_strongest_hash_decides(self):
        self.check(PublishedFile.modrinth({"hashes": {"sha1": "wrong", "sha512": sha(JAR).upper()}, "size": len(JAR)}))
        with self.assertRaises(MismatchError):
            self.check(PublishedFile.modrinth({"hashes": {"sha1": sha(JAR, "sha1"), "sha512": sha(b"other")}}))

    def test_modrinth_without_a_hash_is_refused(self):
        for file in ({}, {"hashes": {}, "size": 5}, {"hashes": {"sha512": None}}):
            with self.assertRaises(MismatchError):
                PublishedFile.modrinth(file)

    def test_curseforge_uses_what_there_is(self):
        self.check(PublishedFile.curseforge({"hashes": [{"algo": 2, "value": sha(JAR, "md5")}, {"algo": 1, "value": sha(JAR, "sha1")}]}))
        self.check(PublishedFile.curseforge({"hashes": [], "fileLength": len(JAR)}))
        for file in ({"hashes": [{"algo": 1, "value": sha(b"x", "sha1")}], "fileLength": len(JAR)},
                     {"hashes": [{"algo": 2, "value": sha(b"x", "md5")}]}, {"fileLength": 3}):
            with self.assertRaises(MismatchError):
                self.check(PublishedFile.curseforge(file))
        with self.assertRaises(MismatchError):
            PublishedFile.curseforge({"hashes": [{"algo": 9, "value": "x"}]})
        # An odd second entry doesn't do away with the first
        real, other = {"algo": 1, "value": sha(JAR, "sha1")}, {"algo": 1, "value": sha(b"x", "sha1")}
        for odd in ({"algo": 1, "value": None}, {"algo": 1}, {"algo": 1, "value": ""}):
            with self.assertRaises(MismatchError):
                self.check(PublishedFile.curseforge({"hashes": [real, odd], "fileLength": len(JAR)}), JAR[:-1] + b"!")
        with self.assertRaises(MismatchError):
            PublishedFile.curseforge({"hashes": [real, other], "fileLength": len(JAR)})


class ServerCase(unittest.TestCase):
    def setUp(self):
        self.servers = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.object(main, "SERVERS_DIR", self.servers))
        self.path = os.path.join(self.servers, "one")
        self.mods = os.path.join(self.path, "data", "mods")
        os.makedirs(self.mods)
        self.compose = os.path.join(self.path, "docker-compose.yml")
        self.write_env(TYPE="FABRIC", VERSION="1.21")
        self.api, self.files, self.asked = {}, {}, []
        self.published = {}  # Project IDs by the SHA-1 of their files
        factory = httpx.AsyncClient
        self.enterContext(mock.patch.object(main.httpx, "AsyncClient", side_effect=lambda **kw: factory(
            transport=httpx.MockTransport(self.answer), **kw)))

    def write_env(self, **env):
        with open(self.compose, "w") as f:
            yaml.safe_dump({"services": {"mc": {"image": "itzg/minecraft-server", "ports": ["25565:25565"], "volumes": ["./data:/data"],
                                                "environment": [f"{k}={v}" for k, v in env.items()]}}}, f)

    def answer(self, request):
        if request.url.host == "cdn.test":
            content = self.files[request.url.path]
            return httpx.Response(200, stream=content) if isinstance(content, Broken) else httpx.Response(200, content=content)
        self.asked.append(request.url.path)
        if request.url.path == "/v2/projects":
            return httpx.Response(200, json=[{"id": self.api[m][0]["project_id"], "slug": m} for m in json.loads(request.url.params["ids"])
                                             if m in self.api and "project_id" in self.api[m][0]])
        if request.url.path == "/v2/version_files":
            if self.published is None:
                return httpx.Response(503)
            return httpx.Response(200, json={h: {"project_id": self.published[h]} for h in json.loads(request.content)["hashes"] if h in self.published})
        name = request.url.path.split("/")[3]
        return httpx.Response(200, json=self.api[name]) if name in self.api else httpx.Response(404, json={})

    def modrinth(self, name, content, published=JAR, ext="jar", **changes):
        self.files[f"/{name}"] = content
        self.api[name] = [{"files": [{"primary": True, "url": f"https://cdn.test/{name}", "filename": f"{name}.{ext}",
                                      "size": len(published), "hashes": {"sha512": sha(published), "sha1": sha(published, "sha1")}, **changes}]}]


class ModTests(ServerCase):
    def sync(self, *mods, **env):
        return asyncio.run(main.sync_instance_mods_to_disk("one", {
            "TYPE": "FABRIC", "VERSION": "1.21", "MODRINTH_PROJECTS": ",".join(mods), **env}))

    def test_only_the_published_file_reaches_the_mods_folder(self):
        self.modrinth("goodmod", JAR)
        self.modrinth("changed", JAR[:-1] + b"!")
        self.modrinth("shorter", JAR[:50])
        self.modrinth("dropped", Broken())
        self.modrinth("nohash", JAR, hashes={})
        result = self.sync("goodmod", "changed", "shorter", "dropped", "nohash", "missing")
        self.assertEqual(result["downloaded"], ["goodmod"])
        self.assertEqual(os.listdir(self.mods), ["goodmod.jar"])
        self.assertEqual(result["failed"], ["changed", "shorter", "dropped", "nohash", "missing"])
        for name, reason in (("changed", "doesn't match the hash Modrinth"), ("shorter", "50 bytes"), ("dropped", "connection to Modrinth"),
                             ("nohash", "can't be checked"), ("missing", "doesn't have it")):
            self.assertIn(reason, result["reasons"][name])

    def lmd(self):
        """A mod whose file is called nothing like its project (#390)"""
        jar = io.BytesIO()
        with zipfile.ZipFile(jar, "w") as z:
            z.writestr("fabric.mod.json", '{"id": "letmedespawn", "name": "Let Me Despawn", "version": "1.0"}')
        self.write_env(TYPE="FABRIC", VERSION="1.21", MODRINTH_PROJECTS="other,lmd", CURSEFORGE_FILES="")
        self.modrinth("lmd", jar.getvalue(), jar.getvalue(), filename="LetMeDespawn-1.0.jar")
        self.modrinth("other", JAR)
        return jar.getvalue()

    def env(self, *names):
        with open(self.compose) as f:
            env = dict(item.split("=", 1) for item in yaml.safe_load(f)["services"]["mc"]["environment"])
        return [env.get(name) for name in names]

    def listed(self):
        return sorted((m["id"], m["filename"], m["enabled"]) for m in asyncio.run(main.list_instance_mods("one")))

    def resync(self):
        return asyncio.run(main.sync_instance_mods_to_disk("one"))["downloaded"]

    def test_a_mod_is_found_by_the_project_it_came_from(self):
        self.lmd()
        self.assertEqual(self.resync(), ["other", "lmd"])
        self.assertEqual(self.listed(), [("lmd", "LetMeDespawn-1.0.jar", True), ("other", "other.jar", True)])

        main.toggle_instance_mod("one", main.ToggleModRequest(filename="LetMeDespawn-1.0.jar", mod_id="lmd", enabled=False))
        self.assertEqual(self.env("MODRINTH_PROJECTS", "MODRINTH_DISABLED"), ["other", "lmd"])
        self.assertEqual(self.resync(), [])
        self.assertEqual(self.listed(), [("lmd", "LetMeDespawn-1.0.jar.disabled", False), ("other", "other.jar", True)])

        # The server can replace it with a newer version
        os.rename(os.path.join(self.mods, "LetMeDespawn-1.0.jar.disabled"), os.path.join(self.mods, "LetMeDespawn-2.0.jar.disabled"))
        self.assertIn(("lmd", "LetMeDespawn-2.0.jar.disabled", False), self.listed())
        self.assertEqual(self.resync(), [])

        main.delete_instance_mod("one", main.DeleteModRequest(filename="LetMeDespawn-2.0.jar.disabled", mod_id="lmd"))
        self.assertEqual(self.env("MODRINTH_PROJECTS", "MODRINTH_DISABLED"), ["other", ""])
        self.assertEqual(self.listed(), [("other", "other.jar", True)])
        self.assertEqual(set(main.modrinth_installed_files(self.path)), {"other"})

    def test_a_mod_keeps_its_file_when_the_settings_get_its_short_name(self):
        jar = self.lmd()
        self.write_env(TYPE="FABRIC", VERSION="1.21", MODRINTH_PROJECTS="AbCd1234")
        for name, version in (("AbCd1234", "1.0"), ("lmd", "2.0")):  # A newer one came out in between
            self.modrinth(name, jar, jar, filename=f"LetMeDespawn-{version}.jar")
            self.api[name][0]["project_id"] = "AbCd1234"
        self.assertEqual(self.resync(), ["AbCd1234"])
        self.write_env(TYPE="FABRIC", VERSION="1.21", MODRINTH_PROJECTS="lmd")
        with open(os.path.join(self.mods, "lmd-addon-1.jar"), "wb") as f:  # Another mod
            f.write(JAR)
        self.assertEqual(self.resync(), [])
        self.assertEqual(self.listed(), [("lmd", "LetMeDespawn-1.0.jar", True), ("lmd-addon-1", "lmd-addon-1.jar", True)])
        self.assertEqual(set(main.modrinth_installed_files(self.path)), {"lmd"})

    def test_a_mod_turned_off_before_is_not_downloaded_again(self):
        jar = self.lmd()
        with open(os.path.join(self.mods, "LetMeDespawn-1.0.jar.disabled"), "wb") as f:
            f.write(jar)
        self.assertEqual(self.resync(), ["other"])
        self.assertEqual(self.listed(), [("lmd", "LetMeDespawn-1.0.jar.disabled", False), ("other", "other.jar", True)])

    def test_an_older_file_from_before_is_not_joined_by_a_newer_one(self):
        jar = self.lmd()
        self.modrinth("lmd", b"newer", b"newer", filename="LetMeDespawn-2.0.jar")
        self.api["lmd"][0]["project_id"] = "AbCd1234"
        self.published = {sha(jar, "sha1"): "AbCd1234"}
        for name in ("LetMeDespawn-1.0.jar", "LetMeDespawn-1.0.jar.disabled"):
            with self.subTest(name):
                main.record_cf_file(self.path, "lmd", None, "modrinth_files")
                for old in os.listdir(self.mods):
                    os.remove(os.path.join(self.mods, old))
                with open(os.path.join(self.mods, name), "wb") as f:
                    f.write(jar)
                self.assertEqual(self.resync(), ["other"])
                self.assertIn(("lmd", name, name.endswith(".jar")), self.listed())

    def test_opening_the_list_links_the_files_from_before(self):
        jar = self.lmd()
        self.api["lmd"][0]["project_id"] = "AbCd1234"
        with open(os.path.join(self.mods, "LetMeDespawn-1.0.jar"), "wb") as f:
            f.write(jar)
        waiting = ("other", "other.jar", True)
        self.published = None
        for _ in range(2):  # Asked once, also if Modrinth can't say
            self.assertEqual(self.listed(), [("letmedespawn", "LetMeDespawn-1.0.jar", True), ("lmd", "lmd.jar", True), waiting])
        self.assertEqual(self.asked, ["/v2/version_files"])
        self.published = {sha(jar, "sha1"): "AbCd1234"}
        main._links_looked_up.clear()
        self.assertEqual(self.listed(), [("lmd", "LetMeDespawn-1.0.jar", True), waiting])
        main.toggle_instance_mod("one", main.ToggleModRequest(filename="LetMeDespawn-1.0.jar", mod_id="lmd", enabled=False))
        self.assertEqual(self.env("MODRINTH_PROJECTS", "MODRINTH_DISABLED"), ["other", "lmd"])

    def test_a_name_that_says_little_is_looked_up_too(self):
        self.write_env(TYPE="FABRIC", VERSION="1.21", MODRINTH_PROJECTS="worldedit")
        self.modrinth("worldedit", JAR)
        self.api["worldedit"][0]["project_id"] = "AbCd1234"
        file = "worldedit-bukkit-7.3.10-dist.jar"
        with open(os.path.join(self.mods, file), "wb") as f:
            f.write(JAR)
        self.assertEqual(self.listed(), [("worldedit-bukkit-7.3.10-dist", file, True)])
        self.published = {sha(JAR, "sha1"): "AbCd1234"}
        main._links_looked_up.clear()

        async def twice():
            return await asyncio.gather(*(main.list_instance_mods("one") for _ in range(2)))
        self.asked.clear()
        for mods in asyncio.run(twice()):
            self.assertEqual([m["id"] for m in mods], ["worldedit"])
        self.assertEqual(self.asked, ["/v2/version_files", "/v2/projects"])
        # One that began before the other's answer and comes for its own after it
        main.record_cf_file(self.path, "worldedit", None, "modrinth_files")
        link = main.link_listed_mods

        async def late(*args):
            await link(*args)
            await link(*args)
        with mock.patch.object(main, "link_listed_mods", new=late):
            self.assertEqual(self.listed(), [("worldedit", file, True)])
        # The same file again after it was removed
        main.record_cf_file(self.path, "worldedit", None, "modrinth_files")
        self.assertEqual(self.listed(), [("worldedit", file, True)])

    def test_a_file_with_a_clear_name_gets_a_record_too(self):
        self.write_env(TYPE="FABRIC", VERSION="1.21", MODRINTH_PROJECTS="chunky")
        self.modrinth("chunky", JAR)
        self.api["chunky"][0]["project_id"] = "AbCd1234"
        self.published = {sha(JAR, "sha1"): "AbCd1234"}
        with open(os.path.join(self.mods, "Chunky-Paper-1.4.jar"), "wb") as f:
            f.write(JAR)
        for look in (self.listed, self.resync):
            with self.subTest(look.__name__):
                main.record_cf_file(self.path, "chunky", None, "modrinth_files")
                look()
                self.assertEqual({k: r["file"] for k, r in main.modrinth_installed_files(self.path).items()}, {"chunky": "Chunky-Paper-1.4.jar"})
                self.assertEqual(main.modrinth_installed_files(self.path)["chunky"]["sha1"], sha(JAR, "sha1"))
        self.assertEqual(os.listdir(self.mods), ["Chunky-Paper-1.4.jar"])

    def test_only_a_file_modrinth_knows_gets_its_hash_recorded(self):
        jar = self.lmd()
        self.api["lmd"][0]["project_id"] = "AbCd1234"
        self.api["other"][0]["project_id"] = "EfGh5678"
        with open(os.path.join(self.mods, "LetMeDespawn-1.0.jar.disabled"), "wb") as f:
            f.write(jar)  # Changed by the user, as far as Modrinth is concerned
        self.assertEqual(self.resync(), ["other"])
        for look, published, expected in ((self.listed, {}, ""), (self.resync, {}, ""),
                                          (self.listed, {sha(jar, "sha1"): "AbCd1234"}, sha(jar, "sha1")),
                                          (self.resync, {sha(jar, "sha1"): "AbCd1234"}, sha(jar, "sha1"))):
            main._links_looked_up.clear()
            self.published = published
            # From before the hash was recorded, or the one the image got
            main.record_cf_file(self.path, "lmd", {"file": "LetMeDespawn-1.0.jar", "mod_id": "letmedespawn"}, "modrinth_files")
            look()
            self.assertEqual(main.modrinth_installed_files(self.path)["lmd"]["sha1"], expected)
            self.asked.clear()
            look()
            self.assertEqual(self.asked, [])
        self.assertEqual(sorted(os.listdir(self.mods)), ["LetMeDespawn-1.0.jar.disabled", "other.jar"])

    def test_the_recorded_one_of_two_versions_is_checked(self):
        self.lmd()
        self.resync()
        self.write_env(TYPE="FABRIC", VERSION="1.21", MODRINTH_PROJECTS="lmd")
        os.remove(os.path.join(self.mods, "other.jar"))
        self.api["lmd"][0]["project_id"] = "AbCd1234"
        with zipfile.ZipFile(os.path.join(self.mods, "LetMeDespawn-2.0.jar"), "w") as z:
            z.writestr("fabric.mod.json", '{"id": "letmedespawn", "version": "2.0"}')
        old, new = (main.image_mods.sha1(os.path.join(self.mods, f"LetMeDespawn-{v}.0.jar")) for v in (1, 2))
        self.published = {new: "AbCd1234", old: "AbCd1234"}
        for look in (self.listed, self.resync):
            main.record_cf_file(self.path, "lmd", {"file": "LetMeDespawn-1.0.jar", "mod_id": "letmedespawn"}, "modrinth_files")
            look()
            self.assertEqual(main.modrinth_installed_files(self.path)["lmd"]["sha1"], old)

    def test_a_clear_name_modrinth_does_not_know_is_asked_about_once(self):
        self.write_env(TYPE="FABRIC", VERSION="1.21", MODRINTH_PROJECTS="chunky")
        with open(os.path.join(self.mods, "Chunky-Paper-1.4.jar"), "wb") as f:
            f.write(JAR)
        for look in (self.listed, self.resync, self.listed):
            look()
        self.assertEqual(self.asked, ["/v2/version_files"])
        with open(os.path.join(self.mods, "Chunky-Paper-1.4.jar"), "ab") as f:
            f.write(b"x")
        self.listed()
        self.assertEqual(self.asked, ["/v2/version_files"] * 2)

    def test_a_start_hands_over_the_mods_it_starts_with(self):
        self.lmd()
        self.resync()
        config = {"services": {"mc": {"environment": ["TYPE=FABRIC", "MODRINTH_PROJECTS=lmd"]}}}
        main.hand_over_mods(self.path, config)  # The saved settings have "other" too
        with open(os.path.join(self.path, "data", ".modrinth-manifest.json")) as f:
            self.assertEqual(json.load(f)["files"], ["mods/LetMeDespawn-1.0.jar"])

    def test_a_fork_is_not_the_project_whose_file_is_there(self):
        jar = self.lmd()
        self.resync()
        with open(os.path.join(self.mods, "MyFork-1.jar.disabled"), "wb") as f:
            f.write(jar)
        self.assertEqual(self.listed(), [("letmedespawn", "MyFork-1.jar.disabled", False), ("lmd", "LetMeDespawn-1.0.jar", True), ("other", "other.jar", True)])

    def test_names_decide_when_modrinth_cannot_say_whose_a_file_is(self):
        self.modrinth("somemod", JAR)
        with open(os.path.join(self.mods, "my-somemod.jar"), "wb") as f:
            f.write(JAR)
        self.published = None
        self.assertEqual(self.sync("somemod")["downloaded"], [])
        self.assertEqual(self.sync("somemod", "one", "two")["downloaded"], [])
        self.assertEqual(self.asked.count("/v2/version_files"), 2)  # Once each time
        self.published = {}
        self.assertEqual(self.sync("somemod")["downloaded"], ["somemod"])

    def test_a_file_is_not_given_a_project_whose_own_file_is_there(self):
        for file, record in (("a-1.jar", "alpha"), ("b-1.jar", "beta")):
            open(os.path.join(self.mods, file), "w").close()
            main.record_cf_file(self.path, record, {"file": file, "mod_id": "shared"}, "modrinth_files")
        self.write_env(TYPE="FABRIC", VERSION="1.21", MODRINTH_PROJECTS="alpha")
        self.assertEqual(self.listed(), [("alpha", "a-1.jar", True), ("b-1", "b-1.jar", True)])

        for recorded in (True, False):
            main.record_cf_file(self.path, "create", {"file": "create-1.jar", "mod_id": "create"} if recorded else None, "modrinth_files")
            self.write_env(TYPE="FABRIC", VERSION="1.21", MODRINTH_PROJECTS="create")
            for file in ("create-1.jar", "create-2fa-1.jar"):
                open(os.path.join(self.mods, file), "w").close()
            self.assertEqual([m[0] for m in self.listed()][-2:], ["create", "create-2fa-1"])

    def test_mods_with_similar_names_stay_apart(self):
        self.write_env(TYPE="FABRIC", VERSION="1.21", MODRINTH_PROJECTS="create,create-stuff")
        for name in ("create-fabric-1.jar", "create-stuff-1.jar", "create-addon-1.jar"):
            open(os.path.join(self.mods, name), "w").close()
        self.assertEqual(self.listed(), [("create", "create-fabric-1.jar", True), ("create-addon-1", "create-addon-1.jar", True),
                                         ("create-stuff", "create-stuff-1.jar", True)])

    def test_projects_with_the_same_or_no_id_in_their_jars_stay_apart(self):
        records = {"alpha": {"file": "a-1.jar", "mod_id": "shared"}, "beta": {"file": "b-1.jar", "mod_id": "shared"},
                   "lmd": {"file": "LetMeDespawn-1.0.jar", "mod_id": "letmedespawn-1.0"},
                   "some": {"file": "Some Mod-1.jar", "mod_id": "some-mod-1"}}
        for file, jar_id, project in (("a-2.jar", "shared", "alpha"), ("b-2.jar.disabled", "shared", "beta"), ("c-1.jar", "shared", None),
                                      ("LetMeDespawn-2.0.jar", "LetMeDespawn-2.0", "lmd"), ("LetMeDespawn-2.0.jar", None, "lmd"), ("LetMeSpawn-2.0.jar", "LetMeSpawn-2.0", None), ("LetMeDespawn-2fa-1.jar", "letmedespawn-2fa-1", None),
                                      ("Some Mod-2.jar", "some-mod-2", "some"),
                                      ("[1.20.1] Some Mod.jar", "[1.20.1]-some-mod", "some"), ("[1.20.1] Bravo.jar", "[1.20.1]-bravo", None),
                                      ("1.20.1.jar", "1.20.1", None)):
            self.assertEqual(rollback.project_for_file(file, jar_id, records), project, file)

    def test_a_mod_that_is_not_configured_keeps_its_own_id(self):
        self.lmd()
        self.resync()
        self.write_env(TYPE="FABRIC", VERSION="1.21", MODRINTH_PROJECTS="other")
        self.assertIn(("letmedespawn", "LetMeDespawn-1.0.jar", True), self.listed())

    def test_a_failed_download_keeps_the_file_that_was_there(self):
        # The name on disk doesn't show it's the same mod, so it's downloaded again
        existing = os.path.join(self.mods, "file.jar")
        with open(existing, "wb") as f:
            f.write(b"previous")
        self.modrinth("somemod", b"tampered", filename="file.jar")
        self.assertEqual(self.sync("somemod")["failed"], ["somemod"])
        self.assertEqual(os.listdir(self.mods), ["file.jar"])
        with open(existing, "rb") as f:
            self.assertEqual(f.read(), b"previous")

    def test_curseforge_mods_are_checked_too(self):
        self.api["7"] = {"data": {"id": 7, "name": "Some Mod", "slug": "some-mod"}}
        self.files["/cf"] = b"tampered"
        for hashes, content, ok in (([{"algo": 1, "value": sha(JAR, "sha1")}], b"tampered", False), ([], b"tampered", False),
                                    ([{"algo": 1, "value": sha(JAR, "sha1")}], JAR, True)):
            self.files["/cf"] = content
            file = {"fileName": "some.jar", "downloadUrl": "https://cdn.test/cf", "fileLength": len(JAR), "hashes": hashes}
            with mock.patch.object(main, "cf_api_key", return_value="key"), \
                    mock.patch.object(main, "cf_newest_file", new=mock.AsyncMock(return_value=file)):
                result = self.sync(CURSEFORGE_FILES="7")
            self.assertEqual(result["downloaded" if ok else "failed"], ["Some Mod"], result)
            self.assertEqual(os.listdir(self.mods), ["some.jar"] if ok else [])


def pack(name):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr(zipfile.ZipInfo(f"assets/{name}.txt"), name)  # No time in it, so it's the same bytes each time
    return data.getvalue()


class ResourcePackTests(ServerCase):
    def start(self):
        done = SimpleNamespace(returncode=0, stdout="", stderr="")
        uploads = []

        async def upload(path):
            with zipfile.ZipFile(path) as z:
                uploads.append(sorted(n for n in z.namelist() if n.startswith("assets/")))
            return "https://packs.test/new.zip", "abc"
        with mock.patch.object(resource_packs, "upload_to_mcpacks", new=upload), \
                mock.patch.object(server_operations, "run", return_value=done):
            return asyncio.run(main.start_instance("one")), uploads

    def test_a_bad_pack_keeps_the_bundle_from_before_and_says_why(self):
        self.write_env(TYPE="FABRIC", VERSION="1.21", RESOURCE_PACKS_MODRINTH="nice,other", RESOURCE_PACK="https://packs.test/old.zip")
        self.modrinth("nice", pack("nice"), pack("nice"), "zip")
        damaged = bytearray(pack("other"))
        damaged[damaged.index(b"other", 45)] ^= 1  # The contents, so only the checksum in the ZIP shows it
        for bad, published in ((b"tampered", pack("other")), (Broken(), pack("other")), (b"no zip", b"no zip"), (bytes(damaged),) * 2):
            self.modrinth("other", bad, published, "zip")
            answer, uploads = self.start()
            self.assertEqual((answer["message"], uploads), ("Started", []))
            self.assertIn("other: ", answer["warning"])
            self.assertNotIn("nice: ", answer["warning"])
            self.assertEqual(main.read_compose_env(self.path)["RESOURCE_PACK"], "https://packs.test/old.zip")
            cache = os.path.join(self.servers, ".cache", "resource_packs")
            self.assertEqual(os.listdir(cache), [])

        # Each start has its own copies, so one for another version can't get in between
        folders = []

        async def download(client, mid, version, dest):
            folders.append(os.path.dirname(dest))
            raise resource_packs.PackError("no")
        with mock.patch.object(resource_packs, "download_pack", new=download):
            self.start()
            self.start()
        self.assertEqual(len(set(folders)), 2)

        # The next start tries again
        self.modrinth("other", pack("other"), pack("other"), "zip")
        answer, uploads = self.start()
        self.assertEqual((answer, uploads), ({"message": "Started"}, [["assets/nice.txt", "assets/other.txt"]]))
        self.assertEqual(main.read_compose_env(self.path)["RESOURCE_PACK"], "https://packs.test/new.zip")
        self.assertEqual(self.start()[1], [])

    def test_a_server_on_the_latest_version_keeps_its_bundle_until_the_next_release(self):
        self.modrinth("nice", pack("nice"), pack("nice"), "zip")
        for version in ("LATEST", "SNAPSHOT", None):
            with self.subTest(version):
                self.write_env(TYPE="FABRIC", RESOURCE_PACKS_MODRINTH="nice", **({"VERSION": version} if version else {}))
                releases = mock.AsyncMock(return_value={"latest": {"release": "26.4.1"}})
                with mock.patch.object(main, "get_mc_versions", new=releases):
                    self.assertEqual(len(self.start()[1]), 1)
                    self.assertEqual(main.read_compose_env(self.path)["RESOURCE_PACK"], "https://packs.test/new.zip")
                    self.assertEqual(self.start(), ({"message": "Started"}, []))
                    releases.side_effect = OSError("offline")
                    self.assertEqual(self.start(), ({"message": "Started"}, []))
                    releases.side_effect, releases.return_value = None, {"latest": {"release": "26.5"}}
                    self.assertEqual(len(self.start()[1]), 0 if version == "SNAPSHOT" else 1)
                    releases.reset_mock()
                    self.write_env(TYPE="FABRIC")
                    self.start()
                    releases.assert_not_called()


if __name__ == "__main__":
    unittest.main()
