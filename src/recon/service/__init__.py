"""The Studio engine's HTTP service: pairing, projects, photo upload, events, full pass, shares."""

from PIL import Image

from recon import limits

# Set once for this process: Pillow's own guard, at the same limit as the Studio's checks.
Image.MAX_IMAGE_PIXELS = limits.IMAGE_PIXELS

from recon.service.app import create_app  # noqa: E402

__all__ = ["create_app"]
