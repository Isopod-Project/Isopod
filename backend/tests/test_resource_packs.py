"""Resource pack merging must not write outside its temp folder (zip slip, #257)."""
import os
import tempfile
import unittest
import zipfile

from backend import resource_packs


class MergeResourcePacksTests(unittest.TestCase):
    def merge(self, entries):
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        outside = os.path.join(folder, "outside")
        os.makedirs(outside)
        pack = os.path.join(folder, "pack.zip")
        with zipfile.ZipFile(pack, "w") as z:
            for name, data in entries(outside):
                z.writestr(name, data)
        bundle = os.path.join(folder, "bundle.zip")
        resource_packs.merge_resource_packs([pack], bundle)
        with zipfile.ZipFile(bundle) as z:
            return outside, set(z.namelist())

    def test_nested_pack_cannot_escape_with_dot_dot(self):
        outside, names = self.merge(lambda out: [
            ("pack/assets/minecraft/lang/en_us.json", "{}"),
            ("pack/assets/" + "../" * 40 + out.lstrip("/") + "/pwned.txt", "x"),
        ])
        self.assertEqual(os.listdir(outside), [])
        self.assertIn("assets/minecraft/lang/en_us.json", names)

    def test_nested_pack_cannot_escape_with_absolute_path(self):
        outside, _ = self.merge(lambda out: [
            ("pack/assets/minecraft/a.txt", "ok"),
            ("pack/" + out + "/pwned.txt", "x"),
        ])
        self.assertEqual(os.listdir(outside), [])


if __name__ == "__main__":
    unittest.main()
