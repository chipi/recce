"""A small finished pass in the shape a project keeps: a box in a closed room, two rings of
cameras around it, nothing wrong with it. A test plants one defect."""

import json
from pathlib import Path

import numpy as np
import trimesh

from recon.capture_set import YUP_TO_ZUP
from recon.coach import report

W, H, FOCAL = 192, 144, 60.0
RUN = "run-a"


def name(index: int) -> str:
    return f"{index:06d}.png"


def camera(index: int, eye, target=(0, 0, 0), focal=FOCAL) -> dict:
    eye = np.array(eye, float)
    z = np.array(target, float) - eye
    z /= np.linalg.norm(z)
    x = np.cross(z, [0, 0, 1])
    x /= np.linalg.norm(x)
    rotation = np.column_stack([x, np.cross(z, x), z])
    return {
        "run_id": RUN,
        "photo_id": name(index),
        "position": eye.tolist(),
        "rotation": rotation.tolist(),
        "fx": focal,
        "fy": focal,
        "cx": W / 2,
        "cy": H / 2,
        "width": W,
        "height": H,
        "model": "PINHOLE",
    }


def ring(count=24, arc=360.0, heights=(0.3, 2.0)) -> list[dict]:
    """Once round the box at the first height, then once at the second."""
    half = count // len(heights)
    found = []
    for i in range(count):
        angle = np.radians(arc) * (i % half) / half
        z = heights[min(i // half, len(heights) - 1)]
        found.append(camera(i, (3 * np.cos(angle), 3 * np.sin(angle), z)))
    return found


def outward(count=24, heights=(2.0, 0.3)) -> list[dict]:
    """From near the middle of the room, turning on the spot and looking at the walls."""
    found = []
    for i in range(count):
        angle = 2 * np.pi * i / count
        way = np.array([np.cos(angle), np.sin(angle), 0.0])
        eye = 1.5 * way + [0, 0, heights[i % 2]]
        found.append(camera(i, eye, eye + way))
    return found


def room(walls=True) -> trimesh.Trimesh:
    """The box, open below where no camera could see it, in a room eight across and four high."""
    box = trimesh.creation.box((1.0, 1.0, 1.0))
    box.update_faces(box.face_normals[:, 2] > -0.5)
    if not walls:
        return box
    around = trimesh.creation.box((8.0, 8.0, 4.0))
    around.apply_translation((0.0, 0.0, 1.5))
    around.invert()
    return trimesh.util.concatenate([box, around])


def walls_with_holes() -> trimesh.Trimesh:
    """The room without floor and ceiling and with every second patch of its walls gone: surface
    is missing, and what is there is well seen."""
    mesh = room()
    for _ in range(5):
        mesh = mesh.subdivide()
    c = mesh.triangles_center
    patch = (np.floor(c / 1.0).sum(axis=1) % 2) == 0
    upright = np.abs(mesh.face_normals[:, 2]) < 0.5
    mesh.update_faces(patch & upright & (np.abs(c).max(axis=1) > 1))
    return mesh


def box_points(count=1200) -> np.ndarray:
    """Points on the top and the sides of the box."""
    rng = np.random.default_rng(0)
    points = rng.uniform(-0.5, 0.5, (count, 3))
    face = rng.integers(0, 5, count)
    for i, (axis, value) in enumerate([(2, 0.5), (0, 0.5), (0, -0.5), (1, 0.5), (1, -0.5)]):
        points[face == i, axis] = value
    return points


def wall_points(count=2400) -> np.ndarray:
    rng = np.random.default_rng(0)
    angle = rng.uniform(0, 2 * np.pi, count)
    way = np.column_stack([np.cos(angle), np.sin(angle)])
    at = way * (4 / np.abs(way).max(axis=1))[:, None]
    return np.column_stack([at, rng.uniform(-1, 3, count)])


def measures(count=24, **changed) -> dict:
    good = {"sharpness": 500.0, "textured_share": 0.3, "clipped_dark": 0.01, "clipped_bright": 0.01}
    out = {f"{RUN}/{name(i)}": dict(good) for i in range(count)}
    for index, change in changed.get("at", {}).items():
        out[f"{RUN}/{name(index)}"].update(change)
    return out


def sheet(count=24) -> dict:
    return {
        "reconstruction": "rec-abc",
        "made_at": "2026-01-01T00:00:00Z",
        "frame": {"name": "model", "up": "+z"},
        "registration": {"photos": count, "registered": count, "pieces": 1, "guarded": 0},
        "inputs": {
            "photos": [{"run_id": RUN, "photo_id": name(i)} for i in range(count)],
            "omitted": [],
        },
        "sfm": {
            "images": count,
            "points": 24000,
            "mean_track_length": 4.0,
            "reprojection_px": 0.6,
            "cameras": [{"model": "PINHOLE", "params": [FOCAL, FOCAL, W / 2, H / 2]}],
            "measures": measures(count),
            "unplaced": [],
            "upright": {"determined": True},
        },
        "focal": {"state": "determined", "pixels": 1000.0, "prior_pixels": 1005.0},
        "mesh": {"poses": None, "depth_maps": 0, "unit": "m"},
        "scale": {"state": "metric", "statement": "Metres from a known distance."},
    }


def write(
    folder: Path, cameras=None, mesh=None, points=None, change=None, mesh_file="mesh_dense.glb"
) -> Path:
    """`change` edits the datasheet in place."""
    (folder / "products").mkdir(parents=True)
    said = sheet()
    if change:
        change(said)
    cameras = ring() if cameras is None else cameras
    points = box_points() if points is None else points
    listed = [[*p, 100, 100, 100] for p in np.asarray(points).tolist()]
    (folder / "cameras.json").write_text(json.dumps({"cameras": cameras, "points": listed}))
    (folder / "datasheet.json").write_text(json.dumps(said))
    upright = (room() if mesh is None else mesh).copy()
    upright.vertices = upright.vertices @ np.array(YUP_TO_ZUP)  # a GLB is y-up
    upright.export(folder / "products" / mesh_file)
    return folder


def analyse(folder: Path, **how) -> dict:
    return report.analyse(folder, **how)


def by_id(document: dict) -> dict[str, dict]:
    return {f["id"]: f for f in document["findings"]}


def ids(photographs: list[dict]) -> list[str]:
    return [p["photo_id"] for p in photographs]


def values(found: dict) -> dict:
    return {e["what"]: e["value"] for e in found["evidence"]}
