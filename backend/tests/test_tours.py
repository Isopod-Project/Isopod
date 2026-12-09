"""Dashboard tour state (#302)."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend import tours


class TourTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, tours.TOURS_FILE)
        self.store = tours.TourStore(self.path)
        self.empty = {"seen": [], "last_version": None}

    def test_missing_file(self):
        self.assertEqual(self.store.load(), self.empty)

    def test_corrupt_file(self):
        for content in ("{", "[]", '{"seen":42,"last_version":null}'):
            with self.subTest(content=content):
                Path(self.path).write_text(content)
                self.assertEqual(self.store.load(), self.empty)

    def test_invalid_stored_values(self):
        Path(self.path).write_text(json.dumps({"seen": ["intro", {}, "BAD"], "last_version": "bad"}))
        self.assertEqual(self.store.load(), {"seen": ["intro"], "last_version": None})

    def test_mark_existing_install(self):
        self.store.mark_existing_install(False)
        self.assertFalse(os.path.exists(self.path))
        self.store.mark_existing_install(True)
        self.assertEqual(self.store.load(), {"seen": [], "last_version": tours.PRE_TOURS_VERSION})
        state = self.store.update(["intro"], "v1.0.0")
        self.store.mark_existing_install(True)
        self.assertEqual(self.store.load(), state)

    def test_update_preserves_order_and_persists(self):
        self.store.update(["first", "second"], "1.0.0")
        state = self.store.update(["second", "third", "third"], None)
        self.assertEqual(state, {"seen": ["first", "second", "third"], "last_version": "1.0.0"})
        self.assertEqual(tours.TourStore(self.path).load(), state)

    def test_update_rejects_invalid_values(self):
        for ids, version in [(["BAD"], None), ([], "bad"), ([], "1.0.0-" + "x" * 27),
                             (["intro"] * (tours.MAX_SEEN + 1), None)]:
            with self.subTest(version=version, count=len(ids)):
                with self.assertRaises(HTTPException) as error:
                    self.store.update(ids, version)
                self.assertEqual(error.exception.status_code, 400)
                self.assertFalse(os.path.exists(self.path))

    def test_update_keeps_last_max_seen(self):
        ids = [str(i) for i in range(tours.MAX_SEEN)]
        self.store.update(ids, None)
        self.assertEqual(self.store.update(["new"], None)["seen"], ids[1:] + ["new"])

    def test_router_round_trip(self):
        app = FastAPI()
        app.include_router(tours.create_router(self.store, lambda: "v1.2.3"))
        with TestClient(app, follow_redirects=False) as client:
            initial = client.get("/api/tours")
            self.assertEqual(initial.status_code, 200)
            self.assertEqual(initial.json(), {**self.empty, "current_version": "v1.2.3"})
            body = {"seen": ["intro"], "last_version": "v1.2.3"}
            expected = {**body, "current_version": "v1.2.3"}
            response = client.put("/api/tours", json=body)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), expected)
            self.assertEqual(client.get("/api/tours").json(), expected)
