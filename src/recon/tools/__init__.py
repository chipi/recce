"""The programs Recce may fetch for a person, one version each, from their makers (ADR-0044).

`downloads.json` is the one list: what this build knows, and nothing it looks up.
"""

from recon.tools.catalog import (
    Download,
    Program,
    current_platform,
    entry,
    load,
)
from recon.tools.errors import (
    AlreadyInstallingError,
    BadArchiveError,
    CannotWriteError,
    DamagedListError,
    FileGoneError,
    InstallCancelledError,
    InterruptedDownloadError,
    NoNetworkError,
    NotEnoughSpaceError,
    NotOfferedError,
    NotServedError,
    ProgramError,
    QuarantinedError,
    UntrustedAddressError,
    WrongFileError,
)
from recon.tools.installer import ProgramState, bin_dir, bin_dir_in, install, remove, state

__all__ = [
    "AlreadyInstallingError",
    "BadArchiveError",
    "CannotWriteError",
    "DamagedListError",
    "Download",
    "FileGoneError",
    "InstallCancelledError",
    "InterruptedDownloadError",
    "NoNetworkError",
    "NotEnoughSpaceError",
    "NotOfferedError",
    "NotServedError",
    "Program",
    "ProgramError",
    "ProgramState",
    "QuarantinedError",
    "UntrustedAddressError",
    "WrongFileError",
    "bin_dir",
    "bin_dir_in",
    "current_platform",
    "entry",
    "install",
    "load",
    "remove",
    "state",
]
