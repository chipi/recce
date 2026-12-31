"""`recon ruler measure` and `recon ruler compare`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HELP = "measure a finished reconstruction: a scorecard and pictures"


def _names(said: str) -> list[str]:
    return [name.strip() for name in said.split(",") if name.strip()]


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
    p.add_argument(
        "--views",
        action="extend",
        default=[],
        type=_names,
        help="cameras to look at by name: PHOTO_ID or RUN_ID/PHOTO_ID, separated by commas",
    )
    for name, said in (
        ("--reference-cameras", "known poses: a COLMAP text model folder, or a JSON list"),
        ("--reference-surface", "a laser scan or reference mesh: PLY, or a MeshLab .mlp"),
        ("--reference-transform", "JSON: model coordinates to the reference surface's"),
    ):
        p.add_argument(name, type=Path, help=said)
    for name, dest, said in (
        ("--check-points", "control_points", "CSV label,X,Y,Z of surveyed points"),
        ("--check-observations", "control_observations", "CSV photo,label,x,y: where seen"),
    ):
        p.add_argument(name, dest=dest, type=Path, help=said)
    p.add_argument(
        "--point-roles",
        type=Path,
        help="which points place the model and which check it: a project's roles.json, or the"
        " word default",
    )
    p.add_argument("--reference-kind", help="what the reference is, kept in the scorecard")
    c = sub.add_parser(
        "compare", help="the ranges of scorecards: of one set, or of one before and after"
    )
    c.set_defaults(func=_compare)
    for name, said in (
        ("--runs", "the runs of one set: scorecard.json files or their folders"),
        ("--before", "the runs before the change"),
        ("--after", "the runs after it"),
    ):
        c.add_argument(name, type=Path, nargs="+", help=said)
    c.add_argument("--out", type=Path, help="also write the result here as JSON")


def _measure(args: argparse.Namespace) -> int:
    from recon.ruler import measure
    from recon.ruler.reference import Inputs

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
            named=args.views,
            against=Inputs(
                cameras=args.reference_cameras,
                surface=args.reference_surface,
                transform=args.reference_transform,
                control_points=args.control_points,
                control_observations=args.control_observations,
                point_roles=args.point_roles,
                kind=args.reference_kind,
            ),
        )
    except (OSError, ValueError, KeyError) as exc:
        print(f"recon ruler: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(measure.table(card))
    return 0


def _compare(args: argparse.Namespace) -> int:
    from recon.ruler import between

    pair = args.before and args.after and not args.runs
    single = args.runs and not args.before and not args.after
    if not (pair or single):
        print("recon ruler: give --runs, or both --before and --after", file=sys.stderr)
        return 2
    try:
        found = between.between(*([args.runs] if single else [args.before, args.after]))
        if args.out:
            args.out.write_text(json.dumps(found, indent=2, allow_nan=False) + "\n")
    except (OSError, ValueError, KeyError) as exc:
        print(f"recon ruler: {exc}", file=sys.stderr)
        return 2
    print(between.table(found))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="recon ruler", description=HELP)
    configure(parser)
    args = parser.parse_args(argv)
    return args.func(args)
