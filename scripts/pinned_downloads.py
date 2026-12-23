#!/usr/bin/env python3
"""Check the programs the Dockerfiles download, for every architecture, against the SHA-256 digests written there.

    python scripts/pinned_downloads.py                              # download each and compare
    python scripts/pinned_downloads.py --update DOCKER_CLI 29.10.2  # write a new version and its digests

A build only checks its own architecture, so a wrong digest for the other one would go unnoticed.
"""
import argparse
import hashlib
import http.client
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ARCHITECTURES = {"x86_64": 0x3E, "aarch64": 0xB7}  # and the machine type in a Linux program's header
# name: (Dockerfile, address, whether the publisher has a .sha256 file next to it)
DOWNLOADS = {
    "DOCKER_CLI": ("Dockerfile", "https://download.docker.com/linux/static/stable/{arch}/docker-{version}.tgz", False),
    "COMPOSE": ("docker/Dockerfile.dev", "https://github.com/docker/compose/releases/download/v{version}/docker-compose-linux-{arch}", True),
}


def fetch(url: str) -> bytes:
    for wait in (2, 6, None):
        try:
            with urllib.request.urlopen(url, timeout=60) as response:
                return response.read()
        except (OSError, http.client.HTTPException) as e:
            # Trying again doesn't help when the file isn't there
            if wait is None or (isinstance(e, urllib.error.HTTPError) and e.code < 500 and e.code not in (408, 429)):
                sys.exit(f"{url} couldn't be downloaded: {e}")
            time.sleep(wait)


def is_program_for(data: bytes, arch: str) -> bool:
    if data[:2] == b"\x1f\x8b":
        import io
        import tarfile
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            data = tar.extractfile("docker/docker").read(20)
    return data[:4] == b"\x7fELF" and int.from_bytes(data[18:20], "little") == ARCHITECTURES[arch]


def digest_of(name: str, version: str, arch: str) -> str:
    _, address, published = DOWNLOADS[name]
    url = address.format(version=version, arch=arch)
    data = fetch(url)
    digest = hashlib.sha256(data).hexdigest()
    if not is_program_for(data, arch):
        sys.exit(f"{url} isn't a Linux program for {arch}")
    if published and fetch(url + ".sha256").split()[0].decode() != digest:
        sys.exit(f"{url} doesn't match the digest its publisher lists")
    return digest


def pin(text: str, arg: str, value: str = None) -> str:
    """The value of a Dockerfile's ARG, or the text with a new one."""
    pattern = re.compile(rf"^ARG {arg}=(\S+)$", re.M)
    if len(pattern.findall(text)) != 1:
        sys.exit(f"Expected one ARG {arg}")
    return pattern.search(text).group(1) if value is None else pattern.sub(f"ARG {arg}={value}", text)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--update", nargs=2, metavar=("NAME", "VERSION"), help=" or ".join(DOWNLOADS))
    args = parser.parse_args()
    if args.update:
        name, version = args.update
        if name not in DOWNLOADS or not re.fullmatch(r"\d+(\.\d+)+", version):
            parser.error("Expected a name from the list and a version such as 29.10.2")
        path = ROOT / DOWNLOADS[name][0]
        text = pin(path.read_text(encoding="utf-8"), f"{name}_VERSION", version)
        for arch in ARCHITECTURES:
            text = pin(text, f"{name}_SHA256_{arch.upper()}", digest_of(name, version, arch))
        path.write_text(text, encoding="utf-8", newline="\n")
        print(f"Updated {path.relative_to(ROOT)}")
        return
    wrong = 0
    for name, (dockerfile, _, _) in DOWNLOADS.items():
        text = (ROOT / dockerfile).read_text(encoding="utf-8")
        version = pin(text, f"{name}_VERSION")
        for arch in ARCHITECTURES:
            expected, actual = pin(text, f"{name}_SHA256_{arch.upper()}"), digest_of(name, version, arch)
            wrong += expected != actual
            print(f"{'ok  ' if expected == actual else 'FAIL'} {name} {version} {arch} {actual}")
    sys.exit(1 if wrong else 0)


if __name__ == "__main__":
    main()
