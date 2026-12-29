#!/usr/bin/env python3
"""Every test, in groups that run side by side (`make test-groups`), or one of them (CI).

    scripts/test_groups.py [--groups N] [--only K,L] [--record] [-- PYTEST ARGS]

Each test file is in exactly one group, but for the few in `PARTS`, whose tests are dealt out to
that many (tests/conftest.py reads `RECCE_TEST_PART`). The groups are made equally long from
`tests/times.json`, the seconds each file took; a file not in it counts as an average one.
`--record` writes the times of this run there. A group is a pytest of its own with its own folder
for temporary files.

On Linux those folders are in memory (`/dev/shm`): the engine confirms every write to the disk, and
on a busy btrfs disk the suite spent nearly all its time waiting for that (2026-12-29). They are
removed at the end.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TIMES = ROOT / "tests" / "times.json"
WORK = ROOT / ".pytest-tmp" / "groups"
# Files longer than a group should be, whose tests do not count on each other.
PARTS = {"tests/service/test_storage_recovery.py": 3}
SHARED_MEMORY = Path("/dev/shm")  # noqa: S108
# Free there, or the disk is used: the suite held 3.3 GB at most (2026-12-29).
ROOM = 5 << 30
FILES = 500_000


def test_files(root: Path = ROOT) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in (root / "tests").rglob("test_*.py"))


def pieces(files: list[str], times: dict[str, float]) -> tuple[list[str], dict[str, float]]:
    """The files with those of `PARTS` as `file@1/3`, each part a third as long."""
    out, long = [], dict(times)
    for name in files:
        count = PARTS.get(name, 1)
        parts = [f"{name}@{i}/{count}" for i in range(1, count + 1)] if count > 1 else [name]
        out += parts
        if count > 1 and name in times:
            long |= dict.fromkeys(parts, times[name] / count)
    return out, long


def split(files: list[str], times: dict[str, float], count: int) -> list[list[str]]:
    """The longest file first, each to the group that is shortest so far."""
    known = [times[f] for f in files if f in times]
    usual = sum(known) / len(known) if known else 1.0
    groups: list[list[str]] = [[] for _ in range(count)]
    length = [0.0] * count
    for name in sorted(files, key=lambda f: (-times.get(f, usual), f)):
        shortest = length.index(min(length))
        groups[shortest].append(name)
        length[shortest] += times.get(name, usual)
    return [sorted(g) for g in groups]


@contextlib.contextmanager
def _temporary() -> Iterator[Path]:
    try:
        free = os.statvfs(SHARED_MEMORY)
        roomy = free.f_bavail * free.f_frsize >= ROOM and free.f_favail >= FILES
        roomy = roomy and os.access(SHARED_MEMORY, os.W_OK)
    except OSError:
        roomy = False
    base = SHARED_MEMORY if roomy else WORK
    print(f"the tests' files are in {base}", flush=True)
    with tempfile.TemporaryDirectory(
        prefix="recce-tests-", dir=base, ignore_cleanup_errors=True
    ) as at:
        yield Path(at)


def _start(k: int, files: list[str], extra: list[str], at: Path, threads: int) -> subprocess.Popen:
    log = (WORK / f"{k}.log").open("wb")
    env = os.environ | {v: str(threads) for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS")}
    env["RECCE_TEST_PART"] = " ".join(f for f in files if "@" in f)
    cmd = [sys.executable, "-m", "pytest", f"--basetemp={at / str(k)}"]
    cmd += [f"--junitxml={WORK / f'{k}.xml'}", *extra]
    cmd += dict.fromkeys(f.partition("@")[0] for f in files)
    return subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)  # noqa: S603


def _report(k: int) -> tuple[Counter, Counter]:
    """The seconds of each file of a group, and how many tests passed, failed and were skipped."""
    seconds, ended = Counter(), Counter()
    for case in ET.parse(WORK / f"{k}.xml").iter("testcase"):  # noqa: S314
        kinds = {child.tag for child in case}
        if kinds & {"failure", "error"}:
            ended["failed"] += 1
        else:
            ended["skipped" if "skipped" in kinds else "passed"] += 1
        name = case.get("classname", "").replace(".", "/")
        while name and not (ROOT / f"{name}.py").is_file():  # a test class ends the module's name
            name = name.rpartition("/")[0]
        seconds[f"{name}.py"] += float(case.get("time", 0))
    return seconds, ended


def run(
    chosen: dict[int, list[str]], extra: list[str], at: Path
) -> tuple[Counter, Counter, list[int]]:
    """Every chosen group at once: the seconds of each file, how the tests ended, and the groups
    that did not pass. A group that fails is printed whole."""
    for old in WORK.glob("*.xml"):
        old.unlink()
    threads = max(1, (os.cpu_count() or 2) // len(chosen))
    began = time.monotonic()
    running = {k: _start(k, files, extra, at, threads) for k, files in chosen.items()}
    seconds, ended, bad = Counter(), Counter(), []
    try:
        while running:
            time.sleep(0.5)
            for k in [k for k, p in running.items() if p.poll() is not None]:
                code = running.pop(k).returncode
                print(f"group {k}: exit {code} after {time.monotonic() - began:.0f} s", flush=True)
                reported = (WORK / f"{k}.xml").is_file()
                if code or not reported:
                    bad.append(k)
                    print((WORK / f"{k}.log").read_text(errors="replace"), flush=True)
                if reported:
                    of, how = _report(k)
                    seconds, ended = seconds + of, ended + how
    finally:
        for p in running.values():
            p.terminate()
    return seconds, ended, bad


def _numbers(text: str) -> list[int]:
    return [int(k) for k in text.split(",")]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--groups", type=int, default=max(1, min(8, (os.cpu_count() or 2) // 2)))
    parser.add_argument("--only", type=_numbers, help="run these groups, counted from 1: 1,2")
    parser.add_argument("--record", action="store_true")
    parser.add_argument("extra", nargs="*")
    asked = parser.parse_args(argv)
    if asked.groups < 1 or not all(1 <= k <= asked.groups for k in asked.only or ()):
        parser.error("no such group")
    if asked.record and (asked.only or asked.extra):
        parser.error("--record needs a whole run")
    times = json.loads(TIMES.read_text()) if TIMES.is_file() else {}
    groups = split(*pieces(test_files(), times), asked.groups)
    chosen = {k: g for k, g in enumerate(groups, 1) if g and (not asked.only or k in asked.only)}
    began = time.monotonic()
    WORK.mkdir(parents=True, exist_ok=True)
    with _temporary() as at:
        seconds, ended, bad = run(chosen, asked.extra, at)
    if asked.record and not bad:
        kept = {f: round(s, 1) for f, s in sorted(seconds.items())}
        TIMES.write_text(json.dumps(kept, indent=0) + "\n")
    took = time.monotonic() - began
    counts = ", ".join(f"{ended[how]} {how}" for how in ("passed", "failed", "skipped"))
    print(f"{counts} in {took:.0f} s, in {len(chosen)} groups")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
