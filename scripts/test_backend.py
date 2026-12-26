#!/usr/bin/env python3
"""Run the whole backend test suite, with several test files at once.

    python scripts/test_backend.py --docker     in the production image, as CI does
    python scripts/test_backend.py              with this Python and its installed packages
    python scripts/test_backend.py test_exports test_auth     only these files

--docker uses this checkout's code without building it into the image. Add --build after changing the
Dockerfile, docker/entrypoint.sh or backend/requirements.txt.
"""
import argparse
import os
import re
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "backend" / "tests"
IMAGE = "isopod:backend-test"
# Slowest first, so that none of them is left running alone at the end
SLOW = ["test_auth", "test_server_operations", "test_state_files"]


def run_file(name: str) -> tuple:
    started = time.monotonic()
    result = subprocess.run([sys.executable, "-m", "unittest", f"backend.tests.{name}"],
                            cwd=ROOT, capture_output=True, text=True, errors="replace")
    ran = re.search(r"^Ran (\d+) tests?", result.stderr, re.M)
    count = int(ran.group(1)) if ran else 0
    skipped = re.search(r"skipped=(\d+)", result.stderr)
    # A file whose tests can't be found must not count as passed
    ok = result.returncode == 0 and count > 0
    print(f"{'ok  ' if ok else 'FAIL'} {name} ({count} tests{f', {skipped.group(1)} skipped' if skipped else ''}, {time.monotonic() - started:.1f} s)", flush=True)
    return name, ok, count, result.stdout + result.stderr


def run(names: list, jobs: int) -> int:
    started = time.monotonic()
    found = sorted(p.stem for p in TESTS.glob("test_*.py"))
    if unknown := set(names) - set(found):
        sys.exit(f"No such test file: {', '.join(sorted(unknown))}")
    order = sorted(names or found, key=lambda n: SLOW.index(n) if n in SLOW else len(SLOW))
    with ThreadPoolExecutor(jobs) as pool:
        results = list(pool.map(run_file, order))
    failed = [r for r in results if not r[1]]
    for name, _, _, output in failed:
        print(f"\n===== {name} =====\n{output}")
    total = sum(r[2] for r in results)
    if not names:
        # What `python -m unittest discover backend/tests` would run
        sys.path.insert(0, str(ROOT))
        expected = unittest.TestLoader().discover(str(TESTS), top_level_dir=str(ROOT)).countTestCases()
        if total != expected and not failed:
            sys.exit(f"Ran {total} tests, but there are {expected}.")
    print(f"\n{total} tests in {len(results)} files, {len(failed)} files failed, {time.monotonic() - started:.0f} s")
    return 1 if failed else 0


def run_in_docker(names: list, jobs: int, build: bool) -> int:
    if build or subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True).returncode:
        subprocess.run(["docker", "build", "-t", IMAGE, str(ROOT)], check=True)
    mounts = [arg for folder in ("backend", "frontend/src", "scripts") for arg in ("-v", f"{ROOT / folder}:/app/{folder}:ro")]
    return subprocess.run(["docker", "run", "--rm", *mounts, "-e", "PYTHONDONTWRITEBYTECODE=1", "--entrypoint", "python", IMAGE,
                           "scripts/test_backend.py", "--jobs", str(jobs), *names]).returncode


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="*", help="test files without .py; all of them if left out")
    parser.add_argument("--docker", action="store_true")
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 2))
    args = parser.parse_args()
    sys.exit(run_in_docker(args.files, args.jobs, args.build) if args.docker else run(args.files, args.jobs))
