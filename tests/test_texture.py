"""Texturing a mesh from the photographs (recon.texture)."""

import json
import struct

import numpy as np
import pytest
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


def test_the_colour_gain_ignores_clipped_samples_and_stays_in_range():
    rng = np.random.default_rng(1)
    scene = rng.uniform(0.2, 0.7, (500, 3))
    noisy = np.clip(scene + rng.normal(0, 0.15, scene.shape), 0, 1)
    assert np.allclose(texture.colour_gain(noisy, scene), 1, atol=0.08)
    blown = scene.copy()
    blown[:200] = 1.0  # clipped highlights say nothing about exposure
    assert np.allclose(texture.colour_gain(blown, scene), 1, atol=0.08)
    assert (texture.colour_gain(scene * 0.1, scene) == 2.0).all()
    assert (texture.colour_gain(scene, scene * 0.1) == 0.5).all()


def test_too_few_samples_leave_the_photograph_as_it_is():
    assert (texture.colour_gain(np.full((5, 3), 0.2), np.full((5, 3), 0.6)) == 1).all()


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


def _stripes(low=60, high=190):
    a = np.full((150, 200, 3), low, np.uint8)
    a[:, (np.arange(200) // 8) % 2 == 1] = high
    return a


def _corrected(photo, scene):
    """The texture written for `photo` when the fused colours hold the level of `scene` and none of
    its detail, and the crop of `photo` it came from."""
    v, f = _plane(n=30)
    view = _view("a", image=Image.fromarray(photo))
    uv, _ = texture._project(view, v)
    level = scene[uv[:, 1].astype(int), uv[:, 0].astype(int)].mean(axis=0) / 255.0
    colours = np.tile(level, (len(v), 1))
    out, _ = texture.textured_scene(v, f, colours, [view], image_scale=1.0, min_faces=0)
    part = next(iter(out.geometry.values()))
    made = np.asarray(part.visual.material.baseColorTexture.convert("RGB")).astype(float)
    x0, y0 = np.floor(uv.min(axis=0)).astype(int) - 2
    x1, y1 = np.ceil(uv.max(axis=0)).astype(int) + 2
    return made, photo[y0:y1, x0:x1].astype(float)


def _decode(v):
    v = np.asarray(v) / 255.0
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)


def _encode(x):
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - 0.055) * 255


def test_blurred_fused_colours_do_not_flatten_a_photograph_of_the_same_exposure():
    made, crop = _corrected(_stripes(), _stripes())
    assert made.std() == pytest.approx(crop.std(), rel=0.05)
    assert made.mean() == pytest.approx(crop.mean(), rel=0.03)


def test_a_photograph_one_stop_dark_is_doubled_in_linear_light():
    scene = _stripes()
    photo = np.round(_encode(_decode(scene) / 2)).astype(np.uint8)
    made, crop = _corrected(photo, scene)
    for level in (crop.min(), crop.max()):
        near = np.abs(crop - level) < 1
        inner = near & np.roll(near, 3, axis=1) & np.roll(near, -3, axis=1)
        assert np.median(_decode(made[inner])) / _decode(level) == pytest.approx(2, rel=0.05)
