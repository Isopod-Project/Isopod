import os
import subprocess
import tempfile
import unittest
from unittest import mock

from backend import main


class CrashReportTests(unittest.TestCase):
    def test_the_last_log_lines_have_no_colour_codes(self):
        with tempfile.TemporaryDirectory() as path:
            os.makedirs(os.path.join(path, "data"))
            logs = subprocess.CompletedProcess([], 0, "\x1b[0;39m[main/ERROR]: \x1b[31;1mboom\x1b[m [1m]\n", "")
            with mock.patch.object(main, "get_instance_path", return_value=path), \
                    mock.patch.object(main, "get_instance_mods_dir", return_value=os.path.join(path, "data", "mods")), \
                    mock.patch.object(main.subprocess, "run", return_value=logs):
                self.assertEqual(main.get_crash_report("srv"), {"report": None, "log_tail": "[main/ERROR]: boom [1m]\n", "rollback": None, "manual_downloads": []})


if __name__ == "__main__":
    unittest.main()
