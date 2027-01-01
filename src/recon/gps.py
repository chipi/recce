"""The size of a model of photographs, and which way is up, from the GPS positions in their files.

The Studio turns the positions into east-north-up metres about their mean (`offsets`) and keeps
that mean; only the metres go to a node. `sfm/colmap` fits the solved camera centres onto them
(`evaluate`) and applies the similarity to the model. The Studio then writes where the model's
zero is (`georeference`) into the datasheet. A place on the map never leaves the Studio's
machine (RC-03 §5.6).

The conversion is exact, through earth-centred coordinates on the WGS84 ellipsoid, so there is
no projection error at any extent and nothing special about a hemisphere or the 180th meridian.
The one approximation: EXIF's altitude is above sea level and is used as a height above the
ellipsoid. The two differ by the geoid's height, which changes by at most about a decimetre per
kilometre, and only the change matters here.

A position whose file says it is precise (an RTK drone's) also carries its stated deviations,
and the node may adjust the cameras to it (recon.sfm_precise, ADR-0061).

A receiver or a barometer can set its height anew between two flights. Where one fit fails, the
photographs are split into flights by the breaks in their capture times and fitted with one height
a flight, and nothing else of its own (ADR-0055).
"""

from __future__ import annotations

import math
from datetime import datetime
from itertools import combinations

import numpy as np

from recon.similarity import errors, robust_similarity, umeyama

# The decision rule. All first guesses (2026-12-27), tried on one real flight and on synthetic
# ones.
MIN_PHOTOGRAPHS = 10  # placed, with a position and an altitude, and kept by the fit
MIN_KEPT_SHARE = 0.7  # of those with a position; fewer and the positions are not of this model
# A position further than this from the fitted camera is not the receiver's ordinary error: it
# is left out and named.
LEFT_OUT_M = 10.0
MAX_MEDIAN_RESIDUAL_M = 5.0
# The flight's size (the RMS distance of the solved cameras from their middle, in the fit's own
# metres) over the RMS residual. A capture from one spot fits GPS noise with a flight hardly
# larger than the noise, and stays under this.
MIN_SIZE_OVER_RESIDUAL = 10.0
# The flight's width across its longest direction over the RMS residual; under it the roll about
# that direction is the noise's, and "up" is not taken.
MIN_WIDTH_OVER_RESIDUAL = 5.0
# The error of a consumer receiver that moves together over a flight. A drift that grows along
# the way goes into the size and leaves no residual, so the residual alone understates.
DRIFT_M = 2.0

# One height a flight (ADR-0055). First guesses, tried on the figures of one real set.
FLIGHT_BREAK_S = 120.0  # no shorter than landing, changing a battery and climbing again
LEFT_OUT_SHARE = 0.1  # of the positions: a plain fit that leaves out more is tried by flight
# Below either, a difference in height is the receiver's scatter and no split is used.
FLIGHT_JUMP_M = 5.0
JUMP_OVER_SCATTER = 3.0
# How far the flights may differ in what a new height reading does not explain.
FLIGHTS_SIDEWAYS_M = 3.0
# A drift sideways between flights past this is said with the result.
SIDEWAYS_SAID_M = 1.0
FLIGHTS_SIZE_SHARE = 0.015
FLIGHTS_TURN_DEG = 2.0

# Positions that say they are precise (ADR-0061). A fixed RTK solution states a few centimetres;
# float and single solutions state decimetres to metres.
RTK_FIXED = 50
PRECISE_SIDEWAYS_M = 0.05  # each of east and north
PRECISE_HEIGHT_M = 0.10
# A file's finer position is taken over its EXIF one only this near it.
FINER_M = 10.0
# As DRIFT_M, for positions the solve was adjusted to: a base station's own error is a shift.
PRECISE_DRIFT_M = 0.1

UNKNOWN_ERROR = "The size's error is not known: measure one distance to check it."

_A = 6378137.0
_E2 = 6.69437999014e-3


def _ecef(latitude: np.ndarray, longitude: np.ndarray, altitude: np.ndarray) -> np.ndarray:
    lat, lon = np.radians(latitude), np.radians(longitude)
    n = _A / np.sqrt(1 - _E2 * np.sin(lat) ** 2)
    return np.stack(
        [
            (n + altitude) * np.cos(lat) * np.cos(lon),
            (n + altitude) * np.cos(lat) * np.sin(lon),
            (n * (1 - _E2) + altitude) * np.sin(lat),
        ],
        axis=-1,
    )


def _axes(origin: dict) -> np.ndarray:
    """East, north and up at the origin, as rows, in earth-centred coordinates."""
    la, lo = math.radians(origin["latitude"]), math.radians(origin["longitude"])
    east = [-math.sin(lo), math.cos(lo), 0.0]
    north = [-math.sin(la) * math.cos(lo), -math.sin(la) * math.sin(lo), math.cos(la)]
    up = [math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la)]
    return np.array([east, north, up])


def _centre(origin: dict) -> np.ndarray:
    return _ecef(*(np.array(origin[k]) for k in ("latitude", "longitude", "altitude_m")))


def local(fixes: list[dict]) -> tuple[np.ndarray, dict]:
    """The fixes as east, north, up metres about their mean, and that origin."""
    lat = np.array([f["latitude"] for f in fixes], float)
    lon = np.array([f["longitude"] for f in fixes], float)
    alt = np.array([f["altitude_m"] for f in fixes], float)
    # A mean of angles, so that 179.9 and -179.9 meet at 180 and not at 0.
    turn = np.radians(lon)
    mean_lon = math.degrees(math.atan2(np.sin(turn).mean(), np.cos(turn).mean()))
    origin = {"latitude": float(lat.mean()), "longitude": mean_lon, "altitude_m": float(alt.mean())}
    return (_ecef(lat, lon, alt) - _centre(origin)) @ _axes(origin).T, origin


def precise_std(accuracy: dict | None) -> list[float] | None:
    """The stated deviations east, north and up in metres of a position whose file says it is
    precise; None for any other. Absent is unknown, never precise: a file with an RTK flag must
    say its solution is fixed, and each deviation must be stated and small."""
    if not isinstance(accuracy, dict) or accuracy.get("rtk_flag", RTK_FIXED) != RTK_FIXED:
        return None
    std = accuracy.get("std_m")
    if not isinstance(std, list) or len(std) != 3:
        return None
    limits = (PRECISE_SIDEWAYS_M, PRECISE_SIDEWAYS_M, PRECISE_HEIGHT_M)
    ok = all(type(v) in (int, float) and 0 < v <= m for v, m in zip(std, limits, strict=True))
    return std if ok else None


def _finer(fix: dict) -> dict:
    """A precise fix with the position its file gives more finely, where that agrees with the
    EXIF one."""
    finer = (fix.get("accuracy") or {}).get("position")
    if not finer or precise_std(fix.get("accuracy")) is None:
        return fix
    found = fix | {k: finer[k] for k in ("latitude", "longitude", "altitude_m") if k in finer}
    moved = local([fix | {"altitude_m": fix["altitude_m"]}, found])[0]
    return found if np.linalg.norm(moved[1] - moved[0]) <= FINER_M else fix


def offsets(fixes: dict[str, dict]) -> tuple[dict[str, dict], dict] | None:
    """What a node is given of the photographs' positions, and the origin that stays here: each
    one with an altitude as metres from their mean, with the file's own error figures. None when
    no photograph has a position with an altitude."""
    keys = [k for k, f in fixes.items() if "altitude_m" in f]
    if not keys:
        return None
    fixes = {k: _finer(fixes[k]) for k in keys}
    found, origin = local([fixes[k] for k in keys])
    said = {}
    for key, (east, north, up) in zip(keys, found.tolist(), strict=True):
        errors_said = {n: fixes[key][n] for n in ("h_error_m", "dop") if n in fixes[key]}
        said[key] = {"east": east, "north": north, "up": up, **errors_said}
        if std := precise_std(fixes[key].get("accuracy")):
            said[key]["std_m"] = std
    return said, origin


def georeference(origin: dict, offset: list[float], jump_m: float | None = None) -> dict:
    """The datasheet's `frame.georeference`: where the model's zero is, `offset` east, north and
    up metres from `origin`. `jump_m`: how far the flights' height readings stood apart."""
    x, y, z = _centre(origin) + np.array(offset, float) @ _axes(origin)
    p, latitude = math.hypot(x, y), math.atan2(z, math.hypot(x, y) * (1 - _E2))
    for _ in range(6):
        n = _A / math.sqrt(1 - _E2 * math.sin(latitude) ** 2)
        latitude = math.atan2(z + _E2 * n * math.sin(latitude), p)
    n = _A / math.sqrt(1 - _E2 * math.sin(latitude) ** 2)
    return {
        "datum": "WGS84",
        "axes": "east-north-up",
        "origin": {
            "latitude": math.degrees(latitude),
            "longitude": math.degrees(math.atan2(y, x)),
            "altitude_m": p / math.cos(latitude) - n,
        },
        "note": "Altitude is as the files give it (above sea level by EXIF's convention, not"
        " checked)."
        + (
            " It is the reading of the first flight that could be judged; the flights' readings"
            f" stood {_metres(jump_m)} apart."
            if jump_m
            else ""
        ),
    }


def _refused(counts: dict, reason: str) -> dict:
    return {
        "usable": False,
        **counts,
        "statement": f"GPS in the photographs' files did not give a size: {reason}.",
    }


def _metres(value: float) -> str:
    return f"{value:.1f} m" if value < 10 else f"{value:.0f} m"


def jumped(found: dict) -> str | None:
    """What a result says of height readings that jumped between flights; None where none did."""
    flights = found.get("flights")
    if not flights:
        return None
    count, jump = flights["count"], _metres(flights["jump_m"])
    between = "between two flights" if count == 2 else f"between {count} flights"
    said = (
        f"The GPS height reading jumped by {'' if count == 2 else 'up to '}{jump} {between}; each"
        " flight's own heights were used. The height of the place is that of the first flight"
        " that could be judged, and heights above sea level are not known to better than the jump."
    )
    if (aside := flights.get("sideways_m", 0)) > SIDEWAYS_SAID_M:
        said += (
            f" The flights also stood {_metres(aside)} apart sideways. This was taken as the GPS"
            " receiver drifting; flights joined wrongly by that much would look the same."
        )
    return said


def _residual(value: float, precise: bool) -> str:
    return f"{value * 100:.0f} cm" if precise and value < 0.95 else _metres(value)


def statement(found: dict) -> str | None:
    """A usable result in words, from its figures; None where they are not all there."""
    residual, extent = found.get("residual_m"), found.get("extent_m")
    if not residual or not extent:
        return None
    precise = bool(found.get("precise"))
    where = "At cameras the solve did not use, the" if found.get("checked") else "The"
    return (
        f"Metres from the GPS in the photographs' files. {where} GPS positions and the model"
        " typically"
        f" differ by {_residual(residual['horizontal']['median'], precise)} sideways and"
        f" {_residual(residual['vertical']['median'], precise)} in height, over {_metres(extent)}."
        f"{' ' + jumped(found) if found.get('flights') else ''} {UNKNOWN_ERROR}"
    )


def evaluate(cameras: list[dict], positions: dict[str, dict], precise: bool = False) -> dict | None:
    """`cameras` are the solved ones (`photo_id`, `position` in model units), `positions` the
    photographs' `east`, `north`, `up` metres by the same id, with `taken` (as EXIF writes it)
    and `camera` where known. None when no placed photograph carries one: there is then nothing
    to say. `precise`: the positions are ones the solve was adjusted to (recon.sfm_precise),
    and the size is said to be as good as they are."""
    usable = [c for c in cameras if c["photo_id"] in positions]
    if not usable:
        return None
    counts = {"placed": len(cameras), "with_gps": len(usable)}
    if len(usable) < MIN_PHOTOGRAPHS:
        return _refused(
            counts,
            f"only {len(usable)} placed photographs carry a position with an altitude, and it"
            f" takes {MIN_PHOTOGRAPHS}",
        )
    source = np.array([c["position"] for c in usable], float)
    target = np.array(
        [[positions[c["photo_id"]][k] for k in ("east", "north", "up")] for c in usable], float
    )
    ids = [c["photo_id"] for c in usable]
    if precise:
        check = np.array([bool(positions[i].get("check")) for i in ids])
        return _precise(counts, ids, source, target, check)
    plain = _plain(counts, ids, source, target)
    if plain["usable"] and len(plain["left_out"]) <= LEFT_OUT_SHARE * len(usable):
        return plain
    flight = _flights([positions[i] for i in ids])
    split = _by_flight(counts, ids, source, target, flight)
    if isinstance(split, str):
        if plain["usable"]:
            return plain
        said = f"{plain['statement']} One height a flight did not help: {split}."
        return plain | {"statement": said}
    if split and split["usable"] and (not plain["usable"] or split["used"] > plain["used"]):
        return split
    return plain


def _precise(
    counts: dict, ids: list[str], source: np.ndarray, target: np.ndarray, check: np.ndarray
) -> dict:
    """One similarity on the precise positions the solve was adjusted to, or agrees with. What
    it misses by, and with it the size's uncertainty, is measured at those `check` held back
    from the solve, where there are any: at the others it is a fit to its own constraints."""
    fit = ~check
    used = [i for i, f in zip(ids, fit, strict=True) if f]
    found = _plain(counts, used, source[fit], target[fit], PRECISE_DRIFT_M)
    if not found["usable"]:
        return found
    found["precise"] = True
    if check.any():
        turned = (source[check] - found["source_mean"]) @ np.array(found["rotation"]).T
        miss = found["metres_per_model_unit"] * turned + found["target_mean"] - target[check]
        flat, high = np.linalg.norm(miss[:, :2], axis=1), np.abs(miss[:, 2])
        rms = float(np.sqrt(np.mean(np.sum(miss**2, axis=1))))
        found["checked"] = int(check.sum())
        found["uncertainty_rel"] = max(rms, PRECISE_DRIFT_M) / found["extent_m"]
        found["residual_m"] = {
            name: {"median": float(np.median(v)), "max": float(v.max())}
            for name, v in (("horizontal", flat), ("vertical", high))
        }
    return found | {"statement": statement(found)}


def _plain(
    counts: dict, ids: list[str], source: np.ndarray, target: np.ndarray, drift: float = DRIFT_M
) -> dict:
    """One similarity for every photograph."""
    found = robust_similarity(source, target)
    if found is None:
        return _refused(counts, "the cameras or their positions lie at one spot or on one line")
    kept = errors(found[0], source, target) <= LEFT_OUT_M
    if kept.sum() < 3:
        return _refused(counts, "the positions do not fit where the cameras were solved")
    fit = umeyama(source[kept], target[kept])
    return _judged(counts, ids, source, target, fit, kept, drift=drift)


def _judged(
    counts: dict,
    ids: list[str],
    source: np.ndarray,
    target: np.ndarray,
    fit: tuple,
    kept: np.ndarray,
    baseline: float | None = None,
    drift: float = DRIFT_M,
) -> dict:
    """A fit and the positions it kept against the decision rule. `baseline` is the length the
    stated uncertainty is over, where it is not the whole capture's."""
    scale, rotation, shift = fit
    miss = scale * source[kept] @ rotation.T + shift - target[kept]
    flat, high = np.linalg.norm(miss[:, :2], axis=1), np.abs(miss[:, 2])
    both = np.linalg.norm(miss, axis=1)
    rms = float(np.sqrt(np.mean(both**2)))
    centred = scale * (source[kept] - source[kept].mean(axis=0)) @ rotation.T
    size = float(np.sqrt(np.mean(np.sum(centred**2, axis=1))))
    axes = np.linalg.svd(centred, full_matrices=False)[2]
    extent = float(np.ptp(centred @ axes[0]))
    width = float(np.linalg.svd(centred, compute_uv=False)[1] / math.sqrt(len(centred)))
    used = int(kept.sum())
    counts = counts | {
        "used": used,
        "left_out": [i for i, keep in zip(ids, kept, strict=True) if not keep],
        "extent_m": extent,
        "residual_m": {
            name: {"median": float(np.median(v)), "max": float(v.max())}
            for name, v in (("horizontal", flat), ("vertical", high))
        },
    }
    if used < MIN_PHOTOGRAPHS or used < MIN_KEPT_SHARE * len(ids):
        return _refused(
            counts, f"only {used} of {len(ids)} positions fit where the cameras were solved"
        )
    if float(np.median(both)) > MAX_MEDIAN_RESIDUAL_M:
        return _refused(
            counts,
            "the positions do not fit where the cameras were solved: the two typically differ by"
            f" {np.median(both):.0f} m",
        )
    if not (scale > 0 and size >= MIN_SIZE_OVER_RESIDUAL * rms):
        return _refused(
            counts,
            "the photographs were taken too close together for it: the positions and the model"
            f" differ by about {rms:.1f} m over a capture about {2 * size:.0f} m across",
        )
    # Not from random halves of the cameras: GPS errors move together over a flight, so halves
    # agree far better than the size is right. An error that grows from one end of the flight to
    # the other changes the size by its share of the flight's length.
    relative = max(rms, drift) / (baseline or extent)
    upright = width >= MIN_WIDTH_OVER_RESIDUAL * rms
    result = {
        "usable": True,
        **counts,
        "metres_per_model_unit": scale,
        "uncertainty_rel": relative,
        "rotation": rotation.tolist(),
        "source_mean": source[kept].mean(axis=0).tolist(),
        "target_mean": target[kept].mean(axis=0).tolist(),
        "up": rotation[2].tolist() if upright else None,
    }
    return result | {"statement": statement(result)}


def _when(said: object) -> float | None:
    """EXIF's `YYYY:MM:DD HH:MM:SS` as seconds, on the camera's own clock."""
    try:
        at = datetime.strptime(str(said)[:19], "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None
    # Not `timestamp()`: this machine's time zone has no part in the camera's clock.
    return (at - datetime(1970, 1, 1)).total_seconds()


def _flights(entries: list[dict]) -> np.ndarray:
    """Each photograph's flight, numbered in the order the flights began; -1 where it says no
    time. A flight is one camera's photographs with no break over `FLIGHT_BREAK_S`."""
    times: dict[str, list[tuple[float, int]]] = {}
    for i, entry in enumerate(entries):
        if (at := _when(entry.get("taken"))) is not None:
            times.setdefault(str(entry.get("camera") or ""), []).append((at, i))
    found: list[list[tuple[float, int]]] = []
    for own in times.values():
        last = -math.inf
        for at, i in sorted(own):
            if at - last > FLIGHT_BREAK_S:
                found.append([])
            found[-1].append((at, i))
            last = at
    flight = np.full(len(entries), -1)
    for number, members in enumerate(sorted(found)):
        flight[[i for _, i in members]] = number
    return flight


def _alone(source: np.ndarray, target: np.ndarray) -> tuple[tuple, np.ndarray] | None:
    """A flight's own fit and what it kept, where it would pass by itself: enough photographs,
    large enough against its miss, and not on a line."""
    found = robust_similarity(source, target)
    if found is None:
        return None
    kept = errors(found[0], source, target) <= LEFT_OUT_M
    if kept.sum() < MIN_PHOTOGRAPHS or kept.sum() < MIN_KEPT_SHARE * len(source):
        return None
    fit = umeyama(source[kept], target[kept])
    missed = errors(fit, source[kept], target[kept])
    rms = float(np.sqrt(np.mean(missed**2)))
    centred = fit[0] * (source[kept] - source[kept].mean(axis=0)) @ fit[1].T
    spread_along = np.linalg.svd(centred, compute_uv=False) / math.sqrt(len(centred))
    size = float(np.linalg.norm(spread_along))
    if not (
        fit[0] > 0
        and float(np.median(missed)) <= MAX_MEDIAN_RESIDUAL_M
        and size >= MIN_SIZE_OVER_RESIDUAL * rms
        and spread_along[1] >= MIN_WIDTH_OVER_RESIDUAL * rms
    ):
        return None
    return fit, kept


def _turn(vector: np.ndarray) -> np.ndarray:
    """The rotation about `vector` by its length, in radians."""
    angle = float(np.linalg.norm(vector))
    if angle < 1e-15:
        return np.eye(3)
    x, y, z = vector / angle
    k = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return np.eye(3) + math.sin(angle) * k + (1 - math.cos(angle)) * k @ k


def _joint(
    source: np.ndarray,
    target: np.ndarray,
    flight: np.ndarray,
    axes: list[int],
    start: tuple,
) -> tuple[tuple, np.ndarray]:
    """`target = s R source + t + offset[flight]`, least squares by Gauss and Newton from `start`.
    Flights are 0 to K-1, the offset of flight 0 is zero, and an offset moves along `axes` only."""
    middle = source.mean(axis=0)
    x = source - middle
    scale, rotation, shift = start
    shift = shift + scale * rotation @ middle
    count = int(flight.max()) + 1
    offset = np.zeros((count, 3))
    left = target - (scale * x @ rotation.T + shift)
    for f in range(1, count):
        for a in axes:
            offset[f, a] = np.median(left[flight == f, a]) - np.median(left[flight == 0, a])
    for _ in range(50):
        turned = x @ rotation.T
        miss = scale * turned + shift + offset[flight] - target
        jacobian = np.zeros((len(x), 3, 7 + (count - 1) * len(axes)))
        for a in range(3):
            jacobian[:, :, a] = scale * np.cross(np.eye(3)[a], turned)
        jacobian[:, :, 3] = scale * turned
        jacobian[:, :, 4:7] = np.eye(3)
        for f in range(1, count):
            for n, a in enumerate(axes):
                jacobian[flight == f, a, 7 + (f - 1) * len(axes) + n] = 1.0
        step = np.linalg.lstsq(jacobian.reshape(3 * len(x), -1), -miss.ravel(), rcond=None)[0]
        rotation = _turn(step[:3]) @ rotation
        scale *= math.exp(step[3])
        shift = shift + step[4:7]
        offset[1:, axes] += step[7:].reshape(count - 1, len(axes))
        if np.abs(step).max() < 1e-10:
            break
    return (scale, rotation, shift - scale * rotation @ middle), offset


def _differ(own: list[tuple], sideways: np.ndarray) -> str | None:
    """How flights differ in what a new height reading does not explain; None where they agree."""
    for (a, _, _), (b, _, _) in combinations(own, 2):
        if abs(a / b - 1) > FLIGHTS_SIZE_SHARE:
            return f"the flights differ in size by {abs(a / b - 1) * 100:.1f}%"
    for (_, a, _), (_, b, _) in combinations(own, 2):
        angle = math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(a @ b.T) - 1) / 2))))
        if angle > FLIGHTS_TURN_DEG:
            return f"the flights differ by {angle:.0f} degrees in which way is up or north"
    apart = max(float(np.linalg.norm(a - b)) for a, b in combinations(sideways, 2))
    if apart > FLIGHTS_SIDEWAYS_M:
        return f"the flights stand {_metres(apart)} apart sideways"
    return None


def _by_flight(
    counts: dict,
    ids: list[str],
    source: np.ndarray,
    target: np.ndarray,
    flight: np.ndarray,
) -> dict | str | None:
    """One similarity, and for each flight a height and a small drift sideways of its own. A
    flight that cannot be judged by itself is left out. None where there is nothing to split; a
    reason where the flights do not agree."""
    judged, own, members = [], [], np.zeros(len(ids), bool)
    label = np.full(len(ids), -1)
    for f in range(int(flight.max()) + 1):
        at = np.flatnonzero(flight == f)
        if found := _alone(source[at], target[at]):
            label[at] = len(judged)
            judged.append(at)
            own.append(found[0])
            members[at[found[1]]] = True
    if len(judged) < 2:
        return None
    every = label >= 0
    largest = max(range(len(judged)), key=lambda k: int(members[judged[k]].sum()))

    def fitted(kept: np.ndarray) -> tuple:
        # Sideways too: a receiver drifts by a metre or two between flights, and over a small site
        # one place for both bends the fit. `_differ` has the limit, so a wrong join cannot hide.
        fit, offset = _joint(source[kept], target[kept], label[kept], [0, 1, 2], own[largest])
        return fit, offset, target - np.where(every[:, None], offset[np.maximum(label, 0)], 0.0)

    kept = members
    for _ in range(3):
        fit, _, level = fitted(kept)
        kept = every & (errors(fit, source, level) <= LEFT_OUT_M)
        if any(kept[at].sum() < MIN_PHOTOGRAPHS for at in judged):
            return None
    fit, offset, level = fitted(kept)
    sideways = offset[:, :2]
    if why := _differ(own, sideways):
        return why
    heights = offset[:, 2]
    jump = float(np.ptp(heights))
    high = (fit[0] * source @ fit[1].T + fit[2] - level)[kept, 2]
    if jump < max(FLIGHT_JUMP_M, JUMP_OVER_SCATTER * float(np.sqrt(np.mean(high**2)))):
        return None
    flat = [fit[0] * source[at][kept[at]] @ fit[1].T for at in judged]
    baseline = max(float(np.linalg.norm(np.ptp(p[:, :2], axis=0))) for p in flat)
    result = _judged(counts, ids, source, level, fit, kept, baseline)
    if not result["usable"]:
        return None
    result["flights"] = {
        "count": len(judged),
        "offsets_m": heights.tolist(),
        "jump_m": jump,
        "sideways_m": max(float(np.linalg.norm(a - b)) for a, b in combinations(sideways, 2)),
        "not_judged": int((~every).sum()),
        "untimed": int((flight < 0).sum()),
    }
    return result | {"statement": statement(result)}
