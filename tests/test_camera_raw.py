"""A RAW container Pillow cannot open keeps its camera identity (review of ec543ce, M1).

No real RAF, CR3, ORF or RW2 file is here: each test file is the container's opening bytes, and
LibRaw's two answers (the carried JPEG, the lens and shot data) are stood in.
"""

import io
from collections import namedtuple

import pytest
import rawpy
from PIL import ExifTags, Image

from recon.stages import camera_meta

_TAG = ExifTags.Base
HEADS = {
    "a.raf": b"FUJIFILMCCD-RAW 0201",
    "a.cr3": b"\x00\x00\x00\x18ftypcrx \x00\x00\x00\x01crx isom",
    "a.orf": b"IIRO\x08\x00\x00\x00",
    "a.rw2": b"IIU\x00\x18\x00\x00\x00",
}
Lens = namedtuple("Lens", "model make min_focal max_focal")
Other = namedtuple("Other", "focal_length timestamp")


def _carried(exif: bool) -> bytes:
    tags = Image.Exif()
    if exif:
        tags[_TAG.Make], tags[_TAG.Model] = "FUJIFILM", "X-T5"
        tags[ExifTags.IFD.Exif] = {
            _TAG.LensModel: "XF23mmF2",
            _TAG.FocalLength: 23.0,
            _TAG.FocalLengthIn35mmFilm: 35,
        }
    out = io.BytesIO()
    Image.new("RGB", (64, 48)).save(out, "JPEG", exif=tags)
    return out.getvalue()


def _libraw(monkeypatch, thumb: bytes, lens: Lens, other: Other):
    class Fake:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def open_file(self, path):
            pass

        def extract_thumb(self):
            return type("T", (), {"format": rawpy.ThumbFormat.JPEG, "data": thumb})()

    Fake.lens, Fake.other = lens, other
    monkeypatch.setattr(rawpy, "RawPy", Fake)


@pytest.mark.parametrize("name", HEADS)
def test_identity_comes_from_the_carried_jpeg(tmp_path, monkeypatch, name):
    path = tmp_path / name
    path.write_bytes(HEADS[name] + b"\x00" * 512)
    _libraw(monkeypatch, _carried(True), Lens("", "", 0.0, 0.0), Other(0.0, 0))
    got = camera_meta.read(path, (5200, 3900))
    assert (got["make"], got["model"], got["lens"]) == ("FUJIFILM", "X-T5", "XF23mmF2")
    assert (got["focal_mm"], got["f35"]) == (23.0, 35.0)
    assert got["original"] == [5200, 3900]


@pytest.mark.parametrize("name", HEADS)
def test_without_it_the_lens_and_focal_length_still_separate_zoom_steps(
    tmp_path, monkeypatch, name
):
    path = tmp_path / name
    path.write_bytes(HEADS[name] + b"\x00" * 512)
    _libraw(monkeypatch, _carried(False), Lens("RF14-35mm", "Canon", 14, 35), Other(14.0, 86400))
    got = camera_meta.read(path, (6000, 4000))
    assert got["lens"] == "RF14-35mm" and got["focal_mm"] == 14.0
    assert got["taken"].startswith("1970:01:0")


def test_a_fisheye_lens_by_its_name_is_a_fisheye():
    assert camera_meta.is_fisheye({"make": "Canon", "lens": "EF8-15mm f/4L Fisheye USM"})


def test_a_camera_split_off_with_one_to_three_photographs_gets_a_simple_model():
    known = {"make": "NIKON", "model": "D850", "f35": 24}
    assert camera_meta.colmap_model(known, 3, split=True) == "SIMPLE_RADIAL"
    assert camera_meta.colmap_model(known, 4, split=True) == "OPENCV"
    assert camera_meta.colmap_model(known, 3) == "OPENCV"
