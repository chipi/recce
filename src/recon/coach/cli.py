"""`recon coach analyse`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

HELP = "analyse a finished reconstruction: what is weak, why, and what to do about it"


def configure(parser: argparse.ArgumentParser) -> None:
    """The coach's commands on `parser`; `func` of what it parses runs the one asked for."""
    sub = parser.add_subparsers(dest="coach_command", required=True)
    p = sub.add_parser("analyse", help="write the analysis and print it")
    p.set_defaults(func=_analyse)
    p.add_argument("--reconstruction", type=Path, required=True, help="its folder")
    p.add_argument("--runs-dir", type=Path, help="the project's runs folder: the photographs")
    p.add_argument("--scorecard", type=Path, help="a scorecard.json of the ruler for this pass")
    p.add_argument("--out", type=Path, help="also write the analysis here as JSON")


def _analyse(args: argparse.Namespace) -> int:
    from recon.coach import report

    try:
        if args.out and args.out.resolve().is_relative_to(args.reconstruction.resolve()):
            raise ValueError("--out lies inside the reconstruction, which the coach only reads")
        found = report.analyse(args.reconstruction, args.runs_dir, args.scorecard)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(report.encode(found))
    except (OSError, ValueError, KeyError) as exc:
        print(f"recon coach: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(report.readable(found))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="recon coach", description=HELP)
    configure(parser)
    args = parser.parse_args(argv)
    return args.func(args)
