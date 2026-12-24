"""Importing Prism Launcher and MultiMC instances (#54)."""
import asyncio
import io
import json
import os
import tempfile
import unittest
import zipfile
from unittest.mock import patch

import yaml
from fastapi import HTTPException
from PIL import Image

from backend import launcher_instances, main
from backend.tests.test_import_compose import JAVA, export, zip_upload
from backend.tests.test_worlds import level


def pack(loader=None, mc="1.20.1", **more):
    components = [{"uid": "org.lwjgl3", "version": "3.3.1", "dependencyOnly": True}, {"uid": "net.minecraft", "version": mc, "important": True}]
    if loader:
        components.append({"uid": loader[0], "version": loader[1], **more})
    return json.dumps({"components": components, "formatVersion": 1})


FABRIC = ("net.fabricmc.fabric-loader", "0.15.7")


def jar(**files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return out.getvalue()


def fabric(mod, environment="*", depends=(), **more):
    return jar(**{"fabric.mod.json": json.dumps({"id": mod, "version": "1", "environment": environment, "depends": {d: "*" for d in depends}, **more})})


def png():
    out = io.BytesIO()
    Image.new("RGB", (80, 80), "red").save(out, "PNG")
    return out.getvalue()


class LauncherImportTests(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(main, "SERVERS_DIR", self.folder))
        self.enterContext(patch.object(main, "get_settings", return_value={}))
        self.enterContext(patch.object(main, "docker_host_memory", return_value=None))
        self.enterContext(patch.object(main.instance_compose, "uses_host_docker", return_value=False))

    def import_zip(self, entries, name=None, **form):
        fields = dict(port=None, difficulty=None, gamemode=None, seed=None, level_type=None,
                      generate_structures=None, memory=None, group=None)
        return asyncio.run(main.import_instance(file=zip_upload(entries), name=name, eula_accepted="true", **{**fields, **form}))

    def refused(self, entries):
        with self.assertRaises(HTTPException) as e:
            self.import_zip(entries)
        self.assertEqual(e.exception.status_code, 400)
        self.assertEqual(os.listdir(self.folder), [])
        return e.exception.detail

    def service(self, slug):
        with open(os.path.join(self.folder, slug, "docker-compose.yml")) as f:
            service = yaml.safe_load(f)["services"]["mc"]
        return service, main.env_as_dict(service["environment"])

    def files(self, slug):
        data = os.path.join(self.folder, slug, "data")
        return sorted(os.path.relpath(os.path.join(root, n), data) for root, _, names in os.walk(data) for n in names)

    def test_a_fabric_instance(self):
        result = self.import_zip({
            "instance.cfg": "[General]\nConfigVersion=1.3\niconKey=my icon\nname=\"Caf\\xe9, Friends\"\n",
            "mmc-pack.json": pack(FABRIC),
            "my icon.png": png(),
            "patches/x.json": "{}",
            ".minecraft/mods/lithium.jar": fabric("lithium"),
            ".minecraft/mods/off.jar.disabled": fabric("off"),
            ".minecraft/mods/.index/lithium.pw.toml": 'filename = "lithium.jar"\nside = "both"\n',
            ".minecraft/config/lithium.properties": "a=b",
            ".minecraft/kubejs/server_scripts/a.js": "x",
            ".minecraft/options.txt": "fov:1",
            ".minecraft/usercache.json": "[]",
            ".minecraft/screenshots/a.png": "x",
            ".minecraft/resourcepacks/a.zip": "x",
            ".minecraft/.fabric/x": "x",
            ".minecraft/saves/Home/level.dat": level("Home"),
            ".minecraft/saves/Home/region/r.mca": "x",
        }, group="Friends")
        service, env = self.service(result["id"])
        self.assertEqual({k: env[k] for k in ("TYPE", "VERSION", "FABRIC_LOADER_VERSION", "MEMORY", "MOTD", "EULA")}, {
            "TYPE": "FABRIC", "VERSION": "1.20.1", "FABRIC_LOADER_VERSION": "0.15.7", "MEMORY": "3G", "MOTD": "Café, Friends Hosted by Isopod", "EULA": "TRUE"})
        self.assertIn("java17", service["image"])
        self.assertEqual(service["volumes"], ["./data:/data"])
        self.assertEqual(self.files(result["id"]), [
            "config/lithium.properties", "kubejs/server_scripts/a.js", "mods/lithium.jar", "mods/off.jar.disabled", "server-icon.png",
            "world/level.dat", "world/region/r.mca"])
        path = os.path.join(self.folder, result["id"])
        self.assertEqual(sorted(os.listdir(path)), ["data", "docker-compose.yml", "icon.png", "isopod-meta.json"])
        meta = main.get_instance_meta(path)
        self.assertEqual((meta["name"], meta["group"]), ("Café, Friends", "Friends"))
        self.assertEqual(result["note"], "It runs Fabric 0.15.7 for Minecraft 1.20.1.")
        self.assertNotIn("warning", result)

    def test_every_loader(self):
        for uid, kind, variable in (
            ("org.quiltmc.quilt-loader", "QUILT", "QUILT_LOADER_VERSION"), ("net.minecraftforge", "FORGE", "FORGE_VERSION"),
            ("net.neoforged", "NEOFORGE", "NEOFORGE_VERSION"),
        ):
            _, env = self.service(self.import_zip({"mmc-pack.json": pack((uid, "47.1.0")), "instance.cfg": "name=x"})["id"])
            self.assertEqual((env["TYPE"], env[variable]), (kind, "47.1.0"))
        # A loader that's turned off, and none. MultiMC's file has no section, and the folder no dot.
        for loader in ({"loader": FABRIC, "disabled": True}, {}):
            result = self.import_zip({"Old/mmc-pack.json": pack(**loader), "Old/instance.cfg": "InstanceType=OneSix\nname=Old one\n",
                                      "Old/minecraft/config/a.txt": "x"})
            _, env = self.service(result["id"])
            self.assertEqual((env["TYPE"], env["VERSION"]), ("VANILLA", "1.20.1"))
            self.assertEqual(self.files(result["id"]), ["config/a.txt"])

    def test_the_form_wins(self):
        result = self.import_zip({"mmc-pack.json": pack(), "instance.cfg": "name=Theirs"}, name="Mine", memory="5G", port="25570", difficulty="hard")
        service, env = self.service(result["id"])
        self.assertEqual((env["MEMORY"], env["DIFFICULTY"], service["ports"]), ("5G", "hard", ["25570:25565"]))
        self.assertEqual((result["id"], main.get_instance_meta(os.path.join(self.folder, "mine"))["name"]), ("mine", "Mine"))

    def test_mods_only_for_the_game_are_turned_off(self):
        mods = {
            "says.jar": fabric("says", "client"),
            "quilt.jar": jar(**{"quilt.mod.json": json.dumps({"quilt_loader": {"id": "q"}, "minecraft": {"environment": "client"}})}),
            "neo.jar": jar(**{"META-INF/neoforge.mods.toml": 'clientSideOnly = true\n[[mods]]\nmodId="neo"\n'}),
            "listed.jar": fabric("listed"),
            "sodium-1.jar": fabric("sodium"),
            "OptiFine_1.20.1.jar": jar(x="y"),
            # Named like one for the game, but a mod for servers needs it
            "konkrete.jar": fabric("konkrete-lib", provides=["konkrete"]),
            "server.jar": fabric("server", depends=["konkrete"]),
            # Needed only by one that's off
            "searchables.jar": fabric("searchables"),
            "controlling.jar": fabric("controlling", depends=["searchables"]),
            "damaged.jar": b"nothing",
        }
        result = self.import_zip({
            "mmc-pack.json": pack(FABRIC), "instance.cfg": "", **{f"minecraft/mods/{n}": data for n, data in mods.items()},
            "minecraft/mods/.index/listed.pw.toml": 'filename = "listed.jar"\nside = "client"\n',
            "minecraft/mods/.index/server.pw.toml": 'filename = "server.jar"\nside = "both"\n',
            "minecraft/mods/.index/broken.pw.toml": 'side = "client',
        })
        on = [n for n in self.files(result["id"]) if n.endswith(".jar")]
        self.assertEqual(on, ["mods/damaged.jar", "mods/konkrete.jar", "mods/server.jar"])
        self.assertEqual(len(self.files(result["id"])), len(mods))
        self.assertIn("8 mods that only work in the game are turned off: OptiFine_1.20.1, controlling, listed, neo, quilt and 3 more.", result["note"])

    def test_several_worlds(self):
        result = self.import_zip({
            "mmc-pack.json": pack(), "instance.cfg": "",
            ".minecraft/saves/Alt/level.dat": level("Alt", LastPlayed=5),
            ".minecraft/saves/Neu: ä/level.dat": level("Neu", LastPlayed=9),
            ".minecraft/saves/mods/level.dat": b"damaged",
            ".minecraft/saves/world/level.dat": level("world", LastPlayed=2),
            ".minecraft/saves/notes.txt": "x",
        })
        self.assertEqual(self.files(result["id"]), ["Alt/level.dat", "mods-2/level.dat", "world-2/level.dat", "world/level.dat"])
        self.assertIn("It uses the world Neu: ä, which was played last.", result["note"])

    def test_what_cannot_be_imported(self):
        self.assertIn("mmc-pack.json is missing", self.refused({"instance.cfg": "name=x\nIntendedVersion=1.7.10", ".minecraft/saves/a/level.dat": level()}))
        for text in ("{", "[]", '{"components": 5}', '{"components": [5]}'):
            self.assertIn("can't be read", self.refused({"mmc-pack.json": text}))
        self.assertIn("which Minecraft version", self.refused({"mmc-pack.json": pack(mc="")}))
        self.assertIn("which Minecraft version", self.refused({"mmc-pack.json": pack(mc="1.20.1\nX=${CF_API_KEY}")}))
        self.assertIn("which Fabric version", self.refused({"mmc-pack.json": pack((FABRIC[0], "$(id)"))}))
        self.assertIn("Prism Launcher", self.refused({"readme.txt": "x"}))

    def test_a_server_export_with_an_instance_in_it_is_a_server(self):
        result = self.import_zip({"docker-compose.yml": export(JAVA), "data/pack/mmc-pack.json": pack(), "data/pack/instance.cfg": ""})
        self.assertEqual(self.service(result["id"])[1]["TYPE"], "PAPER")
        result = self.import_zip({"mmc-pack.json": pack(), ".minecraft/config/x/docker-compose.yml": export(JAVA)})
        self.assertEqual(self.service(result["id"])[1]["TYPE"], "VANILLA")

    def test_config_files(self):
        for text, name in (("name=Plain", "Plain"), ("name=a \\\"b\\\" c", 'a "b" c'), ('name="x = y; z"', "x = y; z"),
                           ("name=\\x4f60\\x597d", "你好"), ("name=\\xd83c\\xdf0d", "\U0001f30d"), ("#name=no\nname=yes", "yes"), ("nothing", None)):
            self.assertEqual(launcher_instances._config(text).get("name"), name, text)


if __name__ == "__main__":
    unittest.main()
