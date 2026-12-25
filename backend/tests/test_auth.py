"""Dashboard login (#143).

Run from the repo root: python -m unittest discover backend/tests
"""
import json
import os
import secrets
import tempfile
import threading
import time
import unittest
from unittest import mock

from fastapi import FastAPI, Request, WebSocket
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


class AuthTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, ".isopod_auth.json")
        self.store = auth.AuthStore(self.path)
        self.client = TestClient(make_app(self.store))

    def tearDown(self):
        self.tmp.cleanup()

    def setup_body(self, **extra):
        return {**ADMIN, "setup_code": self.store.setup_code(), **extra}

    def setup_admin(self):
        res = self.client.post("/api/auth/setup", json=self.setup_body())
        self.assertEqual(res.status_code, 200)
        return res

    def read_file(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def write_file(self, data):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f)


class AuthTests(AuthTestCase):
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

    def test_the_language_is_saved_with_the_account(self):
        self.assertEqual(self.client.put("/api/auth/language", json={"language": "es"}).status_code, 401)
        self.setup_admin()
        self.assertIsNone(self.client.get("/api/auth/status").json()["language"])
        self.assertEqual(self.client.put("/api/auth/language", json={"language": "es"}).json(), {"language": "es"})
        # On another device
        other = TestClient(make_app(self.store))
        self.assertNotIn("language", other.get("/api/auth/status").json())
        other.post("/api/auth/login", json=ADMIN)
        self.assertEqual(other.get("/api/auth/status").json()["language"], "es")
        for bad in ("", "x", "../es", "es\n", "a" * 99):
            self.assertEqual(self.client.put("/api/auth/language", json={"language": bad}).status_code, 400, bad)
        self.assertEqual(self.client.get("/api/auth/status").json()["language"], "es")
        # The browser's own again
        self.client.put("/api/auth/language", json={"language": None})
        self.assertIsNone(self.client.get("/api/auth/status").json()["language"])
        # One that was damaged by hand doesn't stop anyone from logging in
        self.write_file({**self.read_file(), "language": ["es"]})
        self.assertIsNone(self.client.get("/api/auth/status").json()["language"])

    def test_setup_only_works_once(self):
        self.setup_admin()
        res = TestClient(make_app(self.store)).post(
            "/api/auth/setup", json={"username": "evil", "password": "12345678", "setup_code": "ANYTHING"})
        self.assertEqual(res.status_code, 409)

    def test_setup_rejects_short_password(self):
        res = self.client.post("/api/auth/setup", json=self.setup_body(password="short"))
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
        self.assertIsNone(self.store.user_for(token))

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

    def test_lists_logins_without_their_tokens(self):
        firefox = {"user-agent": "Mozilla/5.0 (Windows NT 10.0; rv:140.0) Gecko/20100101 Firefox/140.0"}
        self.client.headers.update(firefox)
        self.setup_admin()
        other = TestClient(self.client.app)
        self.assertEqual(other.post("/api/auth/login", json=ADMIN, headers={"user-agent": "<b>curl</b>"}).status_code, 200)
        response = self.client.get("/api/auth/sessions")
        logins = response.json()
        self.assertEqual([(s["device"], s["current"]) for s in logins], [("Firefox on Windows", True), ("Unknown device", False)])
        self.assertEqual({tuple(sorted(s)) for s in logins}, {("created", "current", "device", "id", "last_used")})
        for client in (self.client, other):
            token = client.cookies[auth.SESSION_COOKIE]
            self.assertNotIn(token, response.text)
            self.assertNotIn(auth._token_hash(token), response.text)
        self.assertEqual(TestClient(self.client.app).get("/api/auth/sessions").status_code, 401)

    def test_signs_out_one_login_or_all_others(self):
        self.setup_admin()
        first, second, third = (TestClient(self.client.app) for _ in range(3))
        for client in (first, second, third):
            client.post("/api/auth/login", json=ADMIN)
        login = next(s for s in first.get("/api/auth/sessions").json() if s["current"])
        self.assertEqual(self.client.delete(f"/api/auth/sessions/{login['id']}").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/auth/sessions/{login['id']}").status_code, 404)
        self.assertEqual([c.get("/api/instances").status_code for c in (self.client, first, second, third)], [200, 401, 200, 200])
        self.assertEqual(self.client.post("/api/auth/sessions/end-others").json(), {"ended": 2})
        self.assertEqual([c.get("/api/instances").status_code for c in (self.client, first, second, third)], [200, 401, 401, 401])
        saved = self.read_file()
        self.assertEqual(saved["sessions"].keys(), saved["session_info"].keys())

    def test_logins_from_before_the_list_stay_valid(self):
        self.setup_admin()
        old = TestClient(self.client.app)
        old.post("/api/auth/login", json=ADMIN)
        saved = self.read_file()
        del saved["session_info"]
        self.write_file(saved)

        logins = self.client.get("/api/auth/sessions").json()
        self.assertEqual([s["current"] for s in logins], [True, False])
        self.assertEqual((logins[1]["device"], logins[1]["last_used"]), ("Unknown device", None))
        self.assertAlmostEqual(logins[1]["created"], time.time(), delta=60)
        # Its next use says which browser it is, under the same id
        self.store._noted.clear()  # as after the update's restart
        self.assertEqual(old.get("/api/instances", headers={"user-agent": "X11; Linux x86_64 Chrome/140.0 Safari/537.36"}).status_code, 200)
        after = self.client.get("/api/auth/sessions").json()[1]
        self.assertEqual((after["id"], after["device"]), (logins[1]["id"], "Chrome on Linux"))
        self.assertEqual(self.client.delete(f"/api/auth/sessions/{after['id']}").status_code, 200)
        self.assertEqual(old.get("/api/instances").status_code, 401)

    def test_last_use_is_saved_now_and_then_and_a_full_disk_locks_nobody_out(self):
        self.setup_admin()
        self.client.get("/api/instances")
        with mock.patch.object(self.store, "_save", side_effect=OSError("disk full")) as save:
            self.client.get("/api/instances")
            save.assert_not_called()
            later = time.time() + auth.LAST_USED_SECONDS + 1
            with mock.patch.object(auth.time, "time", return_value=later), mock.patch("builtins.print"):
                self.assertEqual(self.client.get("/api/instances").status_code, 200)
                self.assertEqual(self.client.get("/api/instances").status_code, 200)
            save.assert_called_once()

    def test_damaged_details_of_a_login_do_not_end_it(self):
        self.setup_admin()
        saved = self.read_file()
        session = next(iter(saved["sessions"]))
        good = saved["session_info"][session]
        for broken in (None, [], {session: None}, {session: "x"}, {session: {}}, {session: {**good, "id": 5}},
                       {session: {**good, "last_used": "x"}}, {session: {**good, "last_used": 10 ** 310}}, {session: {**good, "created": None}}):
            with self.subTest(broken):
                self.write_file({**saved, "session_info": broken})
                self.assertEqual(self.client.get("/api/instances").status_code, 200)
                self.assertEqual(len(self.client.get("/api/auth/sessions").json()), 1)
        self.write_file({**saved, "session_info": {session: {**good, "last_used": None, "secret": "x"}}})
        self.store._noted.clear()
        self.assertEqual(self.client.get("/api/instances").status_code, 200)
        (login,) = self.client.get("/api/auth/sessions").json()
        self.assertEqual(set(login), {"id", "device", "created", "last_used", "current"})
        self.assertIsNotNone(login["last_used"])

    def test_device_names(self):
        apple = "AppleWebKit/605.1.15 (KHTML, like Gecko)"
        for agent, name in (
            (f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) {apple} Chrome/140.0 Safari/537.36 Edg/140.0", "Edge on Windows"),
            (f"Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) {apple} Version/18.0 Safari/604.1", "Safari on iPhone"),
            (f"Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) {apple} Chrome/140.0 Safari/537.36", "Chrome on macOS"),
            (f"Mozilla/5.0 (Linux; Android 15) {apple} Chrome/140.0 Mobile Safari/537.36", "Chrome on Android"),
            ("curl/8.0", "Unknown device"), (None, "Unknown device")):
            self.assertEqual(auth.device_name(agent), name)

    def test_unreadable_credentials_fail_closed(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertEqual(self.client.get("/api/instances").status_code, 401)
        self.assertEqual(self.client.get("/api/auth/status").status_code, 503)
        self.assertEqual(self.client.post("/api/auth/setup", json={**ADMIN, "setup_code": "ABCD-EFGH-JKMN"}).status_code, 503)


class ApiTokenTests(AuthTestCase):
    """API tokens (#68). Uses a stand-in for each endpoint, so nothing here depends on Docker."""

    def setUp(self):
        super().setUp()
        self.setup_admin()
        app = make_app(self.store)

        @app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "DELETE"])
        def anything(path: str, request: Request):
            return {"reached": path, "allowed": request.state.still_allowed()}
        self.app = app

    def create(self, name="Bot", scopes=("read",)):
        res = self.client.post("/api/auth/tokens", json={"name": name, "scopes": list(scopes)})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def call(self, token, method, path, **headers):
        return TestClient(self.app).request(method, path, headers={"Authorization": f"Bearer {token}", **headers})

    def test_the_token_is_shown_once_and_stored_hashed(self):
        made = self.create("  Home   Assistant ", ["control", "read"])
        self.assertTrue(made["token"].startswith("isopod_"))
        self.assertEqual((made["name"], made["scopes"], made["last_used"]), ("Home Assistant", ["read", "control"], None))
        listed = self.client.get("/api/auth/tokens")
        self.assertEqual(listed.json(), [{k: v for k, v in made.items() if k != "token"}])
        with open(self.path, encoding="utf-8") as f:
            saved = f.read()
        self.assertNotIn(made["token"], saved)
        self.assertNotIn(auth._token_hash(made["token"]), listed.text)
        self.assertIn(auth._token_hash(made["token"]), saved)

    def test_each_scope_opens_only_its_own_endpoints(self):
        # Written out, so a change to what tokens can reach has to be made here too
        server = "/api/instances/alpha"
        routes = {
            "read": [("GET", "/api/instances"), ("GET", f"{server}/status"), ("GET", f"{server}/players"), ("GET", f"{server}/disk"),
                     ("GET", "/api/resources"), ("GET", "/api/system/disk"), ("GET", "/api/system/info")],
            "control": [("POST", f"{server}/start"), ("POST", f"{server}/stop"), ("POST", f"{server}/restart")],
            "command": [("POST", f"{server}/command"), ("GET", f"{server}/console/stream")],
        }
        self.assertEqual({scope: [(method, pattern.pattern.replace("[^/]+", "alpha")) for method, pattern in entries]
                          for scope, entries in auth.TOKEN_ROUTES.items()}, routes)
        for scope in routes:
            token = self.create(scope, [scope])["token"]
            for other, entries in routes.items():
                for method, path in entries:
                    with self.subTest(scope=scope, method=method, path=path):
                        res = self.call(token, method, path)
                        self.assertEqual(res.status_code, 200 if other == scope else 403)
                        if other != scope:
                            self.assertIn(auth.SCOPE_NAMES[other], res.json()["detail"])

    def test_no_token_opens_anything_else(self):
        token = self.create("All", list(auth.TOKEN_ROUTES))["token"]
        for method, path in [("GET", "/api/auth/tokens"), ("POST", "/api/auth/tokens"), ("GET", "/api/auth/sessions"),
                             ("POST", "/api/auth/password"), ("GET", "/api/settings"), ("PUT", "/api/settings"), ("GET", "/api/files"),
                             ("GET", "/api/instances/alpha/file/content"), ("GET", "/api/instances/alpha/config"),
                             ("POST", "/api/instances"), ("DELETE", "/api/instances/alpha"), ("GET", "/api/instances/alpha/start"),
                             ("POST", "/api/instances/alpha/kill"), ("POST", "/api/instances/alpha/start/"),
                             ("POST", "/api/instances/alpha/files/start"), ("GET", "/api/instances/alpha/status/x"),
                             ("GET", "/api/instances/alpha/export/status"), ("POST", "/api/system/update"), ("GET", "/api")]:
            with self.subTest(method=method, path=path):
                res = self.call(token, method, path)
                self.assertEqual((res.status_code, res.json()), (403, {"detail": "API tokens can't be used for this."}))
        # Nor a WebSocket
        with self.assertRaises(WebSocketDenialResponse) as denied:
            with TestClient(self.app).websocket_connect("/api/console", headers={"Authorization": f"Bearer {token}"}):
                pass
        self.assertEqual(denied.exception.status_code, 403)

    def test_a_revoked_or_made_up_token_is_refused(self):
        made, other = self.create(), self.create("Other")
        self.assertEqual(self.call(made["token"], "GET", "/api/instances").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/auth/tokens/{made['id']}").status_code, 200)
        for token in (made["token"], "isopod_made-up", "isopod_", "isopod_" + "x" * 5000):
            self.assertEqual(self.call(token, "GET", "/api/instances").status_code, 401)
        self.assertEqual(self.client.delete(f"/api/auth/tokens/{made['id']}").status_code, 404)
        self.assertEqual(self.call(other["token"], "GET", "/api/instances").status_code, 200)

    def test_a_long_answer_can_tell_that_its_token_was_revoked(self):
        made, seen = self.create("Log", ["command"]), []

        @self.app.middleware("http")
        async def keep(request, call_next):
            answer = await call_next(request)
            seen.append(request.state.still_allowed)
            return answer
        self.assertTrue(self.call(made["token"], "GET", "/api/instances/alpha/console/stream").json()["allowed"])
        self.assertTrue(seen[0]())
        self.client.delete(f"/api/auth/tokens/{made['id']}")
        self.assertFalse(seen[0]())

    def test_the_token_decides_even_in_a_logged_in_browser(self):
        token = self.create()["token"]
        cookies = {auth.SESSION_COOKIE: self.client.cookies[auth.SESSION_COOKIE]}
        browser = TestClient(self.app, cookies=cookies)
        self.assertEqual(browser.get("/api/settings", headers={"Authorization": f"Bearer {token}"}).status_code, 403)
        # A proxy's own Authorization header changes nothing
        for header in ("Basic YTpi", "Bearer eyJhbGciOi", "Bearer", ""):
            self.assertEqual(browser.get("/api/settings", headers={"Authorization": header}).status_code, 200)
            self.assertEqual(TestClient(self.app).get("/api/instances", headers={"Authorization": header}).status_code, 401)
        self.assertEqual(TestClient(self.app).get("/api/instances", headers={"Authorization": f"bearer  {token}"}).status_code, 200)

    def test_names_and_scopes_are_checked(self):
        self.create("Bot")
        for body, status in [({"name": " ", "scopes": ["read"]}, 400), ({"name": "x" * 51, "scopes": ["read"]}, 400),
                             ({"name": "a\u202eb", "scopes": ["read"]}, 400), ({"name": "New", "scopes": []}, 400),
                             ({"name": "New", "scopes": ["read", "admin"]}, 400), ({"name": "bOT", "scopes": ["read"]}, 409)]:
            with self.subTest(body=body):
                self.assertEqual(self.client.post("/api/auth/tokens", json=body).status_code, status)
        with mock.patch.object(auth, "MAX_API_TOKENS", 1):
            self.assertEqual(self.client.post("/api/auth/tokens", json={"name": "New", "scopes": ["read"]}).status_code, 409)
        self.assertEqual(len(self.client.get("/api/auth/tokens").json()), 1)

    def test_tokens_outlive_a_password_change_but_not_the_account(self):
        token = self.create()["token"]
        res = self.client.post("/api/auth/password", json={"current_password": ADMIN["password"], "new_password": "battery staple"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.call(token, "GET", "/api/instances").status_code, 200)
        os.remove(self.path)
        self.assertEqual(self.call(token, "GET", "/api/instances").status_code, 401)
        self.setup_admin()
        self.assertEqual(self.call(token, "GET", "/api/instances").status_code, 401)

    def test_last_use_is_saved_now_and_then_and_a_full_disk_stops_no_script(self):
        token = self.create()["token"]
        with mock.patch.object(self.store, "_save", side_effect=OSError("full")):
            self.assertEqual(self.call(token, "GET", "/api/instances").status_code, 200)
        self.store._noted.clear()
        with mock.patch.object(self.store, "_save", wraps=self.store._save) as save:
            for _ in range(3):
                self.assertEqual(self.call(token, "GET", "/api/instances").status_code, 200)
        self.assertEqual(save.call_count, 1)
        self.assertAlmostEqual(self.client.get("/api/auth/tokens").json()[0]["last_used"], time.time(), delta=60)

    def test_damaged_tokens_do_not_work_and_do_not_end_logins(self):
        made = self.create()
        data = self.read_file()
        key, good = next(iter(data["api_tokens"].items()))
        for damaged in ([], None, {key: None}, {key: {**good, "scopes": ["admin"]}}, {key: {**good, "scopes": "read"}},
                        {key: {**good, "scopes": []}}, {key: {**good, "scopes": [["read"]]}}, {key: {**good, "id": 5}},
                        {key: {**good, "id": "a#b"}}):
            with self.subTest(damaged=damaged):
                self.write_file({**data, "api_tokens": damaged})
                self.assertEqual(self.call(made["token"], "GET", "/api/instances").status_code, 401)
                self.assertEqual(self.client.get("/api/auth/tokens").json(), [])
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{broken")
        self.assertEqual(self.call(made["token"], "GET", "/api/instances").status_code, 503)

    def test_a_command_is_never_an_option_of_the_rcon_client(self):
        from backend import main
        with mock.patch.object(main, "get_instance_path", return_value=self.tmp.name), \
                mock.patch.object(main, "read_compose_env", return_value={}), \
                mock.patch.object(main.subprocess, "run") as run:
            run.return_value = mock.Mock(stdout="", stderr="", returncode=0)
            main.execute_command("alpha", main.CommandRequest(command="--host=example.com"))
        self.assertEqual(run.call_args.args[0][-3:], ["rcon-cli", "--", "--host=example.com"])

    def test_every_token_endpoint_exists_in_isopod(self):
        from backend import main
        for scope, entries in auth.TOKEN_ROUTES.items():
            for method, pattern in entries:
                path = pattern.pattern.replace("[^/]+", "{instance_id}")
                with self.subTest(method=method, path=path):
                    self.assertTrue(any(getattr(r, "path", None) == path and method in (getattr(r, "methods", None) or ()) for r in main.app.routes))


class SetupCodeTests(unittest.TestCase):
    """First-run setup needs the installation-local setup code (#228)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, ".isopod_auth.json")
        self.code_path = os.path.join(self.tmp.name, auth.SETUP_CODE_FILE)
        self.store = auth.AuthStore(self.path)
        self.client = TestClient(make_app(self.store))

    def tearDown(self):
        self.tmp.cleanup()

    def saved_code(self):
        with open(self.code_path, encoding="utf-8") as f:
            return f.read().strip()

    def setup(self, code, client=None, **extra):
        return (client or self.client).post("/api/auth/setup", json={**ADMIN, "setup_code": code, **extra})

    def test_fresh_install_saves_a_private_code_that_no_api_returns(self):
        status = self.client.get("/api/auth/status")
        self.assertEqual(status.json()["setup_required"], True)
        code = self.saved_code()
        self.assertRegex(code, r"^[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}$")
        self.assertEqual(os.stat(self.code_path).st_mode & 0o777, 0o600)
        self.assertNotIn(code, status.text)
        self.assertNotIn(code.replace("-", ""), status.text)
        wrong = self.setup("WRONG-CODE")
        self.assertNotIn(code, wrong.text)

    def test_setup_without_or_with_wrong_code_is_refused(self):
        self.client.get("/api/auth/status")
        self.assertEqual(self.client.post("/api/auth/setup", json=ADMIN).status_code, 403)
        res = self.setup("AAAA-AAAA-AAAA")
        self.assertEqual(res.status_code, 403)
        self.assertIn("Wrong setup code", res.json()["detail"])
        self.assertFalse(os.path.exists(self.path))
        self.assertTrue(os.path.exists(self.code_path))

    def test_code_is_accepted_without_dashes_or_case(self):
        code = self.store.setup_code()
        res = self.setup(" " + code.lower() + " ")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.client.get("/api/instances").status_code, 200)

    def test_setup_uses_up_the_code(self):
        code = self.store.setup_code()
        self.assertEqual(self.setup(code).status_code, 200)
        self.assertFalse(os.path.exists(self.code_path))
        again = self.setup(code, client=TestClient(make_app(self.store)), username="evil")
        self.assertEqual(again.status_code, 409)
        self.assertIsNone(self.store.setup_code())
        self.assertFalse(os.path.exists(self.code_path))
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["username"], "admin")

    def test_concurrent_setups_create_one_admin(self):
        code = self.store.setup_code()
        results = []

        def attempt(i):
            res = self.setup(code, client=TestClient(make_app(self.store)), username=f"admin{i}")
            results.append(res.status_code)

        threads = [threading.Thread(target=attempt, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(results), [200] + [409] * 7)

    def test_code_survives_a_restart(self):
        code = self.store.setup_code()
        self.assertEqual(auth.AuthStore(self.path).setup_code(), code)

    def test_wrong_codes_from_other_clients_do_not_block_setup(self):
        code = self.store.setup_code()
        attacker = TestClient(make_app(self.store))
        for _ in range(auth.MAX_FAILED_LOGINS * 3):
            self.assertEqual(self.setup("AAAA-AAAA-AAAA", client=attacker).status_code, 403)
        self.assertEqual(self.setup(code).status_code, 200)

    def test_recovery_makes_a_new_code(self):
        old = self.store.setup_code()
        self.assertEqual(self.setup(old).status_code, 200)
        os.remove(self.path)  # forgot the password
        status = TestClient(make_app(self.store)).get("/api/auth/status").json()
        self.assertTrue(status["setup_required"])
        new = self.store.setup_code()
        self.assertNotEqual(new, old)
        fresh = TestClient(make_app(self.store))
        self.assertEqual(self.setup(old, client=fresh).status_code, 403)
        self.assertEqual(self.setup(new, client=fresh).status_code, 200)

    def test_startup_prints_the_code_only_while_setup_is_pending(self):
        with mock.patch("builtins.print") as printed:
            self.store.announce_setup_code()
        code = self.store.setup_code()
        self.assertEqual(sum(auth._format_code(code) in str(c) for c in printed.call_args_list), 1)
        restarted = auth.AuthStore(self.path)
        with mock.patch("builtins.print") as printed:
            restarted.announce_setup_code()
        self.assertEqual(sum(auth._format_code(code) in str(c) for c in printed.call_args_list), 1)
        self.setup(code)
        with mock.patch("builtins.print") as printed:
            self.store.announce_setup_code()
        printed.assert_not_called()

    def test_setup_does_not_log_the_password(self):
        code = self.store.setup_code()
        with mock.patch("builtins.print") as printed:
            self.setup(code)
            self.client.post("/api/auth/logout")
            self.client.post("/api/auth/login", json=ADMIN)
        logged = " ".join(str(c) for c in printed.call_args_list)
        self.assertNotIn(ADMIN["password"], logged)

    def test_unreadable_code_file_fails_closed(self):
        os.mkdir(self.code_path)
        self.assertEqual(self.client.get("/api/auth/status").status_code, 503)
        self.assertEqual(self.setup("AAAA-AAAA-AAAA").status_code, 503)
        self.assertFalse(os.path.exists(self.path))


class _HasherProxy:
    def __init__(self, real, *, verify=None, hash_fn=None, needs_rehash=None):
        self._real = real
        self._verify = verify
        self._hash = hash_fn
        self._needs_rehash = needs_rehash

    def verify(self, stored_hash, password):
        if self._verify is not None:
            return self._verify(stored_hash, password)
        return self._real.verify(stored_hash, password)

    def hash(self, password):
        if self._hash is not None:
            return self._hash(password)
        return self._real.hash(password)

    def check_needs_rehash(self, stored_hash):
        if self._needs_rehash is not None:
            return self._needs_rehash(stored_hash)
        return self._real.check_needs_rehash(stored_hash)


class AuthHardeningTests(unittest.TestCase):
    """Bounded login work, lock-free verification and bounded failure tracking (#227)."""

    def setUp(self):
        self.admin = {"username": ADMIN["username"], "password": secrets.token_urlsafe(24)}
        self.invalid_credential = secrets.token_urlsafe(24)
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, ".isopod_auth.json")
        self.store = auth.AuthStore(
            self.path,
            max_concurrent_verifications=2,
            max_failed_clients=4,
        )
        self.client = TestClient(make_app(self.store))

    def tearDown(self):
        self.tmp.cleanup()

    def login_admin(self, client, device=None):
        return self.store.login(client=client, device=device, **self.admin)

    def setup_admin(self):
        code = self.store.setup_code()
        res = self.client.post("/api/auth/setup", json={**self.admin, "setup_code": code})
        self.assertEqual(res.status_code, 200)
        return res

    def test_overlong_credentials_rejected_before_password_verification(self):
        self.setup_admin()
        too_long_user = "a" * (auth.MAX_USERNAME_LENGTH + 1)
        too_long_pw = "p" * (auth.MAX_PASSWORD_LENGTH + 1)

        def fail_verify(*_args):
            raise AssertionError("verify must not run")

        def fail_hash(*_args):
            raise AssertionError("hash must not run")

        proxy = _HasherProxy(auth._hasher, verify=fail_verify, hash_fn=fail_hash)
        with mock.patch.object(auth, "_hasher", proxy):
            fresh = TestClient(make_app(self.store))
            res = fresh.post("/api/auth/login", json={"username": too_long_user, "password": self.invalid_credential})
            self.assertEqual(res.status_code, 400)
            self.assertEqual(res.json()["detail"], auth.CREDENTIALS_TOO_LONG)

            res = fresh.post("/api/auth/login", json={**self.admin, "password": too_long_pw})
            self.assertEqual(res.status_code, 400)
            self.assertEqual(res.json()["detail"], auth.CREDENTIALS_TOO_LONG)

            res = self.client.post("/api/auth/password", json={"current_password": too_long_pw, "new_password": self.invalid_credential})
            self.assertEqual(res.status_code, 400)

            res = self.client.post("/api/auth/password", json={"current_password": self.admin["password"], "new_password": too_long_pw})
            self.assertEqual(res.status_code, 400)

        # Overlong session cookie fails closed without error
        self.assertIsNone(self.store.user_for("x" * (auth.MAX_TOKEN_LENGTH + 1)))

    def test_overlong_setup_inputs_rejected_before_hashing(self):
        code = self.store.setup_code()

        def fail_hash(*_args):
            raise AssertionError("hash must not run")

        proxy = _HasherProxy(auth._hasher, hash_fn=fail_hash)
        with mock.patch.object(auth, "_hasher", proxy):
            res = self.client.post(
                "/api/auth/setup",
                json={"username": "admin", "password": "p" * (auth.MAX_PASSWORD_LENGTH + 1), "setup_code": code},
            )
            self.assertEqual(res.status_code, 400)
            res = self.client.post(
                "/api/auth/setup",
                json={"username": "admin", "password": self.invalid_credential, "setup_code": "A" * (auth.MAX_SETUP_CODE_LENGTH + 1)},
            )
            self.assertEqual(res.status_code, 403)
        self.assertFalse(os.path.exists(self.path))

    def test_session_checks_stay_responsive_during_slow_password_verification(self):
        self.setup_admin()
        session_token = self.client.cookies.get(auth.SESSION_COOKIE)
        entered = threading.Event()
        release = threading.Event()
        real_hasher = auth._hasher

        def slow_verify(stored_hash, password):
            entered.set()
            release.wait(timeout=5)
            return real_hasher.verify(stored_hash, password)

        login_result = []

        def do_login():
            try:
                login_result.append(self.login_admin("10.0.0.1"))
            except Exception as e:
                login_result.append(e)

        with mock.patch.object(auth, "_hasher", _HasherProxy(real_hasher, verify=slow_verify)):
            t = threading.Thread(target=do_login)
            t.start()
            self.assertTrue(entered.wait(timeout=2), "login never entered verify")
            # Session validation and authenticated HTTP calls must not block on the in-flight login
            self.assertEqual(self.store.user_for(session_token).username, "admin")
            self.assertEqual(self.client.get("/api/instances").status_code, 200)
            release.set()
            t.join(timeout=5)

        self.assertEqual(len(login_result), 1)
        self.assertIsInstance(login_result[0], tuple)

    def test_login_admission_bounds_concurrent_anonymous_verifications(self):
        self.setup_admin()
        known_device = self.client.cookies.get(auth.DEVICE_COOKIE)
        entered_count = 0
        entered_lock = threading.Lock()
        all_slots_busy = threading.Event()
        release = threading.Event()
        real_hasher = auth._hasher

        def blocking_verify(stored_hash, password):
            nonlocal entered_count
            if password == self.invalid_credential:
                with entered_lock:
                    entered_count += 1
                    if entered_count == 2:
                        all_slots_busy.set()
                release.wait(timeout=5)
            return real_hasher.verify(stored_hash, password)

        outcomes = []

        def anon_attempt(ip):
            try:
                self.store.login("admin", self.invalid_credential, ip)
            except auth.HTTPException as e:
                outcomes.append(e.status_code)

        with mock.patch.object(auth, "_hasher", _HasherProxy(real_hasher, verify=blocking_verify)):
            threads = [threading.Thread(target=anon_attempt, args=(f"10.0.0.{i}",)) for i in range(2)]
            for t in threads:
                t.start()
            self.assertTrue(all_slots_busy.wait(timeout=2))

            # Third concurrent anonymous attempt is shed immediately before verification
            with self.assertRaises(auth.HTTPException) as ctx:
                self.store.login("admin", self.invalid_credential, "10.0.0.99")
            self.assertEqual(ctx.exception.status_code, 429)
            self.assertEqual(ctx.exception.detail, auth.LOGIN_BUSY)
            self.assertEqual(ctx.exception.headers["Retry-After"], "1")

            # Known browser is not starved by anonymous verification slots
            token, _ = self.login_admin("10.0.0.50", device=known_device)
            self.assertEqual(self.store.user_for(token).username, "admin")

            release.set()
            for t in threads:
                t.join(timeout=5)

        self.assertEqual(outcomes, [401, 401])
        # Slots are returned cleanly after blocked verifications finish
        token2, _ = self.login_admin("10.0.0.99")
        self.assertEqual(self.store.user_for(token2).username, "admin")

    def test_in_flight_attempts_count_toward_per_client_rate_limit(self):
        self.setup_admin()
        for _ in range(auth.MAX_FAILED_LOGINS - 1):
            with self.assertRaises(auth.HTTPException) as ctx:
                self.store.login("admin", self.invalid_credential, "10.0.0.7")
            self.assertEqual(ctx.exception.status_code, 401)

        entered = threading.Event()
        release = threading.Event()
        real_hasher = auth._hasher

        def slow_verify(stored_hash, password):
            entered.set()
            release.wait(timeout=5)
            return real_hasher.verify(stored_hash, password)

        first_status = []

        def first():
            try:
                self.store.login("admin", self.invalid_credential, "10.0.0.7")
            except auth.HTTPException as e:
                first_status.append(e.status_code)

        with mock.patch.object(auth, "_hasher", _HasherProxy(real_hasher, verify=slow_verify)):
            t = threading.Thread(target=first)
            t.start()
            self.assertTrue(entered.wait(timeout=2))
            # While the 10th attempt is in flight, an 11th concurrent attempt is rejected immediately
            with self.assertRaises(auth.HTTPException) as ctx:
                self.login_admin("10.0.0.7")
            self.assertEqual(ctx.exception.status_code, 429)
            release.set()
            t.join(timeout=5)

        self.assertEqual(first_status, [401])

    def test_concurrent_password_change_prevents_in_flight_login_minting_session(self):
        self.setup_admin()
        admin_token = self.client.cookies.get(auth.SESSION_COOKIE)
        login_entered = threading.Event()
        login_release = threading.Event()
        real_hasher = auth._hasher

        def paused_verify(stored_hash, password):
            if password == self.admin["password"] and not login_entered.is_set():
                login_entered.set()
                login_release.wait(timeout=5)
            return real_hasher.verify(stored_hash, password)

        login_outcome = []

        def in_flight_login():
            try:
                login_outcome.append(self.login_admin("10.0.0.2"))
            except auth.HTTPException as e:
                login_outcome.append(e.status_code)

        with mock.patch.object(auth, "_hasher", _HasherProxy(real_hasher, verify=paused_verify)):
            t = threading.Thread(target=in_flight_login)
            t.start()
            self.assertTrue(login_entered.wait(timeout=2))

            # Password changes while the login is verifying the old password outside the lock
            response = self.client.post(
                "/api/auth/password",
                json={"current_password": self.admin["password"], "new_password": secrets.token_urlsafe(24)},
            )
            self.assertEqual(response.status_code, 200)
            new_token = response.cookies[auth.SESSION_COOKIE]
            self.assertEqual(self.store.user_for(new_token).username, "admin")
            self.assertIsNone(self.store.user_for(admin_token))

            login_release.set()
            t.join(timeout=5)

        self.assertEqual(login_outcome, [401])
        with open(self.path, encoding="utf-8") as f:
            stored = json.load(f)
        # Only the new session from change_password exists
        self.assertEqual(list(stored["sessions"].keys()), [auth._token_hash(new_token)])

    def test_logout_during_password_change_prevents_overwrite(self):
        self.setup_admin()
        admin_token = self.client.cookies.get(auth.SESSION_COOKIE)
        entered = threading.Event()
        release = threading.Event()
        real_hasher = auth._hasher

        def paused_verify(stored_hash, password):
            entered.set()
            release.wait(timeout=5)
            return real_hasher.verify(stored_hash, password)

        outcome = []

        def do_change():
            try:
                outcome.append(self.store.change_password(admin_token, self.admin["password"], secrets.token_urlsafe(24)))
            except auth.HTTPException as e:
                outcome.append(e.status_code)

        with mock.patch.object(auth, "_hasher", _HasherProxy(real_hasher, verify=paused_verify)):
            t = threading.Thread(target=do_change)
            t.start()
            self.assertTrue(entered.wait(timeout=2))
            self.store.logout(admin_token)
            release.set()
            t.join(timeout=5)

        self.assertEqual(outcome, [401])
        # Old password still works; new password was never committed
        token, _ = self.login_admin("10.0.0.3")
        self.assertEqual(self.store.user_for(token).username, "admin")

    def test_concurrent_password_changes_allow_only_one_winner(self):
        self.setup_admin()
        t1, _ = self.login_admin("10.0.0.10")
        t2, _ = self.login_admin("10.0.0.11")
        barrier = threading.Barrier(2)
        real_hasher = auth._hasher

        def synced_verify(stored_hash, password):
            res = real_hasher.verify(stored_hash, password)
            barrier.wait(timeout=5)
            return res

        results = []
        results_lock = threading.Lock()

        issued_sessions = []

        def worker(tok, new_pw):
            try:
                new_tok, _ = self.store.change_password(tok, self.admin["password"], new_pw)
                with results_lock:
                    issued_sessions.append(new_tok)
                    results.append((200, new_pw))
            except auth.HTTPException as e:
                with results_lock:
                    results.append((e.status_code, new_pw))

        with mock.patch.object(auth, "_hasher", _HasherProxy(real_hasher, verify=synced_verify)):
            th1 = threading.Thread(target=worker, args=(t1, secrets.token_urlsafe(24)))
            th2 = threading.Thread(target=worker, args=(t2, secrets.token_urlsafe(24)))
            th1.start()
            th2.start()
            th1.join(timeout=5)
            th2.join(timeout=5)

        statuses = sorted(r[0] for r in results)
        self.assertEqual(statuses, [200, 401])
        winner = [r for r in results if r[0] == 200][0]
        loser = [r for r in results if r[0] == 401][0]
        self.assertEqual(len(issued_sessions), 1)
        self.assertEqual(self.store.user_for(issued_sessions[0]).username, "admin")
        self.assertIsNone(self.store.user_for(t1))
        self.assertIsNone(self.store.user_for(t2))
        tok, _ = self.store.login(ADMIN["username"], winner[1], "10.0.0.12")
        self.assertEqual(self.store.user_for(tok).username, "admin")
        with self.assertRaises(auth.HTTPException) as ctx:
            self.store.login(ADMIN["username"], loser[1], "10.0.0.13")
        self.assertEqual(ctx.exception.status_code, 401)

    def test_failed_login_state_prunes_expired_and_bounds_aggregate_clients(self):
        self.setup_admin()
        known_device = self.client.cookies.get(auth.DEVICE_COOKIE)
        base_time = 10_000.0

        with mock.patch("backend.auth.time.time", return_value=base_time):
            # Lock out client-0
            for _ in range(auth.MAX_FAILED_LOGINS):
                with self.assertRaises(auth.HTTPException) as ctx:
                    self.store.login("admin", self.invalid_credential, "192.0.2.0")
                self.assertEqual(ctx.exception.status_code, 401)

            # Spray failures from many distinct anonymous addresses well beyond max_failed_clients=4
            overflow_429s = 0
            for i in range(1, 25):
                try:
                    self.store.login("admin", self.invalid_credential, f"192.0.2.{i}")
                except auth.HTTPException as e:
                    self.assertIn(e.status_code, (401, 429))
                    if e.status_code == 429:
                        overflow_429s += 1
                self.assertLessEqual(len(self.store._failed), 4)
                self.assertLessEqual(len(self.store._overflow_failed), auth.MAX_FAILED_LOGINS)

            self.assertGreater(overflow_429s, 0)

            # client-0's lockout was NOT evicted by the flood from other addresses
            with self.assertRaises(auth.HTTPException) as ctx:
                self.login_admin("192.0.2.0")
            self.assertEqual(ctx.exception.status_code, 429)

            # Known browser still logs in cleanly despite full failure table & locked overflow bucket
            token, _ = self.login_admin("192.0.2.250", device=known_device)
            self.assertEqual(self.store.user_for(token).username, "admin")

            # Known browser failures keep per-device tracking without exceeding max_failed_clients
            with self.assertRaises(auth.HTTPException) as ctx:
                self.store.login("admin", self.invalid_credential, "192.0.2.250", device=known_device)
            self.assertEqual(ctx.exception.status_code, 401)
            self.assertLessEqual(len(self.store._failed), 4)

        # Once the failure window expires, expired entries and overflow state are pruned
        with mock.patch("backend.auth.time.time", return_value=base_time + auth.FAILED_LOGIN_WINDOW + 1):
            token, _ = self.login_admin("192.0.2.0")
            self.assertEqual(self.store.user_for(token).username, "admin")
            self.assertEqual(self.store._failed, {})
            self.assertEqual(self.store._overflow_failed, [])

    def test_recovery_deletion_during_in_flight_login_does_not_recreate_auth_file(self):
        self.setup_admin()
        entered = threading.Event()
        release = threading.Event()
        real_hasher = auth._hasher

        def paused_verify(stored_hash, password):
            entered.set()
            release.wait(timeout=5)
            return real_hasher.verify(stored_hash, password)

        outcome = []

        def do_login():
            try:
                outcome.append(self.login_admin("10.0.0.4"))
            except auth.HTTPException as e:
                outcome.append(e.status_code)

        with mock.patch.object(auth, "_hasher", _HasherProxy(real_hasher, verify=paused_verify)):
            t = threading.Thread(target=do_login)
            t.start()
            self.assertTrue(entered.wait(timeout=2))
            os.remove(self.path)
            release.set()
            t.join(timeout=5)

        self.assertEqual(outcome, [409])
        self.assertFalse(os.path.exists(self.path))

    def test_concurrent_valid_logins_during_rehash_both_succeed(self):
        self.setup_admin()
        with open(self.path, encoding="utf-8") as f:
            old_hash = json.load(f)["password_hash"]

        barrier = threading.Barrier(2)
        real_hasher = auth._hasher
        verify_calls = []

        def synced_verify(stored_hash, password):
            verify_calls.append(stored_hash)
            res = real_hasher.verify(stored_hash, password)
            if stored_hash == old_hash:
                barrier.wait(timeout=5)
            return res

        outcomes = []
        outcomes_lock = threading.Lock()

        def do_login(ip):
            try:
                tok, dev = self.login_admin(ip)
                with outcomes_lock:
                    outcomes.append((200, tok, dev))
            except auth.HTTPException as e:
                with outcomes_lock:
                    outcomes.append((e.status_code, None, None))

        proxy = _HasherProxy(
            real_hasher,
            verify=synced_verify,
            needs_rehash=lambda h: h == old_hash,
        )
        with mock.patch.object(auth, "_hasher", proxy):
            t1 = threading.Thread(target=do_login, args=("10.0.0.21",))
            t2 = threading.Thread(target=do_login, args=("10.0.0.22",))
            t1.start()
            t2.start()
            t1.join(timeout=5)
            t2.join(timeout=5)

        self.assertEqual(sorted(r[0] for r in outcomes), [200, 200])
        # Both minted sessions must be valid and the stored hash updated once
        for _, tok, _ in outcomes:
            self.assertEqual(self.store.user_for(tok).username, "admin")
        with open(self.path, encoding="utf-8") as f:
            new_hash = json.load(f)["password_hash"]
        self.assertNotEqual(new_hash, old_hash)
        # Second login safely reverified against the new hash (3 total verifies across 2 logins)
        self.assertEqual(len(verify_calls), 3)
        self.assertEqual(self.store._in_flight, {})

    def test_concurrent_same_password_rotation_still_revokes_in_flight_login(self):
        self.setup_admin()
        admin_token = self.client.cookies.get(auth.SESSION_COOKIE)
        login_entered = threading.Event()
        login_release = threading.Event()
        real_hasher = auth._hasher

        def paused_verify(stored_hash, password):
            if not login_entered.is_set():
                login_entered.set()
                login_release.wait(timeout=5)
            return real_hasher.verify(stored_hash, password)

        login_outcome = []

        def in_flight_login():
            try:
                login_outcome.append(self.login_admin("10.0.0.30"))
            except auth.HTTPException as e:
                login_outcome.append(e.status_code)

        with mock.patch.object(auth, "_hasher", _HasherProxy(real_hasher, verify=paused_verify)):
            t = threading.Thread(target=in_flight_login)
            t.start()
            self.assertTrue(login_entered.wait(timeout=2))

            # Rotate to the SAME password to revoke all sessions/devices
            response = self.client.post(
                "/api/auth/password",
                json={"current_password": self.admin["password"], "new_password": self.admin["password"]},
            )
            self.assertEqual(response.status_code, 200)
            new_token = response.cookies[auth.SESSION_COOKIE]
            self.assertEqual(self.store.user_for(new_token).username, "admin")

            login_release.set()
            t.join(timeout=5)

        # password_version bumped, so the in-flight login MUST still be rejected with 401
        self.assertEqual(login_outcome, [401])
        self.assertEqual(self.store._in_flight, {})


if __name__ == "__main__":
    unittest.main()
