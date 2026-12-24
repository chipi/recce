"""Recce: the reconstruction engine."""

from importlib.metadata import PackageNotFoundError as _NotInstalled
from importlib.metadata import version as _version

# The protocol between a Recce server, its Studios and its render agents. Raise it when one side
# can no longer work with an older other side.
SERVER_PROTOCOL = 2

try:
    __version__ = _version("recon")
except _NotInstalled:  # run from a source tree that was never installed
    __version__ = "0+unknown"
