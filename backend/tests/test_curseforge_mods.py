"""CurseForge mod file selection and dependency resolution (#52).

Run from the repo root: python -m unittest discover backend/tests
"""
import asyncio
import json
import unittest
from unittest import mock

import httpx

from backend import main, rollback


def cf_client(files_by_project, projects=None):
    """An httpx client whose CurseForge API serves files_by_project: project ID -> list of files,
    each optionally tagged with "_loader" (a modLoaderType) and "_version" (a game version)."""
    def handler(request: httpx.Request) -> httpx.Response:
        parts = request.url.path.split("/")
        if request.method == "POST" and request.url.path.endswith("/v1/mods"):
            ids = json.loads(request.content)["modIds"]
            return httpx.Response(200, json={"data": [{"id": i, "name": (projects or {}).get(i, f"Mod {i}")} for i in ids]})
        if parts[-1] == "files":
            loader = request.url.params.get("modLoaderType")
            version = request.url.params.get("gameVersion")
            files = [
                f for f in files_by_project.get(parts[-2], [])
                if (loader is None or str(f.get("_loader")) == loader)
                and (version is None or f.get("_version") == version)
            ]
            return httpx.Response(200, json={"data": files})
        return httpx.Response(404)
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def run(coro):
    return asyncio.run(coro)


class NewestFileTest(unittest.TestCase):
    def test_picks_newest_matching_file(self):
        files = {"1": [
            {"id": 10, "fileDate": "2024-01-01T00:00:00Z", "_loader": 4, "_version": "1.20.1"},
            {"id": 11, "fileDate": "2024-03-01T00:00:00Z", "_loader": 4, "_version": "1.20.1"},
            {"id": 12, "fileDate": "2024-05-01T00:00:00Z", "_loader": 1, "_version": "1.20.1"},
            {"id": 13, "fileDate": "2024-06-01T00:00:00Z", "_loader": 4, "_version": "1.21"},
        ]}

        async def go():
            async with cf_client(files) as client:
                return await main.cf_newest_file(client, "1", "1.20.1", "FABRIC")
        self.assertEqual(run(go())["id"], 11)

    def test_quilt_falls_back_to_fabric_files(self):
        files = {"1": [{"id": 10, "fileDate": "2024-01-01", "_loader": 4, "_version": "1.20.1"}]}

        async def go():
            async with cf_client(files) as client:
                return await main.cf_newest_file(client, "1", "1.20.1", "QUILT")
        self.assertEqual(run(go())["id"], 10)

    def test_skips_server_packs_and_returns_none_when_nothing_fits(self):
        files = {"1": [{"id": 10, "fileDate": "2024-01-01", "_loader": 1, "_version": "1.20.1", "isServerPack": True}]}

        async def go():
            async with cf_client(files) as client:
                return await main.cf_newest_file(client, "1", "1.20.1", "FORGE")
        self.assertIsNone(run(go()))


class CompatibilityTest(unittest.TestCase):
    """A mod nobody could check mustn't count as incompatible, because those get removed (#104)."""

    def check(self, answers):
        def handler(request):
            answer = answers[request.url.path.split("/")[3]]
            if isinstance(answer, Exception):
                raise answer
            return httpx.Response(answer[0], json=answer[1])
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        with mock.patch.object(main.httpx, "AsyncClient", return_value=client):
            result = run(main.check_mod_compatibility({
                "mc_version": "1.21", "loader": "FABRIC",
                "modrinth_ids": [i for i in answers if not i.isdigit()], "curseforge_ids": [i for i in answers if i.isdigit()]}))
        return {kind: [m["id"] for m in mods] for kind, mods in result.items() if kind != "mc_version"}

    def test_only_real_answers_decide(self):
        self.assertEqual(self.check({
            "sodium": (200, [{"id": "v"}]), "oldmod": (200, []), "gone": (404, {}),
            "limited": (429, {}), "down": (503, {}), "offline": httpx.ConnectError("no network"),
            "1": (200, {"data": [{"id": 1}]}), "2": (200, {"data": []}), "3": (403, {}), "4": httpx.ReadTimeout("slow"),
            "odd": (200, {}), "null": (200, None), "5": (200, {}), "6": (200, None),
        }), {"compatible": ["sodium", "1"], "incompatible": ["oldmod", "gone", "2"],
             "unchecked": ["limited", "down", "offline", "odd", "null", "3", "4", "5", "6"]})


class ModrinthSearchTest(unittest.TestCase):
    def search(self, handler):
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        with mock.patch.object(main.httpx, "AsyncClient", return_value=client):
            return run(main.search_modrinth(q="faithful", class_type="resourcepack"))

    def test_a_failure_isnt_an_empty_result(self):
        def offline(request):
            raise httpx.ConnectError("no network")
        for handler in (lambda r: httpx.Response(429, json={"error": "ratelimit"}), lambda r: httpx.Response(503, json={}),
                        lambda r: httpx.Response(200, text="<html>"), offline,
                        lambda r: httpx.Response(200, json={"error": "unavailable"}), lambda r: httpx.Response(200, json=None)):
            with self.assertRaises(main.HTTPException) as failed:
                self.search(handler)
            self.assertEqual(failed.exception.status_code, 502)
        self.assertEqual(self.search(lambda r: httpx.Response(200, json={"hits": []})), [])


class LatestVersionTest(unittest.TestCase):
    """Modrinth and CurseForge don't know "latest" as a version (#357). For servers that are up to date with Minecraft;
    test_server_versions.py has the others."""

    def setUp(self):
        self.enterContext(mock.patch.object(main.server_versions, "newest", mock.AsyncMock(return_value=None)))

    def asked(self, call, manifest=lambda: {"latest": {"release": "26.4.1", "snapshot": "26w50a"}, "versions": [{"id": "26.4.1"}]}, answer=None):
        """The requests that call makes to Modrinth and CurseForge."""
        requests = []

        def handler(request):
            if str(request.url) == main.VERSION_MANIFEST_URL:
                return httpx.Response(200, json=manifest())
            requests.append(request)
            return httpx.Response(200, json=answer or {"hits": [], "data": []})
        real = httpx.AsyncClient
        with mock.patch.object(main.httpx, "AsyncClient", side_effect=lambda **kw: real(transport=httpx.MockTransport(handler))), \
                mock.patch.object(main, "cached_versions", {"time": 0, "data": None}), \
                mock.patch.object(main, "cf_api_key", return_value="key"):
            run(call())
        return requests

    def test_searches_use_the_newest_release(self):
        for version, wanted in (("LATEST", "26.4.1"), ("latest", "26.4.1"), ("1.21.1", "1.21.1"), ("SNAPSHOT", None), ("", None), ("undefined", None)):
            with self.subTest(version):
                for kind in ("mod", "resourcepack"):
                    (request,) = self.asked(lambda: main.search_modrinth(q="x", mc_version=version, loader="PAPER", class_type=kind))
                    versions = [f for f in json.loads(request.url.params["facets"]) if f[0].startswith("versions:")]
                    self.assertEqual(versions, [[f"versions:{wanted}"]] if wanted else [])
                (request,) = self.asked(lambda: main.search_curseforge(q="x", mc_version=version))
                self.assertEqual(request.url.params.get("gameVersion"), wanted)

    def test_searches_without_a_version_when_the_newest_is_unknown(self):
        def offline():
            raise httpx.ConnectError("no network")
        for manifest in (offline, lambda: {}, lambda: None, lambda: {"latest": {"release": None}, "versions": [{"id": "x"}]}):
            (request,) = self.asked(lambda: main.search_modrinth(q="x", mc_version="latest"), manifest)
            self.assertNotIn("versions:", request.url.params["facets"])

    def test_dependencies_use_the_newest_release(self):
        first = self.asked(lambda: main.get_mod_dependencies("curseforge", "5", "LATEST", "FABRIC"))[0]
        self.assertEqual(first.url.params["gameVersion"], "26.4.1")
        first = self.asked(lambda: main.get_mod_dependencies("modrinth", "chunky", "LATEST", "PURPUR"))[0]
        self.assertEqual(json.loads(first.url.params["game_versions"]), ["26.4.1"])
        self.assertIn("purpur", json.loads(first.url.params["loaders"]))

    def test_a_bad_answer_isnt_kept_as_the_version_list(self):
        good = {"latest": {"release": "26.4.1"}, "versions": [{"id": "26.4.1"}]}
        answers = [httpx.Response(503, json=good), httpx.Response(200, json={"error": "x"}),
                   httpx.Response(200, json={**good, "versions": {"error": "x"}}), httpx.Response(200, json={**good, "versions": ["x"]}),
                   httpx.Response(200, json=good), httpx.Response(503, json={})]
        real = httpx.AsyncClient
        with mock.patch.object(main.httpx, "AsyncClient", side_effect=lambda **kw: real(transport=httpx.MockTransport(lambda r: answers.pop(0)))), \
                mock.patch.object(main, "cached_versions", {"time": 0, "data": None}):
            for _ in range(4):
                with self.assertRaises(main.HTTPException):
                    run(main.get_mc_versions())
            self.assertEqual(run(main.get_mc_versions()), good)
            main.cached_versions["time"] = 0
            self.assertEqual(run(main.get_mc_versions()), good)  # the old list is better than none
        self.assertEqual(answers, [])


class ClientOnlyTest(unittest.TestCase):
    def test_file_tagged_client_without_server_is_client_only(self):
        self.assertTrue(main.cf_file_is_client_only({"gameVersions": ["Client", "Fabric", "1.21.1"]}))

    def test_server_tag_or_no_tags_is_not_client_only(self):
        self.assertFalse(main.cf_file_is_client_only({"gameVersions": ["Client", "Server", "Fabric"]}))
        self.assertFalse(main.cf_file_is_client_only({"gameVersions": ["Fabric", "1.20.1"]}))

    def test_project_is_client_only_when_no_recent_file_targets_servers(self):
        client = {"gameVersions": ["Client", "1.21.1"]}
        untagged = {"gameVersions": ["1.12.2"]}
        server = {"gameVersions": ["Client", "Server", "1.21.1"]}
        self.assertTrue(main.cf_project_is_client_only({"latestFiles": [client, untagged]}))
        self.assertFalse(main.cf_project_is_client_only({"latestFiles": [client, server]}))
        self.assertFalse(main.cf_project_is_client_only({"latestFiles": [untagged]}))

    def test_newest_file_skips_client_only_files(self):
        files = {"1": [
            {"id": 10, "fileDate": "2024-01-01", "_loader": 4, "_version": "1.20.1"},
            {"id": 11, "fileDate": "2024-02-01", "_loader": 4, "_version": "1.20.1", "gameVersions": ["Client", "1.20.1"]},
        ]}

        async def go():
            async with cf_client(files) as client:
                return await main.cf_newest_file(client, "1", "1.20.1", "FABRIC")
        self.assertEqual(run(go())["id"], 10)


class RequiredDependenciesTest(unittest.TestCase):
    def test_follows_required_dependencies_only_once_each(self):
        def file(deps):
            return [{"id": 1, "fileDate": "2024", "_loader": 4, "_version": "1.20.1", "dependencies": deps}]
        files = {
            "100": file([{"modId": 200, "relationType": 3}, {"modId": 300, "relationType": 2}]),
            "200": file([{"modId": 400, "relationType": 3}, {"modId": 100, "relationType": 3}]),
            "400": file([]),
        }

        async def go():
            async with cf_client(files, {200: "Cloth Config", 400: "Architectury"}) as client:
                return await main.cf_required_dependencies(client, "100", "1.20.1", "FABRIC")
        self.assertEqual(run(go()), ["200", "400"])
        self.assertEqual(main.mod_metadata_cache["200"]["name"], "Cloth Config")


class ProjectForFileTest(unittest.TestCase):
    records = {"238222": {"file": "jei-1.20.1-forge-15.2.0.jar", "mod_id": "jei"}}

    def test_matches_recorded_file_even_when_disabled(self):
        self.assertEqual(rollback.project_for_file("jei-1.20.1-forge-15.2.0.jar.disabled", None, self.records), "238222")

    def test_matches_a_newer_file_by_jar_mod_id(self):
        self.assertEqual(rollback.project_for_file("jei-1.20.1-forge-15.3.0.jar", "jei", self.records), "238222")

    def test_a_recorded_file_without_a_version_keeps_its_id(self):
        self.assertEqual(rollback.project_for_file("jei-2.jar", "jei", {"238222": {"file": "jei.jar", "mod_id": "jei"}}), "238222")

    def test_unrelated_file_has_no_project(self):
        self.assertIsNone(rollback.project_for_file("create-0.5.jar", "create", self.records))


if __name__ == "__main__":
    unittest.main()
