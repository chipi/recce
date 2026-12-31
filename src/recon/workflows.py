"""Workflows: the step catalogue, the system set, and a person's own under the projects folder.

A workflow holds only the steps that differ from the catalogue's defaults; `resolve` gives every
step. The catalogue is fixed by the engine, and a setting is listed only when something honours it,
or, for the develop step, when the next build does.
"""

import copy
import json
import re
import threading
from collections.abc import Callable, Iterable
from pathlib import Path

from recon import develop, limits
from recon.project.store import Project, atomic_write, new_id, now_iso
from recon.stages import SIFT_SETTINGS
from recon.video import VIDEO_SUFFIXES

MAX_NAME_CHARS = 200
MAX_DESCRIPTION_CHARS = 2000
MAX_TEXT_CHARS = 200
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_AS_IT_WAS = object()
# The long sides a pass's copies may be reduced to: the preview's, the default from photographs
# alone, and 1.5 and 2 times that. "full" is the photographs' own, resolved when a pass starts.
FULL_SIZE = "full"
WORKING_SIZES = ["1600", "3200", "4800", "6400", FULL_SIZE]

PHASES = [
    {"id": pid, "name": pid.capitalize()}
    for pid in ("input", "prepare", "geometry", "products", "colour", "deliver")
]


def _step(phase, sid, name, sub, kind, runs_on, stage=None, built=True, on=False, settings=()):
    public = {
        "id": sid,
        "phase": phase,
        "name": name,
        "sub": sub,
        "kind": kind,
        "runs_on": runs_on,
        "stage": stage,
        "built": built,
        "settings": list(settings),
    }
    return public, kind == "always" or on


# One setting: a preset is a look. What geometry reads is never a workflow's choice.
_DEVELOP = (
    {"key": "look", "label": "Look", "type": "choice", "choices": list(develop.PRESETS),
     "default": None},
)  # fmt: skip
_PAIRS = (
    {"key": "pairs", "label": "Pairs", "type": "choice", "choices": ["auto"], "default": "auto"},
    {
        "key": "sift",
        "label": "Feature search",
        "type": "choice",
        "choices": list(SIFT_SETTINGS),
        "default": "standard",
    },
    # Nothing: 3,200 px from photographs alone and 1,600 px with depth.
    {
        "key": "working_size",
        "label": "Working size",
        "type": "choice",
        "choices": WORKING_SIZES,
        "default": None,
    },
    # What the photographs' files cannot say: the port of a housing under water, and the kind of
    # lens. Nothing is sent where a workflow has no say.
    {
        "key": "port",
        "label": "Housing port",
        "type": "choice",
        "choices": ["flat", "dome", "unknown"],
        "default": None,
    },
    {
        "key": "lens",
        "label": "Lens",
        "type": "choice",
        "choices": ["auto", "normal", "fisheye"],
        "default": None,
    },
)
_CONFIDENCE = (
    {"key": "min_confidence", "label": "Lowest depth confidence", "type": "number", "default": 1},
)
# ARKit's depth confidence: low, medium, high.
_DENSE = (
    {"key": "resolution_level", "label": "Halvings before densifying", "type": "number",
     "default": 1},
    # Cuts the dense mesh to the volume the cameras look at: for an object, not for a place
    # (ADR-0027). Off in every shipped workflow: none of them says what its subject is.
    {"key": "crop_to_subject", "label": "Crop to the subject", "type": "choice",
     "choices": ["off", "on"], "default": "off"},
)  # fmt: skip
_FRAMES = (
    {"key": "frames_per_second", "label": "Frames a second", "type": "number", "default": 2},
    {"key": "max_frames", "label": "Most frames from one video", "type": "number",
     "default": 1500},
)  # fmt: skip
_SPLAT_SETTINGS = (
    {"key": "splat_resolution", "label": "Training size, pixels", "type": "number",
     "default": 1920},
    {"key": "splat_steps", "label": "Training steps", "type": "number", "default": 15000},
)  # fmt: skip
# The stages' own ranges (recon.stages): a workflow that passes here is not refused there.
_RANGES = {
    "min_confidence": (0, 2),
    "resolution_level": (0, 6),
    "splat_resolution": (640, 4096),
    "splat_steps": (1000, 100000),
    # A range given as decimals takes a decimal.
    "frames_per_second": (0.2, 10.0),
    "max_frames": (10, limits.VIDEO_FRAMES),
}

_STEPS = [
    _step("input", "photos", "Photographs", "Stills from a camera or card", "always", "studio"),
    _step("input", "video", "Video", "Clips to take frames from", "optional", "studio"),
    _step("input", "phone", "Phone capture", "Photographs with depth and pose", "optional",
          "phone"),
    _step("prepare", "develop", "Develop RAW", "Colour from the originals", "optional", "studio",
          settings=_DEVELOP),
    _step("prepare", "frames", "Extract frames", "Sharp stills from video", "optional", "studio",
          settings=_FRAMES),
    _step("prepare", "groups", "Group by light", "One setting per kind of light", "always",
          "studio"),
    _step("geometry", "preview", "Live preview", "Cameras and gaps as photographs arrive",
          "optional", "studio", on=True),
    _step("geometry", "sfm", "Cameras and matching", "Where each photograph was taken", "always",
          "node", "sfm/colmap", settings=_PAIRS),
    _step("geometry", "scale", "Scale and references", "Size from markers and bars",
          "optional", "node", on=True),
    _step("products", "fused", "Fused mesh", "Surface from the depth maps", "optional", "node",
          "mesh/tsdf", on=True, settings=_CONFIDENCE),
    _step("products", "dense", "Dense mesh", "Mesh and point cloud from the photographs",
          "optional", "node", "mesh/openmvs", settings=_DENSE),
    _step("products", "splat", "Splat", "Gaussian splat for viewing", "optional", "node",
          "splat/brush", settings=_SPLAT_SETTINGS),
    _step("colour", "texture", "Texture", "Photographs painted on the mesh", "optional", "node",
          "mesh/textured", on=True),
    _step("colour", "range", "Colour by range", "Colour corrected for distance", "optional", "node",
          built=False),
    _step("deliver", "sheet", "Datasheet", "What is known and what is not", "always", "node",
          "datasheet/full"),
    _step("deliver", "share", "Share link", "A page anyone with the link opens", "optional",
          "studio", on=True),
    _step("deliver", "print", "Print and export", "Files for other tools and printers",
          "optional", "studio", on=True),
]  # fmt: skip

_BY_ID = {public["id"]: public for public, _ in _STEPS}
_ON = {public["id"]: on for public, on in _STEPS}


class WorkflowError(ValueError):
    """The workflow, or the request about it, does not fit the catalogue."""


class UnknownWorkflowError(WorkflowError):
    """No workflow, or no version of one, by that id."""


class SystemWorkflowError(WorkflowError):
    """A system workflow is never changed or deleted."""


def catalogue(presets: Iterable[str] = ()) -> dict:
    """The phases and steps; a person's `presets` join the develop step's choices."""
    out = copy.deepcopy({"phases": PHASES, "steps": [public for public, _ in _STEPS]})
    for step in out["steps"]:
        for setting in step["settings"]:
            if setting["type"] == "number":
                setting["min"], setting["max"] = _RANGES[setting["key"]]
        if step["id"] == "develop":
            for setting in step["settings"]:
                setting["choices"] += presets
    return out


def _value(sid: str, setting: dict, value: object) -> object:
    key, kind = setting["key"], setting["type"]
    where = f"{sid}.{key}"
    if key == "lens" and value == "wide":  # saved before the setting had `fisheye`
        value = "fisheye"
    if value is None and setting["default"] is None:
        return None
    # A develop preset's name is checked where a workflow is written, so that one deleted since
    # leaves the workflow readable.
    if kind == "choice" and sid != "develop":
        if value not in setting["choices"]:
            raise WorkflowError(f"{where} must be one of {setting['choices']}")
    elif kind == "number":
        low, high = _RANGES[key]
        decimal = isinstance(low, float)
        if type(value) not in ((int, float) if decimal else (int,)) or not low <= value <= high:
            kind_of = "number" if decimal else "whole number"
            raise WorkflowError(f"{where} must be a {kind_of} from {low:g} to {high}")
    elif not isinstance(value, str) or not value or len(value) > MAX_TEXT_CHARS:
        raise WorkflowError(f"{where} must be text of 1 to {MAX_TEXT_CHARS} characters")
    return value


def _nodes(step: dict, nodes: object) -> list[str] | None:
    if nodes is None:
        return None
    if step["stage"] is None:
        raise WorkflowError(f"{step['id']} has no stage of its own on a node: nodes must be null")
    if (
        not isinstance(nodes, list)
        or not nodes
        or not all(isinstance(n, str) and n.strip() and len(n) <= MAX_TEXT_CHARS for n in nodes)
    ):
        raise WorkflowError(f"{step['id']}.nodes must be null or a list of node names")
    return list(dict.fromkeys(nodes))


def _resolved(sid: str, given: object) -> dict:
    step = _BY_ID[sid]
    if not isinstance(given, dict):
        raise WorkflowError(f"step {sid} must be an object")
    if unknown := sorted(set(given) - {"on", "settings", "nodes"}):
        raise WorkflowError(f"step {sid}: unknown field {unknown}")
    on = given.get("on", _ON[sid])
    if not isinstance(on, bool):
        raise WorkflowError(f"{sid}.on must be true or false")
    if step["kind"] == "always" and not on:
        raise WorkflowError(f"{sid} is mandatory and cannot be switched off")
    if step["kind"] == "optional" and on and not step["built"]:
        raise WorkflowError(f"{sid} is not built yet and cannot be switched on")
    settings = given.get("settings", {})
    if not isinstance(settings, dict):
        raise WorkflowError(f"{sid}.settings must be an object")
    if sid == "develop" and "preset" in settings:
        # Workflows written while the step had a preset beside its look: the preset was the look.
        settings = dict(settings)
        old = settings.pop("preset")
        if old not in (None, "neutral") and settings.get("look") is None:
            settings["look"] = old
    known = {s["key"]: s for s in step["settings"]}
    if unknown := sorted(set(settings) - set(known)):
        raise WorkflowError(f"step {sid}: unknown setting {unknown}")
    filled = {
        key: _value(sid, s, settings[key]) if key in settings else s["default"]
        for key, s in known.items()
    }
    return {"on": on, "settings": filled, "nodes": _nodes(step, given.get("nodes"))}


def resolve(workflow: dict) -> dict:
    """Every step of the catalogue with `on`, `settings` (defaults filled) and `nodes`."""
    steps = workflow.get("steps", {})
    if not isinstance(steps, dict):
        raise WorkflowError("steps must be an object")
    if unknown := sorted(set(steps) - set(_BY_ID)):
        raise WorkflowError(f"unknown step {unknown}")
    return {sid: _resolved(sid, steps.get(sid, {})) for sid in _BY_ID}


def _differences(steps: dict, presets: Iterable[str] = ()) -> dict:
    """What of a workflow's steps differs from the catalogue's defaults, checked."""
    defaults = resolve({})
    out = {}
    resolved = resolve({"steps": steps})
    known = {*develop.PRESETS, *presets}
    for key, value in resolved["develop"]["settings"].items():
        if value is not None and value not in known:
            raise WorkflowError(f"develop.{key}: there is no preset {value}")
    for sid, step in resolved.items():
        base = defaults[sid]
        diff: dict = {}
        if step["on"] != base["on"]:
            diff["on"] = step["on"]
        if changed := {k: v for k, v in step["settings"].items() if v != base["settings"][k]}:
            diff["settings"] = changed
        if step["nodes"] is not None:
            diff["nodes"] = step["nodes"]
        if diff:
            out[sid] = diff
    return out


def _system(wid: str, name: str, description: str, **steps: dict) -> dict:
    return {
        "id": wid,
        "name": name,
        "system": True,
        "version": 1,
        "description": description,
        "based_on": None,
        "steps": _differences(steps),
    }


# Photographs without depth: the surface comes from the dense mesh, and there is no live preview
# (it needs the phone's poses).
_NO_DEPTH = {
    "preview": {"on": False},
    "fused": {"on": False},
    "texture": {"on": False},
    "dense": {"on": True},
}
_SPLAT = {"splat": {"on": True}}
_VIDEO_STEPS = {"video": {"on": True}, "frames": {"on": True}}


def _camera(**settings: str) -> dict:
    return {"sfm": {"settings": settings}}


def _develop(**settings: str) -> dict:
    return {"develop": {"on": True, "settings": settings}}


SYSTEM_WORKFLOWS = [
    _system("iphone", "iPhone with LiDAR", "Photographs with depth and pose from the phone.",
            phone={"on": True}),
    _system("camera", "Camera photographs", "JPEG or HEIC stills from any camera.", **_NO_DEPTH),
    _system("action", "Action camera", "Wide-angle stills from an action camera.",
            **_NO_DEPTH, **_SPLAT, **_VIDEO_STEPS, **_camera(lens="auto")),
    _system("dslr", "DSLR RAW", "RAW from a DSLR or mirrorless camera.", **_NO_DEPTH, **_SPLAT,
            **_develop()),
    _system("uw-dslr", "Underwater DSLR", "RAW from a housed camera, with strobes or lights.",
            **_NO_DEPTH, **_SPLAT, **_develop(look="underwater-lights"),
            **_camera(port="unknown")),
    _system("uw-action", "Underwater action camera", "An action camera under water.",
            **_NO_DEPTH, **_SPLAT, **_develop(look="underwater-lights"), **_VIDEO_STEPS,
            **_camera(port="unknown", lens="auto")),
    _system("drone", "Drone", "Aerial photographs.", **_NO_DEPTH),
    _system("cameras", "Cameras only",
            "Camera positions and sparse points; products are added from the pass.",
            **{**_NO_DEPTH, "dense": {"on": False}}),
]  # fmt: skip
_SYSTEM = {w["id"]: w for w in SYSTEM_WORKFLOWS}


def products_and_targets(resolved: dict) -> tuple[list[str], dict[str, list[str]]]:
    """The products a server job asks for, and the nodes named for each stage."""
    on = {sid for sid, step in resolved.items() if step["on"]}
    wanted = (("mesh_textured", {"fused", "texture"}), ("mesh_dense", {"dense"}),
              ("splat", {"splat"}))  # fmt: skip
    products = [name for name, needs in wanted if needs <= on]
    if "fused" in on and "texture" not in on:
        products.insert(0, "mesh")  # the fused mesh without its texture
    targets = {
        _BY_ID[sid]["stage"]: list(step["nodes"])
        for sid, step in resolved.items()
        if step["on"] and step["nodes"]
    }
    return products, targets


def video_settings(workflow: dict | None) -> tuple[dict, bool]:
    """How a video's frames are chosen under this workflow, and whether these are the defaults
    for want of its Extract frames step: a video is taken either way."""
    if workflow is not None:
        step = resolve(workflow)["frames"]
        if step["on"]:
            return dict(step["settings"]), False
    return {s["key"]: s["default"] for s in _FRAMES}, True


# A camera's .insv is not read yet, and is a video all the same.
_VIDEO = VIDEO_SUFFIXES | {".insv"}


def suggest(files: list, captured: bool = False) -> dict:
    """The system workflow for what arrived, by the files' names and whether the phone's app sent
    depth or poses with them; and why, for the person to read."""
    suffixes = [Path(f).suffix.lower() for f in files]
    if captured:
        return {"id": "iphone", "reason": "they came from the phone with depth or positions"}
    if suffixes and all(s in _VIDEO for s in suffixes):
        return {"id": "action", "reason": "they are all videos"}
    if suffixes and all(s in develop.RAW_SUFFIXES for s in suffixes):
        return {"id": "dslr", "reason": "they are all RAW files"}
    if any(s in _VIDEO or s in develop.RAW_SUFFIXES for s in suffixes):
        return {"id": "camera", "reason": "they are a mixture of files"}
    return {"id": "camera", "reason": "they are photographs from a camera"}


def _text(value: object, what: str, limit: int, empty: bool = False) -> str:
    if not isinstance(value, str) or len(value.strip()) > limit or not (empty or value.strip()):
        raise WorkflowError(f"{what} must be {0 if empty else 1} to {limit} characters")
    return value.strip()


class WorkflowStore:
    """System workflows from the package, a person's from `workflows/` in the Studio's home, every
    version."""

    def __init__(self, home: Path, presets: Callable[[], Iterable[str]] = tuple) -> None:
        self.folder = home / "workflows"
        self._presets = presets  # a person's develop presets, beside the system ones
        self._lock = threading.RLock()

    def _path(self, wid: str) -> Path:
        return self.folder / f"{wid}.json"

    def _history(self, wid: str) -> list[dict]:
        if wid in _SYSTEM:
            return [copy.deepcopy(_SYSTEM[wid])]
        if not isinstance(wid, str) or not _ID.fullmatch(wid):
            raise UnknownWorkflowError(f"no workflow {wid}")
        try:
            versions = json.loads(self._path(wid).read_text())["versions"]
            for version in versions:  # saved before the lens setting had `fisheye`
                camera = version.get("steps", {}).get("sfm", {}).get("settings", {})
                if camera.get("lens") == "wide":
                    camera["lens"] = "fisheye"
        except FileNotFoundError:
            raise UnknownWorkflowError(f"no workflow {wid}") from None
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise UnknownWorkflowError(f"the workflow {wid} cannot be read") from exc
        return [{"id": wid, "system": False, **v} for v in versions]

    def get(self, wid: str, version: int | None = None) -> dict:
        history = self._history(wid)
        if version is None:
            return history[-1]
        for doc in history:
            if doc["version"] == version:
                return doc
        raise UnknownWorkflowError(f"workflow {wid} has no version {version}")

    def versions(self, wid: str) -> list[int]:
        return [d["version"] for d in self._history(wid)]

    def latest(self) -> list[dict]:
        """The latest version of each: the system set, then a person's by name."""
        own = []
        for path in self.folder.glob("*.json"):
            try:
                own.append(self.get(path.stem))
            except (OSError, ValueError, KeyError, TypeError):
                continue  # a damaged file hides one workflow, it does not fail the listing
        own.sort(key=lambda w: (w["name"].lower(), w["id"]))
        return [copy.deepcopy(w) for w in SYSTEM_WORKFLOWS] + own

    def _write(self, wid: str, history: list[dict]) -> None:
        versions = [{k: v for k, v in d.items() if k not in ("id", "system")} for d in history]
        doc = {"id": wid, "versions": versions}
        atomic_write(self._path(wid), json.dumps(doc, indent=2).encode())

    def _fresh_id(self, name: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-")
        while True:
            wid = new_id(slug or "workflow")
            if wid not in _SYSTEM and not self._path(wid).exists():
                return wid

    def _new(
        self,
        wid: str,
        name: str,
        description: str,
        based_on,
        steps: dict,
        server: str | None = None,
    ) -> dict:
        first = {
            "version": 1,
            "name": name,
            "description": description,
            "based_on": based_on,
            "steps": steps,
            "server": server,
            "saved_at": now_iso(),
        }
        self._write(wid, [first])
        return self.get(wid)

    def create(self, name: str, source: dict | None = None) -> dict:
        """A new workflow from the defaults, or a duplicate of `source`: {id, version?}."""
        name = _text(name, "name", MAX_NAME_CHARS)
        with self._lock:
            description, based_on, steps, server = "", None, {}, None
            if source is not None:
                of = self.get(source["id"], source.get("version"))
                description, steps, server = of["description"], of["steps"], of.get("server")
                based_on = {"id": of["id"], "version": of["version"]}
            wid = self._fresh_id(name)
            return self._new(wid, name, description, based_on, steps, server)

    def save(
        self,
        wid: str,
        steps: dict,
        name: str | None = None,
        description: str | None = None,
        server: object = _AS_IT_WAS,
    ) -> dict:
        """A new version, unless nothing changes. `server` is the id of one of this Studio's
        servers, None for its default."""
        if wid in _SYSTEM:
            raise SystemWorkflowError("a system workflow cannot be changed: duplicate it")
        with self._lock:
            history = self._history(wid)
            last = history[-1]
            changed = {
                "name": last["name"] if name is None else _text(name, "name", MAX_NAME_CHARS),
                "description": last["description"]
                if description is None
                else _text(description, "description", MAX_DESCRIPTION_CHARS, empty=True),
                "steps": _differences(steps, self._presets()),
                "server": last.get("server") if server is _AS_IT_WAS else server,
            }
            if all(last.get(k) == v for k, v in changed.items()):
                return last
            new = {**last, **changed, "version": last["version"] + 1, "saved_at": now_iso()}
            self._write(wid, [*history, new])
            return self.get(wid)

    def delete(self, wid: str) -> None:
        if wid in _SYSTEM:
            raise SystemWorkflowError("a system workflow cannot be deleted")
        with self._lock:
            self._history(wid)
            self._path(wid).unlink()

    def export(self, wid: str, version: int | None = None) -> dict:
        doc = self.get(wid, version)
        keys = ("id", "name", "system", "version", "description", "based_on", "steps")
        return {k: doc[k] for k in keys}

    def restore(self, doc: object) -> bool:
        """A workflow of a backup, with its id and every version; False when this Studio has
        that id already, or the document is not one."""
        if not isinstance(doc, dict) or not isinstance(doc.get("versions"), list):
            return False
        wid = doc.get("id")
        if not isinstance(wid, str) or not _ID.fullmatch(wid) or wid in _SYSTEM:
            return False
        try:
            history = [
                {
                    "version": int(v["version"]),
                    "name": _text(v.get("name"), "name", MAX_NAME_CHARS),
                    "description": _text(
                        v.get("description") or "",
                        "description",
                        MAX_DESCRIPTION_CHARS,
                        empty=True,
                    ),
                    "based_on": v.get("based_on") if isinstance(v.get("based_on"), dict) else None,
                    "steps": _differences(v["steps"], self._presets()),
                    "server": None,
                    "saved_at": str(v.get("saved_at") or now_iso())[:40],
                }
                for v in doc["versions"]
            ]
        except (ValueError, KeyError, TypeError, AttributeError):
            return False
        with self._lock:
            if not history or self._path(wid).exists():
                return False
            self._write(wid, history)
        return True

    def import_document(self, doc: object) -> dict:
        """An exported file as a person's workflow: its id when that is free, else a new one."""
        if not isinstance(doc, dict) or not isinstance(doc.get("steps"), dict):
            raise WorkflowError("not a Recce workflow: it needs a name and steps")
        name = _text(doc.get("name"), "name", MAX_NAME_CHARS)
        description = _text(
            doc.get("description") or "", "description", MAX_DESCRIPTION_CHARS, empty=True
        )
        steps = _differences(doc["steps"], self._presets())
        based_on = doc.get("based_on")
        if not (
            isinstance(based_on, dict)
            and isinstance(based_on.get("id"), str)
            and type(based_on.get("version")) is int
        ):
            based_on = None
        with self._lock:
            wid = doc.get("id")
            if not (isinstance(wid, str) and _ID.fullmatch(wid)) or (
                wid in _SYSTEM or self._path(wid).exists()
            ):
                wid = self._fresh_id(name)
            return self._new(wid, name, description, based_on, steps)


def choose_first(
    project: Project,
    workflows: WorkflowStore,
    files: list,
    captured: bool = False,
    named: dict | None = None,
) -> dict | None:
    """Settle a project that has no workflow yet, as its first photographs arrive: `named` is what
    a person said of them, and else the files decide. What to tell when the files did; None when a
    person did, or the project has its workflow already."""
    if project.workflow is not None:
        return None
    if named:
        if project.choose_workflow(named):
            project.log(f"workflow: {named['id']} version {named['version']}, named by an import")
        return None
    found = suggest(files, captured)
    doc = workflows.get(found["id"])
    if not project.choose_workflow({"id": doc["id"], "version": doc["version"]}):
        return None
    said = f"workflow: {doc['id']} version {doc['version']}, chosen because {found['reason']}"
    project.log(said)
    return {"id": doc["id"], "name": doc["name"], "why": found["reason"]}
