"""The fixed views are for a person to look at: a flat field photographed straight down is seen
whole however the solver's frame lies, an object circled keeps its views, and a room still shows
its inside. No figure is made from them."""

import json

import numpy as np
import pytest
import trimesh
from PIL import Image

from recon.capture_set import YUP_TO_ZUP
from recon.ruler import complete, measure, panel, views_fixed
from recon.ruler.load import Camera
from recon.ruler.render import BACKGROUND

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def small_pictures(monkeypatch):
    monkeypatch.setattr(complete, "LONG_SIDE", 64)


# Any turn of the whole set, the second one putting it upside down.
TURNS = [
    np.array([[0.36, -0.8, 0.48], [0.8, 0.0, -0.6], [0.48, 0.6, 0.64]]),
    np.diag([1.0, -1.0, -1.0]),
    np.eye(3),
]


def _camera(index, eye, rotation):
    name = f"{index:06d}.png"
    return Camera("run-a", name, rotation, np.array(eye, float), 200, 200, 96, 72, 192, 144)


def _nadir(turn):
    """A drone 10 above a field at z = 0, looking straight down, then turned by `turn`."""
    down = np.diag([1.0, -1.0, -1.0])
    at = [(x, y, 10.0) for x in np.linspace(-6, 6, 4) for y in np.linspace(-6, 6, 3)]
    return [_camera(i, turn @ np.array(eye), turn @ down) for i, eye in enumerate(at)]


def _field(turn):
    grid = np.linspace(-10, 10, 41)
    x, y = (a.ravel() for a in np.meshgrid(grid, grid))
    vertices = np.column_stack([x, y, np.zeros_like(x)])
    faces = []
    for row in range(40):
        for column in range(40):
            i = row * 41 + column
            faces += [[i, i + 1, i + 41], [i + 1, i + 42, i + 41]]
    colours = np.tile(np.array([90, 170, 60], np.uint8), (len(vertices), 1))
    return trimesh.Trimesh(vertices @ turn.T, faces, vertex_colors=colours, process=False)


def _write(root, cameras, mesh, up=None):
    (root / "products").mkdir(parents=True)
    upright = mesh.copy()
    upright.vertices = mesh.vertices @ np.array(YUP_TO_ZUP)
    upright.export(root / "products" / "mesh_dense.glb")
    rows = [
        {
            "run_id": c.run_id,
            "photo_id": c.photo_id,
            "position": c.position.tolist(),
            "rotation": c.rotation.tolist(),
            "fx": c.fx,
            "fy": c.fy,
            "cx": c.cx,
            "cy": c.cy,
            "width": c.width,
            "height": c.height,
            "model": "PINHOLE",
        }
        for c in cameras
    ]
    (root / "cameras.json").write_text(json.dumps({"cameras": rows}))
    (root / "datasheet.json").write_text(json.dumps({"frame": {"name": "model", "up": up}}))
    return root


def _fixed_cells(out):
    """The pictures of the five fixed views, their label strips left out."""
    image = np.array(Image.open(out / "panel.png"))
    width, height = views_fixed.CELL
    tall = height + panel._LABEL
    return [
        image[row * tall + panel._LABEL : (row + 1) * tall, column * width : (column + 1) * width]
        for row, column in ((0, 0), (0, 1), (0, 2), (1, 0), (1, 1))
    ]


def _filled(cell):
    drawn = (cell != BACKGROUND).any(axis=2)
    rows, columns = np.nonzero(drawn)
    if not len(rows):
        return 0.0, 0.0
    span = max(np.ptp(rows) / cell.shape[0], np.ptp(columns) / cell.shape[1])
    return float(drawn.mean()), float(span)


@pytest.mark.parametrize("turn", TURNS)
def test_a_flat_field_seen_from_straight_above_fills_the_fixed_views(tmp_path, turn):
    rec = _write(tmp_path / "rec-a", _nadir(turn), _field(turn))
    card = measure.measure(rec, tmp_path / "out")
    assert "look one way" in card["panel"]["up"]
    assert card["panel"]["up_against_cameras"]["degrees"] == pytest.approx(0, abs=1e-3)
    assert card["panel"]["fixed_views_draw"].startswith("both faces")
    for cell in _fixed_cells(tmp_path / "out"):
        share, span = _filled(cell)
        # The box is what fills the picture; a square seen corner on reaches less far than its
        # box and covers half of the rectangle round it.
        assert share > 0.18 and span > 0.7
    for view in card["panel"]["views"][:4]:  # above the field, not edge on
        away = np.array(view["position"]) - turn @ np.zeros(3)
        assert np.degrees(np.arcsin(away @ turn[:, 2] / np.linalg.norm(away))) > 30


def test_a_wrong_stated_up_still_shows_the_surface(tmp_path):
    rec = _write(tmp_path / "rec-a", _nadir(np.eye(3)), _field(np.eye(3)), up="-z")
    card = measure.measure(rec, tmp_path / "out")
    assert card["panel"]["up"] == "datasheet.frame.up -z"
    assert card["panel"]["up_against_cameras"]["degrees"] == pytest.approx(180)
    for cell in _fixed_cells(tmp_path / "out"):
        assert _filled(cell)[0] > 0.18


def _looking_in(index, turn, height=2.0, radius=5.0):
    angle = 2 * np.pi * index / 12
    eye = np.array([radius * np.cos(angle), radius * np.sin(angle), height])
    z = -eye / np.linalg.norm(eye)
    x = np.cross(z, [0, 0, 1])
    x /= np.linalg.norm(x)
    rotation = np.column_stack([x, np.cross(z, x), z])
    return _camera(index, turn @ eye, turn @ rotation)


@pytest.mark.parametrize("height", [0.0, 2.0])
def test_an_object_circled_is_seen_from_above_the_ring(height):
    for turn in TURNS:
        up, said = views_fixed.up_from_cameras([_looking_in(i, turn, height) for i in range(12)])
        assert up == pytest.approx(turn[:, 2], abs=1e-6)
        assert "plane the cameras stand in" in said


def test_a_room_keeps_its_cutaway(tmp_path):
    room = trimesh.creation.box((20.0, 20.0, 6.0))
    cameras = [_looking_in(i, np.eye(3), height=0.5) for i in range(12)]
    rec = _write(tmp_path / "rec-a", cameras, room, up="+z")
    card = measure.measure(rec, tmp_path / "out")
    assert "inside the model" in card["panel"]["fixed_views_draw"]


def test_a_view_along_the_up_axis_is_not_turned():
    camera = _nadir(np.eye(3))[0]
    assert panel.turns(camera, np.array([0.0, 0.0, 1.0])) == 0
