"""The agreement check of the camera step does not hold every photograph's rays at once."""

import tracemalloc
from types import SimpleNamespace

import numpy as np
import pytest

pycolmap = pytest.importorskip("pycolmap")

from recon import sfm  # noqa: E402

PHOTOS, KEYPOINTS = 200, 20_000


class _Database:
    """Each photograph matched with the next one and the one after it."""

    def __init__(self) -> None:
        self.pairs = [(i, j) for i in range(1, PHOTOS + 1) for j in (i + 1, i + 2) if j <= PHOTOS]
        self.points = np.random.default_rng(1).uniform(-500, 500, (KEYPOINTS, 2)).astype("f4")

    def read_all_images(self):
        return [SimpleNamespace(image_id=i, name=str(i)) for i in range(1, PHOTOS + 1)]

    def read_two_view_geometry_num_inliers(self):
        ids = [pycolmap.image_pair_to_pair_id(i, j) for i, j in self.pairs]
        return ids, [3] * len(ids)

    def read_two_view_geometry(self, i, j):
        return SimpleNamespace(inlier_matches=np.array([[0, 0], [1, 1], [2, 2]]))

    def read_keypoints(self, image_id):
        return self.points.copy()

    def close(self) -> None:
        pass


def _reconstruction():
    def image(name):
        pose = SimpleNamespace(
            rotation=SimpleNamespace(matrix=lambda: np.eye(3)),
            translation=np.array([float(name), 0.0, 0.0]),
        )
        return SimpleNamespace(name=str(name), camera_id=1, cam_from_world=lambda: pose)

    camera = SimpleNamespace(cam_from_img=lambda xy: xy / 1000, mean_focal_length=lambda: 1000.0)
    return SimpleNamespace(
        reg_image_ids=lambda: range(1, PHOTOS + 1), image=image, cameras={1: camera}
    )


def test_the_rays_held_do_not_grow_with_the_photographs(monkeypatch, tmp_path):
    monkeypatch.setattr(sfm.pycolmap.Database, "open", lambda path: _Database())
    monkeypatch.setattr(sfm, "AGREE_RAYS_HELD", 8, raising=False)
    rec = _reconstruction()
    every = PHOTOS * KEYPOINTS * 12  # all of them, in bytes: 48 MB

    tracemalloc.start()
    try:
        found = sfm._agreeing(rec, tmp_path / "db")
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert len(found) == 2 * PHOTOS - 3 and all(total == 3 for *_, total in found)
    assert peak < every / 4, f"{peak / 1e6:.0f} MB"
