"""Gap rules `gaps-2` for the preview.

The thresholds are placeholders until RC-P3 measures them; they are stated in the output
(`ruleset`, each gap's `close_when`) so a reader never has to guess them.

With a depth surface (ADR-0001) the region rules read the surface's coverage
(`recon.surface.coverage`), sampled every `COVERAGE_SAMPLE_M` and grouped in cells of `CELL_M`:

- `not_seen` (scope region): where the surface stops because no photograph looked past it from
  near enough, or too few did for fusion to keep it (`recon.surface.classify_edges`, FRONTIER
  and SURFACE), a connected group of boundary edges at least `NOT_SEEN_MIN_EXTENT_M` across,
  split into pieces of about `EDGE_PIECE_M`.
- `no_depth` (scope region): the same, where photographs looked from near and the sensor
  returned nothing (NO_DEPTH). An edge the photographs saw past (OPEN) is the object's own and
  no gap.
- A region gap covers at least `REGION_MIN_SAMPLES` samples. Each kind lists its
  `MAX_PER_KIND` largest, a gap listed before counting `SHOWN_BONUS` times its size; `left_out`
  counts the rest, so none is dropped silently. A gap ranked out keeps its id and stays open:
  it closes only when its region is gone. During a run a listed gap stays while its region
  keeps `KEEP_SHARE` of the minimum size; a run's final list uses the minimum alone.
  Severity minor.
- `few_photos` (scope region): surface seen by one photograph only. Severity minor.
- `grazing` (scope region): surface whose most head-on view is steeper than `GRAZING_DEG` from
  its normal. Severity minor.
- `far` (scope region): surface seen from no nearer than `FAR_M`. Severity minor.
- `pose_disagreement` (scope region): device-posed photographs whose pose the tracks
  triangulated at the device poses contradict (`disagrees_with_device`, ADR-0002), grouped where
  they stand within `DISAGREEMENT_LINK_M` of one another, while other photographs are confirmed;
  they stay at the device's poses. Evidence names each photograph, its reason and its
  reprojection error. Severity minor.

Without a surface the region rules read the sparse points:

- `photo_not_joined` (scope photo): a photograph with no usable device pose outside the model
  after the run ended, or after `HOLD_GRACE` newer photographs tried to join it. A photograph the
  device placed is never this gap. Severity major.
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
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial.distance import pdist, squareform

from recon import model as mv
from recon import surface as surf
from recon.quality import frame_id

GAP_LIST_VERSION = 1
RULESET = "gaps-2"
THIN_ANGLE_DEG = 15.0
FEW_PHOTOS_MAX_OBS = 2
CELL_MIN_POINTS = 20
GRID_CELLS = 8
MIN_PHOTOS = 3
HOLD_GRACE = 3
CELL_M = 0.15
CELL_MIN_SAMPLES = 8
EDGE_PIECE_M = 1.0
EDGE_PIECE_MIN_VERTICES = 20
# About 0.1 m2 of surface at the 5 cm coverage sampling.
REGION_MIN_SAMPLES = 40
# A gap list is where to point next: the largest few of each kind, and a count of the rest.
MAX_PER_KIND = 5
SHOWN_BONUS = 2.0
# A gap already listed stays while its region keeps this share of the minimum size (samples,
# edge extent, edge vertices); a new one needs the whole minimum. Without it a region at the
# threshold blinked in and out from photo to photo (ARKitScenes 42444858, 300 photographs).
KEEP_SHARE = 0.5
NOT_SEEN_MIN_EXTENT_M = 1.0
GRAZING_DEG = 75.0
FAR_M = 3.0
# Flagged photographs this close to one another (device centres) are one stretch of the walk.
DISAGREEMENT_LINK_M = 1.0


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
        self.shown: set[str] = set()
        # At a run's end the verdict uses the minimum alone: a remnant kept open by the
        # hysteresis has met its gap's `close_when`.
        self.strict = False

    def begin(self, run_id: str | None) -> None:
        self.current_run = run_id
        for k in self._known:
            k["claimed"] = False

    def assign(
        self,
        kind: str,
        centre: np.ndarray | None,
        radius: float,
        photo: str | None,
        near: float | None = None,
    ) -> str:
        """The id of the known gap this one continues, or a new id.

        Regions match when they overlap; with `near`, only when their centres are within the
        smaller radius plus `near`, so one long region cannot inherit every gap it touches.
        """
        best, best_d = None, None
        for k in self._known:
            if k["kind"] != kind or k["photo"] != photo or k["claimed"] or k["closed_in_run"]:
                continue
            if photo is not None:
                best = k
                break
            d = float(np.linalg.norm(k["centre"] - centre))
            limit = k["radius"] + radius if near is None else min(k["radius"], radius) + near
            if d <= limit and (best_d is None or d < best_d):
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

    def keep(self, kind: str, centre: np.ndarray, radius: float, near: float) -> str | None:
        """The id of a listed, unclaimed gap this region continues, or None; never a new id."""
        best, best_d = None, None
        for k in self._known:
            if k["kind"] != kind or k["id"] not in self.shown or k["claimed"] or k["closed_in_run"]:
                continue
            d = float(np.linalg.norm(k["centre"] - centre))
            if d <= min(k["radius"], radius) + near and (best_d is None or d < best_d):
                best, best_d = k, d
        if best is None:
            return None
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
    """Point-index arrays, one per connected group of cells that `flag_of_cell` marks.

    Groups come in the order their first cell is met, and a group's points in that cell order.
    """
    if len(table.xyz) == 0:
        return []
    idx, _ = _cells(table)
    shape = tuple(idx.max(axis=0) + 1)
    cells, first, inverse = np.unique(idx, axis=0, return_index=True, return_inverse=True)
    inverse = inverse.reshape(-1)
    rank = np.empty(len(cells), int)
    rank[np.argsort(first, kind="stable")] = np.arange(len(cells))
    order = np.lexsort((np.arange(len(inverse)), rank[inverse]))
    sizes = np.bincount(rank[inverse], minlength=len(cells))
    bounds = np.concatenate([[0], np.cumsum(sizes)])
    by_rank = np.argsort(rank)
    marked = np.zeros(shape, dtype=bool)
    for r in range(len(cells)):
        if sizes[r] >= CELL_MIN_POINTS and flag_of_cell(order[bounds[r] : bounds[r + 1]]):
            marked[tuple(cells[by_rank[r]])] = True
    labels, _n = ndimage.label(marked, structure=np.ones((3, 3, 3)))
    groups: dict[int, list[np.ndarray]] = {}
    for r in range(len(cells)):
        label = int(labels[tuple(cells[by_rank[r]])])
        if label:
            groups.setdefault(label, []).append(order[bounds[r] : bounds[r + 1]])
    return [np.concatenate(v) for v in groups.values()]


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
    by_image = {inp.image_ids[p.uid]: p for p in inp.photos if p.uid in inp.image_ids}
    seen = {by_image[int(i)] for i in np.unique(table.image_matrix[pts]) if int(i) in by_image}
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
        if p.uid in joined or entry is None or p.prior_usable:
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


def _cell_groups(xyz: np.ndarray, flag: np.ndarray) -> list[np.ndarray]:
    """Indices of flagged samples, one array per connected group of mostly flagged cells."""
    if not flag.any():
        return []
    lo = xyz.min(axis=0)
    idx = np.floor((xyz - lo) / CELL_M).astype(int)
    shape = tuple(idx.max(axis=0) + 1)
    flat = np.ravel_multi_index(idx.T, shape)
    total = np.bincount(flat, minlength=int(np.prod(shape)))
    hits = np.bincount(flat[flag], minlength=int(np.prod(shape)))
    marked = ((hits >= CELL_MIN_SAMPLES) & (hits * 2 >= total)).reshape(shape)
    labels, _n = ndimage.label(marked, structure=np.ones((3, 3, 3)))
    lab = labels.reshape(-1)[flat]
    keep = flag & (lab > 0)
    return [np.flatnonzero(keep & (lab == k)) for k in np.unique(lab[keep])]


def _region(xyz: np.ndarray) -> tuple[dict, np.ndarray, float]:
    centre = xyz.mean(axis=0)
    radius = max(float(np.percentile(np.linalg.norm(xyz - centre, axis=1), 90)), CELL_M / 2)
    region = {
        "shape": "sphere",
        "centre": [round(float(v), 4) for v in centre],
        "radius": round(radius, 4),
        "units": "m",
    }
    return region, centre, radius


def _photos_by_key(inp: mv.Inputs, keys: list[str]) -> dict:
    wanted = set(keys)
    seen = [p for p in inp.photos if p.uid in wanted]
    return {"photos": sorted(p.photo_id for p in seen), "runs": sorted({p.run_id for p in seen})}


_SURFACE_TEXT = {
    "few_photos": (
        "Only one photograph saw this part",
        "Take 2 more photographs of it, from a step to either side.",
        "A part seen once cannot be checked against a second view.",
    ),
    "grazing": (
        "This part is seen only at a steep angle",
        "Face it more squarely: 2 photographs from in front of it.",
        "Depth from a glancing view is the least accurate.",
    ),
    "far": (
        "This part is seen only from far away",
        f"Move closer, within {FAR_M - 1:g} m of it, and take 2 photographs.",
        f"Phone depth loses accuracy beyond about {FAR_M:g} m.",
    ),
}


def _shown(cands: list[dict], kind: str, tracker: GapTracker, left_out: dict) -> list[dict]:
    """The `MAX_PER_KIND` to list. Every candidate keeps its id, so one ranked out is still open
    and a gap closes only when its region is gone; one listed before counts `SHOWN_BONUS` times
    its size, so the list does not trade pins between near equals from photo to photo."""

    def weight(c: dict) -> float:
        return c["size"] * (SHOWN_BONUS if c["id"] in tracker.shown else 1.0)

    ranked = sorted(cands, key=weight, reverse=True)
    if len(ranked) > MAX_PER_KIND:
        left_out[kind] = len(ranked) - MAX_PER_KIND
    return ranked[:MAX_PER_KIND]


def _candidates(
    xyz: np.ndarray,
    groups: list[np.ndarray],
    kind: str,
    tracker: GapTracker,
    near: float,
    weak: list[np.ndarray] = (),
) -> list[dict]:
    """Every group that meets the minimum gets an id; a `weak` one, under it but over
    `KEEP_SHARE` of it, only continues a gap already listed."""
    out = []
    for members in sorted(groups, key=len, reverse=True):
        region, centre, radius = _region(xyz[members])
        gid = tracker.assign(kind, centre, radius, None, near=near)
        out.append(
            {
                "id": gid,
                "members": members,
                "region": region,
                "centre": centre,
                "size": len(members),
            }
        )
    for members in sorted(weak if not tracker.strict else [], key=len, reverse=True):
        region, centre, radius = _region(xyz[members])
        gid = tracker.keep(kind, centre, radius, near)
        if gid is None:
            continue
        out.append(
            {
                "id": gid,
                "members": members,
                "region": region,
                "centre": centre,
                "size": len(members),
            }
        )
    return out


def _where(inp: mv.Inputs, centre: np.ndarray) -> str:
    """Height above the floor and the nearest photograph, so two cards never read the same."""
    parts = []
    if inp.floor_z is not None:
        h = float(centre[2]) - inp.floor_z
        if h < 0.3:
            parts.append("at floor level")
        elif h > 2.0:
            parts.append(f"high up, {h:.1f} m above the floor")
        else:
            parts.append(f"{h:.1f} m above the floor")
    placed = [p for p in inp.photos if p.pose is not None]
    if placed:
        dist = [float(np.linalg.norm(np.asarray(q.pose.centre) - centre)) for q in placed]
        i = int(np.argmin(dist))
        parts.append(f"{dist[i]:.1f} m from where {placed[i].photo_id} was taken")
    return ", ".join(parts)


def _surface_gaps(inp: mv.Inputs, tracker: GapTracker, left_out: dict) -> list[dict]:
    cov = inp.coverage
    out: list[dict] = []
    if cov is None or len(cov.xyz) == 0:
        return out
    rules = {
        "few_photos": (cov.n_views <= 1, "views_min", 2),
        "grazing": (cov.best_angle_deg > GRAZING_DEG, "best_angle_deg_max", GRAZING_DEG),
        "far": (cov.min_range_m > FAR_M, "min_range_m_max", FAR_M),
    }
    for kind, (flag, key, limit) in rules.items():
        found = _cell_groups(cov.xyz, flag)
        groups = [g for g in found if len(g) >= REGION_MIN_SAMPLES]
        weak = [g for g in found if KEEP_SHARE * REGION_MIN_SAMPLES <= len(g) < REGION_MIN_SAMPLES]
        cands = _candidates(cov.xyz, groups, kind, tracker, CELL_M, weak)
        for c in _shown(cands, kind, tracker, left_out):
            members = c["members"]
            mask = np.zeros(len(cov.xyz), bool)
            mask[members] = True
            title, instruction, why = _SURFACE_TEXT[kind]
            out.append(
                {
                    "id": c["id"],
                    "kind": kind,
                    "scope": "region",
                    "status": _status(tracker, c["id"]),
                    "severity": _severity(
                        "minor", 0.4, f"{len(members)} surface samples; {key} {limit:g}"
                    ),
                    "region": c["region"],
                    "evidence": {
                        "samples": len(members),
                        **_photos_by_key(inp, cov.seen_by(mask)),
                        "views_median": float(np.median(cov.n_views[members])),
                        "best_angle_deg_median": round(
                            float(np.median(cov.best_angle_deg[members])), 1
                        ),
                        "min_range_m_median": round(
                            float(np.median(np.minimum(cov.min_range_m[members], 99.0))), 2
                        ),
                    },
                    "close_when": {key: limit},
                    "viewpoints": [],
                    "landmark": None,
                    "text": {
                        "title": title,
                        "where": _where(inp, c["centre"]),
                        "instruction": instruction,
                        "why": why,
                    },
                    "hints": {"photos": {"min": 2, "target": 3}},
                }
            )
    out += _edge_gaps(inp, tracker, left_out)
    return out


_EDGE_TEXT = {
    "not_seen": (
        "The surface stops here",
        "Point the phone past this edge, from within 2 m: 2 or 3 photographs that show what "
        "lies beyond it.",
        "No photograph looked past this edge from near enough for depth, or only one did.",
    ),
    "no_depth": (
        "The depth sensor returned nothing here",
        "Nothing to do if it is glass, a mirror or a dark, glossy surface: the full pass fills "
        "it from the photographs. Otherwise take 2 photographs of it from closer.",
        "Photographs looked at this part from close by and got no depth back.",
    ),
    "seen_once": (
        "Only one photograph saw past this edge",
        "Take 2 more photographs of it, from a step to either side.",
        "The surface keeps a part only once two depth maps agree on it.",
    ),
}


def _edge_gaps(inp: mv.Inputs, tracker: GapTracker, left_out: dict) -> list[dict]:
    """Where the surface stops: `not_seen` at the frontier, `no_depth` at a sensor hole.

    An edge where the photographs saw past to something farther is the object's own edge and
    no gap.
    """
    edge, kinds = inp.boundary, inp.boundary_kind
    if edge is None or len(edge) == 0 or kinds is None:
        return []
    out = []
    for kind, codes in (
        ("not_seen", (surf.FRONTIER, surf.SURFACE)),
        ("no_depth", (surf.NO_DEPTH,)),
    ):
        mine = np.flatnonzero(np.isin(kinds, codes))
        if not len(mine):
            continue
        pieces, weak = [], []
        for group in _cell_groups(edge[mine], np.ones(len(mine), bool)):
            members = mine[group]
            span = float(np.linalg.norm(edge[members].max(axis=0) - edge[members].min(axis=0)))
            if span < KEEP_SHARE * NOT_SEEN_MIN_EXTENT_M:
                continue
            for piece in _pieces(edge, members, KEEP_SHARE * EDGE_PIECE_MIN_VERTICES):
                strong = span >= NOT_SEEN_MIN_EXTENT_M and len(piece) >= EDGE_PIECE_MIN_VERTICES
                (pieces if strong else weak).append(piece)
        cands = _candidates(edge, pieces, kind, tracker, CELL_M, weak)
        out += [
            _edge_gap(inp, tracker, edge, kind, c) for c in _shown(cands, kind, tracker, left_out)
        ]
    return out


def _pieces(
    xyz: np.ndarray, members: np.ndarray, min_vertices: float = EDGE_PIECE_MIN_VERTICES
) -> list[np.ndarray]:
    """A long edge split into pieces of about `EDGE_PIECE_M`, so each gap is one place to go."""
    cells = np.floor(xyz[members] / EDGE_PIECE_M).astype(int)
    _, which = np.unique(cells, axis=0, return_inverse=True)
    pieces = [members[which.reshape(-1) == k] for k in range(which.max() + 1)]
    return [m for m in pieces if len(m) >= min_vertices]


def _edge_gap(inp: mv.Inputs, tracker: GapTracker, edge: np.ndarray, kind: str, c: dict) -> dict:
    xyz = edge[c["members"]]
    extent = float(np.linalg.norm(xyz.max(axis=0) - xyz.min(axis=0)))
    cov = inp.coverage
    near = np.linalg.norm(cov.xyz - c["centre"], axis=1) <= c["region"]["radius"] + CELL_M
    verdicts = inp.boundary_kind[c["members"]]
    names = {surf.FRONTIER: "frontier", surf.NO_DEPTH: "no_depth", surf.SURFACE: "seen_once"}
    counts = {n: int((verdicts == v).sum()) for v, n in names.items() if (verdicts == v).any()}
    # Mostly seen by one view past the edge: the place was seen, too thinly to keep.
    once = kind == "not_seen" and counts.get("seen_once", 0) * 2 > len(verdicts)
    title, instruction, why = _EDGE_TEXT["seen_once" if once else kind]
    return {
        "id": c["id"],
        "kind": kind,
        "scope": "region",
        "status": _status(tracker, c["id"]),
        "severity": _severity(
            "minor", 0.5 if kind == "not_seen" else 0.2, f"surface edge {extent:.2f} m across"
        ),
        "region": c["region"],
        "evidence": {
            "edge_vertices": len(c["members"]),
            "edge_verdicts": counts,
            "extent_m": round(extent, 2),
            **_photos_by_key(inp, cov.seen_by(near)),
        },
        "close_when": {"edge_extent_m_max": NOT_SEEN_MIN_EXTENT_M},
        "viewpoints": [],
        "landmark": None,
        "text": {
            "title": f"{title}: {extent:.1f} m of edge",
            "where": _where(inp, c["centre"]),
            "instruction": instruction,
            "why": why,
        },
        "hints": {"photos": {"min": 2, "target": 3}},
    }


def _disagreement_gaps(inp: mv.Inputs, tracker: GapTracker) -> list[dict]:
    """Photographs whose device pose the tracks contradict, grouped where they stand close.

    Photographs flagged for too few tracks are not here: nothing contradicts their pose. With no
    photograph confirmed anywhere the images failed, not the device, and the quality report's
    counts say so instead.
    """
    if not inp.registered_uids() or not inp.disagreements:
        return []
    by_uid = {p.uid: p for p in inp.photos}
    rows = [
        d for d in inp.disagreements if d["uid"] in by_uid and by_uid[d["uid"]].pose is not None
    ]
    if not rows:
        return []
    centres = np.array([by_uid[d["uid"]].pose.centre for d in rows])
    near = squareform(pdist(centres)) <= DISAGREEMENT_LINK_M
    _, label = connected_components(csr_matrix(near), directed=False)
    out = []
    for group in sorted(set(label), key=lambda g: int(np.flatnonzero(label == g)[0])):
        members = [rows[i] for i in np.flatnonzero(label == group)]
        photos = [by_uid[d["uid"]] for d in members]
        region, centre, radius = _region(np.array([p.pose.centre for p in photos]))
        px = [d["reprojection_px"] for d in members if d["reprojection_px"] is not None]
        median = float(np.median(px)) if px else None
        limit = members[0]["limit_px"]
        gid = tracker.assign("pose_disagreement", centre, radius, None)
        basis = f"{len(photos)} photographs, median reprojection error " + (
            f"{median:.1f} px over {limit:g} px" if median is not None else "not measured"
        )
        out.append(
            {
                "id": gid,
                "kind": "pose_disagreement",
                "scope": "region",
                "status": _status(tracker, gid),
                "severity": _severity("minor", 0.4, basis),
                "region": region,
                "evidence": {
                    "median_reprojection_px": None if median is None else round(median, 2),
                    "limit_px": limit,
                    "photos": sorted(p.photo_id for p in photos),
                    "runs": sorted({p.run_id for p in photos}),
                    "judgements": [
                        {
                            "photo": by_uid[d["uid"]].photo_id,
                            "run": by_uid[d["uid"]].run_id,
                            "reason": d["reason"],
                            "reprojection_px": None
                            if d["reprojection_px"] is None
                            else round(d["reprojection_px"], 2),
                            "tracks_within_limit": d["tracks"],
                        }
                        for d in members
                    ],
                },
                "close_when": {"reprojection_px_median_max": limit},
                "viewpoints": [],
                "landmark": None,
                "text": {
                    "title": "The photographs and the phone's tracking disagree here",
                    "instruction": "Walk this stretch again slowly, pointing the phone at "
                    "textured surfaces.",
                    "why": f"Points triangulated at the phone's poses do not land on these "
                    f"{len(photos)} photographs"
                    + (f" (median {median:.1f} px off)" if median is not None else "")
                    + "; one of the two is wrong here.",
                },
                "hints": {"photos": {"min": 3, "target": 6}},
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
    gaps: list[dict] = []
    left_out: dict[str, int] = {}
    placed = sum(p.prior_usable for p in inp.photos) if inp.has_priors else registered
    if inp.coverage is not None:
        gaps += _surface_gaps(inp, tracker, left_out)
    elif registered >= MIN_PHOTOS:
        table = inp.table if inp.table is not None else mv.point_table(comps)
        gaps += _thin_gaps(inp, table, tracker) + _few_gaps(inp, table, tracker)
    gaps += _few_total_gap(inp, tracker, max(registered, placed))
    gaps += _unjoined_gaps(inp, tracker)
    gaps += _disagreement_gaps(inp, tracker)
    for g in gaps:
        tracker.remember(g)
    tracker.shown = {g["id"] for g in gaps}
    gaps += tracker.closed()
    core = json.dumps([[g["id"], g["kind"], g["status"]["state"]] for g in gaps])
    digest = hashlib.sha256(f"{reconstruction_id}|{RULESET}|{core}".encode()).hexdigest()[:6]
    return {
        "gap_list": GAP_LIST_VERSION,
        "runs": inp.runs,
        "id": f"gl-{digest}",
        "computed_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "reconstruction": {
            "id": reconstruction_id,
            "strategy": "preview/device-surface"
            if inp.coverage is not None
            else "preview/incremental",
        },
        "ruleset": RULESET,
        "left_out": left_out,
        "thresholds": {
            "thin_angle_deg": THIN_ANGLE_DEG,
            "few_photos_max_obs": FEW_PHOTOS_MAX_OBS,
            "cell_min_points": CELL_MIN_POINTS,
            "grid_cells": GRID_CELLS,
            "min_photos": MIN_PHOTOS,
            "hold_grace": HOLD_GRACE,
            "cell_m": CELL_M,
            "cell_min_samples": CELL_MIN_SAMPLES,
            "not_seen_min_extent_m": NOT_SEEN_MIN_EXTENT_M,
            "edge_piece_m": EDGE_PIECE_M,
            "edge_piece_min_vertices": EDGE_PIECE_MIN_VERTICES,
            "region_min_samples": REGION_MIN_SAMPLES,
            "max_per_kind": MAX_PER_KIND,
            "shown_bonus": SHOWN_BONUS,
            "keep_share": KEEP_SHARE,
            "edge_probe_m": surf.EDGE_PROBE_M,
            "no_depth_near_m": surf.NO_DEPTH_NEAR_M,
            "grazing_deg": GRAZING_DEG,
            "far_m": FAR_M,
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
