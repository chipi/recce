"""Texture a fused mesh with the photographs: each face takes the photograph that sees it best.

Portable (numpy, trimesh, Pillow): Open3D's `project_images_to_albedo` runs only on x86-64.

For every view, the mesh's vertices are projected with its pose and intrinsics. A vertex counts as
seen when it is in front of the camera, inside the image, and its distance agrees with the view's
own LiDAR depth there: within the nearest and farthest depth of a 3 x 3 window, widened by
`OCCLUSION_M` or 2% of the distance (so nothing is painted from a view it hides behind, and a vertex
on a silhouette is not rejected for landing on the far side of a depth edge). A face is seen by a
view when all three vertices are; its score is how squarely and how closely the view sees it. Each
face takes its best view, then neighbour voting removes the speckle of single faces painted from a
slightly misaligned photograph. Views that texture only a few faces are dropped and their faces go
to the next best kept view, so the file carries fewer images.

Each kept photograph is colour-corrected to the fused vertex colours (one gain per channel, in
linear light: the fused colour is an average of many views, so it is consistent where single
photographs differ in exposure; it lacks their detail, so only the levels are compared, never
fitted sample against sample), cropped to the part it textures, and
written as one glTF primitive with a plain material (base colour factor 1, metallic 0). Faces no
view sees keep their vertex colour. No blending across views: seams show where the chosen view
changes.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

import numpy as np
import trimesh
from PIL import Image

OCCLUSION_M = 0.05
OCCLUSION_RELATIVE = 0.02
# Faces seen at more than this angle from straight on are not textured from that view.
MAX_ANGLE_DEG = 75.0
# Rounds of neighbour voting: a face takes its neighbours' most common view when that view sees it
# too.
SMOOTH_ROUNDS = 6
# A view kept for fewer faces than this costs a whole image in the file for little; its faces go to
# the next best kept view.
MIN_FACES_PER_VIEW = 200
GAIN_RANGE = (0.5, 2.0)
# Samples at or beyond these encoded levels are clipped and say nothing about exposure.
CLIPPED = (2 / 255, 253 / 255)
MIN_GAIN_SAMPLES = 10


@dataclass
class View:
    key: str
    image: Image.Image  # RGB, any size
    k: np.ndarray  # 3x3 for `image` as given
    world_to_cam: np.ndarray  # 4x4, OpenCV camera axes
    depth_m: np.ndarray | None  # the view's depth map, metres, any size (0 for no data)


def _project(view: View, vertices: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Pixel coordinates (float32) and a seen-mask for every vertex in one view."""
    cam = vertices @ view.world_to_cam[:3, :3].T + view.world_to_cam[:3, 3]
    z = cam[:, 2]
    front = z > 1e-3
    uv = np.full((len(vertices), 2), -1.0, dtype=np.float32)
    uv[front] = (cam[front, :2] / z[front, None]) @ view.k[:2, :2].T + view.k[:2, 2]
    w, h = view.image.size
    seen = front & (uv[:, 0] >= 0) & (uv[:, 0] < w) & (uv[:, 1] >= 0) & (uv[:, 1] < h)
    if view.depth_m is not None:
        d = view.depth_m
        dh, dw = d.shape
        px = np.clip((uv[:, 0] * dw / w).astype(int), 0, dw - 1)
        py = np.clip((uv[:, 1] * dh / h).astype(int), 0, dh - 1)
        near = np.full(len(vertices), np.inf)
        far = np.zeros(len(vertices))
        for oy in (-1, 0, 1):
            for ox in (-1, 0, 1):
                s = d[np.clip(py + oy, 0, dh - 1), np.clip(px + ox, 0, dw - 1)]
                valid = s > 0
                near = np.where(valid, np.minimum(near, s), near)
                far = np.where(valid, np.maximum(far, s), far)
        tol = np.maximum(OCCLUSION_M, OCCLUSION_RELATIVE * z)
        seen &= np.isfinite(near) & (z >= near - tol) & (z <= far + tol)
    return uv, seen


def _scores(vertices: np.ndarray, faces: np.ndarray, views: list[View]) -> np.ndarray:
    """Per view and face, how well the view sees the face (0 for not at all), float16."""
    tri = vertices[faces]
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    centres = tri.mean(axis=1)
    cos_min = np.cos(np.radians(MAX_ANGLE_DEG))
    out = np.zeros((len(views), len(faces)), dtype=np.float16)
    for i, view in enumerate(views):
        _, seen = _project(view, vertices)
        ok = seen[faces].all(axis=1)
        to_cam = np.linalg.inv(view.world_to_cam)[:3, 3] - centres
        dist = np.linalg.norm(to_cam, axis=1)
        cos = np.abs(np.einsum("ij,ij->i", normals, to_cam)) / np.maximum(dist, 1e-9)
        out[i] = np.where(ok & (cos >= cos_min), cos / np.maximum(dist, 0.1), 0.0)
    return out


def _best(scores: np.ndarray, keep: np.ndarray) -> np.ndarray:
    masked = np.where(keep[:, None], scores, 0)
    best = masked.argmax(axis=0)
    return np.where(masked.max(axis=0) > 0, best, -1)


def choose_views(
    vertices: np.ndarray, faces: np.ndarray, views: list[View], min_faces: int = MIN_FACES_PER_VIEW
) -> np.ndarray:
    """Per face, the index of the view that textures it (-1 for none)."""
    scores = _scores(vertices, faces, views)
    best = smooth(_best(scores, np.ones(len(views), bool)), faces, scores > 0)
    if min_faces > 0:
        counts = np.bincount(best[best >= 0], minlength=len(views))
        keep = counts >= min_faces
        if keep.any() and not keep.all():
            best = smooth(_best(scores, keep), faces, (scores > 0) & keep[:, None])
    return best


def smooth(best: np.ndarray, faces: np.ndarray, sees: np.ndarray, rounds: int = SMOOTH_ROUNDS):
    """Neighbour voting over shared edges: a face switches to its neighbours' most common view when
    that view also sees it."""
    if len(faces) == 0 or rounds <= 0:
        return best
    adjacency = trimesh.graph.face_adjacency(faces=faces)
    if len(adjacency) == 0:
        return best
    a, b = adjacency[:, 0], adjacency[:, 1]
    n_views = sees.shape[0]
    for _ in range(rounds):
        votes = np.zeros((len(faces), n_views + 1), dtype=np.int32)
        np.add.at(votes, (a, best[b] + 1), 1)
        np.add.at(votes, (b, best[a] + 1), 1)
        votes[:, 0] = 0  # "no view" does not win a vote
        choice = votes.argmax(axis=1) - 1
        ok = choice >= 0
        ok[ok] = sees[choice[ok], np.nonzero(ok)[0]]
        keep_own = votes[np.arange(len(faces)), best + 1] >= votes.max(axis=1)
        switch = ok & ~keep_own & (best >= 0)
        if not switch.any():
            break
        best = np.where(switch, choice, best)
    return best


def _linear(v: np.ndarray) -> np.ndarray:
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)


def _encoded(v: np.ndarray) -> np.ndarray:
    return np.where(v <= 0.0031308, v * 12.92, 1.055 * np.maximum(v, 0) ** (1 / 2.4) - 0.055)


def colour_gain(sampled: np.ndarray, target: np.ndarray) -> np.ndarray:
    """Per channel linear-light gain that takes `sampled` to the level of `target`, both sRGB in
    0..1. The levels are means of the encoded values: the target is a blur of encoded colours,
    which keeps that mean but not the mean of the linear values."""
    out = np.ones(3)
    low, high = CLIPPED
    for c in range(3):
        x, y = sampled[:, c], target[:, c]
        use = (x > low) & (x < high) & (y > low) & (y < high)
        if use.sum() >= MIN_GAIN_SAMPLES:
            out[c] = np.clip(_linear(y[use].mean()) / _linear(x[use].mean()), *GAIN_RANGE)
    return out


def _apply_gain(rgb: np.ndarray, gain: np.ndarray) -> np.ndarray:
    levels = _linear(np.arange(256) / 255.0)
    tables = np.clip(_encoded(np.clip(levels[:, None] * gain, 0, 1)) * 255 + 0.5, 0, 255)
    return tables.astype(np.uint8)[rgb, np.arange(3)]


def _sample(image: np.ndarray, uv: np.ndarray) -> np.ndarray:
    h, w = image.shape[:2]
    x = np.clip(uv[:, 0].astype(int), 0, w - 1)
    y = np.clip(uv[:, 1].astype(int), 0, h - 1)
    return image[y, x].astype(np.float32) / 255.0


def _jpeg(image: Image.Image) -> tuple[Image.Image, int]:
    """Reopened from JPEG so trimesh writes it as JPEG, not PNG; with its size in bytes."""
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=88)
    size = buf.tell()
    buf.seek(0)
    return Image.open(buf), size


def textured_scene(
    vertices: np.ndarray,
    faces: np.ndarray,
    colours: np.ndarray | None,
    views: list[View],
    image_scale: float = 0.5,
    colour_correct: bool = True,
    min_faces: int = MIN_FACES_PER_VIEW,
) -> tuple[trimesh.Scene, dict]:
    """A scene with one textured primitive per kept photograph and the rest vertex-coloured."""
    best = choose_views(vertices, faces, views, min_faces)
    scene = trimesh.Scene()
    used = 0
    image_bytes = 0
    for i, view in enumerate(views):
        mine = np.nonzero(best == i)[0]
        if len(mine) == 0:
            continue
        used += 1
        keep_v, local = np.unique(faces[mine].reshape(-1), return_inverse=True)
        uv, _ = _project(view, vertices[keep_v])
        rgb = np.asarray(view.image.convert("RGB"))
        if colour_correct and colours is not None:
            rgb = _apply_gain(rgb, colour_gain(_sample(rgb, uv), colours[keep_v]))
        # Crop to what this view textures, then scale.
        h, w = rgb.shape[:2]
        x0, y0 = np.floor(uv.min(axis=0)).astype(int) - 2
        x1, y1 = np.ceil(uv.max(axis=0)).astype(int) + 2
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
        crop = Image.fromarray(rgb[y0:y1, x0:x1])
        cw, ch = crop.size
        tex, size = _jpeg(
            crop.resize((max(1, round(cw * image_scale)), max(1, round(ch * image_scale))))
        )
        image_bytes += size
        local_uv = np.empty_like(uv)
        local_uv[:, 0] = (uv[:, 0] - x0) / max(cw, 1)
        local_uv[:, 1] = 1.0 - (uv[:, 1] - y0) / max(ch, 1)  # glTF UVs start at the bottom
        material = trimesh.visual.material.PBRMaterial(
            baseColorTexture=tex,
            baseColorFactor=[255, 255, 255, 255],
            metallicFactor=0.0,
            roughnessFactor=1.0,
        )
        part = trimesh.Trimesh(
            vertices=vertices[keep_v],
            faces=local.reshape(-1, 3),
            visual=trimesh.visual.TextureVisuals(uv=local_uv, material=material),
            process=False,
        )
        scene.add_geometry(part, geom_name=f"view_{view.key}")
    rest = np.nonzero(best < 0)[0]
    if len(rest):
        part = trimesh.Trimesh(vertices=vertices, faces=faces[rest], process=False)
        if colours is not None:
            part.visual.vertex_colors = (np.clip(colours, 0, 1) * 255).astype(np.uint8)
        part.remove_unreferenced_vertices()
        scene.add_geometry(part, geom_name="untextured")
    stats = {
        "faces": len(faces),
        "textured_faces": int((best >= 0).sum()),
        "textured_share": round(float((best >= 0).mean()) if len(faces) else 0.0, 3),
        "views_used": used,
        "views": len(views),
        "texture_bytes": image_bytes,
    }
    return scene, stats
