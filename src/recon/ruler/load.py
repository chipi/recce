"""A reconstruction folder as the Studio keeps it, read and never written."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import numpy as np

from recon import capture_set, export
from recon.safe import safe_name
from recon.service import pass_cameras

# What each mesh file is (recon.stages.mesh_tsdf, mesh_textured, mesh_openmvs; the Studio's
# fullpass names them). In a pass of photographs alone `mesh.glb` is a copy of the main product.
MESHES = (
    ("mesh_dense.glb", "mesh/openmvs: a dense textured mesh from the photographs"),
    ("mesh_textured.glb", "mesh/textured: the fused depth mesh, decimated and textured"),
    (
        "mesh.glb",
        "the pass's plain mesh: mesh/tsdf, fused from depth with vertex colours, where there is"
        " depth; else a copy of the main mesh",
    ),
)


def load_mesh(path: Path) -> list:
    """The mesh's parts (one per texture page), turned z-up into the cameras' frame."""
    return export.load(path)


def read_json(path: Path) -> object:
    return json.loads(path.read_bytes())


@dataclass(frozen=True)
class Camera:
    """A pinhole camera: OpenCV axes, `rotation` camera-to-world, `position` its centre, pixel
    centres at half pixels (the frame of `cameras.json`, recon.sfm.model_cameras)."""

    run_id: str
    photo_id: str
    rotation: np.ndarray
    position: np.ndarray
    fx: float
    fy: float
    cx: float
    cy: float
    width: int
    height: int

    @property
    def key(self) -> tuple[str, str]:
        return (self.run_id, self.photo_id)

    def resized(self, width: int, height: int) -> Camera:
        sx, sy = width / self.width, height / self.height
        return Camera(
            self.run_id,
            self.photo_id,
            self.rotation,
            self.position,
            self.fx * sx,
            self.fy * sy,
            self.cx * sx,
            self.cy * sy,
            width,
            height,
        )

    def fitted(self, long_side: int) -> Camera:
        s = long_side / max(self.width, self.height)
        return self.resized(max(1, round(self.width * s)), max(1, round(self.height * s)))

    def rays(self) -> np.ndarray:
        """Each pixel's direction in camera axes, with z = 1; height x width x 3."""
        u, v = np.meshgrid(np.arange(self.width) + 0.5, np.arange(self.height) + 0.5)
        return np.stack(
            [(u - self.cx) / self.fx, (v - self.cy) / self.fy, np.ones_like(u)], axis=-1
        )


class Reconstruction:
    def __init__(self, folder: Path) -> None:
        sheet = folder / "datasheet.json"
        if not sheet.is_file():
            raise ValueError(f"{folder.name} holds no datasheet.json: it is no reconstruction")
        self.folder = folder
        self.name = folder.resolve().name
        self.sheet = read_json(sheet)
        if not isinstance(self.sheet, dict):
            raise ValueError(f"{self.name}: datasheet.json is not an object")

    @cached_property
    def _solved(self) -> dict | None:
        path = self.folder / "cameras.json"
        return pass_cameras.parse(path.read_bytes()) if path.is_file() else None

    @property
    def sparse_points(self) -> np.ndarray | None:
        """The sample of the triangulated points that `cameras.json` keeps, in the cameras'
        frame (recon.sfm.model_cameras); None where it keeps none."""
        points = (self._solved or {}).get("points")
        return np.array(points, float)[:, :3] if points else None

    @cached_property
    def cameras(self) -> list[Camera] | None:
        """The placed photographs by (run, photograph); None without `cameras.json`."""
        if self._solved is None:
            return None
        found = [
            Camera(
                c["run_id"],
                c["photo_id"],
                np.array(c["rotation"], float),
                np.array(c["position"], float),
                c["fx"],
                c["fy"],
                c["cx"],
                c["cy"],
                c["width"],
                c["height"],
            )
            for c in self._solved["cameras"]
        ]
        return sorted(found, key=lambda c: c.key)

    @property
    def versions(self) -> dict | None:
        path = self.folder / "made_with.json"
        return read_json(path).get("versions") if path.is_file() else None

    @property
    def server_job(self) -> str | None:
        path = self.folder / "made_with.json"
        return read_json(path).get("job", {}).get("server_job") if path.is_file() else None

    @property
    def meshes(self) -> list[MeshProduct]:
        """The mesh files there are, the sharpest first; a file that is byte for byte another is
        listed as that one and not measured twice."""
        listed = {p.get("file"): p for p in self.sheet.get("products") or [] if isinstance(p, dict)}
        found, seen = [], {}
        for name, what in MESHES:
            path = self.folder / "products" / name
            if not path.is_file():
                continue
            with path.open("rb") as fh:
                digest = hashlib.file_digest(fh, "sha256").hexdigest()
            said = listed.get(f"products/{name}") or {}
            described = {"is": what, "datasheet_lists_it": bool(said)}
            described |= {k: said[k] for k in ("renderer", "good_for", "triangles") if k in said}
            found.append(MeshProduct(name, path, described, seen.get(digest)))
            seen.setdefault(digest, name)
        return found

    @property
    def points_file(self) -> Path:
        return self.folder / "products" / "points.ply"

    @property
    def _made_by(self) -> dict:
        return (self.sheet.get("provenance") or {}).get("made_by") or {}

    @property
    def stages_ran(self) -> list[str] | None:
        """The stages the datasheet says ran, each once; None where it does not say."""
        said = self._made_by.get("stages")
        return sorted({s["stage"] for s in said}) if said else None

    def stage_statements(self) -> list[str]:
        """Which stages ran beside which versions were recorded: a stage that ran with no
        recorded version is one a comparison cannot see change."""
        ran, versions = self.stages_ran, self.versions or {}
        if ran is None:
            return ["the datasheet does not say which stages ran"]
        said = [
            f"{stage} ran; version {versions[stage]} recorded"
            if stage in versions
            else f"{stage} ran; its version is not recorded"
            for stage in ran
        ]
        return said + [
            f"{stage}: version {versions[stage]} recorded; the datasheet does not list it as run"
            for stage in sorted(versions)
            if stage not in ran
        ]

    def identity(self) -> dict:
        return {
            "folder": self.name,
            "reconstruction": self.sheet.get("reconstruction"),
            "made_at": self.sheet.get("made_at"),
            "from_scratch": True if self._made_by.get("from_scratch") is True else "not recorded",
            "stage_versions": self.versions
            or {"not_measured": "the folder holds no made_with.json"},
            "stages_ran": self.stages_ran
            or {"not_measured": "the datasheet does not state provenance.made_by.stages"},
            "stages": self.stage_statements(),
        }


@dataclass(frozen=True)
class MeshProduct:
    name: str
    path: Path
    described: dict
    same_file_as: str | None


class Runs:
    """A project's runs folder: each photograph's record, pose and file."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._records: dict[str, dict] = {}
        for run in sorted(folder.iterdir()) if folder.is_dir() else []:
            if not (run / "images.json").is_file():
                continue
            for record in read_json(run / "images.json")["images"]:
                self._records[(run.name, Path(record["file"]).name)] = record

    def record(self, key: tuple[str, str]) -> dict | None:
        return self._records.get(key)

    def from_phone(self, key: tuple[str, str]) -> bool:
        """The rule of recon.service.renditions.from_phone: a phone's intrinsics and pose are in
        the sensor's pixels, which stay as stored."""
        record = self.record(key) or {}
        return bool(record.get("pose") or "tracking_state" in record or record.get("depth"))

    def original(self, key: tuple[str, str]) -> Path:
        return self.folder / key[0] / "images" / key[1]

    def posed(self, wanted: set | None) -> list[Camera]:
        """The cameras the phone's own poses give, z-up with OpenCV axes."""
        conventions: dict[str, capture_set.PoseConvention] = {}
        found = []
        for (run_id, photo_id), record in sorted(self._records.items()):
            if wanted is not None and (run_id, photo_id) not in wanted:
                continue
            pose, k = record.get("pose"), record.get("intrinsics")
            if not pose or not k:
                continue
            if run_id not in conventions:
                manifest = read_json(self.folder / run_id / "manifest.json")
                conventions[run_id] = capture_set.PoseConvention(
                    **manifest.get("pose_convention", {})
                )
            position, q = pose["position"], pose["orientation"]
            turn, shift = capture_set.cam_from_world(
                tuple(float(position[a]) for a in "xyz"),
                tuple(float(q[a]) for a in "xyzw"),
                conventions[run_id],
            )
            found.append(
                Camera(
                    safe_name(run_id, what="run_id"),
                    safe_name(photo_id, what="photo_id"),
                    np.array(turn, float).T,
                    np.array(capture_set.camera_centre(turn, shift), float),
                    float(k["fx"]),
                    float(k["fy"]),
                    float(k["cx"]),
                    float(k["cy"]),
                    int(record["width"]),
                    int(record["height"]),
                )
            )
        return found


def used_photographs(sheet: dict) -> dict[tuple[str, str], dict] | None:
    said = (sheet.get("inputs") or {}).get("photos")
    return {(p.get("run_id"), p.get("photo_id")): p for p in said} if said else None


def cameras_of(rec: Reconstruction, runs: Runs | None) -> tuple[list[Camera] | None, str]:
    """The cameras to measure from, and where they are from; None, and why, without any."""
    if rec.cameras:
        return rec.cameras, "cameras.json: the pass's own cameras"
    if (rec.sheet.get("mesh") or {}).get("poses") != "prior":
        return None, (
            "no cameras.json, and the datasheet does not say the mesh was made at the phone's"
            " poses (mesh.poses is not 'prior')"
        )
    if runs is None:
        return None, "no cameras.json, and no --runs-dir to take the phone's poses from"
    used = used_photographs(rec.sheet)
    found = runs.posed(set(used) if used else None)
    if not found:
        return None, "no cameras.json, and no posed photograph in the runs folder"
    return found, "the runs' images.json: the phone's own poses and intrinsics"


def capture_order(keys: set, runs: Runs | None) -> tuple[list[tuple[str, str]], str]:
    """Photographs in the order they were taken, and what says so. With the runs, every
    photograph of the runs that hold `keys`, so that one no run placed still counts as a gap."""
    if runs is None:
        return sorted(keys), "by photograph id: no --runs-dir given"
    of = {k[0] for k in keys}
    every = keys | {k for k in runs._records if k[0] in of}

    def order(key: tuple[str, str]) -> tuple:
        record = runs.record(key) or {}
        return (key[0], record.get("timestamp_ns") or 0, record.get("index") or 0, key[1])

    return sorted(every, key=order), "the runs' images.json: time, then index, then id"
