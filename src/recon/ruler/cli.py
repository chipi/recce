"""`recon ruler measure`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

HELP = "measure a finished reconstruction: a scorecard and pictures"


def configure(parser: argparse.ArgumentParser) -> None:
    """The ruler's commands on `parser`; `func` of what it parses runs the one asked for."""
    sub = parser.add_subparsers(dest="ruler_command", required=True)
    p = sub.add_parser("measure", help="write a scorecard and picture panels")
    p.set_defaults(func=_measure)
    p.add_argument("--reconstruction", type=Path, required=True, help="its folder")
    p.add_argument(
        "--runs-dir",
        type=Path,
        help="the project's runs folder: the photographs, and a phone's poses",
    )
    p.add_argument(
        "--repeat",
        type=Path,
        nargs="+",
        action="extend",
        default=[],
        help="other reconstructions of the same photographs, for repeatability",
    )
    p.add_argument("--frame-of", type=Path, help="take the fixed views as for this reconstruction")
    p.add_argument("--usage", type=Path, help="rows of the server's usage table, as JSON")
    p.add_argument("--job-id", help="the server's job, when not the reconstruction's own")
    p.add_argument("--lengths", type=Path, help="known lengths, as JSON in model coordinates")
    p.add_argument("--out", type=Path, required=True, help="where the results go")


def _measure(args: argparse.Namespace) -> int:
    from recon.ruler import measure

    try:
        card = measure.measure(
            args.reconstruction,
            args.out,
            runs_dir=args.runs_dir,
            repeat=args.repeat,
            frame_of=args.frame_of,
            usage=args.usage,
            job_id=args.job_id,
            lengths=args.lengths,
        )
    except (OSError, ValueError, KeyError) as exc:
        print(f"recon ruler: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(measure.table(card))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="recon ruler", description=HELP)
    configure(parser)
    args = parser.parse_args(argv)
    return args.func(args)
