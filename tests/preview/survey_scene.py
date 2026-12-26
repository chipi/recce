"""A textured ground seen from above, flat or with blocks standing on it, rendered by ray casting.

World z points away from the cameras: they stand at negative z and look toward +z. Pure numpy and
OpenCV; the photographs are made at test time.
"""

from pathlib import Path

import cv2
import numpy as np
from PIL import ExifTags, Image

W, H, FOCAL = 1000, 750, 700.0
HEIGHT = 2.5  # camera above the ground, metres
_EXTENT = 8.0
_TEXELS = 3000


def _texture(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    tex = np.zeros((_TEXELS, _TEXELS), np.float32)
    for s in (4, 9, 23, 61):
        noise = rng.random((_TEXELS // s, _TEXELS // s)).astype(np.float32)
        tex += cv2.resize(noise, (_TEXELS, _TEXELS), interpolation=cv2.INTER_CUBIC)
    return cv2.normalize(tex, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)


_GROUND = _texture(3)
_TOPS = _texture(4)
# (depth, x0, x1, y0, y1): the ground, then blocks whose tops stand up to 0.9 m above it.
FLAT = ((0.0, -4, 4, -4, 4),)
BLOCKS = (
    *FLAT,
    (-0.9, -1.2, -0.6, -0.5, 0.1),
    (-0.6, -0.2, 0.5, 0.2, 0.8),
    (-0.4, 0.7, 1.4, -0.7, -0.1),
    (-0.75, -0.5, 0.0, -0.9, -0.4),
)


def look(centre: np.ndarray, target: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """World-to-camera rotation and translation, OpenCV axes."""
    z = target - centre
    z = z / np.linalg.norm(z)
    x = np.cross(z, [0.0, 1.0, 0.0])
    x = x / np.linalg.norm(x)
    rot = np.stack([x, np.cross(z, x), z])
    return rot, -rot @ centre


def render(centre, target, surfaces=FLAT, focal: float = FOCAL) -> np.ndarray:
    centre = np.asarray(centre, float)
    rot, _ = look(centre, np.asarray(target, float))
    u, v = np.meshgrid(np.arange(W), np.arange(H))
    rays = np.stack([(u - W / 2) / focal, (v - H / 2) / focal, np.ones(u.shape)], axis=-1) @ rot
    out = np.full((H, W), 127, np.uint8)
    best = np.full((H, W), np.inf)
    for i, (z, x0, x1, y0, y1) in enumerate(surfaces):
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (z - centre[2]) / rays[..., 2]
        hit = centre + t[..., None] * rays
        x, y = hit[..., 0], hit[..., 1]
        inside = (t > 0) & (t < best) & (x >= x0) & (x < x1) & (y >= y0) & (y < y1)
        scale = _TEXELS / _EXTENT
        map_x = ((x + _EXTENT / 2) * scale).astype(np.float32)
        map_y = ((y + _EXTENT / 2) * scale).astype(np.float32)
        sampled = cv2.remap(_TOPS if i else _GROUND, map_x, map_y, cv2.INTER_LINEAR)
        out[inside] = sampled[inside]
        best[inside] = t[inside]
    return out


def save(path: Path, gray: np.ndarray, f35: int | None = None) -> Path:
    exif = Image.Exif()
    if f35:
        exif[ExifTags.IFD.Exif] = {ExifTags.Base.FocalLengthIn35mmFilm: f35}
        exif[ExifTags.Base.Make] = "Acme"
    Image.fromarray(gray).convert("RGB").save(path, quality=95, exif=exif)
    return path


def grid(folder: Path, tilt: float = 0.0, surfaces=FLAT, f35=None, focal=FOCAL) -> list[Path]:
    """Twelve photographs over the ground, each looking straight down but for `tilt` metres of
    random aim at the ground (0.06 is 1 to 2 degrees, 1.2 about 25)."""
    rng = np.random.default_rng(3)
    paths = []
    spots = [(x, y) for y in (-0.6, 0.0, 0.6) for x in (-1.0, -0.33, 0.33, 1.0)]
    for i, (x, y) in enumerate(spots):
        centre = np.array([x, y, -HEIGHT + rng.normal(0, 0.01)])
        aim = np.array([x, y, 0.0]) + np.array([*rng.normal(0, tilt, 2), 0.0])
        image = render(centre, aim, surfaces, focal)
        paths.append(save(folder / f"{i:02d}.jpg", image, f35))
    return paths


def turning(folder: Path, step: float, count: int = 8, baseline: float = 0.0, surfaces=FLAT):
    """Photographs turning `step` degrees each, from one spot, or `baseline` metres apart."""
    paths = []
    for i in range(count):
        centre = np.array([baseline * i, 0.0, -HEIGHT])
        angle = np.radians(step * (i - count / 2))
        aim = centre + np.array([np.tan(angle) * HEIGHT, 0.1, HEIGHT])
        paths.append(save(folder / f"{i:02d}.jpg", render(centre, aim, surfaces)))
    return paths
