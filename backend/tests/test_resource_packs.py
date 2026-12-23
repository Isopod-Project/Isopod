"""Resource packs are merged without writing outside the temp folder (zip slip, #257, #219). Offline, with small made-up packs."""
import json
import os
import stat
import tempfile
import unittest
import zipfile

from backend import content_limits, resource_packs

PACK = {"pack.mcmeta": "{}", "assets/minecraft/lang/en_us.json": "{}"}


def in_folder(files: dict, folder: str = "My Pack") -> dict:
    return {f"{folder}/{name}": data for name, data in files.items()}


class MergeResourcePacksTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = os.path.realpath(temp.name)
        # Everything the merge may write to, except the bundle, is in "tmp"
        for name in ("tmp", "outside"):
            os.makedirs(os.path.join(self.folder, name))
        with open(os.path.join(self.folder, "outside", "keep.txt"), "w") as f:
            f.write("mine")
        tempdir = tempfile.tempdir
        tempfile.tempdir = os.path.join(self.folder, "tmp")
        self.addCleanup(setattr, tempfile, "tempdir", tempdir)

    def files(self) -> dict:
        found = {}
        for root, folders, files in os.walk(self.folder):
            for name in folders + files:
                path = os.path.join(root, name)
                found[os.path.relpath(path, self.folder).replace(os.sep, "/")] = open(path, "rb").read() if name in files else None
        return found

    def merge(self, *packs) -> dict:
        paths = []
        for i, entries in enumerate(packs):
            paths.append(os.path.join(self.folder, f"pack{i}.zip"))
            with zipfile.ZipFile(paths[-1], "w") as z:
                for name, data in entries.items():
                    # Set afterwards, because ZipInfo itself changes backslashes on Windows
                    info = zipfile.ZipInfo("x")
                    info.filename = name
                    if data is None:
                        info.external_attr = (stat.S_IFLNK | 0o777) << 16
                    z.writestr(info, data if data is not None else "../../outside")
        self.before = self.files()
        bundle = os.path.join(self.folder, "bundle.zip")
        resource_packs.merge_resource_packs(paths, bundle)
        with zipfile.ZipFile(bundle) as z:
            merged = {name: z.read(name).decode() for name in z.namelist()}
        os.remove(bundle)
        self.assertEqual(self.files(), self.before, "only the bundle is new")
        return merged

    def test_ordinary_packs_are_merged(self):
        for what, pack in (("at the top", PACK), ("in a folder", in_folder(PACK)), ("in two folders", in_folder(in_folder(PACK), "a")),
                           ("pack.mcmeta next to the folder", {"pack.mcmeta": "{}", **in_folder({"assets/minecraft/lang/en_us.json": "{}"})}),
                           ("with folder entries", {"assets/": "", "./": "", **PACK}),
                           ("in a folder next to an empty assets folder", {"assets/": "", **in_folder(PACK)}),
                           ("zipped on a Mac", {"__MACOSX/My Pack/assets/minecraft/lang/._en_us.json": "x", "__MACOSX/._pack.mcmeta": "x", **in_folder(PACK)}),
                           ("zipped on a Mac without a folder", {"__MACOSX/assets/._minecraft": "x", **PACK}),
                           ("with other files next to the folder", {"readme.txt": "x", "Old/pack.mcmeta": "old", **in_folder(PACK)}),
                           ("zipped on Windows", {"My Pack\\assets\\": "", **{f"My Pack/{name}".replace("/", "\\"): data for name, data in PACK.items()}}),
                           ("with more than one pack.mcmeta outside", {"Old/pack.mcmeta": "old", "pack.mcmeta": "{}", "z/pack.mcmeta": "old",
                                                                       **in_folder({"assets/minecraft/lang/en_us.json": "{}"})}),
                           ("next to a folder with other assets", {**in_folder({"assets/minecraft/lang/en_us.json": "{}"}, "First"), "pack.mcmeta": "{}",
                                                                   **in_folder({"assets/other.txt": "x"}, "A second")})):
            with self.subTest(what):
                self.assertEqual(self.merge(pack), PACK)

    def test_the_first_pack_wins(self):
        merged = self.merge({**PACK, "assets/a.txt": "first"}, in_folder({"assets/a.txt": "second", "assets/b.txt": "second"}))
        self.assertEqual((merged["assets/a.txt"], merged["assets/b.txt"]), ("first", "second"))

    def test_a_pack_with_overlays_keeps_its_main_files(self):
        pack = {"overlay_42/assets/minecraft/a.txt": "new", **PACK}
        only_overlays = {"overlay_42/assets/minecraft/a.txt": "new",
                         "pack.mcmeta": json.dumps({"pack": {}, "overlays": {"entries": [{"formats": 42, "directory": "overlay_42"}]}})}
        for expected in (pack, only_overlays):
            with self.subTest(expected):
                self.assertEqual(self.merge(expected), expected)
                self.assertEqual(self.merge(in_folder(expected)), expected)
        outside = {f"My Pack/{name}" if "/" in name else name: data for name, data in only_overlays.items()}
        self.assertEqual(self.merge(outside), only_overlays)

    def test_a_pack_mcmeta_that_cannot_be_read_does_not_matter(self):
        for text in ("not json", "[]", '{"overlays": 1}', '{"overlays": {"entries": [1]}}'):
            pack = {"pack.mcmeta": text, "assets/a.txt": "x"}
            self.assertEqual(self.merge(pack), pack)
            self.assertEqual(self.merge({"pack.mcmeta": text, "My Pack/assets/a.txt": "x"}), pack)

    def test_an_entry_that_leaves_the_folder_refuses_the_pack_before_anything_is_written(self):
        outside = os.path.join(self.folder, "outside").replace(os.sep, "/")
        up = "../" * 40 + outside.split(":")[-1].lstrip("/")
        unsafe = (f"{up}/new.txt", f"{outside}/new.txt", "../outside/keep.txt", "../outside/new/", "assets/../../../outside/keep.txt",
                  "..\\outside\\keep.txt", "C:/new.txt", "C:\\new.txt", "//server/share/new.txt", "..", f"{up}/pack.mcmeta", "assets/a\0b.txt")
        written = []
        extract, makedirs = content_limits.extract_zip_member, os.makedirs
        self.addCleanup(setattr, content_limits, "extract_zip_member", extract)
        self.addCleanup(setattr, os, "makedirs", makedirs)
        content_limits.extract_zip_member = lambda zf, info, target, *a: written.append(target) or extract(zf, info, target, *a)
        os.makedirs = lambda path, *a, **k: written.append(path) or makedirs(path, *a, **k)
        for name in unsafe:
            variants = {"at the top": {**PACK, name: "x"}, "in a folder": {**in_folder(PACK), f"My Pack/{name}": "x"},
                        "next to the folder": {**in_folder(PACK), name: "x"}}
            if name.startswith(".."):
                variants["below assets"] = {**in_folder(PACK), f"My Pack/assets/{name}": "x"}
            for variant, pack in variants.items():
                with self.subTest(name=name, variant=variant):
                    with self.assertRaisesRegex(resource_packs.PackError, "unsafe path"):
                        self.merge(pack)
                    self.assertEqual(written, [])
                    self.assertEqual(self.files(), self.before)

    def test_links_refuse_the_pack(self):
        for pack in ({**PACK, "assets/link": None}, {**in_folder(PACK), "My Pack/assets/link": None}):
            with self.assertRaisesRegex(resource_packs.PackError, "symbolic link"):
                self.merge(pack)
            self.assertEqual(self.files(), self.before)


if __name__ == "__main__":
    unittest.main()
