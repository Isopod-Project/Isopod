"""Old versions of Modrinth mods are the server image's to replace (#392)."""
import json
import os
import tempfile
import unittest

from backend import image_mods


class HandOverTests(unittest.TestCase):
    def setUp(self):
        self.data = self.enterContext(tempfile.TemporaryDirectory())
        self.mods = os.path.join(self.data, "plugins")
        os.mkdir(self.mods)
        self.manifest = os.path.join(self.data, image_mods.MANIFEST)

    def files(self, *names):
        for old in os.listdir(self.mods):
            os.remove(os.path.join(self.mods, old))
        for name in names:
            open(os.path.join(self.mods, name), "w").close()

    def image_has(self, *files):
        with open(self.manifest, "w") as f:
            json.dump({"@type": "x", "files": list(files), "projects": ["kept"]}, f)

    def listed(self):
        with open(self.manifest) as f:
            return json.load(f)["files"]

    def hand_over(self, records, *enabled):
        return image_mods.hand_over(self.data, self.mods, records, enabled, lambda path: "letmedespawn")

    LMD = {"lmd": {"file": "LetMeDespawn-1.jar", "mod_id": "letmedespawn", "project": "AbCd1234", "sha1": image_mods.hashlib.sha1(b"", usedforsecurity=False).hexdigest()}}

    def test_a_recorded_file_that_is_on_goes_on_the_list(self):
        self.files("LetMeDespawn-1.jar", "mine.jar")
        self.assertEqual(self.hand_over(self.LMD, "lmd"), {})
        self.assertEqual(self.listed(), ["plugins/LetMeDespawn-1.jar"])
        self.image_has("plugins/other.jar")
        self.hand_over(self.LMD, "lmd")
        self.assertEqual(self.listed(), ["plugins/other.jar", "plugins/LetMeDespawn-1.jar"])

    def test_nothing_else_does(self):
        for files, records, enabled in ((["LetMeDespawn-1.jar.disabled"], self.LMD, ["lmd"]),   # Turned off
                                        (["LetMeDespawn-1.jar"], self.LMD, ["other"]),          # Not configured any more
                                        (["LetMeDespawn-9-fork.jar"], self.LMD, ["lmd"]),       # The user's own
                                        (["LetMeDespawn-1.jar"], {}, ["lmd"])):
            self.files(*files)
            self.hand_over(records, *enabled)
            self.assertFalse(os.path.exists(self.manifest), files)

    def test_the_user_s_own_file_under_the_same_name_does_not(self):
        self.files()
        with open(os.path.join(self.mods, "LetMeDespawn-1.jar"), "w") as f:
            f.write("mine")
        self.hand_over(self.LMD, "lmd")
        self.hand_over({"lmd": {**self.LMD["lmd"], "sha1": None}}, "lmd")
        self.assertFalse(os.path.exists(self.manifest))

    def test_a_file_changed_after_a_failed_start_comes_off_the_list(self):
        self.files("LetMeDespawn-1.jar", "x.jar")
        self.image_has("plugins/x.jar")
        self.hand_over(self.LMD, "lmd")
        with open(os.path.join(self.mods, "LetMeDespawn-1.jar"), "w") as f:
            f.write("mine")
        self.hand_over(self.LMD, "lmd")
        self.assertEqual(self.listed(), ["plugins/x.jar"])

    def test_a_huge_list_is_left_alone(self):
        self.files("LetMeDespawn-1.jar", "x.jar")
        self.image_has(*["plugins/x.jar"] * 100_000)
        with self.assertRaises(ValueError):
            self.hand_over(self.LMD, "lmd")
        self.image_has(*["plugins/x.jar"] * 1000)
        asked = []
        image_mods.hand_over(self.data, self.mods, self.LMD, ["lmd"], lambda path: asked.append(path))
        self.assertEqual((len(asked), self.listed()), (1, ["plugins/x.jar", "plugins/LetMeDespawn-1.jar"]))

    def test_a_version_the_image_got_is_known_after_it_was_off(self):
        self.files("LetMeDespawn-2.jar.disabled", "LetMeDespawn-9-fork.jar")
        self.image_has("plugins/LetMeDespawn-2.jar", "mods/x.jar", "plugins/gone.jar")
        replaced = self.hand_over(self.LMD, "other")
        self.assertEqual(replaced, {"lmd": {**self.LMD["lmd"], "file": "LetMeDespawn-2.jar", "sha1": None}})
        self.files("LetMeDespawn-2.jar", "LetMeDespawn-9-fork.jar")
        self.image_has()
        self.hand_over(replaced, "lmd")
        self.assertEqual(self.listed(), [])  # Not until Modrinth confirmed it
        replaced["lmd"]["sha1"] = self.LMD["lmd"]["sha1"]
        self.assertEqual(self.hand_over(replaced, "lmd"), {})
        self.assertEqual(self.listed(), ["plugins/LetMeDespawn-2.jar"])

    def test_both_versions_from_before(self):
        self.files("LetMeDespawn-1.jar", "LetMeDespawn-2.jar")
        self.image_has("plugins/LetMeDespawn-2.jar")
        self.assertEqual(self.hand_over(self.LMD, "lmd"), {})
        self.assertEqual(self.listed(), ["plugins/LetMeDespawn-2.jar", "plugins/LetMeDespawn-1.jar"])

    def test_a_list_it_cannot_read_is_left_alone(self):
        self.files("LetMeDespawn-1.jar")
        for text in ("[]", '{"files": 3}'):
            with open(self.manifest, "w") as f:
                f.write(text)
            self.assertEqual(self.hand_over(self.LMD, "lmd"), {})
            with open(self.manifest) as f:
                self.assertEqual(f.read(), text)


if __name__ == "__main__":
    unittest.main()
