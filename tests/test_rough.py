"""The rough surface of a camera solve and its evidence (recon.rough), on a made-up wall."""

import numpy as np
import pytest

from recon import rough

WELL = 10


def camera(x: float, y: float = 0.0, z: float = 1.5) -> dict:
    """Looks along +y, level."""
    return {
        "position": [x, y, z],
        "rotation": [[1, 0, 0], [0, 0, 1], [0, -1, 0]],
        "width": 4000,
        "height": 3000,
        "fx": 3000.0,
        "fy": 3000.0,
        "cx": 2000.0,
        "cy": 1500.0,
    }


# Ten spread before the left half of the wall, two side by side before the right half.
CAMERAS = [camera(x) for x in np.linspace(-4, 0, WELL)] + [camera(2.9), camera(3.1)]


def wall(count: int = 12_000, seed: int = 1) -> rough.Tracks:
    """A wall four units ahead: its left half is seen by the ten, its right half by the two."""
    said = np.random.default_rng(seed)
    points = np.column_stack(
        [said.uniform(-4, 4, count), 4 + said.normal(0, 0.005, count), said.uniform(0, 3, count)]
    )
    seen = [list(range(WELL)) if x < 0 else [WELL, WELL + 1] for x in points[:, 0]]
    return rough.Tracks(
        points,
        np.full((count, 3), 90, np.uint8),
        np.concatenate([[0], np.cumsum([len(s) for s in seen])]),
        np.concatenate(seen),
        np.array([c["position"] for c in CAMERAS], float),
    )


@pytest.fixture(scope="module")
def surface() -> rough.Surface:
    return rough.surface_of(wall())


def test_each_vertex_carries_who_sees_it(surface):
    left = surface.vertices[:, 0] < -1
    right = surface.vertices[:, 0] > 1
    assert left.sum() > 100 and right.sum() > 100
    assert np.median(surface.views[left]) == WELL and np.median(surface.views[right]) == 2
    assert np.median(surface.angle[left]) > 30 > 8 > np.median(surface.angle[right])
    assert set(np.unique(surface.photo[right])) <= {WELL, WELL + 1}
    assert abs(np.median(surface.vertices[:, 1]) - 4) < 0.05
    assert len(surface.triangles) <= rough.MAX_TRIANGLES
    assert tuple(np.median(surface.colours, axis=0)) == (90, 90, 90)


def test_the_surface_is_written_and_read_back(tmp_path, surface):
    path = tmp_path / "rough.ply"
    rough.write(path, surface)
    again = rough.read(path)
    for name in ("vertices", "triangles", "colours", "views", "angle", "photo"):
        np.testing.assert_array_equal(getattr(again, name), getattr(surface, name))
    # A viewer reads it as any coloured mesh.
    import open3d as o3d

    mesh = o3d.io.read_triangle_mesh(str(path))
    assert len(mesh.triangles) == len(surface.triangles) and mesh.has_vertex_colors()
    assert path.stat().st_size < 5_000_000


@pytest.mark.parametrize(
    "data", [b"", b"ply\nformat ascii 1.0\nend_header\n", b"ply\n" + b"x" * 100]
)
def test_a_file_that_is_not_a_rough_surface_is_refused(tmp_path, data):
    path = tmp_path / "rough.ply"
    path.write_bytes(data)
    with pytest.raises(ValueError):
        rough.read(path)


def test_a_file_cut_short_or_naming_no_vertex_is_refused(tmp_path, surface):
    path = tmp_path / "rough.ply"
    rough.write(path, surface)
    whole = path.read_bytes()
    path.write_bytes(whole[:-5])
    with pytest.raises(ValueError):
        rough.read(path)
    path.write_bytes(whole[:-4] + (10**8).to_bytes(4, "little"))
    with pytest.raises(ValueError):
        rough.read(path)


def test_a_place_is_the_part_few_photographs_see(surface):
    places = rough.places(surface, CAMERAS)
    assert places, "the right half of the wall is seen by two photographs side by side"
    for place in places:
        assert place["centre"][0] > -0.3 and place["views"] == 2
        assert place["photo"] in (WELL, WELL + 1) or place["photo"] is None
        assert 0 < place["radius"] < 3
    assert places[0]["photo"] is not None
    shares = [p["share"] for p in places]
    assert shares == sorted(shares, reverse=True) and 0.3 < sum(shares) < 0.6


def test_a_well_seen_wall_has_no_place():
    tracks = wall()
    every = [list(range(WELL))] * len(tracks.points)
    tracks.start = np.concatenate([[0], np.cumsum([len(s) for s in every])])
    tracks.camera = np.concatenate(every)
    # The cameras in front of the whole wall.
    centres = [camera(x) for x in np.linspace(-4, 4, WELL)] + CAMERAS[WELL:]
    tracks.centres = np.array([c["position"] for c in centres], float)
    assert rough.places(rough.surface_of(tracks), centres) == []


def test_what_stands_far_behind_the_subject_is_no_place():
    near, far = wall(), wall(3000, seed=2)
    far.points += [0, 60, 0]
    far.camera = np.full(len(far.points) * 2, WELL)
    far.camera[1::2] = WELL + 1
    far.start = np.arange(len(far.points) + 1) * 2
    both = rough.Tracks(
        np.vstack([near.points, far.points]),
        np.vstack([near.colours, far.colours]),
        np.concatenate([near.start, near.start[-1] + far.start[1:]]),
        np.concatenate([near.camera, far.camera]),
        near.centres,
    )
    for place in rough.places(rough.surface_of(both), CAMERAS):
        assert place["centre"][1] < 10


def test_too_few_points_make_no_surface():
    assert rough.surface_of(wall(rough.MIN_POINTS - 1)) is None


def test_a_model_that_cannot_be_read_makes_no_surface_and_raises_nothing(tmp_path):
    assert rough.make(tmp_path / "no-model", tmp_path / "rough.ply") is None
    assert not (tmp_path / "rough.ply").exists()


def test_the_surface_is_made_from_a_written_model(tmp_path):
    import pycolmap

    tracks = wall(2000)
    model = pycolmap.Reconstruction()
    lens = pycolmap.Camera(
        model="PINHOLE", width=4000, height=3000, params=[3000, 3000, 2000, 1500], camera_id=1
    )
    model.add_camera_with_trivial_rig(lens)
    turn = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float)  # world to camera
    seen = [[] for _ in CAMERAS]
    for point, cameras in enumerate(
        tracks.camera[tracks.start[i] : tracks.start[i + 1]] for i in range(len(tracks.points))
    ):
        for c in cameras:
            seen[c].append(point)
    for c, camera_ in enumerate(CAMERAS):
        image = pycolmap.Image(name=f"{c:06d}.jpg", camera_id=1, image_id=c + 1)
        image.points2D = pycolmap.Point2DList(
            [pycolmap.Point2D(np.zeros(2)) for _ in seen[c]] or []
        )
        pose = pycolmap.Rigid3d(
            pycolmap.Rotation3d(turn), -turn @ np.array(camera_["position"], float)
        )
        model.add_image_with_trivial_frame(image, pose)
    index = [{p: n for n, p in enumerate(points)} for points in seen]
    for i, xyz in enumerate(tracks.points):
        elements = [
            pycolmap.TrackElement(int(c) + 1, index[c][i])
            for c in tracks.camera[tracks.start[i] : tracks.start[i + 1]]
        ]
        pid = model.add_point3D(xyz, pycolmap.Track(elements), np.array([90, 90, 90], np.uint8))
        model.point3D(pid).error = 0.5
    folder = tmp_path / "sparse"
    folder.mkdir()
    model.write(folder)
    said = rough.make(folder, tmp_path / "rough.ply")
    assert said["points"] == 2000 and said["triangles"] > 1000
    surface = rough.read(tmp_path / "rough.ply")
    assert surface.photo.max() < len(CAMERAS)


def painted(distance_of_far: float, far_angle: int) -> tuple[rough.Surface, list[dict]]:
    """Two equal squares of wall before the cameras, each vertex's evidence set by hand: the left
    one well seen and near, the right one `distance_of_far` away with rays `far_angle` apart."""
    side = 40
    parts = []
    for x, y in ((-3, 4.0), (3, distance_of_far)):
        u, v = np.meshgrid(np.linspace(x - 2, x + 2, side), np.linspace(0, 3, side))
        parts.append(np.column_stack([u.ravel(), np.full(side**2, y), v.ravel()]))
    vertices = np.vstack(parts).astype(np.float32)
    at = np.arange(side**2).reshape(side, side)
    a, b, c, d = (at[i : side - 1 + i, j : side - 1 + j].ravel() for i in (0, 1) for j in (0, 1))
    one = np.vstack([np.column_stack([a, b, c]), np.column_stack([b, d, c])])
    triangles = np.vstack([one, one + side**2]).astype(np.int32)
    count = len(vertices)
    angle = np.repeat([60, far_angle], side**2).astype(np.uint8)
    surface = rough.Surface(
        vertices,
        triangles,
        np.zeros((count, 3), np.uint8),
        np.full(count, 9, np.uint8),
        angle,
        np.zeros(count, np.uint16),
    )
    return surface, [camera(x) for x in (-3.0, -1.0, 1.0, 3.0)]


def test_a_narrow_angle_counts_for_less_the_farther_the_part_is():
    """The same walk gives a part three times as far a third of the angle: it is no fault of its
    photographs."""
    near, cameras = painted(4.0, 8)
    assert [p["why"] for p in rough.places(near, cameras)] == ["one-side"]
    far, cameras = painted(10.0, 8)
    assert rough.places(far, cameras) == []
