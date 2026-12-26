"""A gap's outline and where to stand for it, on surfaces fused from rendered depth maps."""

from pathlib import Path

import numpy as np
import open3d as o3d
import pytest

from recon import gaps as gap_rules
from recon import model as mv
from recon import surface as surf
from recon.gaps import geometry
from recon.preview.types import PhotoMeta

W, H = 256, 192
INTR = {"fx": 160.0, "fy": 160.0, "cx": 128.0, "cy": 96.0, "width": W, "height": H}


def box(lo, hi) -> o3d.geometry.TriangleMesh:
    mesh = o3d.geometry.TriangleMesh.create_box(*(np.subtract(hi, lo)))
    return mesh.translate(lo)


def look(eye, at) -> np.ndarray:
    """World-to-camera, OpenCV axes, z up."""
    eye, at = np.asarray(eye, float), np.asarray(at, float)
    z = (at - eye) / np.linalg.norm(at - eye)
    x = np.cross(z, [0.0, 0.0, 1.0])
    x /= np.linalg.norm(x)
    r = np.stack([x, np.cross(z, x), z])
    out = np.eye(4)
    out[:3, :3], out[:3, 3] = r, -r @ eye
    return out


def fused(meshes, cameras, missing):
    """The surface the cameras see; `missing(points)` marks what the sensor gives nothing for."""
    scene = o3d.t.geometry.RaycastingScene()
    for m in meshes:
        scene.add_triangles(o3d.t.geometry.TriangleMesh.from_legacy(m))
    s = surf.Surface()
    for i, (eye, at) in enumerate(cameras):
        ext = look(eye, at)
        k = o3d.core.Tensor(surf.k_matrix(INTR, W, H), o3d.core.float64)
        rays = scene.create_rays_pinhole(k, o3d.core.Tensor(ext), W, H).numpy()
        t = scene.cast_rays(o3d.core.Tensor(rays))["t_hit"].numpy()
        hit = rays[..., :3] + rays[..., 3:] * np.where(np.isfinite(t), t, 0)[..., None]
        depth = np.where(np.isfinite(t) & ~missing(hit), t, 0.0)
        depth = np.where(depth < surf.DEPTH_MAX_M, depth, 0.0)
        s.integrate(f"r/{i:06d}.heic", (depth * 1000).astype(np.uint16), INTR, ext)
    return s


def inputs(s: surf.Surface, cameras) -> mv.Inputs:
    mesh = s.extract()
    cov = surf.coverage(mesh, s.views, 0.05)
    edge, away = surf.boundary_edges(mesh)
    photos = []
    for i in range(len(cameras)):
        ext = s.views[i].world_to_cam
        photos.append(
            PhotoMeta(
                f"{i:06d}.heic", "r", "0" * 64, W, H, 160.0, 160.0, 128.0, 96.0,
                pose=mv.Pose(ext[:3, :3].tolist(), ext[:3, 3].tolist()),
            )
        )  # fmt: skip
    return mv.Inputs(
        comps={}, photos=photos, image_ids={}, held={}, db_path=Path("unused"), aligned=True,
        frame_name="arkit", ended=False, has_priors=True, runs=["r"], conversions=[],
        coverage=cov, boundary=edge, boundary_kind=surf.classify_edges(edge, away, s.views),
        floor_z=0.0, views=s.views,
    )  # fmt: skip


FLOOR = box((-4, -4, -0.1), (4, 4, 0))


def gaps_of(meshes, cameras, missing, mode="phone"):
    inp = inputs(fused(meshes, cameras, missing), cameras)
    inp.mode = mode
    # Every place, not the largest few: the floor's ragged border outranks a hole.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(gap_rules, "MAX_PER_KIND", 1000)
        return gap_rules.build_gaps(inp, gap_rules.GapTracker(), "rec", "r")["gaps"], inp


HOLE_M = 0.65


def in_hole(p):
    # A round one: a straight clean edge has too few points a cell for the detector.
    return (np.hypot(p[..., 0], p[..., 2] - 1.2) < HOLE_M) & (p[..., 1] > -0.05)


WALL = box((-2, 0, 0), (2, 0.1, 2.2))
WALL_CAMERAS = [((x, -2.6, z), (x, 0, z)) for x in (-1.2, -0.4, 0.4, 1.2) for z in (0.8, 1.5)]
# The same walk looking down: a place to stand needs floor the photographs saw.
WALL_CAMERAS += [((x, -2.6, 1.5), (x, -1.4, 0)) for x in (-1.6, -0.6, 0.6, 1.6)]


@pytest.fixture(scope="module")
def wall():
    return gaps_of([WALL, FLOOR], WALL_CAMERAS, in_hole)


def _near_hole(found):
    return [
        g
        for g in found
        if g["kind"] == "not_seen" and abs(g["region"]["centre"][0]) < 0.7
        and 0.5 < g["region"]["centre"][2] < 1.7
    ]  # fmt: skip


def test_a_hole_in_a_wall_is_outlined_along_its_edge(wall):
    holes = _near_hole(wall[0])
    assert holes
    for g in holes:
        line = np.array(g["outline"])
        assert 3 <= len(line) <= geometry.MOST_POINTS
        assert np.abs(line[:, 1]).max() < 0.12, "on the wall"
        # On the hole's rim, one point leading to the next.
        rim = np.abs(np.hypot(line[:, 0], line[:, 2] - 1.2) - HOLE_M)
        assert rim.max() < 0.12, line
        walked = np.linalg.norm(np.diff(line, axis=0), axis=1).sum()
        assert walked < 1.5 * g["evidence"]["edge_vertices"] * 0.02 + 1.0, "no zigzag"


def test_a_hole_in_a_wall_is_viewed_from_the_free_side(wall):
    for g in _near_hole(wall[0]):
        views = g["viewpoints"]
        assert 1 <= len(views) <= 2
        for v in views:
            p, at = np.array(v["position"]), np.array(v["look_at"])
            assert p[1] < -0.3, "in front of the wall, where the photographs showed air"
            assert 0.4 <= p[2] <= 1.7 and at.tolist() == g["region"]["centre"]
            assert 0.6 <= v["distance_m"] <= 2.0
            assert v["distance_m"] == pytest.approx(np.linalg.norm(p - at), abs=0.02)
        if len(views) == 2:
            a, b = (np.array(v["position"]) for v in views)
            assert np.linalg.norm(a - b) >= 0.5


BOX = box((-0.4, -0.4, 0), (0.4, 0.4, 1.0))
BOX_CAMERAS = [((x, -2.4, 1.3), (0, 0, 0.6)) for x in (-1.6, -0.9, 0.0, 0.9, 1.6)]
# The floor in front of it and beside it, seen without seeing past its sides.
BOX_CAMERAS += [
    ((x, y, 1.6), (x * 1.3, y + 0.9, 0)) for x in (-2.0, 2.0) for y in (-2.4, -1.5, -0.7, 0.0)
]


def behind(p):
    """The back part of the box's sides, which the sensor never reads."""
    on_box = (np.abs(p[..., 0]) < 0.45) & (np.abs(p[..., 1]) < 0.45) & (p[..., 2] > 0.01)
    return on_box & (p[..., 1] > 0.05)


def _inside_box(p):
    return abs(p[0]) < 0.4 and abs(p[1]) < 0.4 and p[2] < 1.0


def _box_edges(found):
    return [
        g
        for g in found
        if g["kind"] == "not_seen" and abs(g["region"]["centre"][0]) < 0.6
        and abs(g["region"]["centre"][1]) < 0.6 and g["region"]["centre"][2] > 0.3
    ]  # fmt: skip


def test_the_unseen_back_of_a_box_is_viewed_from_beside_it_never_from_inside():
    # A far wall: the room behind the box was seen to be air.
    found, _ = gaps_of([BOX, FLOOR, box((-4, 2.2, 0), (4, 2.3, 3))], BOX_CAMERAS, behind)
    sides = _box_edges(found)
    assert sides
    viewed = [g for g in sides if g["viewpoints"]]
    assert viewed
    for g in viewed:
        for v in g["viewpoints"]:
            p, at = np.array(v["position"]), np.array(v["look_at"])
            assert not _inside_box(p)
            steps = [p + (at - p) * t for t in np.linspace(0, 0.8, 20)]
            assert not any(_inside_box(q) for q in steps), "the box is not in the way"
    # At least one stands past the edge, towards the back.
    assert any(v["position"][1] > g["region"]["centre"][1] for g in viewed for v in g["viewpoints"])


def test_a_space_never_seen_is_not_stood_in():
    # Nothing beyond the box: no photograph showed there is air behind it.
    cameras = [((x, -2.4, 0.9), (x, 0, 0.9)) for x in (-0.3, 0.3)]
    found, _ = gaps_of([BOX], cameras, behind)
    for g in found:
        for v in g["viewpoints"]:
            assert v["position"][1] < 0.45, v


def test_a_patch_seen_once_has_a_convex_outline_on_its_plane():
    rng = np.random.default_rng(1)
    pts = np.c_[rng.uniform(0, 1, 500), rng.uniform(0, 0.6, 500), np.zeros(500)]
    line = np.array(geometry.outline_region(pts))
    assert 4 <= len(line) <= geometry.MOST_POINTS
    assert np.abs(line[:, 2]).max() < 1e-6
    assert line[:, 0].max() > 0.97 and line[:, 1].max() > 0.57
    # Each turn goes the same way round.
    step = np.diff(np.vstack([line, line[:2]]), axis=0)
    turns = np.cross(step[:-1], step[1:])[:, 2]
    assert (turns > 0).all() or (turns < 0).all()
    assert geometry.outline_region(pts[:2]) is None
    assert geometry.outline_region(np.c_[np.arange(5.0), np.zeros(5), np.zeros(5)]) is None


def test_a_gap_with_no_surface_location_has_no_outline(wall):
    for g in wall[0]:
        if g["kind"] in ("pose_disagreement", "photo_not_joined"):
            assert "outline" not in g and g["viewpoints"] == []
        elif g["kind"] in ("far", "grazing", "few_photos") and g["scope"] == "region":
            assert len(g["outline"]) <= geometry.MOST_POINTS
