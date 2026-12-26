"""How the container stops (#437). Runs the image's own /entrypoint.sh, with stand-ins for Docker."""
import os
import signal
import subprocess
import tempfile
import time
import unittest

ENTRYPOINT = "/entrypoint.sh"

DOCKERD = """#!/bin/bash
echo "dockerd started" >> "$EVENTS"
trap 'sleep 1; echo "servers saved" >> "$EVENTS"; exit 0' TERM
while true; do sleep 0.1; done
"""
DOCKER = """#!/bin/bash
[ "$1" != ps ] || echo sleeping-server
[ "$1" != exec ] || echo "woke $2" >> "$EVENTS"
"""
APP = """#!/bin/bash
echo "app started" >> "$EVENTS"
trap 'echo "app stopped" >> "$EVENTS"; exit 0' TERM
%s
while true; do sleep 0.1; done
"""


@unittest.skipUnless(os.path.exists(ENTRYPOINT) and os.path.exists("/.dockerenv"), "needs Isopod's image")
class EntrypointStopTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.events_file = self.script("events", "")
        self.script("dockerd", DOCKERD)
        self.script("docker", DOCKER)

    def script(self, name, text):
        path = os.path.join(self.folder, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(path, 0o700)
        return path

    def run_entrypoint(self, app_line="", **env):
        process = subprocess.Popen(
            [ENTRYPOINT, self.script("app", APP % app_line)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
            env={**os.environ, "PATH": f"{self.folder}:{os.environ['PATH']}", "EVENTS": self.events_file,
                 "SERVERS_DIR": self.folder, **env})
        self.addCleanup(self.end, process)
        return process

    def end(self, process):
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()

    def events(self):
        with open(self.events_file, encoding="utf-8") as f:
            return f.read().splitlines()

    def wait_for(self, event):
        deadline = time.monotonic() + 20
        while event not in self.events():
            self.assertLess(time.monotonic(), deadline, f"No '{event}' in {self.events()}")
            time.sleep(0.05)

    def test_stopping_the_container_lets_the_servers_save(self):
        process = self.run_entrypoint()
        self.wait_for("app started")
        process.terminate()
        self.assertEqual(process.wait(20), 0)
        self.assertEqual(self.events(), ["dockerd started", "app started", "app stopped", "woke sleeping-server", "servers saved"])

    def test_an_app_that_hangs_doesnt_keep_the_servers_from_saving(self):
        process = self.run_entrypoint("trap '' TERM")
        self.wait_for("app started")
        process.terminate()
        self.assertEqual(process.wait(20), 0)
        self.assertEqual(self.events()[-1], "servers saved")

    def test_servers_save_when_isopod_ends_by_itself(self):
        process = self.run_entrypoint("exit 3")
        # Docker's restart policy still sees how it ended
        self.assertEqual(process.wait(20), 3)
        self.assertEqual(self.events()[-1], "servers saved")

    def test_with_the_hosts_docker_isopod_is_the_main_process(self):
        process = self.run_entrypoint("exec sleep 60", ISOPOD_DOCKER_MODE="host")
        self.wait_for("app started")
        process.terminate()
        # Ended by the signal itself: there's no script around it that could stop the host's Docker
        self.assertEqual(process.wait(20), -signal.SIGTERM)
        self.assertEqual(self.events(), ["app started"])


if __name__ == "__main__":
    unittest.main()
