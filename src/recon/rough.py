"""The rough surface of a camera solve with its evidence, and the places that evidence names
(ADR-0037).

The solve's own points alone make the surface: outliers out, normals turned towards the
photographs that see them, Poisson, cut back where no point stands. Each vertex carries how many
photographs see the points around it, the widest angle between their rays, and one of those
photographs. Run as a program it writes the surface of a sparse model, so that a failure of the
libraries, or a kill for memory, takes this process and not the camera solve."""

from __future__ import annotations

import json
import logging
import math
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .supervised import interpreter

log = logging.getLogger("recon.rough")

# Under these there is no surface to speak of.
MIN_POINTS = 500
MIN_CAMERAS = 3
MAX_TRIANGLES = 120_000
# Poisson takes memory by the point; more than this is thinned evenly.
MAX_SURFACE_POINTS = 400_000
MAX_ERROR_PX = 2.0
# Points farther out than this percentile of the distance from the middle are sky and stray solves.
KEPT_PERCENTILE = 98.0
# A vertex is cut where its fourth point is farther than this share of the size of the points, or
# than this many times the points' usual spacing, within those bounds.
TRIM_OF_SIZE = (0.012, 0.03)
TRIM_SPACINGS = 12.0
# The points around a vertex whose photographs are its evidence.
AROUND = 8
# A program that takes longer is taken to be stuck.
TIME_LIMIT_S = 900

# A part is weak that at most this many photographs see, or only from within this angle.
FEW_VIEWS = 4
NARROW_DEG = 10
# Farther from every camera than this many times the usual distance is background.
BEHIND = 3.0
# A place is at most this far across, against the usual distance it is photographed from.
PLACE_RADIUS = 0.6
# A smaller share of the subject is not worth the walk.
PLACE_SHARE = 0.015
# Seen from one direction only, a part is there and only its depth is poor: a larger one is asked.
ONE_SIDE_SHARE = 0.03
# Of what lies within a place, at least this share is weak.
WEAK_OF_BALL = 0.5
MAX_PLACES = 5
# A place is marked on a photograph only well inside it.
MARGIN = 0.12


@dataclass
class Tracks:
    """A solve's points, and which of its cameras see each."""

    points: np.ndarray  # (n, 3)
    colours: np.ndarray  # (n, 3) uint8
    start: np.ndarray  # (n + 1,): point i is seen by camera[start[i]:start[i + 1]]
    camera: np.ndarray  # indices into `centres`
    centres: np.ndarray  # (c, 3), in the order of the pass's cameras


@dataclass
class Surface:
    vertices: np.ndarray  # (v, 3) float32
    triangles: np.ndarray  # (t, 3) int32
    colours: np.ndarray  # (v, 3) uint8
    views: np.ndarray  # (v,) uint8: photographs that see the points around it, at most 255
    angle: np.ndarray  # (v,) uint8: widest angle between their rays, whole degrees
    photo: np.ndarray  # (v,) uint16: one of them, an index into the pass's cameras


def tracks_of(model: Path) -> Tracks:
    """The points and tracks of a written COLMAP model; the cameras by image id, as
    `recon.sfm.model_cameras` lists them."""
    import pycolmap

    rec = pycolmap.Reconstruction(model)
    ids = sorted(rec.reg_image_ids())
    index = {image: n for n, image in enumerate(ids)}
    centres = np.array([rec.image(i).projection_center() for i in ids], float).reshape(-1, 3)
    points, colours, seen = [], [], []
    for point in rec.points3D.values():
        if point.error > MAX_ERROR_PX:
            continue
        cameras = {index[e.image_id] for e in point.track.elements if e.image_id in index}
        if len(cameras) >= 2:
            points.append(point.xyz)
            colours.append(point.color)
            seen.append(sorted(cameras))
    start = np.concatenate([[0], np.cumsum([len(s) for s in seen], dtype=np.int64)])
    return Tracks(
        np.array(points, float).reshape(-1, 3),
        np.array(colours, np.uint8).reshape(-1, 3),
        start.astype(np.int64),
        np.fromiter((c for s in seen for c in s), np.int64, int(start[-1])),
        centres,
    )


def _taken(tracks: Tracks, points: np.ndarray) -> np.ndarray:
    """The cameras of each of `points`, one after another, and how many each has."""
    counts = tracks.start[points + 1] - tracks.start[points]
    offset = np.arange(counts.sum()) - np.repeat(np.cumsum(counts) - counts, counts)
    return tracks.camera[np.repeat(tracks.start[points], counts) + offset]


def _kept(tracks: Tracks) -> np.ndarray:
    """The indices of the points that are no outliers."""
    import open3d as o3d

    cloud = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(tracks.points))
    _, found = cloud.remove_statistical_outlier(16, 2.0)
    found = np.asarray(found, np.int64)
    if not len(found):
        return found
    away = np.linalg.norm(tracks.points[found] - np.median(tracks.points[found], axis=0), axis=1)
    return found[away <= np.percentile(away, KEPT_PERCENTILE)]


def _evidence(tracks: Tracks, vertices: np.ndarray, near: np.ndarray) -> tuple[np.ndarray, ...]:
    """(views, angle, photo) of each vertex from the points `near` it (v, AROUND)."""
    total, cameras = len(vertices), len(tracks.centres)
    counts = tracks.start[near + 1] - tracks.start[near]
    vertex = np.repeat(np.arange(total), counts.sum(axis=1))
    pairs = vertex * cameras + _taken(tracks, near.ravel())
    pairs, times = np.unique(pairs, return_counts=True)
    vertex, camera = pairs // cameras, pairs % cameras
    views = np.bincount(vertex, minlength=total)
    first = np.concatenate([[0], np.cumsum(views)[:-1]])
    ray = tracks.centres[camera] - vertices[vertex]
    ray /= np.maximum(np.linalg.norm(ray, axis=1, keepdims=True), 1e-12)

    def farthest(from_direction: np.ndarray) -> np.ndarray:
        order = np.lexsort(((ray * from_direction[vertex]).sum(axis=1), vertex))
        return ray[order[first]]

    mean = np.add.reduceat(ray, first, axis=0)
    mean /= np.maximum(np.linalg.norm(mean, axis=1, keepdims=True), 1e-12)
    # The widest pair, found from the ray farthest from the middle: exact for rays in a plane.
    one = farthest(mean)
    other = farthest(one)
    angle = np.degrees(np.arccos(np.clip((one * other).sum(axis=1), -1, 1)))
    most = np.lexsort((times, vertex))[first + views - 1]
    return (
        np.minimum(views, 255).astype(np.uint8),
        np.round(angle).astype(np.uint8),
        camera[most].astype(np.uint16),
    )


def surface_of(tracks: Tracks) -> Surface | None:
    """The rough surface; None where there are too few points or cameras for one."""
    import open3d as o3d
    from scipy.spatial import cKDTree

    if len(tracks.points) < MIN_POINTS or len(tracks.centres) < MIN_CAMERAS:
        return None
    kept = _kept(tracks)
    if len(kept) < MIN_POINTS:
        return None
    points = tracks.points[kept]
    size = float(np.linalg.norm(np.ptp(points, axis=0)))
    if not size > 0:
        return None
    counts = tracks.start[kept + 1] - tracks.start[kept]
    ray = tracks.centres[_taken(tracks, kept)] - np.repeat(points, counts, axis=0)
    ray /= np.maximum(np.linalg.norm(ray, axis=1, keepdims=True), 1e-12)
    toward = np.add.reduceat(ray, np.concatenate([[0], np.cumsum(counts)[:-1]]), axis=0)

    every = max(1, math.ceil(len(points) / MAX_SURFACE_POINTS))
    cloud = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(points[::every]))
    cloud.estimate_normals(o3d.geometry.KDTreeSearchParamKNN(24))
    normals = np.asarray(cloud.normals).copy()
    normals[(normals * toward[::every]).sum(axis=1) < 0] *= -1
    cloud.normals = o3d.utility.Vector3dVector(normals)
    count = len(cloud.points)
    depth = 7 if count < 15_000 else 8 if count < 150_000 else 9
    # One thread: with more, the library ends the process now and then.
    mesh, density = o3d.geometry.TriangleMesh.create_from_point_cloud_poisson(
        cloud, depth=depth, linear_fit=True, n_threads=1
    )
    mesh.remove_vertices_by_mask(np.asarray(density) < np.quantile(density, 0.04))

    tree = cKDTree(points)
    spacing = float(np.median(tree.query(points, k=4, workers=2)[0][:, 3]))
    reach = min(max(TRIM_SPACINGS * spacing, TRIM_OF_SIZE[0] * size), TRIM_OF_SIZE[1] * size)
    if len(mesh.vertices):
        away, _ = tree.query(np.asarray(mesh.vertices), k=4, workers=2)
        mesh.remove_vertices_by_mask(away[:, 3] > reach)
    if len(mesh.triangles) > MAX_TRIANGLES:
        mesh = mesh.simplify_quadric_decimation(MAX_TRIANGLES)
    mesh.remove_unreferenced_vertices()
    if not len(mesh.triangles):
        return None
    vertices = np.asarray(mesh.vertices, np.float32)
    _, near = tree.query(vertices, k=AROUND, workers=2)
    near = kept[near]
    views, angle, photo = _evidence(tracks, vertices.astype(float), near)
    return Surface(
        vertices,
        np.asarray(mesh.triangles, np.int32),
        np.round(tracks.colours[near].mean(axis=1)).astype(np.uint8),
        views,
        angle,
        photo,
    )


_VERTEX = np.dtype(
    [(n, "<f4") for n in ("x", "y", "z")]
    + [(n, "u1") for n in ("red", "green", "blue", "views", "angle")]
    + [("photo", "<u2")]
)
_FACE = np.dtype([("count", "u1"), ("vertex", "<i4", 3)])
_PLY_TYPES = {"<f4": "float", "|u1": "uchar", "<u2": "ushort"}
MAX_FILE_BYTES = 32 * 1024**2


def _header(vertices: int, faces: int) -> bytes:
    fields = [f"property {_PLY_TYPES[_VERTEX[n].str]} {n}" for n in _VERTEX.names]
    lines = [
        "ply",
        "format binary_little_endian 1.0",
        "comment recce rough surface 1",
        f"element vertex {vertices}",
        *fields,
        f"element face {faces}",
        "property list uchar int vertex_indices",
        "end_header",
    ]
    return ("\n".join(lines) + "\n").encode()


def write(path: Path, surface: Surface) -> None:
    """A binary PLY: any viewer reads the coloured mesh, and the evidence as vertex properties."""
    vertex = np.zeros(len(surface.vertices), _VERTEX)
    for n, column in zip(("x", "y", "z"), surface.vertices.T, strict=True):
        vertex[n] = column
    for n, column in zip(("red", "green", "blue"), surface.colours.T, strict=True):
        vertex[n] = column
    for n in ("views", "angle", "photo"):
        vertex[n] = getattr(surface, n)
    face = np.zeros(len(surface.triangles), _FACE)
    face["count"], face["vertex"] = 3, surface.triangles
    with path.open("wb") as fh:
        fh.write(_header(len(vertex), len(face)))
        fh.write(vertex.tobytes())
        fh.write(face.tobytes())


def read(path: Path) -> Surface:
    """A surface as `write` makes it; ValueError for anything else. It comes from a node."""
    with path.open("rb") as fh:
        data = fh.read(MAX_FILE_BYTES + 1)
    end = data.find(b"end_header\n", 0, 1024) + len(b"end_header\n")
    if len(data) > MAX_FILE_BYTES or end < len(b"end_header\n"):
        raise ValueError("not a rough surface")
    counts = {}
    for line in data[:end].split(b"\n"):
        if line.startswith(b"element "):
            _, name, number = line.split()
            counts[name] = int(number)
    vertices, faces = counts.get(b"vertex", -1), counts.get(b"face", -1)
    if (
        min(vertices, faces) < 0
        or data[:end] != _header(vertices, faces)
        or len(data) != end + vertices * _VERTEX.itemsize + faces * _FACE.itemsize
    ):
        raise ValueError("not a rough surface")
    vertex = np.frombuffer(data, _VERTEX, vertices, end)
    face = np.frombuffer(data, _FACE, faces, end + vertices * _VERTEX.itemsize)
    triangles = face["vertex"].astype(np.int32)
    xyz = np.column_stack([vertex[n] for n in ("x", "y", "z")])
    if (
        (face["count"] != 3).any()
        or (faces and not 0 <= triangles.min() <= triangles.max() < vertices)
        or not np.isfinite(xyz).all()
    ):
        raise ValueError("not a rough surface")
    return Surface(
        xyz,
        triangles,
        np.column_stack([vertex[n] for n in ("red", "green", "blue")]),
        vertex["views"].copy(),
        vertex["angle"].copy(),
        vertex["photo"].copy(),
    )


def make(model: Path, out: Path) -> dict | None:
    """The rough surface of the written sparse model at `model`, made by a program of its own, and
    what it says of it; None where none was made. It raises nothing: no pass fails for it."""
    command = [*interpreter(), "-m", "recon.rough", str(model), str(out)]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=TIME_LIMIT_S)  # noqa: S603
        said = json.loads(done.stdout.strip().splitlines()[-1]) if done.returncode == 0 else None
        if said and out.is_file():
            return said
        if done.returncode:
            log.warning("no rough surface (exit %s): %s", done.returncode, done.stderr[-2000:])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        log.warning("no rough surface", exc_info=True)
    out.unlink(missing_ok=True)
    return None


def usual_distance(vertices: np.ndarray, centres: np.ndarray) -> float:
    """How far the cameras usually stand from the surface: the median over its vertices of the
    nearest camera."""
    from scipy.spatial import cKDTree

    step = max(1, len(vertices) // 2000)
    return float(np.median(cKDTree(centres).query(vertices[::step])[0]))


def _areas(surface: Surface) -> np.ndarray:
    """Each vertex's share of the surface's area."""
    a, b, c = (surface.vertices[surface.triangles[:, i]].astype(float) for i in range(3))
    third = np.linalg.norm(np.cross(b - a, c - a), axis=1) / 6
    found = np.zeros(len(surface.vertices))
    for i in range(3):
        np.add.at(found, surface.triangles[:, i], third)
    return found


def _inside(camera: dict, point: np.ndarray) -> float | None:
    """The distance to a point well inside a camera's picture; None where it is not."""
    turn = np.array(camera["rotation"], float)
    x, y, z = turn.T @ (point - np.array(camera["position"], float))
    if z <= 0:
        return None
    u = (camera["fx"] * x / z + camera["cx"]) / camera["width"]
    v = (camera["fy"] * y / z + camera["cy"]) / camera["height"]
    if not (MARGIN <= u <= 1 - MARGIN and MARGIN <= v <= 1 - MARGIN):
        return None
    return float(math.sqrt(x * x + y * y + z * z))


def _picture_of(cameras: Sequence[dict], seen_by: np.ndarray, point: np.ndarray) -> int | None:
    """The photograph that shows a place: of those that see most of it, the first that has its
    middle well inside."""
    named, times = np.unique(seen_by, return_counts=True)
    for index in named[np.argsort(-times, kind="stable")]:
        if index < len(cameras) and _inside(cameras[index], point) is not None:
            return int(index)
    return None


def places(surface: Surface, cameras: Sequence[dict]) -> list[dict]:
    """The parts of the subject that few photographs see, or see from one side only, large enough
    to matter; the most need first."""
    from scipy.spatial import cKDTree

    if not len(surface.vertices) or not cameras:
        return []
    vertices = surface.vertices.astype(float)
    centres = np.array([c["position"] for c in cameras], float)
    typical = usual_distance(vertices, centres)
    away = cKDTree(centres).query(vertices)[0]
    subject = away <= BEHIND * typical
    area = _areas(surface) * subject
    total = area.sum()
    views = surface.views.astype(float)
    # One walk gives a part twice as far half the angle: what is asked of it is half as much.
    angle = surface.angle * np.maximum(away / typical, 1)
    weak = subject & ((views <= FEW_VIEWS) | (angle < NARROW_DEG))
    if not total > 0 or not weak.any():
        return []
    # What is short of enough, from 0 to 1: a part two photographs see is worse than one four see.
    short = np.maximum(
        np.clip((FEW_VIEWS + 1 - views) / FEW_VIEWS, 0, 1),
        np.clip((NARROW_DEG - angle) / NARROW_DEG, 0, 1),
    )
    radius = PLACE_RADIUS * typical
    every = cKDTree(vertices)
    found: list[dict] = []
    left = weak.copy()
    # Balls of one walk's width, the one with the most need first. Holes break a weak wall into
    # pieces, so a place is what lies together, joined by the mesh or not; a ball that is mostly
    # well seen is the ragged edge of a good surface and no place.
    while len(found) < MAX_PLACES and area[left].sum() >= PLACE_SHARE * total:
        at = np.flatnonzero(left)
        seeds = at[:: max(1, len(at) // 300)]
        best, most = None, 0.0
        for ball in every.query_ball_point(vertices[seeds], radius):
            ball = np.array(ball)
            own = ball[left[ball]]
            worth = (area[own] * short[own]).sum()
            narrow = np.median(views[own]) > FEW_VIEWS
            least = (ONE_SIDE_SHARE if narrow else PLACE_SHARE) * total
            enough = area[own].sum() >= max(least, WEAK_OF_BALL * area[ball].sum())
            if enough and worth > most:
                best, most = own, worth
        if best is None:
            break
        left[best] = False
        found.append(_place(surface, cameras, best, area, short))
    return found


def _place(
    surface: Surface, cameras: Sequence[dict], own: np.ndarray, area: np.ndarray, short: np.ndarray
) -> dict:
    vertices = surface.vertices[own].astype(float)
    weight = area[own] + 1e-12
    middle = (vertices * weight[:, None]).sum(axis=0) / weight.sum()
    centre = vertices[np.argmin(np.linalg.norm(vertices - middle, axis=1))]
    across = np.percentile(np.linalg.norm(vertices - centre, axis=1), 90)
    views = int(np.median(surface.views[own]))
    total = area.sum()
    return {
        "centre": [round(float(v), 3) for v in centre],
        "radius": round(float(across), 3),
        "views": views,
        "angle": int(np.median(surface.angle[own])),
        # What is mostly wrong with it, for the words about it.
        "why": "few" if views <= FEW_VIEWS else "one-side",
        "share": round(float(area[own].sum() / total), 4),
        "score": float((area[own] * short[own]).sum() / total),
        "photo": _picture_of(cameras, surface.photo[own], centre),
    }


def _main(model: str, out: str) -> int:
    tracks = tracks_of(Path(model))
    surface = surface_of(tracks)
    if surface is None:
        print(json.dumps(None))
        return 0
    write(Path(out), surface)
    said = {
        "points": len(tracks.points),
        "vertices": len(surface.vertices),
        "triangles": len(surface.triangles),
    }
    print(json.dumps(said))
    return 0


if __name__ == "__main__":
    sys.exit(_main(*sys.argv[1:3]))
