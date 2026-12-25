"""The Studio engine's HTTP service: pairing, projects, photo upload, events, full pass, shares."""

from PIL import Image

from recon import limits

# Set once for this process: Pillow's own guard, at the same limit as the Studio's checks.
Image.MAX_IMAGE_PIXELS = limits.IMAGE_PIXELS

__all__ = ["create_app"]


def __getattr__(name: str):
    # Lazy: a Recce server imports install and network from here, on a machine that has none of
    # the libraries the Studio's app needs.
    if name == "create_app":
        from recon.service.app import create_app

        return create_app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
