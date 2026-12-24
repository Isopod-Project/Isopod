"""Instance icon upload validation, canonical PNG output and preservation on failure (#223).

Run from the repo root: python -m unittest backend/tests/test_icon_upload.py
"""
import io
import os
import struct
import tempfile
import threading
import unittest
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, PngImagePlugin

from backend import content_limits, main


def _make_image_bytes(fmt: str, size=(32, 32), color=(20, 120, 220), *, pnginfo=None) -> bytes:
    mode = "RGBA" if fmt in ("PNG", "WEBP") else "RGB"
    img = Image.new(mode, size, color)
    buf = io.BytesIO()
    kwargs = {"pnginfo": pnginfo} if pnginfo is not None else {}
    img.save(buf, format=fmt, **kwargs)
    return buf.getvalue()


def _make_app() -> FastAPI:
    app = FastAPI()
    app.post("/api/instances/{instance_id}/icon")(main.upload_icon)
    app.get("/api/instances/{instance_id}/icon")(main.get_icon)
    app.delete("/api/instances/{instance_id}/icon")(main.remove_icon)
    return app


class IconUploadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.instance_dir = self.tmp.name
        os.makedirs(os.path.join(self.instance_dir, "data"), exist_ok=True)
        self.icon_path = os.path.join(self.instance_dir, "icon.png")
        self.mc_icon_path = os.path.join(self.instance_dir, "data", "server-icon.png")
        self.client = TestClient(_make_app())
        p = mock.patch.object(main, "get_instance_path", return_value=self.instance_dir)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def upload(self, content: bytes, filename: str = "icon.png", content_type: str = "image/png"):
        return self.client.post(
            "/api/instances/srv1/icon",
            files={"file": (filename, content, content_type)},
        )

    def test_valid_jpeg_produces_canonical_64x64_png_for_both_targets_and_serves_nosniff(self):
        jpeg_bytes = _make_image_bytes("JPEG", size=(128, 96), color=(200, 40, 80))
        res = self.upload(jpeg_bytes, filename="photo.jpg", content_type="image/jpeg")
        self.assertEqual(res.status_code, 200)

        for target in (self.icon_path, self.mc_icon_path):
            self.assertTrue(os.path.exists(target))
            with open(target, "rb") as f:
                saved = f.read()
            self.assertTrue(saved.startswith(b"\x89PNG\r\n\x1a\n"))
            with Image.open(io.BytesIO(saved)) as img:
                self.assertEqual(img.format, "PNG")
                self.assertEqual(img.size, (64, 64))
                self.assertEqual(img.mode, "RGBA")

        get_res = self.client.get("/api/instances/srv1/icon")
        self.assertEqual(get_res.status_code, 200)
        self.assertEqual(get_res.headers["content-type"], "image/png")
        self.assertEqual(get_res.headers["x-content-type-options"], "nosniff")
        self.assertTrue(get_res.content.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_png_metadata_and_trailing_bytes_are_stripped_by_canonicalization(self):
        info = PngImagePlugin.PngInfo()
        info.add_text("Comment", "<script>alert(1)</script>")
        raw = _make_image_bytes("PNG", size=(16, 16), color=(10, 200, 30, 255), pnginfo=info) + b"TRAILING_PAYLOAD"
        res = self.upload(raw)
        self.assertEqual(res.status_code, 200)
        with open(self.icon_path, "rb") as f:
            saved = f.read()
        self.assertNotIn(b"TRAILING_PAYLOAD", saved)
        self.assertNotIn(b"<script>", saved)

    def test_invalid_uploads_fail_clearly_and_preserve_previous_icons(self):
        initial = _make_image_bytes("PNG", size=(64, 64), color=(10, 20, 30, 255))
        self.assertEqual(self.upload(initial).status_code, 200)
        with open(self.icon_path, "rb") as f:
            prev_ui = f.read()
        with open(self.mc_icon_path, "rb") as f:
            prev_mc = f.read()

        invalid_payloads = [
            (b"", "empty.png", "image/png", 400),
            (b"<html><body><script>alert(1)</script></body></html>", "evil.html", "text/html", 400),
            (b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', "icon.svg", "image/svg+xml", 400),
            (b"\x89PNG\r\n\x1a\n" + b"corrupt-truncated", "broken.png", "image/png", 400),
            (_make_image_bytes("TIFF", size=(16, 16), color=(1, 2, 3)), "icon.tiff", "image/tiff", 400),
        ]

        for payload, fname, ctype, expected_status in invalid_payloads:
            res = self.upload(payload, filename=fname, content_type=ctype)
            self.assertEqual(res.status_code, expected_status, fname)
            self.assertIsInstance(res.json().get("detail"), str)
            with open(self.icon_path, "rb") as f:
                self.assertEqual(f.read(), prev_ui, f"UI icon changed on {fname}")
            with open(self.mc_icon_path, "rb") as f:
                self.assertEqual(f.read(), prev_mc, f"MC icon changed on {fname}")

    def test_oversized_upload_is_rejected_without_replacing_existing_icon(self):
        initial = _make_image_bytes("PNG", size=(32, 32), color=(50, 60, 70, 255))
        self.assertEqual(self.upload(initial).status_code, 200)
        with open(self.icon_path, "rb") as f:
            prev_ui = f.read()

        with mock.patch.object(main.content_limits, "MAX_IMAGE_BYTES", 1024):
            res = self.upload(b"A" * 2048, filename="big.png")
        self.assertEqual(res.status_code, 413)
        with open(self.icon_path, "rb") as f:
            self.assertEqual(f.read(), prev_ui)

    def test_excessive_dimensions_are_rejected_before_pixel_decoding(self):
        small = _make_image_bytes("PNG", size=(64, 64), color=(1, 2, 3, 255))
        with mock.patch.object(main.content_limits, "MAX_IMAGE_DIMENSION", 32):
            res = self.upload(small, filename="too-wide.png")
        self.assertEqual(res.status_code, 400)
        self.assertIn("dimensions", res.json()["detail"].lower())
        self.assertFalse(os.path.exists(self.icon_path))
        self.assertFalse(os.path.exists(self.mc_icon_path))

    def test_allowed_image_decoders_enforced_and_valid_ico_canonicalizes(self):
        ico_bytes = _make_image_bytes("ICO", size=(32, 32), color=(40, 80, 120))
        real_open = Image.open
        seen_formats = []

        def spy_open(fp, *args, **kwargs):
            seen_formats.append(kwargs.get("formats"))
            return real_open(fp, *args, **kwargs)

        with mock.patch("PIL.Image.open", side_effect=spy_open):
            res = self.upload(ico_bytes, filename="favicon.ico", content_type="image/x-icon")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(seen_formats)
        for fmts in seen_formats:
            self.assertEqual(fmts, sorted(content_limits.ALLOWED_IMAGE_FORMATS))

    def test_ico_oversized_embedded_png_is_rejected_before_pillow_open(self):
        # Craft a 1-entry ICO whose directory says 32x32, but embedded PNG IHDR declares 8192x8192.
        fake_ihdr_png = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", 8192, 8192) + b"\x08\x06\x00\x00\x00\x00\x00\x00\x00"
        header = struct.pack("<HHH", 0, 1, 1)
        entry = struct.pack("<BBBBHHII", 32, 32, 0, 0, 1, 32, len(fake_ihdr_png), 6 + 16)
        crafted_ico = header + entry + fake_ihdr_png

        with mock.patch("PIL.Image.open", side_effect=AssertionError("Image.open must not run on oversized ICO")):
            res = self.upload(crafted_ico, filename="bomb.ico", content_type="image/x-icon")
        self.assertEqual(res.status_code, 400)
        self.assertIn("dimensions", res.json()["detail"].lower())

    def test_removing_the_icon_takes_both_files_and_can_be_repeated(self):
        self.assertEqual(self.upload(_make_image_bytes("PNG", size=(64, 64), color=(1, 2, 3))).status_code, 200)
        for _ in range(2):
            self.assertEqual(self.client.delete("/api/instances/srv1/icon").status_code, 200)
            self.assertFalse(os.path.exists(self.icon_path) or os.path.exists(self.mc_icon_path))
        self.assertEqual(self.client.get("/api/instances/srv1/icon").status_code, 404)

    def test_removing_during_an_upload_leaves_no_icon_behind(self):
        png = _make_image_bytes("PNG", size=(64, 64), color=(1, 2, 3))
        real_replace = os.replace
        removal = threading.Thread(target=main.remove_icon, args=("srv1",))

        def remove_after_first(src, dst):
            real_replace(src, dst)
            if os.path.normcase(dst) == os.path.normcase(self.icon_path):
                removal.start()
                removal.join(0.5)  # Without a lock, the removal finishes here

        with mock.patch("backend.main.os.replace", side_effect=remove_after_first):
            main.write_instance_icons(self.instance_dir, png)
        removal.join(10)
        self.assertFalse(removal.is_alive())
        self.assertFalse(os.path.exists(self.icon_path) or os.path.exists(self.mc_icon_path))

    def test_removing_a_linked_icon_keeps_what_it_points_to(self):
        outside = os.path.join(self.tmp.name, "outside.png")
        open(outside, "w").close()
        os.makedirs(os.path.dirname(self.mc_icon_path), exist_ok=True)
        os.symlink(outside, self.mc_icon_path)
        self.assertEqual(self.client.delete("/api/instances/srv1/icon").status_code, 200)
        self.assertTrue(os.path.exists(outside))
        self.assertFalse(os.path.lexists(self.mc_icon_path))

    def test_write_failure_preserves_both_prior_icon_files_and_leaves_no_temp_files(self):
        initial = _make_image_bytes("PNG", size=(32, 32), color=(11, 22, 33, 255))
        self.assertEqual(self.upload(initial).status_code, 200)
        with open(self.icon_path, "rb") as f:
            prev_ui = f.read()
        with open(self.mc_icon_path, "rb") as f:
            prev_mc = f.read()

        replacement = _make_image_bytes("PNG", size=(32, 32), color=(220, 10, 10, 255))
        real_replace = os.replace

        def fail_on_mc_replace(src, dst):
            if os.path.normcase(dst) == os.path.normcase(self.mc_icon_path):
                raise OSError("Simulated disk full replacing server-icon.png")
            return real_replace(src, dst)

        with mock.patch("backend.main.os.replace", side_effect=fail_on_mc_replace):
            with self.assertRaises(OSError):
                main.write_instance_icons(self.instance_dir, replacement)

        with open(self.icon_path, "rb") as f:
            self.assertEqual(f.read(), prev_ui)
        with open(self.mc_icon_path, "rb") as f:
            self.assertEqual(f.read(), prev_mc)
        self.assertEqual([n for n in os.listdir(self.instance_dir) if n.endswith(".part")], [])
        self.assertEqual([n for n in os.listdir(os.path.join(self.instance_dir, "data")) if n.endswith(".part")], [])


if __name__ == "__main__":
    unittest.main()
