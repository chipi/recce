"""`recon` command line: the capture-set tools, and the E2E-1 processes (`studio`, `server`,
`agent`, `share`), each of which keeps its own options."""

import argparse
import importlib
import json
import signal
import sys
from pathlib import Path

from recon import __version__, capture_set, components
from recon.coach import cli as coach_cli
from recon.ruler import cli as ruler_cli


def _inspect(args: argparse.Namespace) -> int:
    cs = capture_set.load(args.capture_set)
    posed = [f for f in cs.frames if f.position is not None]
    summary = {
        "manifest": cs.manifest["manifest"],
        "run_id": cs.manifest.get("run_id"),
        "frame": cs.frame_name,
        "pose_convention": vars(cs.convention),
        "images": len(cs.frames),
        "posed": len(posed),
        "pose_sources": sorted({f.pose_source or "none" for f in posed}),
        "sensors": sorted(cs.cameras),
        "stale_checksums": capture_set.stale_image_checksums(cs),
    }
    print(json.dumps(summary, indent=2))
    return 1 if summary["stale_checksums"] else 0


def _project_named(named: str, catalog: Path | None):
    """A project by its folder, or by its id in a catalog (the one given, else any the Studio
    lists)."""
    from recon.project import Project, ProjectError, ProjectStore
    from recon.project.store import projects_root
    from recon.service.home import CatalogError, Catalogs, studio_home

    if (Path(named) / "recce" / "project.json").is_file():
        return Project(Path(named))
    folders = [catalog] if catalog else []
    if not folders:
        try:
            folders = [c.path for c in Catalogs(studio_home()).all()]
        except CatalogError:  # no Studio has run here
            folders = [projects_root()]
    for folder in folders:
        try:
            return ProjectStore(folder, create=False).get(named)
        except ProjectError:
            continue
    return None


def _verify(args: argparse.Namespace) -> int:
    from recon.project import inventory
    from recon.project.layout import LocationError

    project = _project_named(args.project, args.catalog)
    if project is None:
        print(f"recon: no project {args.project}", file=sys.stderr)
        return 2
    try:
        found = inventory.verify_files(project)
    except LocationError as exc:
        print(f"recon: {exc}", file=sys.stderr)
        return 2
    inventory.record_verification(project, found)
    print(json.dumps(found, indent=2))
    return 1 if found["mismatch"] or found["missing"] else 0


def _colmap_model(args: argparse.Namespace) -> int:
    cs = capture_set.load(args.capture_set)
    n = capture_set.write_colmap_text(cs, args.out)
    print(f"wrote {n} posed images to {args.out} (world-to-camera, OpenCV axes, z-up)")
    return 0


def _components(args: argparse.Namespace) -> int:
    capture = capture_set.load(args.capture_set) if args.capture_set else None
    rep = components.report(components.read_components(args.sparse), capture)
    text = json.dumps(rep, indent=2)
    if args.out:
        args.out.write_text(text + "\n")
    print(text)
    return 0


PROCESSES = {
    "studio": ("recon.service.__main__", "the Studio engine: the phone's and the UI's API"),
    "server": ("recon.server.__main__", "a Recce server: coordinator and store"),
    "agent": ("recon.agent.__main__", "a render agent that pulls tasks from a server"),
    "share": ("recon.share.__main__", "the share gateway"),
    "mcp": ("recon.mcp_server", "an MCP server on stdio for a person's own agent"),
}


def _run_process(name: str, rest: list[str]) -> int:
    held = name == "agent" and rest[:1] == ["run"] and hasattr(signal, "pthread_sigmask")
    if held:
        # A node's stop is held until it has set its handler (`stop_hands_back`), from before the
        # import below starts the first threads: a stop taken while pycolmap loads ends in its
        # crash handler, which can hang.
        signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
    try:
        module = importlib.import_module(PROCESSES[name][0])
        sys.argv = [f"recon {name}", *rest]
        takes = "argv" in module.main.__code__.co_varnames
        result = module.main(rest) if takes else module.main()
    finally:
        if held:  # a node that ended before it set its handler
            signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGTERM})
    return int(result or 0)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in PROCESSES:
        return _run_process(argv[0], argv[1:])
    parser = argparse.ArgumentParser(
        prog="recon",
        epilog="processes: "
        + "; ".join(f"recon {k} ({v[1]})" for k, v in PROCESSES.items())
        + ". Each takes --help.",
    )
    parser.add_argument("--version", action="version", version=f"recon {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("inspect", help="read a capture set and summarise it")
    p.add_argument("capture_set", type=Path)
    p.set_defaults(func=_inspect)
    p = sub.add_parser(
        "verify",
        help="check a project's stored photographs and depth maps against their hashes",
    )
    p.add_argument("project", help="a project's folder, or its id")
    p.add_argument("--catalog", type=Path, help="the catalog folder that holds the id")
    p.set_defaults(func=_verify)
    p = sub.add_parser("colmap-model", help="write the set's poses as a COLMAP text model")
    p.add_argument("capture_set", type=Path)
    p.add_argument("out", type=Path)
    p.set_defaults(func=_colmap_model)
    p = sub.add_parser(
        "components",
        help="report a mapper's components and where the links between them are missing",
    )
    p.add_argument("sparse", type=Path, help="a sparse model folder, or a folder of them")
    p.add_argument("--capture-set", type=Path, help="gives capture order and pose-based places")
    p.add_argument("--out", type=Path, help="also write the report here as JSON")
    p.set_defaults(func=_components)
    ruler_cli.configure(sub.add_parser("ruler", help=ruler_cli.HELP))
    coach_cli.configure(sub.add_parser("coach", help=coach_cli.HELP))
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (capture_set.CaptureSetError, components.ModelError) as exc:
        print(f"recon: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
