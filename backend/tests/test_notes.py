"""A server's notes, and that they stay with it (#53)."""
import asyncio
import io
import os
import zipfile
from unittest import mock

from fastapi import HTTPException, UploadFile

from backend import exports, main, notes
from backend.tests.test_exports import ExportCase

TEXT = "# Café\n- [ ] Forward the port\r\n"
READ_BACK = "# Café\n- [ ] Forward the port\n"


class NotesTests(ExportCase):
    def save(self, text, revision=""):
        return main.save_notes("one", main.NotesRequest(text=text, revision=revision))["revision"]

    def refused(self, status, call, *args):
        with self.assertRaises(HTTPException) as caught:
            call(*args)
        self.assertEqual(caught.exception.status_code, status)

    def test_none_yet_then_saved(self):
        self.assertEqual(main.get_notes("one"), {"text": "", "revision": ""})
        revision = self.save(TEXT)
        self.assertEqual(main.get_notes("one"), {"text": READ_BACK, "revision": revision})
        self.assertTrue(os.path.isfile(os.path.join(self.path, "notes.md")))
        empty = self.save("", revision)
        self.assertNotEqual(empty, "")
        self.assertEqual(main.get_notes("one"), {"text": "", "revision": empty})

    def test_notes_changed_elsewhere_arent_overwritten(self):
        first = self.save("one")
        self.save("two", first)
        self.refused(409, self.save, "three", first)
        self.refused(409, self.save, "three", "")
        self.assertEqual(main.get_notes("one")["text"], "two")

    def test_saving_the_same_again_is_fine(self):
        first = self.save("one")
        second = self.save("two", first)
        self.assertEqual(self.save("two", first), second)

    def test_too_long_or_unreadable(self):
        self.save("x" * notes.MAX_LENGTH)
        self.refused(413, self.save, "x" * (notes.MAX_LENGTH + 1))
        self.write("notes.md", "x" * (notes.MAX_LENGTH + 1))
        self.refused(413, main.get_notes, "one")
        with open(os.path.join(self.path, "notes.md"), "wb") as f:
            f.write(b"\xff\xfe")
        self.refused(500, main.get_notes, "one")
        self.refused(404, main.get_notes, "other")

    def test_characters_that_cant_be_written(self):
        self.refused(500, self.save, "\ud800")
        self.assertEqual(main.get_notes("one")["text"], "")

    def test_a_duplicate_has_them(self):
        self.save(TEXT)
        copy = main.duplicate_instance("one", main.DuplicateInstanceRequest(name="Two"))["id"]
        self.assertEqual(main.get_notes(copy)["text"], READ_BACK)

    def test_an_export_has_them_and_an_import_keeps_them(self):
        self.save(TEXT)
        file = asyncio.run(main.prepare_export(mock.Mock(is_disconnected=mock.AsyncMock(return_value=False)), self.path, exports.Parts()))
        data = file.read()
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertEqual(archive.read("notes.md").decode(), TEXT)
        result = asyncio.run(main.import_instance(UploadFile(io.BytesIO(data), filename="one.zip"), name="Three", port=None, difficulty=None, gamemode=None, seed=None, level_type=None,
            generate_structures=None, memory=None, group=None, eula_accepted="true"))
        self.assertEqual(main.get_notes(result["id"])["text"], READ_BACK)
