"""Texturing a mesh from the photographs (recon.texture)."""

import numpy as np
from PIL import Image

from recon import texture


def _plane(n=6, z=2.0):
    """An n x n grid of vertices on the plane z, faces facing the camera at the origin."""
    xs = np.linspace(-0.5, 0.5, n)
    v = np.array([[x, y, z] for y in xs for x in xs])
    f = []
    for r in range(n - 1):
        for c in range(n - 1):
            i = r * n + c
            f += [[i, i + 1, i + n], [i + 1, i + n + 1, i + n]]
    return v, np.array(f)


def _view(key, x=0.0, depth=None, size=(200, 150)):
    w2c = np.eye(4)
    w2c[0, 3] = -x
    k = np.array([[150.0, 0, size[0] / 2], [0, 150.0, size[1] / 2], [0, 0, 1]])
    return texture.View(key, Image.new("RGB", size, (200, 30, 30)), k, w2c, depth)


def test_every_face_in_front_of_a_view_takes_it():
    v, f = _plane()
    best, uvs = texture.choose_views(v, f, [_view("a")])
    assert (best == 0).all()
    assert uvs[0].shape == (len(v), 2)


def test_a_view_whose_depth_disagrees_does_not_texture():
    v, f = _plane()
    wall = np.full((15, 20), 1.0)  # its LiDAR saw something at 1 m, in front of the plane at 2 m
    best, _ = texture.choose_views(v, f, [_view("blocked", depth=wall)])
    assert (best == -1).all()
    agrees = np.full((15, 20), 2.0)
    best, _ = texture.choose_views(v, f, [_view("clear", depth=agrees)])
    assert (best == 0).all()


def test_neighbour_voting_removes_a_lone_face():
    _, f = _plane()
    best = np.zeros(len(f), dtype=int)
    best[7] = 1
    sees = np.ones((2, len(f)), dtype=bool)
    out = texture.smooth(best, f, sees)
    assert (out == 0).all()
    blind = sees.copy()
    blind[0, 7] = False  # view 0 cannot see face 7: it keeps its own
    assert texture.smooth(best, f, blind)[7] == 1


def test_the_scene_has_one_textured_part_per_used_view(tmp_path):
    v, f = _plane()
    scene, stats = texture.textured_scene(v, f, None, [_view("a"), _view("b", x=5.0)])
    assert stats["textured_faces"] == len(f)
    assert stats["views_used"] == 1
    out = tmp_path / "m.glb"
    scene.export(out)
    assert out.stat().st_size > 0
