"""Opt-in check that the server image installs a Modrinth pack's server-overrides (#241).

Isopod leaves that to the installer in the image, so run this when the image's version changes:
    ISOPOD_TEST_DOCKER=1 python -m unittest -v backend.tests.live_pack_overrides
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile

from backend import server_hardening

INSTALL = """
for version in 1 2; do
  mc-image-helper install-modrinth-modpack --project=/packs/$version.mrpack --output-directory=/out >&2 || exit 1
  cd /out/config; for file in *; do echo "$version $file $(cat "$file")"; done
done
"""


def write_pack(path: Path, version: str, files: dict) -> None:
    index = {"formatVersion": 1, "game": "minecraft", "versionId": version, "name": "Isopod test", "files": [],
             "dependencies": {"minecraft": "1.21.1", "fabric-loader": "0.16.10"}}
    with zipfile.ZipFile(path, "w") as pack:
        pack.writestr("modrinth.index.json", json.dumps(index))
        for name, text in files.items():
            pack.writestr(name, text)


@unittest.skipUnless(os.getenv("ISOPOD_TEST_DOCKER") == "1", "Set ISOPOD_TEST_DOCKER=1")
class LivePackOverrides(unittest.TestCase):
    def test_server_overrides_win_on_install_and_update(self):
        packs = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="isopod-packs-")))
        os.chmod(packs, 0o755)
        write_pack(packs / "1.mrpack", "1", {
            "overrides/config/both": "client1", "overrides/config/shared": "shared1",
            "server-overrides/config/both": "server1", "server-overrides/config/dropped": "server1",
            "client-overrides/config/never": "client1"})
        write_pack(packs / "2.mrpack", "2", {
            "overrides/config/both": "client2", "overrides/config/shared": "shared2",
            "server-overrides/config/both": "server2", "server-overrides/config/added": "server2"})
        done = subprocess.run(
            ["docker", "run", "--rm", "--tmpfs", "/out:mode=1777", "-v", f"{packs}:/packs:ro", "--entrypoint", "bash",
             server_hardening.java_image("java21"), "-c", INSTALL],
            capture_output=True, text=True, timeout=600)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        self.assertEqual(done.stdout.split("\n")[:-1], [
            "1 both server1", "1 dropped server1", "1 shared shared1",
            "2 added server2", "2 both server2", "2 shared shared2"])


if __name__ == "__main__":
    unittest.main()
