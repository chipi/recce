"""The working photographs' size, from their headers, read in the decoder's own process: the
bytes are a member's and libheif is native code (M10 of the first closing review)."""

from __future__ import annotations

from PIL import Image

from .. import limits


def sizes(paths: list[str]) -> list[int]:
    """[long side, most pixels] of those that can be read; zeros when none can."""
    limits.register_heif()
    side = pixels = 0
    for path in paths:
        try:
            with Image.open(path) as im:
                side = max(side, *im.size)
                pixels = max(pixels, im.width * im.height)
        except (OSError, ValueError, Image.DecompressionBombError):
            continue
    return [side, pixels]
