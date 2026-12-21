"""Instance icon upload validation, canonical PNG output and preservation on failure (#223).

Run from the repo root: python -m unittest backend/tests/test_icon_upload.py
"""
import io
import os
import tempfile
import unittest
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, PngImagePlugin

from backend import main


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

        with mock.patch.object(main, "MAX_ICON_UPLOAD_BYTES", 1024):
            res = self.upload(b"A" * 2048, filename="big.png")
        self.assertEqual(res.status_code, 413)
        with open(self.icon_path, "rb") as f:
            self.assertEqual(f.read(), prev_ui)

    def test_excessive_dimensions_are_rejected_before_pixel_decoding(self):
        small = _make_image_bytes("PNG", size=(64, 64), color=(1, 2, 3, 255))
        with mock.patch.object(main, "MAX_ICON_DIMENSION", 32):
            res = self.upload(small, filename="too-wide.png")
        self.assertEqual(res.status_code, 400)
        self.assertIn("dimensions", res.json()["detail"].lower())
        self.assertFalse(os.path.exists(self.icon_path))
        self.assertFalse(os.path.exists(self.mc_icon_path))


if __name__ == "__main__":
    unittest.main()
