"""Dashboard users, their roles and what those open (#64).

Run from the repo root: python -m unittest discover backend/tests
"""
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from backend import access, auth, main
from backend.tests.test_auth import ADMIN, AuthTestCase, make_app

PASSWORD = "battery staple"
# Endpoints that only admins may use. A new endpoint has to go either here or in access.MEMBER_ROUTES.
ADMIN_ONLY = {
    ("GET", "/api/auth/tokens"), ("POST", "/api/auth/tokens"), ("DELETE", "/api/auth/tokens/{token_id}"),
    ("GET", "/api/auth/users"), ("POST", "/api/auth/users"), ("PUT", "/api/auth/users/{user_id}"),
    ("POST", "/api/auth/users/{user_id}/reset"), ("DELETE", "/api/auth/users/{user_id}"),
    ("GET", "/api/tours"), ("PUT", "/api/tours"),
    ("GET", "/api/system/disk"), ("GET", "/api/system/check-updates"), ("POST", "/api/system/update"),
    ("GET", "/api/system/diagnostics"), ("GET", "/api/system/diagnostics/download"),
    ("GET", "/api/modpacks/memory"), ("GET", "/api/modpacks/server-pack"), ("GET", "/api/mods/search/technic"), ("GET", "/api/mods/technic/{slug}/versions"), ("GET", "/api/game-ports"), ("GET", "/api/server-properties/fields"),
    ("POST", "/api/instances"), ("POST", "/api/instances/import"), ("DELETE", "/api/instances/{instance_id}"),
    ("POST", "/api/instances/{instance_id}/group"), ("POST", "/api/instances/{instance_id}/rename"),
    ("POST", "/api/instances/{instance_id}/duplicate"), ("POST", "/api/instances/{instance_id}/export"),
    ("GET", "/api/instances/{instance_id}/export"), ("GET", "/api/instances/{instance_id}/export/{token}"),
    ("DELETE", "/api/groups/{group_name}"), ("POST", "/api/groups/{group_name}/rename"),
    ("GET", "/api/trash"), ("DELETE", "/api/trash/{token}"), ("POST", "/api/trash/{token}/restore"),
    ("PUT", "/api/settings"),
    ("GET", "/api/settings/curseforge"), ("PUT", "/api/settings/curseforge"), ("DELETE", "/api/settings/curseforge"),
    ("GET", "/api/settings/hostnames"), ("PUT", "/api/settings/hostnames"),
    ("GET", "/api/settings/discord"), ("PUT", "/api/settings/discord"), ("DELETE", "/api/settings/discord"), ("POST", "/api/settings/discord/test"),
    ("GET", "/api/schedules"), ("POST", "/api/schedules"), ("PUT", "/api/schedules/{schedule_id}"), ("DELETE", "/api/schedules/{schedule_id}"),
    ("GET", "/api/files"), ("GET", "/api/file/content"), ("GET", "/api/files/download"),
    *(("POST", f"/api/files/{action}") for action in ("create", "rename", "move", "copy", "delete", "upload")),
}


def user(role="operator", **granted):
    return access.User("0" * 16, "kim", role, {("*" if k == "ALL" else k): tuple(v) for k, v in granted.items()})


def filled(path):
    """An endpoint's path for the server "alpha"."""
    return path.replace("{instance_id}", "alpha").replace("{provider}", "modrinth").replace("{", "").replace("}", "")


class RouteTests(unittest.TestCase):
    # Those of routers are only in the schema, and those left out of the schema only in the routes
    ENDPOINTS = sorted({(method, route.path) for route in main.app.routes if getattr(route, "path", "").startswith("/api/")
                        for method in getattr(route, "methods", None) or ()}
                       | {(method.upper(), path) for path, methods in main.app.openapi()["paths"].items() if path.startswith("/api/")
                          for method in methods})

    def test_every_endpoint_is_decided_on(self):
        everything = user(ALL=access.PERMISSIONS)
        for method, path in self.ENDPOINTS:
            if path in auth.PUBLIC_PATHS:
                continue
            with self.subTest(method=method, path=path):
                self.assertNotEqual(access.allowed(everything, method, filled(path)), (method, path) in ADMIN_ONLY)
        self.assertLessEqual(ADMIN_ONLY, set(self.ENDPOINTS))

    def test_every_listed_route_exists(self):
        paths = [(method, filled(path)) for method, path in self.ENDPOINTS]
        for method, pattern, _ in access.MEMBER_ROUTES:
            with self.subTest(method=method, path=pattern.pattern):
                self.assertTrue(any(m == method and pattern.fullmatch(p) for m, p in paths))

    def test_admins_may_do_everything(self):
        for method, path in self.ENDPOINTS:
            self.assertTrue(access.allowed(access.ISOPOD, method, filled(path)))

    def test_each_permission_opens_only_its_own(self):
        examples = {
            "control": ("POST", "/api/instances/alpha/start"),
            "console": ("POST", "/api/instances/alpha/command"),
            "files": ("PUT", "/api/instances/alpha/file/content"),
            "backups": ("POST", "/api/instances/alpha/backups/world.zip/restore"),
            "configure": ("PUT", "/api/instances/alpha/config"),
        }
        self.assertEqual(set(examples), set(access.PERMISSIONS))
        for granted in access.PERMISSIONS:
            for needed, request in examples.items():
                with self.subTest(granted=granted, needed=needed):
                    self.assertEqual(access.allowed(user(alpha=[granted]), *request), granted == needed)

    def test_only_on_the_servers_it_is_for(self):
        kim = user(alpha=["control"], beta=[])
        self.assertTrue(access.allowed(kim, "GET", "/api/instances/beta/status"))
        self.assertFalse(access.allowed(kim, "POST", "/api/instances/beta/start"))
        # get_instance_path would read the second one as alpha too
        for other in ("gamma", "al!pha", "alpha/../beta", "", "*"):
            self.assertFalse(access.allowed(kim, "GET", f"/api/instances/{other}/status"), other)

    def test_a_viewer_only_looks(self):
        # Also if the file says otherwise
        kim = user("viewer", ALL=access.PERMISSIONS)
        self.assertTrue(access.allowed(kim, "GET", "/api/instances/alpha/status"))
        for method, path in self.ENDPOINTS:
            if method != "GET" and not path.startswith("/api/auth/"):
                self.assertFalse(access.allowed(kim, method, filled(path)), path)

    def test_a_download_needs_files_too(self):
        # A snapshot has the Compose file and server.properties in it
        request = ("GET", "/api/instances/alpha/backups/snapshot-1.zip")
        self.assertFalse(access.allowed(user(alpha=["backups"]), *request))
        self.assertFalse(access.allowed(user(alpha=["files"]), *request))
        self.assertTrue(access.allowed(user(alpha=["backups", "files"]), *request))

    def test_schedules_need_all_they_can_do(self):
        request = ("POST", "/api/instances/alpha/schedules")
        self.assertFalse(access.allowed(user(alpha=["control"]), *request))
        self.assertFalse(access.allowed(user(alpha=["console", "configure"]), *request))
        self.assertTrue(access.allowed(user(alpha=["control", "console"]), *request))
        # Not half of it on one server and half on another
        self.assertFalse(access.allowed(user(alpha=["control"], beta=["console"]), "POST", "/api/schedules/preview"))


class UserTests(AuthTestCase):
    def setUp(self):
        super().setUp()
        self.setup_admin()

    def add(self, username="kim", role="operator", granted=None):
        res = self.client.post("/api/auth/users", json={"username": username, "role": role, "access": {"alpha": ["control"]} if granted is None else granted})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def accept(self, code, password=PASSWORD):
        client = TestClient(make_app(self.store))
        res = client.post("/api/auth/invite/accept", json={"code": code, "password": password})
        self.assertEqual(res.status_code, 200, res.text)
        return client

    def login(self, username, password, client=None):
        return (client or TestClient(make_app(self.store))).post("/api/auth/login", json={"username": username, "password": password})

    def test_an_invited_user_chooses_a_password_and_is_logged_in(self):
        made = self.add()
        self.assertTrue(made["invited"])
        # Nobody can log in as them before, and the file doesn't have the code
        self.assertEqual(self.login("kim", "").status_code, 401)
        self.assertNotIn(made["code"], json.dumps(self.read_file()))
        guest = TestClient(make_app(self.store))
        self.assertEqual(guest.post("/api/auth/invite", json={"code": made["code"]}).json(), {"username": "kim"})
        self.assertEqual(guest.post("/api/auth/invite/accept", json={"code": made["code"], "password": "short"}).status_code, 400)
        kim = self.accept(made["code"])
        self.assertEqual(kim.get("/api/auth/status").json(), {
            "setup_required": False, "authenticated": True, "username": "kim", "role": "operator", "access": {"alpha": ["control"]}, "language": None})
        self.assertEqual(self.login("KIM", PASSWORD).status_code, 200)
        # The code is used up
        self.assertEqual(guest.post("/api/auth/invite/accept", json={"code": made["code"], "password": "another password"}).status_code, 404)

    def test_an_invite_expires(self):
        code = self.add()["code"]
        with mock.patch.object(auth.time, "time", return_value=time.time() + auth.INVITE_TTL + 1):
            self.assertEqual(self.client.post("/api/auth/invite", json={"code": code}).status_code, 404)
        self.assertEqual(self.client.post("/api/auth/invite", json={"code": ""}).status_code, 404)

    def test_one_invite_makes_one_password(self):
        code, results = self.add()["code"], []
        barrier = threading.Barrier(2)

        def accept(password):
            barrier.wait()
            try:
                self.store.accept_invite(code, password)
                results.append("ok")
            except auth.HTTPException as e:
                results.append(e.status_code)
        threads = [threading.Thread(target=accept, args=(f"password number {i}",)) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(results, key=str), [404, "ok"])

    def test_only_admins_manage_users_and_tokens(self):
        kim = self.accept(self.add(role="operator", granted={"*": list(access.PERMISSIONS)})["code"])
        for method, path in (("GET", "/users"), ("POST", "/users"), ("GET", "/tokens"), ("POST", "/tokens")):
            self.assertEqual(kim.request(method, "/api/auth" + path, json={}).status_code, 403)
        # Also without the middleware in front
        token = kim.cookies.get(auth.SESSION_COOKIE)
        for call in (lambda: self.store.list_users(token), lambda: self.store.create_api_token(token, "x", ["read"]),
                     lambda: self.store.add_user(token, "eve", "admin", {})):
            with self.assertRaises(auth.HTTPException) as refused:
                call()
            self.assertEqual(refused.exception.status_code, 403)

    def test_changes_count_at_once(self):
        made = self.add()
        kim = self.accept(made["code"])
        token = kim.cookies.get(auth.SESSION_COOKIE)
        url = f"/api/auth/users/{made['id']}"
        self.assertEqual(self.client.put(url, json={"role": "viewer", "access": {"beta": ["files"]}}).json()["access"], {"beta": []})
        self.assertEqual(self.store.user_for(token).access, {"beta": ()})
        self.assertEqual(self.client.put(url, json={"role": "admin", "access": {}}).status_code, 200)
        self.assertEqual(kim.get("/api/auth/users").status_code, 200)
        self.assertEqual(self.client.delete(url).status_code, 200)
        self.assertEqual(kim.get("/api/instances").status_code, 401)
        self.assertEqual(self.login("kim", PASSWORD).status_code, 401)
        self.assertEqual(self.client.delete(url).status_code, 404)

    def test_a_reset_ends_logins_and_the_old_password(self):
        made = self.add()
        kim = self.accept(made["code"])
        code = self.client.post(f"/api/auth/users/{made['id']}/reset").json()["code"]
        self.assertEqual(kim.get("/api/instances").status_code, 401)
        self.assertEqual(self.login("kim", PASSWORD).status_code, 401)
        self.accept(code, "a new password")
        self.assertEqual(self.login("kim", "a new password").status_code, 200)

    def test_nobody_locks_the_owner_or_themselves_out(self):
        lee = self.add("lee", "admin", {})
        client = self.accept(lee["code"])
        for user_id in (auth.OWNER, lee["id"]):
            for method, path in (("PUT", ""), ("POST", "/reset"), ("DELETE", "")):
                res = client.request(method, f"/api/auth/users/{user_id}{path}", json={"role": "viewer", "access": {"*": []}})
                self.assertEqual(res.status_code, 403, (user_id, method, path))
        self.assertEqual([(u["username"], u["owner"], u["you"]) for u in client.get("/api/auth/users").json()],
                         [("admin", True, False), ("lee", False, True)])

    def test_bad_names_and_access_are_refused(self):
        for body in ({"username": "ADMIN"}, {"username": "a b"}, {"username": ""}, {"role": "root"}, {"access": {}},
                     {"access": {"alpha": ["fly"]}}, {"access": {"al!pha": []}}, {"access": {"*": [], "alpha": []}}):
            res = self.client.post("/api/auth/users", json={"username": "kim", "role": "operator", "access": {"alpha": []}, **body})
            self.assertIn(res.status_code, (400, 409), body)
        self.add()
        self.assertEqual(self.client.post("/api/auth/users", json={"username": "Kim", "role": "admin"}).status_code, 409)
        self.assertEqual(len(self.read_file()["users"]), 1)

    def test_each_user_has_their_own_language(self):
        kim = self.accept(self.add()["code"])
        self.assertEqual(kim.put("/api/auth/language", json={"language": "es"}).status_code, 200)
        self.assertEqual(kim.get("/api/auth/status").json()["language"], "es")
        self.assertIsNone(self.client.get("/api/auth/status").json()["language"])
        self.client.put("/api/auth/language", json={"language": "de"})
        self.assertEqual(kim.get("/api/auth/status").json()["language"], "es")

    def test_each_user_has_their_own_logins(self):
        kim = self.accept(self.add()["code"])
        self.login("kim", PASSWORD)
        self.assertEqual(len(kim.get("/api/auth/sessions").json()), 2)
        [admins] = self.client.get("/api/auth/sessions").json()
        self.assertEqual(kim.delete(f"/api/auth/sessions/{admins['id']}").status_code, 404)
        res = kim.post("/api/auth/password", json={"current_password": PASSWORD, "new_password": "a new password"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(kim.get("/api/auth/sessions").json()), 1)
        self.assertEqual(self.client.get("/api/instances").status_code, 200)
        self.assertEqual(self.login(**ADMIN).status_code, 200)
        self.assertEqual(kim.post("/api/auth/logout").status_code, 200)
        self.assertEqual(kim.get("/api/instances").status_code, 401)

    def test_an_older_isopod_does_not_let_them_in_as_the_admin(self):
        kim = self.accept(self.add()["code"])
        # It only knows the sessions, devices and password at the top level
        self.assertNotIn(auth._token_hash(kim.cookies.get(auth.SESSION_COOKIE)), self.read_file()["sessions"])
        self.assertNotIn(auth._token_hash(kim.cookies.get(auth.DEVICE_COOKIE)), self.read_file()["devices"])

    def test_a_user_gets_no_extra_guesses_at_the_admins_password(self):
        kim = self.accept(self.add()["code"])
        # Neither a counter of their own, nor by logging in in between
        for attempt in range(auth.MAX_FAILED_LOGINS):
            self.assertEqual(self.login("admin", "nope", kim if attempt % 2 else None).status_code, 401)
            if attempt == auth.MAX_FAILED_LOGINS - 2:
                self.assertEqual(self.login("kim", PASSWORD).status_code, 200)
        self.assertEqual(self.login("admin", "nope").status_code, 429)
        self.assertEqual(self.login("admin", "nope", kim).status_code, 429)
        # On their own account their browser still has one
        self.assertEqual(self.login("kim", PASSWORD, kim).status_code, 200)

    def test_unknown_names_take_as_long_as_known_ones(self):
        self.add()  # Has no password yet
        with mock.patch.object(auth, "_hasher") as hasher:
            hasher.verify.side_effect = auth.VerificationError
            for name in ("admin", "kim", "nobody"):
                self.assertEqual(self.login(name, "nope").status_code, 401)
            self.assertEqual(hasher.verify.call_count, 3)

    def test_damaged_users_are_locked_out_without_harm_to_others(self):
        kim, lee = self.add(), self.add("lee")
        self.accept(kim["code"])
        data = self.read_file()
        data["users"][lee["id"]]["access"] = {"alpha": ["control", "fly"], "al!pha": ["files"], "beta": "files"}
        data["users"][kim["id"]]["role"] = "root"
        data["users"]["x"] = "nonsense"
        self.write_file(data)
        self.assertEqual(self.login("kim", PASSWORD).status_code, 401)
        [_, shown] = self.client.get("/api/auth/users").json()
        self.assertEqual((shown["username"], shown["access"]), ("lee", {"alpha": ["control"]}))

    def test_a_long_answer_ends_when_its_permission_does(self):
        made = self.add(granted={"alpha": ["console"]})
        cookie = self.accept(made["code"]).cookies.get(auth.SESSION_COOKIE)
        middleware = auth.AuthMiddleware(None, self.store)
        request = (None, cookie, "GET", "/api/instances/alpha/console/stream")
        self.assertTrue(middleware._still_allowed(*request))
        self.client.put(f"/api/auth/users/{made['id']}", json={"role": "operator", "access": {"alpha": ["control"]}})
        self.assertFalse(middleware._still_allowed(*request))

    def test_access_follows_a_rename_and_not_the_id(self):
        made = self.add(granted={"alpha": ["control"], "beta": ["files"]})

        def granted():
            return self.read_file()["users"][made["id"]]["access"]
        self.store.rename_server("alpha", "beta")
        self.assertEqual(granted(), {"beta": ["control"]})
        self.store.rename_server("gone", "beta")
        self.assertEqual(granted(), {})


class ServerTests(unittest.TestCase):
    """What a user gets from the real endpoints."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.enterContext(mock.patch.object(main, "SERVERS_DIR", self.tmp))
        self.user = user(alpha=["files"])
        self.enterContext(mock.patch.object(main.auth_store, "user_for", side_effect=lambda token: self.user))
        self.enterContext(mock.patch.object(main.auth_store, "use_is_due", return_value=False))
        self.enterContext(mock.patch.object(main.auth_store, "path", os.path.join(self.tmp, ".isopod_auth.json")))
        for server, group in (("alpha", "Friends"), ("beta", "Secret")):
            os.makedirs(os.path.join(self.tmp, server, "data"))
            self.write(f"{server}/docker-compose.yml", "services: {mc: {image: itzg/minecraft-server}}")
            self.write(f"{server}/isopod-meta.json", json.dumps({"group": group}))
        self.write("alpha/data/server.properties", "motd=hi")
        self.client = TestClient(main.app)
        self.base = "/api/instances/alpha"

    def write(self, path, text):
        with open(os.path.join(self.tmp, path), "w", encoding="utf-8") as f:
            f.write(text)

    def test_lists_only_what_they_can_see(self):
        [shown] = self.client.get("/api/instances").json()
        self.assertEqual((shown["id"], shown["path"]), ("alpha", ""))
        self.assertEqual(self.client.get("/api/groups").json(), ["Friends", "No group"])
        usage = {"instances": {"alpha": {"cpu": 1}, "beta": {"cpu": 2}}, "total": {}, "memory_check": {}}
        with mock.patch.object(main, "shared_docker_check", return_value=usage):
            self.assertEqual(self.client.get("/api/resources").json(), {"instances": {"alpha": {"cpu": 1}}})
        self.assertEqual(set(self.client.get("/api/settings").json()), set(main.MEMBER_SETTINGS))
        self.assertEqual(self.client.get("/api/instances/beta/files").status_code, 403)

    def test_an_admin_still_gets_everything(self):
        self.user = access.ISOPOD
        self.assertEqual(len(self.client.get("/api/instances").json()), 2)
        self.assertIn("backupsPath", self.client.get("/api/settings").json())
        names = {item["name"] for item in self.client.get(self.base + "/files").json()["items"]}
        self.assertIn("docker-compose.yml", names)

    def test_the_memory_check_only_leaves_out_their_own_server(self):
        self.user = user(alpha=["configure"], beta=["control"])
        with mock.patch.object(main, "get_docker_client", return_value=mock.Mock()), \
                mock.patch.object(main.resource_usage, "running_instances", return_value={}):
            def check(**params):
                return self.client.get("/api/system/memory-check", params=params).status_code
            self.assertEqual([check(), check(instance_id="alpha"), check(instance_id="beta"), check(instance_id="gamma")], [200, 200, 403, 403])
            self.user = access.ISOPOD
            self.assertEqual(check(instance_id="beta"), 200)

    def test_a_modpack_update_restarts_only_for_who_may_restart(self):
        def update(restart):
            return self.client.post(self.base + "/modpack/update", json={"version_id": "x", "restart": restart}).status_code
        self.user = user(alpha=["configure"])
        with mock.patch.object(main, "modpack_env", return_value=({}, {})), \
                mock.patch.object(main.modpacks, "load_target", side_effect=main.modpacks.ModpackError("reached", 418)):
            self.assertEqual([update(True), update(False)], [403, 418])
            self.user = user(alpha=["configure", "control"])
            self.assertEqual(update(True), 418)

    def test_files_stay_in_the_data_folder(self):
        os.symlink("..", os.path.join(self.tmp, "alpha", "data", "up"))
        self.assertEqual([i["name"] for i in self.client.get(self.base + "/files").json()["items"]], ["data"])
        listed = self.client.get(self.base + "/files", params={"path": "data"}).json()
        self.assertEqual((listed["path"], {i["name"] for i in listed["items"]}), ("data", {"server.properties", "up"}))
        for outside in ("isopod-meta.json", "data/../isopod-meta.json", "/isopod-meta.json", "data\\..\\isopod-meta.json", "data/up/isopod-meta.json", "../beta/isopod-meta.json", "database", "backups"):
            calls = [
                self.client.get(self.base + "/file/content", params={"path": outside}),
                self.client.get(self.base + "/files/download", params={"path": outside}),
                self.client.get(self.base + "/files/download", params={"paths": ["data/server.properties", outside]}),
                self.client.put(self.base + "/file/content", json={"path": outside, "content": "{}"}),
                self.client.post(self.base + "/files/delete", json={"paths": [outside]}) if "up" not in outside.split("/") else None,
                self.client.post(self.base + "/files/rename", json={"path": outside, "new_name": "x"}) if "up" not in outside.split("/") else None,
                self.client.post(self.base + "/files/copy", json={"source_paths": [outside], "destination_dir": "data"}),
                self.client.post(self.base + "/files/move", json={"source_paths": ["data/server.properties"], "destination_dir": outside}),
                self.client.post(self.base + "/files/create", json={"path": outside, "name": "x"}),
                self.client.post(self.base + "/files/upload", data={"path": outside}, files={"files": ("x", b"x")}),
            ]
            for index, res in enumerate(calls):
                if res is not None:
                    self.assertEqual(res.status_code, 403, (outside, index, res.text))
        # The whole folder, with everything in it
        self.assertEqual(self.client.get(self.base + "/files/download").status_code, 403)
        for name in ("../x", "../../x"):
            self.assertEqual(self.client.post(self.base + "/files/create", json={"path": "data", "name": name}).status_code, 403)
            self.assertEqual(self.client.post(self.base + "/files/rename", json={"path": "data/server.properties", "new_name": name}).status_code, 403)
        self.assertEqual(sorted(os.listdir(os.path.join(self.tmp, "alpha"))), ["data", "docker-compose.yml", "isopod-meta.json"])

    def test_files_in_the_data_folder_work(self):
        def post(action, **body):
            res = self.client.post(f"{self.base}/files/{action}", json=body)
            self.assertEqual(res.status_code, 200, res.text)
            return res.json()
        post("create", path="data", name="config", is_dir=True)
        post("copy", source_paths=["data/server.properties"], destination_dir="data/config")
        post("rename", path="data/config/server.properties", new_name="a.txt")
        post("move", source_paths=["data/config/a.txt"], destination_dir="data")
        self.assertEqual(self.client.get(self.base + "/file/content", params={"path": "data/a.txt"}).json(), {"content": "motd=hi"})
        self.assertEqual(self.client.get(self.base + "/files/download", params={"path": "data/a.txt"}).content, b"motd=hi")
        self.assertEqual(self.client.put(self.base + "/file/content", json={"path": "data/a.txt", "content": "bye"}).status_code, 200)
        self.assertEqual(post("delete", paths=["data/a.txt", "data/gone"])["deleted"], ["data/a.txt"])
        self.assertEqual(self.client.post(self.base + "/files/delete", json={"paths": ["data"]}).status_code, 400)

    def test_a_new_server_is_closed_to_who_could_use_the_old_one(self):
        self.enterContext(mock.patch.object(main.auth_store, "code_path", os.path.join(self.tmp, ".isopod_setup_code")))
        owner, _ = main.auth_store.setup("admin", PASSWORD, main.auth_store.setup_code())
        with mock.patch.object(main.auth_store, "user_for", wraps=auth.AuthStore(main.auth_store.path).user_for):
            _, kim = main.auth_store.add_user(owner, "kim", "operator", {"old": ["files"], "alpha": ["files"]})
            self.assertEqual(main.new_instance_dir("Old")[0], "old")
            shown = next(u for u in main.auth_store.list_users(owner) if u["id"] == kim["id"])
        self.assertEqual(shown["access"], {"alpha": ["files"]})


if __name__ == "__main__":
    unittest.main()
