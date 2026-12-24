import os
import tempfile
import time
import unittest
from unittest import mock

from backend import main, manual_downloads

PAGE = "https://www.curseforge.com/minecraft/mc-mods/not-enough-patterns/download/10043153"
TABLE = f"""Mod                  Version Name                      Filename              Download page
Not Enough Patterns  Not Enough Patterns 1.21.1-0.9.0  nep-1.21.1-0.9.0.jar  {PAGE}
"""


class ManualDownloadTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = folder.name
        self.data = os.path.join(self.path, "data")
        os.makedirs(self.data)
        self.list = os.path.join(self.data, manual_downloads.LIST_NAME)

    def write(self, text=TABLE, at=None):
        with open(self.list, "w") as f:
            f.write(text)
        at = at or time.time()
        os.utime(self.list, (at, at))
        return at

    def test_the_installers_table(self):
        self.assertEqual(manual_downloads.parse(TABLE),
                         [{"name": "Not Enough Patterns", "file": "nep-1.21.1-0.9.0.jar", "url": PAGE}])

    def test_rows_that_cannot_be_a_curseforge_mod_are_left_out(self):
        for file, url in (("a.jar", "javascript:alert(1)"), ("a.jar", "https://example.com/a"), ("a.exe", PAGE), ("../a.jar", PAGE),
                          ("a.jar", "https://www.curseforge.com.example.com/a")):
            self.assertEqual(manual_downloads.parse(f"A  A 1  {file}  {url}"), [], (file, url))

    def test_only_the_list_of_this_crash_counts(self):
        at = self.write()
        self.assertEqual([m["added"] for m in manual_downloads.needed(self.path, at + 2)], [False])
        self.assertEqual(manual_downloads.needed(self.path, at + 3600), [])
        self.assertEqual(manual_downloads.needed(self.path, None), [])
        os.remove(self.list)
        self.assertEqual(manual_downloads.needed(self.path, at), [])

    def test_files_that_were_added(self):
        at = self.write()
        for folder in ("downloads", "downloads/mods"):
            file = os.path.join(self.data, folder, "nep-1.21.1-0.9.0.jar")
            os.makedirs(os.path.dirname(file), exist_ok=True)
            open(file, "w").close()
            self.assertTrue(manual_downloads.needed(self.path, at)[0]["added"], folder)
            os.remove(file)

    def test_a_link_out_of_the_server_is_not_followed(self):
        with tempfile.TemporaryDirectory() as outside:
            for name in ("nep-1.21.1-0.9.0.jar", "list.txt"):
                with open(os.path.join(outside, name), "w") as f:
                    f.write(TABLE)
            at = self.write()
            os.symlink(outside, os.path.join(self.data, "downloads"))
            self.assertFalse(manual_downloads.needed(self.path, at)[0]["added"])
            self.assertFalse(manual_downloads.set_folder({"TYPE": "AUTO_CURSEFORGE"}, self.path))
            os.remove(self.list)
            os.symlink(os.path.join(outside, "list.txt"), self.list)
            self.assertEqual(manual_downloads.needed(self.path, os.stat(self.list).st_mtime), [])

    def test_the_installer_is_told_about_the_folder_while_it_exists(self):
        for as_list in (False, True):
            env = {"TYPE": "AUTO_CURSEFORGE", "CF_SLUG": "pack"}
            service = {"environment": [f"{k}={v}" for k, v in env.items()] if as_list else dict(env)}
            config = {"services": {"mc": service}}
            self.assertFalse(main.set_downloads_folder(config, self.path))
            os.mkdir(os.path.join(self.data, "downloads"))
            self.assertTrue(main.set_downloads_folder(config, self.path))
            self.assertIsInstance(service["environment"], list if as_list else dict)
            self.assertEqual(main.env_as_dict(service["environment"]), {**env, "CF_DOWNLOADS_REPO": "/data/downloads"})
            self.assertFalse(main.set_downloads_folder(config, self.path))
            os.rmdir(os.path.join(self.data, "downloads"))
            self.assertTrue(main.set_downloads_folder(config, self.path))
            self.assertEqual(main.env_as_dict(service["environment"]), env)

    def test_other_servers_and_a_folder_the_user_chose_are_left_alone(self):
        os.mkdir(os.path.join(self.data, "downloads"))
        for env in ({"TYPE": "FABRIC"}, {"TYPE": "AUTO_CURSEFORGE", "CF_DOWNLOADS_REPO": "/data/mine"}):
            before = dict(env)
            self.assertFalse(manual_downloads.set_folder(env, self.path))
            self.assertEqual(env, before)

    def test_the_crash_report_lists_them(self):
        at = self.write()
        with mock.patch.object(main, "get_instance_path", return_value=self.path), \
                mock.patch.object(main, "get_instance_mods_dir", return_value=os.path.join(self.data, "mods")), \
                mock.patch.object(main, "get_instance_meta", return_value={"last_crash": {"time": at}}), \
                mock.patch.object(main.subprocess, "run", side_effect=OSError("no docker")):
            self.assertEqual(main.get_crash_report("srv")["manual_downloads"],
                             [{"name": "Not Enough Patterns", "file": "nep-1.21.1-0.9.0.jar", "url": PAGE, "added": False}])

    def test_the_status_counts_what_is_still_missing(self):
        at = self.write(TABLE + f"Other  Other 1  other.jar  {PAGE}\n")
        crash = {"state": "halted", "time": at}
        with mock.patch.object(main, "get_instance_path", return_value=self.path), \
                mock.patch.object(main, "instance_containers", return_value=[]), \
                mock.patch.object(main, "current_crash_state", side_effect=lambda *a: dict(crash)):
            def missing():
                return main.read_instance_status("srv")["crash"].get("manual_downloads")
            self.assertEqual(missing(), 2)
            os.mkdir(os.path.join(self.data, "downloads"))
            for left, name in ((1, "other.jar"), (0, "nep-1.21.1-0.9.0.jar")):
                open(os.path.join(self.data, "downloads", name), "w").close()
                self.assertEqual(missing(), left)
            crash["state"] = "recovered"
            self.assertIsNone(missing())


if __name__ == "__main__":
    unittest.main()
