"""What someone needs to find out why a server or Isopod stopped, without a terminal (#212).

Isopod can't read its own container's log from inside, so it keeps a copy of what it prints. It also
records when it was running: a server that stopped in between, stopped with Isopod.
"""
import io
import ipaddress
import json
import logging
import logging.handlers
import os
import platform
import re
import socket
import sys
import tempfile
import threading
import time
import zipfile
from typing import Dict, Iterable, List, Optional

from . import safe_files, state_files

RUNS_FILE = ".isopod_runs.json"
KEPT_GAPS = 20
# How exact the last sign of life is: it's written once a minute, and a server's stop is noted on its own clock
GAP_SLACK = 5

OWN_LOG = "isopod.log"
OWN_LOG_BYTES = 1024 * 1024
# dockerd writes these only when it runs in this container (docker/entrypoint.sh)
DOCKERD_LOG = "/var/log/dockerd.log"
DOCKERD_PID = "/var/run/docker.pid"
TAIL_BYTES = 1024 * 1024
TAIL_LINES = 3000


def runs_own_docker() -> bool:
    """Whether servers run on the Docker inside this container, and so stop with it."""
    return os.path.exists(DOCKERD_PID)


class Runs:
    """When Isopod ran, in a file next to the servers."""

    def __init__(self, path: str):
        self.path = path
        self.started = time.time()
        self.restarts = 0
        self.gaps: List[List[float]] = []
        self._stopping = False

    def start(self) -> None:
        container = socket.gethostname()
        before = state_files.read(self.path) or {}
        gaps = [g for g in before.get("gaps") or [] if isinstance(g, list) and len(g) == 2 and all(type(t) in (int, float) for t in g)]
        alive = before.get("alive")
        self.started = time.time()
        if type(alive) in (int, float) and alive < self.started:
            gaps.append([alive, self.started])
        self.gaps = gaps[-KEPT_GAPS:]
        # Updating or recreating the container starts the count again, like Docker's own
        self.restarts = int(before.get("restarts") or 0) + 1 if before.get("container") == container else 0
        self._save({"container": container, "restarts": self.restarts, "gaps": self.gaps, "alive": self.started})

    def alive(self) -> None:
        if not self._stopping:
            self._save({"alive": time.time()})

    def stopping(self) -> None:
        """Isopod is about to stop. Its servers stop from here on, which can take a minute."""
        self.alive()
        self._stopping = True

    def _save(self, values: dict) -> None:
        try:
            state_files.update(self.path, lambda current: {**(current or {}), **values})
        except OSError as e:
            print(f"Couldn't save when Isopod ran: {e}")

    def was_down(self, at: float) -> bool:
        """Whether Isopod was going down, off, or starting at that time."""
        return any(alive - GAP_SLACK <= at <= started for alive, started in self.gaps)


# --- Isopod's own log -----------------------------------------------------------------

class _Copy(io.TextIOBase):
    """A stream that also logs each line that's written to it."""

    def __init__(self, stream, log: logging.Logger):
        self._stream, self._log = stream, log
        self._rest = threading.local()

    def write(self, text: str) -> int:
        written = self._stream.write(text)
        *lines, self._rest.text = (getattr(self._rest, "text", "") + text).split("\n")
        for line in lines:
            if line.strip():
                self._log.info("%s", line)
        return written

    def flush(self) -> None:
        self._stream.flush()

    def isatty(self) -> bool:
        return self._stream.isatty()

    def fileno(self) -> int:
        return self._stream.fileno()

    @property
    def encoding(self):
        return self._stream.encoding


def _own_log_path() -> str:
    folder = "/var/log" if os.access("/var/log", os.W_OK) else tempfile.gettempdir()
    return os.path.join(folder, OWN_LOG)


def keep_own_log(path: Optional[str] = None) -> None:
    """From now on, also write what Isopod prints to a file that stays small."""
    path = path or _own_log_path()
    try:
        handler = logging.handlers.RotatingFileHandler(path, maxBytes=OWN_LOG_BYTES, backupCount=1, encoding="utf-8", errors="replace")
    except OSError as e:
        print(f"Couldn't keep a copy of Isopod's log: {e}")
        return
    formatter = logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%d %H:%M:%S UTC")
    formatter.converter = time.gmtime
    handler.setFormatter(formatter)
    # A full disk mustn't turn every print into an error message
    handler.handleError = lambda record: None
    log = logging.getLogger("isopod.output")
    log.setLevel(logging.INFO)
    log.propagate = False
    for old in log.handlers[:]:
        log.removeHandler(old)
        old.close()
    log.addHandler(handler)
    if not isinstance(sys.stdout, _Copy):
        sys.stdout = _Copy(sys.stdout, log)
        sys.stderr = _Copy(sys.stderr, log)
        # Uvicorn holds on to the stream from before
        logging.getLogger("uvicorn.error").addHandler(handler)


def own_log(path: Optional[str] = None) -> str:
    path = path or _own_log_path()
    return (_tail(path + ".1") + _tail(path))[-2 * OWN_LOG_BYTES:]


def _tail(path: str, limit: int = TAIL_BYTES) -> str:
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - limit))
            return f.read(limit).decode("utf-8", errors="replace")
    except OSError:
        return ""


def server_log(instance_path: str) -> str:
    """The end of the log file a server keeps itself, for one that has no container any more."""
    data = os.path.join(instance_path, "data")
    try:
        with safe_files.open_inside(data, os.path.join(data, "logs", "latest.log")) as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - TAIL_BYTES))
            return f.read(TAIL_BYTES).decode("utf-8", errors="replace")
    except (OSError, safe_files.UnsafePathError):
        return ""


# --- Why a server isn't running -------------------------------------------------------

EXIT_CODES = {
    1: "Usually that's an error while starting. Its log or crash report says more.",
    137: "It was killed from outside, often because the computer ran out of memory.",
    139: "Java or a native library crashed.",
    143: "Something outside Isopod told it to stop.",
}


def explain(state: Optional[dict], crash: Optional[dict], ran_before: bool, manual_stop_at: float = 0, finished: float = 0) -> str:
    """Why a server is in the state it's in, in a sentence or two. `state` is what Docker says about its
    container, None if it has none, and `crash` what the dashboard says about its last crash."""
    kind = (crash or {}).get("state")
    code = (crash or {}).get("exit_code")
    cause = "ran out of memory" if (crash or {}).get("oom_killed") else \
        f"failed to start, with exit code {code}" if (crash or {}).get("failed_start") else f"stopped unexpectedly with exit code {code if code is not None else '?'}"
    if kind == "halted":
        often = "times in a row" if crash.get("failed_starts") else "times within 2 minutes"
        return f"It {cause}. That happened {crash.get('count') or 'several'} {often}, so Isopod stopped restarting it."
    if kind == "restarting":
        return f"It {cause}, and is being started again."
    if kind == "recovered":
        return f"Running. Before that it {cause}, and was started again."
    if kind == "isopod":
        return "It stopped because Isopod restarted, and its Restart automatically setting didn't start it again."
    if kind == "crashed":
        return f"It {cause}." + ("" if crash.get("oom_killed") else f" {EXIT_CODES[code]}" if code in EXIT_CODES else "")
    if state is None:
        return "It's stopped, and its container was removed. That's what stopping it from Isopod does." if ran_before \
            else "It has never been started."
    status = state.get("Status")
    if status in ("running", "paused"):
        return "Running."
    if status == "created":
        return "Its container was made, but never ran."
    if status == "removing":
        return "Docker is removing its container."
    if status == "dead":
        return "Docker couldn't remove its container completely. Restarting Docker or the computer usually helps."
    if status == "restarting":
        return "It stopped, and is being started again."
    if finished and finished <= manual_stop_at:
        return "It was killed from Isopod."
    return "It shut down normally, for example with the stop command."


# --- The download ---------------------------------------------------------------------

HIDDEN = "<hidden>"
SECRET_NAME = r"(?:password|passwd|passphrase|secret|token|api[-_. ]?key|credential|webhook|private[-_. ]?key)"
SECRET_NAME_RE = re.compile(SECRET_NAME, re.I)
# Colours, which could also split what the rules look for
ANSI = re.compile(r"\x1b\[[0-9;]{0,40}[A-Za-z]")
# Quotes, also in JSON that's in a string itself
_QUOTE = r"""(?:\\{0,7}["'])"""
# A quoted value ends at the same quote, with as many backslashes. Without one, the rest of the line goes.
_VALUE = r"""(?:(?P<open>\\{0,7}["'])(?:[^\n]{0,4000}?(?<!\\)(?P=open)|[^\n]*)|[^\s,;&}\]]+)"""
# Servers write these logs, so nothing here may take long on a line made for that: each repeat has a limit.
_RULES = [
    # Cookies are logins, whatever they're called
    (re.compile(rf"(?i)(cookie{_QUOTE}?\s{{0,3}}[:=]\s{{0,3}})[^\r\n]+"), rf"\1{HIDDEN}"),
    (re.compile(rf"(?i)(isopod_(?:session|device){_QUOTE}?\s{{0,3}}[:=]\s{{0,3}})[^\s;,]+"), rf"\1{HIDDEN}"),
    # {"name": "RCON_PASSWORD", "value": "..."}, maybe on two lines that each start with Docker's time
    (re.compile(rf"(?i)({SECRET_NAME}[\w.-]{{0,40}}{_QUOTE}\s{{0,3}},[\s\dTZ:.-]{{0,80}}{_QUOTE}value{_QUOTE}\s{{0,3}}:\s{{0,3}}){_VALUE}"), rf"\1{HIDDEN}"),
    # name=value, name: value, "name": "value"
    (re.compile(rf"(?i)({SECRET_NAME}[\w.-]{{0,40}}{_QUOTE}?\s{{0,3}}[:=]\s{{0,3}}){_VALUE}"), rf"\1{HIDDEN}"),
    (re.compile(r"(?i)(setup code: )\S+"), rf"\1{HIDDEN}"),
    # Paper logs the commands of plugins that ask players for a password
    (re.compile(r"(?i)((?<![\w/.])/(?:[\w-]{1,40}:)?(?:login|log|l|register|reg|unregister|unreg|changepassword|changepass|changepw|cp|authme|nlogin|2fa|totp) )[^\r\n]+"), rf"\1{HIDDEN}"),
    (re.compile(r"(?i)\b(bearer|basic) [\w.+/=~-]{8,}"), rf"\1 {HIDDEN}"),
    (re.compile(r"(?i)(discord(?:app)?\.com/api/(?:v\d{1,3}/)?webhooks/)\S+"), rf"\1{HIDDEN}"),
    # Logins in addresses
    (re.compile(r"(://)[^\s/@:]{1,200}:[^\s/@]{1,200}@"), rf"\1{HIDDEN}@"),
]
# Bedrock's versions, such as 1.21.50.10, look the same. They only stay where something says it's a version.
_IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?!\.?\d)")
_BEFORE_VERSION = re.compile(r"(?:version[\"'\\:= \t]{0,8}|\bv|server-)\Z", re.I)
# Java's own versions can have four numbers too: Server VM 25.0.5.1+2-LTS
_BEFORE_JAVA = re.compile(r"(?:\bVM |\bbuild |\bTemurin-|\bjdk-)\Z")
_IPV6 = re.compile(r"(?<!\w)[0-9a-f:]{3,60}+(?!\w)", re.I)


def _hide_ipv4(match: re.Match) -> str:
    text, start, end = match.string, match.start(), match.end()
    if _BEFORE_JAVA.search(text[max(0, start - 16):start]) and re.match(r"\+\d{1,3}(?![\d.])", text[end:end + 6]):
        return match.group(0)
    if not re.match(r":\d", text[end:end + 2]) and _BEFORE_VERSION.search(text[max(0, start - 16):start]):
        return match.group(0)
    return "<public address>" if _is_public(match.group(0)) else match.group(0)


def _hide_ipv6(match: re.Match) -> str:
    text = match.group(0)
    if text.count(":") < 2:
        return text
    # Java also writes the port behind it without brackets
    address, _, port = text.rpartition(":")
    if _is_public(text):
        return "<public address>"
    return f"<public address>:{port}" if _is_public(address) else text


# All public ones so far. Code can have something like abc::add in it.
_PUBLIC_IPV6 = ipaddress.ip_network("2000::/3")


def _is_public(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
        return ip.is_global and (ip.version == 4 or ip in _PUBLIC_IPV6)
    except ValueError:
        return False


def redact(text: str, secrets: Iterable[str] = ()) -> str:
    """Take out passwords, keys and login data, and the public addresses of players and this network."""
    text = ANSI.sub("", text)
    for secret in sorted({s for s in secrets if s and len(s.encode("utf-8", "replace")) >= 4}, key=len, reverse=True):
        text = text.replace(secret, HIDDEN)
    for rule, replacement in _RULES:
        text = rule.sub(replacement, text)
    return _IPV6.sub(_hide_ipv6, _IPV4.sub(_hide_ipv4, text))


def secret_values(env: Dict[str, object]) -> List[str]:
    """The values in an environment whose name says they're secret."""
    return [str(value) for name, value in env.items()
            if SECRET_NAME_RE.search(str(name)) and str(value or "").lower() not in ("", "true", "false")]


_ESCAPED = re.compile(r"\\(?:u([0-9a-fA-F]{4})|(.))")


def secrets_in_properties(text: str) -> List[str]:
    """Only Minecraft's own settings: a server could fill the file with thousands of others."""
    lines = (line.split("=", 1) for line in text.splitlines() if "=" in line)
    found = {name.strip(): value.strip() for name, value in lines}
    values = [found[name] for name in ("rcon.password", "management-server-secret", "management-server-tls-keystore-password")
              if found.get(name)]
    # Java writes some characters with a backslash
    plain = [_ESCAPED.sub(lambda m: chr(int(m[1], 16)) if m[1] else m[2], value) for value in values]
    # and an emoji as two halves
    return values + [value.encode("utf-16", "surrogatepass").decode("utf-16", "replace") for value in plain]


def host_facts(info: dict) -> dict:
    """The computer, as Docker describes it. On Docker Desktop that's its virtual machine."""
    return {
        "os": info.get("OperatingSystem") or platform.system(),
        "kernel": info.get("KernelVersion") or platform.release(),
        "architecture": info.get("Architecture") or platform.machine(),
        "cpus": info.get("NCPU") or os.cpu_count(),
        "memory": info.get("MemTotal"),
    }


def docker_facts(client) -> dict:
    """What Docker says about itself, and whether it answers at all."""
    if client is None:
        return {"running": False, "error": "Isopod can't connect to Docker.", "info": {}}
    try:
        info = client.info()
    except Exception as e:
        return {"running": False, "error": f"Docker doesn't answer: {type(e).__name__}", "info": {}}
    return {
        "running": True, "error": None, "info": info,
        "version": info.get("ServerVersion"),
        "storage_driver": info.get("Driver"),
        "cgroup_version": str(info.get("CgroupVersion") or ""),
        "warnings": info.get("Warnings") or [],
    }


README = """Isopod diagnostics

diagnostics.json          Isopod, Docker, this computer, and why each server is or isn't running
isopod.log                What Isopod printed
dockerd.log               The Docker inside Isopod's container, if it uses that one
servers/<name>/           The end of each server's output, and its newest crash report

Passwords, API keys, login data and public IP addresses have been taken out. Server names, player
names and chat messages have not. Look through the files before you post them somewhere public.
"""


def _redact_values(value, secrets: List[str]):
    """Like redact, for each text in a report, which has to stay valid JSON."""
    if isinstance(value, dict):
        return {key: item if isinstance(item, str) and "version" in key and _IPV4.fullmatch(item) else _redact_values(item, secrets)
                for key, item in value.items()}
    if isinstance(value, list):
        return [_redact_values(item, secrets) for item in value]
    return redact(value, secrets) if isinstance(value, str) else value


def write_bundle(out, report: dict, servers: Iterable[tuple], secrets: Iterable[str]) -> None:
    """Zip it all up. `servers` has each server's id, output and crash report, read one at a time."""
    secrets = list(secrets)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zipf:
        def add(name: str, text: str) -> None:
            if text:
                zipf.writestr(name, redact(text, secrets))
        zipf.writestr("README.txt", README)
        zipf.writestr("diagnostics.json", json.dumps(_redact_values(report, secrets), indent=2, ensure_ascii=False))
        add("isopod.log", own_log())
        add("dockerd.log", _tail(DOCKERD_LOG + ".1") + _tail(DOCKERD_LOG))
        for server_id, output, crash_report in servers:
            add(f"servers/{server_id}/output.log", output)
            add(f"servers/{server_id}/crash-report.txt", crash_report)
