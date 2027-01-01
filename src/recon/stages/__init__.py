"""Stage implementations that run on render agents (RC-04 §3.3, §7).

The server reads the registry for placement and cache keys; the agent reads it to run a task.
Heavy libraries are imported inside each stage, so importing the registry stays cheap.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from recon.safe import safe_name

from . import memory

# inputs by name, params, work directory -> outputs by name
StageFn = Callable[[dict[str, Path], dict, Path], dict[str, Path]]

CAMERA_MODELS = (
    "SIMPLE_PINHOLE", "PINHOLE", "SIMPLE_RADIAL", "RADIAL", "OPENCV", "OPENCV_FISHEYE",
    "FULL_OPENCV", "FOV", "SIMPLE_RADIAL_FISHEYE", "RADIAL_FISHEYE", "THIN_PRISM_FISHEYE",
    "RAD_TAN_THIN_PRISM_FISHEYE",
)  # fmt: skip
# How the camera model looks for features: `thorough` pools descriptors over sizes.
SIFT_SETTINGS = ("standard", "thorough")
# The fusion's defaults, here and not in recon.surface: a server checks a job's parameters against
# them and has no Open3D.
VOXEL_M = 0.02
TRUNC_M = 0.08
# A truncation distance many voxels wide allocates blocks without bound.
MAX_TRUNC_VOXELS = 50
# What a node says of a task it was killed in, and the server keeps as that attempt's ending.
RESTARTED = "restarted while running; if this repeats the node is short of memory for this stage"


class ParamError(ValueError):
    """A parameter a stage does not have, or a value outside what it takes."""


@dataclass(frozen=True)
class Param:
    """One parameter of a stage: its type and range (RFC-0022: a job's parameters are input from
    outside). `by_server` ones are written by the coordinator and never taken from a job."""

    kind: type
    low: float | None = None
    high: float | None = None
    choices: tuple[str, ...] = ()
    by_server: bool = False

    def check(self, name: str, value: object) -> None:
        if self.kind in (int, float):
            number = isinstance(value, int | float) and not isinstance(value, bool)
            # A whole number of any length is finite; asking a float's question of it overflows.
            if number and isinstance(value, float):
                number = math.isfinite(value)
            if number and self.kind is int:
                number = value == int(value)
            if not number or not self.low <= value <= self.high:
                what = "a whole number" if self.kind is int else "a number"
                raise ParamError(f"params.{name} must be {what} from {self.low} to {self.high}")
        elif self.choices:
            if value not in self.choices:
                raise ParamError(f"params.{name} must be one of {', '.join(self.choices)}")
        elif self.kind is str:
            safe_name(value, what=f"params.{name}")
        elif value is not None and not isinstance(value, self.kind):
            raise ParamError(f"params.{name} must be an object")


@dataclass(frozen=True)
class Stage:
    """A versioned step and what it needs (RFC-0020): backends any of which serves, architectures
    (empty: any), external tools, and memory: a base plus a share per photograph, or `memory`
    (recon.stages.memory) where it grows with the working size. The coefficients come from the desk
    (89) and living room (529) of 2026-12-24 and are rough."""

    name: str
    version: str
    backends: tuple[str, ...]
    fn: StageFn
    archs: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()
    memory_base_gb: float = 0.5
    memory_per_photo_gb: float = 0.0
    memory: Callable[[int, int, Mapping], float] | None = None
    least: Callable[[int, int, Mapping], float] | None = None
    # The names it completes with: all of `outputs`, any of `optional`, nothing else.
    outputs: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()
    params: Mapping[str, Param] = field(default_factory=dict)
    # Past this the stage is taken to be stuck and is stopped (recon.stages.child).
    time_limit_s: float = 6 * 3600
    # It takes `tighter_plan`: the server may give it back to the node that killed it (ADR-0020).
    plans_tighter: bool = False
    # The folder, in the task's, of steps a retry need not run again; "": none (ADR-0023).
    keeps: str = ""
    # The node may keep its matching database for a later solve (ADR-0025).
    keeps_matching: bool = False

    def check_params(self, params: Mapping[str, object]) -> None:
        for name, value in params.items():
            if name not in self.params:
                raise ParamError(f"params.{name}: {self.name} has no such parameter")
            self.params[name].check(name, value)
        _check_together(params)

    def output_problems(self, names: set[str]) -> str | None:
        """What is wrong with completing with these names; None when nothing is."""
        said = []
        if missing := sorted(set(self.outputs) - names):
            said.append(f"missing outputs {missing}")
        if unknown := sorted(names - set(self.outputs) - set(self.optional)):
            said.append(f"{self.name} makes no output {unknown}")
        return "; ".join(said) or None

    def memory_gb(self, photos: int, long_side: int = 0, params: Mapping | None = None) -> float:
        """`long_side` 0: the working size is not known."""
        if self.memory is not None:
            return round(self.memory(max(photos, 0), long_side, params or {}), 2)
        return round(self.memory_base_gb + self.memory_per_photo_gb * max(photos, 0), 2)

    def least_gb(self, photos: int, long_side: int = 0, params: Mapping | None = None) -> float:
        """What a node must be allowed to make it at all: a stage that reduces its own size to fit
        needs less than `memory_gb`, which is for the asked size."""
        if self.least is None:
            return self.memory_gb(photos, long_side, params)
        return round(self.least(max(photos, 0), long_side, params or {}), 2)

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


def _check_together(params: Mapping[str, object]) -> None:
    if "voxel_length" not in params and "sdf_trunc" not in params:
        return
    voxel = params.get("voxel_length", VOXEL_M)
    if params.get("sdf_trunc", TRUNC_M) > MAX_TRUNC_VOXELS * voxel:
        raise ParamError(
            f"params.sdf_trunc may be at most {MAX_TRUNC_VOXELS} times params.voxel_length"
        )


def check_job_params(params: Mapping[str, object]) -> None:
    """A job's parameters: each one some stage takes from a job, within its range."""
    for name, value in params.items():
        declared = [
            s.params[name]
            for s in STAGES.values()
            if name in s.params and not s.params[name].by_server
        ]
        if not declared:
            raise ParamError(f"params.{name}: no stage takes this parameter from a job")
        for param in declared:
            param.check(name, value)
    _check_together(params)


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


_POSES = Param(str, choices=("preview", "prior"))
_MIN_CONFIDENCE = Param(int, 0, 2)
_MAX_RESOLUTION = Param(int, 64, 16_384)
_SERVER_OBJECT = Param(dict, by_server=True)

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
            outputs=("mesh_ply", "mesh_glb"),
            params={
                "poses": _POSES,
                "min_confidence": _MIN_CONFIDENCE,
                "voxel_length": Param(float, 0.004, 1.0),
                "sdf_trunc": Param(float, 0.004, 1.0),
                "depth_trunc": Param(float, 0.1, 50.0),
                "min_weight": Param(float, 0.0, 1000.0),
            },
        ),
        Stage(
            "mesh/textured",
            "2",
            ("cpu", "cuda", "mps", "rocm"),
            _mesh_textured,
            tools=("open3d",),
            memory=memory.mesh_textured,
            outputs=("texture_stats",),
            # No textured mesh without a working photograph that has a pose.
            optional=("mesh_textured_glb",),
            params={
                "poses": _POSES,
                "min_confidence": _MIN_CONFIDENCE,
                "target_faces": Param(int, 0, 5_000_000),
                "image_scale": Param(float, 0.05, 1.0),
            },
        ),
        Stage(
            "sfm/colmap",
            "29",
            ("cpu", "cuda", "mps"),
            _sfm_colmap,
            tools=("pycolmap",),
            keeps_matching=True,
            memory=memory.sfm_colmap,
            # `match_minutes` alone may be 12 hours.
            time_limit_s=24 * 3600,
            outputs=("sfm_tar", "sfm_stats", "sfm_cameras"),
            # Not under a new version, which would solve every stored set again (ADR-0037).
            optional=("rough_ply",),
            params={
                "poses": _POSES,
                "features": Param(int, 100, 50_000),
                "camera_model": Param(str, choices=CAMERA_MODELS),
                "match_minutes": Param(int, 1, 720),
                "sift": Param(str, choices=SIFT_SETTINGS),
                # A camera in a housing under water, behind which port.
                "port": Param(str, choices=("flat", "dome", "unknown")),
                # `wide` is what stored jobs and older Studios say for `fisheye`.
                "lens": Param(str, choices=("auto", "normal", "fisheye", "wide")),
                "guided": Param(str, choices=("required", "off"), by_server=True),
            },
        ),
        Stage(
            "mesh/openmvs",
            "8",
            ("cpu", "cuda"),
            _mesh_openmvs,
            tools=("openmvs",),
            memory=memory.mesh_openmvs,
            least=memory.mesh_openmvs_least,
            time_limit_s=12 * 3600,
            outputs=("mesh_dense_glb",),
            optional=("points_ply", "mesh_dense_stats"),
            params={
                "resolution_level": Param(int, 0, 6),
                "max_resolution": _MAX_RESOLUTION,
                "crop_to_subject": Param(str, choices=("off", "on")),
                "tighter_plan": Param(bool, by_server=True),
            },
            plans_tighter=True,
            keeps="undistorted/mvs",
        ),
        Stage(
            "splat/brush",
            "3",
            ("mps", "cuda"),
            _splat_brush,
            tools=("brush",),
            memory=memory.splat_brush,
            time_limit_s=12 * 3600,
            outputs=("splat_ply",),
            optional=("splat_stats",),
            params={
                "splat_resolution": Param(int, 640, 4096),
                "splat_steps": Param(int, 1000, 100_000),
            },
        ),
        Stage(
            "datasheet/full",
            "31",
            ("cpu", "cuda", "mps", "rocm"),
            _datasheet_full,
            # Flat in what it reads (recon.stages.mesh_size). A 3 GB node was OOM-killed in it on
            # 2026-12-25, when it loaded the dense mesh whole (13 GB with four 8192 px textures).
            # Measured the same day, meshes of 0.1 to 2 million triangles and up to eight such
            # textures: a peak footprint under 0.1 GB. The rest is the agent around it.
            memory_base_gb=0.5,
            outputs=("datasheet",),
            params={
                "job_id": Param(str, by_server=True),
                "counts": _SERVER_OBJECT,
                "fusion": _SERVER_OBJECT,
                "workflow": _SERVER_OBJECT,
                "dense_params": _SERVER_OBJECT,
                "made_by": _SERVER_OBJECT,
            },
        ),
    )
}

__all__ = [
    "CAMERA_MODELS",
    "RESTARTED",
    "SIFT_SETTINGS",
    "STAGES",
    "Param",
    "ParamError",
    "Stage",
    "StageFn",
    "check_job_params",
]
