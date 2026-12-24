"""Mods that are .zip or .litemod files (#419)."""
import asyncio
import io
import json
import os
import tempfile
import unittest
import zipfile
from unittest import mock

import yaml
from fastapi import HTTPException, UploadFile

from backend import main, rollback

# As in the wild: a line break inside a text, which strict JSON doesn't allow
INFO = '[{"modid": "OldMod", "name": "Old Mod", "version": "1.4", "description": "First\nSecond"}]'
WRAPPED = json.dumps({"modListVersion": 2, "modList": [{"modid": "Wrapped", "name": "Wrapped Mod", "version": "2.0"}]})


def archive(entries: dict) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        for name, content in entries.items():
            z.writestr(name, content)
    return data.getvalue()


class ZipModTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = folder.name
        self.use("FORGE", "mods")
        for patch in (mock.patch.object(main, "get_instance_path", return_value=self.path),
                      mock.patch.object(main, "take_pre_update_snapshot"),
                      mock.patch.object(main, "docker_host_memory", return_value=None)):
            patch.start()
            self.addCleanup(patch.stop)

    def use(self, server_type, folder):
        self.mods = os.path.join(self.path, "data", folder)
        os.makedirs(self.mods, exist_ok=True)
        with open(os.path.join(self.path, "docker-compose.yml"), "w") as f:
            yaml.safe_dump({"services": {"mc": {"environment": {"TYPE": server_type, "VERSION": "1.4.7"}}}}, f)

    def put(self, name, data):
        with open(os.path.join(self.mods, name), "wb") as f:
            f.write(data)

    def listed(self):
        return {m["filename"]: m for m in asyncio.run(main.list_instance_mods("srv"))}

    def upload(self, name):
        return asyncio.run(main.upload_instance_mod("srv", UploadFile(io.BytesIO(archive({"mcmod.info": INFO})), filename=name)))

    def test_they_are_listed_with_what_mcmod_info_says(self):
        self.put("oldmod.zip", archive({"mcmod.info": INFO}))
        self.put("wrapped.zip.disabled", archive({"mcmod.info": WRAPPED}))
        self.put("Lite-Mod-1.2.litemod", archive({"a.class": ""}))
        mods = self.listed()
        self.assertEqual({f: (m["name"], m["version"], m["enabled"]) for f, m in mods.items()}, {
            "oldmod.zip": ("Old Mod", "1.4", True),
            "wrapped.zip.disabled": ("Wrapped Mod", "2.0", False),
            "Lite-Mod-1.2.litemod": ("Lite Mod", "1.2", True),
        })

    def test_a_name_that_starts_with_a_version_stays(self):
        self.put("[1.4.7]someCorev2.02.zip", archive({"a.class": ""}))
        mod, = self.listed().values()
        self.assertEqual((mod["name"], mod["version"]), ("[1.4.7]Somecorev2.02", "2.02"))

    def test_zips_that_are_no_mods_dont_break_the_list(self):
        self.put("mod.jar", archive({"mcmod.info": INFO}))
        self.put("broken.zip", b"not a zip")
        self.put("odd.zip", archive({"mcmod.info": "[7]"}))
        self.put("notes.txt", b"")
        self.assertEqual(set(self.listed()), {"mod.jar", "broken.zip", "odd.zip"})

    def test_turning_one_off_and_on_and_removing_it(self):
        self.put("oldmod.zip", archive({"mcmod.info": INFO}))
        for enabled, name in ((False, "oldmod.zip.disabled"), (True, "oldmod.zip")):
            before, = self.listed().values()
            main.toggle_instance_mod("srv", main.ToggleModRequest(filename=before["filename"], mod_id=before["id"], enabled=enabled))
            self.assertEqual(os.listdir(self.mods), [name])
        main.delete_instance_mod("srv", main.DeleteModRequest(filename="oldmod.zip", mod_id="OldMod"))
        self.assertEqual(os.listdir(self.mods), [])

    def test_adding_one(self):
        self.upload("oldmod.zip")
        self.upload("lite.litemod")
        self.assertEqual(set(self.listed()), {"oldmod.zip", "lite.litemod"})
        for name in ("readme.txt", "readme.txt.disabled"):
            with self.assertRaises(HTTPException):
                self.upload(name)

    def test_a_plugins_folder_only_has_jars(self):
        self.use("PAPER", "plugins")
        self.put("backup.zip", archive({"plugin.yml": "name: Copy"}))
        self.assertEqual(self.listed(), {})
        self.assertEqual(rollback.read_mods_dir(self.mods), {})
        with self.assertRaisesRegex(HTTPException, "Only .jar files"):
            self.upload("plugin.zip")

    def test_they_count_for_the_suggested_memory_and_for_rollbacks(self):
        self.put("oldmod.zip", archive({"mcmod.info": INFO}))
        self.put("off.zip.disabled", archive({"mcmod.info": WRAPPED}))
        with mock.patch.object(main.memory_advice, "suggest", return_value={}) as suggest:
            main.suggest_instance_memory("srv")
        self.assertEqual(suggest.call_args.args[0], 1)
        self.assertEqual({mod_id: (m["file"], m["enabled"]) for mod_id, m in rollback.read_mods_dir(self.mods).items()},
                         {"oldmod": ("oldmod.zip", True), "wrapped": ("off.zip.disabled", False)})


if __name__ == "__main__":
    unittest.main()
