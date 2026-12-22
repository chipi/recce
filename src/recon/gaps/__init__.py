"""Gap rules `gaps-1` for the preview: `photo_not_joined`, `few_photos`, `thin_angle`.

The thresholds are placeholders until RC-P3 measures them; they are stated in the output
(`ruleset`, each gap's `close_when`) so a reader never has to guess them.

- `photo_not_joined` (scope photo): a photograph outside the model after the run ended, or after
  `HOLD_GRACE` newer photographs tried to join it. Severity major.
- `thin_angle` (scope region): the sparse points are binned in a cubic grid of cell side
  `extent / GRID_CELLS`, where `extent` is the diagonal of the 5th-95th percentile box of all
  points. A cell with at least `CELL_MIN_POINTS` points whose median widest ray angle is under
  `THIN_ANGLE_DEG` is thin; connected thin cells form one gap, a sphere around them. Severity
  major below half the threshold, else minor.
- `few_photos` (scope region): the same cells, where the median number of observing photographs
  is at most `FEW_PHOTOS_MAX_OBS`. Severity minor.
- A model of fewer than `MIN_PHOTOS` registered photographs gets one `few_photos` gap of scope
  reconstruction: the preview cannot judge regions from so little.

Gap ids are allocated per session and kept while a later list still has a gap of the same kind
overlapping the same region (or the same photograph); an id is never reused.
"""

import hashlib
import json
from datetime import UTC, datetime

import numpy as np
from scipy import ndimage

from recon import model as mv
from recon.quality import frame_id

GAP_LIST_VERSION = 1
RULESET = "gaps-1"
THIN_ANGLE_DEG = 15.0
FEW_PHOTOS_MAX_OBS = 2
CELL_MIN_POINTS = 20
GRID_CELLS = 8
MIN_PHOTOS = 3
HOLD_GRACE = 3


class GapTracker:
    """Hands out stable gap ids across recomputations and remembers which run found a gap.

    A gap that a run's final list no longer has is `closed` by that run, unless the same run
    found it: a gap that appears and vanishes inside one run was never reported, so it is dropped.
    """

    def __init__(self) -> None:
        self._next = 1
        self._known: list[dict] = []
        self.first_seen: dict[str, str] = {}
        self.current_run: str | None = None

    def begin(self, run_id: str | None) -> None:
        self.current_run = run_id
        for k in self._known:
            k["claimed"] = False

    def assign(self, kind: str, centre: np.ndarray | None, radius: float, photo: str | None) -> str:
        best, best_d = None, None
        for k in self._known:
            if k["kind"] != kind or k["photo"] != photo or k["claimed"] or k["closed_in_run"]:
                continue
            if photo is not None:
                best = k
                break
            d = float(np.linalg.norm(k["centre"] - centre))
            if d <= k["radius"] + radius and (best_d is None or d < best_d):
                best, best_d = k, d
        if best is None:
            best = {
                "id": f"gap-{self._next:04d}",
                "kind": kind,
                "photo": photo,
                "found_in_run": self.current_run,
                "closed_in_run": None,
                "last": None,
            }
            self._next += 1
            self._known.append(best)
            self.first_seen[best["id"]] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        best["centre"], best["radius"], best["claimed"] = centre, radius, True
        return best["id"]

    def remember(self, gap: dict) -> None:
        entry = next(k for k in self._known if k["id"] == gap["id"])
        gap["found_in_run"] = entry["found_in_run"]
        gap["closed_in_run"] = None
        entry["last"] = gap

    def finalise(self, run_id: str) -> None:
        """Close the gaps the latest `build_gaps` did not find again; call it at a run's end."""
        kept = []
        for k in self._known:
            if k["claimed"] or k["closed_in_run"]:
                kept.append(k)
            elif k["found_in_run"] != run_id and k["last"] is not None:
                k["closed_in_run"] = run_id
                k["last"] = {
                    **k["last"],
                    "status": {**k["last"]["status"], "state": "closed"},
                    "closed_in_run": run_id,
                }
                kept.append(k)
        self._known = kept

    def closed(self) -> list[dict]:
        return [k["last"] for k in self._known if k["closed_in_run"]]


def _status(tracker: GapTracker, gap_id: str) -> dict:
    return {
        "state": "open",
        "since": tracker.first_seen[gap_id],
        "claims": [],
        "attempts": 0,
        "matched_from": None,
    }


def _severity(level: str, score: float, basis: str) -> dict:
    return {"level": level, "score": round(score, 2), "basis": basis}


def _cells(table: mv.PointTable) -> tuple[np.ndarray, np.ndarray]:
    lo, hi = np.percentile(table.xyz, [5, 95], axis=0)
    extent = float(np.linalg.norm(hi - lo)) or 1.0
    side = extent / GRID_CELLS
    idx = np.floor((table.xyz - table.xyz.min(axis=0)) / side).astype(int)
    return idx, np.array([side])


def _clusters(table: mv.PointTable, flag_of_cell) -> list[np.ndarray]:
    """Point-index arrays, one per connected group of cells that `flag_of_cell` marks."""
    if len(table.xyz) == 0:
        return []
    idx, _ = _cells(table)
    shape = tuple(idx.max(axis=0) + 1)
    cell_points: dict[tuple, list[int]] = {}
    for i, c in enumerate(map(tuple, idx)):
        cell_points.setdefault(c, []).append(i)
    marked = np.zeros(shape, dtype=bool)
    for c, pts in cell_points.items():
        if len(pts) >= CELL_MIN_POINTS and flag_of_cell(np.array(pts)):
            marked[c] = True
    labels, _n = ndimage.label(marked, structure=np.ones((3, 3, 3)))
    groups: dict[int, list[int]] = {}
    for c, pts in cell_points.items():
        if labels[c]:
            groups.setdefault(int(labels[c]), []).extend(pts)
    return [np.array(v) for v in groups.values()]


def _sphere(table: mv.PointTable, pts: np.ndarray, units: str) -> tuple[dict, np.ndarray, float]:
    xyz = table.xyz[pts]
    centre = xyz.mean(axis=0)
    radius = float(np.percentile(np.linalg.norm(xyz - centre, axis=1), 90))
    region = {
        "shape": "sphere",
        "centre": [round(float(v), 4) for v in centre],
        "radius": round(radius, 4),
        "units": units,
    }
    return region, centre, radius


def _photos_of(table: mv.PointTable, pts: np.ndarray, inp: mv.Inputs) -> dict:
    """Photo ids and run ids of the photographs that see these points."""
    by_image = {inp.image_ids[p.uid]: p for p in inp.photos}
    seen = {by_image[i] for q in pts for i in table.images[q] if i in by_image}
    return {
        "photos": sorted(p.photo_id for p in seen),
        "runs": sorted({p.run_id for p in seen}),
    }


def _thin_gaps(inp: mv.Inputs, table: mv.PointTable, tracker: GapTracker) -> list[dict]:
    out = []

    def thin(pts: np.ndarray) -> bool:
        return float(np.median(table.angle_deg[pts])) < THIN_ANGLE_DEG

    for pts in _clusters(table, thin):
        region, centre, radius = _sphere(table, pts, inp.units)
        median = float(np.median(table.angle_deg[pts]))
        gid = tracker.assign("thin_angle", centre, radius, None)
        level = "major" if median < THIN_ANGLE_DEG / 2 else "minor"
        out.append(
            {
                "id": gid,
                "kind": "thin_angle",
                "scope": "region",
                "status": _status(tracker, gid),
                "severity": _severity(
                    level,
                    1 - median / THIN_ANGLE_DEG,
                    f"median_angle_deg {median:.1f} < {THIN_ANGLE_DEG:g}",
                ),
                "region": region,
                "evidence": {
                    "points": len(pts),
                    **_photos_of(table, pts, inp),
                    "triangulation_angle_deg": {
                        "median": round(median, 1),
                        "p10": round(float(np.percentile(table.angle_deg[pts], 10)), 1),
                        "p90": round(float(np.percentile(table.angle_deg[pts], 90)), 1),
                    },
                },
                "close_when": {
                    "median_angle_deg_min": THIN_ANGLE_DEG,
                    "points_min": CELL_MIN_POINTS,
                },
                "viewpoints": [],
                "landmark": None,
                "text": {
                    "title": "This part is seen from a narrow range of directions",
                    "instruction": "Move to the side; take 3 photographs of it, 10 degrees apart.",
                    "why": "Rays from the existing photographs are nearly parallel, so depth is "
                    "uncertain.",
                },
                "hints": {
                    "baseline_deg": {"min": 10, "target": 20},
                    "photos": {"min": 3, "target": 5},
                },
            }
        )
    return out


def _few_gaps(inp: mv.Inputs, table: mv.PointTable, tracker: GapTracker) -> list[dict]:
    out = []

    def few(pts: np.ndarray) -> bool:
        return float(np.median(table.n_obs[pts])) <= FEW_PHOTOS_MAX_OBS

    for pts in _clusters(table, few):
        region, centre, radius = _sphere(table, pts, inp.units)
        gid = tracker.assign("few_photos", centre, radius, None)
        med = float(np.median(table.n_obs[pts]))
        out.append(
            {
                "id": gid,
                "kind": "few_photos",
                "scope": "region",
                "status": _status(tracker, gid),
                "severity": _severity("minor", 0.4, f"{len(pts)} points seen by {med:g} photos"),
                "region": region,
                "evidence": {
                    "points": len(pts),
                    **_photos_of(table, pts, inp),
                    "observations_per_point": {"median": med},
                },
                "close_when": {"observations_per_point_median_min": FEW_PHOTOS_MAX_OBS + 1},
                "viewpoints": [],
                "landmark": None,
                "text": {
                    "title": "This part is seen by two photographs only",
                    "instruction": "Take 2 more photographs of it from nearby.",
                    "why": "A point seen by two photographs cannot be checked against a third.",
                },
                "hints": {"photos": {"min": 2, "target": 3}},
            }
        )
    return out


def _ids_of(inp: mv.Inputs, uids: list[str]) -> list[str]:
    wanted = set(uids)
    return [p.photo_id for p in inp.photos if p.uid in wanted]


def _few_total_gap(inp: mv.Inputs, tracker: GapTracker, registered: int) -> list[dict]:
    if registered >= MIN_PHOTOS or not inp.photos:
        return []
    gid = tracker.assign("few_photos", None, 0.0, "<reconstruction>")
    return [
        {
            "id": gid,
            "kind": "few_photos",
            "scope": "reconstruction",
            "status": _status(tracker, gid),
            "severity": _severity(
                "info", 0.2, f"{registered} registered photographs < {MIN_PHOTOS}"
            ),
            "region": None,
            "evidence": {"registered": registered, "photos": _ids_of(inp, inp.registered_uids())},
            "close_when": {"registered_photos_min": MIN_PHOTOS},
            "viewpoints": [],
            "landmark": None,
            "text": {
                "title": "Too few photographs to judge the model",
                "instruction": "Keep going: take photographs that overlap the ones you have.",
                "why": "Regions are judged from three or more registered photographs.",
            },
            "hints": {"photos": {"min": MIN_PHOTOS, "target": 10}},
        }
    ]


def _unjoined_severity(p) -> dict:
    if p.prior_usable:
        return _severity("minor", 0.3, "image not registered; placed by its prior pose")
    return _severity("major", 0.7, "image not registered; location unknown")


def _unjoined_gaps(inp: mv.Inputs, tracker: GapTracker) -> list[dict]:
    out = []
    joined = set(inp.registered_uids())
    for p in inp.photos:
        entry = inp.held.get(p.uid)
        if p.uid in joined or entry is None:
            continue
        since = len(inp.photos) - entry["since"]
        if not inp.ended and since < HOLD_GRACE:
            continue
        why = mv.not_joined_reason(
            inp.db_path, inp.image_ids, p.uid, {inp.image_ids[q] for q in joined}
        )
        gid = tracker.assign("photo_not_joined", None, 0.0, p.uid)
        prior = None
        if p.pose is not None:
            prior = {"position": [round(v, 4) for v in p.pose.centre], "source": p.pose_source}
        out.append(
            {
                "id": gid,
                "kind": "photo_not_joined",
                "scope": "photo",
                "status": _status(tracker, gid),
                "severity": _unjoined_severity(p),
                "region": None,
                "evidence": {
                    "photo": {"id": p.photo_id, "run_id": p.run_id, "sha256": p.sha256},
                    "solver": why,
                    "prior_pose": prior,
                },
                "close_when": {"photo_registered": True},
                "viewpoints": [],
                "landmark": None,
                "text": {
                    "title": f"{p.photo_id} did not join the model",
                    "instruction": "Retake it from the same place with a neighbouring view: two "
                    "photographs that overlap it by half.",
                    "why": f"Reason: {why['reason_code']}, {why['best_inliers']} matches at best).",
                },
                "hints": {
                    "photos": {"min": 2, "target": 3},
                    "overlap_min": 0.5,
                    "retake_of": p.photo_id,
                },
            }
        )
    return out


def build_gaps(
    inp: mv.Inputs, tracker: GapTracker, reconstruction_id: str, current_run: str | None
) -> dict:
    """The gap list of the model now; `current_run` is the run that finds these gaps."""
    tracker.begin(current_run)
    registered = len(inp.registered_uids())
    # Components with no shared frame (no priors) cannot be binned together; judge the largest.
    comps = inp.comps
    if not inp.aligned and len(comps) > 1:
        biggest = max(comps, key=lambda c: comps[c].num_reg_images())
        comps = {biggest: comps[biggest]}
    table = mv.point_table(comps)
    gaps: list[dict] = []
    if registered >= MIN_PHOTOS:
        gaps += _thin_gaps(inp, table, tracker) + _few_gaps(inp, table, tracker)
    gaps += _few_total_gap(inp, tracker, registered)
    gaps += _unjoined_gaps(inp, tracker)
    for g in gaps:
        tracker.remember(g)
    gaps += tracker.closed()
    core = json.dumps([[g["id"], g["kind"], g["status"]["state"]] for g in gaps])
    digest = hashlib.sha256(f"{reconstruction_id}|{RULESET}|{core}".encode()).hexdigest()[:6]
    return {
        "gap_list": GAP_LIST_VERSION,
        "runs": inp.runs,
        "id": f"gl-{digest}",
        "computed_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "reconstruction": {"id": reconstruction_id, "strategy": "preview/incremental"},
        "ruleset": RULESET,
        "thresholds": {
            "thin_angle_deg": THIN_ANGLE_DEG,
            "few_photos_max_obs": FEW_PHOTOS_MAX_OBS,
            "cell_min_points": CELL_MIN_POINTS,
            "grid_cells": GRID_CELLS,
            "min_photos": MIN_PHOTOS,
            "hold_grace": HOLD_GRACE,
        },
        "frame": {
            "name": inp.frame_name if inp.aligned else "model",
            "id": frame_id(inp),
            "axes": {
                "handedness": "right",
                "up": "+z" if inp.aligned else None,
                "units": inp.units,
            },
            "scale_state": inp.scale_state,
            "placement": {"status": "estimated"}
            if inp.aligned
            else {"status": "none", "reason": "no pose priors, no markers"},
        },
        "pose_convention": {"direction": "camera_to_world", "camera_axes": "opencv"},
        "gaps": gaps,
    }
