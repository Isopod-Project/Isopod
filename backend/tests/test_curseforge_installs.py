"""CurseForge exclusion, cache and Java 8 repairs for issue #182."""
import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
import yaml
from backend import curseforge_installs as cf
from backend import main


OLD = (
    "sodium,rubidium,embeddium,iris-shaders,oculus,modmenu,continuity,entityculling,immediatelyfast,"
    "dynamic-fps,e4mc,controlify,reeses-sodium-options,sodium-extra,bettergrassify,cubes-without-borders,"
    "animatica,skyboxify,puzzle,presence-footsteps,sound-physics-remastered,borderlessfullscreen,"
    "language-reload,morechathistory,mainmenucredits,crashassistant,better-mount-hud,cape-provider,"
    "zoomify,debugify,fastquit,no-chat-reports,optigui,litematica,minihud,tweakeroo,lambdynamiclights,"
    "bobby,distant-horizons,fancymenu,konkrete,controlling,searchables,custom-skin-loader,fabrishot,"
    "perspectivemod,chunk-fade,shulbox-tooltip,itemphysics-lite,ambience,visuality,skinlayers-3d,"
    "wavesurfer,legendary-tooltips"
)
ADD_OPENS = "--add-opens java.base/sun.misc=ALL-UNNAMED"


def compose(variant="java8", mapping=False):
    env = {"EULA": "TRUE", "TYPE": "AUTO_CURSEFORGE", "CF_SLUG": "x",
           "CF_EXCLUDE_MODS": "sodium", "JVM_OPTS": ADD_OPENS}
    return {"services": {"mc": {
        "image": f"itzg/minecraft-server:2026.11.1-{variant}",
        "volumes": ["./data:/data"],
        "environment": env if mapping else [f"{k}={v}" for k, v in env.items()],
    }}}


class CurseForgeInstallTests(unittest.TestCase):
    def test_new_exclusions(self):
        entries = cf.exclude_mods_value().split(",")
        self.assertTrue(all(entry.isdigit() for entry in entries))
        self.assertEqual(len(entries), len(set(entries)))
        self.assertEqual(len(entries), len(cf.CLIENT_ONLY_MOD_IDS))

    def test_full_legacy_list(self):
        entries = cf.migrate_exclude_mods(OLD).split(",")
        self.assertTrue(all(entry.isdigit() for entry in entries))
        self.assertEqual(set(entries), set(map(str, cf.CLIENT_ONLY_MOD_IDS)))
        self.assertEqual(cf.migrate_exclude_mods("iris-shaders,crashassistant"), "455508,1154099")
        self.assertEqual(cf.migrate_exclude_mods("perspectivemod,wavesurfer"), "")

    def test_konkrete_is_installed(self):
        # FTB StoneBlock 4 has a mod that runs on servers and can't start without this library (#50)
        self.assertNotIn("410295", cf.exclude_mods_value().split(","))
        before = cf.exclude_mods_value().replace("367706,", "367706,410295,")
        for written in (before, before + ",my-own-mod"):
            with self.subTest(written=written):
                env = {"TYPE": "AUTO_CURSEFORGE", "CF_EXCLUDE_MODS": written}
                self.assertEqual(cf.repair_env(env, None), ["CF_EXCLUDE_MODS"])
                self.assertEqual(env["CF_EXCLUDE_MODS"],
                                 ",".join(e for e in written.split(",") if e != "410295"))
                self.assertEqual(cf.repair_env(env, None), [])
        # Somebody chose these
        chosen = cf.exclude_mods_value() + ",410295"
        self.assertEqual(cf.migrate_exclude_mods(chosen), chosen)
        self.assertEqual(cf.migrate_exclude_mods("394468,410295"), "394468,410295")
        self.assertEqual(cf.migrate_exclude_mods("sodium,konkrete"), "394468,410295")

    def test_user_exclusions(self):
        for old, expected in [
            ("my-own-mod,sodium,12345", "my-own-mod,394468,12345"),
            ("sodium,394468", "394468"), (" sodium , ,oculus", "394468,581495"),
            ("Sodium", "394468"),
        ]:
            with self.subTest(old=old):
                self.assertEqual(cf.migrate_exclude_mods(old), expected)

    def test_repair_exclusions(self):
        for kind, old, expected, changed in [
            ("AUTO_CURSEFORGE", "sodium,oculus", "394468,581495", ["CF_EXCLUDE_MODS"]),
            ("MODRINTH", "sodium", "sodium", []),
            ("AUTO_CURSEFORGE", "394468", "394468", []),
        ]:
            with self.subTest(kind=kind, old=old):
                env = {"TYPE": kind, "CF_EXCLUDE_MODS": old}
                self.assertEqual(cf.repair_env(env, None), changed)
                self.assertEqual(env, {"TYPE": kind, "CF_EXCLUDE_MODS": expected})

    def test_repair_java_options(self):
        for variant in ("java8", "java8-jdk"):
            for options, expected in [
                (ADD_OPENS, {}), (f"-Dfoo=1 {ADD_OPENS} -Dbar=2", {"JVM_OPTS": "-Dfoo=1 -Dbar=2"}),
            ]:
                with self.subTest(variant=variant, options=options):
                    env = {"JVM_OPTS": options}
                    self.assertEqual(cf.repair_env(env, variant), ["JVM_OPTS"])
                    self.assertEqual(env, expected)
        for variant in ("java21", "", None):
            with self.subTest(variant=variant):
                env = {"JVM_OPTS": ADD_OPENS}
                self.assertEqual(cf.repair_env(env, variant), [])
                self.assertEqual(env, {"JVM_OPTS": ADD_OPENS})

    def test_cache_index(self):
        for contents, broken in [('{"operations": {"a"', True), ("{}", False), ("[]", True)]:
            with self.subTest(contents=contents), tempfile.TemporaryDirectory() as data:
                cache = Path(data, ".cache", "curseforge")
                self.assertFalse(cf.clear_broken_cache(data))
                cache.mkdir(parents=True)
                (cache / "cache-index.json").write_text(contents)
                (cache / "extra").touch()
                self.assertEqual(cf.clear_broken_cache(data), broken)
                self.assertEqual(cache.exists(), not broken)
                if not broken:
                    self.assertEqual((cache / "cache-index.json").read_text(), contents)
                    self.assertTrue((cache / "extra").is_file())

    @unittest.skipUnless(os.name == "posix", "uses a POSIX directory symlink")
    def test_cache_symlink(self):
        with tempfile.TemporaryDirectory() as data, tempfile.TemporaryDirectory() as target:
            index = Path(target, "cache-index.json")
            index.write_text("{")
            cache = Path(data, ".cache", "curseforge")
            cache.parent.mkdir()
            cache.symlink_to(target, target_is_directory=True)
            self.assertFalse(cf.clear_broken_cache(data))
            self.assertTrue(cache.is_symlink())
            self.assertEqual(index.read_text(), "{")

    def test_compose_repair(self):
        self.assertEqual(main.repair_install_settings({"services": {}}), [])
        for mapping in (False, True):
            for variant in ("java8", "java21"):
                with self.subTest(mapping=mapping, variant=variant):
                    config = compose(variant, mapping)
                    expected = {"TYPE": "AUTO_CURSEFORGE", "EULA": "TRUE",
                                "CF_SLUG": "x", "CF_EXCLUDE_MODS": "394468",
                                # Java exits instead of hanging when it runs out of heap (#284)
                                "JVM_XX_OPTS": "-XX:+ExitOnOutOfMemoryError"}
                    keys = ["CF_EXCLUDE_MODS", "JVM_XX_OPTS"]
                    if variant == "java8":
                        keys.append("JVM_OPTS")
                    else:
                        expected["JVM_OPTS"] = ADD_OPENS
                    self.assertCountEqual(main.repair_install_settings(config), keys)
                    env = config["services"]["mc"]["environment"]
                    if mapping:
                        self.assertEqual(env, expected)
                    else:
                        self.assertIsInstance(env, list)
                        self.assertCountEqual(env, [f"{k}={v}" for k, v in expected.items()])

    def test_start_repairs_compose_and_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "docker-compose.yml")
            path.write_text(yaml.safe_dump(compose()))
            cache = Path(folder, "data", ".cache", "curseforge")
            cache.mkdir(parents=True)
            (cache / "cache-index.json").write_text('{"operations": {"a"')
            result = MagicMock(returncode=0, stderr="", stdout="")
            with patch.object(main, "get_instance_path", return_value=folder), \
                 patch.object(main, "get_settings", return_value={}), \
                 patch.object(main.instance_compose, "uses_host_docker", return_value=False), \
                 patch.object(main.server_hardening, "prepare_data_dir"), \
                 patch.object(main.server_operations, "run", return_value=result):
                asyncio.run(main.start_instance("legacy"))
            env = yaml.safe_load(path.read_text())["services"]["mc"]["environment"]
            self.assertIn("CF_EXCLUDE_MODS=394468", env)
            self.assertFalse(any(item.partition("=")[0] == "JVM_OPTS" for item in env))
            self.assertFalse(cache.exists())


class NewCurseForgeServerTests(unittest.TestCase):
    def create(self, game_version):
        def handler(request):
            return httpx.Response(200, json={"data": {"slug": "test-pack", "gameVersions": [game_version]}})
        factory = httpx.AsyncClient
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(main, "SERVERS_DIR", folder), \
                patch.object(main, "get_settings", return_value={}), \
                patch.object(main, "cf_api_headers", return_value={}), \
                patch.object(main.httpx, "AsyncClient", side_effect=lambda **kw: factory(transport=httpx.MockTransport(handler), **kw)):
            result = asyncio.run(main.create_instance(main.CreateInstanceRequest(
                name="Old pack", template="AUTO_CURSEFORGE", port=25565,
                version=None, cf_id="123", modpack_version="456", eula_accepted=True,
            )))
            config = yaml.safe_load(Path(folder, result["id"], "docker-compose.yml").read_text())
        return main.env_as_dict(config["services"]["mc"]["environment"]), config["services"]["mc"]["image"]

    def test_excludes_by_project_id(self):
        env, _ = self.create("1.20.1")
        self.assertEqual(env["CF_EXCLUDE_MODS"], cf.exclude_mods_value())

    def test_java8_server_gets_no_add_opens(self):
        env, image = self.create("1.12.2")
        self.assertTrue(image.endswith("-java8"))
        self.assertNotIn("JVM_OPTS", env)

    def test_newer_server_keeps_add_opens(self):
        env, image = self.create("1.20.1")
        self.assertTrue(image.endswith("-java17"))
        self.assertEqual(env["JVM_OPTS"], ADD_OPENS)


if __name__ == "__main__":
    unittest.main()
