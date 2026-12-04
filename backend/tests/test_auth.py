"""Dashboard login (#143).

Run from the repo root: python -m unittest discover backend/tests
"""
import json
import os
import tempfile
import time
import unittest
from unittest import mock

from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketDenialResponse

from backend import auth

ADMIN = {"username": "admin", "password": "correct horse"}


def make_app(store):
    app = FastAPI()
    app.include_router(auth.create_router(store))

    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.get("/api/instances")
    def instances():
        return []

    @app.websocket("/api/console")
    async def console(websocket: WebSocket):
        await websocket.accept()
        await websocket.send_text("hi")
        await websocket.close()

    @app.get("/")
    def index():
        return {"page": "dashboard"}

    app.add_middleware(auth.AuthMiddleware, store=store)
    return app


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, ".isopod_auth.json")
        self.store = auth.AuthStore(self.path)
        self.client = TestClient(make_app(self.store))

    def tearDown(self):
        self.tmp.cleanup()

    def setup_admin(self):
        res = self.client.post("/api/auth/setup", json=ADMIN)
        self.assertEqual(res.status_code, 200)
        return res

    def test_first_run_reports_setup_required(self):
        self.assertEqual(
            self.client.get("/api/auth/status").json(),
            {"setup_required": True, "authenticated": False, "username": None},
        )

    def test_api_needs_login_even_before_setup(self):
        self.assertEqual(self.client.get("/api/instances").status_code, 401)

    def test_public_routes_and_frontend_stay_open(self):
        self.assertEqual(self.client.get("/api/health").status_code, 200)
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_setup_stores_hashed_password_and_logs_in(self):
        res = self.setup_admin()
        cookie = res.headers["set-cookie"].lower()
        self.assertIn("httponly", cookie)
        self.assertIn("samesite=strict", cookie)
        with open(self.path, encoding="utf-8") as f:
            stored = json.load(f)
        self.assertTrue(stored["password_hash"].startswith("$argon2"))
        self.assertNotIn(ADMIN["password"], json.dumps(stored))
        self.assertEqual(self.client.get("/api/instances").status_code, 200)

    def test_setup_only_works_once(self):
        self.setup_admin()
        res = TestClient(make_app(self.store)).post("/api/auth/setup", json={"username": "evil", "password": "12345678"})
        self.assertEqual(res.status_code, 409)

    def test_setup_rejects_short_password(self):
        res = self.client.post("/api/auth/setup", json={"username": "admin", "password": "short"})
        self.assertEqual(res.status_code, 400)
        self.assertFalse(os.path.exists(self.path))

    def test_login_and_logout(self):
        self.setup_admin()
        fresh = TestClient(make_app(self.store))
        self.assertEqual(fresh.get("/api/instances").status_code, 401)
        self.assertEqual(fresh.post("/api/auth/login", json={"username": "ADMIN", "password": ADMIN["password"]}).status_code, 200)
        self.assertEqual(fresh.get("/api/instances").status_code, 200)
        token = fresh.cookies.get(auth.SESSION_COOKIE)
        self.assertEqual(fresh.post("/api/auth/logout").status_code, 200)
        self.assertEqual(fresh.get("/api/instances").status_code, 401)
        # The old token is revoked server-side, not just cleared from the browser
        self.assertIsNone(self.store.username_for(token))

    def test_wrong_password_is_rejected_and_rate_limited(self):
        self.setup_admin()
        fresh = TestClient(make_app(self.store))
        for _ in range(auth.MAX_FAILED_LOGINS):
            self.assertEqual(fresh.post("/api/auth/login", json={"username": "admin", "password": "nope"}).status_code, 401)
        self.assertEqual(fresh.post("/api/auth/login", json=ADMIN).status_code, 429)

    def fail_logins(self, client, times=auth.MAX_FAILED_LOGINS):
        for _ in range(times):
            self.assertEqual(client.post("/api/auth/login", json={"username": "admin", "password": "nope"}).status_code, 401)

    def test_known_browser_logs_in_while_another_client_at_its_address_is_locked_out(self):
        # #260: behind Docker's port mapping every client has the same address
        self.setup_admin()
        admin = TestClient(make_app(self.store))
        self.assertEqual(admin.post("/api/auth/login", json=ADMIN).status_code, 200)
        self.assertTrue(admin.cookies.get(auth.DEVICE_COOKIE))
        self.assertEqual(admin.post("/api/auth/logout").status_code, 200)
        # Logging out keeps the device cookie
        self.assertTrue(admin.cookies.get(auth.DEVICE_COOKIE))

        attacker = TestClient(make_app(self.store))
        self.fail_logins(attacker)
        locked = attacker.post("/api/auth/login", json=ADMIN)
        self.assertEqual(locked.status_code, 429)
        self.assertEqual(locked.json()["detail"], auth.LOCKED_SHARED)
        self.assertGreater(int(locked.headers["Retry-After"]), 0)

        res = admin.post("/api/auth/login", json=ADMIN)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(admin.get("/api/instances").status_code, 200)
        # The admin's success doesn't reset the attacker's counter
        self.assertEqual(attacker.post("/api/auth/login", json=ADMIN).status_code, 429)

    def test_known_browser_is_still_rate_limited(self):
        self.setup_admin()
        browser = TestClient(make_app(self.store))
        self.assertEqual(browser.post("/api/auth/login", json=ADMIN).status_code, 200)
        self.fail_logins(browser)
        locked = browser.post("/api/auth/login", json=ADMIN)
        self.assertEqual(locked.status_code, 429)
        self.assertEqual(locked.json()["detail"], auth.LOCKED_KNOWN)
        # Other browsers at the same address aren't affected by it
        self.assertEqual(TestClient(make_app(self.store)).post("/api/auth/login", json=ADMIN).status_code, 200)

    def test_made_up_device_cookie_uses_the_shared_counter(self):
        self.setup_admin()
        attacker = TestClient(make_app(self.store))
        self.fail_logins(attacker)
        for i in range(3):
            attacker.cookies.set(auth.DEVICE_COOKIE, f"made-up-{i}")
            self.assertEqual(attacker.post("/api/auth/login", json={"username": "admin", "password": "nope"}).status_code, 429)
            self.assertEqual(attacker.post("/api/auth/login", json=ADMIN).status_code, 429)

    def test_lockout_expires_after_the_window(self):
        self.setup_admin()
        client = TestClient(make_app(self.store))
        self.fail_logins(client)
        self.assertEqual(client.post("/api/auth/login", json=ADMIN).status_code, 429)
        with mock.patch("backend.auth.time.time", return_value=time.time() + auth.FAILED_LOGIN_WINDOW + 1):
            self.assertEqual(client.post("/api/auth/login", json=ADMIN).status_code, 200)

    def test_setup_remembers_the_browser(self):
        res = self.setup_admin()
        self.assertTrue(self.client.cookies.get(auth.DEVICE_COOKIE))
        self.assertIn("httponly", res.headers.get_list("set-cookie")[-1].lower())
        self.client.post("/api/auth/logout")
        self.fail_logins(TestClient(make_app(self.store)))
        self.assertEqual(self.client.post("/api/auth/login", json=ADMIN).status_code, 200)

    def test_password_change_forgets_other_browsers(self):
        self.setup_admin()
        other = TestClient(make_app(self.store))
        self.assertEqual(other.post("/api/auth/login", json=ADMIN).status_code, 200)
        new_pw = "new password 123"
        res = self.client.post("/api/auth/password", json={"current_password": ADMIN["password"], "new_password": new_pw})
        self.assertEqual(res.status_code, 200)
        # The caller's browser is still known; the other one falls back to the shared counter
        self.fail_logins(TestClient(make_app(self.store)))
        self.assertEqual(other.post("/api/auth/login", json={"username": "admin", "password": new_pw}).status_code, 429)
        self.client.post("/api/auth/logout")
        self.assertEqual(self.client.post("/api/auth/login", json={"username": "admin", "password": new_pw}).status_code, 200)

    def test_websocket_needs_login(self):
        with self.assertRaises(WebSocketDenialResponse) as ctx:
            with self.client.websocket_connect("/api/console"):
                pass
        self.assertEqual(ctx.exception.status_code, 401)
        self.setup_admin()
        with self.client.websocket_connect("/api/console") as ws:
            self.assertEqual(ws.receive_text(), "hi")

    def test_change_password_ends_other_sessions(self):
        self.setup_admin()
        other = TestClient(make_app(self.store))
        other.post("/api/auth/login", json=ADMIN)
        res = self.client.post("/api/auth/password", json={"current_password": ADMIN["password"], "new_password": "battery staple"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.client.get("/api/instances").status_code, 200)
        self.assertEqual(other.get("/api/instances").status_code, 401)
        self.assertEqual(other.post("/api/auth/login", json={"username": "admin", "password": "battery staple"}).status_code, 200)

    def test_unreadable_credentials_fail_closed(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertEqual(self.client.get("/api/instances").status_code, 401)
        self.assertEqual(self.client.get("/api/auth/status").status_code, 503)
        self.assertEqual(self.client.post("/api/auth/setup", json=ADMIN).status_code, 503)


if __name__ == "__main__":
    unittest.main()
