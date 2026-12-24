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
    name: str
    version: str
    backends: tuple[str, ...]
    fn: StageFn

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


def _datasheet_full(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    from .datasheet import run

    return run(inputs, params, workdir)


STAGES: dict[str, Stage] = {
    s.name: s
    for s in (
        Stage("mesh/tsdf", "3", ("cpu", "cuda", "mps", "rocm"), _mesh_tsdf),
        Stage("mesh/textured", "1", ("cpu", "cuda", "mps", "rocm"), _mesh_textured),
        Stage("datasheet/full", "2", ("cpu", "cuda", "mps", "rocm"), _datasheet_full),
    )
}

__all__ = ["STAGES", "Stage", "StageFn"]
