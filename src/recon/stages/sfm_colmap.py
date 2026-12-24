"""sfm/colmap: the COLMAP model the dense products start from (recon.sfm).

Inputs by name: `poses`, `intrinsics`, `preview` and `image/<id>` (the working copies), as
mesh/tsdf takes them. The intrinsics are for the photograph as taken; the working copy is smaller,
so they are scaled by the ratio of widths. Output `sfm_tar`: the undistorted images and the model
(`images/`, `sparse/`, `sparse_txt/`) as one uncompressed tar, and `sfm_stats` (JSON).
"""

from __future__ import annotations

import json
import tarfile
from pathlib import Path

from PIL import Image

from recon import sfm

from .mesh_tsdf import _by_photo, _load, _pose_and_intrinsics, world_to_cam


def shots(inputs: dict[str, Path], mode: str) -> list[sfm.Shot]:
    snapshot = _load(inputs, "preview")
    poses, intrinsics = (_by_photo(_load(inputs, n)) for n in ("poses", "intrinsics"))
    found = []
    for i, name in enumerate(sorted(n for n in inputs if n.startswith("image/"))):
        pid = name.removeprefix("image/")
        pi = _pose_and_intrinsics(pid, mode, snapshot, poses, intrinsics)
        if pi is None:
            continue
        pose, intr = pi
        with Image.open(inputs[name]) as im:
            s = im.width / intr["width"]
        w2c = world_to_cam(pose)
        k = (intr["fx"] * s, intr["fy"] * s, intr["cx"] * s, intr["cy"] * s)
        found.append(sfm.Shot(f"{i:06d}.jpg", inputs[name], k, w2c[:3, :3], w2c[:3, 3]))
    return found


def run(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    found = shots(inputs, params.get("poses", "prior"))
    if len(found) < 3:
        raise ValueError(f"sfm/colmap needs three photographs with poses, found {len(found)}")
    result = sfm.build(found, workdir / "model", features=int(params.get("features", 8000)))
    tar = workdir / "sfm.tar"
    with tarfile.open(tar, "w") as t:
        t.add(workdir / "model" / "undistorted", arcname="undistorted")
    out = workdir / "sfm.json"
    out.write_text(json.dumps(result))
    return {"sfm_tar": tar, "sfm_stats": out}


def unpack(tar: Path, into: Path) -> Path:
    """The undistorted folder from an `sfm_tar`."""
    with tarfile.open(tar) as t:
        t.extractall(into, filter="data")
    return into / "undistorted"


__all__ = ["run", "shots", "unpack"]
