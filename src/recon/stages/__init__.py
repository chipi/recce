"""Stage implementations that run on render agents (RC-04 §3.3, §7).

The server reads the registry for placement and cache keys; the agent reads it to run a task.
Heavy libraries are imported inside each stage, so importing the registry stays cheap.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

# inputs by name, params, work directory -> outputs by name
StageFn = Callable[[dict[str, Path], dict, Path], dict[str, Path]]


@dataclass(frozen=True)
class Stage:
    """A versioned step and what it needs (RFC-0020): backends any of which serves, architectures
    (empty: any), external tools, and memory as a base plus a share per photograph. The memory
    coefficients come from the desk (89) and living room (529) of 2026-12-24 and are rough."""

    name: str
    version: str
    backends: tuple[str, ...]
    fn: StageFn
    archs: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()
    memory_base_gb: float = 0.5
    memory_per_photo_gb: float = 0.0

    def memory_gb(self, photos: int) -> float:
        return round(self.memory_base_gb + self.memory_per_photo_gb * max(photos, 0), 2)

    def runs_on(self, backends: tuple[str, ...], arch: str, tools: tuple[str, ...]) -> bool:
        return (
            bool(set(self.backends) & set(backends))
            and (not self.archs or arch in self.archs)
            and set(self.tools) <= set(tools)
        )

    def cache_key(self, input_hashes: dict[str, str], params: dict) -> str:
        """RC-03 §1: the hash of input hashes, parameters and implementation version."""
        doc = {
            "stage": self.name,
            "version": self.version,
            "inputs": dict(sorted(input_hashes.items())),
            "params": params,
        }
        return hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest()


def _mesh_tsdf(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    from .mesh_tsdf import run

    return run(inputs, params, workdir)


def _mesh_textured(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    from .mesh_textured import run

    return run(inputs, params, workdir)


def _sfm_colmap(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    from .sfm_colmap import run

    return run(inputs, params, workdir)


def _mesh_openmvs(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    from .mesh_openmvs import run

    return run(inputs, params, workdir)


def _splat_brush(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    from .splat_brush import run

    return run(inputs, params, workdir)


def _datasheet_full(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    from .datasheet import run

    return run(inputs, params, workdir)


STAGES: dict[str, Stage] = {
    s.name: s
    for s in (
        # The living room's fusion and texture peaked at 5.5 GB together (scripts/texture_run.py).
        Stage(
            "mesh/tsdf",
            "4",
            ("cpu", "cuda", "mps", "rocm"),
            _mesh_tsdf,
            tools=("open3d",),
            memory_base_gb=1.0,
            memory_per_photo_gb=0.004,
        ),
        Stage(
            "mesh/textured",
            "2",
            ("cpu", "cuda", "mps", "rocm"),
            _mesh_textured,
            tools=("open3d",),
            memory_base_gb=1.0,
            memory_per_photo_gb=0.01,
        ),
        Stage(
            "sfm/colmap",
            "3",
            ("cpu", "cuda", "mps"),
            _sfm_colmap,
            tools=("pycolmap",),
            memory_base_gb=2.0,
            memory_per_photo_gb=0.01,
        ),
        Stage(
            "mesh/openmvs",
            "2",
            ("cpu", "cuda"),
            _mesh_openmvs,
            tools=("openmvs",),
            memory_base_gb=4.0,
            memory_per_photo_gb=0.02,
        ),
        Stage(
            "splat/brush",
            "2",
            ("mps", "cuda"),
            _splat_brush,
            tools=("brush",),
            memory_base_gb=4.0,
            memory_per_photo_gb=0.02,
        ),
        Stage("datasheet/full", "6", ("cpu", "cuda", "mps", "rocm"), _datasheet_full),
    )
}

__all__ = ["STAGES", "Stage", "StageFn"]
