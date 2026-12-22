"""RAM suggestions for modpacks and Java heap out-of-memory crashes (#284)."""
import io
import json
import os
import tempfile
import unittest
import zipfile

from backend import crashes, memory_advice

GIB = 1024 ** 3


def zip_bytes(files: dict) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buffer.getvalue()


class SuggestTests(unittest.TestCase):
    def test_grows_with_mod_count(self):
        self.assertEqual(memory_advice.suggest(0)["memory"], "2G")
        self.assertEqual(memory_advice.suggest(30)["memory"], "3G")
        self.assertEqual(memory_advice.suggest(120)["memory"], "4G")
        self.assertEqual(memory_advice.suggest(200)["memory"], "6G")
        self.assertEqual(memory_advice.suggest(450)["memory"], "8G")

    def test_pack_recommendation_wins_over_mod_count(self):
        advice = memory_advice.suggest(450, recommended_mb=5000)
        self.assertEqual(advice["memory"], "5G")
        self.assertEqual(advice["basis"], "pack")

    def test_near_whole_recommendation_is_not_rounded_up(self):
        # All the Mods 10 recommends 8196 MB
        self.assertEqual(memory_advice.suggest(499, recommended_mb=8196)["memory"], "8G")
        self.assertEqual(memory_advice.suggest(10, recommended_mb=3500)["memory"], "4G")

    def test_capped_to_docker_host_memory(self):
        # Docker Desktop's default VM on an 8 GB Mac
        advice = memory_advice.suggest(450, host_memory=int(7.75 * GIB))
        self.assertEqual(advice["memory"], "5G")
        self.assertEqual(advice["wanted"], "8G")
        self.assertTrue(advice["capped"])

    def test_not_capped_on_big_host(self):
        advice = memory_advice.suggest(450, host_memory=32 * GIB)
        self.assertEqual(advice["memory"], "8G")
        self.assertFalse(advice["capped"])

    def test_tiny_host_still_gets_one_gig(self):
        self.assertEqual(memory_advice.suggest(450, host_memory=2 * GIB)["memory"], "1G")


class PackCountTests(unittest.TestCase):
    def test_mrpack_counts_server_mods_only(self):
        index = {"files": [
            {"path": "mods/a.jar", "env": {"client": "required", "server": "required"}},
            {"path": "mods/b.jar"},
            {"path": "mods/sodium.jar", "env": {"client": "required", "server": "unsupported"}},
            {"path": "resourcepacks/pack.zip", "env": {"server": "optional"}},
        ]}
        data = zip_bytes({"modrinth.index.json": json.dumps(index)})
        self.assertEqual(memory_advice.mrpack_counts(data), (2, None))

    def test_curseforge_manifest_counts_files_and_bundled_jars(self):
        manifest = {"minecraft": {"version": "1.21.1", "recommendedRam": 8192},
                    "files": [{"projectID": i, "fileID": i} for i in range(3)],
                    "overrides": "overrides"}
        data = zip_bytes({
            "manifest.json": json.dumps(manifest),
            "overrides/mods/extra.jar": b"",
            "overrides/config/x.toml": b"",
        })
        self.assertEqual(memory_advice.cf_manifest_counts(data), (4, 8192))

    def test_curseforge_manifest_without_recommendation(self):
        data = zip_bytes({"manifest.json": json.dumps({"files": [{}]})})
        self.assertEqual(memory_advice.cf_manifest_counts(data), (1, None))


class HeapExhaustedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = self.tmp.name
        os.makedirs(os.path.join(self.path, "data", "logs"))

    def tearDown(self):
        self.tmp.cleanup()

    def write_log(self, text):
        with open(os.path.join(self.path, "data", "logs", "latest.log"), "w") as f:
            f.write(text)

    def test_detects_java_heap_space(self):
        self.write_log("loading\n[modloading-sync-worker/ERROR]: Caught exception\njava.lang.OutOfMemoryError: Java heap space\n")
        self.assertTrue(crashes.heap_exhausted(self.path))

    def test_other_crash_is_not_out_of_memory(self):
        self.write_log("java.lang.NullPointerException\n")
        self.assertFalse(crashes.heap_exhausted(self.path))

    def test_missing_log(self):
        self.assertFalse(crashes.heap_exhausted(os.path.join(self.path, "nope")))

    def test_watchdog_reports_heap_oom_as_out_of_memory(self):
        self.write_log("java.lang.OutOfMemoryError: Java heap space\n")
        saved = {}
        watchdog = crashes.CrashWatchdog(
            resolve_instance=lambda project: self.path,
            save_meta=lambda path, meta: saved.update(meta),
            get_policy=lambda path: "always",
            halt=lambda *args: None,
        )
        event = {"Type": "container", "Action": "die",
                 "Actor": {"ID": "c1", "Attributes": {"com.docker.compose.project": "atm", "exitCode": "1"}}}
        crash = watchdog.handle_event(event, now=1000.0)
        self.assertTrue(crash["oom_killed"])
        self.assertTrue(saved["last_crash"]["oom_killed"])


    def test_watchdog_reads_container_output_when_java_exits_first(self):
        # With -XX:+ExitOnOutOfMemoryError the game log never records the error
        self.write_log("[main/INFO]: Preparing spawn area: 0%\n")
        saved = {}
        watchdog = crashes.CrashWatchdog(
            resolve_instance=lambda project: self.path,
            save_meta=lambda path, meta: saved.update(meta),
            get_policy=lambda path: "always",
            halt=lambda *args: None,
            container_log=lambda cid: "Terminating due to java.lang.OutOfMemoryError: Java heap space\n",
        )
        event = {"Type": "container", "Action": "die",
                 "Actor": {"ID": "c1", "Attributes": {"com.docker.compose.project": "p2", "exitCode": "3"}}}
        self.assertTrue(watchdog.handle_event(event, now=1000.0)["oom_killed"])


class ExitOnOomTests(unittest.TestCase):
    def test_added_once_and_keeps_user_options(self):
        env = {"JVM_XX_OPTS": "-XX:+UseZGC"}
        self.assertTrue(crashes.exit_on_oom(env))
        self.assertEqual(env["JVM_XX_OPTS"], "-XX:+UseZGC -XX:+ExitOnOutOfMemoryError")
        self.assertFalse(crashes.exit_on_oom(env))

    def test_start_repair_adds_it_to_java_servers_only(self):
        from backend import main
        java = {"services": {"mc": {"image": "itzg/minecraft-server:2026.11.1-java21",
                                    "environment": ["TYPE=FABRIC", "MEMORY=4G"]}}}
        self.assertIn("JVM_XX_OPTS", main.repair_install_settings(java))
        self.assertIn("JVM_XX_OPTS=-XX:+ExitOnOutOfMemoryError", java["services"]["mc"]["environment"])
        self.assertEqual(main.repair_install_settings(java), [])
        bedrock = {"services": {"mc": {"image": "itzg/minecraft-bedrock-server:2026.11.1",
                                       "environment": ["EULA=TRUE"]}}}
        self.assertEqual(main.repair_install_settings(bedrock), [])



class CreateMemoryValidationTests(unittest.TestCase):
    def test_rejects_bad_ram_before_creating_anything(self):
        import asyncio
        from fastapi import HTTPException
        from backend import main
        req = main.CreateInstanceRequest(name="x", template="vanilla", port=25565,
                                         memory="lots", eula_accepted=True)
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(main._create_instance(req))
        self.assertEqual(ctx.exception.status_code, 400)

    def test_accepts_sizes_itzg_understands(self):
        from backend import main
        for value in ("4G", "3072M", "1.5G", "8g"):
            self.assertTrue(main.MEMORY_RE.fullmatch(value), value)
        for value in ("4", "4GB", "-1G", "${X}"):
            self.assertFalse(main.MEMORY_RE.fullmatch(value), value)


class Java11For116Tests(unittest.TestCase):
    def test_new_116_servers_get_java11_and_older_keep_java8(self):
        from backend import main
        self.assertEqual(main.get_java_tag_for_mc_version("1.16.5"), "java11")
        self.assertEqual(main.get_java_tag_for_mc_version("1.12.2"), "java8")
        self.assertEqual(main.get_java_tag_for_mc_version("1.17.1"), "java17")

    def test_start_moves_existing_116_server_off_java8(self):
        from backend import main
        config = {"services": {"mc": {"image": "itzg/minecraft-server:2026.11.1-java8",
                                      "environment": ["TYPE=AUTO_CURSEFORGE", "VERSION=1.16.5"]}}}
        self.assertIn("image", main.repair_install_settings(config))
        self.assertEqual(config["services"]["mc"]["image"], "itzg/minecraft-server:2026.11.1-java11")

    def test_start_leaves_112_server_on_java8(self):
        from backend import main
        config = {"services": {"mc": {"image": "itzg/minecraft-server:2026.11.1-java8",
                                      "environment": ["TYPE=FORGE", "VERSION=1.12.2"]}}}
        self.assertNotIn("image", main.repair_install_settings(config))
        self.assertTrue(config["services"]["mc"]["image"].endswith("-java8"))


if __name__ == "__main__":
    unittest.main()
