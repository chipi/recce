"""A textured room corner rendered by ray casting: enough structure for SIFT and a real model.

Three orthogonal planes (floor z=0, walls x=0 and y=0), each with its own noise texture, seen from
cameras on an arc. World z up; cameras look down at the corner. Pure numpy and OpenCV; the images
are made at test time, so nothing binary is committed.
"""

import math
from pathlib import Path

import cv2
import numpy as np

W, H, FOCAL = 320, 240, 300.0
CX, CY = (W - 1) / 2, (H - 1) / 2  # pixel-centre origin: the centre of the top-left pixel is (0, 0)
TEXELS_PER_M = 120.0
EXTENT_M = 3.0
TARGET = np.array([0.8, 0.8, 0.6])


def _texture(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    size = int(EXTENT_M * TEXELS_PER_M)
    img = np.zeros((size, size), np.float32)
    for sigma, weight in ((1.2, 1.0), (3.0, 1.0), (8.0, 0.8)):
        layer = cv2.GaussianBlur(rng.normal(size=(size, size)).astype(np.float32), (0, 0), sigma)
        img += weight * layer / layer.std()
    img = (img - img.min()) / (img.max() - img.min())
    return (img * 255).astype(np.uint8)


_NAMES = ("floor", "wall_x", "wall_y")
_TEXTURES = {name: _texture(seed) for seed, name in enumerate(_NAMES)}
# The same room with other surfaces: a second scene in the same frame that shares no features.
_OTHER = {name: _texture(10 + seed) for seed, name in enumerate(_NAMES)}


def look_at(centre: np.ndarray, target: np.ndarray = TARGET) -> tuple[np.ndarray, np.ndarray]:
    """World-to-camera rotation and translation, OpenCV axes (z forward, y down)."""
    z = target - centre
    z = z / np.linalg.norm(z)
    x = np.cross(z, np.array([0.0, 0.0, 1.0]))
    x = x / np.linalg.norm(x)
    y = np.cross(z, x)
    rot = np.stack([x, y, z])
    return rot, -rot @ centre


def arc_centre(azimuth_deg: float, radius: float = 4.2, elevation_deg: float = 35.0) -> np.ndarray:
    az, el = math.radians(azimuth_deg), math.radians(elevation_deg)
    offset = radius * np.array(
        [math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)]
    )
    return TARGET + offset


def render(centre: np.ndarray, other: bool = False) -> np.ndarray:
    """A grey image of the corner as seen from `centre`, looking at `TARGET`."""
    rot, _ = look_at(centre)
    u, v = np.meshgrid(np.arange(W), np.arange(H))
    rays_cam = np.stack([(u - CX) / FOCAL, (v - CY) / FOCAL, np.ones_like(u, float)], axis=-1)
    rays = rays_cam @ rot  # camera-to-world: row vectors times R (R is world-to-camera)
    out = np.full((H, W), 128, np.uint8)
    best = np.full((H, W), np.inf)
    for axis, name in ((2, "floor"), (0, "wall_x"), (1, "wall_y")):
        with np.errstate(divide="ignore", invalid="ignore"):
            t = -centre[axis] / rays[..., axis]
        hit = centre + t[..., None] * rays
        others = [a for a in range(3) if a != axis]
        inside = (
            (t > 0)
            & (hit[..., others[0]] >= 0)
            & (hit[..., others[0]] < EXTENT_M)
            & (hit[..., others[1]] >= 0)
            & (hit[..., others[1]] < EXTENT_M)
            & (t < best)
        )
        map_x = (hit[..., others[0]] * TEXELS_PER_M).astype(np.float32)
        map_y = (hit[..., others[1]] * TEXELS_PER_M).astype(np.float32)
        sampled = cv2.remap((_OTHER if other else _TEXTURES)[name], map_x, map_y, cv2.INTER_LINEAR)
        out[inside] = sampled[inside]
        best[inside] = t[inside]
    return out


def noise_image(seed: int = 99) -> np.ndarray:
    """An image of nothing the scene contains: it cannot join the model."""
    rng = np.random.default_rng(seed)
    img = cv2.GaussianBlur(rng.normal(size=(H, W)).astype(np.float32), (0, 0), 2.0)
    img = (img - img.min()) / (img.max() - img.min())
    return (img * 255).astype(np.uint8)


def write_jpeg(path: Path, gray: np.ndarray) -> Path:
    cv2.imwrite(str(path), gray, [cv2.IMWRITE_JPEG_QUALITY, 95])
    return path


def arkit_record(centre: np.ndarray) -> dict:
    """The camera pose as ARKit writes it: camera-to-world, OpenGL axes, y-up world."""
    rot, _ = look_at(centre)
    cam_to_world_cv = rot.T
    gl_from_cv = np.diag([1.0, -1.0, -1.0])
    z_to_y_up = np.array([[1.0, 0, 0], [0, 0, 1.0], [0, -1.0, 0]])  # (x, y, z) -> (x, z, -y)
    rot_gl = z_to_y_up @ cam_to_world_cv @ gl_from_cv
    pos = z_to_y_up @ centre
    x, y, z, w = _quat(rot_gl)
    return {
        "position": {"x": float(pos[0]), "y": float(pos[1]), "z": float(pos[2])},
        "orientation": {"x": x, "y": y, "z": z, "w": w},
    }


def _quat(m: np.ndarray) -> tuple[float, float, float, float]:
    from recon.capture_set import matrix_to_quat

    return matrix_to_quat(tuple(tuple(float(v) for v in row) for row in m))  # type: ignore[arg-type]


def render_depth(centre: np.ndarray) -> np.ndarray:
    """Depth along the optical axis, in millimetres, as a 16-bit image; 0 where nothing is hit."""
    rot, _ = look_at(centre)
    u, v = np.meshgrid(np.arange(W), np.arange(H))
    rays_cam = np.stack([(u - CX) / FOCAL, (v - CY) / FOCAL, np.ones_like(u, float)], axis=-1)
    rays = rays_cam @ rot
    best = np.full((H, W), np.inf)
    for axis in (2, 0, 1):
        with np.errstate(divide="ignore", invalid="ignore"):
            t = -centre[axis] / rays[..., axis]
        hit = centre + t[..., None] * rays
        others = [a for a in range(3) if a != axis]
        inside = (
            (t > 0)
            & (hit[..., others[0]] >= 0)
            & (hit[..., others[0]] < EXTENT_M)
            & (hit[..., others[1]] >= 0)
            & (hit[..., others[1]] < EXTENT_M)
            & (t < best)
        )
        best[inside] = t[inside]
    # The rays have unit z in the camera, so the ray parameter is the depth along the axis.
    return np.where(np.isfinite(best), best * 1000.0, 0).round().astype(np.uint16)


def write_depth(path: Path, depth_mm: np.ndarray) -> Path:
    cv2.imwrite(str(path), depth_mm)
    return path
