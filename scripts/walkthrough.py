#!/usr/bin/env python3
"""A throwaway Isopod to try this checkout in, with an account and running servers.

    python scripts/walkthrough.py up        build and start it, and print how to log in
    python scripts/walkthrough.py check     check the everyday actions on its servers, in about a minute
    python scripts/walkthrough.py down      remove it with all its data

It runs in its own container next to any other Isopod and never touches those. `up` again replaces it
with the current code and new servers. --name lets several run at once, for example one per issue.

`check` covers what doesn't need eyes. See docs/agents/walkthrough.md for the rest.
"""
import argparse
import http.cookiejar
import io
import json
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LABEL = "isopod.walkthrough"
# Only this computer can reach it, and it only holds test servers
LOGIN = {"username": "tester", "password": "walkthrough-only"}
SERVERS = {"java": ("paper", 25565), "bedrock": ("bedrock", 19132)}
# The permissions Docker-in-Docker needs, as in isopod-compose.yml
RUN_ARGS = ["--cap-add", "SYS_ADMIN", "--cap-add", "NET_ADMIN", "--cap-add", "SYS_PTRACE",
            "--security-opt", "seccomp:unconfined", "--security-opt", "apparmor:unconfined",
            "--device", "/dev/fuse", "--cgroupns", "private"]


class WalkthroughError(Exception):
    pass


def docker(*args: str, check: bool = True, timeout: float = 120, **options) -> subprocess.CompletedProcess:
    try:
        result = subprocess.run(["docker", *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                                timeout=timeout, **options)
    except subprocess.TimeoutExpired:
        raise WalkthroughError(f"docker {args[0]} took more than {timeout:.0f} seconds") from None
    if check and result.returncode:
        raise WalkthroughError(f"docker {args[0]} failed: {result.stderr}")
    return result


def wait_for(what: str, ready, seconds: float = 180, every: float = 0.5):
    deadline = time.monotonic() + seconds
    while not (value := ready()):
        if time.monotonic() > deadline:
            raise TimeoutError(f"{what} took more than {seconds:.0f} seconds")
        time.sleep(every)
    return value


class Isopod:
    """The dashboard's API, for `check` and for checks of a single change:

        import sys; sys.path.insert(0, "scripts")
        from walkthrough import Isopod
        app = Isopod("349")
        app.call("POST", "/api/instances/java/export")
    """

    def __init__(self, name: str = "main"):
        self.container = f"isopod-walk-{name}"
        if ("container", self.container) not in _ours(name):
            raise WalkthroughError(f"There's no {self.container}. Start it with: python scripts/walkthrough.py up --name {name}")
        self.url = f"http://{docker('port', self.container, '8000/tcp').stdout.split()[0]}"
        self._opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.call("POST", "/api/auth/login", LOGIN)

    def request(self, method: str, path: str, body=None) -> tuple:
        """(status, answer). The answer is parsed if it's JSON, and bytes otherwise."""
        return _request(self._opener, self.url, method, path, body)

    def call(self, method: str, path: str, body=None):
        status, answer = self.request(method, path, body)
        if status >= 400:
            raise AssertionError(f"{method} {path} answered {status}: {answer}")
        return answer

    def online(self, server: str) -> bool:
        return self.call("GET", f"/api/instances/{server}/status").get("startup_status") == "Online"

    def shell(self, command: str) -> str:
        """Run a command in the throwaway container, where the servers' containers are too. It has to succeed."""
        return docker("exec", self.container, "sh", "-c", command).stdout


def _request(opener, url: str, method: str, path: str, body=None) -> tuple:
    request = urllib.request.Request(url + path, method=method, headers={"Content-Type": "application/json", "Origin": url},
                                     data=None if body is None else json.dumps(body).encode())
    try:
        with opener.open(request, timeout=600) as response:
            status, kind, data = response.status, response.headers.get_content_type(), response.read()
    except urllib.error.HTTPError as e:
        status, kind, data = e.code, e.headers.get_content_type(), e.read()
    return status, json.loads(data) if kind == "application/json" else data


def _free_port(first: int = 8100) -> int:
    for port in range(first, first + 100):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)):
                return port
    raise WalkthroughError("No free port for the dashboard.")


def _volumes(container: str) -> list:
    return [f"{container}-servers", f"{container}-docker"]


def _label(kind: str, name: str) -> str:
    """Says what it's on, because a container also has the labels of its image."""
    return f"{LABEL}={kind}:{name}"


def _ours(name: str) -> list:
    """(kind, name) of what this script made for this name and is still there. An error if something
    else has one of the names, so that nothing of anyone else's is ever replaced or removed."""
    container = f"isopod-walk-{name}"
    found = []
    for kind, item, labels in (("container", container, ".Config.Labels"), ("image", f"isopod:walk-{name}", ".Config.Labels"),
                               *(("volume", v, ".Labels") for v in _volumes(container))):
        result = docker(kind, "inspect", "-f", f'{{{{index {labels} "{LABEL}"}}}}', item, check=False)
        if result.returncode:
            if "no such" not in result.stderr.lower():
                raise WalkthroughError(f"Couldn't look at the {kind} {item}: {result.stderr}")
        elif f"{LABEL}={result.stdout.strip()}" != _label(kind, name):
            raise WalkthroughError(f"The {kind} {item} wasn't made by this script. Pick another --name.")
        else:
            found.append((kind, item))
    return found


def down(name: str, keep_image: bool = False) -> None:
    # The container comes first: it uses the others
    for kind, item in _ours(name):
        if kind == "container":
            docker("rm", "-f", item)
        elif kind == "volume":
            docker("volume", "rm", item)
        elif not keep_image:
            docker("image", "rm", item)


def _seed_images(container: str) -> None:
    """Give it this computer's copies of the Minecraft images, so that it doesn't download them each time."""
    text = (ROOT / "backend" / "server_hardening.py").read_text(encoding="utf-8")
    for kind, image in (("JAVA", "itzg/minecraft-server"), ("BEDROCK", "itzg/minecraft-bedrock-server")):
        tag = f"{image}:{re.search(rf'{kind}_IMAGE_VERSION = .([^\"]+).', text).group(1)}"
        if docker("image", "inspect", tag, check=False).returncode:
            docker("pull", "-q", tag, timeout=1800)
        with subprocess.Popen(["docker", "save", tag], stdout=subprocess.PIPE) as save:
            try:
                docker("exec", "-i", container, "docker", "load", "-q", stdin=save.stdout, timeout=600)
                if save.wait(30):
                    raise WalkthroughError(f"docker save failed for {tag}")
            except subprocess.TimeoutExpired:
                raise WalkthroughError(f"docker save didn't finish for {tag}") from None
            finally:
                save.kill()


def up(name: str, port: int | None, with_servers: bool) -> None:
    started = time.monotonic()
    container, image = f"isopod-walk-{name}", f"isopod:walk-{name}"
    _ours(name)
    print("Building the image...", flush=True)
    docker("build", "-q", "--label", _label("image", name), "-t", image, str(ROOT), timeout=1800)
    down(name, keep_image=True)
    port = port or _free_port()
    servers, images = _volumes(container)
    for volume in (servers, images):
        docker("volume", "create", "--label", _label("volume", name), volume)
    # As in docker/isopod-compose.macos.yml
    storage = ["-e", "DOCKER_STORAGE_DRIVER=overlay2"] if sys.platform == "darwin" else []
    docker("run", "-d", "--name", container, "--label", _label("container", name), *RUN_ARGS,
           "-p", f"127.0.0.1:{port}:8000", "-v", f"{servers}:/servers", "-v", f"{images}:/var/lib/docker",
           "-e", "SERVERS_DIR=/servers", *storage, image)
    url = f"http://localhost:{port}"
    opener = urllib.request.build_opener()

    def answers() -> bool:
        try:
            return _request(opener, url, "GET", "/api/health")[0] == 200
        except OSError:
            return False
    wait_for("Isopod's start", answers, 60)
    code = docker("exec", container, "cat", "/servers/.isopod_setup_code").stdout.strip()
    status, answer = _request(opener, url, "POST", "/api/auth/setup", {**LOGIN, "setup_code": code})
    if status >= 400:
        raise WalkthroughError(f"Couldn't make the account: {answer}")
    # Browsers share the cookies of all ports of one host. With a host of its own, logging in to one
    # walkthrough doesn't log out another. Only browsers know that these names are this computer.
    host = f"walk-{name}.localhost" if re.fullmatch(r"[a-z0-9-]+", name) else "localhost"
    print(f"http://{host}:{port}   container {container}   user tester, password walkthrough-only", flush=True)
    if with_servers:
        print("Starting a Java and a Bedrock server...", flush=True)
        _seed_images(container)
        app = Isopod(name)

        def start(server: str) -> None:
            template, game_port = SERVERS[server]
            app.call("POST", "/api/instances", {"name": server, "template": template, "port": game_port, "eula_accepted": True})
            app.call("POST", f"/api/instances/{server}/start")
            wait_for(f"The {server} server's start", lambda: app.online(server))
        with ThreadPoolExecutor() as pool:
            list(pool.map(start, SERVERS))
    print(f"Ready in {time.monotonic() - started:.0f} s. Remove it with: python scripts/walkthrough.py down --name {name}")


def check_server(app: Isopod, server: str) -> list:
    """The everyday actions on one running server. Returns (what, how it went) pairs."""
    results = []
    at = f"/api/instances/{server}"
    made = {}

    def step(what: str, work) -> None:
        started = time.monotonic()
        try:
            problem = work()
        except Exception as e:
            problem = f"{type(e).__name__}: {e}"
        results.append((f"{server}: {what}", problem, time.monotonic() - started))

    def export():
        ready = app.call("POST", f"{at}/export")
        data = app.call("GET", ready["download"])
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if archive.testzip() or not any(n.endswith("level.dat") for n in archive.namelist()):
                return "the .zip is damaged or has no world"

    def back_up():
        name = app.call("POST", f"{at}/backups")["name"]
        if name not in [b["name"] for b in app.call("GET", f"{at}/backups")["backups"]]:
            return "it isn't listed"
        made["backup"] = name

    def duplicate():
        made["copy"] = app.call("POST", f"{at}/duplicate", {"name": f"{server} copy"})["id"]
        ports = {i: app.shell(f"sed -n '/ports:/,/^[^-]*:$/p' /servers/{i}/docker-compose.yml | grep -oE '[0-9]+:[0-9]+[a-z/]*'").split()
                 for i in (server, made["copy"])}
        if not all(ports.values()):
            return f"no ports found: {ports}"
        if set(ports[server]) & set(ports[made["copy"]]):
            return f"it has the same ports as the original: {ports}"

    def restart():
        app.call("POST", f"{at}/stop")
        if app.online(server):
            return "it's still online after Stop"
        app.call("POST", f"{at}/start")
        wait_for("its start", lambda: app.online(server))

    def restore():
        if "backup" not in made:
            return "there's no backup from this run"
        app.call("POST", f"{at}/stop")
        app.call("POST", f"{at}/backups/{made['backup']}/restore")
        app.call("POST", f"{at}/start")
        wait_for("its start", lambda: app.online(server))

    def delete():
        if "copy" not in made:
            return "there's no duplicate from this run"
        app.call("DELETE", f"/api/instances/{made['copy']}")
        if made["copy"] in [i["id"] for i in app.call("GET", "/api/instances")] or made["copy"] in app.shell("ls /servers").split():
            return "it's still there"

    def leftovers():
        return app.shell(f"find /servers/{server} -maxdepth 2 '(' -name .isopod-saving-paused -o -name '*.partial' ')'").strip()

    for what, work in (("export", export), ("back up", back_up), ("duplicate", duplicate), ("delete the duplicate", delete),
                       ("stop and start", restart), ("restore the backup", restore), ("nothing left behind", leftovers)):
        step(what, work)
    return results


def check(name: str) -> int:
    app = Isopod(name)
    with ThreadPoolExecutor() as pool:
        results = [r for found in pool.map(lambda s: check_server(app, s), SERVERS) for r in found]
    for what, problem, seconds in results:
        print(f"{'FAIL' if problem else 'ok  '} {what} ({seconds:.1f} s){f': {problem}' if problem else ''}")
    unfinished = app.shell("find /servers -maxdepth 1 -name '.isopod-copy-*'").strip()
    if unfinished:
        print(f"FAIL unfinished duplicates: {unfinished}")
    return 1 if unfinished or any(problem for _, problem, _ in results) else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["up", "check", "down"])
    parser.add_argument("--name", default="main", help="which throwaway Isopod, such as the issue's number")
    parser.add_argument("--port", type=int, help="the dashboard's port; a free one from 8100 by default")
    parser.add_argument("--no-servers", action="store_true", help="only the account, without servers")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,30}", args.name):
        parser.error("--name can have lowercase letters, numbers and dashes")
    try:
        if args.action == "up":
            up(args.name, args.port, not args.no_servers)
        elif args.action == "check":
            sys.exit(check(args.name))
        else:
            down(args.name)
            print("Removed.")
    except (WalkthroughError, TimeoutError, AssertionError, OSError) as e:
        sys.exit(f"Error: {e}")
