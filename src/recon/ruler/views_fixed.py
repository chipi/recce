"""The fixed views, and the box that open boundaries are measured against: functions of the
mesh's extent, the up axis and the cameras, so that two reconstructions of one set, however each
lies in its own frame, are looked at alike."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from recon.ruler.load import Camera

CELL = (800, 600)  # width, height of one picture of the panel
FILL = 0.85  # how much of its cell the model's box fills
FOV_Y_DEG = 40.0
ELEVATION_DEG = 35.0
PERCENTILES = (0.5, 99.5)
# Spread along the two ground axes closer than this: the cameras stand round a ring and have no
# main direction of their own.
NO_MAIN_AXIS = 1.1
# Cameras whose viewing directions are this close to their mean, nine in ten, look one way.
ONE_WAY_DEG = 35.0
# Camera centres lie in a plane when the spread across it is this share of the next spread at
# most, and not on a line when that one is this share of the largest at least (as variances).
_FLAT, _NOT_A_LINE = 0.1, 0.05
# Less of a direction than this decides no sign.
_LEANS = 0.15


@dataclass
class Frame:
    basis: np.ndarray  # rows: azimuth zero, its quarter turn, up
    low: np.ndarray  # the box, in the basis
    high: np.ndarray
    up_from: str
    azimuth_from: str
    axis_ratio: float | None
    inside: bool = False  # most cameras stand inside the box: the model is a room

    @property
    def centre(self) -> np.ndarray:
        return (self.low + self.high) / 2 @ self.basis

    @property
    def diagonal(self) -> float:
        return float(np.linalg.norm(self.high - self.low))

    def corners(self) -> np.ndarray:
        pick = np.array([[i >> a & 1 for a in range(3)] for i in range(8)])
        return np.where(pick, self.high, self.low) @ self.basis


def up_axis(sheet: dict) -> tuple[np.ndarray, str]:
    said = (sheet.get("frame") or {}).get("up")
    if isinstance(said, str) and len(said) == 2 and said[0] in "+-" and said[1] in "xyz":
        up = np.zeros(3)
        up["xyz".index(said[1])] = 1.0 if said[0] == "+" else -1.0
        return up, f"datasheet.frame.up {said}"
    return np.array([0.0, 0.0, 1.0]), "+z assumed: the datasheet states no up axis"


def _unit(vector: np.ndarray) -> np.ndarray:
    return vector / np.linalg.norm(vector)


def up_from_cameras(cameras: list[Camera] | None) -> tuple[np.ndarray, str] | None:
    """Which way is up as the cameras tell it, so that they are above what they see; None where
    they do not tell. Cameras that look one way (a drone straight down, a wall walked along) are
    looking down at it. Else, cameras standing in a plane give its normal, signed so that they
    look down on the whole, or as they were held. Else the way they were held."""
    if not cameras:
        return None
    looking = np.array([c.rotation[:, 2] for c in cameras])
    held = -np.array([c.rotation[:, 1] for c in cameras]).mean(axis=0)
    ahead = looking.mean(axis=0)
    if np.linalg.norm(ahead) > 1e-9:
        off = np.degrees(np.arccos(np.clip(looking @ _unit(ahead), -1, 1)))
        if np.percentile(off, 90) < ONE_WAY_DEG:
            return -_unit(ahead), "against the cameras' mean viewing direction: they look one way"
    if len(cameras) >= 3:
        centres = np.array([c.position for c in cameras])
        spread, axes = np.linalg.eigh(np.cov((centres - centres.mean(axis=0)).T))
        if spread[0] <= _FLAT * spread[1] and spread[1] >= _NOT_A_LINE * spread[2]:
            normal = axes[:, 0]
            said = "the normal of the plane the cameras stand in, "
            if abs(ahead @ normal) > _LEANS:
                return -np.sign(ahead @ normal) * normal, said + "so that they look down"
            if abs(held @ normal) > _LEANS:
                return np.sign(held @ normal) * normal, said + "as they were held"
    if np.linalg.norm(held) > 2 * _LEANS:
        return _unit(held), "as the cameras were held: the mean of their pictures' up"
    return None


def view_up(sheet: dict, cameras: list[Camera] | None) -> tuple[np.ndarray, str]:
    """The up of the fixed views: what the datasheet states, else what the cameras tell."""
    stated, said = up_axis(sheet)
    if (sheet.get("frame") or {}).get("up"):
        return stated, said
    found = up_from_cameras(cameras)
    if found:
        return found[0], f"the datasheet states no up axis; {found[1]}"
    return stated, said


def _level(vector: np.ndarray, up: np.ndarray) -> np.ndarray:
    return vector - np.multiply.outer(vector @ up, up)


def azimuth_zero(up: np.ndarray, cameras: list[Camera] | None) -> tuple[np.ndarray, str, float]:
    """The main direction of the camera centres on the ground plane, towards the side their
    spread is skewed to (of an even spread, the side of the first photograph by id), and how
    much longer that direction is than the one across it. Cameras round a ring have no main
    direction: there it is towards the first photograph by id."""
    if cameras and len(cameras) > 1:
        centres = np.array([c.position for c in sorted(cameras, key=lambda c: c.key)])
        level = _level(centres - centres.mean(axis=0), up)
        _, spread, axes = np.linalg.svd(level, full_matrices=False)
        if spread[0] > 0:
            ratio = float(spread[0] / spread[1]) if spread[1] > 0 else 1e9
            if ratio < NO_MAIN_AXIS:
                off = np.linalg.norm(level, axis=1) > 1e-3 * spread[0]
                first = level[int(np.argmax(off))]
                said = "a ring of cameras: mean camera towards the first photograph's"
                return first / np.linalg.norm(first), said, ratio
            along = level @ axes[0]
            skew = float(np.sum(along**3))
            if abs(skew) < 1e-6 * float(np.sum(np.abs(along) ** 3)):
                skew = float(along[np.argmax(np.abs(along) > 1e-6 * spread[0])])
            zero = axes[0] * (1.0 if skew >= 0 else -1.0)
            return zero, "the main axis of the camera centres on the ground plane", ratio
    axis = np.eye(3)[int(np.argmin(np.abs(up)))]
    towards = _level(axis, up)
    return towards / np.linalg.norm(towards), "a model axis: the cameras give no direction", None


def _framed(up: np.ndarray, up_from: str, meshes: list, cameras: list[Camera] | None) -> Frame:
    zero, azimuth_from, ratio = azimuth_zero(up, cameras)
    basis = np.array([zero, np.cross(up, zero), up])
    local = np.concatenate([np.asarray(m.vertices) for m in meshes]) @ basis.T
    low, high = np.percentile(local, PERCENTILES, axis=0)
    inside = False
    if cameras:
        stand = np.array([c.position for c in cameras]) @ basis.T
        inside = bool(np.mean(np.all((stand >= low) & (stand <= high), axis=1)) > 0.5)
    return Frame(basis, low, high, up_from, azimuth_from, ratio, inside)


def frame(sheet: dict, meshes: list, cameras: list[Camera] | None) -> Frame:
    """The box that boundary lengths are measured against: up as the datasheet states it."""
    return _framed(*up_axis(sheet), meshes, cameras)


def view_frame(sheet: dict, meshes: list, cameras: list[Camera] | None) -> Frame:
    """The box the fixed views are taken of, for a person to look at: no figure is made of it."""
    return _framed(*view_up(sheet, cameras), meshes, cameras)


def _look(name: str, away: np.ndarray, up: np.ndarray, at: Frame) -> Camera:
    """A camera that looks along `-away` with the whole box in the middle of its picture."""
    distance = at.diagonal / 2 / np.sin(np.radians(FOV_Y_DEG / 2))
    eye = at.centre + distance * away
    z = -away
    x = np.cross(z, up)
    x /= np.linalg.norm(x)
    rotation = np.column_stack([x, np.cross(z, x), z])
    local = (at.corners() - eye) @ rotation
    seen = local[:, :2] / local[:, 2:]
    low, high = seen.min(axis=0), seen.max(axis=0)
    width, height = CELL
    focal = float(FILL * min(width / (high[0] - low[0]), height / (high[1] - low[1])))
    cx, cy = np.array([width, height]) / 2 - focal * (low + high) / 2
    return Camera("", name, rotation, eye, focal, focal, float(cx), float(cy), width, height)


def camera_views(cameras: list[Camera], shares: list[dict]) -> dict[str, tuple[Camera, float]]:
    """The cameras the panel stands at, by role, each with the share of its picture the main mesh
    covers: the one covered most, and the one whose share is nearest the median of all. Of
    cameras that tie, the lower photograph id."""
    share = {(s["run_id"], s["photo_id"]): s["covered_share"] for s in shares}
    ranked = sorted(cameras, key=lambda c: (c.photo_id, c.run_id))
    median = float(np.median([share[c.key] for c in ranked]))
    chosen = {
        "best covered": max(ranked, key=lambda c: share[c.key]),
        "typical": min(ranked, key=lambda c: abs(share[c.key] - median)),
    }
    return {role: (c, share[c.key]) for role, c in chosen.items()}


def views(at: Frame) -> list[Camera]:
    """Four from around and one from the top. `photo_id` is the view's name."""
    zero, quarter, up = at.basis
    out = []
    lift = np.radians(ELEVATION_DEG)
    for degrees in (0, 90, 180, 270):
        turn = np.radians(degrees)
        away = np.cos(lift) * (np.cos(turn) * zero + np.sin(turn) * quarter) + np.sin(lift) * up
        out.append(_look(f"around {degrees}", away, up, at))
    out.append(_look("top", up, zero, at))
    return out
