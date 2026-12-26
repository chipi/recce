"""The ruler's renders and its undistorted photographs: a wrong convention or a flipped texture
makes every picture figure meaningless."""

import numpy as np
import pycolmap
import pytest
import trimesh
from PIL import Image

from recon.ruler import photo, render
from recon.ruler.load import Camera

pytestmark = pytest.mark.unit


def _camera(width=80, height=60, focal=60.0, position=(0, 0, 0), name="a.png"):
    return Camera(
        "run-a",
        name,
        np.eye(3),
        np.array(position, float),
        focal,
        focal,
        width / 2,
        height / 2,
        width,
        height,
    )


def _quad(z, half=1.0, **visual):
    """A square facing a camera that looks along +z from the origin."""
    v = [[-half, -half, z], [half, -half, z], [half, half, z], [-half, half, z]]
    return trimesh.Trimesh(v, [[0, 2, 1], [0, 3, 2]], process=False, **visual)


def test_a_texture_is_read_the_right_way_up():
    picture = np.zeros((64, 64, 3), np.uint8)
    picture[:32, :32] = (255, 0, 0)  # the picture's top left
    picture[32:, 32:] = (0, 255, 0)
    # trimesh counts v from the bottom; the camera's y runs down.
    uv = [[0, 1], [1, 1], [1, 0], [0, 0]]
    visual = trimesh.visual.TextureVisuals(uv=uv, image=Image.fromarray(picture))
    scene = render.Scene([_quad(2.0, visual=visual)])
    image = scene.colour(scene.cast(_camera()))
    assert tuple(image[15, 25]) == (255, 0, 0)
    assert tuple(image[45, 55]) == (0, 255, 0)
    assert tuple(image[15, 55]) == (0, 0, 0)


def test_surfaces_seen_from_behind_are_passed_through():
    near, far = _quad(2.0), _quad(3.0, half=2.0)
    near.invert()
    scene = render.Scene([near, far])
    camera = _camera()
    cast = scene.cast(camera)
    assert cast["part"][30, 40] == 0 and not cast["facing"][30, 40]
    through = scene.facing_only(camera, cast)
    assert through["hit"][30, 40] and through["part"][30, 40] == 1


def test_points_nearer_the_camera_are_on_top():
    xyz = np.array([[0, 0, 2.0], [0, 0, 1.0]])
    rgb = np.array([[10, 10, 10], [200, 200, 200]], np.uint8)
    assert tuple(render.points(_camera(), xyz, rgb)[30, 40]) == (200, 200, 200)


def test_lens_distortion_is_taken_out():
    lens = pycolmap.Camera(
        model="OPENCV", params=[120, 120, 100, 75, -0.15, 0.03, 0, 0], width=200, height=150
    )
    pinhole = _camera(200, 150, 120.0)
    direction = np.array([0.6, 0.4, 1.0])
    at = lens.img_from_cam(direction.reshape(1, 3))[0]
    taken = np.zeros((150, 200, 3), np.uint8)
    x, y = (round(float(v) - 0.5) for v in at)
    taken[y - 1 : y + 2, x - 1 : x + 2] = 255
    out, inside = photo.undistorted(taken, lens, pinhole)
    found = np.argwhere(out[..., 0] > 128).mean(axis=0) + 0.5
    expected = [120 * 0.4 + 75, 120 * 0.6 + 100]
    assert found == pytest.approx(expected, abs=1.5)
    assert abs(found[1] - at[0]) > 4  # the distortion was large enough to tell
    assert inside.any()


def test_the_lens_of_a_photograph_is_told_by_its_focal_length():
    short = pycolmap.Camera(model="PINHOLE", params=[100, 100, 100, 75], width=200, height=150)
    long = pycolmap.Camera(model="PINHOLE", params=[150, 150, 100, 75], width=200, height=150)
    assert photo.lens_for([short, long], _camera(200, 150, 150.0)) is long
    with pytest.raises(photo.PhotoError):
        photo.lens_for([short, long], _camera(200, 150, 120.0))
