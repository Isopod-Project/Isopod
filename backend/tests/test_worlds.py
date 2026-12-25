"""Worlds, their dimensions and datapacks (#51)."""
import asyncio
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import struct
import tempfile
import threading
import unittest
import zipfile
from unittest import mock

from fastapi import HTTPException
from starlette.testclient import TestClient

from backend import access, backups, content_limits, datapacks, disk_space, level_dat, main, worlds
from backend.tests.test_hybrids import Web

D = "Data"


def nbt(value):
    """(type, bytes) of a value, as Minecraft writes it."""
    if isinstance(value, bool):
        return 1, struct.pack(">b", value)
    if isinstance(value, int):
        return 4, struct.pack(">q", value)
    if isinstance(value, float):
        return 6, struct.pack(">d", value)
    if isinstance(value, str):
        raw = value.encode()
        return 8, struct.pack(">H", len(raw)) + raw
    if isinstance(value, bytes):
        return 7, struct.pack(">i", len(value)) + value
    if isinstance(value, list):
        items = [nbt(v) for v in value]
        return 9, struct.pack(">bi", items[0][0] if items else 0, len(items)) + b"".join(raw for _, raw in items)
    out = b""
    for name, inner in value.items():
        kind, raw = nbt(inner)
        out += struct.pack(">b", kind) + nbt(name)[1] + raw
    return 10, out + b"\0"


def level(name="world", version="1.21.1", on=("vanilla",), off=(), **more):
    data = {"before": [{"a": 1, "b": [1.5, 2.5]}, {"a": 2, "b": []}], "LevelName": name, "Version": {"Name": version, "Id": 1},
            "DataPacks": {"Enabled": list(on), "Disabled": list(off)}, "bytes": b"\x01\x02", **more, "after": "é"}
    return gzip.compress(b"\x0a\0\0" + nbt({"Data": data})[1])


def pack(files=None, prefix="", description="A pack"):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, text in (files or {"pack.mcmeta": json.dumps({"pack": {"pack_format": 48, "description": description}}), "data/a/function/b.mcfunction": "say hi"}).items():
            z.writestr(prefix + name, text)
    return out.getvalue()


class LevelDatTests(unittest.TestCase):
    def test_reads_and_changes_only_what_it_should(self):
        raw = gzip.decompress(level(off=["trade"], DragonFight={"DragonKilled": True}))
        dat = level_dat.LevelDat(raw)
        self.assertEqual(dat.text((D, "Version", "Name")), "1.21.1")
        self.assertEqual(dat.number((D, "Version", "Id")), 1)
        self.assertEqual((dat.texts((D, "DataPacks", "Enabled")), dat.texts((D, "DataPacks", "Disabled"))), (["vanilla"], ["trade"]))
        changed = dat.with_texts((D, "DataPacks", "Disabled"), []).without((D, "DragonFight")).with_text((D, "LevelName"), "Größe")
        self.assertEqual(changed.data, gzip.decompress(level(name="Größe", off=[])))
        # And back, to the byte
        self.assertEqual(dat.with_texts((D, "DataPacks", "Enabled"), ["vanilla"]).data, raw)
        self.assertEqual(dat.without((D, "nothing")).data, raw)

    def test_names_as_java_writes_them(self):
        """DataInput.readUTF can't read normal UTF-8 for these."""
        dat = level_dat.LevelDat(gzip.decompress(level())).with_text((D, "LevelName"), "a\U0001f30d\0é")
        self.assertIn(b"a\xed\xa0\xbc\xed\xbc\x8d\xc0\x80\xc3\xa9", dat.data)
        self.assertEqual(dat.text((D, "LevelName")), "a\U0001f30d\0é")

    def test_damaged_files_are_an_error(self):
        whole = gzip.decompress(level())
        deep = b"\x0a\0\0" + b"\x0a\0\x01a" * 5000
        for data in (b"", b"\x0a", b"hello", whole[:50], whole[:-3], b"\x0a\0\0\x0c\0\x01a\x7f\xff\xff\xff", b"\x0a\0\0\x63\0\x01a", deep):
            with self.subTest(data[:20]), self.assertRaises(level_dat.LevelDatError):
                level_dat.LevelDat(data)


class ServerCase(unittest.TestCase):
    TYPE = "VANILLA"

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.path = os.path.join(self.tmp, "alpha")
        self.data = os.path.join(self.path, "data")
        os.makedirs(self.data)
        self.env = {"TYPE": self.TYPE, "VERSION": "1.21.1"}
        self.up = []
        self.enterContext(mock.patch.object(main, "SERVERS_DIR", self.tmp))
        self.enterContext(mock.patch.object(main, "read_compose_env", lambda path: self.env))
        self.enterContext(mock.patch.object(main, "_containers_up", lambda path: self.up))
        self.enterContext(mock.patch.object(main, "is_instance_running", lambda path: bool(self.up)))
        self.enterContext(mock.patch.object(main, "is_instance_idle", lambda path: not self.up))
        self.enterContext(mock.patch.object(main.auth_store, "user_for", return_value=access.ISOPOD))
        self.enterContext(mock.patch.object(main.auth_store, "use_is_due", return_value=False))
        self.enterContext(mock.patch.object(backups, "_rcon", return_value=False))
        self.enterContext(mock.patch.object(backups.bedrock, "hold_saving", return_value=False))
        self.client = TestClient(main.app)
        self.url = "/api/instances/alpha"
        disk_space._sizes.clear()

    def write(self, path, data=b"x"):
        path = os.path.join(self.data, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)

    def there(self, *paths):
        return [os.path.exists(os.path.join(self.data, p)) for p in paths]

    def dat(self, world="world"):
        return level_dat.read(os.path.join(self.data, world, "level.dat"), self.data)

    def post(self, path, status=200, **body):
        res = self.client.post(f"{self.url}/{path}", json=body)
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def worlds(self):
        return self.client.get(self.url + "/worlds").json()["worlds"]


class WorldTests(ServerCase):
    def test_lists_worlds_with_their_dimensions(self):
        self.write("world/level.dat", level(version="26.4.1"))
        self.write("world/dimensions/minecraft/the_nether/region/r.mca", b"x" * 1000)
        self.write("old/level.dat", level("My old world"))
        self.write("old/DIM1/region/r.mca", b"x" * 500)
        self.write("paper/level.dat", level("paper"))
        self.write("paper_nether/level.dat", level("paper_nether"))
        self.write("paper_nether/DIM-1/region/r.mca", b"x" * 300)
        self.write("lonely_nether/level.dat", b"damaged")
        found = {w["name"]: w for w in self.worlds()}
        self.assertEqual([w["name"] for w in self.worlds()], ["world", "lonely_nether", "old", "paper"])
        self.assertEqual({n: w["dimensions"] for n, w in found.items()}, {
            "world": {"nether": {"size": 1000}}, "old": {"end": {"size": 500}}, "paper": {"nether": {"size": 300}}, "lonely_nether": {}})
        self.assertEqual((found["world"]["in_use"], found["old"]["in_use"]), (True, False))
        self.assertEqual((found["old"]["level_name"], found["world"]["version"]), ("My old world", "26.4.1"))
        self.assertEqual(found["paper"]["folders"], ["paper", "paper_nether"])
        self.assertGreater(found["paper"]["size"], 300)

    def test_the_world_in_use(self):
        self.write("one/level.dat", level("one"))
        self.write("server.properties", b"a=b\nlevel-name=one\n")
        self.assertEqual([(w["name"], w["exists"]) for w in self.worlds()], [("one", True)])
        # Isopod's setting wins, and the server hasn't made that world yet
        self.env["LEVEL"] = "two"
        self.assertEqual([(w["name"], w["exists"], w["in_use"]) for w in self.worlds()], [("two", False, True), ("one", True, False)])
        self.env["LEVEL"] = "../x"
        self.assertEqual([(w["name"], w["in_use"]) for w in self.worlds()], [("one", False)])

    def test_a_running_server_uses_the_world_it_started_with(self):
        self.write("one/level.dat", level("one"))
        self.write("two/level.dat", level("two"))
        self.env["LEVEL"] = "two"
        self.up = [mock.Mock(status="running")]
        # Starting for the first time
        self.assertEqual([(w["name"], w["in_use"]) for w in self.worlds()], [("two", True), ("one", False)])
        self.write("server.properties", b"level-name=one\n")
        self.assertEqual([(w["name"], w["in_use"]) for w in self.worlds()], [("one", True), ("two", False)])
        # So the running server is only asked about the packs of its own world
        with mock.patch.object(datapacks, "_ask", return_value=set()) as ask:
            self.client.get(self.url + "/datapacks", params={"world": "two"})
            ask.assert_not_called()
            self.client.get(self.url + "/datapacks", params={"world": "one"})
            ask.assert_called_once()
        self.up = []
        self.assertEqual([(w["name"], w["in_use"]) for w in self.worlds()], [("two", True), ("one", False)])

    def test_reset_keeps_everything_else(self):
        self.write("world/level.dat", level(DragonFight={"DragonKilled": True}))
        self.write("world/region/r.mca")
        self.write("world/DIM-1/region/r.mca")
        self.write("world/DIM1/region/r.mca")
        answer = self.post("worlds/reset", world="world", dimension="nether")
        self.assertIn("The Nether", answer["snapshot"]["reason"])
        self.assertEqual(self.there("world/DIM-1/region", "world/DIM1/region/r.mca", "world/region/r.mca"), [False, True, True])
        self.assertIn((D, "DragonFight"), self.dat())
        self.post("worlds/reset", world="world", dimension="end")
        # Otherwise there would be no dragon
        self.assertNotIn((D, "DragonFight"), self.dat())
        self.assertEqual(self.dat().text((D, "after")), "é")
        # A new snapshot each time, also right after the last one, and it brings the dimension back
        names = [s["name"] for s in backups.list_snapshots(self.path)]
        self.assertEqual(len(names), 2)
        backups.restore_backup(self.path, names[-1])
        self.assertEqual(self.there("world/DIM-1/region/r.mca", "world/DIM1/region/r.mca"), [True, True])

    def test_reset_on_newer_versions_and_on_paper(self):
        self.write("world/level.dat", level(version="26.3"))
        self.write("world/dimensions/minecraft/the_end/region/r.mca")
        self.write("world/dimensions/minecraft/the_end/paper-world.yml")
        self.write("paper/level.dat", level("paper"))
        self.write("paper_the_end/level.dat", level("paper_the_end", DragonFight={"DragonKilled": True}))
        self.write("paper_the_end/DIM1/region/r.mca")
        self.post("worlds/reset", world="world", dimension="end")
        self.assertEqual(self.there("world/dimensions/minecraft/the_end/region", "world/dimensions/minecraft/the_end/paper-world.yml"), [False, True])
        self.post("worlds/reset", world="paper", dimension="end")
        self.assertEqual(self.there("paper_the_end/DIM1/region", "paper_the_end/level.dat"), [False, True])
        self.assertNotIn((D, "DragonFight"), self.dat("paper_the_end"))

    def test_reset_is_refused(self):
        self.write("world/level.dat", level())
        self.write("world/DIM-1/region/r.mca")
        self.up = [mock.Mock(status="running")]
        self.assertIn("Stop the server", self.post("worlds/reset", 409, world="world", dimension="nether")["detail"])
        self.up = []
        self.post("worlds/reset", 404, world="world", dimension="end")
        self.post("worlds/reset", 422, world="world", dimension="overworld")
        for name in ("gone", "", "..", "../alpha/data/world", "world/DIM-1"):
            self.post("worlds/reset", 404, world=name, dimension="nether")
        with mock.patch.object(backups, "create_snapshot", side_effect=OSError("disk")):
            self.post("worlds/reset", 500, world="world", dimension="nether")
        self.assertEqual(self.there("world/DIM-1/region/r.mca"), [True])
        self.assertEqual(backups.list_snapshots(self.path), [])

    def test_a_world_that_is_only_named_like_a_dimension(self):
        for name in ("survival", "survival_nether"):
            self.write(f"{name}/level.dat", level(name))
            self.write(f"{name}/region/r.mca")
            self.write(f"{name}/DIM-1/region/r.mca")
        self.assertEqual({w["name"] for w in self.worlds() if w["exists"]}, {"survival", "survival_nether"})
        self.post("worlds/reset", world="survival", dimension="nether")
        self.assertEqual(self.there("survival/DIM-1/region/r.mca", "survival_nether/DIM-1/region/r.mca"), [False, True])

    def test_reset_leaves_what_a_snapshot_does_not_have(self):
        self.write("world/level.dat", level())
        self.write("world_nether/DIM-1/region/r.mca")
        self.post("worlds/reset", 404, world="world", dimension="nether")
        self.assertEqual(self.there("world_nether/DIM-1/region/r.mca"), [True])

    def test_a_reset_that_fails_changes_nothing(self):
        self.write("world/level.dat", level(DragonFight={"DragonKilled": True}))
        self.write("world/DIM1/region/r.mca")
        self.write("world/DIM1/paper-world.yml")
        with mock.patch.object(level_dat, "change", side_effect=OSError(5, "Input/output error")):
            self.assertIn("Input/output error", self.post("worlds/reset", 500, world="world", dimension="end")["detail"])
        self.assertEqual(self.there("world/DIM1/region/r.mca", "world/DIM1/paper-world.yml"), [True, True])
        self.assertEqual(sorted(os.listdir(self.data)), ["world"])

    def test_reset_waits_for_no_restart_and_keeps_its_promise(self):
        self.write("world/level.dat", level())
        self.write("world/DIM-1/region/r.mca")
        self.up = [mock.Mock(status="restarting")]
        with mock.patch.object(main, "is_instance_running", return_value=False):
            self.post("worlds/reset", 409, world="world", dimension="nether")
        self.up = []
        main.save_instance_meta(self.path, {"backup_settings": {"snapshot_keep": 0}})
        with mock.patch.object(backups, "get_settings", return_value={"snapshot_keep": 0}):
            self.assertIn("Nothing was reset", self.post("worlds/reset", 409, world="world", dimension="nether", snapshot=True)["detail"])
            self.assertEqual(self.there("world/DIM-1/region/r.mca"), [True])
            self.assertIsNone(self.post("worlds/reset", world="world", dimension="nether", snapshot=False)["snapshot"])
        self.assertEqual(self.there("world/DIM-1/region/r.mca"), [False])

    def test_what_a_stopped_isopod_left_is_removed(self):
        self.write("world/level.dat", level())
        self.write(".isopod-copy-1/world/level.dat")
        self.write(".isopod-reset-1/0/region/r.mca")
        self.write("worlds/.isopod-copy-1/x")
        main.remove_unfinished_copies()
        self.assertEqual(self.there(".isopod-copy-1", ".isopod-reset-1", "worlds/.isopod-copy-1", "world/level.dat"), [False, False, False, True])

    def test_an_export_has_paper_dimensions_where_the_game_has_them(self):
        self.write("world/level.dat", level())
        self.write("world/region/r.mca", b"overworld")
        self.write("world/DIM-1/region/r.mca", b"from before Paper")
        self.write("world_nether/level.dat", level("world_nether"))
        self.write("world_nether/DIM-1/region/r.mca", b"nether")
        self.write("server.properties", b"rcon.password=canary\n")
        os.symlink("../server.properties", os.path.join(self.data, "world", "notes.txt"))
        with zipfile.ZipFile(io.BytesIO(self.client.get(self.post("worlds/export", world="world")["download"]).content)) as z:
            self.assertEqual(sorted(z.namelist()), ["world/DIM-1/region/r.mca", "world/level.dat", "world/region/r.mca"])
            self.assertEqual(z.read("world/DIM-1/region/r.mca"), b"nether")

    def test_reset_does_not_follow_a_link(self):
        self.write("world/level.dat", level())
        outside = os.path.join(self.tmp, "beta")
        os.makedirs(outside)
        with open(os.path.join(outside, "keep"), "w"):
            pass
        os.symlink(outside, os.path.join(self.data, "world", "DIM-1"))
        os.symlink(self.tmp, os.path.join(self.data, "world", "dimensions"))
        self.assertEqual(self.worlds()[0]["dimensions"], {})
        self.post("worlds/reset", 404, world="world", dimension="nether")
        self.assertTrue(os.path.exists(os.path.join(outside, "keep")))

    def test_duplicate(self):
        self.write("world/level.dat", level())
        self.write("world/uid.dat")
        self.write("world/session.lock")
        self.write("world/region/r.mca", b"map")
        self.write("world_nether/level.dat", level("world_nether"))
        self.assertEqual(self.post("worlds/duplicate", world="world", name=" Copy 1 ")["name"], "Copy 1")
        self.assertEqual(self.there("Copy 1/region/r.mca", "Copy 1_nether/level.dat", "Copy 1/uid.dat", "Copy 1/session.lock"), [True, True, False, False])
        self.assertEqual(self.dat("Copy 1").text((D, "LevelName")), "Copy 1")
        self.assertEqual(self.dat().text((D, "LevelName")), "world")
        for name in ("world", "Copy 1", "other_nether", "other_the_end", "mods", "Config", "", "..", "a/b", "../x", ".hidden", "a.", "x" * 64):
            self.post("worlds/duplicate", 400, world="world", name=name)
        self.write("b_the_end/x")
        self.post("worlds/duplicate", 400, world="world", name="b")
        self.assertEqual([n for n in os.listdir(self.data) if n.startswith(".")], [])

    def test_a_copy_that_fails_leaves_nothing(self):
        self.write("world/level.dat", level())
        with mock.patch.object(worlds.disk_space, "require", side_effect=disk_space.NotEnoughSpace("full")):
            self.post("worlds/duplicate", 507, world="world", name="copy")
        stop = threading.Event()
        stop.set()
        with self.assertRaises(backups.CopyCancelled):
            worlds.duplicate(self.path, self.env, "world", "copy", stop, lambda path: True)
        # It's running and doesn't say that it saved
        self.up = [mock.Mock(status="running")]
        self.post("worlds/duplicate", 409, world="world", name="copy")
        self.assertEqual(os.listdir(self.data), ["world"])

    def test_export(self):
        self.write("world/level.dat", level())
        self.write("world/session.lock")
        self.write("world/datapacks/a.zip")
        self.write("world_the_end/level.dat", level())
        self.write("world_the_end/DIM1/region/r.mca")
        # Someone deleted what was in it
        self.write("world_nether/level.dat", level())
        self.write("mods/a.jar")
        link = self.post("worlds/export", world="world")["download"]
        res = self.client.get(link)
        self.assertIn("Alpha%20-%20world.zip", res.headers["content-disposition"])
        with zipfile.ZipFile(io.BytesIO(res.content)) as z:
            self.assertEqual(sorted(z.namelist()), ["world/DIM1/region/r.mca", "world/datapacks/a.zip", "world/level.dat"])
        self.assertEqual(self.client.get(link).status_code, 404)
        self.post("worlds/export", 404, world="mods")


class BedrockTests(ServerCase):
    TYPE = "BEDROCK"

    def test_worlds(self):
        self.write("worlds/Bedrock level/level.dat")
        self.write("worlds/Bedrock level/levelname.txt", "§aMine".encode())
        self.write("worlds/Bedrock level/db/1.ldb")
        [world] = self.worlds()
        self.assertEqual((world["name"], world["level_name"], world["in_use"], world["dimensions"]), ("Bedrock level", "Mine", True, {}))
        self.post("worlds/duplicate", world="Bedrock level", name="Copy")
        with open(os.path.join(self.data, "worlds", "Copy", "levelname.txt")) as f:
            self.assertEqual(f.read(), "Copy")
        with zipfile.ZipFile(io.BytesIO(self.client.get(self.post("worlds/export", world="Copy")["download"]).content)) as z:
            self.assertEqual(sorted(z.namelist()), ["db/1.ldb", "level.dat", "levelname.txt"])
        self.post("worlds/reset", 400, world="Copy", dimension="nether")
        self.assertEqual(self.client.get(self.url + "/datapacks", params={"world": "Copy"}).status_code, 400)


class Server:
    """Answers /datapack like a real one."""

    def __init__(self, folder, on=()):
        self.folder, self.on, self.known, self.ran = folder, [f"file/{n}" for n in on], [f"file/{n}" for n in on], []
        self.starting = False
        self.refuses = ""

    def __call__(self, path, commands):
        if self.starting:
            raise datapacks.DatapackError("not yet", 409)
        return "\n".join(self.answer(c) for c in commands)

    def answer(self, command):
        if command == "datapack list":
            self.known = [f"file/{n}" for n in os.listdir(self.folder)] if os.path.isdir(self.folder) else []
            self.on = [p for p in self.on if p in self.known]
            # Real ones cut the names off after a few packs
            return f"There are {1 + len(self.on)} data pack(s) enabled: [vanilla (built-in)], [file/...There are no more data packs available"
        verb, name, *after = re.fullmatch(r'datapack (enable|disable) ("(?:[^"\\\\]|\\\\.)*")(?: after (".*"))?', command).groups()
        name = json.loads(name)
        if name not in self.known:
            return f"Unknown data pack '{name}'"
        if verb == "enable" and name in self.on:
            return f"Pack '{name}' is already enabled!"
        if after[0]:
            return f"Unknown data pack '{json.loads(after[0])}'"
        self.ran.append(command)
        if self.refuses:
            return self.refuses
        (self.on.append if verb == "enable" else self.on.remove)(name)
        return f"{verb.title()[:-1]}ing data pack [{name} (world)]"


class DatapackCase(ServerCase):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(main, "take_pre_update_snapshot", return_value=None))
        self.server = Server(os.path.join(self.data, "world", "datapacks"))
        self.enterContext(mock.patch.object(datapacks, "_run", lambda path, commands: self.server(path, commands)))

    def run_server(self, **kwargs):
        self.up = [mock.Mock(status="running")]
        self.server = Server(self.server.folder, **kwargs)

    def packs(self, world="world"):
        res = self.client.get(self.url + "/datapacks", params={"world": world})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def shown(self, world="world"):
        return {p["filename"]: p["enabled"] for p in self.packs(world)["packs"]}

    def upload(self, files, status=200, world="world"):
        res = self.client.post(self.url + "/datapacks/upload", data={"world": world}, files=[("files", f) for f in files])
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def lists(self):
        return self.dat().texts((D, "DataPacks", "Enabled")), self.dat().texts((D, "DataPacks", "Disabled"))


class DatapackTests(DatapackCase):
    def test_the_list_of_a_stopped_server(self):
        self.write("world/level.dat", level(on=["vanilla", "file/on.zip"], off=["file/off.zip"]))
        for name in ("on.zip", "off.zip", "new.zip", "renamed.zip.disabled"):
            self.write(f"world/datapacks/{name}", pack(description=[{"text": "§aA ", "color": "red"}, "pack"]))
        self.write("world/datapacks/broken.zip")
        self.write("world/datapacks/notes.txt")
        self.write("world/datapacks/bukkit/pack.mcmeta", b"{}")
        self.write("world/datapacks/folder/pack.mcmeta", b'{"pack": {"description": "Mine"}}')
        self.write("world/datapacks/empty/x")
        found = self.packs()
        self.assertEqual(found["state"], "stopped")
        self.assertEqual({p["filename"]: (p["enabled"], p["description"], p["broken"]) for p in found["packs"]}, {
            "on.zip": (True, "A pack", False), "off.zip": (False, "A pack", False), "new.zip": (True, "A pack", False),
            "renamed.zip.disabled": (False, "A pack", False), "broken.zip": (True, "", True), "folder": (True, "Mine", False)})

    def test_a_stopped_server_reads_its_lists_at_the_next_start(self):
        self.write("world/level.dat", level(on=["vanilla", "file/a.zip"], off=["trade"]))
        self.write("world/datapacks/a.zip", pack())
        self.write("world/datapacks/folder/pack.mcmeta", b"{}")
        self.post("datapacks/toggle", world="world", filename="a.zip", enabled=False)
        self.assertEqual(self.lists(), (["vanilla"], ["trade", "file/a.zip"]))
        # A folder can't be turned off by renaming it: the game loads any folder with a pack.mcmeta
        self.post("datapacks/toggle", world="world", filename="folder", enabled=False)
        self.assertEqual(self.shown(), {"a.zip": False, "folder": False})
        self.post("datapacks/toggle", world="world", filename="a.zip", enabled=True)
        self.assertEqual(self.lists(), (["vanilla", "file/a.zip"], ["trade", "file/folder"]))
        self.post("datapacks/delete", world="world", filename="folder")
        self.post("datapacks/delete", world="world", filename="a.zip")
        self.assertEqual((self.lists(), self.shown()), ((["vanilla"], ["trade"]), {}))
        self.post("datapacks/delete", 404, world="world", filename="a.zip")

    def test_a_pack_that_was_off_is_on_when_it_is_added_again(self):
        self.write("world/level.dat", level(off=["file/a.zip"]))
        self.assertEqual(self.upload([("a.zip", pack())]), {"installed": ["a.zip"], "active": False, "problem": None})
        self.assertEqual(self.lists(), (["vanilla", "file/a.zip"], []))

    def test_a_running_server_is_told(self):
        self.write("world/level.dat", level(off=["file/a.zip"]))
        self.write("world/datapacks/a.zip", pack())
        self.run_server(on=["a.zip"])
        # What it says counts, not what it saved
        self.assertEqual((self.packs()["state"], self.shown()), ("ready", {"a.zip": True}))
        self.post("datapacks/toggle", world="world", filename="a.zip", enabled=False)
        self.assertEqual((self.shown(), self.server.ran), ({"a.zip": False}, ['datapack disable "file/a.zip"']))
        self.post("datapacks/toggle", world="world", filename="a.zip", enabled=False)
        self.assertEqual(len(self.server.ran), 1)
        self.assertEqual(self.upload([("b.zip", pack())])["active"], True)
        # The same name again: it only reads the new file when it loads the pack again
        self.upload([("b.zip", pack())])
        self.assertEqual(self.server.ran[1:], ['datapack enable "file/b.zip"', 'datapack disable "file/b.zip"', 'datapack enable "file/b.zip"'])
        self.post("datapacks/delete", world="world", filename="b.zip")
        self.assertEqual(self.server.ran[-1], 'datapack disable "file/b.zip"')
        self.assertEqual(self.lists(), (["vanilla"], ["file/a.zip"]))

    def test_a_server_that_refuses(self):
        self.write("world/level.dat", level())
        self.run_server()
        self.server.refuses = "Something is wrong with it"
        added = self.upload([("a.zip", pack())])
        self.assertFalse(added["active"])
        self.assertIn("Something is wrong with it", added["problem"])
        self.assertIn("Something is wrong", self.post("datapacks/toggle", 409, world="world", filename="a.zip", enabled=True)["detail"])
        self.server.refuses = "Enabling data pack [file/a.zip (world)]\nReload failed; keeping old data"
        self.assertIn("Stop the server, turn the datapack on", self.post("datapacks/toggle", 409, world="world", filename="a.zip", enabled=True)["detail"])

    def test_a_world_that_cannot_say_which_packs_are_off(self):
        """One from a version before datapacks. The name does it then."""
        nothing = {D: {"LevelName": "world", "DataPacks": {"Enabled": ["vanilla"]}}}
        self.write("world/level.dat", gzip.compress(b"\x0a\0\0" + nbt(nothing)[1]))
        self.write("world/datapacks/a.zip", pack())
        self.assertEqual(self.post("datapacks/toggle", world="world", filename="a.zip", enabled=False)["filename"], "a.zip.disabled")
        self.assertEqual(self.shown(), {"a.zip.disabled": False})

    def test_an_upload_that_is_too_large_is_refused_while_it_arrives(self):
        self.write("world/level.dat", level())
        space = next(m for m in main.app.user_middleware if m.cls is disk_space.UploadSpaceMiddleware)
        path = next(p for p in space.kwargs["uploads"] if "datapacks" in p)
        seen = []

        async def endpoint(scope, receive, send):
            while (await receive()).get("more_body"):
                seen.append(1)
        app = disk_space.UploadSpaceMiddleware(endpoint, {path: ("this upload", 1000)})

        async def receive():
            return {"type": "http.request", "body": b"x" * 400, "more_body": True}
        for headers, chunks in (([(b"content-length", b"1001")], 0), ([], 3)):
            seen.clear()
            with self.assertRaises(HTTPException) as refused:
                asyncio.run(app({"type": "http", "path": self.url + "/datapacks/upload", "headers": headers}, receive, None))
            self.assertEqual((refused.exception.status_code, len(seen)), (413, chunks))

    def test_a_starting_server(self):
        self.write("world/level.dat", level(off=["file/a.zip"]))
        self.write("world/datapacks/a.zip", pack())
        self.run_server()
        self.server.starting = True
        self.assertEqual((self.packs()["state"], self.shown()), ("busy", {"a.zip": False}))
        self.post("datapacks/toggle", 409, world="world", filename="a.zip", enabled=True)
        self.assertEqual(self.upload([("b.zip", pack())]), {"installed": ["b.zip"], "active": False, "problem": None})
        self.post("datapacks/delete", world="world", filename="b.zip")
        # The server writes its own lists over level.dat, so nothing may be changed there
        self.assertEqual(self.lists(), (["vanilla"], ["file/a.zip"]))

    def test_other_worlds_dont_concern_the_running_server(self):
        self.write("world/level.dat", level())
        self.write("other/level.dat", level("other"))
        self.run_server()
        self.assertEqual(self.upload([("a.zip", pack())], world="other")["active"], False)
        self.post("datapacks/toggle", world="other", filename="a.zip", enabled=False)
        self.assertEqual((self.shown("other"), self.server.ran), ({"a.zip": False}, []))

    def test_before_the_world_is_made(self):
        self.upload([("a.zip", pack())])
        self.assertEqual(self.shown(), {"a.zip": True})
        self.assertEqual(self.post("datapacks/toggle", world="world", filename="a.zip", enabled=False), {"filename": "a.zip.disabled"})
        self.assertEqual(self.shown(), {"a.zip.disabled": False})
        self.assertEqual(self.post("datapacks/toggle", world="world", filename="a.zip.disabled", enabled=True), {"filename": "a.zip"})
        self.assertEqual(self.client.get(self.url + "/datapacks", params={"world": "nope"}).status_code, 404)
        self.env["VERSION"] = "1.12.2"
        self.assertIn("1.13", self.upload([("a.zip", pack())], 400)["detail"])

    def test_uploads(self):
        self.write("world/level.dat", level())
        self.upload([("nested.zip", pack(prefix="nested-main/"))])
        with zipfile.ZipFile(os.path.join(self.data, "world/datapacks/nested.zip")) as z:
            self.assertEqual(sorted(z.namelist()), ["data/a/function/b.mcfunction", "pack.mcmeta"])
        self.upload([("my pack/pack.mcmeta", b"{}"), ("my pack/data/x/a.json", b"1")])
        with zipfile.ZipFile(os.path.join(self.data, "world/datapacks/my pack.zip")) as z:
            self.assertEqual(sorted(z.namelist()), ["data/x/a.json", "pack.mcmeta"])
        self.upload([('we[ird].zip', pack())])
        self.assertEqual(set(self.shown()), {"nested.zip", "my pack.zip", "we_ird_.zip"})
        before = self.shown()
        two = pack({"a/pack.mcmeta": "{}", "b/pack.mcmeta": "{}"})
        for files, says in (([("a.zip", b"no zip")], "isn't a zip"), ([("a.zip", pack({"x": "y"}))], "isn't a datapack"),
                            ([("a.zip", pack({"pack.mcmeta": "{}", "assets/x": "y"}))], "resource pack"), ([("a.zip", two)], "several"),
                            ([("a.jar", pack())], ".zip file or a folder"), ([("a.zip", pack()), ("b.zip", pack())], ".zip file or a folder"),
                            ([("a/pack.mcmeta", b"{}"), ("a/../../x", b"")], "can't be used"), ([("a/pack.mcmeta", b"{}"), ("b/x", b"")], "can't be used")):
            self.assertIn(says, self.upload(files, 400)["detail"])
        with mock.patch.object(datapacks, "MAX_UPLOAD_BYTES", 100):
            self.upload([("big.zip", pack())], 413)
            self.upload([("big/pack.mcmeta", b"x" * 101)], 413)
        self.assertEqual(self.shown(), before)

    def test_a_link_cannot_send_a_pack_elsewhere(self):
        self.write("world/level.dat", level())
        outside = os.path.join(self.tmp, "beta")
        os.makedirs(outside)
        os.symlink(outside, os.path.join(self.data, "world", "datapacks"))
        self.upload([("a.zip", pack())], 403)
        self.assertEqual(os.listdir(outside), [])

    def test_modrinth(self):
        self.write("world/level.dat", level())
        first, second = pack(), pack(description="Newer")

        def version(name, data, needs=()):
            return [{"files": [{"url": f"https://cdn.modrinth.com/{name}", "filename": name, "primary": True, "size": len(data),
                                "hashes": {"sha1": hashlib.sha1(data, usedforsecurity=False).hexdigest(), "sha512": hashlib.sha512(data).hexdigest()}}],
                     "dependencies": [{"project_id": n, "dependency_type": "required"} for n in needs]}]
        web = Web({
            "api.modrinth.com/v2/project/terra": {"id": "T1", "slug": "terra", "title": "Terra", "icon_url": "https://cdn.modrinth.com/i.png"},
            "api.modrinth.com/v2/project/L1": {"id": "L1", "slug": "lib", "title": "Lib"},
            "api.modrinth.com/v2/project/T1/version": version("terra-1.zip", first, ["L1"]),
            "api.modrinth.com/v2/project/L1/version": version("lib.zip", first),
            "cdn.modrinth.com/terra-1.zip": first, "cdn.modrinth.com/lib.zip": first, "cdn.modrinth.com/terra-2.zip": second,
        })
        self.enterContext(web.patch())
        self.enterContext(mock.patch.object(main, "real_mc_version", mock.AsyncMock(return_value="1.21.1")))
        self.assertEqual(self.post("datapacks/install", world="world", project_id="terra")["installed"], ["terra-1.zip", "lib.zip"])
        asked = next(r for r in web.asked if r.url.path.endswith("T1/version"))
        self.assertEqual((asked.url.params["loaders"], asked.url.params["game_versions"]), ('["datapack"]', '["1.21.1"]'))
        shown = {p["filename"]: (p["project"], p["name"], p["url"]) for p in self.packs()["packs"]}
        self.assertEqual(shown["terra-1.zip"], ("T1", "Terra", "https://modrinth.com/datapack/terra"))
        # A newer version replaces the file of the old one, whatever it's called
        web.answers["api.modrinth.com/v2/project/T1/version"] = version("terra-2.zip", second)
        with mock.patch.object(main.server_operations, "operation", side_effect=main.server_operations.operation) as operation:
            self.post("datapacks/install", world="world", project_id="terra")
        # All at once, so nobody can put another terra-1.zip there in between
        operation.assert_called_once()
        self.assertEqual(self.shown(), {"lib.zip": True, "terra-2.zip": True})
        self.assertEqual(self.lists()[0], ["vanilla", "file/lib.zip", "file/terra-2.zip"])
        web.answers["cdn.modrinth.com/terra-2.zip"] = b"something else"
        self.post("datapacks/install", 502, world="world", project_id="terra")
        web.answers["api.modrinth.com/v2/project/T1/version"] = []
        self.assertIn("no datapack file for Minecraft 1.21.1", self.post("datapacks/install", 409, world="world", project_id="terra")["detail"])
        self.assertEqual(self.shown(), {"lib.zip": True, "terra-2.zip": True})
        # A copy of the world knows them too
        self.post("worlds/duplicate", world="world", name="copy")
        self.assertEqual([p["name"] for p in self.packs("copy")["packs"]], [p["name"] for p in self.packs()["packs"]])
        self.post("datapacks/delete", world="copy", filename="lib.zip")
        self.post("datapacks/delete", world="copy", filename="terra-2.zip")
        self.post("datapacks/delete", world="world", filename="lib.zip")
        self.assertEqual(list(main.get_instance_meta(self.path)[main.DATAPACK_RECORDS]), ["world/terra-2.zip"])

    def test_the_search_is_for_every_loader(self):
        hit = {"slug": "terra", "title": "Terra", "description": "", "project_id": "T1"}
        web = Web({"api.modrinth.com/v2/search": {"hits": [hit]}})
        with web.patch(), mock.patch.object(main, "real_mc_version", mock.AsyncMock(return_value="1.21.1")):
            res = self.client.get("/api/mods/search/modrinth", params={"class_type": "datapack", "loader": "PAPER", "mc_version": "1.21.1"})
        self.assertEqual(res.json()[0]["url"], "https://modrinth.com/datapack/terra")
        self.assertEqual(json.loads(web.asked[0].url.params["facets"]), [["project_type:datapack"], ["versions:1.21.1"]])


class PumpkinDatapackTests(DatapackCase):
    """Pumpkin only loads packs that are folders (#88), so they're unpacked."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(datapacks.pumpkin, "runs_in", return_value=True))
        self.write("world/level.dat", level())

    def leftovers(self):
        return [n for n in os.listdir(self.path) if n.startswith(".isopod-datapacks")]

    def test_a_pack_is_unpacked_and_can_be_replaced(self):
        self.run_server()
        self.assertEqual(self.upload([("a.zip", pack(prefix="inner/"))]), {"installed": ["a"], "active": True, "problem": None})
        at = os.path.join(self.data, "world", "datapacks")
        with open(os.path.join(at, "a", "data", "a", "function", "b.mcfunction")) as f:
            self.assertEqual(f.read(), "say hi")
        self.upload([("a.zip", pack({"pack.mcmeta": "{}", "data/new": "x"}))])
        self.assertEqual((os.listdir(at), sorted(os.listdir(os.path.join(at, "a", "data")))), (["a"], ["new"]))
        self.assertEqual(self.server.ran, ['datapack enable "file/a"', 'datapack disable "file/a"', 'datapack enable "file/a"'])
        self.post("datapacks/toggle", world="world", filename="a", enabled=False)
        self.assertEqual(self.shown(), {"a": False})
        self.post("datapacks/delete", world="world", filename="a")
        self.assertEqual((os.listdir(at), self.leftovers()), ([], []))

    def test_nothing_of_a_damaged_pack_stays(self):
        self.upload([("a.zip", pack({"pack.mcmeta": "{}", "data/old": "x"}))])
        damaged = pack({"pack.mcmeta": "{}", "data/b": "some text"}).replace(b"some text", b"same text")
        self.assertIn("can't be unpacked", self.upload([("a.zip", damaged)], 400)["detail"])
        # A file where others need a folder
        self.assertIn("can't be unpacked", self.upload([("a.zip", pack({"pack.mcmeta": "{}", "data": "x", "data/b": "x"}))], 400)["detail"])
        self.assertEqual(os.listdir(os.path.join(self.data, "world", "datapacks", "a", "data")), ["old"])
        self.assertEqual(self.leftovers(), [])

    def test_the_old_pack_comes_back_if_the_new_one_cannot_be_placed(self):
        self.upload([("a.zip", pack({"pack.mcmeta": "{}", "data/old": "x"}))])
        real = datapacks.hybrids.PluginFolder.move_in

        def move_in(folder, source, name):
            if not os.path.basename(source).startswith("old-"):
                raise OSError(28, "No space left on device")
            real(folder, source, name)
        with mock.patch.object(datapacks.hybrids.PluginFolder, "move_in", move_in):
            self.upload([("a.zip", pack())], 500)
        self.assertEqual(os.listdir(os.path.join(self.data, "world", "datapacks", "a", "data")), ["old"])

    def test_a_zip_that_was_there_already_does_not_load(self):
        self.write("world/datapacks/b.zip", pack())
        self.write("world/datapacks/c.zip.disabled", pack())
        self.assertEqual(self.shown(), {"b.zip": False, "c.zip.disabled": False})
        for name in ("b.zip", "c.zip.disabled"):
            self.assertIn("doesn't load zipped datapacks", self.post("datapacks/toggle", 409, world="world", filename=name, enabled=True)["detail"])
        self.post("datapacks/delete", world="world", filename="b.zip")
        self.assertEqual(self.shown(), {"c.zip.disabled": False})
        # Adding it again, as the message says, replaces it
        self.upload([("c.zip", pack())])
        self.assertEqual(self.shown(), {"c": True})


class CommandTests(unittest.TestCase):
    def run_with(self, stdout):
        self.enterContext(mock.patch.object(datapacks.instance_compose, "command", lambda path, *args: list(args)))
        return self.enterContext(mock.patch.object(datapacks.subprocess, "run", return_value=mock.Mock(returncode=0, stdout=stdout)))

    def test_reads_what_servers_answer(self):
        # As Paper 26.3 answers
        run = self.run_with("> There are 6 data pack(s) enabled: \x1b[0m[vanilla (built-in)], [file/a.zip (world)], [file/a long na...There are 2 data pack(s) available: [file/off.zip (world)]\n"
                            "> Pack 'file/a long name.zip' is already enabled!\n> Unknown data pack 'file/ no such pack'\n> Unknown data pack 'file/bad.zip'\n> ")
        self.assertEqual(datapacks._ask("/x", ["a long name.zip", "off.zip", "bad.zip", "a\nstop"]), {"a long name.zip"})
        self.assertEqual(run.call_args[1]["input"], "datapack list\n" + "".join(
            f'datapack enable "file/{n}" after "file/ no such pack"\n' for n in ("a long name.zip", "off.zip", "bad.zip")))
        run.return_value.stdout = ""
        with self.assertRaises(datapacks.DatapackError):
            datapacks._ask("/x", ["a.zip"])

    def test_a_name_is_never_another_command(self):
        run = self.run_with("ok")
        with mock.patch.object(datapacks, "_ask", side_effect=[set(), {'a"b\\'}]):
            datapacks._switch("/x", 'a"b\\', True)
        self.assertEqual(run.call_args[1]["input"], 'datapack enable "file/a\\"b\\\\"\n')
        with self.assertRaises(datapacks.DatapackError):
            datapacks._switch("/x", "a\nstop", True)


if __name__ == "__main__":
    unittest.main()
