"""Mod homepage URL validation for installed and disabled mods (#220).

Run from the repo root: python -m unittest backend/tests/test_mod_homepage.py
"""
import asyncio
import json
import os
import tempfile
import unittest
import zipfile
from unittest import mock

import yaml

from backend import main


def _write_jar(path: str, entries: dict) -> str:
    with zipfile.ZipFile(path, "w") as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return path


class ModHomepageUrlTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.instance_dir = self.tmp.name
        self.mods_dir = os.path.join(self.instance_dir, "data", "mods")
        os.makedirs(self.mods_dir, exist_ok=True)
        with open(os.path.join(self.instance_dir, "docker-compose.yml"), "w") as f:
            yaml.safe_dump({"services": {"mc": {"environment": ["TYPE=FABRIC"]}}}, f)

    def tearDown(self):
        self.tmp.cleanup()

    def test_safe_http_url_accepts_http_and_https_only(self):
        self.assertEqual(main.safe_http_url("https://example.com/mod"), "https://example.com/mod")
        self.assertEqual(main.safe_http_url("  http://example.org:8080/docs?a=1#top  "), "http://example.org:8080/docs?a=1#top")

        rejected = [
            None,
            "",
            "   ",
            123,
            "javascript:alert(1)",
            "JAVASCRIPT:alert(1)",
            "java\nscript:alert(1)",
            "data:text/html,<script>alert(1)</script>",
            "file:///etc/passwd",
            "vbscript:msgbox(1)",
            "ftp://example.com/mod.jar",
            "//evil.example.com/path",
            "/relative/path",
            "https://",
            "https:///missing-host",
            "https://example.com:99999/badport",
            "not a url",
        ]
        for value in rejected:
            self.assertIsNone(main.safe_http_url(value), f"Expected rejection for {value!r}")

    def test_parse_mod_jar_metadata_filters_unsupported_schemes_for_enabled_and_disabled_mods(self):
        enabled_bad = _write_jar(
            os.path.join(self.mods_dir, "bad-enabled.jar"),
            {
                "fabric.mod.json": json.dumps({
                    "id": "bad-enabled",
                    "name": "Bad Enabled",
                    "version": "1.0.0",
                    "contact": {"homepage": "javascript:alert(1)", "sources": "data:text/html,hi"},
                })
            },
        )
        disabled_bad = _write_jar(
            os.path.join(self.mods_dir, "bad-disabled.jar.disabled"),
            {
                "fabric.mod.json": json.dumps({
                    "id": "bad-disabled",
                    "name": "Bad Disabled",
                    "version": "1.0.0",
                    "contact": {"homepage": "file:///etc/passwd"},
                })
            },
        )
        disabled_fallback_sources = _write_jar(
            os.path.join(self.mods_dir, "sources-ok.jar.disabled"),
            {
                "fabric.mod.json": json.dumps({
                    "id": "sources-ok",
                    "name": "Sources OK",
                    "version": "1.0.0",
                    "contact": {"homepage": "javascript:void(0)", "sources": "https://github.com/example/mod"},
                })
            },
        )
        quilt_jar = _write_jar(
            os.path.join(self.mods_dir, "quilt-mod.jar"),
            {
                "quilt.mod.json": json.dumps({
                    "quilt_loader": {
                        "id": "quilt-mod",
                        "version": "2.0.0",
                        "metadata": {
                            "name": "Quilt Mod",
                            "contact": {"homepage": "https://example.com/quilt"},
                        },
                    }
                })
            },
        )
        forge_jar = _write_jar(
            os.path.join(self.mods_dir, "forge-mod.jar.disabled"),
            {
                "META-INF/mods.toml": 'modId="forge-mod"\ndisplayName="Forge Mod"\nversion="1.2"\ndisplayURL="javascript:alert(2)"\n',
            },
        )

        self.assertIsNone(main.parse_mod_jar_metadata(enabled_bad)["url"])
        self.assertIsNone(main.parse_mod_jar_metadata(disabled_bad)["url"])
        self.assertEqual(main.parse_mod_jar_metadata(disabled_fallback_sources)["url"], "https://github.com/example/mod")
        self.assertEqual(main.parse_mod_jar_metadata(quilt_jar)["url"], "https://example.com/quilt")
        self.assertIsNone(main.parse_mod_jar_metadata(forge_jar)["url"])

        with mock.patch.object(main, "get_instance_path", return_value=self.instance_dir), \
             mock.patch.object(main, "get_instance_mods_dir", return_value=self.mods_dir):
            listed = asyncio.run(main.list_instance_mods("srv1"))

        by_file = {m["filename"]: m for m in listed}
        self.assertIsNone(by_file["bad-enabled.jar"]["url"])
        self.assertTrue(by_file["bad-enabled.jar"]["enabled"])
        self.assertIsNone(by_file["bad-disabled.jar.disabled"]["url"])
        self.assertFalse(by_file["bad-disabled.jar.disabled"]["enabled"])
        self.assertEqual(by_file["sources-ok.jar.disabled"]["url"], "https://github.com/example/mod")
        self.assertFalse(by_file["sources-ok.jar.disabled"]["enabled"])
        self.assertEqual(by_file["quilt-mod.jar"]["url"], "https://example.com/quilt")
        self.assertIsNone(by_file["forge-mod.jar.disabled"]["url"])


if __name__ == "__main__":
    unittest.main()
