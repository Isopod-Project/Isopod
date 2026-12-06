"""Cross-origin protection (#144) and browser security headers (#261).

Run from the repo root: python -m unittest discover backend/tests
"""
import unittest

from fastapi import FastAPI, Response, WebSocket
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketDenialResponse

from backend import security

EVIL = "http://evil.example"


def make_app(allowed=()):
    app = FastAPI()

    @app.get("/api/thing")
    def read_thing():
        return {"ok": True}

    @app.post("/api/thing")
    def write_thing():
        return {"ok": True}

    @app.websocket("/api/ws")
    async def ws(websocket: WebSocket):
        await websocket.accept()
        await websocket.send_text("hi")
        await websocket.close()

    @app.get("/api/framed")
    def framed():
        return Response("ok", headers={"X-Frame-Options": "SAMEORIGIN"})

    app.add_middleware(security.OriginGuardMiddleware, allowed_origins=allowed)
    app.add_middleware(security.SecurityHeadersMiddleware)
    return app


EXPECTED_HEADERS = {
    "x-content-type-options": "nosniff",
    "referrer-policy": "same-origin",
    "x-frame-options": "DENY",
}


def assert_security_headers(test, res):
    for name, value in EXPECTED_HEADERS.items():
        test.assertEqual(res.headers.get(name), value, name)
    csp = res.headers.get("content-security-policy", "")
    test.assertIn("frame-ancestors 'none'", csp)
    test.assertIn("script-src 'self'", csp)


class ParseOriginsTests(unittest.TestCase):
    def test_splits_trims_and_normalizes(self):
        self.assertEqual(
            security.parse_origins(" http://localhost:5173/ ,HTTPS://Example.com,, http://localhost:5173"),
            ["http://localhost:5173", "https://example.com"],
        )

    def test_empty_means_no_extra_origins(self):
        self.assertEqual(security.parse_origins(None), [])
        self.assertEqual(security.parse_origins(""), [])


class IsOriginAllowedTests(unittest.TestCase):
    def test_same_origin(self):
        self.assertTrue(security.is_origin_allowed("http://192.168.1.5:8000", "192.168.1.5:8000", []))
        self.assertTrue(security.is_origin_allowed("http://isopod.lan", "isopod.lan:80", []))
        self.assertTrue(security.is_origin_allowed("https://isopod.lan:443", "isopod.lan", []))

    def test_foreign_origin(self):
        self.assertFalse(security.is_origin_allowed(EVIL, "192.168.1.5:8000", []))
        self.assertFalse(security.is_origin_allowed("http://192.168.1.5:9000", "192.168.1.5:8000", []))
        self.assertFalse(security.is_origin_allowed("null", "192.168.1.5:8000", []))
        self.assertFalse(security.is_origin_allowed("http://192.168.1.5:8000", None, []))

    def test_listed_origin(self):
        self.assertTrue(security.is_origin_allowed("http://localhost:5173/", "192.168.1.5:8000", ["http://localhost:5173"]))


class MiddlewareTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(make_app(["http://localhost:5173"]), base_url="http://isopod.lan:8000")

    def test_foreign_post_is_rejected(self):
        res = self.client.post("/api/thing", headers={"Origin": EVIL})
        self.assertEqual(res.status_code, 403)

    def test_foreign_get_passes_through(self):
        # Reads are protected by CORS: the browser won't hand the response to the foreign page.
        self.assertEqual(self.client.get("/api/thing", headers={"Origin": EVIL}).status_code, 200)

    def test_same_origin_and_listed_origin_posts_pass(self):
        self.assertEqual(self.client.post("/api/thing", headers={"Origin": "http://isopod.lan:8000"}).status_code, 200)
        self.assertEqual(self.client.post("/api/thing", headers={"Origin": "http://localhost:5173"}).status_code, 200)

    def test_post_without_origin_passes(self):
        self.assertEqual(self.client.post("/api/thing").status_code, 200)

    def test_foreign_websocket_is_rejected(self):
        with self.assertRaises(WebSocketDenialResponse) as ctx:
            with self.client.websocket_connect("/api/ws", headers={"Origin": EVIL}):
                pass
        self.assertEqual(ctx.exception.status_code, 403)

    def test_same_origin_websocket_connects(self):
        with self.client.websocket_connect("ws://isopod.lan:8000/api/ws", headers={"Origin": "http://isopod.lan:8000"}) as ws:
            self.assertEqual(ws.receive_text(), "hi")


class SecurityHeadersTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(make_app(), base_url="http://isopod.lan:8000")

    def test_headers_on_normal_response(self):
        assert_security_headers(self, self.client.get("/api/thing"))

    def test_headers_on_origin_guard_rejection(self):
        res = self.client.post("/api/thing", headers={"Origin": EVIL})
        self.assertEqual(res.status_code, 403)
        assert_security_headers(self, res)

    def test_headers_on_404(self):
        assert_security_headers(self, self.client.get("/api/missing"))

    def test_route_header_is_kept_and_not_duplicated(self):
        res = self.client.get("/api/framed")
        self.assertEqual(res.headers.get_list("x-frame-options"), ["SAMEORIGIN"])
        self.assertEqual(res.headers.get("x-content-type-options"), "nosniff")

    def test_websocket_still_connects(self):
        with self.client.websocket_connect("ws://isopod.lan:8000/api/ws", headers={"Origin": "http://isopod.lan:8000"}) as ws:
            self.assertEqual(ws.receive_text(), "hi")


class MainAppTests(unittest.TestCase):
    def test_main_app_has_no_wildcard_cors(self):
        from backend import main
        client = TestClient(main.app)
        res = client.options("/api/settings", headers={"Origin": EVIL, "Access-Control-Request-Method": "POST"})
        self.assertNotEqual(res.headers.get("access-control-allow-origin"), "*")
        self.assertNotEqual(res.headers.get("access-control-allow-origin"), EVIL)
        self.assertEqual(client.post("/api/settings", json={}, headers={"Origin": EVIL}).status_code, 403)

    def test_main_app_serves_no_api_docs_when_logged_out(self):
        from backend import main
        client = TestClient(main.app)
        for path in ("/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"):
            self.assertEqual(client.get(path).status_code, 404, path)

    def test_main_app_sends_security_headers(self):
        from backend import main
        client = TestClient(main.app)
        index = client.get("/")
        self.assertEqual(index.status_code, 200)
        self.assertIn("text/html", index.headers["content-type"])
        assert_security_headers(self, index)
        # A public API route, a login-protected one (401 without a session) and a blocked one
        assert_security_headers(self, client.get("/api/auth/status"))
        assert_security_headers(self, client.get("/api/settings"))
        assert_security_headers(self, client.post("/api/settings", json={}, headers={"Origin": EVIL}))


if __name__ == "__main__":
    unittest.main()
