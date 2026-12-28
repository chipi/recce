"""The preview, the import and the full pass read a file's lens and focal length by one rule
(recon.lens, ADR-0021). The table holds what the import's and the pass's EXIF readings give on the
same file, including where they still differ."""

import io
import math

import pytest
from PIL import ExifTags, Image

from recon import lens
from recon.service.calibration import intrinsics_from_exif
from recon.stages import camera_meta

_TAG = ExifTags.Base
F35, F = _TAG.FocalLengthIn35mmFilm, _TAG.FocalLength
PLANE = {F: 4.0, _TAG.FocalPlaneXResolution: 5000.0, _TAG.FocalPlaneResolutionUnit: 3}
TAKEN = {_TAG.ExifImageWidth: 4032}
WHOLE = 24 / math.hypot(36, 24) * 5040  # an iPhone's 4032 x 3024

STATED_28 = 28 / math.hypot(36, 24) * 5040

# (make, size, tags, what the import reads, what the full pass starts from)
TABLE = {
    "phone 4:3": ("Apple", (4032, 3024), {F35: 24}, WHOLE, WHOLE),
    "phone 16:9 crop": ("Apple", (4032, 2268), {F35: 24}, WHOLE, WHOLE),
    "DSLR, no 35 mm equivalent": ("Canon", (6000, 4000), {F: 50.0}, None, None),
    "nothing": (None, (4032, 3024), {}, None, None),
    "action camera, nothing": ("GoPro", (4032, 3024), {}, None, 2016.0),
    "focal plane": ("Canon", (4032, 3024), PLANE | TAKEN, 2000.0, 2000.0),
    # Unsettled, so each keeps what it did: the import takes the focal plane first, the pass the
    # stated equivalent.
    "focal plane and 35 mm": ("Canon", (4032, 3024), PLANE | TAKEN | {F35: 28}, 2000.0, STATED_28),
    # Unsettled: the import scales the density to a resized file, the pass refuses it.
    "focal plane, resized": ("Canon", (2016, 1512), PLANE | TAKEN, 1000.0, None),
    "focal plane, a cropped iPhone": ("Apple", (4032, 2268), PLANE | TAKEN, 2000.0, 2000.0),
}


def _jpeg(make: str | None, size: tuple[int, int], tags: dict) -> bytes:
    exif = Image.Exif()
    if make:
        exif[_TAG.Make] = make
    exif.get_ifd(ExifTags.IFD.Exif).update(tags)
    buffer = io.BytesIO()
    Image.new("RGB", size).save(buffer, "JPEG", exif=exif)
    return buffer.getvalue()


@pytest.mark.parametrize("case", list(TABLE))
def test_what_the_import_and_the_full_pass_read_from_one_file(tmp_path, case):
    make, size, tags, imported, passed = TABLE[case]
    data = _jpeg(make, size, tags)
    (tmp_path / "photo.jpg").write_bytes(data)

    found = intrinsics_from_exif(data, *size)
    start = camera_meta.focal_pixels(camera_meta.read(tmp_path / "photo.jpg"), size)

    assert (found and found["fx"]) == (imported and pytest.approx(imported, abs=0.2))
    assert start == (passed and pytest.approx(passed, abs=0.2))


def test_the_lens_type_has_one_rule():
    assert camera_meta.fisheye_rule is lens.fisheye_rule
    # The preview is told nothing of the maker or the lens name, and so starts a normal lens.
    assert lens.fisheye_rule({}) is None
