"""Checking installed mods for newer versions, and updating them (#49)."""
import asyncio
import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import unittest
import zipfile
from unittest import mock

import httpx
import yaml
from fastapi import HTTPException

from backend import image_mods, main, mod_updates, server_operations
from backend.tests.test_hybrids import Web


def jar(mod_id, version):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr(zipfile.ZipInfo("fabric.mod.json"), json.dumps({"id": mod_id, "name": mod_id.title(), "version": version}))
    return data.getvalue()


def sha1(data):
    return hashlib.sha1(data, usedforsecurity=False).hexdigest()


class Modrinth:
    """A stand-in with projects, their versions, and the files of those."""

    def __init__(self):
        self.projects, self.versions, self.files = {}, [], {}
        self.asked = []
        self.broken = set()  # Files that arrive damaged

    def project(self, slug, **more):
        self.projects[f"P{slug}"] = {"id": f"P{slug}", "slug": slug, "title": slug.replace("-", " ").title(), "server_side": "required", **more}

    def version(self, slug, number, date, kind="release", games=("1.21.1",), loaders=("fabric",), needs=(), conflicts=(), files=None, mod_id=None):
        """files: (name, content, primary) of each, or one file named after the project."""
        if f"P{slug}" not in self.projects:
            self.project(slug)
        files = files or [(f"{slug}-{number}.jar", jar(mod_id or slug, number), True)]
        entry = {
            "id": f"V{slug}{number}", "project_id": f"P{slug}", "version_number": number, "version_type": kind, "date_published": f"2026-{date}T00:00:00Z",
            "game_versions": list(games), "loaders": list(loaders), "changelog": f"What's new in {number}",
            "dependencies": [{"project_id": f"P{n}", "version_id": None, "dependency_type": "required"} for n in needs]
                            + [{"project_id": f"P{n}", "version_id": None, "dependency_type": "incompatible"} for n in conflicts],
            "files": [{"filename": name, "url": f"https://cdn.modrinth.com/{slug}/{name}", "primary": primary, "size": len(data),
                       "hashes": {"sha1": sha1(data), "sha512": hashlib.sha512(data).hexdigest()}} for name, data, primary in files],
        }
        self.versions.append(entry)
        for name, data, _ in files:
            self.files[f"/{slug}/{name}"] = data
        return entry

    def _newest(self, project, games, loaders, kinds=None):
        return sorted((v for v in self.versions if v["project_id"] == project and set(games) & set(v["game_versions"])
                       and (not loaders or set(loaders) & set(v["loaders"])) and (not kinds or v["version_type"] in kinds)),
                      key=lambda v: v["date_published"], reverse=True)

    def __call__(self, request):
        self.asked.append(request)
        path, params = request.url.path, request.url.params
        if request.url.host == "cdn.modrinth.com":
            return httpx.Response(200, content=b"damaged" if path in self.broken else self.files[path])
        assert request.url.host == "api.modrinth.com", request.url
        if path.startswith("/v2/version_files"):
            body = json.loads(request.content)
            known = {f["hashes"]["sha1"]: v for v in self.versions for f in v["files"]}
            found = {h: known[h] for h in body["hashes"] if h in known}
            if path.endswith("/update"):
                newest = {h: self._newest(v["project_id"], body["game_versions"], body.get("loaders"), body["version_types"]) for h, v in found.items()}
                found = {h: versions[0] for h, versions in newest.items() if versions}
            return httpx.Response(200, json=found)
        if path == "/v2/versions":
            return httpx.Response(200, json=[v for v in self.versions if v["id"] in json.loads(params["ids"])])
        if path == "/v2/projects":
            ids = json.loads(params["ids"])
            return httpx.Response(200, json=[p for p in self.projects.values() if p["id"] in ids or p["slug"] in ids])
        if found := re.fullmatch(r"/v2/project/([^/]+)/version", path):
            project = next(p["id"] for p in self.projects.values() if found[1] in (p["id"], p["slug"]))
            return httpx.Response(200, json=self._newest(project, json.loads(params["game_versions"]), json.loads(params.get("loaders", "[]"))))
        return httpx.Response(404, json={})

    def patch(self):
        return Web.patch(self)


class Case(unittest.TestCase):
    TYPE = "FABRIC"

    def setUp(self):
        self.servers = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.servers)
        self.path = os.path.join(self.servers, "alpha")
        self.mods = os.path.join(self.path, "data", "mods")
        os.makedirs(self.mods)
        self.modrinth = Modrinth()
        for target, value in ((main, {"SERVERS_DIR": self.servers}),):
            for name, new in value.items():
                patcher = mock.patch.object(target, name, new)
                patcher.start()
                self.addCleanup(patcher.stop)
        for cache in (main._update_plans, main._update_jobs, main._update_locks, main._links_looked_up, main.mod_metadata_cache):
            cache.clear()
        snapshot = mock.patch.object(main, "take_pre_update_snapshot", side_effect=lambda *a, **k: self.snapshots.append((a[1], sorted(os.listdir(self.mods)))))
        self.snapshots = []
        snapshot.start()
        self.addCleanup(snapshot.stop)
        self.settings()

    def settings(self, **env):
        env = {"TYPE": self.TYPE, "VERSION": "1.21.1", "MODRINTH_ALLOWED_VERSION_TYPE": "alpha", **env}
        with open(os.path.join(self.path, "docker-compose.yml"), "w") as f:
            yaml.safe_dump({"services": {"mc": {"image": "itzg/minecraft-server:java21", "environment": env}}}, f)

    def install(self, version, name=None, off=False):
        file = version["files"][0]
        name = (name or file["filename"]) + (".disabled" if off else "")
        with open(os.path.join(self.mods, name), "wb") as f:
            f.write(self.modrinth.files[f"/{version['project_id'][1:]}/{file['filename']}"])
        return name

    def check(self):
        with self.modrinth.patch():
            return asyncio.run(main.check_mod_updates("alpha"))

    def update(self, check, *names):
        async def run():
            await main.apply_mod_updates("alpha", main.UpdateModsRequest(check_id=check["id"], filenames=list(names) or [u["filename"] for u in check["updates"]]))
            await asyncio.gather(*main._update_tasks)
        with self.modrinth.patch():
            asyncio.run(run())
        return main.get_mod_updates("alpha")["job"]

    def env(self):
        return main.read_compose_env(self.path)

    def files(self):
        return sorted(os.listdir(self.mods))

    def one(self, check):
        self.assertEqual(len(check["updates"]), 1, check)
        return check["updates"][0]


class ModUpdatesTest(Case):
    # --- Checking ---

    def test_compares_every_file_with_the_newest_one_for_the_server(self):
        old = self.modrinth.version("lithium", "1.0", "01-01")
        self.modrinth.version("lithium", "1.1", "02-01")
        self.modrinth.version("lithium", "2.0", "03-01", games=("26.1",))
        self.modrinth.version("lithium", "1.2", "04-01", loaders=("forge",))
        self.install(old)
        self.install(self.modrinth.version("ferrite", "5.0", "01-01"))
        with open(os.path.join(self.mods, "mine.jar"), "wb") as f:
            f.write(jar("mine", "1"))
        check = self.check()
        update = self.one(check)
        self.assertEqual((update["name"], update["current"], update["latest"], update["changelog"]), ("Lithium", "1.0", "1.1", "What's new in 1.1"))
        self.assertEqual(update["url"], "https://modrinth.com/mod/lithium/version/Vlithium1.1")
        self.assertEqual(check["checked"], 2)
        self.assertEqual(check["skipped"], [{"filename": "mine.jar", "name": "Mine", "reason": mod_updates.NOT_ON_MODRINTH}])
        self.assertNotIn("install", update)
        self.assertEqual(main.get_mod_updates("alpha")["check"]["updates"], check["updates"])

    def test_never_offers_an_older_version(self):
        self.modrinth.version("lithium", "1.0", "01-01")
        self.install(self.modrinth.version("lithium", "2.0", "02-01", games=("1.21.4",)))
        self.assertEqual(self.check()["updates"], [])

    def test_a_mod_the_user_added_only_gets_versions_as_stable_as_now(self):
        self.install(self.modrinth.version("lithium", "1.0", "01-01"))
        self.modrinth.version("lithium", "1.1", "02-01")
        self.modrinth.version("lithium", "1.2-beta", "03-01", kind="beta")
        self.assertEqual(self.one(self.check())["latest"], "1.1")
        # One the server updates itself gets what the server would install
        self.settings(MODRINTH_PROJECTS="lithium")
        update = self.one(self.check())
        self.assertEqual((update["latest"], update["version_type"]), ("1.2-beta", "beta"))
        self.settings(MODRINTH_PROJECTS="lithium", MODRINTH_ALLOWED_VERSION_TYPE="release")
        self.assertEqual(self.one(self.check())["latest"], "1.1")

    def test_a_beta_can_be_updated_to_a_release(self):
        self.install(self.modrinth.version("lithium", "1.0-beta", "01-01", kind="beta"))
        self.modrinth.version("lithium", "1.0", "02-01")
        self.modrinth.version("lithium", "1.1-alpha", "03-01", kind="alpha")
        self.assertEqual(self.one(self.check())["latest"], "1.0")

    def test_a_neoforge_mod_stays_one(self):
        self.settings(TYPE="NEOFORGE")
        self.install(self.modrinth.version("jei", "1.0", "01-01", loaders=("neoforge",)))
        self.modrinth.version("jei", "1.1", "02-01", loaders=("neoforge",))
        self.modrinth.version("jei", "1.1f", "02-02", loaders=("forge",))
        self.assertEqual(self.one(self.check())["latest"], "1.1")

    def test_plugins_can_be_for_another_of_the_servers_kinds(self):
        self.settings(TYPE="PAPER")
        self.mods = os.path.join(self.path, "data", "plugins")
        os.makedirs(self.mods)
        self.install(self.modrinth.version("chunky", "1.0", "01-01", loaders=("bukkit",)))
        self.modrinth.version("chunky", "1.1", "02-01", loaders=("paper",))
        check = self.check()
        self.assertEqual(self.one(check)["url"], "https://modrinth.com/plugin/chunky/version/Vchunky1.1")
        self.assertEqual(self.update(check)["error"], None)
        self.assertEqual(self.files(), ["chunky-1.1.jar"])

    def test_leaves_the_mods_of_a_modpack_alone(self):
        old = self.modrinth.version("lithium", "1.0", "01-01")
        self.modrinth.version("lithium", "1.1", "02-01")
        self.install(old)
        self.install(self.modrinth.version("ferrite", "1.0", "01-01"))
        self.modrinth.version("ferrite", "1.1", "02-01")
        self.settings(TYPE="MODRINTH", MODRINTH_MODPACK="pack", ISOPOD_MODPACK_LOADER="FABRIC")
        with open(os.path.join(self.path, "data", ".modrinth-modpack-manifest.json"), "w") as f:
            json.dump({"files": ["mods/lithium-1.0.jar"]}, f)
        with mock.patch.object(main.modpacks, "get_mods", new=mock.AsyncMock(return_value=[])):
            check = self.check()
        self.assertEqual(self.one(check)["name"], "Ferrite")
        self.assertEqual(check["skipped"][0]["reason"], mod_updates.IN_PACK)
        # Which files a CurseForge pack brought isn't known: only what was added in the Mods tab counts
        self.settings(TYPE="AUTO_CURSEFORGE", MODRINTH_PROJECTS="ferrite")
        check = self.check()
        self.assertEqual(self.one(check)["name"], "Ferrite")
        self.assertEqual([s["filename"] for s in check["skipped"]], ["lithium-1.0.jar"])

    def test_says_so_if_the_version_isnt_known(self):
        self.settings(TYPE="AUTO_CURSEFORGE", VERSION="LATEST")
        with self.assertRaises(HTTPException) as e:
            self.check()
        self.assertEqual(e.exception.status_code, 409)
        self.assertIn("which Minecraft version", e.exception.detail)
        self.settings(TYPE="BEDROCK")
        with self.assertRaises(HTTPException) as e:
            self.check()
        self.assertEqual(e.exception.status_code, 400)

    def test_says_so_if_modrinth_fails(self):
        self.install(self.modrinth.version("lithium", "1.0", "01-01"))
        for answer, text in ((httpx.Response(500), "error (500)"), (httpx.Response(429), "too many requests"), (httpx.Response(200, text="<html>"), "couldn't be read"),
                             (httpx.Response(200, json=[]), "couldn't be read"), (httpx.ConnectError("no"), "didn't answer")):
            with mock.patch.object(Modrinth, "__call__", side_effect=[answer] * 9 if not isinstance(answer, Exception) else answer), self.subTest(text):
                with self.assertRaises(HTTPException) as e:
                    self.check()
                self.assertEqual(e.exception.status_code, 502)
                self.assertIn(text, e.exception.detail)
        self.assertIsNone(main.get_mod_updates("alpha")["check"])

    def test_a_version_with_several_files(self):
        def files(number):
            return [(f"thing-fabric-{number}.jar", jar("thing", number), False), (f"thing-forge-{number}.jar", jar("thing", number + "f"), True)]
        self.install(self.modrinth.version("thing", "1.0", "01-01", files=files("1.0")))
        self.modrinth.version("thing", "1.1", "02-01", files=files("1.1"))
        check = self.check()
        self.assertIsNone(self.one(check)["blocked"])
        self.update(check)
        self.assertEqual(self.files(), ["thing-fabric-1.1.jar"])
        self.modrinth.version("thing", "1.2", "03-01", files=[("a.jar", jar("a", "1"), True), ("b.jar", jar("b", "1"), False)])
        check = self.check()
        self.assertEqual(self.one(check)["blocked"], mod_updates.MANY_FILES)
        with self.assertRaises(HTTPException):
            self.update(check)

    def test_two_files_of_one_mod(self):
        old = self.modrinth.version("lithium", "1.0", "01-01")
        self.modrinth.version("lithium", "1.1", "02-01")
        self.install(old, "a.jar", off=True)
        self.install(old, "b.jar")
        check = self.check()
        self.assertEqual(self.one(check)["filename"], "b.jar")
        self.assertEqual(check["skipped"][0]["reason"], mod_updates.MORE_FILES)

    # --- Dependencies ---

    def test_says_what_an_update_needs_and_installs_it(self):
        self.settings(MODRINTH_PROJECTS="farm")
        self.install(self.modrinth.version("farm", "1.0", "01-01", needs=["old-lib", "gone"]))
        self.install(self.modrinth.version("old-lib", "1.0", "01-01"))
        self.modrinth.version("gone", "1.0", "01-01")
        self.modrinth.version("base", "3.0", "01-01")
        self.modrinth.version("new-lib", "2.0", "01-01", needs=["base"])
        self.modrinth.project("menu", server_side="unsupported")
        self.modrinth.version("farm", "1.1", "02-01", needs=["new-lib", "gone", "menu"])
        check = self.check()
        update = self.one(check)
        self.assertEqual([(n["name"], n["version"]) for n in update["needs"]], [("New Lib", "2.0"), ("Base", "3.0")])
        self.assertEqual(update["dropped"], ["Old Lib"])
        job = self.update(check)
        self.assertEqual((job["error"], job["failed"], job["added"]), (None, [], ["New Lib", "Base"]))
        self.assertEqual(self.files(), ["base-3.0.jar", "farm-1.1.jar", "new-lib-2.0.jar", "old-lib-1.0.jar"])
        self.assertEqual(self.env()["MODRINTH_PROJECTS"], "farm,new-lib,base")
        self.assertEqual(job["settings"], {"pins": {}, "added": {"MODRINTH_PROJECTS": ["new-lib", "base"]}})
        self.assertEqual(main.modrinth_installed_files(self.path)["new-lib"]["project"], "Pnew-lib")
        self.assertEqual(self.check()["updates"], [])

    def test_a_dependency_thats_already_there_under_another_file(self):
        self.install(self.modrinth.version("farm", "1.0", "01-01"))
        with open(os.path.join(self.mods, "fabric-api-custom.jar"), "wb") as f:
            f.write(jar("fabric-api", "9"))
        self.modrinth.version("fabric-api", "1.0", "01-01")
        self.modrinth.version("farm", "1.1", "02-01", needs=["fabric-api"])
        self.assertEqual(self.one(self.check())["needs"], [])
        os.rename(os.path.join(self.mods, "fabric-api-custom.jar"), os.path.join(self.mods, "fabric-api-custom.jar.disabled"))
        update = self.one(self.check())
        self.assertEqual((update["needs"], len(update["turned_off"])), ([], 1))

    def test_an_update_that_needs_what_the_server_cant_have(self):
        self.install(self.modrinth.version("farm", "1.0", "01-01"))
        self.modrinth.version("lib", "1.0", "01-01", loaders=("forge",))
        self.modrinth.version("farm", "1.1", "02-01", needs=["lib"])
        update = self.one(self.check())
        self.assertEqual((update["blocked"], update["needs"]), ("It needs Lib, which has no file for this server.", []))

    def test_dependencies_that_never_end(self):
        self.install(self.modrinth.version("farm", "1.0", "01-01"))
        for n in range(30):
            self.modrinth.version(f"lib{n}", "1.0", "01-01", needs=[f"lib{n + 1}"])
        self.modrinth.version("lib30", "1.0", "01-01", needs=["lib0"])
        self.modrinth.version("farm", "1.1", "02-01", needs=["lib0"])
        self.assertIn("more than 20", self.one(self.check())["blocked"])

    def test_a_mod_thats_off_brings_nothing_along(self):
        self.settings(MODRINTH_DISABLED="farm")
        self.install(self.modrinth.version("farm", "1.0", "01-01"), off=True)
        self.modrinth.version("lib", "1.0", "01-01")
        self.modrinth.version("farm", "1.1", "02-01", needs=["lib"])
        check = self.check()
        update = self.one(check)
        self.assertEqual((update["needs"], update["needs_later"]), ([], ["Lib"]))
        self.update(check)
        self.assertEqual(self.files(), ["farm-1.1.jar.disabled"])
        self.assertEqual(self.env()["MODRINTH_DISABLED"], "farm")

    def test_says_which_installed_mod_it_doesnt_work_with(self):
        self.install(self.modrinth.version("farm", "1.0", "01-01"))
        self.install(self.modrinth.version("rival", "1.0", "01-01"))
        self.modrinth.version("farm", "1.1", "02-01", conflicts=["rival"])
        self.assertEqual(len(self.one(self.check())["conflicts"]), 1)

    # --- Updating ---

    def test_replaces_only_the_chosen_mods(self):
        self.settings(MODRINTH_PROJECTS="lithium", EXTRA="kept")
        for slug in ("lithium", "ferrite"):
            self.install(self.modrinth.version(slug, "1.0", "01-01"))
            self.modrinth.version(slug, "1.1", "02-01")
        check = self.check()
        job = self.update(check, "lithium-1.0.jar")
        self.assertEqual(job["updated"], [{"name": "Lithium", "from": "1.0", "to": "1.1"}])
        self.assertEqual((job["running"], job["error"], job["done"], job["total"], job["settings"]), (False, None, 1, 1, {"pins": {}, "added": {}}))
        self.assertEqual(self.files(), ["ferrite-1.0.jar", "lithium-1.1.jar"])
        self.assertEqual(self.snapshots, [("Before updating mods", ["ferrite-1.0.jar", "lithium-1.0.jar"])])
        # So that the server image can take it over (#392)
        record = main.modrinth_installed_files(self.path)["lithium"]
        self.assertEqual((record["file"], record["mod_id"], record["project"], record["sha1"]),
                         ("lithium-1.1.jar", "lithium", "Plithium", image_mods.sha1(os.path.join(self.mods, "lithium-1.1.jar"))))
        self.assertNotIn("ferrite", main.modrinth_installed_files(self.path))
        self.assertTrue(main.get_instance_meta(self.path)["mods_changed_at"])
        # What was updated is no longer offered
        self.assertEqual([u["name"] for u in main.get_mod_updates("alpha")["check"]["updates"]], ["Ferrite"])

    def test_two_updates_one_after_the_other_that_need_the_same_mod(self):
        for slug in ("farm", "barn"):
            self.install(self.modrinth.version(slug, "1.0", "01-01"))
            self.modrinth.version(slug, "1.1", "02-01", needs=["lib"])
        self.modrinth.version("lib", "1.0", "01-01")
        check = self.check()
        self.assertEqual(self.update(check, "farm-1.0.jar")["added"], ["Lib"])
        left = main.get_mod_updates("alpha")["check"]
        self.assertEqual(self.one(left)["needs"], [])
        job = self.update(left)
        self.assertEqual((job["error"], job["added"]), (None, []))
        self.assertEqual(self.files(), ["barn-1.1.jar", "farm-1.1.jar", "lib-1.0.jar"])
        self.assertEqual(self.env()["MODRINTH_PROJECTS"], "lib")

    def test_a_new_file_with_the_same_name(self):
        def file(number):
            return [("lithium.jar", jar("lithium", number), True)]
        self.install(self.modrinth.version("lithium", "1.0", "01-01", files=file("1.0")))
        self.modrinth.version("lithium", "1.1", "02-01", files=file("1.1"))
        self.update(self.check())
        self.assertEqual(self.files(), ["lithium.jar"])
        self.assertEqual(main.parse_mod_jar_metadata(os.path.join(self.mods, "lithium.jar"))["version"], "1.1")
        self.assertEqual(main.get_mod_updates("alpha")["check"]["updates"], [])

    def test_a_mod_held_at_a_version_is_held_at_the_new_one(self):
        old = self.modrinth.version("lithium", "1.0", "01-01")
        old["id"] = "AAAAAAAA"
        self.modrinth.version("lithium", "1.1", "02-01")["id"] = "BBBBBBBB"
        self.install(old)
        self.settings(MODRINTH_PROJECTS="lithium:AAAAAAAA,other")
        check = self.check()
        self.assertTrue(self.one(check)["pinned"])
        self.assertEqual(self.update(check)["settings"], {"pins": {"lithium": "BBBBBBBB"}, "added": {}})
        self.assertEqual(self.env()["MODRINTH_PROJECTS"], "lithium:BBBBBBBB,other")

    def test_a_download_that_fails_leaves_the_old_file(self):
        for slug in ("lithium", "ferrite", "farm"):
            self.install(self.modrinth.version(slug, "1.0", "01-01"))
        self.modrinth.version("lib", "1.0", "01-01")
        self.modrinth.version("lithium", "1.1", "02-01")
        self.modrinth.version("ferrite", "1.1", "02-01")
        self.modrinth.version("farm", "1.1", "02-01", needs=["lib"])
        self.modrinth.broken = {"/lithium/lithium-1.1.jar", "/lib/lib-1.0.jar"}
        job = self.update(self.check())
        self.assertEqual([u["name"] for u in job["updated"]], ["Ferrite"])
        self.assertEqual([f["name"] for f in job["failed"]], ["Farm", "Lithium"])
        self.assertIn("It needs Lib, which couldn't be downloaded", job["failed"][0]["reason"])
        self.assertEqual(self.files(), ["farm-1.0.jar", "ferrite-1.1.jar", "lithium-1.0.jar"])

    def test_nothing_changes_if_every_download_fails(self):
        self.install(self.modrinth.version("lithium", "1.0", "01-01"))
        self.modrinth.version("lithium", "1.1", "02-01")
        self.modrinth.broken = {"/lithium/lithium-1.1.jar"}
        self.update(self.check())
        self.assertEqual((self.files(), self.snapshots), (["lithium-1.0.jar"], []))
        self.assertNotIn("mods_changed_at", main.get_instance_meta(self.path))

    def test_puts_everything_back_if_the_settings_cant_be_saved(self):
        self.settings(MODRINTH_PROJECTS="farm")
        self.install(self.modrinth.version("farm", "1.0", "01-01"))
        self.modrinth.version("lib", "1.0", "01-01")
        self.modrinth.version("farm", "1.1", "02-01", needs=["lib"])
        before = image_mods.sha1(os.path.join(self.mods, "farm-1.0.jar"))
        check = self.check()
        for name in ("set_compose_env", "change_instance_meta"):
            real = getattr(main, name)
            calls = []

            def fail_once(*args, **kwargs):
                calls.append(args)
                if len(calls) == 1:
                    raise OSError("disk full")
                return real(*args, **kwargs)
            with mock.patch.object(main, name, fail_once), self.subTest(name):
                job = self.update(check)
                self.assertIn("nothing was changed", job["error"])
                self.assertEqual(job["updated"], [])
                self.assertEqual(self.files(), ["farm-1.0.jar"])
                self.assertEqual(image_mods.sha1(os.path.join(self.mods, "farm-1.0.jar")), before)
                self.assertEqual(self.env()["MODRINTH_PROJECTS"], "farm")

    def test_a_file_that_changed_since_the_check_stays(self):
        self.install(self.modrinth.version("lithium", "1.0", "01-01"))
        self.modrinth.version("lithium", "1.1", "02-01")
        check = self.check()
        with open(os.path.join(self.mods, "lithium-1.0.jar"), "wb") as f:
            f.write(b"mine now")
        job = self.update(check)
        self.assertEqual(job["failed"], [{"name": "Lithium", "reason": "Its file changed since the check."}])
        self.assertEqual(self.files(), ["lithium-1.0.jar"])
        os.remove(os.path.join(self.mods, "lithium-1.0.jar"))
        self.assertEqual(self.update(check)["failed"], [{"name": "Lithium", "reason": "Its file isn't there anymore."}])
        self.assertEqual(self.files(), [])

    def test_a_file_uploaded_during_the_update_isnt_lost(self):
        self.install(self.modrinth.version("lithium", "1.0", "01-01"))
        self.modrinth.version("lithium", "1.1", "02-01")
        check = self.check()
        real = main.hybrids.PluginFolder._copied

        def slow_copy(folder, files):
            # After the old file was looked at, and before it's moved away
            with open(os.path.join(self.mods, "lithium-1.0.jar"), "wb") as f:
                f.write(b"uploaded")
            return real(folder, files)
        with mock.patch.object(main.hybrids.PluginFolder, "_copied", slow_copy):
            job = self.update(check)
        self.assertIn("was replaced meanwhile", job["error"])
        self.assertEqual(self.files(), ["lithium-1.0.jar"])
        with open(os.path.join(self.mods, "lithium-1.0.jar"), "rb") as f:
            self.assertEqual(f.read(), b"uploaded")

    def test_settings_saved_during_the_update_stay(self):
        self.settings(MODRINTH_PROJECTS="farm")
        self.install(self.modrinth.version("farm", "1.0", "01-01"))
        self.modrinth.version("lib", "1.0", "01-01")
        self.modrinth.version("farm", "1.1", "02-01", needs=["lib"])
        check = self.check()
        real = main.hybrids.PluginFolder._copied

        def slow_copy(folder, files):
            self.settings(MODRINTH_PROJECTS="farm,other")
            return real(folder, files)
        with mock.patch.object(main.hybrids.PluginFolder, "_copied", slow_copy):
            self.update(check)
        self.assertEqual(self.env()["MODRINTH_PROJECTS"], "farm,other,lib")

    def test_a_mod_turned_on_since_the_check_gets_what_it_needs_first(self):
        self.install(self.modrinth.version("farm", "1.0", "01-01"), off=True)
        self.modrinth.version("lib", "1.0", "01-01")
        self.modrinth.version("farm", "1.1", "02-01", needs=["lib"])
        check = self.check()
        os.rename(os.path.join(self.mods, "farm-1.0.jar.disabled"), os.path.join(self.mods, "farm-1.0.jar"))
        self.assertIn("mods it needs changed", self.update(check)["failed"][0]["reason"])
        self.assertEqual(self.files(), ["farm-1.0.jar"])
        self.update(self.check())
        self.assertEqual(self.files(), ["farm-1.1.jar", "lib-1.0.jar"])

    def test_a_needed_mod_removed_since_the_check(self):
        self.install(self.modrinth.version("farm", "1.0", "01-01"))
        self.install(self.modrinth.version("lib", "1.0", "01-01"))
        self.modrinth.version("lib", "1.1", "01-02")
        self.modrinth.version("farm", "1.1", "02-01", needs=["lib"])
        check = self.check()
        os.rename(os.path.join(self.mods, "lib-1.0.jar"), os.path.join(self.servers, "gone"))
        self.assertIn("mods it needs changed", self.update(check, "farm-1.0.jar")["failed"][0]["reason"])
        os.rename(os.path.join(self.servers, "gone"), os.path.join(self.mods, "lib-1.0.jar"))
        # Updating it is no reason to check again
        self.update(check, "lib-1.0.jar")
        self.assertEqual(self.update(check, "farm-1.0.jar")["failed"], [])

    def test_says_when_a_needed_mod_is_older_than_the_authors_name(self):
        self.install(self.modrinth.version("farm", "1.0", "01-01", needs=["lib"]))
        self.install(self.modrinth.version("lib", "1.0", "01-01"))
        self.modrinth.version("lib", "2.0", "01-05")
        self.modrinth.version("farm", "1.1", "02-01", needs=["lib"])["dependencies"][0]["version_id"] = "Vlib2.0"
        update = next(u for u in self.check()["updates"] if u["name"] == "Farm")
        self.assertEqual(update["newer"], [{"name": "Lib", "version": "2.0", "installed": "1.0", "can_update": True}])
        self.assertEqual((update["blocked"], update["needs"]), (None, []))

    def test_a_server_deleted_or_changed_during_the_downloads(self):
        self.install(self.modrinth.version("lithium", "1.0", "01-01"))
        self.modrinth.version("lithium", "1.1", "02-01")
        real = main.content_limits.stream_download_to_file
        for change in (lambda: self.settings(VERSION="1.21.4"), lambda: shutil.rmtree(self.path)):
            self.settings()
            check = self.check()
            plan = main._update_plans[self.path]

            async def download(*args, **kwargs):
                change()
                return await real(*args, **kwargs)
            with mock.patch.object(main.content_limits, "stream_download_to_file", download), self.modrinth.patch():
                job = {"failed": [], "done": 0}
                asyncio.run(main._run_mod_updates("alpha", self.path, plan, plan["updates"], [], job))
            self.assertEqual(job["error"], main.UPDATE_SETTINGS_CHANGED)
            self.assertTrue(check)
        self.assertEqual(self.snapshots, [])
        self.assertFalse(os.path.exists(self.path))

    def test_a_mod_turned_off_since_the_check_stays_off(self):
        self.install(self.modrinth.version("lithium", "1.0", "01-01"))
        self.modrinth.version("lithium", "1.1", "02-01")
        check = self.check()
        os.rename(os.path.join(self.mods, "lithium-1.0.jar"), os.path.join(self.mods, "lithium-1.0.jar.disabled"))
        self.assertEqual(len(main.get_mod_updates("alpha")["check"]["updates"]), 1)
        self.update(check)
        self.assertEqual(self.files(), ["lithium-1.1.jar.disabled"])

    def test_never_replaces_another_mods_file(self):
        self.install(self.modrinth.version("lithium", "1.0", "01-01"))
        self.modrinth.version("lithium", "1.1", "02-01")
        check = self.check()
        with open(os.path.join(self.mods, "lithium-1.1.jar.disabled"), "wb") as f:
            f.write(b"someone's")
        job = self.update(check)
        self.assertIn("already another file", job["failed"][0]["reason"])
        self.assertEqual(self.files(), ["lithium-1.0.jar", "lithium-1.1.jar.disabled"])

    def test_a_file_name_that_leads_elsewhere(self):
        self.install(self.modrinth.version("lithium", "1.0", "01-01"))
        new = self.modrinth.version("lithium", "1.1", "02-01")
        for name in ("../../evil.jar", "a\\b.jar", ".hidden.jar", "evil.sh"):
            new["files"][0]["filename"] = name
            with self.subTest(name):
                self.assertIn("name of its new file", self.one(self.check())["blocked"])

    def test_only_what_was_shown_can_be_installed(self):
        self.install(self.modrinth.version("lithium", "1.0", "01-01"))
        self.modrinth.version("lithium", "1.1", "02-01")
        first = self.check()
        second = self.check()
        for check_id, names in ((first["id"], ["lithium-1.0.jar"]), (second["id"], ["other.jar"]), (second["id"], [])):
            with self.assertRaises(HTTPException) as e:
                asyncio.run(main.apply_mod_updates("alpha", main.UpdateModsRequest(check_id=check_id, filenames=names)))
            self.assertEqual(e.exception.status_code, 409)
        self.settings(VERSION="1.21.4")
        self.assertIsNone(main.get_mod_updates("alpha")["check"])
        with self.assertRaises(HTTPException):
            self.update(second)

    def test_waits_for_nothing_else_to_happen_to_the_server(self):
        self.install(self.modrinth.version("lithium", "1.0", "01-01"))
        self.modrinth.version("lithium", "1.1", "02-01")
        check = self.check()
        with server_operations.operation(self.path, "start"):
            job = self.update(check)
        self.assertEqual(job["error"], "This server is already starting.")
        self.assertEqual(self.files(), ["lithium-1.0.jar"])
        # And it can be tried again
        self.assertEqual(self.update(check)["error"], None)

    def test_a_snapshot_that_fails_stops_the_update(self):
        self.install(self.modrinth.version("lithium", "1.0", "01-01"))
        self.modrinth.version("lithium", "1.1", "02-01")
        check = self.check()
        with mock.patch.object(main, "take_pre_update_snapshot", side_effect=HTTPException(507, "Couldn't take a snapshot")):
            self.assertEqual(self.update(check)["error"], "Couldn't take a snapshot")
        self.assertEqual(self.files(), ["lithium-1.0.jar"])

    @unittest.skipUnless(hasattr(os, "symlink"), "needs links")
    def test_a_mods_folder_that_leads_elsewhere(self):
        self.install(self.modrinth.version("lithium", "1.0", "01-01"))
        self.modrinth.version("lithium", "1.1", "02-01")
        check = self.check()
        elsewhere = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, elsewhere)
        shutil.copy(os.path.join(self.mods, "lithium-1.0.jar"), elsewhere)
        shutil.rmtree(self.mods)
        os.symlink(elsewhere, self.mods)
        with self.assertRaises(HTTPException):
            main.get_mod_updates("alpha")
        with self.modrinth.patch(), self.assertRaises(HTTPException):
            main._put_updates("alpha", self.path, main._update_plans[self.path], main._update_plans[self.path]["updates"], [], {"lithium-1.0.jar": __file__}, {"failed": []})
        self.assertEqual(os.listdir(elsewhere), ["lithium-1.0.jar"])
        self.assertTrue(check)


class CurseForgeUpdatesTest(Case):
    """Mods from CurseForge, which only Isopod's own records tell apart."""

    def setUp(self):
        super().setUp()
        with open(os.path.join(self.mods, "jei-1.jar"), "wb") as f:
            f.write(jar("jei", "1"))
        self.settings(CURSEFORGE_FILES="238222")
        main.save_instance_meta(self.path, {"curseforge_files": {"238222": {"slug": "jei", "name": "JEI", "file": "jei-1.jar", "mod_id": "jei"}}})
        self.new = self.cf_file(2, "jei-2.jar", jar("jei", "2"), needs=[111])
        self.lib = self.cf_file(3, "lib-1.jar", jar("lib", "1"))
        self.answers = {"238222": self.new, "111": self.lib}

    def cf_file(self, file_id, name, data, needs=()):
        self.modrinth.files[f"/cf/{name}"] = data
        return {"id": file_id, "fileName": name, "displayName": name[:-4].title(), "downloadUrl": f"https://cdn.modrinth.com/cf/{name}", "fileLength": len(data),
                "releaseType": 1, "fileDate": "2026-05-01T00:00:00Z", "hashes": [{"algo": 1, "value": sha1(data)}],
                "dependencies": [{"modId": n, "relationType": 3} for n in needs]}

    def check(self, key="key"):
        async def files(client, project_id, *_):
            answer = self.answers.get(project_id)
            return answer if isinstance(answer, list) else [answer] if answer else []

        async def required(client, project_id, *_):
            main.mod_metadata_cache["111"] = {"id": "111", "slug": "lib", "name": "Lib", "url": "https://www.curseforge.com/minecraft/mc-mods/lib"}
            return [str(d["modId"]) for d in (await files(client, project_id))[0]["dependencies"]]
        with mock.patch.object(main, "cf_matching_files", files), mock.patch.object(main, "cf_required_dependencies", required), \
                mock.patch.object(main, "cf_api_key", return_value=key):
            return super().check()

    def test_updates_a_mod_and_adds_what_it_needs(self):
        check = self.check()
        update = self.one(check)
        self.assertEqual((update["name"], update["latest"], update["provider"]), ("Jei", "Jei-2", "curseforge"))
        self.assertEqual([n["name"] for n in update["needs"]], ["Lib"])
        job = self.update(check)
        self.assertEqual((job["error"], job["failed"]), (None, []))
        self.assertEqual(self.files(), ["jei-2.jar", "lib-1.jar"])
        self.assertEqual(self.env()["CURSEFORGE_FILES"], "238222,111")
        records = main.cf_installed_files(self.path)
        self.assertEqual(records["238222"], {"slug": "jei", "name": "JEI", "file": "jei-2.jar", "mod_id": "jei", "date": "2026-05-01T00:00:00Z"})
        self.assertEqual(records["111"], {"slug": "lib", "name": "Lib", "file": "lib-1.jar", "mod_id": "lib", "date": "2026-05-01T00:00:00Z"})
        self.assertEqual(self.check()["updates"], [])

    def test_needs_nothing_thats_there_from_modrinth(self):
        self.install(self.modrinth.version("lib", "1.0", "01-01"))
        self.assertEqual(self.one(self.check())["needs"], [])

    def test_only_a_newer_file_is_an_update(self):
        # The installed one was the newest, and was taken down
        record = main.cf_installed_files(self.path)["238222"]
        for date, count in (("2026-06-01T00:00:00Z", 0), ("2026-04-01T00:00:00Z", 1)):
            main.save_instance_meta(self.path, {"curseforge_files": {"238222": {**record, "date": date}}})
            self.assertEqual(len(self.check()["updates"]), count)

    def test_a_newer_file_with_the_same_name(self):
        old = self.cf_file(1, "jei-1.jar", jar("jei", "1"))
        old["fileDate"] = "2026-01-01T00:00:00Z"
        new = self.cf_file(2, "jei-1.jar", jar("jei", "1b"))
        self.answers["238222"] = [new, old]
        check = self.check()
        self.assertEqual(self.one(check)["latest"], "Jei-1")
        self.assertEqual(self.update(check)["error"], None)
        self.assertEqual(self.check()["updates"], [])

    def test_why_a_mod_cant_be_checked(self):
        self.assertEqual(self.check(key="")["skipped"][0]["reason"], main.CF_KEY_MISSING)
        self.new["downloadUrl"] = None
        self.assertIn("CurseForge app", self.check()["skipped"][0]["reason"])
        self.answers = {}
        self.assertIn("no file", self.check()["skipped"][0]["reason"])


if __name__ == "__main__":
    unittest.main()
