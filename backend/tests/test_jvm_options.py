"""Java launch options in the Configuration tab (#56)."""
import asyncio
import os
import tempfile
import unittest
from unittest.mock import patch

import yaml
from fastapi import HTTPException
from backend import curseforge_installs, jvm_options, main


class SizeTests(unittest.TestCase):
    def test_sizes_java_takes(self):
        for given, expected in (("4G", "4G"), ("512m", "512M"), (" 2g ", "2G"),
                                ("1.5G", "1536M"), ("2GB", "2048M"), ("1T", "1048576M")):
            with self.subTest(given=given):
                self.assertEqual(jvm_options.java_size(given), expected)

    def test_refuses_what_java_cannot_read(self):
        for given in ("lots", "4", "-1G", "0G", "75%", "4 G 2", "1G -version"):
            with self.subTest(given=given), self.assertRaises(ValueError):
                jvm_options.java_size(given)


class OptionTests(unittest.TestCase):
    def test_accepts_ordinary_options(self):
        jvm_options.check_options(
            f"{curseforge_installs.ADD_OPENS} -XX:+UseZGC\n-Dkey=a=b,c -XX:MaxGCPauseMillis=100 "
            "-Xss2M -javaagent:/data/agent.jar @/data/args.txt --add-modules jdk.incubator.vector")

    def test_refuses_what_keeps_the_server_from_starting(self):
        for options in ("UseZGC", "-Dname='two words'", '-Dname="x"', "-Xmx8G", "-Xms1G", "-XX:MaxHeapSize=8g",
                        "-XX:InitialHeapSize=1g", "-jar other.jar", "-version", "-cp x", "-Dname=O'Brien",
                        "--module=java.base/java.lang.String", "--class-path=x", "--add-opens",
                        "--add-opens -Dx=1", "-", "-Dx=" + "y" * 9000):
            with self.subTest(options=options[:30]), self.assertRaises(ValueError):
                jvm_options.check_options(options)

    def test_collectors(self):
        aikar = {"USE_AIKAR_FLAGS": "true"}
        self.assertEqual(jvm_options.collectors({}), [])
        self.assertEqual(jvm_options.collectors({**aikar, "JVM_OPTS": "-XX:+UseG1GC"}), ["G1"])
        self.assertEqual(jvm_options.collectors({**aikar, "JVM_OPTS": "-XX:+UseZGC"}), ["G1", "Z"])
        self.assertEqual(jvm_options.collectors({**aikar, "JVM_XX_OPTS": "-XX:+UseSerialGC"}), ["G1", "Serial"])
        # The last word about a collector counts
        self.assertEqual(jvm_options.collectors({**aikar, "JVM_OPTS": "-XX:-UseG1GC -XX:+UseZGC"}), ["Z"])
        self.assertEqual(jvm_options.collectors({"USE_MEOWICE_FLAGS": "TRUE", "USE_MEOWICE_ZGC_FLAGS": "TRUE"}), ["Z"])


class ApplyTests(unittest.TestCase):
    def apply(self, env, old=None):
        jvm_options.apply_settings(env, old or {})
        return env

    def test_initial_memory_is_independent_but_not_above_the_maximum(self):
        self.assertEqual(self.apply({"MEMORY": "4G", "INIT_MEMORY": "1.5G"}), {"MEMORY": "4G", "INIT_MEMORY": "1536M"})
        self.apply({"MEMORY": "4G", "INIT_MEMORY": "4096M"})
        for env in ({"MEMORY": "2G", "INIT_MEMORY": "3G"}, {"MEMORY": "4G", "MAX_MEMORY": "2G", "INIT_MEMORY": "3G"},
                    {"INIT_MEMORY": "2G"}, {"MEMORY": "4G", "MAX_MEMORY": "2G"}):
            with self.subTest(env=env), self.assertRaisesRegex(ValueError, "can't be more than the server's RAM"):
                self.apply(env)

    def test_lowering_ram_below_the_initial_memory_is_refused(self):
        with self.assertRaisesRegex(ValueError, "can't be more than the server's RAM"):
            self.apply({"MEMORY": "1G", "INIT_MEMORY": "2G"}, {"MEMORY": "4G", "INIT_MEMORY": "2G"})

    def test_what_was_already_there_is_left_alone(self):
        old = {"MEMORY": "75%", "INIT_MEMORY": "3G", "JVM_OPTS": "-Xmx9G '", "USE_AIKAR_FLAGS": "true",
               "JVM_XX_OPTS": "-XX:+UseZGC"}
        self.assertEqual(self.apply({**old, "MOTD": "new"}, old), {**old, "MOTD": "new"})


class SaveTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "alpha")
        os.makedirs(os.path.join(self.path, "data"))
        self.compose = os.path.join(self.path, "docker-compose.yml")
        self.env = {"EULA": "TRUE", "TYPE": "PAPER", "VERSION": "1.21.4", "MEMORY": "4G"}
        self.write(self.env)
        for target, value in (("get_instance_path", self.path), ("take_pre_update_snapshot", None)):
            patcher = patch.object(main, target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def write(self, env, image="itzg/minecraft-server"):
        with open(self.compose, "w") as f:
            yaml.dump({"services": {"mc": {"image": image, "environment": env}}}, f)

    def saved(self):
        with open(self.compose) as f:
            return main.env_as_dict(main.instance_compose.read_yaml(f)["services"]["mc"]["environment"])

    def save(self, env, image="itzg/minecraft-server"):
        return asyncio.run(main.update_config("alpha", main.InstanceConfig(image=image, environment=env)))

    def test_options_reach_the_compose_file(self):
        extra = {"USE_AIKAR_FLAGS": "true", "INIT_MEMORY": "1G", "JVM_OPTS": "-Dexample=$x"}
        self.save({**self.env, **extra})
        self.assertLessEqual(extra.items(), self.saved().items())

    def test_a_refused_option_changes_nothing(self):
        for extra in ({"JVM_OPTS": "-Xmx9G"}, {"INIT_MEMORY": "5G"}, {"MEMORY": "4"},
                      {"USE_AIKAR_FLAGS": "true", "JVM_OPTS": "-XX:+UseZGC"}):
            with self.subTest(extra=extra), self.assertRaises(HTTPException) as caught:
                self.save({**self.env, **extra})
            self.assertEqual(caught.exception.status_code, 400)
            self.assertEqual(self.saved(), self.env)

    def test_bedrock_has_no_java(self):
        env = {"EULA": "TRUE", "TYPE": "BEDROCK", "JVM_OPTS": "leftover"}
        image = "itzg/minecraft-bedrock-server"
        self.write({k: v for k, v in env.items() if k != "JVM_OPTS"}, image)
        self.save(env, image)
        self.assertEqual(self.saved()["JVM_OPTS"], "leftover")

    def test_new_servers_get_a_size_java_takes(self):
        self.assertEqual(main.creation_memory("1.5G"), "1536M")
        for value in ("0G", "4", "lots"):
            with self.subTest(value=value), self.assertRaises(HTTPException):
                main.creation_memory(value)


if __name__ == "__main__":
    unittest.main()
