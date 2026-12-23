"""What `latest` stands for on each kind of server (#371)."""
import asyncio
import json
import unittest
from unittest import mock

import httpx

from backend import main, server_versions

PAPER = "https://fill.papermc.io/v3/projects/paper"
FOLIA = "https://fill.papermc.io/v3/projects/folia"
PURPUR = "https://api.purpurmc.org/v2/purpur"
FORGE = "https://files.minecraftforge.net/net/minecraftforge/forge/promotions_slim.json"
NEOFORGE = "https://maven.neoforged.net/api/maven/versions/releases/net/neoforged/neoforge"


def builds(*channels):
    return [{"id": n, "channel": channel} for n, channel in enumerate(channels)]


class NewestVersionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(server_versions._known, clear=True))
        self.asked = []
        # The answers of 2026-12-22, shortened. The server image ran the versions expected here.
        self.answers = {
            PAPER: {"versions": {"26.4": ["26.4.1", "26.4", "26.4-rc-2"], "26.3": ["26.3", "26.3-rc-3"]}},
            f"{PAPER}/versions/26.4.1/builds": builds("ALPHA"),
            f"{PAPER}/versions/26.4/builds": builds("ALPHA", "ALPHA"),
            f"{PAPER}/versions/26.3/builds": builds("STABLE", "BETA", "ALPHA"),
            FOLIA: {"versions": {"26.3": ["26.3"]}},
            f"{FOLIA}/versions/26.3/builds": builds("STABLE"),
            PURPUR: {"metadata": {"current": "26.3"}, "versions": ["1.21.11", "26.3", "26.4.1"]},
            FORGE: {"promos": {"1.21.11-recommended": "61.2.6", "26.4.1-latest": "68.0.1", "26.4-latest": "67.0.8", "1.7.10_pre4-latest": "1"}},
            NEOFORGE: {"versions": ["21.1.77", "26.3.0.99", "26.3.0.119", "26.4.1.5-beta"]},
        }
        test = self

        async def get(client, url, **_):
            test.asked.append(url)
            answer = test.answers.get(url)
            if isinstance(answer, Exception):
                raise answer
            return httpx.Response(200 if answer is not None else 404, json=answer, request=httpx.Request("GET", url))
        self.enterContext(mock.patch.object(httpx.AsyncClient, "get", get))
        self.enterContext(mock.patch.object(main, "get_mc_versions", mock.AsyncMock(return_value={"latest": {"release": "26.4.1"}})))

    def real(self, server_type, version="latest"):
        return asyncio.run(main.real_mc_version(version, server_type))

    def test_each_server_software(self):
        for server_type, version in {"PAPER": "26.3", "FOLIA": "26.3", "PURPUR": "26.4.1", "FORGE": "26.4.1", "NEOFORGE": "26.3",
                                     "FABRIC": "26.4.1", "QUILT": "26.4.1", "VANILLA": "26.4.1", "MODRINTH": "26.4.1", None: "26.4.1"}.items():
            with self.subTest(server_type):
                self.assertEqual(self.real(server_type), version)

    def test_only_latest_is_looked_up(self):
        self.assertEqual((self.real("PAPER", "1.21.1"), self.real("PAPER", "SNAPSHOT"), self.real("paper", "LATEST")), ("1.21.1", "", "26.3"))
        self.assertEqual(self.asked.count(PAPER), 1)
        self.assertEqual(self.real("PAPER"), "26.3")
        self.assertEqual(self.asked.count(PAPER), 1)

    def test_neoforge_versions(self):
        for loader, minecraft in (("26.1.2.7", "26.1.2"), ("26.3.0.119", "26.3"), ("21.1.77", "1.21.1"), ("21.0.5", "1.21")):
            with self.subTest(loader):
                server_versions._known.clear()
                self.answers[NEOFORGE] = {"versions": ["20.4.1", loader]}
                self.assertEqual(self.real("NEOFORGE"), minecraft)

    def test_without_an_answer_minecrafts_newest_is_the_guess(self):
        for answer in (httpx.ConnectError("offline"), None, {}, [], {"versions": {}}, {"versions": {"1": [None]}}, {"versions": []}, {"promos": []}):
            for server_type, url in (("PAPER", PAPER), ("PURPUR", PURPUR), ("FORGE", FORGE), ("NEOFORGE", NEOFORGE)):
                with self.subTest(answer=answer, server_type=server_type):
                    server_versions._known.clear()
                    self.answers[url] = answer
                    self.assertEqual(self.real(server_type), "26.4.1")
                    # And isn't asked for at every request
                    asked = len(self.asked)
                    self.real(server_type)
                    self.assertEqual(len(self.asked), asked)

    def test_a_slow_answer_isnt_waited_for(self):
        async def never(client):
            await asyncio.Event().wait()
        with mock.patch.dict(server_versions._LOOKUPS, PAPER=never), mock.patch.object(server_versions, "TIMEOUT", 0.05):
            self.assertEqual(self.real("PAPER"), "26.4.1")

    def test_a_failure_doesnt_replace_an_answer_that_came_meanwhile(self):
        async def overlapping():
            fail, calls = asyncio.Event(), []

            async def lookup(client):
                calls.append(client)
                if len(calls) == 1:
                    await fail.wait()
                    raise httpx.ConnectError("offline")
                return "26.3"
            with mock.patch.dict(server_versions._LOOKUPS, PAPER=lookup):
                first = asyncio.create_task(server_versions.newest("PAPER"))
                await asyncio.sleep(0)
                second = await server_versions.newest("PAPER")
                fail.set()
                return second, await first, await server_versions.newest("PAPER")
        self.assertEqual(asyncio.run(overlapping()), ("26.3", "26.3", "26.3"))

    def test_an_old_answer_is_better_than_none(self):
        self.real("PAPER")
        self.answers[PAPER] = httpx.ConnectError("offline")
        version, _, stale = server_versions._known["PAPER"]
        server_versions._known["PAPER"] = version, 0.0, stale
        self.assertEqual(self.real("PAPER"), "26.3")
        # But not forever: Paper catches up with Minecraft
        server_versions._known["PAPER"] = version, 0.0, 0.0
        self.assertEqual(self.real("PAPER"), "26.4.1")

    def test_fabric_doesnt_run_quilt_mods(self):
        # The server image finds no file for a Quilt-only mod on Fabric; the other way round it does
        self.assertEqual(json.loads(main.modrinth_loader_filter("FABRIC")["loaders"]), ["fabric"])
        self.assertEqual(json.loads(main.modrinth_loader_filter("QUILT")["loaders"]), ["quilt", "fabric"])

    def test_the_check_uses_the_version_the_server_runs(self):
        asked = []

        async def get(client, url, params=None, **_):
            if "modrinth" not in url:
                return await answer(client, url)
            asked.append((url.split("/")[-2], params))
            fits = "26.3" in params["game_versions"] and url.split("/")[-2] == "fits"
            return httpx.Response(200, json=[{"id": "v"}] if fits else [], request=httpx.Request("GET", url))
        answer = httpx.AsyncClient.get
        with mock.patch.object(httpx.AsyncClient, "get", get):
            result = asyncio.run(main.check_mod_compatibility({"mc_version": "latest", "loader": "PAPER", "modrinth_ids": ["fits", "new"]}))
        self.assertEqual(result["mc_version"], "26.3")
        self.assertEqual(([m["id"] for m in result["compatible"]], [m["id"] for m in result["incompatible"]]), (["fits"], ["new"]))
        self.assertEqual({json.loads(p["game_versions"])[0] for _, p in asked}, {"26.3"})

    def test_a_modpack_without_a_known_loader_is_not_checked_for_one(self):
        self.assertEqual(main.modrinth_loader_filter("MODRINTH"), {})
        self.assertEqual(main.modrinth_loader_filter("VANILLA"), {})
        self.assertEqual(json.loads(main.modrinth_loader_filter("PAPER")["loaders"])[0], "paper")


if __name__ == "__main__":
    unittest.main()
