"""Whose fault a stage's failure is, from what the node said: "<Type>: <message>" (M1 of the first
closing review). Judged by the server, so that a node from before this is covered too.

`node`: the machine's (disk, install, container daemon, GPU): another node may well do the work.
`input`: the photographs or parameters: it fails anywhere, so it fails at once.
`unsure`: anything else, which gets one try on another node.
"""

from __future__ import annotations

_NODE_TYPES = (
    "ImportError",
    "ModuleNotFoundError",
    "FileNotFoundError",
    "PermissionError",
    "MemoryError",
    "StageMemoryError",
    "StageKilledError",
)
_NODE_WORDS = (
    # The disk and the operating system: ENOSPC, EDQUOT, EROFS, EIO, ENOMEM, EMFILE, ENFILE.
    "[errno 28]", "no space left", "[errno 122]", "quota exceeded", "[errno 30]", "[errno 5]",
    "[errno 12]", "cannot allocate memory", "[errno 24]", "[errno 23]",
    # A tool or a container engine that is not there.
    "is not installed on this node", "agent has no stage", "docker daemon", "docker.sock",
    "error during connect", "docker: error",
    # A graphics driver that does not start.
    "cuda", "nvidia", "vulkan", "graphics adapter", "no gpu", "gpu device", "metal device",
)  # fmt: skip
_INPUT_TYPES = (
    "ValueError",
    "ParamError",
    "LimitError",
    "CaptureSetError",
    "ModelError",
    "PointCloudError",
    "UnsafeNameError",
    "UnidentifiedImageError",
    "DecompressionBombError",
    "DecodeError",
    "VideoError",
)


def classify(error: str) -> str:
    kind = error.partition(":")[0].strip()
    said = error.lower()
    if kind in _NODE_TYPES or any(word in said for word in _NODE_WORDS):
        return "node"
    return "input" if kind in _INPUT_TYPES else "unsure"


def blames_the_stage(ending: str) -> str | None:
    """What an attempt's ending says the stage failed with, where that counts against the node:
    not the network's failures, not the input's, and not a kill nothing accounts for, which the
    same node tries again (ADR-0020)."""
    error = ending.removeprefix("failed: ")
    if (
        error == ending
        or error.startswith(("TransferError", "StageKilledError"))
        or classify(error) == "input"
    ):
        return None
    return error
