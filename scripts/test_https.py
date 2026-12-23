#!/usr/bin/env python3
"""Check the HTTPS setup (docker/isopod-compose.https.yml) with real containers, a made-up admin and a local certificate.

    python scripts/test_https.py [--image isopod:backend-test]

Starts Isopod and Caddy as a Compose project of its own, on free ports, and removes both afterwards. Needs the
Isopod image and Docker Compose 2.24.4 or newer. Isopod runs this checkout's backend, without its inner Docker, which logging in doesn't need.
"""
import argparse
import http.client
import json
import os
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "isopod.test"
LOGIN = {"username": "tester", "password": secrets.token_urlsafe(16)}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def tls_client(root_certificate: str = None) -> ssl.SSLContext:
    context = ssl.create_default_context(cadata=root_certificate)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


class Client:
    """Talks to 127.0.0.1 under any host name, as a browser would after looking the name up."""

    def __init__(self, port: int, tls: ssl.SSLContext = None, host: str = NAME):
        self.port, self.tls = port, tls
        self.host = f"{host}:{port}"
        self.origin = f"{'https' if tls else 'http'}://{self.host}"

    def request(self, method: str, path: str, body=None, **headers) -> tuple:
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        if self.tls:
            sock = self.tls.wrap_socket(sock, server_hostname=NAME)
        connection = http.client.HTTPConnection("127.0.0.1", self.port)
        connection.sock = sock
        try:
            sent = {"Host": self.host, **({"Origin": self.origin} if method != "GET" else {}),
                    **{k.replace("_", "-"): v for k, v in headers.items()}}
            if body is not None:
                sent["Content-Type"] = "application/json"
            connection.request(method, path, json.dumps(body) if body is not None else None, sent)
            response = connection.getresponse()
            return response.status, response.headers, response.read().decode()
        finally:
            connection.close()


def cookies(headers) -> dict:
    """Name -> (value, attributes in lower case) of the cookies an answer sets."""
    found = {}
    for line in headers.get_all("Set-Cookie") or []:
        pair, *attributes = line.split(";")
        name, value = pair.split("=", 1)
        found[name] = value, {a.strip().lower() for a in attributes}
    return found


def check(what: str, ok: bool, detail="") -> None:
    print(f"{'ok  ' if ok else 'FAIL'} {what}{'' if ok else f': {detail}'}", flush=True)
    if not ok:
        raise SystemExit(1)


def run(base: str, image: str) -> None:
    subnet = 16 * secrets.randbelow(15) + 16  # not the first one, which a real install uses
    project = f"isopod-https-test-{secrets.token_hex(4)}"
    https_port, http_port, direct_port = free_port(), free_port(), free_port()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        override = Path(tmp) / "test.yml"
        # The same setup, but next to a real Isopod on this machine without touching it
        override.write_text(f"""services:
  isopod:
    image: {image}
    build: !reset null
    container_name: {project}
    restart: "no"
    entrypoint: !override [uvicorn, backend.main:app, --host, 0.0.0.0, --port, "8000"]
    volumes: !override ["{(ROOT / 'backend').as_posix()}:/app/backend:ro"]
    ports: !override ["127.0.0.1:{direct_port}:8000"]
    devices: !reset []
    cap_add: !reset []
    security_opt: !override ["no-new-privileges:true"]
    environment:
      SERVERS_DIR: /tmp/servers
      ISOPOD_DOCKER_MODE: dind
      DOCKER_HOST: tcp://127.0.0.1:1
  caddy:
    container_name: {project}-caddy
    restart: "no"
    ports: !override ["127.0.0.1:{https_port}:{https_port}", "127.0.0.1:{http_port}:80"]
networks:
  default:
    ipam: !override
      config: [{{subnet: "10.183.57.{subnet}/28"}}]
""", encoding="utf-8")
        env = {**os.environ, "ISOPOD_PUBLIC_URL": f"https://{NAME}:{https_port}", "ISOPOD_HTTPS_PORT": str(https_port),
               "ISOPOD_HTTP_PORT": str(http_port), "ISOPOD_PORT": str(direct_port), "ISOPOD_BIND": "127.0.0.1", "ISOPOD_TLS": "internal"}
        files = [arg for f in (ROOT / base, ROOT / "docker" / "isopod-compose.https.yml", override) for arg in ("-f", str(f))]

        def compose(*args: str, fail: bool = True) -> str:
            result = subprocess.run(["docker", "compose", "-p", project, *files, *args], env=env, capture_output=True, text=True, errors="replace")
            if fail and result.returncode:
                raise SystemExit(f"docker compose {args[0]} failed:\n{result.stderr}{result.stdout}")
            return result.stdout
        try:
            configured = json.loads(compose("config", "--format", "json"))
            check("Compose accepts the overlay", configured["services"]["isopod"].get("network_mode") is None, configured)
            isopod, caddy = configured["services"]["isopod"], configured["services"]["caddy"]
            check("the test is only reachable from this machine, without extra rights",
                  all(p.get("host_ip") == "127.0.0.1" for p in isopod["ports"] + caddy["ports"])
                  and not any(isopod.get(k) for k in ("cap_add", "devices", "privileged")), configured)
            compose("up", "-d", "--no-build")
            walk(compose, https_port, http_port, direct_port)
        except BaseException:
            print(compose("logs", "--tail", "40", fail=False), file=sys.stderr)
            raise
        finally:
            compose("down", "-v", "--timeout", "2")


def walk(compose, https_port: int, http_port: int, direct_port: int) -> None:
    root_certificate = ""
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and "BEGIN CERTIFICATE" not in root_certificate:
        root_certificate = compose("exec", "-T", "caddy", "cat", "/data/caddy/pki/authorities/local/root.crt", fail=False)
        time.sleep(0.5)
    site = Client(https_port, tls_client(root_certificate))
    status, answer = 0, ""
    while time.monotonic() < deadline and status != 200:
        try:
            status, _, answer = site.request("GET", "/api/health")
        except OSError as e:
            answer = str(e)
        time.sleep(0 if status == 200 else 0.5)
    check("HTTPS works with a certificate this client trusts", status == 200, answer)
    try:
        Client(https_port, tls_client()).request("GET", "/api/health")
        trusted = True
    except ssl.SSLCertVerificationError:
        trusted = False
    check("a client that doesn't trust Caddy's authority refuses it", not trusted)

    status, headers, _ = Client(http_port).request("GET", "/", Host=NAME)
    check("plain HTTP is sent on to HTTPS", status in (301, 308) and headers["Location"].startswith("https://"), (status, dict(headers)))

    code = compose("exec", "-T", "isopod", "cat", "/tmp/servers/.isopod_setup_code").strip()
    status, headers, body = site.request("POST", "/api/auth/setup", {**LOGIN, "setup_code": code})
    check("the admin can be created through the proxy", status == 200, body)
    expected = {"secure", "httponly", "samesite=strict"}
    check("its cookies are only for HTTPS", len(cookies(headers)) == 2 and all(expected <= a for _, a in cookies(headers).values()), headers)

    def session(headers) -> str:
        return f"isopod_session={cookies(headers)['isopod_session'][0]}"
    mine = session(headers)
    check("the session works", site.request("GET", "/api/instances", Cookie=mine)[0] == 200)
    for origin in ("https://evil.test", f"http://{NAME}:{https_port}", f"https://{NAME}.evil.test:{https_port}", "null"):
        status, _, body = site.request("POST", "/api/auth/logout", Cookie=mine, Origin=origin, X_Forwarded_Host="evil.test")
        check(f"a page from {origin} can't use it", status == 403, (status, body))
    check("logging out ends it", site.request("POST", "/api/auth/logout", Cookie=mine)[0] == 200
          and site.request("GET", "/api/instances", Cookie=mine)[0] == 401)
    status, headers, body = site.request("POST", "/api/auth/login", LOGIN)
    check("logging in again works", status == 200 and expected <= cookies(headers)["isopod_session"][1], (status, body))

    # Without the proxy, whoever sends the headers. Host and Origin are the address used, like in a browser.
    direct = Client(direct_port, host="192.0.2.5")
    status, headers, body = direct.request("POST", "/api/auth/login", LOGIN, X_Forwarded_Proto="https", X_Forwarded_Host=site.host,
                                           Forwarded=f"proto=https;host={site.host}", X_Forwarded_For="127.0.0.1")
    check("forwarded headers aren't believed", status == 200 and "secure" not in cookies(headers)["isopod_session"][1], (status, body))
    status, _, body = direct.request("POST", "/api/auth/login", LOGIN, Origin="https://evil.test", X_Forwarded_Host="evil.test")
    check("not for the origin check either", status == 403, (status, body))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--image", default="isopod:backend-test")
    parser.add_argument("--base", action="append", choices=["compose.yml", "isopod-compose.yml"], help="only with this Compose file")
    args = parser.parse_args()
    for base in args.base or ["isopod-compose.yml", "compose.yml"]:
        print(f"== {base}")
        run(base, args.image)


if __name__ == "__main__":
    main()
