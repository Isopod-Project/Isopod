"""Dashboard configuration, storage, and use of CurseForge API keys."""
import asyncio
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import HTTPException

from backend import curseforge_key as cf
from backend import main


class CurseForgeKeyTests(unittest.TestCase):
    def test_normalize(self):
        for raw in (" \nabc\n ", "'abc'", '"abc"', "`abc`", """  " 'abc' "  """):
            with self.subTest(raw=raw):
                self.assertEqual(cf.normalize(raw), "abc")
        for raw in ("$2a$10$xyz", """'abc" """.strip()):
            self.assertEqual(cf.normalize(raw), raw)

    def test_validate_format(self):
        for key in ("", "inner space", "a" * 201):
            with self.subTest(key=key), self.assertRaises(cf.CurseForgeKeyError):
                cf.validate_format(key)
        cf.validate_format("$2a$10$abcDEF123./")

    def test_check_sends_key_to_game_endpoint(self):
        requests = []

        def handler(request):
            requests.append(request)
            return httpx.Response(200)

        asyncio.run(cf.check("test-key", transport=httpx.MockTransport(handler)))
        request, = requests
        self.assertEqual(request.method, "GET")
        self.assertEqual(str(request.url), "https://api.curseforge.com/v1/games/432")
        self.assertEqual(request.headers["x-api-key"], "test-key")

    def test_check_rejected(self):
        for status in (401, 403):
            transport = httpx.MockTransport(lambda request: httpx.Response(status))
            with self.subTest(status=status), self.assertRaisesRegex(cf.CurseForgeKeyError, "rejected") as error:
                asyncio.run(cf.check("key", transport=transport))
            self.assertEqual(error.exception.status_code, 400)

    def test_check_server_error(self):
        transport = httpx.MockTransport(lambda request: httpx.Response(500))
        with self.assertRaises(cf.CurseForgeKeyError) as error:
            asyncio.run(cf.check("key", transport=transport))
        self.assertEqual(error.exception.status_code, 502)

    def test_check_connection_error(self):
        def handler(request):
            raise httpx.ConnectError("offline", request=request)

        with self.assertRaises(cf.CurseForgeKeyError) as error:
            asyncio.run(cf.check("key", transport=httpx.MockTransport(handler)))
        self.assertEqual(error.exception.status_code, 502)


class KeyStoreTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / "key.json"
        self.enterContext(patch.dict(os.environ, {}, clear=False))
        self.store = cf.KeyStore(str(self.path), "env-key")

    def test_precedence_and_restart(self):
        self.assertEqual(self.store.current(), "env-key")
        self.assertEqual(self.store.status()["source"], "environment")
        self.store.save("saved")
        self.assertEqual(self.store.current(), "saved")
        self.assertEqual(self.store.status()["source"], "saved")
        self.assertIs(self.store.status()["environment_key"], True)
        self.assertEqual(cf.KeyStore(str(self.path), "env-key").current(), "saved")
        self.store.remove()
        self.assertEqual(self.store.current(), "env-key")
        empty = cf.KeyStore(str(self.path), "")
        self.assertEqual(empty.current(), "")
        self.assertIs(empty.status()["configured"], False)
        self.assertIsNone(empty.status()["source"])

    def test_compose_environment(self):
        self.store.apply()
        self.assertEqual(os.environ["CF_API_KEY"], "env-key")
        self.store.save("dashboard-key")
        self.assertEqual(os.environ["CF_API_KEY"], "dashboard-key")
        self.store.remove()
        self.assertEqual(os.environ["CF_API_KEY"], "env-key")
        empty = cf.KeyStore(str(self.path), "")
        empty.save("dashboard-key")
        empty.remove()
        self.assertNotIn("CF_API_KEY", os.environ)

    @unittest.skipUnless(os.name == "posix", "requires POSIX file modes")
    def test_private_key_file(self):
        self.store.save("private-test-value")
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(json.loads(self.path.read_text()), {"key": "private-test-value"})
        self.assertNotIn("private-test-value", str(self.store.status()))

    def test_corrupt_file(self):
        self.path.write_text("invalid json")
        self.assertEqual(cf.KeyStore(str(self.path), "").current(), "")


class CurseForgeSettingsTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / "key.json"
        self.store = cf.KeyStore(str(self.path), "env-key")
        self.enterContext(patch.dict(os.environ, {}, clear=False))
        self.enterContext(patch.object(main, "SERVERS_DIR", folder))
        self.enterContext(patch.object(main, "cf_key_store", self.store))
        self.check = self.enterContext(patch.object(main.curseforge_key, "check", new_callable=AsyncMock))

    def put(self, key):
        return asyncio.run(main.save_curseforge_key(main.CurseForgeKeyRequest(key=key)))

    def test_put(self):
        status = self.put("  '$2a$10$good'  ")
        self.check.assert_awaited_once_with("$2a$10$good")
        self.assertEqual(status["source"], "saved")
        self.assertNotIn("$2a$10$good", str(status))
        self.assertEqual(main.cf_api_key(), "$2a$10$good")
        self.assertEqual(main.cf_api_headers()["x-api-key"], "$2a$10$good")

    def test_put_keeps_key_out_of_general_settings(self):
        self.put("private-test-value")
        self.assertFalse((Path(main.SERVERS_DIR) / "isopod_settings.json").exists())

    def test_rejected_put(self):
        message = "CurseForge rejected this key..."
        self.check.side_effect = cf.CurseForgeKeyError(message, 400)
        with self.assertRaises(HTTPException) as error:
            self.put("invalid")
        self.assertEqual(error.exception.status_code, 400)
        self.assertEqual(error.exception.detail, message)
        self.assertEqual(main.cf_api_key(), "env-key")
        self.assertFalse(self.path.exists())

    def test_empty_put(self):
        with self.assertRaises(HTTPException) as error:
            self.put("")
        self.assertEqual(error.exception.status_code, 400)
        self.check.assert_not_called()

    def test_delete(self):
        self.store.save("saved-key")
        self.assertEqual(main.remove_curseforge_key()["source"], "environment")
        self.assertEqual(main.cf_api_key(), "env-key")

    def test_get(self):
        self.store.save("private-test-value")
        status = main.get_curseforge_key_status()
        self.assertEqual(status, self.store.status())
        self.assertNotIn("private-test-value", str(status))
        self.assertNotIn("env-key", str(status))

    def test_status_errors(self):
        for status in (401, 403):
            with self.subTest(status=status):
                self.assertEqual(main.cf_status_error(status).detail, main.CF_KEY_REJECTED)
        self.assertEqual(main.cf_status_error(500, " for project 1").detail,
                         "CurseForge API returned 500 for project 1")

    def test_search_without_key(self):
        with patch.object(main, "cf_key_store", cf.KeyStore(str(self.path), "")):
            with self.assertRaises(HTTPException) as error:
                asyncio.run(main.search_curseforge(q="example"))
        self.assertEqual(error.exception.status_code, 503)
        self.assertEqual(error.exception.detail, main.CF_KEY_MISSING)
