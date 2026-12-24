import io
import struct
import zlib

import pytest
from PIL import Image

from recon import limits


def png_header(width: int, height: int) -> bytes:
    """A PNG that declares a size and holds no pixels: nothing here may decode it."""

    def chunk(kind: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", b"") + chunk(b"IEND", b"")


def test_the_values_of_rfc_0022():
    assert limits.PHOTOGRAPH_BYTES == 200 * 1024 * 1024
    assert limits.JSON_BODY_BYTES == 8 * 1024 * 1024
    assert limits.IMAGE_PIXELS == 250_000_000
    assert limits.PHOTOGRAPHS == 50_000
    assert (limits.ARCHIVE_MEMBERS, limits.ARCHIVE_RATIO) == (500_000, 200)
    assert limits.SIDECAR_BYTES == 2 * 1024 * 1024
    assert limits.OPEN_UPLOADS == 4
    assert limits.FREE_RESERVE_BYTES == 2 * 1024**3


def test_pixels_are_read_from_the_header(tmp_path):
    data = png_header(400, 300)
    assert limits.image_pixels(data) == 120_000
    path = tmp_path / "a.png"
    path.write_bytes(data)
    assert limits.image_pixels(path) == 120_000


@pytest.mark.parametrize("size", [(20_000, 20_000), (60_000, 60_000)])
def test_an_image_over_the_limit_is_refused_without_decoding(size):
    with pytest.raises(limits.LimitError, match="megapixels"):
        limits.check_pixels(png_header(*size), what="the depth map")


def test_the_true_count_is_read_whatever_pillow_allows(monkeypatch):
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
    assert limits.image_pixels(png_header(400, 300)) == 120_000


def test_an_unknown_format_counts_nothing(tmp_path):
    assert limits.image_pixels(b"not an image") == 0
    assert limits.image_pixels(tmp_path / "missing.nef") == 0
    (tmp_path / "junk.nef").write_bytes(b"junk")
    assert limits.image_pixels(tmp_path / "junk.nef") == 0
    limits.check_pixels(b"not an image")


def test_the_limit_is_read_when_it_is_used(monkeypatch):
    buf = io.BytesIO()
    Image.new("RGB", (64, 48)).save(buf, "JPEG")
    limits.check_pixels(buf.getvalue())
    monkeypatch.setattr(limits, "IMAGE_PIXELS", 100)
    with pytest.raises(limits.LimitError):
        limits.check_pixels(buf.getvalue())
