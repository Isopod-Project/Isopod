"""Servers that run mods and plugins together: Mohist, Youer and Ketting (#87)."""
import asyncio
import hashlib
import io
import json
import os
import shutil
import tempfile
import unittest
import zipfile
from unittest import mock

import httpx
from fastapi import HTTPException, UploadFile

from backend import hybrids, instance_compose, main, server_hardening


def jar(name):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr(zipfile.ZipInfo("plugin.yml"), f"name: {name}\nversion: 1.0\nmain: x.Y\n")
    return data.getvalue()


class Web:
    """Answers httpx requests by URL, and records them."""
    def __init__(self, answers):
        self.answers = answers
        self.asked = []

    def __call__(self, request):
        self.asked.append(request)
        answer = self.answers.get(f"{request.url.host}{request.url.path}")
        if isinstance(answer, Exception):
            raise answer
        if callable(answer):
            answer = answer(request)
        if answer is None:
            return httpx.Response(404, json={})
        return httpx.Response(200, content=answer) if isinstance(answer, bytes) else httpx.Response(200, json=answer)

    def patch(self):
        real = httpx.AsyncClient

        def client(**kwargs):
            return real(transport=httpx.MockTransport(self), **kwargs)
        return mock.patch.object(httpx, "AsyncClient", client)


MOHIST = {
    "api.mohistmc.com/project/mohist/versions": [{"name": "1.21.1"}, {"name": "1.20.1"}, {"name": "1.12.2"}, {"name": "1.16.5"}],
    "api.mohistmc.com/project/mohist/1.20.1/builds": [{"id": 1060}, {"id": 1059}],
    "api.mohistmc.com/project/mohist/1.12.2/builds": [{"id": 389}],
    "api.mohistmc.com/project/mohist/1.16.5/builds": [{"id": 362}],
    "api.mohistmc.com/project/mohist/1.21.1/builds": [],
    "api.mohistmc.com/project/youer/versions": [{"name": "1.21.1"}],
    "api.mohistmc.com/project/youer/1.21.1/builds": [{"id": 1061}],
}


class VersionTests(unittest.TestCase):
    def offered(self, loader, version, answers=MOHIST):
        with Web(answers).patch():
            return [b["id"] for b in asyncio.run(main.get_loader_versions(loader, version))]

    def test_only_versions_with_builds_are_offered(self):
        self.assertEqual(self.offered("MOHIST", "1.20.1"), ["1060", "1059"])
        self.assertEqual(self.offered("MOHIST", "1.21.1"), [])
        self.assertEqual(self.offered("MOHIST", "26.3"), [])
        self.assertEqual(self.offered("YOUER", ""), ["1061"])
        self.assertEqual(self.offered("KETTING", "1.20.4"), ["latest"])
        self.assertEqual(self.offered("KETTING", "1.21.1"), [])

    def test_no_answer_does_not_count_as_no_builds(self):
        self.assertEqual(self.offered("MOHIST", "1.20.1", {"api.mohistmc.com/project/mohist/versions": httpx.ConnectError("offline")}), ["latest"])

    def test_latest_is_the_best_supported_version(self):
        self.assertEqual(asyncio.run(main.real_mc_version("latest", "MOHIST")), "1.20.1")
        self.assertEqual(asyncio.run(main.real_mc_version("latest", "YOUER")), "1.21.1")
        self.assertEqual(asyncio.run(main.real_mc_version("1.12.2", "MOHIST")), "1.12.2")


class ServerCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name
        self.enterContext(mock.patch.object(main, "SERVERS_DIR", tmp.name))
        self.enterContext(mock.patch.object(main, "validate_game_port", return_value=None))
        self.sync = self.enterContext(mock.patch.object(main, "sync_instance_mods_to_disk", mock.AsyncMock(return_value={})))
        self.snapshot = self.enterContext(mock.patch.object(main, "take_pre_update_snapshot", return_value=None))
        self.web = Web(dict(MOHIST))
        self.enterContext(self.web.patch())

    def service(self):
        with open(os.path.join(self.folder, "srv", "docker-compose.yml")) as f:
            service = instance_compose.read_yaml(f)["services"]["mc"]
        return service, main.env_as_dict(service["environment"])

    def create(self, template, version="latest", **options):
        return asyncio.run(main.create_instance(main.CreateInstanceRequest(
            name="srv", template=template, port=25565, version=version, eula_accepted=True, **options)))

    def refused(self, status, call, *args, **kwargs):
        with self.assertRaises(HTTPException) as caught:
            result = call(*args, **kwargs)
            if asyncio.iscoroutine(result):
                asyncio.run(result)
        self.assertEqual(caught.exception.status_code, status)
        return caught.exception.detail


class SettingsTests(ServerCase):
    def save(self, **changes):
        service, env = self.service()
        return asyncio.run(main.update_config("srv", main.InstanceConfig(image=service["image"], environment={**env, **changes})))

    def test_a_new_server_has_the_real_version_and_its_java(self):
        self.create("mohist", loader_version="1059")
        service, env = self.service()
        self.assertEqual((env["TYPE"], env["VERSION"], env["MOHIST_BUILD"]), ("MOHIST", "1.20.1", "1059"))
        self.assertTrue(service["image"].endswith("-java17"))

    def test_an_old_version_starts_on_java_8(self):
        self.create("mohist", "1.12.2")
        service, env = self.service()
        self.assertTrue(service["image"].endswith("-java8"))
        self.assertNotIn("JVM_OPTS", env)

    def test_a_version_without_builds_leaves_nothing_behind(self):
        for template, version in (("mohist", "1.21.1"), ("ketting", "1.21.1")):
            detail = self.refused(400, self.create, template, version)
            self.assertIn("no builds for Minecraft 1.21.1", detail)
            self.assertIn("1.20.1", detail)
        self.assertEqual(os.listdir(self.folder), [])

    def test_changing_to_a_hybrid_and_back_changes_version_and_java(self):
        self.create("fabric")
        before = self.service()
        answer = self.save(TYPE="MOHIST", MOHIST_BUILD="1060")
        service, env = self.service()
        self.assertEqual((env["VERSION"], env["MOHIST_BUILD"]), ("1.20.1", "1060"))
        self.assertTrue(service["image"].endswith("-java17"))
        self.assertEqual((answer["corrected"], answer["image"]), ({"VERSION": "1.20.1"}, service["image"]))
        self.save(TYPE="VANILLA", VERSION="26.3")
        self.assertTrue(self.service()[0]["image"].endswith("-java25"))
        # From a copy of the settings from before
        asyncio.run(main.update_config("srv", main.InstanceConfig(image=before[0]["image"], environment={**before[1], "TYPE": "MOHIST"})))
        asyncio.run(main.update_config("srv", main.InstanceConfig(image=before[0]["image"], environment={**before[1], "TYPE": "MOHIST"})))
        self.assertTrue(self.service()[0]["image"].endswith("-java17"))

    def test_a_build_of_another_version_or_server_is_not_kept(self):
        self.create("mohist", "1.20.1", loader_version="1060")
        self.save(MOTD="Hi")
        self.assertEqual(self.service()[1]["MOHIST_BUILD"], "1060")
        answer = self.save(VERSION="1.12.2")
        self.assertNotIn("MOHIST_BUILD", self.service()[1])
        self.assertEqual(answer["corrected"], {"MOHIST_BUILD": None})
        self.save(MOHIST_BUILD="389")
        self.save(TYPE="YOUER", VERSION="latest")
        self.assertNotIn("MOHIST_BUILD", self.service()[1])

    def test_a_plugin_server_keeps_its_plugins_as_a_hybrid_but_not_in_the_lists_of_mods(self):
        self.create("paper", "1.20.1")
        path = os.path.join(self.folder, "srv")
        lists = {"MODRINTH_PROJECTS": "vault:aBcD1234,shops", "MODRINTH_DISABLED": "chat", "CURSEFORGE_FILES": "123"}
        self.save(**lists)
        record = {"file": "Vault.jar", "mod_id": "vault", "project": "id-vault"}
        main.record_files(path, {"vault": {**record, "sha1": "x"}, "other": record}, "modrinth_files")
        answer = self.save(TYPE="MOHIST")
        self.assertFalse(lists.keys() & self.service()[1].keys())
        self.assertEqual(answer["corrected"], dict.fromkeys(lists))
        self.assertEqual(main.installed_plugins(path), {"vault": record})
        self.assertEqual(main.modrinth_installed_files(path), {"other": record})

    def test_a_hybrids_mods_come_back_after_a_time_as_a_plugin_server(self):
        self.create("mohist")
        path = os.path.join(self.folder, "srv")
        self.save(MODRINTH_PROJECTS="ferrite-core", MODRINTH_DISABLED="spark")
        record = {"file": "ferritecore.jar", "mod_id": "ferritecore", "project": "x", "sha1": "y"}
        main.record_files(path, {"ferrite-core": record}, "modrinth_files")
        os.makedirs(os.path.join(path, "data"), exist_ok=True)

        def written_by_the_image():
            for name in (main.image_mods.MANIFEST, main.image_mods.CURSEFORGE_MANIFEST):
                with open(os.path.join(path, "data", name), "w") as f:
                    f.write('{"files": ["mods/ferritecore.jar"]}')
        written_by_the_image()
        self.save(MOTD="Hi")
        self.assertEqual(len(os.listdir(os.path.join(path, "data"))), 2)
        self.save(TYPE="KETTING")
        self.assertEqual(self.service()[1]["MODRINTH_PROJECTS"], "ferrite-core")
        self.save(TYPE="PURPUR")
        self.assertNotIn("MODRINTH_PROJECTS", self.service()[1])
        # The image would delete the files listed there
        self.assertEqual(os.listdir(os.path.join(path, "data")), [])
        self.save(MODRINTH_PROJECTS="vault")
        written_by_the_image()
        answer = self.save(TYPE="MOHIST")
        self.assertEqual((self.service()[1]["MODRINTH_PROJECTS"], self.service()[1]["MODRINTH_DISABLED"]), ("ferrite-core", "spark"))
        self.assertEqual(answer["corrected"], {"MODRINTH_PROJECTS": "ferrite-core", "MODRINTH_DISABLED": "spark"})
        self.assertEqual(main.modrinth_installed_files(path), {"ferrite-core": record})
        self.assertEqual(os.listdir(os.path.join(path, "data")), [])

    def test_mods_do_not_come_back_for_another_version_or_loader(self):
        for back in ({"TYPE": "MOHIST", "VERSION": "1.12.2"}, {"TYPE": "YOUER", "VERSION": "1.21.1"}):
            with self.subTest(back):
                self.create("mohist")
                self.save(MODRINTH_PROJECTS="ferrite-core")
                self.save(TYPE="PAPER")
                self.save(**back)
                self.assertNotIn("MODRINTH_PROJECTS", self.service()[1])
                shutil.rmtree(os.path.join(self.folder, "srv"))

    def test_a_version_without_builds_is_refused_and_changes_nothing(self):
        self.create("mohist")
        before = self.service()
        self.snapshot.reset_mock()
        self.refused(400, self.save, VERSION="1.21.1")
        self.assertEqual(self.service(), before)
        self.snapshot.assert_not_called()

    def test_mods_are_those_of_the_loader_it_is_built_on(self):
        self.assertEqual(main.modrinth_loader_filter("MOHIST"), {"loaders": '["forge"]'})
        self.assertEqual(main.modrinth_loader_filter("YOUER"), {"loaders": '["neoforge"]'})
        self.create("mohist")
        self.assertTrue(main.get_instance_mods_dir("srv").endswith(os.path.join("data", "mods")))
        found = {"project_type:mod": [], "project_type:plugin": []}
        self.web.answers["api.modrinth.com/v2/search"] = lambda request: {"hits": found[json.loads(request.url.params["facets"])[0][0]]}
        asyncio.run(main.search_modrinth(loader="KETTING", mc_version="latest"))
        asyncio.run(main.search_modrinth(loader="KETTING", mc_version="latest", class_type="plugin"))
        mods, plugins = [json.loads(r.url.params["facets"]) for r in self.web.asked[-2:]]
        self.assertIn(["categories:forge"], mods)
        self.assertIn(["versions:1.20.1"], mods)
        self.assertEqual(plugins, [["project_type:plugin"], ["versions:1.20.1"], ["categories:spigot", "categories:bukkit"]])

    def test_every_hybrid_is_in_the_tables_mods_go_by(self):
        for server_type, hybrid in hybrids.HYBRIDS.items():
            self.assertEqual(main.CF_MOD_LOADER_TYPES[server_type], main.CF_MOD_LOADER_TYPES[hybrid.mod_loader][:1])
            self.assertFalse(main.is_plugin_server(server_type))
            self.assertIn(main.get_java_tag_for_mc_version(hybrid.default_version), server_hardening.JAVA_VARIANTS)


class PluginTests(ServerCase):
    def setUp(self):
        super().setUp()
        self.create("mohist")
        self.plugins = os.path.join(self.folder, "srv", "data", "plugins")
        self.publish("vault", "Vault", "Vault-1.jar")
        self.publish("shops", "Shops", "Shops-1.jar", needs=["vault"])

    def publish(self, slug, title, filename, needs=(), data=None):
        data = data or jar(title)
        self.web.answers.update({
            f"api.modrinth.com/v2/project/{slug}": {"id": f"id-{slug}", "slug": slug, "title": title, "description": "", "icon_url": None},
            f"api.modrinth.com/v2/project/id-{slug}": {"id": f"id-{slug}", "slug": slug, "title": title, "description": "", "icon_url": None},
            f"api.modrinth.com/v2/project/id-{slug}/version": [{
                "files": [{"filename": filename, "primary": True, "url": f"https://cdn.modrinth.com/{filename}", "size": len(data),
                           "hashes": {"sha512": hashlib.sha512(data).hexdigest()}}],
                "dependencies": [{"project_id": f"id-{n}", "dependency_type": "required"} for n in needs]
                + [{"project_id": "id-extra", "dependency_type": "optional"}]}],
            f"cdn.modrinth.com/{filename}": data,
        })

    def install(self, slug):
        return asyncio.run(main.install_hybrid_plugin("srv", main.InstallPluginRequest(project_id=slug)))

    def listed(self):
        return {p["filename"]: p for p in asyncio.run(main.list_hybrid_plugins("srv"))}

    def changed(self):
        return bool(main.get_instance_meta(os.path.join(self.folder, "srv")).get("mods_changed_at"))

    def test_a_plugin_comes_with_the_ones_it_requires(self):
        self.snapshot.reset_mock()
        self.assertEqual(self.install("shops")["installed"], ["Shops", "Vault"])
        self.assertEqual({name: p["id"] for name, p in self.listed().items()}, {"Shops-1.jar": "shops", "Vault-1.jar": "vault"})
        self.snapshot.assert_called_once()
        self.assertTrue(self.changed())
        asked = next(r for r in self.web.asked if r.url.path.endswith("id-shops/version"))
        self.assertEqual((asked.url.params["loaders"], asked.url.params["game_versions"]), ('["paper", "spigot", "bukkit"]', '["1.20.1"]'))
        # The image would look for a mod with that name, and not start
        self.assertNotIn("MODRINTH_PROJECTS", self.service()[1])

    def test_installing_again_replaces_the_old_file_but_not_what_it_requires(self):
        self.install("shops")
        self.publish("shops", "Shops", "Shops-2.jar", needs=["vault"])
        self.publish("vault", "Vault", "Vault-2.jar")
        main.toggle_hybrid_plugin("srv", main.TogglePluginRequest(filename="Shops-1.jar", enabled=False))
        self.assertEqual(self.install("shops")["installed"], ["Shops"])
        self.assertEqual(sorted(self.listed()), ["Shops-2.jar", "Vault-1.jar"])

    def test_nothing_is_installed_if_something_required_has_no_file(self):
        self.web.answers["api.modrinth.com/v2/project/id-vault/version"] = []
        self.assertIn("Vault has no plugin file for Mohist 1.20.1", self.refused(409, self.install, "shops"))
        self.assertEqual(self.listed(), {})

    def test_a_failed_download_of_something_required_installs_nothing(self):
        self.web.answers["cdn.modrinth.com/Vault-1.jar"] = jar("Other")
        self.snapshot.reset_mock()
        self.assertIn("Nothing was installed", self.refused(502, self.install, "shops"))
        self.assertEqual(self.listed(), {})
        self.assertEqual(main.installed_plugins(os.path.join(self.folder, "srv")), {})
        self.snapshot.assert_not_called()

    def test_another_plugin_with_the_same_file_name_is_not_replaced(self):
        asyncio.run(main.upload_hybrid_plugin("srv", UploadFile(io.BytesIO(jar("Mine")), filename="Vault-1.jar")))
        for name in ("Vault-1.jar", "Vault-1.jar.disabled"):
            with self.subTest(name):
                self.assertIn("another plugin file named Vault-1.jar", self.refused(409, self.install, "shops"))
                self.assertEqual({n: p["name"] for n, p in self.listed().items()}, {name: self.listed()[name]["name"]})
                with open(os.path.join(self.plugins, name), "rb") as f:
                    self.assertEqual(f.read(), jar("Mine"))
            if name.endswith(".jar"):
                main.toggle_hybrid_plugin("srv", main.TogglePluginRequest(filename=name, enabled=False))
        main.delete_hybrid_plugin("srv", main.DeletePluginRequest(filename="Vault-1.jar.disabled"))
        self.publish("vault", "Vault", "Shops-1.jar", data=jar("Shops"))
        self.refused(409, self.install, "shops")
        self.assertEqual(self.listed(), {})

    def test_something_required_that_is_off_is_turned_on(self):
        self.install("vault")
        main.toggle_hybrid_plugin("srv", main.TogglePluginRequest(filename="Vault-1.jar", enabled=False))
        self.assertEqual(self.install("shops")["installed"], ["Shops"])
        self.assertEqual({name: p["enabled"] for name, p in self.listed().items()}, {"Shops-1.jar": True, "Vault-1.jar": True})

    def test_a_folder_swapped_for_a_link_changes_nothing_elsewhere(self):
        self.install("vault")
        outside = os.path.join(self.folder, "outside")
        os.mkdir(outside)
        with open(os.path.join(outside, "Vault-1.jar"), "w") as f:
            f.write("another server's")

        def swap(*_, **__):
            # While Isopod takes the snapshot, after everything was checked
            os.rename(self.plugins, self.plugins + "-old")
            os.symlink(outside, self.plugins)
        requests = [(main.toggle_hybrid_plugin, main.TogglePluginRequest(filename="Vault-1.jar", enabled=False)),
                    (main.install_hybrid_plugin, main.InstallPluginRequest(project_id="shops")),
                    (main.delete_hybrid_plugin, main.DeletePluginRequest(filename="Vault-1.jar"))]
        for call, request in requests:
            with self.subTest(call.__name__):
                self.snapshot.side_effect = swap
                result = call("srv", request)
                if asyncio.iscoroutine(result):
                    asyncio.run(result)
                self.assertEqual(os.listdir(outside), ["Vault-1.jar"])
                self.snapshot.side_effect = None
                self.refused(403, call, "srv", request)
                os.remove(self.plugins)
                os.rename(self.plugins + "-old", self.plugins)

    def test_a_damaged_download_or_an_outside_file_name_is_refused(self):
        self.web.answers["cdn.modrinth.com/Vault-1.jar"] = jar("Other")
        self.refused(502, self.install, "vault")
        self.publish("vault", "Vault", "../../Vault.jar")
        self.refused(409, self.install, "vault")
        self.assertEqual(self.listed(), {})
        self.assertFalse(self.changed())

    def test_plugins_that_need_each_other_or_too_many_end(self):
        self.publish("vault", "Vault", "Vault-1.jar", needs=["shops"])
        self.assertEqual(self.install("shops")["installed"], ["Shops", "Vault"])
        for n in range(30):
            self.publish(f"p{n}", f"P{n}", f"p{n}.jar", needs=[f"p{n + 1}"])
        self.refused(409, self.install, "p0")

    def test_no_connection_is_an_error_that_says_so(self):
        self.web.answers["api.modrinth.com/v2/project/vault"] = httpx.ConnectError("offline")
        self.assertIn("Modrinth didn't answer", self.refused(502, self.install, "vault"))

    def test_turning_off_and_removing(self):
        self.install("vault")
        os.mkdir(os.path.join(self.plugins, "Vault"))
        self.assertEqual(main.toggle_hybrid_plugin("srv", main.TogglePluginRequest(filename="Vault-1.jar", enabled=False))["filename"], "Vault-1.jar.disabled")
        plugin = self.listed()["Vault-1.jar.disabled"]
        self.assertEqual((plugin["enabled"], plugin["id"]), (False, "vault"))
        main.delete_hybrid_plugin("srv", main.DeletePluginRequest(filename="Vault-1.jar.disabled"))
        self.assertEqual(os.listdir(self.plugins), ["Vault"])
        self.assertEqual(main.installed_plugins(os.path.join(self.folder, "srv")), {})

    def test_only_plugin_files_of_this_folder_can_be_changed(self):
        self.install("vault")
        os.makedirs(os.path.join(self.folder, "srv", "data", "mods"))
        for path in ("mods/mod.jar", "plugins/config.yml"):
            with open(os.path.join(self.folder, "srv", "data", path), "w") as f:
                f.write("x")
        for name in ("../mods/mod.jar", "./Vault-1.jar", "x/../Vault-1.jar", os.path.join(self.plugins, "Vault-1.jar"), "Vault-1.jar\0.jar",
                     "config.yml", "missing.jar", "..", ""):
            with self.subTest(name):
                self.refused(404, main.delete_hybrid_plugin, "srv", main.DeletePluginRequest(filename=name))
                self.refused(404, main.toggle_hybrid_plugin, "srv", main.TogglePluginRequest(filename=name, enabled=False))
        with open(os.path.join(self.plugins, "Vault-1.jar.disabled"), "w") as f:
            f.write("other")
        self.refused(409, main.toggle_hybrid_plugin, "srv", main.TogglePluginRequest(filename="Vault-1.jar", enabled=False))

    def test_uploads_go_to_the_plugins_folder(self):
        asyncio.run(main.upload_hybrid_plugin("srv", UploadFile(io.BytesIO(jar("Mine")), filename="mine.jar")))
        self.assertEqual(list(self.listed()), ["mine.jar"])
        self.assertEqual(os.stat(os.path.join(self.plugins, "mine.jar")).st_mode & 0o777, 0o644)
        self.refused(400, main.upload_hybrid_plugin, "srv", UploadFile(io.BytesIO(b"x"), filename="mine.txt"))
        main.toggle_hybrid_plugin("srv", main.TogglePluginRequest(filename="mine.jar", enabled=False))
        asyncio.run(main.upload_hybrid_plugin("srv", UploadFile(io.BytesIO(jar("New")), filename="mine.jar")))
        self.assertEqual(os.listdir(self.plugins), ["mine.jar"])

    def test_other_servers_do_not_have_a_second_list(self):
        with open(os.path.join(self.folder, "srv", "docker-compose.yml")) as f:
            text = f.read()
        for server_type in ("PAPER", "FORGE"):
            with open(os.path.join(self.folder, "srv", "docker-compose.yml"), "w") as f:
                f.write(text.replace("TYPE=MOHIST", f"TYPE={server_type}"))
            self.refused(400, main.list_hybrid_plugins, "srv")
            self.refused(400, self.install, "vault")


if __name__ == "__main__":
    unittest.main()
