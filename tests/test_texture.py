"""Texturing a mesh from the photographs (recon.texture)."""

import json
import struct

import numpy as np
from PIL import Image

from recon import surface, texture


def _plane(n=6, z=2.0):
    """An n x n grid of vertices on the plane z = 2 m in front of a camera at the origin."""
    xs = np.linspace(-0.5, 0.5, n)
    v = np.array([[x, y, z] for y in xs for x in xs])
    f = []
    for r in range(n - 1):
        for c in range(n - 1):
            i = r * n + c
            f += [[i, i + 1, i + n], [i + 1, i + n + 1, i + n]]
    return v, np.array(f)


def _view(key, x=0.0, depth=None, size=(200, 150), image=None):
    w2c = np.eye(4)
    w2c[0, 3] = -x
    k = np.array([[150.0, 0, size[0] / 2], [0, 150.0, size[1] / 2], [0, 0, 1]])
    return texture.View(key, image or Image.new("RGB", size, (200, 30, 30)), k, w2c, depth)


def _glb_json(path):
    data = path.read_bytes()
    length = struct.unpack_from("<I", data, 12)[0]
    return json.loads(data[20 : 20 + length])


def test_every_face_in_front_of_a_view_takes_it():
    v, f = _plane()
    assert (texture.choose_views(v, f, [_view("a")], min_faces=0) == 0).all()


def test_a_view_blocked_on_one_side_textures_only_the_other():
    v, f = _plane()
    depth = np.full((15, 20), 2.0)
    depth[:, :10] = 1.0  # the left half of the image saw something at 1 m, in front of the plane
    best = texture.choose_views(v, f, [_view("half", depth=depth)], min_faces=0)
    centres_x = v[f].mean(axis=1)[:, 0]
    assert (best[centres_x < -0.15] == -1).all()
    assert (best[centres_x > 0.15] == 0).all()


def test_neighbour_voting_removes_a_lone_face():
    _, f = _plane()
    best = np.zeros(len(f), dtype=int)
    best[7] = 1
    sees = np.ones((2, len(f)), dtype=bool)
    assert (texture.smooth(best, f, sees) == 0).all()
    blind = sees.copy()
    blind[0, 7] = False  # view 0 cannot see face 7: it keeps its own
    assert texture.smooth(best, f, blind)[7] == 1


def test_a_view_with_few_faces_gives_them_to_the_next_best():
    v, f = _plane()
    near = _view("near")
    far = _view("far", x=0.05)
    split = texture.choose_views(v, f, [near, far], min_faces=0)
    counts = np.bincount(split, minlength=2)
    assert counts.min() > 0  # both views take some faces when none is dropped
    best = texture.choose_views(v, f, [near, far], min_faces=counts.max())
    assert (best == counts.argmax()).all()  # the smaller one's faces go to the bigger


def test_colour_fit_recovers_a_gain_and_offset():
    rng = np.random.default_rng(1)
    target = rng.uniform(0.1, 0.9, (200, 3))
    sampled = (target - 0.05) / 1.2
    fit = texture.colour_fit(sampled, target)
    assert np.allclose(fit[0], 1.2, atol=1e-6) and np.allclose(fit[1], 0.05, atol=1e-6)


def test_the_glb_has_plain_materials_and_upright_uvs(tmp_path):
    v, f = _plane()
    left_red = Image.new("RGB", (200, 150), (0, 0, 255))
    left_red.paste((255, 0, 0), (0, 0, 100, 150))  # the image's left half is red
    scene, stats = texture.textured_scene(
        v, f, None, [_view("a", image=left_red), _view("b", x=5.0)], min_faces=0
    )
    assert stats["textured_share"] == 1.0 and stats["views_used"] == 1
    out = tmp_path / "m.glb"
    scene.export(out)
    doc = _glb_json(out)
    pbr = doc["materials"][0]["pbrMetallicRoughness"]
    assert pbr.get("baseColorFactor", [1, 1, 1, 1]) == [1, 1, 1, 1]
    assert pbr.get("metallicFactor") == 0
    # The vertex at the image's top left (x -0.5, y -0.5 at 2 m) maps to UV u 0, v 1 after the flip.
    part = next(iter(scene.geometry.values()))
    corner = np.argmin(np.linalg.norm(part.vertices - [-0.5, -0.5, 2.0], axis=1))
    u, vv = part.visual.uv[corner]
    assert u < 0.05 and vv > 0.95


def test_flying_pixels_are_dropped_and_far_medium_confidence_too():
    depth = np.full((10, 10), 1000, np.uint16)
    depth[:, 5:] = 3500  # an edge from 1 m to 3.5 m
    conf = np.full((10, 10), 2, np.uint8)
    out = surface.masked_depth(depth, conf, 1)
    assert (out[:, 4] == 0).all() and (out[:, 5] == 0).all()
    assert (out[:, :4] == 1000).all() and (out[:, 6:] == 3500).all()
    conf[:, 6:] = 1  # medium confidence beyond 3 m: dropped
    assert (surface.masked_depth(depth, conf, 1)[:, 6:] == 0).all()
    assert (surface.masked_depth(depth, conf, 2)[:, :4] == 1000).all()
