#!/usr/bin/env python3
"""Write or check backend/requirements.txt, the exact versions and hashes of every Python package Isopod installs.

    python scripts/lock_python.py                     # after editing backend/requirements.in
    python scripts/lock_python.py --upgrade           # newest versions of the packages those need, too
    python scripts/lock_python.py --check             # fails if requirements.txt doesn't belong to requirements.in

Needs uv (https://docs.astral.sh/uv/).
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCK = ROOT / "backend" / "requirements.txt"
# --universal keeps packages only Windows or macOS need, for running the backend outside Docker.
# Dependabot reads these options from the header of the file.
COMMAND = ["uv", "pip", "compile", "--universal", "--python-version", "3.11", "--generate-hashes", "requirements.in", "-o", "requirements.txt"]


def main() -> None:
    options = sys.argv[1:]
    if options not in ([], ["--upgrade"], ["--check"]):
        sys.exit(__doc__)
    before = LOCK.read_bytes() if LOCK.exists() else b""
    # Keeps the versions already in the file unless requirements.in or --upgrade asks for others
    subprocess.run([*COMMAND, "--quiet", "--custom-compile-command", " ".join(COMMAND), *(["--upgrade"] if options == ["--upgrade"] else [])],
                   cwd=LOCK.parent, check=True)
    after = LOCK.read_bytes()
    if options == ["--check"]:
        LOCK.write_bytes(before)
        if before.splitlines() != after.splitlines():
            sys.exit("backend/requirements.txt doesn't match backend/requirements.in. Run: python scripts/lock_python.py")
        print("backend/requirements.txt is up to date")


if __name__ == "__main__":
    main()
