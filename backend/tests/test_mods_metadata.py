import asyncio
import unittest
from unittest import mock

import httpx

from backend import main

VERSIONS = ["18w49a", "1.14", "1.20.1", "1.21.11"]


def answer(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("/search"):
        return httpx.Response(200, json={"hits": [{"project_id": "P7dR8mSH", "slug": "fabric-api", "title": "Fabric API",
                                                   "description": "", "versions": VERSIONS, "server_side": "optional"}]})
    if request.url.path.endswith("/version"):
        return httpx.Response(200, json=[{"dependencies": [{"project_id": "P7dR8mSH"}, {"project_id": "gone"}]}])
    return httpx.Response(200, json=[{
        "id": "P7dR8mSH", "slug": "fabric-api", "title": "Fabric API", "description": "", "game_versions": VERSIONS,
        "server_side": "optional",
    }])


class ModsMetadataTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(main.mod_metadata_cache, {}, clear=True))
        client = httpx.AsyncClient
        self.enterContext(mock.patch.object(main.httpx, "AsyncClient", lambda **_: client(transport=httpx.MockTransport(answer))))

    def test_a_packs_mods_have_all_their_minecraft_versions_and_no_made_up_latest_one(self):
        known, unknown = asyncio.run(main.get_mods_metadata(modrinth_modpack="some-pack"))
        self.assertEqual((known["name"], known["mc_versions"]), ("Fabric API", VERSIONS))
        self.assertTrue(unknown["unknown"])
        for meta in (known, unknown):
            self.assertNotIn("latest_version", meta)

    def test_a_search_before_it_doesnt_lose_the_minecraft_versions(self):
        asyncio.run(main.search_modrinth("fabric"))
        [known] = asyncio.run(main.get_mods_metadata(modrinth_ids="fabric-api"))
        self.assertEqual(known["mc_versions"], VERSIONS)


if __name__ == "__main__":
    unittest.main()
