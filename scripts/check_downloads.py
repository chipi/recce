"""The release check's first part, for every program and platform in this build's list: the
address answers, the file has the listed size and sha256, and Recce's installer unpacks it.

    uv run python scripts/check_downloads.py [--platform linux-x86_64 ...] [--dir FOLDER]

It fetches every listed file (about 320 MB) into FOLDER and removes each once checked. It does not
run the programs: a platform's own machine is needed for that. Ends with
`CHECK DOWNLOADS: PASS` or `CHECK DOWNLOADS: FAIL`.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from recon import tools

_DEFAULT = Path(__file__).resolve().parents[1] / ".pytest-tmp" / "check-downloads"


def run(folder: Path, platforms: list[str] | None = None, programs=None, transport=None) -> int:
    programs = tools.load() if programs is None else programs
    checked = failed = 0
    for name, program in programs.items():
        for platform in program.platforms:
            if platforms and platform not in platforms:
                continue
            home = folder / platform
            row = f"{name} {program.version} {platform}"
            checked += 1
            try:
                # An earlier run's files would pass without the address being asked.
                tools.remove(name, home)
                tools.install(name, home, programs=programs, platform=platform, transport=transport)
                tools.remove(name, home)
            except tools.ProgramError as exc:
                failed += 1
                print(f"FAIL  {row}: {exc} [{exc.detail}]", flush=True)
            else:
                print(f"PASS  {row}", flush=True)
    ok = checked and not failed
    print(f"CHECK DOWNLOADS: {'PASS' if ok else 'FAIL'} ({checked - failed} of {checked})")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--platform", action="append", help="only this platform; repeatable")
    parser.add_argument("--dir", type=Path, default=_DEFAULT, help="where the files go")
    args = parser.parse_args(argv)
    return run(args.dir, args.platform)


if __name__ == "__main__":
    sys.exit(main())
