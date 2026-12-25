"""A full pass's products as the Studio decides about them: which a render node can make now,
which a pass goes without, which are added to a project that has a pass already, and what is kept
beside them.

The mesh is what a pass is for and the point cloud comes with it; a splat, and a dense mesh beside
the phone's fused one, are extras that no pass waits for."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path

from recon import pointcloud
from recon.project import Project, library
from recon.stages import STAGES

# The catalogue's product steps: the stage that makes each, and the product names it yields.
STAGE_OF = {"fused": "mesh/tsdf", "dense": "mesh/openmvs", "splat": "splat/brush"}
ADDABLE = tuple(STAGE_OF)
_STAGE_OF_PRODUCT = {"mesh_dense": "mesh/openmvs", "splat": "splat/brush"}
_SKIPPED = {
    "splat": "No splat: no render node here can train one",
    "mesh_dense": "No dense mesh or point cloud: no render node here can build them",
}
_REFUSED = {
    "splat": "No render node here can train a splat",
    "dense": "No render node here can build a point cloud",
    "fused": "No render node here can fuse a mesh from depth",
}
_MESHES = ("mesh", "mesh_textured", "mesh_dense")
# The step a pass's product came from, by the datasheet's kind.
_STEP_OF_KIND = {"mesh_dense": "dense", "points": "dense", "splat": "splat"}
VIEW_FILE = "points_view.ply"


def offered(view: dict, stage: str, named: list[str] | None = None) -> bool:
    """Whether a live node, of those named if any are, has the stage at the server's version.
    `view` is the server's answer to `GET nodes`."""
    return any(
        n.get("state") in ("idle", "busy")
        and stage in n.get("stages", ())
        and stage not in (n.get("behind") or ())
        and (not named or n.get("name") in named)
        for n in view.get("nodes", ())
    )


def leave_out(wanted: list[str], params: dict, view: dict) -> tuple[list[str], dict, list[str]]:
    """The products and job params without the extras nothing can make now, and what to tell the
    person. A product stays when the pass would have no mesh without it."""
    targets = dict(params.get("targets") or {})
    kept, said = list(wanted), []
    for product, stage in _STAGE_OF_PRODUCT.items():
        if product not in kept or offered(view, stage, targets.get(stage)):
            continue
        rest = [p for p in kept if p != product]
        if not any(p in _MESHES for p in rest):
            continue
        kept = rest
        said.append(_SKIPPED[product])
        targets.pop(stage, None)
        params = {k: v for k, v in params.items() if k not in STAGES[stage].params}
    if "targets" in params:
        params = {**params, "targets": targets}
        if not targets:
            del params["targets"]
    return kept, params, said


def refusal(add: list[str], resolved: dict, view: dict) -> str | None:
    """Why a product asked for by name cannot be made now; None when all of them can."""
    for step in add:
        if not offered(view, STAGE_OF[step], resolved[step]["nodes"]):
            return _REFUSED[step]
    return None


def _document(path: Path) -> dict:
    try:
        found = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def latest_sheet(project: Project) -> tuple[Path | None, dict]:
    folder = project.latest_reconstruction("full", status="done")
    return folder, _document(folder / "datasheet.json") if folder else {}


def held_steps(sheet: dict) -> list[str]:
    """The extra steps whose products the pass has."""
    kinds = [p.get("kind") for p in sheet.get("products") or [] if isinstance(p, dict)]
    return sorted({_STEP_OF_KIND[k] for k in kinds if k in _STEP_OF_KIND})


def stale(project: Project, sheet: dict) -> bool:
    """Whether photographs were added, deleted or rejected since the pass, by its own list of
    what went in (as `recon.project.placement.standing` counts them)."""
    listed = sheet.get("inputs")
    if not isinstance(listed, dict):
        return False
    sent = {
        (p.get("run_id"), p.get("photo_id"))
        for p in listed.get("photos") or []
        if isinstance(p, dict)
    }
    failed = {
        o.get("id")
        for o in listed.get("omitted") or []
        if isinstance(o, dict) and o.get("reason") != library.REJECTED_REASON
    }
    now = {(p["run"], p["id"]) for p in project.photos() if p["flag"] != library.REJECTED}
    return bool(sent - now) or any(f"{run}/{pid}" not in failed for run, pid in now - sent)


# What a job was started with, kept on disk: a Studio that restarts still stores it as asked.


def _job_file(project: Project, job_id: str) -> Path:
    return project.recce_dir / "jobs" / f"{job_id}.json"


def remember(project: Project, job_id: str, **said: object) -> None:
    path = _job_file(project, job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(recall(project, job_id) | said))


def recall(project: Project, job_id: str | None) -> dict:
    return _document(_job_file(project, job_id)) if job_id else {}


def keep_snapshot(folder: Path, snapshot: dict) -> None:
    """What the pass was told of the capture: sent again, the stages already done are not run."""
    (folder / "snapshot.json").write_text(json.dumps(snapshot))


def kept_snapshot(folder: Path) -> dict | None:
    return _document(folder / "snapshot.json") or None


def add_points(folder: Path, sheet: dict) -> None:
    """The `points` block and product of a datasheet, for the `points.ply` in `folder`, and the
    copy the browser draws."""
    full = folder / "products" / "points.ply"
    said = pointcloud.describe(full)
    with full.open("rb") as fh:
        sha = hashlib.file_digest(fh, "sha256").hexdigest()
    product = {"kind": "points", "file": "products/points.ply", "sha256": sha}
    view = folder / "products" / VIEW_FILE
    if pointcloud.view_copy(full, view):
        product["view_file"] = f"products/{VIEW_FILE}"
        said["view_count"] = pointcloud.header(view).count
    unit = (sheet.get("mesh") or {}).get("unit", "model units")
    sheet["points"] = said | {"unit": unit, "frame": "the mesh's"}
    sheet["products"] = [*(sheet.get("products") or []), product]


def _link(src: Path, dst: Path) -> None:
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def carry_over(previous: Path, folder: Path, sheet: dict) -> dict[str, str]:
    """The extras of `previous` that the new pass did not make, linked beside its own; returns
    them as result keys. Only when both solved the same cameras, or else they would not lie on
    the new mesh."""
    cameras = previous / "cameras.json"
    if cameras.is_file():
        new = folder / "cameras.json"
        if not new.is_file() or new.read_bytes() != cameras.read_bytes():
            return {}
    old = _document(previous / "datasheet.json")
    have = {p.get("kind") for p in sheet.get("products") or []}
    carried = {}
    for product in old.get("products") or []:
        kind = product.get("kind") if isinstance(product, dict) else None
        if kind not in ("mesh_textured", "mesh_dense", "splat", "points") or kind in have:
            continue
        suffix = "glb" if kind.startswith("mesh") else "ply"
        names = [f"{kind}.{suffix}"] + ([VIEW_FILE] if product.get("view_file") else [])
        if not all((previous / "products" / n).is_file() for n in names):
            continue
        for name in names:
            _link(previous / "products" / name, folder / "products" / name)
        sheet["products"] = [*(sheet.get("products") or []), product]
        if kind == "points" and "points" in old:
            sheet["points"] = old["points"]
        carried[kind] = names[0]
    return carried
