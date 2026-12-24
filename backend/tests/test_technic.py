"""Technic modpacks, made into servers from their server packs (#44)."""
import asyncio
import hashlib
import io
import json
import os
import socket
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
from backend import main, memory_advice, public_http, technic


def make_zip(files):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        for name, content in files.items():
            z.writestr(name, content)
    return data.getvalue()


def forge(version):
    return make_zip({"fmlversion.properties": f"#Fri, 22 Feb 2013\nfmlbuild.mcversion={version}\n", "cpw/mods/fml/x.class": ""})


LIBRARY = b"an old library"
HOST = "https://packs.example.com"
OLD = {"Tekkit.jar": forge("1.6.4"), "minecraft_server.1.6.4.jar": "vanilla", "launch.sh": "#!/bin/sh\njava -Xmx3G -Xms2G -jar Tekkit.jar nogui",
       "mods/a.jar": "a1", "mods/b.zip": "b1", "config/a.cfg": "x=1", "libraries/x/y.jar": "lib", "eula.txt": "eula=true", "ops.json": "[]",
       "server.properties": "allow-flight=true\nserver-port=1234\nmotd=Pack\n", "logs/latest.log": "old"}


class Technic:
    def __init__(self, packs):
        self.packs, self.requests, self.down, self.library = packs, [], False, LIBRARY

    def __call__(self, request):
        self.requests.append(str(request.url).split("?")[0])
        host, name = request.url.host, request.url.path.rpartition("/")[2]
        if host == "api.technicpack.net":
            if self.down:
                return httpx.Response(503)
            assert request.url.params["build"]
            if name in ("search", "trending"):
                return httpx.Response(200, json={"modpacks": [{"slug": slug, "iconUrl": f"https://cdn.technicpack.net/{slug}.png?1"} for slug in self.packs]
                                                 + [{"slug": "../x"}, {"slug": 5}, "x"]})
            version = self.packs.get(name)
            if version is None:
                return httpx.Response(200, json={"error": "Modpack does not exist"})
            return httpx.Response(200, json={"name": name, "displayName": name.title(), "user": "sct", "installs": 5, "minecraft": "1.4.7", **version[0]})
        if host == "mirror.technicpack.net":
            return httpx.Response(200, content=self.library)
        data = next((data for info, data in self.packs.values() if (info.get("serverPackUrl") or "").endswith(request.url.path)), None)
        return httpx.Response(200, content=data) if data is not None else httpx.Response(404)


def pack(files, version="1.0", url=f"{HOST}/pack.zip", **info):
    return {"version": version, "serverPackUrl": url, **info}, make_zip(files) if isinstance(files, dict) else files


class LayoutTests(unittest.TestCase):
    def layout(self, files, fallback=""):
        return technic.layout(io.BytesIO(make_zip(files)), fallback)

    def test_what_real_packs_look_like(self):
        for name, files, fallback, expected in [
            ("renamed Forge", OLD, "1.4.7", ("", "Tekkit.jar", "1.6.4", "FORGE", (), 2)),
            ("Forge by its name", {"forge-1.12.2-14.23.5.2860.jar": make_zip({"net/minecraftforge/x.class": ""}), "minecraft_server.1.12.2.jar": "", "mods/a.jar": "",
                                   "LaunchServer.sh": "java -server -Xmx3G -Dfml.queryResult=confirm -jar forge-1.12.2-14.23.5.2860.jar nogui\r\n"}, "1.4.7",
             ("", "forge-1.12.2-14.23.5.2860.jar", "1.12.2", "FORGE", ("-Dfml.queryResult=confirm",), 1)),
            ("Fabric in a folder", {"P/Fab.jar": make_zip({"fabric-server-launch.properties": ""}), "P/MC.jar": "", "P/mods/a.jar": "", "P/run.sh": "java -jar Fab.jar",
                                    "P/libraries/net/fabricmc/intermediary/1.19.2/i.jar": ""}, "", ("P/", "Fab.jar", "1.19.2", "FABRIC", (), 1)),
            ("Fabric's own launcher", {"f.jar": make_zip({"install.properties": "fabric-loader-version=0.16\ngame-version=1.20.1"}), "mods/a.jar": ""}, "",
             ("", "f.jar", "1.20.1", "FABRIC", (), 1)),
            ("no script", {"Forge.jar": forge("1.7.10"), "forge-installer.jar": "", "minecraft_server.jar": "", "mods/a.jar": ""}, "", ("", "Forge.jar", "1.7.10", "FORGE", (), 1)),
            ("something else", {"Thermos.jar": make_zip({"x": ""}), "mods/a.jar": ""}, "1.7.10", ("", "Thermos.jar", "1.7.10", "", (), 1)),
            ("backslashes", {"P\\F.jar": forge("1.5.2"), "P\\mods\\a.jar": ""}, "", ("P/", "F.jar", "1.5.2", "FORGE", (), 1)),
        ]:
            with self.subTest(name):
                self.assertEqual(tuple(self.layout(files, fallback))[:6], expected)

    def test_java_options_are_only_the_known_ones(self):
        script = ('java -Djava.security.properties=legacy.security -Dfml.queryResult="confirm" -Djava.security.manager=x -javaagent:evil.jar '
                  "-Dfml.core.libraries.mirror=http://x/%s -XX:OnError=reboot -jar F.jar nogui")
        options = self.layout({"F.jar": forge("1.5.2"), "mods/a.jar": "", "launch.sh": script}).java_options
        self.assertEqual(options, ("-Dfml.queryResult=confirm", "-Djava.security.properties=legacy.security"))
        for value in ("../x", "/etc/x", "$(reboot)", "a;b", "http://x", ".."):
            with self.subTest(value):
                script = f"java -Djava.security.properties={value} -jar F.jar"
                self.assertEqual(self.layout({"F.jar": forge("1.5.2"), "mods/a.jar": "", "launch.sh": script}).java_options, ())

    def test_what_cannot_be_started(self):
        for reason, files in [
            (technic.NO_MODS, {"F.jar": forge("1.5.2")}), (technic.NO_JAR, {"mods/a.jar": "", "run.sh": "java @libraries/args.txt"}),
            (technic.NO_JAR, {"mods/a.jar": "", "a.jar": forge("1.5.2"), "b.jar": forge("1.5.2")}), (technic.NO_MODS, {"F.jar": forge("1.5.2"), "mods/readme.txt": ""}),
            (technic.NO_JAR, {"mods/a.jar": "", "forge-1.7.10-installer.jar": forge("1.7.10"), "run.sh": "java -jar forge-1.7.10-installer.jar --installServer"}),
            (technic.NO_JAR, {"mods/a.jar": "", "x$(reboot).jar": forge("1.5.2")}), (technic.NO_JAR, {"mods/a.jar": "", "a.jar": make_zip({"x": ""})}),
        ]:
            with self.subTest(files=list(files)), self.assertRaises(technic.TechnicError) as e:
                self.layout(files)
            self.assertEqual(str(e.exception), reason)


    def test_a_script_can_run_the_installer_first(self):
        found = self.layout({"mods/a.jar": "", "forge-installer.jar": "x", "F.jar": forge("1.7.10"), "other.jar": "",
                             "run.sh": "java -jar forge-installer.jar --installServer\njava -jar F.jar nogui"})
        self.assertEqual(found.jar, "F.jar")

    def test_reads_only_so_many_scripts(self):
        with patch.object(technic, "MAX_SCRIPTS", 2), patch.object(technic, "_read", wraps=technic._read) as read, self.assertRaises(technic.TechnicError):
            self.layout({"mods/a.jar": "", "F.jar": forge("1.7.10"), "G.jar": "", **{f"{n}.sh": "" for n in range(9)}})
        self.assertEqual(read.call_count, 2)

    def test_a_list_of_too_many_files_is_not_read(self):
        many = make_zip({f"{n:0200}": "" for n in range(50)})
        with patch.object(technic, "MAX_DIRECTORY_BYTES", 5000), self.assertRaises(ValueError) as e:
            self.layout({"mods/a.jar": "", "F.jar": forge("1.7.10"), **{f"config/{n:0200}": "" for n in range(50)}})
        self.assertIn("too many files", str(e.exception))
        with patch.object(technic, "MAX_JAR_DIRECTORY_BYTES", 5000), self.assertRaises(ValueError) as e:
            self.layout({"mods/a.jar": "", "F.jar": many}, "1.7.10")
        self.assertIn("too many files", str(e.exception))


class PublicHttpTests(unittest.TestCase):
    """A pack's author chooses where its server pack is, and must not get at the home network."""

    def get(self, url, addresses, answer=lambda request: httpx.Response(200)):
        self.seen = []

        def handle(transport, request):
            self.seen.append((str(request.url), request.headers["host"], request.extensions.get("sni_hostname")))
            return answer(request)

        def look_up(host, port, **kwargs):
            if host not in addresses:
                raise socket.gaierror("unknown")
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port)) for address in addresses[host]]

        async def handle_async(transport, request):
            return handle(transport, request)

        async def get_async():
            async with httpx.AsyncClient(transport=public_http.AsyncPublicTransport(), follow_redirects=True) as client:
                return await client.get(url)
        with patch.object(public_http.socket, "getaddrinfo", look_up), patch.object(httpx.HTTPTransport, "handle_request", handle), \
                patch.object(httpx.AsyncHTTPTransport, "handle_async_request", handle_async):
            result = asyncio.run(get_async())
            with httpx.Client(transport=public_http.PublicTransport(), follow_redirects=True) as client:
                self.assertEqual(client.get(url).status_code, result.status_code)
            return result

    def test_uses_the_address_it_checked(self):
        self.assertEqual(self.get("https://a.example/x?y=1", {"a.example": ["2606:4700::1", "1.1.1.1"]}).status_code, 200)
        self.assertEqual(self.seen, [("https://1.1.1.1/x?y=1", "a.example", "a.example")] * 2)

    def test_refuses_addresses_at_home(self):
        for address in ("127.0.0.1", "10.0.0.1", "192.168.1.1", "172.17.0.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "224.0.0.1", "::1", "fd00::1", "fe80::1%en0",
                        "::ffff:192.168.1.1", "64:ff9b::c0a8:101", "2002:c0a8:0101::1"):
            with self.subTest(address), self.assertRaises(public_http.NotPublic):
                self.get("https://a.example/", {"a.example": [address]})
            self.assertEqual(self.seen, [])
        with self.assertRaises(public_http.NotPublic):
            self.get("https://a.example/", {"a.example": ["1.1.1.1", "192.168.1.1"]})
        with self.assertRaises(httpx.ConnectError):
            self.get("https://a.example/", {})

    def test_refuses_redirects_there(self):
        for target in ("https://router.example/", "http://b.example/"):
            with self.subTest(target), self.assertRaises(public_http.NotPublic):
                self.get("https://a.example/", {"a.example": ["1.1.1.1"], "b.example": ["1.1.1.1"], "router.example": ["192.168.1.1"]},
                         lambda request: httpx.Response(302, headers={"location": target}))
            self.assertEqual(len(self.seen), 1)
        found = self.get("https://a.example/", {"a.example": ["1.1.1.1"], "b.example": ["1.0.0.1"]},
                         lambda request: httpx.Response(302, headers={"location": "https://b.example/z"}) if request.headers["host"] == "a.example" else httpx.Response(200))
        self.assertEqual(found.status_code, 200)
        self.assertEqual(self.seen[-1], ("https://1.0.0.1/z", "b.example", "b.example"))


class TechnicServerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.servers = folder.name
        technic._packs.clear()
        technic._server_packs.clear()
        self.technic = Technic({})
        factory, sync_factory = httpx.AsyncClient, httpx.Client
        self.guarded = []

        def client(make):
            def build(**kw):
                # Only strangers' addresses go through the guard
                self.guarded.append(type(kw.get("transport")).__name__)
                return make(**{**kw, "transport": httpx.MockTransport(lambda request: self.technic(request))})
            return build
        library = {name: hashlib.sha1(LIBRARY, usedforsecurity=False).hexdigest() for name in ("argo.jar", "guava.jar")}
        for patcher in (
            patch.object(main, "SERVERS_DIR", self.servers), patch.object(main, "get_settings", return_value={}),
            patch.object(main.instance_compose, "uses_host_docker", return_value=False),
            patch.object(main.server_hardening, "prepare_data_dir"),
            patch.object(main.server_operations, "run", side_effect=lambda *a, **k: MagicMock(returncode=0, stderr="", stdout="")),
            patch.object(httpx, "AsyncClient", side_effect=client(factory)), patch.object(httpx, "Client", side_effect=client(sync_factory)),
            patch.object(technic, "LIBRARIES", {"1.4.7": library}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def create(self, slug="tekkit", **more):
        asyncio.run(main.create_instance(main.CreateInstanceRequest(**{"name": "Pack", "template": "VANILLA", "port": 25565, "version": None, "technic_id": slug,
                                                                       "modpack_version": "1.0", "eula_accepted": True, **more})))
        self.path = Path(self.servers, "pack")
        self.data = self.path / "data"
        return self.env()

    def env(self):
        return main.read_compose_env(str(self.path))

    def start(self):
        return asyncio.run(main.start_instance("pack"))

    def files(self):
        return {str(p.relative_to(self.data)) for p in self.data.rglob("*") if p.is_file()} - {".isopod-server-pack.json", "whitelist.json"}

    def versions(self, slug):
        return asyncio.run(main.get_technic_versions(slug))

    def failure(self, work, *args):
        with self.assertRaises(main.HTTPException) as e:
            work(*args)
        return e.exception.status_code, e.exception.detail

    # Finding

    def test_search_lists_packs_with_a_server_pack(self):
        self.technic.packs = {"tekkit": pack(OLD), "none": pack({}, url=None), "ftp": pack({}, url="ftp://x/y.zip")}
        found = asyncio.run(main.search_technic("tek"))
        self.assertEqual(found, [{"id": "tekkit", "name": "Tekkit", "summary": "", "author": "sct", "downloads": 5, "icon_url": "https://cdn.technicpack.net/tekkit.png?1",
                                  "url": "https://www.technicpack.net/modpack/tekkit", "provider": "technic"}])
        # Technic's own come first
        self.technic.packs["other"] = pack(OLD)
        self.assertEqual([hit["id"] for hit in asyncio.run(main.search_technic(""))], ["tekkit", "other"])
        self.technic.down = True
        technic._packs.clear()
        self.assertEqual(self.failure(lambda: asyncio.run(main.search_technic("x"))), (502, technic.NO_ANSWER))
        self.assertEqual(self.failure(lambda: asyncio.run(main.search_technic("x", "mod")))[0], 400)

    def test_version_says_what_the_server_pack_is_for(self):
        self.technic.packs = {"tekkit": pack(OLD), "none": pack({}, url=None), "page": pack(b"<html>", url=f"{HOST}/page"), "gone": ({"version": "1", "serverPackUrl": f"{HOST}/404"}, None)}
        found = self.versions("tekkit")
        # Technic itself says 1.4.7
        self.assertEqual([(v["id"], v["name"], v["game_versions"], v["loaders"], v["size"]) for v in found],
                         [("1.0", "Tekkit 1.0", ["1.6.4"], ["forge"], len(self.technic.packs["tekkit"][1]))])
        self.assertIn("PublicTransport", self.guarded)
        for slug, expected in [("none", (422, technic.NO_SERVER_PACK)), ("page", (422, technic.UNREADABLE)), ("gone", (422, technic.UNREADABLE)), ("nope", (404, technic.UNKNOWN_PACK)),
                               ("../search", (404, technic.UNKNOWN_PACK))]:
            with self.subTest(slug):
                self.assertEqual(self.failure(self.versions, slug), expected)
        self.assertNotIn("https://api.technicpack.net/modpack/../search", self.technic.requests)

    def test_memory_goes_by_the_mods(self):
        self.technic.packs = {"tekkit": pack({**OLD, **{f"mods/{n}.jar": "" for n in range(60)}})}
        with patch.object(main, "docker_host_memory", return_value=None):
            self.assertEqual(asyncio.run(main.suggest_modpack_memory("technic", "tekkit", "1.0"))["memory"], memory_advice.suggest(62)["memory"])

    # Creating

    def test_new_server(self):
        self.technic.packs = {"tekkit": pack({**OLD, "launch.sh": "java -Djava.security.properties=legacy.security -jar Tekkit.jar"})}
        env = self.create()
        self.assertEqual({key: env.get(key) for key in ("TYPE", "CUSTOM_SERVER", "VERSION", "ISOPOD_TECHNIC", "ISOPOD_TECHNIC_VERSION", "ISOPOD_MODPACK_LOADER", "MODRINTH_LOADER", "JVM_OPTS")},
                         {"TYPE": "CUSTOM", "CUSTOM_SERVER": "/data/Tekkit.jar", "VERSION": "1.6.4", "ISOPOD_TECHNIC": "tekkit", "ISOPOD_TECHNIC_VERSION": "1.0",
                          "ISOPOD_MODPACK_LOADER": "FORGE", "MODRINTH_LOADER": "forge", "JVM_OPTS": "-Djava.security.properties=legacy.security"})
        self.assertIn("-java8", (self.path / "docker-compose.yml").read_text())
        self.assertEqual(main.instance_mod_loader(env), "FORGE")

    def test_what_was_chosen_on_the_custom_tab_is_ignored(self):
        self.technic.packs = {"tekkit": pack(OLD)}
        env = self.create(template="SPIGOT", version="1.18", loader_version="5")
        self.assertEqual((env["TYPE"], env["VERSION"]), ("CUSTOM", "1.6.4"))
        self.assertNotIn("5", env.values())

    def test_newer_minecraft_keeps_the_other_java_options(self):
        self.technic.packs = {"tekkit": pack({"F.jar": make_zip({"fabric-server-launch.properties": ""}), "mods/a.jar": "", "minecraft_server.1.19.2.jar": "",
                                             "run.sh": "java -Dfml.queryResult=confirm -jar F.jar"})}
        self.assertEqual(self.create()["JVM_OPTS"], "--add-opens java.base/sun.misc=ALL-UNNAMED -Dfml.queryResult=confirm")
        self.assertIn("-java17", (self.path / "docker-compose.yml").read_text())

    def test_nothing_is_left_when_the_pack_cannot_be_used(self):
        self.technic.packs = {"tekkit": pack({}, url=None)}
        self.assertEqual(self.failure(self.create), (422, technic.NO_SERVER_PACK))
        self.assertEqual(os.listdir(self.servers), [])

    # Starting

    def test_first_start_unpacks_the_server(self):
        self.technic.packs = {"tekkit": pack(OLD)}
        self.create()
        self.assertEqual(self.start()["message"], "Started")
        self.assertEqual(self.files(), {"Tekkit.jar", "minecraft_server.1.6.4.jar", "mods/a.jar", "mods/b.zip", "config/a.cfg", "libraries/x/y.jar", "server.properties"})
        self.assertEqual((self.data / "server.properties").read_text(), "allow-flight=true\n")
        self.assertIn("AsyncPublicTransport", self.guarded)
        self.assertEqual([p.name for p in self.path.iterdir() if p.name.startswith(".server-pack-")], [])
        self.technic.requests.clear()
        self.start()
        self.assertEqual(self.technic.requests, [])

    def test_old_forge_gets_its_libraries(self):
        self.technic.packs = {"tekkit": pack({**OLD, "Tekkit.jar": forge("1.4.7"), "lib/argo.jar": "the pack's"})}
        self.create()
        self.technic.library = b"something else"
        self.assertEqual(self.failure(self.start)[0], 502)
        self.assertEqual(self.files(), set())
        self.technic.library = LIBRARY
        self.start()
        self.assertEqual((self.data / "lib" / "guava.jar").read_bytes(), LIBRARY)
        self.assertEqual((self.data / "lib" / "argo.jar").read_text(), "the pack's")

    def test_lost_mods_come_back_from_the_same_version(self):
        self.technic.packs = {"tekkit": pack(OLD), "old": pack(OLD, "1.0")}
        self.create()
        self.start()
        technic._packs.clear()
        self.technic.packs["tekkit"] = pack({**OLD, "mods/a.jar": "a2"}, "2.0", f"{HOST}/pack2.zip")
        for name in ("a.jar", "b.zip"):
            (self.data / "mods" / name).unlink()
        # Mods put settings here too
        (self.data / "mods" / "OCSLua").mkdir()
        (self.data / "mods" / "OCSLua" / "x.lua").write_text("")
        (self.data / "config" / "a.cfg").write_text("mine")
        self.start()
        self.assertEqual((self.data / "mods" / "a.jar").read_text(), "a1")
        self.assertEqual((self.data / "config" / "a.cfg").read_text(), "mine")

    def test_changing_the_version(self):
        self.technic.packs = {"tekkit": pack(OLD)}
        self.create()
        self.start()
        technic._packs.clear()
        new = {**OLD, "mods/a.jar": "a2", "New.jar": forge("1.7.10"), "launch.sh": "java -jar New.jar"}
        del new["Tekkit.jar"], new["mods/b.zip"]
        self.technic.packs["tekkit"] = pack(new, "2.0", f"{HOST}/pack2.zip")
        main.set_compose_env(str(self.path), {"ISOPOD_TECHNIC_VERSION": "1.5"})
        status, detail = self.failure(self.start)
        self.assertEqual(status, 409)
        self.assertIn("ISOPOD_TECHNIC_VERSION to 2.0", detail)
        self.assertEqual((self.data / "mods" / "a.jar").read_text(), "a1")
        main.set_compose_env(str(self.path), {"ISOPOD_TECHNIC_VERSION": "2.0"})
        self.start()
        self.assertEqual((self.data / "mods" / "a.jar").read_text(), "a2")
        self.assertFalse((self.data / "mods" / "b.zip").exists())
        self.assertEqual((self.env()["CUSTOM_SERVER"], self.env()["VERSION"]), ("/data/New.jar", "1.7.10"))
        self.assertEqual(main.describe_update({"ISOPOD_TECHNIC_VERSION": "1"}, {"ISOPOD_TECHNIC_VERSION": "2"}), "Before changing modpack version")

    def change_to(self, files, version="2.0", slug="tekkit"):
        technic._packs.clear()
        self.technic.packs[slug] = pack(files, version, f"{HOST}/{slug}-{version}.zip")
        main.set_compose_env(str(self.path), {"ISOPOD_TECHNIC": slug, "ISOPOD_TECHNIC_VERSION": version})

    def test_another_minecraft_version_gets_its_java_and_options(self):
        self.technic.packs = {"tekkit": pack({**OLD, "launch.sh": "java -Djava.security.properties=legacy.security -jar Tekkit.jar"})}
        self.create()
        self.start()
        main.set_compose_env(str(self.path), {"JVM_OPTS": "-Djava.security.properties=legacy.security -Dmine=1"})
        self.change_to({"New.jar": make_zip({"x": ""}), "minecraft_server.1.20.1.jar": "", "mods/a.jar": "a2", "run.sh": "java -Dfml.queryResult=confirm -jar New.jar"})
        self.start()
        env = self.env()
        self.assertIn("-java17", (self.path / "docker-compose.yml").read_text())
        self.assertEqual(env["JVM_OPTS"], "--add-opens java.base/sun.misc=ALL-UNNAMED -Dmine=1 -Dfml.queryResult=confirm")
        # This one has no loader that Isopod knows
        self.assertEqual([key for key in ("ISOPOD_MODPACK_LOADER", "MODRINTH_LOADER", "HYBRIDTYPE") if key in env], [])
        self.change_to(OLD, "3.0")
        self.start()
        self.assertIn("-java8", (self.path / "docker-compose.yml").read_text())
        self.assertEqual((self.env()["JVM_OPTS"], self.env()["HYBRIDTYPE"]), ("-Dmine=1", "forge"))

    def test_a_java_the_owner_chose_stays_when_mods_come_back(self):
        self.technic.packs = {"tekkit": pack(OLD)}
        self.create()
        main.set_compose_image(str(self.path), "itzg/minecraft-server:java11")
        self.start()
        self.assertIn("java11", (self.path / "docker-compose.yml").read_text())

    def test_cancelled_after_the_files_were_placed(self):
        self.technic.packs = {"tekkit": pack(OLD)}
        self.create()
        self.start()
        self.change_to({"New.jar": forge("1.7.10"), "mods/a.jar": "a2"})
        place = main.server_packs.place

        def cancel(*args, **kwargs):
            place(*args, **kwargs)
            raise main.HTTPException(status_code=409, detail="Cancelled")
        with patch.object(main.server_packs, "place", cancel):
            self.assertEqual(self.failure(self.start)[0], 409)
        self.assertEqual((self.data / "mods" / "a.jar").read_text(), "a2")
        self.start()
        self.assertEqual((self.env()["CUSTOM_SERVER"], self.env()["VERSION"]), ("/data/New.jar", "1.7.10"))
        self.technic.requests.clear()
        self.start()
        self.assertEqual(self.technic.requests, [])

    def test_going_back_after_a_cancelled_change(self):
        self.technic.packs = {"tekkit": pack(OLD)}
        self.create()
        self.start()
        self.technic.packs["still there"] = self.technic.packs["tekkit"]
        self.change_to({"New.jar": forge("1.7.10"), "mods/a.jar": "a2"})
        with patch.object(main, "set_compose_env", side_effect=main.HTTPException(status_code=409, detail="Cancelled")):
            self.failure(self.start)
        main.set_compose_env(str(self.path), {"ISOPOD_TECHNIC_VERSION": "1.0"})
        self.start()
        self.assertEqual((self.data / "mods" / "a.jar").read_text(), "a1")
        self.assertTrue((self.data / "Tekkit.jar").exists())

    def test_another_pack_with_the_same_version(self):
        self.technic.packs = {"tekkit": pack(OLD)}
        self.create()
        self.start()
        self.change_to({**OLD, "mods/a.jar": "the other pack's"}, "1.0", "hexxit")
        self.start()
        self.assertEqual((self.data / "mods" / "a.jar").read_text(), "the other pack's")

    def test_the_author_replaced_the_file(self):
        self.technic.packs = {"tekkit": pack(OLD)}
        self.create()
        new = {"P/New.jar": forge("1.7.10"), "P/mods/a.jar": "a2"}
        self.technic.packs["tekkit"] = pack(new)
        self.start()
        self.assertEqual((self.env()["CUSTOM_SERVER"], self.env()["VERSION"]), ("/data/New.jar", "1.7.10"))
        self.assertTrue((self.data / "New.jar").exists())

    def test_the_downloaded_file_decides(self):
        self.technic.packs = {"tekkit": pack(OLD)}
        self.create()
        looked = asyncio.run(technic.look(f"{HOST}/pack.zip", "1.4.7"))
        self.technic.packs["tekkit"] = pack({"New.jar": forge("1.7.10"), "mods/a.jar": "a2"})

        async def look(*args, **kwargs):
            return looked._replace(size=None)
        with patch.object(technic, "look", look):
            self.start()
        self.assertEqual(self.env()["CUSTOM_SERVER"], "/data/New.jar")

    def test_a_pack_with_only_zip_mods_is_installed_once(self):
        self.technic.packs = {"tekkit": pack({"Tekkit.jar": forge("1.6.4"), "mods/a.zip": "a", "mods/b.litemod": "b"})}
        self.create()
        self.start()
        self.technic.down = True
        self.technic.requests.clear()
        self.assertEqual(self.start()["message"], "Started")
        self.assertEqual(self.technic.requests, [])

    def test_a_failed_download_says_so_and_can_be_tried_again(self):
        self.technic.packs = {"tekkit": pack(OLD)}
        self.create()
        data = self.technic.packs["tekkit"][1]
        self.technic.packs["tekkit"] = self.technic.packs["tekkit"][0], None
        self.assertEqual(self.failure(self.start), (422, technic.UNREADABLE))
        self.technic.packs["tekkit"] = self.technic.packs["tekkit"][0], data
        self.start()
        self.assertIn("Tekkit.jar", self.files())

    def test_another_custom_server_is_left_alone(self):
        env = {"TYPE": "CUSTOM", "CUSTOM_SERVER": "/data/x.jar"}
        self.assertFalse(technic.is_pack(env))
        self.assertEqual(main.instance_mod_loader(env), "CUSTOM")


if __name__ == "__main__":
    unittest.main()
