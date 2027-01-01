"""A full pass's products as the Studio decides about them: which a render node can make now,
which a pass goes without, which are added to a project that has a pass already, and what is kept
beside them.

The mesh is what a pass is for and the point cloud comes with it; a splat, and a dense mesh beside
the phone's fused one, are extras that no pass waits for. A stage can be run only by a node that has
it and holds what it needs for this set (`Stage.memory_gb`); a `size` is the photographs sent, their
long side and the pixels of the largest at it."""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
from pathlib import Path

from recon import pointcloud
from recon.project import Project, library
from recon.project.store import MADE_WITH_FILE, VIEW_COPIES
from recon.service import phone_copies, renditions
from recon.stages import STAGES, memory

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
_FUSED = ("mesh", "mesh_textured")
_PRODUCT_OF_STEP = {"dense": "mesh_dense", "splat": "splat"}
_NAMED_AS = {"splat": "splat", "dense": "point cloud"}
_WHAT = {
    "mesh/tsdf": "The mesh",
    "mesh/textured": "The textured mesh",
    "sfm/colmap": "The camera solve",
    "mesh/openmvs": "The mesh",
    "splat/brush": "The splat",
}
# The job's settings that change what the fusion and the camera model make.
_SETTINGS = (
    "min_confidence", "working_size", "camera_model", "sift", "port", "lens", "crop_to_subject",
)  # fmt: skip
NO_SIZE = (0, 0, 0)
# The products a pass is asked for, one by one: what each is called, the stage that makes it,
# the output it arrives as and the datasheet's kinds of it.
PRODUCT_STEPS = {
    "fused": ("fused mesh", "mesh/tsdf", "mesh", ("mesh",)),
    "textured": ("textured mesh", "mesh/textured", "mesh_textured", ("mesh_textured",)),
    "dense": ("dense mesh", "mesh/openmvs", "mesh_dense_glb", ("mesh_dense", "points")),
    "splat": ("splat", "splat/brush", "splat_ply", ("splat",)),
}
# The step a pass's product came from, by the datasheet's kind.
_STEP_OF_KIND = {"mesh_dense": "dense", "points": "dense", "splat": "splat"}
VIEW_FILE = "points_view.ply"
MESH_VIEW_FILE, SPLAT_VIEW_FILE = VIEW_COPIES
_VIEWS = {"points": VIEW_FILE, "mesh_dense": MESH_VIEW_FILE}
MADE_WITH = MADE_WITH_FILE


def set_size(photos: list[dict], long_side: int) -> tuple[int, int, int]:
    """`(count, long side, pixels of the largest)` of working copies of `photos` at `long_side`."""
    side = pixels = 0
    for p in photos:
        w, h = p.get("width") or 0, p.get("height") or 0
        if not max(w, h):
            continue
        scale = min(1.0, long_side / max(w, h))
        side = max(side, round(max(w, h) * scale))
        pixels = max(pixels, round(w * h * scale * scale))
    return len(photos), side or long_side, pixels


def need_gb(stage: str, size: tuple[int, int, int], params: dict) -> float:
    photos, long_side, pixels = size
    own = {k: v for k, v in params.items() if k in STAGES[stage].params}
    if pixels and stage == "sfm/colmap":
        own["image_pixels"] = pixels
    return STAGES[stage].least_gb(photos, long_side, own)


def full_gb(size: tuple[int, int, int], params: dict, has_depth: bool) -> float:
    """What the dense mesh takes at the asked size; a node with less makes it smaller."""
    stage = STAGES["mesh/openmvs"]
    photos, long_side, _ = size
    own = {k: v for k, v in params.items() if k in stage.params}
    asked = memory.dense_sizes(has_depth, long_side)["mesh_dense"] | own
    return stage.memory_gb(photos, long_side, asked)


def _holds(node: dict, need: float) -> bool:
    memory = node.get("memory_gb")
    return memory is None or need <= memory


def offered(view: dict, stage: str, named: list[str] | None = None, need: float = 0.0) -> bool:
    """Whether a live node, of those named if any are, has the stage at the server's version and
    holds `need` GB. `view` is the server's answer to `GET nodes`."""
    return any(
        n.get("state") in ("idle", "busy")
        and stage in n.get("stages", ())
        and stage not in (n.get("behind") or ())
        and (not named or n.get("name") in named)
        and _holds(n, need)
        for n in view.get("nodes", ())
    )


def leave_out(
    wanted: list[str], params: dict, view: dict, size: tuple[int, int, int] = NO_SIZE
) -> tuple[list[str], dict, list[str]]:
    """The products and job params without the extras nothing can make now, and what to tell the
    person. A product stays when the pass would have no mesh without it."""
    targets = dict(params.get("targets") or {})
    kept, said = list(wanted), []
    sfm = need_gb("sfm/colmap", size, params)
    named_sfm = targets.get("sfm/colmap")
    no_model = offered(view, "sfm/colmap", named_sfm) and not offered(
        view, "sfm/colmap", named_sfm, sfm
    )
    for product, stage in _STAGE_OF_PRODUCT.items():
        if product not in kept:
            continue
        rest = [p for p in kept if p != product]
        if not any(p in _MESHES for p in rest):
            continue
        need = need_gb(stage, size, params)
        if not offered(view, stage, targets.get(stage)):
            why = _SKIPPED[product]
        elif not offered(view, stage, targets.get(stage), need):
            short = _SKIPPED[product].split(":")[0]
            why = f"{short}: no render node here has the {need:.3g} GB it needs"
        elif no_model and any(p in _FUSED for p in rest):
            short = _SKIPPED[product].split(":")[0]
            why = f"{short}: the camera model needs {sfm:.3g} GB and no render node here has it"
        else:
            continue
        kept = rest
        said.append(why)
        targets.pop(stage, None)
        params = {k: v for k, v in params.items() if k not in STAGES[stage].params}
    if "targets" in params:
        params = {**params, "targets": targets}
        if not targets:
            del params["targets"]
    return kept, params, said


def extras(wanted: list[str]) -> list[str]:
    """The stages of a job whose failure does not fail the pass: a splat beside a mesh, and the
    dense mesh beside the fused one."""
    made = []
    if "mesh_dense" in wanted and any(p in _FUSED for p in wanted):
        made.append("mesh/openmvs")
    if "splat" in wanted and any(p in _MESHES for p in wanted):
        made.append("splat/brush")
    return made


def _required(wanted: list[str], has_depth: bool) -> list[str]:
    """The stages without which the pass has no mesh."""
    if has_depth and "mesh_textured" in wanted:
        return ["mesh/tsdf", "mesh/textured"]
    if has_depth and "mesh" in wanted:
        return ["mesh/tsdf"]
    if not wanted:  # without depth: the cameras alone
        return ["sfm/colmap"]
    return ["sfm/colmap", "mesh/openmvs" if "mesh_dense" in wanted else "splat/brush"]


def too_large(
    wanted: list[str],
    has_depth: bool,
    params: dict,
    view: dict,
    size: tuple[int, int, int],
    adding: bool = False,
) -> str | None:
    """Why no linked node can ever run a required stage for this set; None when one can, or when
    none has the stage at all (the server says that). `adding`: to a pass that has its cameras."""
    targets = params.get("targets") or {}
    for stage in _required(wanted, has_depth):
        named = targets.get(stage)
        nodes = [
            n
            for n in view.get("nodes", ())
            if stage in n.get("stages", ()) and (not named or n.get("name") in named)
        ]
        need = need_gb(stage, size, params)
        if nodes and not any(_holds(n, need) for n in nodes):
            largest = max(n["memory_gb"] for n in nodes)
            said = (
                f"{_WHAT[stage]} needs about {math.ceil(need)} GB for {size[0]} photographs;"
                f" the largest node here has {largest:g} GB"
            )
            alone = not has_depth and not adding and stage != "sfm/colmap"
            if alone and _solvable(view, targets, size, params):
                said += ". The cameras alone fit: run them with the workflow Cameras only."
            return said
    return None


def _solvable(view: dict, targets: dict, size: tuple[int, int, int], params: dict) -> bool:
    need = need_gb("sfm/colmap", size, params)
    named = targets.get("sfm/colmap")
    return any(
        "sfm/colmap" in n.get("stages", ())
        and (not named or n.get("name") in named)
        and _holds(n, need)
        for n in view.get("nodes", ())
    )


def refusal(
    add: list[str],
    resolved: dict,
    view: dict,
    size: tuple[int, int, int] = NO_SIZE,
    params: dict | None = None,
) -> str | None:
    """Why a product asked for by name cannot be made now; None when all of them can."""
    for step in add:
        stage, named = STAGE_OF[step], resolved[step]["nodes"]
        if not offered(view, stage, named):
            return _REFUSED[step]
        need = need_gb(stage, size, params or {})
        if not offered(view, stage, named, need):
            return f"No render node here has the {need:.3g} GB a {_NAMED_AS[step]} needs"
    return None


def document(path: Path) -> dict:
    try:
        found = json.loads(path.read_text())
    except (OSError, ValueError, RecursionError):
        return {}
    return found if isinstance(found, dict) else {}


def latest_sheet(project: Project) -> tuple[Path | None, dict]:
    folder = project.latest_reconstruction("full", status="done")
    return folder, document(folder / "datasheet.json") if folder else {}


def held_steps(sheet: dict) -> list[str]:
    """The extra steps whose products the pass has."""
    kinds = [p.get("kind") for p in sheet.get("products") or [] if isinstance(p, dict)]
    return sorted({_STEP_OF_KIND[k] for k in kinds if k in _STEP_OF_KIND})


def not_run_why(error: str, solve_error: str | None) -> str:
    """Why a stage failed, as a person reads it: one that was never run for want of the camera
    model says what became of the model."""
    why = error.removeprefix("not run: ")
    if why == "there is no camera model" and solve_error:
        return f"{why}: {solve_error}"
    return why


def skipped_steps(said: list[str]) -> set[str]:
    """The steps the Studio left out of a job, from what it said of them (`leave_out`)."""
    return {
        _STEP_OF_KIND[product]
        for product, text in _SKIPPED.items()
        if any(line.startswith(text.split(":")[0]) for line in said)
    }


def states(
    stages: list[dict],
    outputs: dict,
    carried: dict,
    failed: list[dict],
    skipped: set[str],
    sheet: dict,
    previous: tuple[str, dict] | None,
) -> list[dict]:
    """What became of each product of a pass: `made`, `failed`, `carried` from an older pass,
    `skipped` (the Studio left it out) or `not asked`. `previous` is the pass shown before this
    one, by name and datasheet: a product it has and this one lacks says so."""
    ran = {s.get("stage"): s.get("state") for s in stages}
    errors = {f["step"]: f["error"] for f in failed}
    had = set()
    if previous:
        had = {p.get("kind") for p in previous[1].get("products") or [] if isinstance(p, dict)}
    out = []
    for step, (_, stage, output, kinds) in PRODUCT_STEPS.items():
        entry: dict = {"step": step}
        error = errors.get(step)
        if outputs.get(output):
            entry["state"] = "made"
        else:
            if error is None and ran.get(stage) == "done":
                # A stage may end well and still have nothing: no photograph to texture with.
                texture = sheet.get("texture")
                reason = texture.get("reason") if isinstance(texture, dict) else None
                error = str(reason or "it came out empty")[:300]
            if any(kind in carried for kind in kinds):
                entry["state"] = "carried"
            elif error is not None:
                entry["state"] = "failed"
            else:
                entry["state"] = "skipped" if step in skipped else "not asked"
            if error is not None:
                entry["error"] = error
            if entry["state"] != "carried" and had & set(kinds):
                entry["previous"] = previous[0]
        out.append(entry)
    return out


def _versions() -> dict[str, str]:
    return {name: STAGES[name].version for name in ("mesh/tsdf", "sfm/colmap")}


def made_with(project: Project, params: dict) -> dict:
    """What feeds the cache keys besides the photographs: kept beside a pass."""
    recipes = {}
    for run in sorted({p["run"] for p in project.photos()}):
        _, matching, look = renditions.group(project, run)
        recipes[run] = [matching.key(), None if look is None else look.key()]
    settings = {k: params[k] for k in _SETTINGS if params.get(k) is not None}
    return {"recipes": recipes, "settings": settings, "versions": _versions()}


def changed_settings(folder: Path, defaults: dict) -> dict | None:
    """The settings the pass was made with that differ from the defaults; None when the pass
    keeps none."""
    said = document(folder / MADE_WITH).get("settings")
    if not isinstance(said, dict):
        return None
    return {
        key: value[:100] if isinstance(value, str) else value
        for key, value in said.items()
        if key in _SETTINGS and isinstance(value, (str, int, float)) and value != defaults.get(key)
    }


def why_stale(project: Project, sheet: dict, folder: Path, params: dict) -> str | None:
    """Why the pass in `folder` would not be made the same way again; None when it would."""
    listed = sheet.get("inputs")
    if isinstance(listed, dict):
        sent = {
            (p.get("run_id"), p.get("photo_id"))
            for p in listed.get("photos") or []
            if isinstance(p, dict)
        }
        failed = {
            o.get("id")
            for o in listed.get("omitted") or []
            if isinstance(o, dict) and o.get("reason") not in library.CHOSEN_REASONS
        }
        now = {(p["run"], p["id"]) for p in project.photos() if library.goes_in(p)}
        if sent - now or any(f"{run}/{pid}" not in failed for run, pid in now - sent):
            return "photographs were added or removed"
    was = document(folder / MADE_WITH)
    if not was:  # a pass from before this was kept
        return None
    new = made_with(project, params)
    then, now = was.get("settings"), new["settings"]
    if not isinstance(then, dict | None):
        return "the workflow's settings changed"
    if then is not None and "dense" not in held_steps(sheet):
        # The crop shapes the dense mesh alone, which this pass has none of.
        then = {k: v for k, v in then.items() if k != "crop_to_subject"}
        now = {k: v for k, v in now.items() if k != "crop_to_subject"}
    recipes = was.get("recipes", {})
    if not isinstance(recipes, dict) or any(
        new["recipes"].get(run, held) != held for run, held in recipes.items()
    ):
        return "the photographs are developed differently now"
    if then != now:
        return "the workflow's settings changed"
    if was.get("versions") != new["versions"]:
        return "the engine's stages were updated"
    return None


def not_kept(
    sheet: dict, steps: list[str], why: str, resolved: dict, view: dict, **of
) -> list[str]:
    """What to tell of the last pass's extras that a pass made again does not ask for."""
    said = []
    for step in held_steps(sheet):
        if step in steps:
            continue
        cannot = refusal([step], resolved, view, **of) or "it was not asked for"
        said.append(
            f"The {_NAMED_AS[step]} of the last pass is not kept: {why}, so the pass is made"
            f" again, and {cannot[0].lower()}{cannot[1:]}"
        )
    return said


# What a job was started with, kept on disk: a Studio that restarts still stores it as asked.


def _job_file(project: Project, job_id: str) -> Path:
    return project.recce_dir / "jobs" / f"{job_id}.json"


def remember(project: Project, job_id: str, **said: object) -> None:
    path = _job_file(project, job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(recall(project, job_id) | said))


def recall(project: Project, job_id: str | None) -> dict:
    return document(_job_file(project, job_id)) if job_id else {}


def keep_snapshot(folder: Path, snapshot: dict) -> None:
    """What the pass was told of the capture: sent again, the stages already done are not run."""
    (folder / "snapshot.json").write_text(json.dumps(snapshot))


def record_job(project: Project, job_id: str | None, asked: dict) -> None:
    """Into what the pass was made with, which jobs and which server made it: by these a stored
    pass is found in the server's usage table."""
    # Only into an existing record: alone it would read as a pass made with other settings.
    if job_id is None or "made_with" not in asked:
        return
    said = {
        "studio_job": job_id,
        "server_job": project.server_job(job_id),
        "server": asked.get("server"),
    }
    asked["made_with"]["job"] = {k: v for k, v in said.items() if v}


def job_of_pass(project: Project, folder: Path | None = None) -> dict | None:
    """The `job` of the latest full pass, or of the one in `folder`; None for one stored before
    it was kept."""
    folder = folder or latest_sheet(project)[0]
    job = document(folder / MADE_WITH).get("job") if folder else None
    return job if isinstance(job, dict) else None


def keep_asked(folder: Path, asked: dict) -> None:
    """What a pass was made with, beside it: what adding to it sends again and compares."""
    if "snapshot" in asked:
        keep_snapshot(folder, asked["snapshot"])
    if "made_with" in asked:
        (folder / MADE_WITH).write_text(json.dumps(asked["made_with"]))


def kept_snapshot(folder: Path) -> dict | None:
    return document(folder / "snapshot.json") or None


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
    # The cloud is the dense mesh's own: it has that product's frame, not the fused mesh's.
    dense = next(
        (p for p in sheet.get("products") or [] if p.get("kind") == "mesh_dense"), {}
    )  # fmt: skip
    mesh = sheet.get("mesh") or {}
    built = {k: dense[k] for k in ("scale", "unit", "frame") if k in dense}
    unit = built.get("unit", mesh.get("unit", "model units"))
    fused = next((p for p in sheet.get("products") or [] if p.get("kind") == "mesh"), dense)
    same = fused.get("frame") == dense.get("frame")
    sheet["points"] = said | {"unit": unit, "frame": "the mesh's" if same else built.get("frame")}
    product |= built
    sheet["products"] = [*(sheet.get("products") or []), product]


def add_mesh_view(folder: Path, sheet: dict) -> bool:
    """The copy of the dense mesh in `folder` that the browser draws, named in its product; True
    when one was made."""
    product = next(
        (p for p in sheet.get("products") or [] if p.get("kind") == "mesh_dense"), None
    )  # fmt: skip
    full = folder / "products" / "mesh_dense.glb"
    if product is None or product.get("view_file") or not full.is_file():
        return False
    if not phone_copies.view_mesh(full, folder / "products" / MESH_VIEW_FILE):
        return False
    product["view_file"] = f"products/{MESH_VIEW_FILE}"
    return True


def link_or_copy(src: Path, dst: Path) -> None:
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def moved(previous: Path, folder: Path) -> bool:
    """Whether the two passes solved different cameras: what the last one made would not lie on
    the new mesh."""
    cameras = previous / "cameras.json"
    new = folder / "cameras.json"
    return cameras.is_file() and (not new.is_file() or new.read_bytes() != cameras.read_bytes())


def carry_over(previous: Path, folder: Path, sheet: dict) -> dict[str, str]:
    """The extras of `previous` that the new pass did not make, linked beside its own; returns
    them as result keys. Only when both solved the same cameras (`moved`)."""
    if moved(previous, folder):
        return {}
    old = document(previous / "datasheet.json")
    have = {p.get("kind") for p in sheet.get("products") or []}
    carried = {}
    for product in old.get("products") or []:
        kind = product.get("kind") if isinstance(product, dict) else None
        if kind not in ("mesh_textured", "mesh_dense", "splat", "points") or kind in have:
            continue
        suffix = "glb" if kind.startswith("mesh") else "ply"
        view = _VIEWS.get(kind) if product.get("view_file") else None
        if view == MESH_VIEW_FILE and not (previous / "products" / view).is_file():
            # The mesh is carried without it, and the copy is made again.
            product = {k: v for k, v in product.items() if k != "view_file"}
            view = None
        names = [f"{kind}.{suffix}"] + ([view] if view else [])
        if not all((previous / "products" / n).is_file() for n in names):
            continue
        for name in names:
            link_or_copy(previous / "products" / name, folder / "products" / name)
        sheet["products"] = [*(sheet.get("products") or []), product]
        if kind == "points" and "points" in old:
            sheet["points"] = old["points"]
        carried[kind] = names[0]
    return carried
