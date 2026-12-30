"""The places of a pass's rough surface are worked out once for what was read."""

import numpy as np
import pytest

from recon import rough
from recon.service import next_pass


def wall(side: int = 40) -> rough.Surface:
    """A square of wall at y = 4, seen by two photographs everywhere."""
    x, z = np.meshgrid(np.linspace(-2, 2, side), np.linspace(-1.5, 1.5, side))
    vertices = np.column_stack([x.ravel(), np.full(side**2, 4.0), z.ravel()]).astype(np.float32)
    at = np.arange(side**2).reshape(side, side)
    a, b, c, d = (at[i : side - 1 + i, j : side - 1 + j].ravel() for i in (0, 1) for j in (0, 1))
    count = len(vertices)
    return rough.Surface(
        vertices,
        np.vstack([np.column_stack([a, b, c]), np.column_stack([b, d, c])]).astype(np.int32),
        np.full((count, 3), 90, np.uint8),
        np.full(count, 2, np.uint8),
        np.full(count, 3, np.uint8),
        np.zeros(count, np.uint16),
    )


def camera(photo: str, x: float = 0.0) -> dict:
    return {
        "run_id": "run-a",
        "photo_id": photo,
        "position": [x, 0, 0],
        "rotation": [[1, 0, 0], [0, 0, 1], [0, -1, 0]],
        "width": 100,
        "height": 100,
        "fx": 80,
        "fy": 80,
        "cx": 50,
        "cy": 50,
    }


@pytest.fixture
def made(tmp_path, monkeypatch):
    folder = tmp_path / "rec-a"
    (folder / "products").mkdir(parents=True)
    rough.write(folder / "products" / "rough.ply", wall())
    calls = []
    real = rough.places
    monkeypatch.setattr(rough, "places", lambda *a: calls.append(1) or real(*a))
    return folder, [camera("1.jpg")], calls


def asked(folder, cameras):
    return next_pass._rough_places(folder, cameras)


def test_the_places_are_worked_out_once(made):
    folder, cameras, calls = made
    first = asked(folder, cameras)
    assert first and first[0]["photo"] == ("run-a", "1.jpg")
    first[0]["photo"] = "changed by a caller"
    assert asked(folder, cameras)[0]["photo"] == ("run-a", "1.jpg") and len(calls) == 1


def test_another_surface_other_cameras_and_other_limits_are_worked_out_anew(made, monkeypatch):
    folder, cameras, calls = made
    asked(folder, cameras)
    rough.write(folder / "products" / "rough.ply", wall(30))
    asked(folder, cameras)
    assert len(calls) == 2
    assert asked(folder, [camera("2.jpg", 0.5)])[0]["photo"] == ("run-a", "2.jpg")
    assert len(calls) == 3
    monkeypatch.setattr(rough, "FEW_VIEWS", 1)
    monkeypatch.setattr(rough, "NARROW_DEG", 1)
    assert asked(folder, cameras) == [] and len(calls) == 4


def test_a_deleted_surface_is_not_served_from_what_was_kept(made):
    folder, cameras, _ = made
    assert asked(folder, cameras)
    (folder / "products" / "rough.ply").unlink()
    assert asked(folder, cameras) is None


def test_what_is_kept_is_bounded(made, monkeypatch):
    folder, _, calls = made
    monkeypatch.setattr(next_pass, "MOST_KEPT", 2)
    for name in ("1.jpg", "2.jpg", "3.jpg", "1.jpg"):
        asked(folder, [camera(name)])
    assert len(calls) == 4 and len(next_pass._places) == 2
