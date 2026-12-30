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
"""

from __future__ import annotations

import math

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


def offsets(fixes: dict[str, dict]) -> tuple[dict[str, dict], dict] | None:
    """What a node is given of the photographs' positions, and the origin that stays here: each
    one with an altitude as metres from their mean, with the file's own error figures. None when
    no photograph has a position with an altitude."""
    keys = [k for k, f in fixes.items() if "altitude_m" in f]
    if not keys:
        return None
    found, origin = local([fixes[k] for k in keys])
    said = {}
    for key, (east, north, up) in zip(keys, found.tolist(), strict=True):
        errors_said = {n: fixes[key][n] for n in ("h_error_m", "dop") if n in fixes[key]}
        said[key] = {"east": east, "north": north, "up": up, **errors_said}
    return said, origin


def georeference(origin: dict, offset: list[float]) -> dict:
    """The datasheet's `frame.georeference`: where the model's zero is, `offset` east, north and
    up metres from `origin`."""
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
        " checked).",
    }


def _refused(counts: dict, reason: str) -> dict:
    return {
        "usable": False,
        **counts,
        "statement": f"GPS in the photographs' files did not give a size: {reason}.",
    }


def _metres(value: float) -> str:
    return f"{value:.1f} m" if value < 10 else f"{value:.0f} m"


def statement(found: dict) -> str | None:
    """A usable result in words, from its figures; None where they are not all there."""
    residual, extent = found.get("residual_m"), found.get("extent_m")
    if not residual or not extent:
        return None
    return (
        "Metres from the GPS in the photographs' files. The GPS positions and the model typically"
        f" differ by {_metres(residual['horizontal']['median'])} sideways and"
        f" {_metres(residual['vertical']['median'])} in height, over {_metres(extent)}."
        f" {UNKNOWN_ERROR}"
    )


def evaluate(cameras: list[dict], positions: dict[str, dict]) -> dict | None:
    """`cameras` are the solved ones (`photo_id`, `position` in model units), `positions` the
    photographs' `east`, `north`, `up` metres by the same id. None when no placed photograph
    carries one: there is then nothing to say."""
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
    found = robust_similarity(source, target)
    if found is None:
        return _refused(counts, "the cameras or their positions lie at one spot or on one line")
    kept = errors(found[0], source, target) <= LEFT_OUT_M
    if kept.sum() < 3:
        return _refused(counts, "the positions do not fit where the cameras were solved")
    scale, rotation, shift = umeyama(source[kept], target[kept])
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
    counts |= {
        "used": used,
        "left_out": [c["photo_id"] for c, keep in zip(usable, kept, strict=True) if not keep],
        "extent_m": extent,
        "residual_m": {
            name: {"median": float(np.median(v)), "max": float(v.max())}
            for name, v in (("horizontal", flat), ("vertical", high))
        },
    }
    if used < MIN_PHOTOGRAPHS or used < MIN_KEPT_SHARE * len(usable):
        return _refused(
            counts, f"only {used} of {len(usable)} positions fit where the cameras were solved"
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
    relative = max(rms, DRIFT_M) / extent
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
