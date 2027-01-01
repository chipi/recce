"""The cameras placed again, to check (ADR-0060).

The order in which a mapper places photographs now and then bends a model that the reprojection
error does not tell. So the cameras are placed twice from one database; where the two agree the
first stands, else a third placing is made and the photographs' matches choose.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pycolmap

from recon import pass_outcome

# Two placings differ where more than one photograph, or more than this share of them, is placed
# by one alone or stands apart in the two.
OFF_SHARE = 0.02
# A camera stands apart when, after a similarity fit, its centre is further off than this share of
# the scene's extent, or it is turned by more than this. Measured 2027-01-01 on 44 photographs
# (ETH3D delivery_area): good solves at most 0.00015 apart, the bent ones 0.037 and 0.094.
MOVED_SHARE = 0.005
TURNED_DEG = 1.0
# Further apart than this is worth a word. On 13 sound sets a third try was made in 5 of 26 solves,
# over at most 0.9% and 0.9 degrees but for one, where three weak photographs moved by 4%; the
# bent models' cameras stood 11% and more, 5 degrees and more from the next try's (2027-01-01).
FAR_SHARE = 0.02
FAR_DEG = 2.0
# The score: the share of the verified matches, in pairs with this many or more, that lie within
# FINE_PX of the epipolar line the cameras give. Four good models of that set: 86.12 to 86.13%;
# the bent ones 85.24 and 79.5%. Shares this close are taken for equal: between sound solves of
# one set the share within 4 px moved by 0.1 points at most (12 sets; 1.1 on a weak thirteenth).
# Only compared within one set: it runs from 82 to 96.5% between sets.
FINE_PX = 1.0
SCORED_MATCHES = 50
EQUAL_SHARE = 0.003
# A placed photograph is supported when this share of its matches lies within SUPPORT_PX: the
# agreement guard's own figures (recon.sfm).
SUPPORT_PX = 4.0
SUPPORT_SHARE = 0.4
# Two placings are of the same piece of the set where they share this share of the smaller's
# photographs, and this many. Of different pieces neither says anything about the other.
SHARED_SHARE = 0.5
SHARED_MIN = 3
# A first placing longer than this is not repeated: three of them would be hours. A choice; the
# seconds are the mapping's alone, as a kept database's matching time is not known.
PLACE_AGAIN_MAX_S = 3600
# Points asked for the distance from the cameras to the scene.
_DEPTH_SAMPLE = 1000
_SEED = 0

# The verified pairs of placed photographs: names, matches within so many pixels, all matches.
Pairs = list[tuple[str, str, int, int]]


@dataclass
class Apart:
    differ: bool
    off: list[str]  # the photographs placed by one alone, or standing apart
    largest_share: float | None = None  # of the centres' distances, over the scene's extent
    degrees: float | None = None
    far: bool = True  # so far apart, in more photographs than tolerated, that the pass says so


def _poses(rec: pycolmap.Reconstruction) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Each placed photograph's centre and rotation (camera from world)."""
    found = {}
    for image_id in rec.reg_image_ids():
        image = rec.image(image_id)
        turn = image.cam_from_world().rotation.matrix()
        found[image.name] = (np.array(image.projection_center()), turn)
    return found


def _extent(rec: pycolmap.Reconstruction, centres: np.ndarray) -> float:
    """The cameras' spread, or their distance to what they see where that is more: cameras close
    together are not held to millimetres."""
    ids = sorted(rec.points3D)
    depths = [
        np.linalg.norm(
            rec.points3D[i].xyz
            - rec.image(rec.points3D[i].track.elements[0].image_id).projection_center()
        )
        for i in ids[:: max(1, len(ids) // _DEPTH_SAMPLE)]
    ]
    depth = float(np.median(depths)) if depths else 0.0
    return max(float(np.linalg.norm(np.ptp(centres, axis=0))), depth, 1e-12)


def _fit(first: list, second: list, limit: float) -> pycolmap.Sim3d | None:
    """The similarity from the first cameras to the second that most of them agree on. Two points
    beside each centre hold the turn where centres lie on a line."""
    ends = []
    for cameras in (first, second):
        centres = np.array([c for c, _ in cameras])
        step = np.median(np.linalg.norm(centres - np.median(centres, axis=0), axis=1))
        ends.append(np.vstack([centres, *(centres + step * np.array([r[k] for _, r in cameras])
                                          for k in (1, 2))]))  # fmt: skip
    ransac = pycolmap.RANSACOptions()
    ransac.max_error = limit
    ransac.random_seed = _SEED
    if found := pycolmap.estimate_sim3d_robust(*ends, ransac):
        return found["tgt_from_src"]
    return pycolmap.estimate_sim3d(*ends)


def _tolerated(photos: int) -> int:
    """How many of `photos` photographs two placings may differ by and agree."""
    return max(1, int(OFF_SHARE * photos))


def apart(first, second, photos: int) -> Apart:
    """How far two placings (each with `rec` and `main`) of `photos` photographs are apart."""
    either = first.main | second.main
    shared = sorted(first.main & second.main)
    if first.rec is None or second.rec is None or len(shared) < 2:
        return Apart(True, sorted(either))
    a, b = _poses(first.rec), _poses(second.rec)
    extent_a = _extent(first.rec, np.array([a[n][0] for n in shared]))
    extent_b = _extent(second.rec, np.array([b[n][0] for n in shared]))
    sim = _fit([a[n] for n in shared], [b[n] for n in shared], MOVED_SHARE * extent_b)
    if sim is None or not extent_a:
        return Apart(True, sorted(either))
    frame = sim.rotation.matrix()
    off, shares, angles = first.main ^ second.main, [], []
    far = len(off)
    for name in shared:
        share = float(np.linalg.norm(sim * a[name][0] - b[name][0])) / extent_b
        cos = (np.trace(a[name][1] @ frame.T @ b[name][1].T) - 1) / 2
        angle = float(np.degrees(np.arccos(np.clip(cos, -1.0, 1.0))))
        shares.append(share)
        angles.append(angle)
        if share > MOVED_SHARE or angle > TURNED_DEG:
            off = off | {name}
        far += share > FAR_SHARE or angle > FAR_DEG
    most = _tolerated(photos)
    return Apart(len(off) > most, sorted(off), max(shares), max(angles), far > most)


def _one_piece(first, second) -> bool:
    smaller = min(len(first.main), len(second.main))
    return len(first.main & second.main) >= max(SHARED_MIN, SHARED_SHARE * smaller)


def explained(pairs: Pairs, names: set[str]) -> float:
    """The share of the matches between `names` that the cameras explain, over pairs of
    SCORED_MATCHES or more; over all pairs where there is none so large."""
    among = [(ok, count) for a, b, ok, count in pairs if a in names and b in names]
    among = [p for p in among if p[1] >= SCORED_MATCHES] or among
    return sum(ok for ok, _ in among) / max(sum(count for _, count in among), 1)


def supported(pairs: Pairs, names: set[str]) -> set[str]:
    """Those of `names` whose own matches with the others of them agree with their pose."""
    agree, total = dict.fromkeys(names, 0), dict.fromkeys(names, 0)
    for a, b, ok, count in pairs:
        if a in names and b in names:
            for name in (a, b):
                agree[name] += ok
                total[name] += count
    return {n for n in names if total[n] and agree[n] >= SUPPORT_SHARE * total[n]}


def choose(
    placings: list,
    pairs_of: Callable[[pycolmap.Reconstruction, float], Pairs],
    photos: int,
    shares: dict[int, float] | None = None,
) -> int:
    """Which placing to keep. Judged on the photographs all of them placed, so that placing more
    photographs cannot make up for a bent model. Of those that explain as much: the ones with the
    most supported photographs, or as many short of it as two placings may differ by (one weak
    photograph more says nothing); then the larger share, then the fewer unsupported. A placing
    with few of the largest's photographs is not of the same kind and is left out. `shares` is
    given each judged placing's share, by its place."""
    largest = max(len(p.main) for p in placings)
    pool = [i for i, p in enumerate(placings) if len(p.main) >= pass_outcome.POOR_BELOW * largest]
    common = set.intersection(*(placings[i].main for i in pool))
    shares = {} if shares is None else shares
    shares |= {i: explained(pairs_of(placings[i].rec, FINE_PX), common) for i in pool}
    best = max(shares.values())
    equal = [i for i in pool if shares[i] >= best - EQUAL_SHARE]
    held = {
        i: len(supported(pairs_of(placings[i].rec, SUPPORT_PX), placings[i].main)) for i in equal
    }
    enough = max(held.values()) - _tolerated(photos)
    return max(
        (i for i in equal if held[i] >= enough),
        key=lambda i: (shares[i], held[i] - len(placings[i].main)),
    )


def _said(between: tuple[int, int], found: Apart) -> dict:
    said = {"between": list(between), "photographs": len(found.off)}
    if found.largest_share is not None:
        said |= {
            "largest_share": round(found.largest_share, 5),
            "degrees": round(found.degrees, 2),
        }
    return said


def confirm(
    first,
    place: Callable[[int], object],
    pairs_of: Callable[[pycolmap.Reconstruction, float], Pairs],
    photos: int,
    seconds: float,
) -> tuple[object, dict]:
    """The placing to go on with and what `sfm.placing` says of it. `first` took `seconds`;
    `place(turn)` places the same database again, another way for each turn. `state`: `agreed`
    (the first stands), `pieces` (another try placed another piece of the set, so there is nothing
    to judge the first by, and it stands), `close` (they differed by little, and the best was
    kept), `chosen` (they were far apart and another try is close to the one kept), `unconfirmed`
    (none is) or `once` (too long to repeat)."""
    if seconds > PLACE_AGAIN_MAX_S:
        return first, {"tries": 1, "state": "once", "kept": 1, "seconds": round(seconds)}
    second = place(1)
    one = apart(first, second, photos)
    if not one.differ:
        said = {"tries": 2, "state": "agreed", "kept": 1, "apart": [_said((1, 2), one)]}
        return first, said | ({"moved": one.off} if one.off else {})
    if second.main and not _one_piece(first, second):
        return first, {"tries": 2, "state": "pieces", "kept": 1, "apart": [_said((1, 2), one)]}
    placings = [first, second, place(2)]
    found = {(1, 2): one}
    found |= {(i, 3): apart(placings[i - 1], placings[2], photos) for i in (1, 2)}
    other = {n for n, p in enumerate(placings, 1) if p.main and not _one_piece(first, p)}
    judged = [n for n, p in enumerate(placings, 1) if p.main and n not in other]
    shares: dict[int, float] = {}
    kept = judged[choose([placings[n - 1] for n in judged], pairs_of, photos, shares)]
    of_one = [pair for pair in found if not other & set(pair)]
    close = [pair for pair in of_one if not found[pair].far]
    if other and len(judged) == 1:
        state = "pieces"
    elif of_one and len(close) == len(of_one):
        state = "close"
    else:
        state = "chosen" if any(kept in pair for pair in close) else "unconfirmed"
    scored = {judged[i]: share for i, share in shares.items()}
    said = {
        "tries": 3,
        "state": state,
        "kept": kept,
        "apart": [_said(pair, d) for pair, d in found.items()],
        "placed": [len(p.main) for p in placings],
        "explained": [round(scored[n], 4) if n in scored else None for n in (1, 2, 3)],
    }
    return placings[kept - 1], said
