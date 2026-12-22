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
import secrets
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
LOGIN_FILE = "/root/walkthrough.json"
SERVERS = {"java": ("paper", 25565), "bedrock": ("bedrock", 19132)}
# The permissions Docker-in-Docker needs, as in isopod-compose.yml
RUN_ARGS = ["--cap-add", "SYS_ADMIN", "--cap-add", "NET_ADMIN", "--cap-add", "SYS_PTRACE",
            "--security-opt", "seccomp:unconfined", "--security-opt", "apparmor:unconfined",
            "--device", "/dev/fuse", "--cgroupns", "private"]


def docker(*args: str, check: bool = True, **options) -> subprocess.CompletedProcess:
    result = subprocess.run(["docker", *args], capture_output=True, **{"text": True, "encoding": "utf-8", "errors": "replace", **options})
    if check and result.returncode:
        raise SystemExit(f"docker {args[0]} failed: {result.stderr}")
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
        login = json.loads(docker("exec", self.container, "cat", LOGIN_FILE).stdout)
        self.url = login.pop("url")
        self._opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.call("POST", "/api/auth/login", login)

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
        """Run a command in the throwaway container, where the servers' containers are too."""
        return docker("exec", self.container, "sh", "-c", command, check=False).stdout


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
    raise SystemExit("No free port for the dashboard.")


def _volumes(container: str) -> list:
    return [f"{container}-servers", f"{container}-docker"]


def down(name: str, keep_image: bool = False) -> None:
    container = f"isopod-walk-{name}"
    found = docker("inspect", "-f", f'{{{{index .Config.Labels "{LABEL}"}}}}', container, check=False)
    if found.returncode == 0:
        if found.stdout.strip() != "1":
            raise SystemExit(f"{container} wasn't made by this script, so it stays.")
        docker("rm", "-f", container)
    docker("volume", "rm", "-f", *_volumes(container))
    if not keep_image:
        docker("image", "rm", f"isopod:walk-{name}", check=False)


def _seed_images(container: str) -> None:
    """Give it this computer's copies of the Minecraft images, so that it doesn't download them each time."""
    text = (ROOT / "backend" / "server_hardening.py").read_text(encoding="utf-8")
    for kind, image in (("JAVA", "itzg/minecraft-server"), ("BEDROCK", "itzg/minecraft-bedrock-server")):
        tag = f"{image}:{re.search(rf'{kind}_IMAGE_VERSION = .([^\"]+).', text).group(1)}"
        if docker("image", "inspect", tag, check=False).returncode:
            docker("pull", "-q", tag)
        with subprocess.Popen(["docker", "save", tag], stdout=subprocess.PIPE) as save:
            docker("exec", "-i", container, "docker", "load", "-q", stdin=save.stdout)


def up(name: str, port: int | None, with_servers: bool) -> None:
    started = time.monotonic()
    container, image = f"isopod-walk-{name}", f"isopod:walk-{name}"
    print("Building the image...", flush=True)
    docker("build", "-q", "-t", image, str(ROOT))
    down(name, keep_image=True)
    port = port or _free_port()
    servers, images = _volumes(container)
    docker("run", "-d", "--name", container, "--label", f"{LABEL}=1", *RUN_ARGS,
           "-p", f"127.0.0.1:{port}:8000", "-v", f"{servers}:/servers", "-v", f"{images}:/var/lib/docker",
           "-e", "SERVERS_DIR=/servers", image)
    url = f"http://localhost:{port}"
    login = {"username": "tester", "password": secrets.token_urlsafe(12)}
    opener = urllib.request.build_opener()

    def answers() -> bool:
        try:
            return _request(opener, url, "GET", "/api/health")[0] == 200
        except OSError:
            return False
    wait_for("Isopod's start", answers, 60)
    code = docker("exec", container, "cat", "/servers/.isopod_setup_code").stdout.strip()
    status, answer = _request(opener, url, "POST", "/api/auth/setup", {**login, "setup_code": code})
    if status >= 400:
        raise SystemExit(f"Couldn't make the account: {answer}")
    docker("exec", "-i", container, "sh", "-c", f"umask 077; cat > {LOGIN_FILE}", input=json.dumps({"url": url, **login}))
    print(f"{url}   user {login['username']}   password {login['password']}   container {container}", flush=True)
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
    copy = f"{server}-copy"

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
        app.call("POST", f"{at}/backups")
        if not app.call("GET", f"{at}/backups")["backups"]:
            return "it isn't listed"

    def duplicate():
        made = app.call("POST", f"{at}/duplicate", {"name": copy})["id"]
        ports = app.shell(f"grep -h -A3 'ports:' /servers/{server}/docker-compose.yml /servers/{made}/docker-compose.yml | grep -- '- '").split()
        published = [p for p in ports if p != "-"]
        if len(set(published)) != len(published):
            return f"it has the same ports as the original: {published}"

    def restart():
        app.call("POST", f"{at}/stop")
        if app.online(server):
            return "it's still online after Stop"
        app.call("POST", f"{at}/start")
        wait_for("its start", lambda: app.online(server))

    def restore():
        app.call("POST", f"{at}/stop")
        name = app.call("GET", f"{at}/backups")["backups"][0]["name"]
        app.call("POST", f"{at}/backups/{name}/restore")
        app.call("POST", f"{at}/start")
        wait_for("its start", lambda: app.online(server))

    def delete():
        app.call("DELETE", f"/api/instances/{copy}")
        if copy in [i["id"] for i in app.call("GET", "/api/instances")] or app.shell(f"ls -d /servers/{copy}").strip():
            return "it's still there"

    def leftovers():
        return app.shell(f"ls -d /servers/{server}/.isopod-saving-paused /servers/.isopod-copy-* 2>/dev/null; "
                         f"ls /servers/{server}/backups/*.partial 2>/dev/null").strip() or None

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
    return 1 if any(problem for _, problem, _ in results) else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["up", "check", "down"])
    parser.add_argument("--name", default="main", help="which throwaway Isopod, such as the issue's number")
    parser.add_argument("--port", type=int, help="the dashboard's port; a free one from 8100 by default")
    parser.add_argument("--no-servers", action="store_true", help="only the account, without servers")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,30}", args.name):
        parser.error("--name can have lowercase letters, numbers and dashes")
    if args.action == "up":
        up(args.name, args.port, not args.no_servers)
    elif args.action == "check":
        sys.exit(check(args.name))
    else:
        down(args.name)
        print("Removed.")
