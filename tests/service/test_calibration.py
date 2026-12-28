import io
import math
from pathlib import Path

import pytest
from PIL import ExifTags, Image

from recon.service.calibration import intrinsics_from_exif

ETH3D_KICKER = Path.home() / ".cache/recce/datasets/eth3d/kicker/images/dslr_images/DSC_6487.JPG"


def jpeg_with(tags: dict[int, object], size=(600, 400)) -> bytes:
    exif = Image.Exif()
    ifd = exif.get_ifd(ExifTags.IFD.Exif)
    for tag, value in tags.items():
        ifd[tag] = value
    buf = io.BytesIO()
    Image.new("RGB", size, (90, 90, 90)).save(buf, "JPEG", exif=exif)
    return buf.getvalue()


F35 = ExifTags.Base.FocalLengthIn35mmFilm
F = ExifTags.Base.FocalLength
FPX = ExifTags.Base.FocalPlaneXResolution
FPU = ExifTags.Base.FocalPlaneResolutionUnit
PXW = ExifTags.Base.ExifImageWidth


def test_the_35mm_equivalent_gives_the_focal_in_pixels_over_the_diagonal():
    k = intrinsics_from_exif(jpeg_with({F35: 20}), 600, 400)
    assert k is not None and k["source"] == "exif_35mm"
    assert k["fx"] == pytest.approx(20 * math.hypot(600, 400) / math.hypot(36, 24))
    assert k["fy"] == k["fx"] and (k["cx"], k["cy"]) == (300.0, 200.0)


def test_the_focal_plane_resolution_wins_when_the_file_gives_it():
    # 4 mm on a sensor of 1,000 pixels per cm: 400 pixels at full size, 200 at half size.
    tags = {F: 4.0, FPX: 1000.0, FPU: 3, PXW: 1200}
    k = intrinsics_from_exif(jpeg_with(tags), 600, 400)
    assert k is not None and k["source"] == "exif_focal_plane"
    assert k["fx"] == pytest.approx(200.0)


def test_a_photograph_without_a_focal_length_has_no_calibration():
    assert intrinsics_from_exif(jpeg_with({}), 600, 400) is None
    assert intrinsics_from_exif(jpeg_with({F: 4.0}), 600, 400) is None
    assert intrinsics_from_exif(b"not an image", 600, 400) is None


@pytest.mark.skipif(not ETH3D_KICKER.is_file(), reason="the ETH3D kicker scene is not cached")
def test_a_real_dslr_photograph_lands_near_its_measured_calibration():
    # ETH3D measured fx 3410.34 for this camera (a fisheye model, so a pinhole guess differs a
    # little); the guess from EXIF is good to a few percent, enough to start matching.
    k = intrinsics_from_exif(ETH3D_KICKER.read_bytes(), 6048, 4032)
    assert k is not None
    assert abs(k["fx"] - 3410.34) / 3410.34 < 0.03
