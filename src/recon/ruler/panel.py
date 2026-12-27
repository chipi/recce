"""Part 8: the panels. A mesh from the fixed views and from two cameras with their photographs
beside the renders, and the points from the same views."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import open3d as o3d

from recon.ruler.load import Camera
from recon.ruler.render import BACKGROUND, HOLE, Scene, points
from recon.ruler.views_fixed import CELL

SUPERSAMPLE = 2
_TEXT = (210, 214, 220)
_LABEL = 40  # the strip over each picture that holds its label, in pixels


@dataclass
class Shot:
    """A camera's own view in the panel."""

    role: str
    camera: Camera  # as drawn: at the cell's size
    share: float
    photograph: np.ndarray | None
    why: str = ""  # why there is no photograph


def read_points(path: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray | None] | None:
    if not path.is_file():
        return None
    cloud = o3d.io.read_point_cloud(str(path))
    xyz = np.asarray(cloud.points)
    if not len(xyz):
        return None
    rgb = np.asarray(cloud.colors)
    rgb = (rgb * 255).round().astype(np.uint8) if len(rgb) else np.full((len(xyz), 3), 180)
    normals = np.asarray(cloud.normals)
    return xyz, rgb, normals if len(normals) else None


def turns(view: Camera, up: np.ndarray) -> int:
    """Quarter turns, anticlockwise, that stand a camera's picture upright (a phone held
    portrait stores its pictures lying)."""
    x, y, _ = view.rotation.T @ up
    if np.hypot(x, y) < 0.5:  # looking nearly along the up axis: no quarter turn is upright
        return 0
    if abs(x) > abs(y):
        return 1 if x > 0 else 3
    return 2 if y > 0 else 0


def _cell(picture: np.ndarray | None, label: str) -> np.ndarray:
    """The picture whole, scaled into the cell under its label: a portrait one stands in the
    middle."""
    width, height = CELL
    cell = np.full((height + _LABEL, width, 3), BACKGROUND, np.uint8)
    if picture is not None:
        h, w = picture.shape[:2]
        s = min(width / w, height / h)
        size = (round(w * s), round(h * s))
        small = cv2.resize(picture, size, interpolation=cv2.INTER_AREA)
        top, left = _LABEL + (height - size[1]) // 2, (width - size[0]) // 2
        cell[top : top + size[1], left : left + size[0]] = small
    cv2.putText(cell, label, (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.65, _TEXT, 1, cv2.LINE_AA)
    return cell


def _fine(view: Camera) -> Camera:
    return view.resized(view.width * SUPERSAMPLE, view.height * SUPERSAMPLE)


def _rows(cells: list[np.ndarray]) -> np.ndarray:
    cells = cells + [_cell(None, "")] * (-len(cells) % 3)
    return np.vstack([np.hstack(cells[i : i + 3]) for i in range(0, len(cells), 3)])


def mesh_block(
    scene: Scene,
    views: list[Camera],
    shots: list[Shot],
    up: np.ndarray,
    title: str,
    both: bool,
) -> np.ndarray:
    """Three cells to a row: the fixed views, then for each camera its render with its
    photograph (or why there is none) beside it, on a row of their own."""
    cells = [_cell(scene.shown(_fine(v), both=both), f"{title}: {v.photo_id}") for v in views]
    key = _cell(None, "magenta: a hole in the model")
    cv2.rectangle(key, (12, 60), (92, 100), HOLE, -1)
    cells.append(key)
    if not shots:
        cells.append(_cell(None, "no cameras: no camera views"))
    for shot in shots:
        quarter = turns(shot.camera, up)
        render = np.rot90(scene.shown(_fine(shot.camera), outside=False), quarter)
        name = shot.camera.photo_id
        cells.append(_cell(render, f"{title}: {shot.role}, {name}, covered {shot.share:.2f}"))
        if shot.photograph is None:
            cells.append(_cell(None, f"no photograph: {shot.why}"[:70]))
        else:
            cells.append(_cell(np.rot90(shot.photograph, quarter), f"photograph {name}"))
        cells.append(_cell(None, ""))
    return _rows(cells)


def points_block(cloud: tuple, views: list[Camera], shots: list[Shot], both: bool) -> np.ndarray:
    """`both`: in the fixed views, points that face away are drawn too."""
    every = (cloud[0], cloud[1], None) if both else cloud
    named = [(v.photo_id, v, every) for v in views]
    named += [(f"{s.role}, {s.camera.photo_id}", s.camera, cloud) for s in shots]
    cells = []
    for name, view, drawn_from in named:
        drawn = points(view, *drawn_from)
        drawn[~drawn.any(axis=2)] = BACKGROUND
        cells.append(_cell(drawn, f"points: {name}"))
    return _rows(cells)


def write(path: Path, blocks: list[np.ndarray]) -> None:
    line = np.full((12, blocks[0].shape[1], 3), _TEXT, np.uint8)
    stacked = [part for block in blocks for part in (line, block)][1:]
    cv2.imwrite(str(path), cv2.cvtColor(np.vstack(stacked), cv2.COLOR_RGB2BGR))


def defined(view: Camera, shot: Shot | None = None) -> dict:
    found = {"name": view.photo_id}
    if shot:
        found = {
            "name": shot.role,
            "run_id": view.run_id,
            "photo_id": view.photo_id,
            "covered_share": shot.share,
        }
    return found | {
        "position": view.position.tolist(),
        "rotation_camera_to_world": view.rotation.tolist(),
        "focal_px": [view.fx, view.fy],
        "principal_point_px": [view.cx, view.cy],
        "size": [view.width, view.height],
    }
