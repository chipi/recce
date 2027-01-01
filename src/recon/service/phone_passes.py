"""What a paired phone may start, add and stop of a project's passes (ADR-0036), and the offers it
draws. The Studio decides what is offered, in what order and in which words; the app only draws it,
and asks for an offer by its name. A phone says nothing else: no products, nodes, server or
workflow. Each request says the newest pass the phone had read (`seen`), so that two taps, or a
screen read before another pass was started, start nothing."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from recon.project import Project, library, placement
from recon.service import fullpass, runs_on, studio_settings
from recon.service import products as products_mod

log = logging.getLogger("recon.service")

FIRST_LOOK, FULL_PASS = "first-look", "full-pass"
CAMERAS_WORKFLOW = "cameras"
# The catalogue's product steps. A phone's job has on only what it asks for.
PRODUCT_STEPS = ("fused", "texture", "dense", "splat")
_EXTRA_STEPS = ("dense", "splat")

# As apps/studio/src/lib/additions.ts has them; tests/fixtures/additions.json holds the two alike.
_MADE = (
    ("fused", None, "Mesh", "mesh/tsdf", "No render node here can fuse a mesh from depth"),
    ("dense", "points", "Points", "mesh/openmvs", "No render node here can build a point cloud"),
    ("splat", "splat", "Splat", "splat/brush", "No render node here can train a splat"),
)
_CAMERAS_ONLY = "Makes the cameras and their points"
_NAMES = {
    "mesh_textured": "Textured mesh",
    "mesh": "Fused mesh",
    "mesh_dense": "Dense mesh",
    "splat": "Splat",
}
_STAGES_OF = {
    "mesh_textured": ("mesh/tsdf", "mesh/textured"),
    "mesh": ("mesh/tsdf",),
    "mesh_dense": ("mesh/openmvs",),
    "splat": ("splat/brush",),
}
_NO_NODE = {
    "sfm/colmap": "No render node here can solve the cameras",
    "mesh/tsdf": "No render node here can fuse a mesh from depth",
    "mesh/textured": "No render node here can texture a mesh",
    "mesh/openmvs": "No render node here can build a point cloud",
    "splat/brush": "No render node here can train a splat",
}
_REDO = "The pass is out of date: all of it is made again."
_MOVED_ON = "A pass was started since this screen was read, so nothing was started: look again."
OFF = "This Studio does not let phones start or stop passes."


def base_off(has_depth: bool) -> tuple[str, ...]:
    """The steps a phone's addition switches off before it switches its own on. With depth the
    pass's own surface is the phone's, and stays as the workflow says."""
    return _EXTRA_STEPS if has_depth else PRODUCT_STEPS


def _able(node: dict, stage: str) -> bool:
    return stage in node.get("stages", ()) and stage not in (node.get("behind") or ())


def _ready(nodes: list[dict], stage: str, named: list[str] | None, need: float = 0.0) -> list[str]:
    return [
        n["name"]
        for n in nodes
        if _able(n, stage)
        and n.get("state") in ("idle", "busy")
        and (not named or n.get("name") in named)
        and (n.get("memory_gb") is None or need <= n["memory_gb"])
    ]


def additions(
    kinds: list[str],
    nodes: list[dict] | None,
    named: dict,
    solved: bool,
    failed: list[dict],
) -> list[dict]:
    """The products a finished pass does not have yet, as the Studio's "+ product" entries say
    them. `nodes`: None while the server has not said."""
    bare = not kinds
    lost_by = {f["step"]: f for f in reversed(failed)}
    out = []
    for step, kind, label, stage, refused in _MADE:
        lost = lost_by.get(step) or (lost_by.get("textured") if step == "fused" else None)
        if not lost and (kind is None or kind in kinds):
            continue
        able = _ready(nodes or [], stage, named.get(step))
        where = f" · runs on {' or '.join(able)}" if able else ""
        if step == "splat":
            what = (
                "Train a splat from this pass's cameras"
                if solved
                else "Solve the cameras from the photographs, then train a splat"
            )
        elif step == "fused":
            what = "Fuse the mesh from the phone's depth and texture it"
        elif bare:
            what = "Build the dense mesh and point cloud from the photographs"
        else:
            what = (
                "Build the point cloud: the dense mesh step runs again from the photographs, and"
                " gives a dense mesh with it"
            )
        offer = {
            "step": step,
            "label": label,
            "product": lost["step"] if lost else ("points" if step == "dense" else step),
            "reason": refused if nodes is not None and not able else None,
            "confirm": what + where,
        }
        if not lost and step == "dense" and bare:
            offer |= {"label": "Dense mesh", "product": "mesh_dense"}
        if lost:
            name = "textured mesh" if lost["step"] == "textured" else label.lower()
            name = "dense mesh" if step == "dense" else name
            offer["label"] = f"Make the {name} again"
            offer["failed"] = f"{name[0].upper()}{name[1:]} failed: {lost.get('error')}"
        out.append(offer)
    return out


def stages_of(products: list[str], has_depth: bool) -> list[str]:
    """The stages a pass of these products runs."""
    stages = [] if has_depth and not {"mesh_dense", "splat"} & set(products) else ["sfm/colmap"]
    return stages + [s for p in products for s in _STAGES_OF[p]]


def _aimed(
    view: dict | None, chosen: dict | None, stages: list[str], needs: dict, targets: dict
) -> tuple[dict, str]:
    """The targets as the project's chosen computer leaves them, and what to say of it."""
    if view is None or not chosen:
        return targets, ""
    node = runs_on.find(view, chosen["key"])
    if node is None:
        return targets, "\n" + runs_on.gone(chosen["name"])
    mine = {
        s: [node["name"]]
        for s in stages
        if runs_on.can(node, s, needs.get(s, 0.0))
        and node["name"] in targets.get(s, [node["name"]])
    }
    return targets | mine, ""


def _where(stages: list[str], targets: dict, view: dict | None, needs: dict) -> str:
    if view is None:
        return ""
    each = [_ready(view["nodes"], s, targets.get(s), needs.get(s, 0.0)) for s in stages]
    if not all(each):
        return " · no node that can is online now"
    common = [n for n in each[0] if all(n in other for other in each[1:])]
    if common:
        return f" · runs on {' or '.join(common)}"
    return f" · runs on {' and '.join(dict.fromkeys(n for names in each for n in names))}"


def _nowhere(stages: list[str], view: dict | None) -> str | None:
    """A stage no node of the server has at all. One that is only offline is waited for."""
    if view is None:
        return None
    for stage in stages:
        if not any(_able(n, stage) for n in view["nodes"]):
            return _NO_NODE[stage]
    return None


@dataclass
class Studio:
    """What this module asks of the Studio's own app."""

    home: Path
    project_of: Callable[[str], Project]
    sheet_of: Callable[[Project], dict | None]
    # (project, steps to switch on, steps to switch off) -> products, job params, resolved steps
    from_workflow: Callable
    workflow_name: Callable[[Project], str]
    # The nodes of the project's server; HTTPException when none is linked.
    nodes: Callable[[Project], dict | None]
    start: Callable[..., dict]
    stop: Callable[[str, str], dict]
    # The paired phones, as `GET /pairings` lists them.
    pairings: Callable[[], list[dict]]
    # The computer the project's passes run on; None: Automatic.
    runs_on: Callable[[Project], dict | None] = lambda project: None


def latest_full(project: Project) -> dict | None:
    return next((j for j in project.jobs() if j["kind"] == "full_pass"), None)


def _running(project: Project) -> dict | None:
    return next((j for j in project.jobs() if j["state"] in ("queued", "running")), None)


def _size(project: Project, params: dict) -> tuple[tuple[int, int, int], str | None]:
    try:
        return fullpass.pass_size(project, params.get("working_size")), None
    except fullpass.ServerError as exc:
        return products_mod.NO_SIZE, str(exc)


def _start_offers(studio: Studio, project: Project, view: dict | None, blocked: str | None):
    has_depth = any(p["depth_file"] for p in project.photos())
    out = []
    kinds = [FULL_PASS] if has_depth else [FIRST_LOOK, FULL_PASS]
    for what in kinds:
        off = PRODUCT_STEPS if what == FIRST_LOOK else ()
        products, params, _ = studio.from_workflow(project, (), off)
        wanted = fullpass.job_products(products, has_depth)
        if what == FULL_PASS and not wanted:
            continue  # the workflow is cameras only: the first look is it
        size, too_big = _size(project, params)
        kept, said = wanted, []
        if view is not None:
            kept, _, said = products_mod.leave_out(wanted, params, view, size)
        stages = stages_of(kept, has_depth)
        targets = params.get("targets") or {}
        needs = {s: products_mod.need_gb(s, size, params) for s in stages}
        chosen = studio.runs_on(project)
        targets, said_node = _aimed(view, chosen, stages, needs, targets)
        reason = blocked or too_big or _nowhere(stages, view)
        if reason is None and view is not None:
            reason = products_mod.too_large(wanted, has_depth, params, view, size)
        if what == FIRST_LOOK:
            label, made = "Make a first look", _CAMERAS_ONLY
        else:
            label = "Full pass"
            names = ", ".join(_NAMES[p] for p in kept)
            made = f"{names}, from the workflow {studio.workflow_name(project)}"
        confirm = "\n".join([made + _where(stages, targets, view, needs) + said_node, *said])
        out.append({"id": what, "label": label, "confirm": confirm, "reason": reason})
    return out


def _addition_offers(
    studio: Studio,
    project: Project,
    sheet: dict,
    view: dict | None,
    blocked: str | None,
):
    previous, stored = products_mod.latest_sheet(project)
    if previous is None:
        return []
    has_depth = any(p["depth_file"] for p in project.photos())
    off = base_off(has_depth)
    held = products_mod.held_steps(stored)
    _, _, resolved = studio.from_workflow(project, (), off)
    listed = sheet.get("products") or []
    kinds = [p["kind"] for p in listed if isinstance(p, dict) and p.get("path")]
    failed = [f for f in sheet.get("failed") or [] if isinstance(f, dict) and f.get("step")]
    named = {s: resolved[s]["nodes"] or None for s in ("fused", "dense", "splat")}
    nodes = None if view is None else view["nodes"]
    if view is not None and (chosen := studio.runs_on(project)):
        node = runs_on.find(view, chosen["key"])
        for step in named if node else ():
            if node["name"] in (named[step] or [node["name"]]) and _able(
                node, products_mod.STAGE_OF[step]
            ):
                named[step] = [node["name"]]
    out = []
    for offer in additions(kinds, nodes, named, bool(sheet.get("sfm")), failed):
        step = offer.pop("step")
        offer.pop("product")
        products, params, resolved = studio.from_workflow(project, (step, *held), off)
        size, too_big = _size(project, params)
        of = {"size": size, "params": params}
        reason = blocked or offer["reason"] or too_big
        if reason is None and view is not None:
            wanted = fullpass.job_products(products, has_depth)
            reason = products_mod.refusal([step], resolved, view, **of) or products_mod.too_large(
                wanted, has_depth, params, view, size, adding=True
            )
        if why := products_mod.why_stale(project, stored, previous, params):
            lost = products_mod.not_kept(stored, [step, *held], why, resolved, view or {}, **of)
            offer["confirm"] = "\n".join([offer["confirm"], _REDO, *lost])
        out.append({"id": step} | offer | {"reason": reason})
    return out


def offers(studio: Studio, project: Project, sheet: dict | None) -> dict:
    """`seen`: the newest full pass asked for, sent back with a request. `stop`: the one that can
    be stopped now. `starts` and `additions`: what can be asked for, each with why not."""
    job = latest_full(project)
    found = {
        "seen": job["job_id"] if job else None,
        "stop": None,
        "starts": [],
        "additions": [],
    }
    if running := _running(project):
        if running["kind"] == "full_pass":
            found["stop"] = running["job_id"]
        return found
    if not any(library.goes_in(p) for p in project.photos()):
        return found
    try:
        studio.from_workflow(project, (), ())
    except HTTPException:  # a workflow that cannot be used offers nothing
        return found
    view, blocked = None, None
    try:
        view = studio.nodes(project)
    except HTTPException as exc:  # no server is linked
        blocked = str(exc.detail)
    if sheet is None or (placement.standing(project) or {}).get("added", 0) > 0:
        found["starts"] = _start_offers(studio, project, view, blocked)
    if sheet is not None:
        found["additions"] = _addition_offers(studio, project, sheet, view, blocked)
    return found


def _on(studio: Studio) -> bool:
    return studio_settings.read(studio.home)["phones_run_passes"]


def _switched_on(studio: Studio) -> None:
    if not _on(studio):
        raise HTTPException(403, OFF)


def _take(studio: Studio, project_id: str, listed: str, what: str, seen: str | None) -> Project:
    """The project, when `what` of the offers' `listed` can be asked for now."""
    project = studio.project_of(project_id)
    job = latest_full(project)
    if (job["job_id"] if job else None) != seen:
        raise HTTPException(409, _MOVED_ON)
    if _running(project):
        raise HTTPException(409, "a job is already running for this project")
    found = offers(studio, project, studio.sheet_of(project))[listed]
    wanted = next((o for o in found if o["id"] == what), None)
    if wanted is None:
        raise HTTPException(409, "that is not offered for this project now: look again")
    if wanted["reason"]:
        raise HTTPException(409, wanted["reason"])
    return project


def offered(studio: Studio, project: Project, sheet: dict | None) -> dict:
    """The offers as a field of a phone's summary: none while the switch is off, and none when
    they cannot be worked out, so that the summary itself still comes."""
    if not _on(studio):
        return {}
    try:
        return {"offers": offers(studio, project, sheet)}
    except Exception:
        log.warning("%s: what a phone is offered could not be told", project.id, exc_info=True)
        return {}


class SeenBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The newest full pass the phone had read; null: none.
    seen: str | None = Field(max_length=100)


def add_routes(
    router: APIRouter, studio: Studio, lock, phone_of: Callable[[Request], str | None]
) -> None:
    def told(request: Request, project: Project, job_id: str, did: str) -> None:
        if paired := phone_of(request):
            names = {p["id"]: p["client_name"] for p in studio.pairings()}
            said = f"full pass {job_id}: {did} from the paired phone {names.get(paired, paired)}"
            project.log(said, who="phone", client=paired)

    @router.post("/projects/{project_id}/phone/start/{what}")
    def start(request: Request, project_id: str, what: str, body: SeenBody) -> dict:
        if what not in (FIRST_LOOK, FULL_PASS):
            raise HTTPException(404, "no such pass")
        with lock:
            _switched_on(studio)
            project = _take(studio, project_id, "starts", what, body.seen)
            made = studio.start(project_id, what=what)
        told(request, project, made["job_id"], "started")
        return made

    @router.post("/projects/{project_id}/phone/add/{step}")
    def add(request: Request, project_id: str, step: str, body: SeenBody) -> dict:
        if step not in products_mod.ADDABLE:
            raise HTTPException(404, "no such product")
        with lock:
            _switched_on(studio)
            project = _take(studio, project_id, "additions", step, body.seen)
            made = studio.start(project_id, add=step)
        told(request, project, made["job_id"], "started")
        return made

    @router.post("/projects/{project_id}/phone/stop/{job_id}")
    def stop(request: Request, project_id: str, job_id: str) -> dict:
        _switched_on(studio)
        project = studio.project_of(project_id)
        if not any(j["job_id"] == job_id and j["kind"] == "full_pass" for j in project.jobs()):
            raise HTTPException(404, "no such pass")
        got = studio.stop(project_id, job_id)
        told(request, project, job_id, "stopped")
        return got
