"""Texture a fused mesh with the photographs: each face takes the photograph that sees it best.

Portable (numpy, trimesh, Pillow): Open3D's `project_images_to_albedo` runs only on x86-64.

For every view, the mesh's vertices are projected with its pose and intrinsics. A vertex counts as
seen when it is in front of the camera, inside the image, and its distance agrees with the view's
own LiDAR depth there within `OCCLUSION_M` (so a face behind the table is not painted with the
table). A face is seen by a view when all three vertices are; its score is how squarely and how
closely the view sees it. Each face takes its best view; the result is one glTF primitive per used
photograph with the face's projected image coordinates as UVs, and faces no view sees keep their
vertex colour. No blending across views: seams show where the chosen view changes.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

import numpy as np
import trimesh
from PIL import Image

OCCLUSION_M = 0.05
# Rounds of neighbour voting: a face takes its neighbours' most common view when that view sees it
# too. Removes the speckle of single faces painted from a slightly misaligned photograph.
SMOOTH_ROUNDS = 6
# Faces seen at more than this angle from straight on are not textured from that view.
MAX_ANGLE_DEG = 75.0


@dataclass
class View:
    key: str
    image: Image.Image  # RGB, full size
    k: np.ndarray  # 3x3 for the full-size image
    world_to_cam: np.ndarray  # 4x4, OpenCV camera axes
    depth_m: np.ndarray | None  # the view's depth map, metres, any size (0 for no data)


def _project(view: View, vertices: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Pixel coordinates, camera depth and a seen-mask for every vertex in one view."""
    cam = vertices @ view.world_to_cam[:3, :3].T + view.world_to_cam[:3, 3]
    z = cam[:, 2]
    front = z > 1e-3
    uv = np.full((len(vertices), 2), -1.0)
    uv[front] = (cam[front, :2] / z[front, None]) @ view.k[:2, :2].T + view.k[:2, 2]
    w, h = view.image.size
    inside = front & (uv[:, 0] >= 0) & (uv[:, 0] < w) & (uv[:, 1] >= 0) & (uv[:, 1] < h)
    seen = inside.copy()
    if view.depth_m is not None:
        dh, dw = view.depth_m.shape
        px = np.clip((uv[:, 0] * dw / w).astype(int), 0, dw - 1)
        py = np.clip((uv[:, 1] * dh / h).astype(int), 0, dh - 1)
        d = view.depth_m[py, px]
        seen &= (d > 0) & (np.abs(d - z) <= OCCLUSION_M)
    return uv, z, seen


def choose_views(
    vertices: np.ndarray, faces: np.ndarray, views: list[View]
) -> tuple[np.ndarray, list[np.ndarray]]:
    """Per face its best view's index (-1 for none); per view its vertices' pixel coordinates."""
    tri = vertices[faces]
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    centres = tri.mean(axis=1)
    best = np.full(len(faces), -1)
    best_score = np.zeros(len(faces))
    sees = []  # per view, which faces it can texture
    cos_min = np.cos(np.radians(MAX_ANGLE_DEG))
    uvs = []
    for i, view in enumerate(views):
        uv, _, seen = _project(view, vertices)
        uvs.append(uv)
        ok = seen[faces].all(axis=1)
        c2w = np.linalg.inv(view.world_to_cam)
        to_cam = c2w[:3, 3] - centres
        dist = np.linalg.norm(to_cam, axis=1)
        cos = np.abs(np.einsum("ij,ij->i", normals, to_cam)) / np.maximum(dist, 1e-9)
        score = np.where(ok & (cos >= cos_min), cos / np.maximum(dist, 0.1), 0.0)
        sees.append(score > 0)
        better = score > best_score
        best[better] = i
        best_score[better] = score[better]
    return smooth(best, faces, np.array(sees)), uvs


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


def _jpeg(image: Image.Image, scale: float) -> Image.Image:
    """The photograph at `scale`, reopened from JPEG so trimesh writes it as JPEG, not PNG."""
    w, h = image.size
    small = image.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)
    buf = io.BytesIO()
    small.save(buf, format="JPEG", quality=90)
    buf.seek(0)
    return Image.open(buf)


def textured_scene(
    vertices: np.ndarray,
    faces: np.ndarray,
    colours: np.ndarray | None,
    views: list[View],
    image_scale: float = 0.5,
) -> tuple[trimesh.Scene, dict]:
    """A scene with one textured primitive per used photograph and the rest vertex-coloured."""
    best, uvs = choose_views(vertices, faces, views)
    scene = trimesh.Scene()
    used = 0
    for i, view in enumerate(views):
        mine = np.nonzero(best == i)[0]
        if len(mine) == 0:
            continue
        used += 1
        f = faces[mine]
        flat = f.reshape(-1)
        w, h = view.image.size
        uv = uvs[i][flat] / [w, h]
        uv[:, 1] = 1.0 - uv[:, 1]  # glTF UVs start at the bottom
        material = trimesh.visual.material.SimpleMaterial(image=_jpeg(view.image, image_scale))
        visual = trimesh.visual.TextureVisuals(uv=uv, material=material)
        part = trimesh.Trimesh(
            vertices=vertices[flat],
            faces=np.arange(len(flat)).reshape(-1, 3),
            visual=visual,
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
        "views_used": used,
        "views": len(views),
    }
    return scene, stats
