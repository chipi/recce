"""What a full pass sends of each photograph: orientation, camera, size, and the look set."""

import hashlib
import io
import json

import httpx
import numpy as np
import pytest
from PIL import ExifTags, Image

from recon.develop import Recipe
from recon.project import ProjectStore
from recon.service import fullpass as fp
from recon.service import renditions

_TAG = ExifTags.Base
CONVENTION = {"direction": "camera_to_world", "axes": "opencv", "up": "+z"}


def photo(size=(640, 480), orientation=None, make=None, model=None, f35=None, level=90) -> bytes:
    pixels = np.full((size[1], size[0], 3), level, np.uint8)
    pixels[: size[1] // 2, : size[0] // 2] = 200  # a corner to tell a turn by
    exif = Image.Exif()
    if orientation:
        exif[_TAG.Orientation] = orientation
    if make:
        exif[_TAG.Make] = make
    if model:
        exif[_TAG.Model] = model
    if f35:
        exif[ExifTags.IFD.Exif] = {_TAG.FocalLengthIn35mmFilm: f35, _TAG.FocalLength: 4.2}
    buf = io.BytesIO()
    Image.fromarray(pixels).save(buf, "JPEG", quality=95, exif=exif)
    return buf.getvalue()


def project_of(tmp_path, images, record=None, depth=None):
    project = ProjectStore(tmp_path).create("Set")
    run = project.create_run("capture_set", "test", {"pose_convention": CONVENTION})
    for i, data in enumerate(images, 1):
        with Image.open(io.BytesIO(data)) as im:
            w, h = im.size
        sha = hashlib.sha256(data + bytes([i])).hexdigest()
        project.store_photo(run, i, "jpeg", data, sha, dict(record or {}), w, h, depth=depth)
    return project, run


class Blobs:
    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}
        self.client = httpx.Client(
            transport=httpx.MockTransport(self.handle), base_url="http://s/server/v1/"
        )

    def handle(self, request: httpx.Request) -> httpx.Response:
        key = request.url.path.rsplit("/", 1)[1]
        if request.method == "HEAD":
            return httpx.Response(200 if key in self.blobs else 404)
        self.blobs[key] = request.content
        return httpx.Response(201)


def send(project, snapshot=None):
    server = Blobs()
    inputs = fp.job_inputs(project, server.client, snapshot or {}, lambda *a: None)
    return inputs, server.blobs


def images_of(inputs, blobs, key="working_images"):
    return [Image.open(io.BytesIO(blobs[e["sha256"]])) for e in inputs.get(key, [])]


def test_a_portrait_photograph_arrives_upright_with_its_focal_length(tmp_path):
    data = photo(orientation=6, make="NIKON CORPORATION", model="NIKON D850", f35=28)
    project, _ = project_of(tmp_path, [data])
    (got,) = images_of(*send(project))
    assert got.size == (480, 640)  # turned as the camera was held
    assert np.asarray(got)[20, -20].mean() > 180  # the bright corner is now top right
    exif = got.getexif()
    assert exif.get(_TAG.Orientation, 1) == 1
    assert exif[_TAG.Model] == "NIKON D850"
    assert exif.get_ifd(ExifTags.IFD.Exif)[_TAG.FocalLengthIn35mmFilm] == 28


def test_a_phone_capture_keeps_its_stored_pixels_and_carries_no_exif(tmp_path):
    record = {"intrinsics": {"fx": 500, "fy": 500, "cx": 320, "cy": 240}}
    data = photo(orientation=6, make="Apple", model="iPhone", f35=24)
    depth = io.BytesIO()
    Image.fromarray(np.full((48, 64), 1000, np.uint16)).save(depth, "PNG")
    project, run = project_of(tmp_path, [data], record, depth=depth.getvalue())
    inputs, blobs = send(project)
    today = fp.working_copy(project.run_dir(run) / "images" / "000001.jpeg", 1600)
    assert blobs[inputs["working_images"][0]["sha256"]] == today
    (got,) = images_of(inputs, blobs)
    assert got.size == (640, 480) and not got.getexif()
    assert json.loads(blobs[inputs["intrinsics"]])[0]["width"] == 640


def test_photographs_without_depth_are_sent_at_3200_px_and_never_upscaled(tmp_path):
    project, _ = project_of(tmp_path, [photo((4000, 3000)), photo((800, 600), level=40)])
    inputs, blobs = send(project)
    assert [im.size for im in images_of(inputs, blobs)] == [(3200, 2400), (800, 600)]
    working = json.loads(blobs[inputs["preview"]])["working"]
    assert working == {"long_side": 3200, "jpeg_quality": 90, "depth": False, "look_images": 0}


def test_a_capture_with_depth_keeps_the_1600_px_working_size(tmp_path):
    depth = io.BytesIO()
    Image.fromarray(np.full((48, 64), 1000, np.uint16)).save(depth, "PNG")
    project, _ = project_of(tmp_path, [photo((4000, 3000))], depth=depth.getvalue())
    inputs, blobs = send(project)
    assert images_of(inputs, blobs)[0].size == (1600, 1200)
    assert json.loads(blobs[inputs["preview"]])["working"]["long_side"] == 1600


def test_the_working_size_can_be_chosen(tmp_path):
    project, _ = project_of(tmp_path, [photo((4000, 3000))])
    inputs, blobs = send(project, {"working": {"long_side": 2000}})
    assert images_of(inputs, blobs)[0].size == (2000, 1500)


def test_a_look_is_sent_beside_the_matching_set_which_it_leaves_alone(tmp_path):
    project, run = project_of(tmp_path, [photo(orientation=6), photo(level=40)])
    plain, plain_blobs = send(project)
    assert "look_images" not in plain
    renditions.save_group(
        project,
        run,
        {"preset": "neutral", "matching": Recipe().to_dict(), "look": Recipe(exposure=1).to_dict()},
    )
    inputs, blobs = send(project)
    assert inputs["working_images"] == plain["working_images"]
    looks = inputs["look_images"]
    assert [(e["run_id"], e["photo_id"]) for e in looks] == [
        (e["run_id"], e["photo_id"]) for e in inputs["working_images"]
    ]
    for look, matching in zip(
        images_of(inputs, blobs, "look_images"), images_of(inputs, blobs), strict=True
    ):
        assert look.size == matching.size
        assert np.asarray(look).mean() > np.asarray(matching).mean() + 10
    assert json.loads(blobs[inputs["preview"]])["working"]["look_images"] == 2
    assert plain_blobs  # both passes uploaded


@pytest.mark.parametrize("size", [0, 100, "big", True])
def test_an_impossible_working_size_is_refused(tmp_path, size):
    project, _ = project_of(tmp_path, [photo()])
    with pytest.raises(fp.ServerError, match="working size"):
        send(project, {"working": {"long_side": size}})
