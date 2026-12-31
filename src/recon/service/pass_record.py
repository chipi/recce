"""The record of a pass (ADR-0042): everything that was chosen for it, in plain values, added to
the `made_with.json` beside it. A later version of Recce reads it; nothing else still has it, as a
workflow may be changed or deleted and a default may move.

It is written in two steps: `begin` keeps what was chosen when the pass started, `finish` adds what
the job and its datasheet say was done. Read from an imported archive it is data from someone else:
`read` gives it only where it has a known shape, and nothing in it is used as a path or a
setting."""

from __future__ import annotations

import json
import logging
import sys
import threading
from pathlib import Path

from recon import __version__
from recon.project import Project, measure
from recon.project.store import MADE_WITH_FILE, atomic_write, now_iso
from recon.service import renditions
from recon.stages import STAGES
from recon.workflows import resolve

log = logging.getLogger("recon.service")

FORMAT = 1
NAME = MADE_WITH_FILE
_MOST_BYTES = 32 * 1024 * 1024
# What a stage does where a job says nothing. Written here, so that the record states a value and
# not the absence of one; tests/service/test_pass_record.py holds them to the stages' own.
STAGE_DEFAULTS: dict[str, dict[str, object]] = {
    "mesh/tsdf": {
        "poses": "prior", "min_confidence": 2, "voxel_length": 0.02, "sdf_trunc": 0.08,
        "depth_trunc": 5.0, "min_weight": 1.0,
    },
    "mesh/textured": {
        "poses": "prior", "min_confidence": 2, "target_faces": 400_000, "image_scale": 0.6,
    },
    "sfm/colmap": {
        "poses": "prior", "features": 8000, "camera_model": None, "match_minutes": 30,
        "sift": "standard", "port": None, "lens": "auto", "guided": None,
    },
    "mesh/openmvs": {
        "resolution_level": 1, "max_resolution": None, "crop_to_subject": "off",
        "tighter_plan": False,
    },
    "splat/brush": {"splat_resolution": 1920, "splat_steps": 15_000},
}  # fmt: skip


def studio_build() -> str | None:
    """The build an installer noted beside this Python; None for a checkout."""
    try:
        said = json.loads((Path(sys.prefix) / "recce-build.json").read_text()).get("build")
    except (OSError, ValueError, AttributeError):
        return None
    return said if isinstance(said, str) else None


def _workflow(doc: dict) -> dict:
    """The workflow's own content, without the names of the nodes and the server it was sent to."""
    steps = {}
    for sid, step in (doc.get("steps") or {}).items():
        kept = {k: v for k, v in step.items() if k in ("on", "settings")}
        steps[sid] = kept | ({"nodes_named": True} if step.get("nodes") else {})
    keys = ("id", "name", "version", "system", "description", "based_on")
    return {k: doc.get(k) for k in keys} | {"steps": steps}


def _steps(resolved: dict) -> dict:
    """Every step of the catalogue with each of its settings and whether it is the default."""
    defaults = resolve({})
    out = {}
    for sid, step in resolved.items():
        settings = {
            key: {"value": value, "default": value == defaults[sid]["settings"][key]}
            for key, value in step["settings"].items()
        }
        out[sid] = {"on": step["on"], "settings": settings}
        if step["nodes"]:
            out[sid]["nodes_named"] = True
    return out


def _develop(project: Project, runs: list[str]) -> dict:
    out = {}
    for run_id in runs:
        preset, matching, look = renditions.group(project, run_id)
        out[run_id] = {
            "preset": preset,
            "matching": matching.to_dict(),
            "look": None if look is None else look.to_dict(),
        }
    return out


def _runs(project: Project, runs: list[str]) -> list[dict]:
    """Each run that gave photographs; of one read from a video, how its frames were chosen. The
    device a run names may be a person's: it is left out."""
    out = []
    for run_id in runs:
        run = project.run(run_id)
        entry = {"run": run_id, "kind": run.get("kind")}
        video = (run.get("header") or {}).get("video")
        if isinstance(video, dict):
            entry["video"] = {k: video.get(k) for k in ("name", "sha256", "settings")}
        out.append(entry)
    return out


def begin(project: Project, ref: dict, workflow: dict, resolved: dict) -> dict:
    """What is chosen as the pass starts. `ref` is what the job is recorded as, `workflow` the one
    whose settings were resolved."""
    runs = sorted({p["run"] for p in project.photos()})
    said = {"workflow": _workflow(workflow), "steps": _steps(resolved)}
    if ref.get("id") != workflow.get("id"):
        said["job_recorded_as"] = {"id": ref.get("id"), "version": ref.get("version")}
    return said | {"runs": _runs(project, runs), "develop": _develop(project, runs)}


def photos(sent: list[dict], omitted: list[dict], stored: list[dict]) -> dict:
    """The photographs that went in and those left out with the reason, by run, id and hash."""
    hashes = {f"{p['run']}/{p['id']}": p["sha256"] for p in stored}
    left = []
    for entry in omitted:
        run, _, photo = entry["id"].partition("/")
        said = {"run": run, "photo": photo, "sha256": hashes.get(entry["id"])}
        left.append(said | {"reason": entry["reason"]})
    went = [
        {"run": p["run_id"], "photo": p["photo_id"], "sha256": p["sha256"], "recipe": p["recipe"]}
        for p in sent
    ]
    return {"sent": went, "left_out": left}


def _dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _stage_params(name: str, sent: dict, made: dict, working: dict) -> dict:
    """Each setting of a stage as it ran: from the job, from the node, or the stage's own."""
    by_node = _dict(working.get("mesh_dense")) if name == "mesh/openmvs" else {}
    if name == "mesh/openmvs" and by_node.get("after_out_of_memory"):
        by_node = by_node | {"tighter_plan": True}
    if name == "sfm/colmap" and "matching" in made:
        by_node = {"guided": made["matching"]}
    out = {}
    for key, default in STAGE_DEFAULTS.get(name, {}).items():
        if key in sent and by_node.get(key, sent[key]) == sent[key]:
            out[key] = {"value": sent[key], "from": "job"}
        elif key in by_node:
            out[key] = {"value": by_node[key], "from": "node"}
        else:
            out[key] = {"value": default, "from": "stage"}
    # Not a setting a job can send: the node chooses it, and an older one does not say it.
    if name == "mesh/openmvs" and "point_distance" in by_node:
        out["min_point_distance"] = {"value": by_node["point_distance"], "from": "node"}
    return out


def _stages(job: dict, provenance: dict, sent: dict) -> dict:
    """Every stage of the job: its version where a node said it, and its settings."""
    made_by = _dict(_dict(provenance.get("made_by")).get("versions"))
    ran = {
        s["stage"]: s.get("state")
        for s in job.get("stages") or []
        if isinstance(s, dict) and isinstance(s.get("stage"), str)
    }
    working = _dict(provenance.get("working"))
    out = {}
    for name in sorted({*ran, *made_by} & set(STAGES)):
        made = _dict(made_by.get(name))
        out[name] = {
            "version": made.get("stage_version"),
            "studio_version": STAGES[name].version,
            "state": ran.get(name),
            "recce": made.get("recce"),
            "build": made.get("build"),
            "params": _stage_params(name, sent, made, working),
        }
    return out


def finish(folder: Path, asked: dict, job: dict, datasheet: dict) -> None:
    """The whole record into the `made_with.json` of the pass in `folder`."""
    made = asked.get("made_with")
    chosen = asked.get("chosen")
    if not isinstance(made, dict) or not isinstance(chosen, dict):
        return  # a job an older Studio started: its pass keeps what that one kept
    sent = _dict(asked.get("job_params"))
    provenance = _dict(datasheet.get("provenance"))
    scale = _dict(datasheet.get("scale"))
    record = dict(chosen)
    record["recce"] = {"version": __version__, "build": studio_build()}
    record["recorded_at"] = now_iso()
    record["asked"] = {
        "products": sent.get("products"),
        "add": asked.get("add") or [],
        "from_scratch": sent.get("from_scratch") is True,
        "skipped": asked.get("skipped") or [],
        "params": {k: v for k, v in sent.items() if k not in ("targets", "workflow")},
    }
    record["working"] = _dict(provenance.get("working")) or _dict(asked.get("working"))
    record["stages"] = _stages(job, provenance, sent)
    record["tools"] = _dict(provenance.get("versions"))
    record["matching"] = provenance.get("matching")
    record["programs"] = _dict(provenance.get("programs"))
    record["photos"] = asked.get("photos")
    record["scale"] = {
        "state": scale.get("state"),
        "from_markers": bool(scale.get("markers")),
        "from_gps": bool(scale.get("gps")),
        "trust": "model",
        "references": [],
    }
    carried = asked.get("carried")
    previous = asked.get("previous")
    record["carried"] = {"from": previous, "products": sorted(carried or {})} if previous else None
    atomic_write(folder / NAME, json.dumps({"format": FORMAT} | made | record).encode())


def read(folder: Path) -> dict | None:
    """The record of the pass in `folder`; None where it has none that can be read: a pass from
    before it was kept, or a file that is not one."""
    path = folder / NAME
    try:
        if path.stat().st_size > _MOST_BYTES:
            return None
        found = json.loads(path.read_bytes())
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(found, dict) or type(found.get("format")) is not int or found["format"] < 1:
        return None
    return found


_noting: dict[str, threading.Lock] = {}
_noting_lock = threading.Lock()


def _record_lock(folder: Path) -> threading.Lock:
    """One per record: each note reads the file, changes it and writes it back."""
    with _noting_lock:
        return _noting.setdefault(str(folder / NAME), threading.Lock())


def note_scale(project: Project, rec_id: str) -> None:
    """A distance given after the pass changes the size it is shown at, so the record follows."""
    if (folder := project.reconstruction(rec_id)) is not None:
        with _record_lock(folder):
            _note_scale(project, rec_id, folder)


def _note_scale(project: Project, rec_id: str, folder: Path) -> None:
    if (found := read(folder)) is None:
        return
    keys = ("a", "b", "distance_m", "sigma_m", "typed", "note", "frame")
    references = [{k: r.get(k) for k in keys} for r in measure.references(project, rec_id)]
    found["scale"] = _dict(found.get("scale")) | {
        "trust": measure.trust(project, rec_id),
        "references": references,
    }
    try:
        atomic_write(folder / NAME, json.dumps(found).encode())
    except OSError:  # the catalog has the reference; the record is behind
        log.warning("the record of %s was not updated", rec_id, exc_info=True)


def note_bars(project: Project, rec_id: str, bars: dict | None) -> None:
    """The scale bars given to the project and what they say of the pass (ADR-0051); None where
    there are none."""
    if (folder := project.reconstruction(rec_id)) is None:
        return
    with _record_lock(folder):
        if (found := read(folder)) is None:
            return
        said = {k: v for k, v in _dict(found.get("scale")).items() if k != "bars"}
        found["scale"] = said if bars is None else said | {"bars": bars}
        try:
            atomic_write(folder / NAME, json.dumps(found).encode())
        except OSError:  # the bars are kept; the record is behind
            log.warning("the record of %s was not updated", rec_id, exc_info=True)


def note_points(project: Project, rec_id: str, points: dict | None) -> None:
    """What places the pass now (ADR-0049); None where the points do not."""
    if (folder := project.reconstruction(rec_id)) is not None:
        with _record_lock(folder):
            _note_points(rec_id, folder, points)


def _note_points(rec_id: str, folder: Path, points: dict | None) -> None:
    if (found := read(folder)) is None:
        return
    said = _dict(found.get("scale"))
    if points == said.get("points"):
        return
    said = {k: v for k, v in said.items() if k != "points"}
    found["scale"] = said if points is None else said | {"points": points}
    try:
        atomic_write(folder / NAME, json.dumps(found).encode())
    except OSError:  # the catalog has the roles; the record is behind
        log.warning("the record of %s was not updated", rec_id, exc_info=True)
