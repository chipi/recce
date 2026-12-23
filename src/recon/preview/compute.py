"""How much of the machine the preview uses: CPU threads for extraction and matching, and the GPU.

Set once at startup (`recon studio --threads N --gpu auto|on|off`, or `RECCE_THREADS` and
`RECCE_GPU`). The default is every core but one, so the Studio's web server and the machine stay
responsive. The GPU is used only where pycolmap was built with CUDA (`pycolmap.has_cuda`); on a
MacBook or the X3 today it is not, and `auto` falls back to the CPU.
"""

import os
from dataclasses import dataclass

import pycolmap


@dataclass(frozen=True)
class Compute:
    threads: int
    gpu: bool

    @property
    def device(self) -> pycolmap.Device:
        return pycolmap.Device.cuda if self.gpu else pycolmap.Device.cpu


def default_threads() -> int:
    return max(1, (os.cpu_count() or 2) - 1)


def resolve(threads: int | None = None, gpu: str | None = None) -> Compute:
    """`threads` <= 0 or None means the default; `gpu` is auto, on or off."""
    threads = threads if threads and threads > 0 else None
    if threads is None and os.environ.get("RECCE_THREADS", "").strip():
        threads = int(os.environ["RECCE_THREADS"])
    mode = (gpu or os.environ.get("RECCE_GPU") or "auto").lower()
    if mode not in {"auto", "on", "off"}:
        raise ValueError(f"gpu must be auto, on or off, not {mode!r}")
    if mode == "on" and not pycolmap.has_cuda:
        raise ValueError("gpu on: this pycolmap has no CUDA; use auto or off")
    return Compute(threads=threads or default_threads(), gpu=mode != "off" and pycolmap.has_cuda)


_current = resolve()


def current() -> Compute:
    return _current


def configure(threads: int | None = None, gpu: str | None = None) -> Compute:
    global _current
    _current = resolve(threads, gpu)
    return _current
