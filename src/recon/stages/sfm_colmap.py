"""sfm/colmap: the COLMAP model the dense products start from (recon.sfm).

Inputs by name: `poses`, `intrinsics`, `preview` and `image/<id>` (the working copies), as
mesh/tsdf takes them, and `look/<id>` where a photograph has a look copy for texture and splat.
The intrinsics are for the photograph as taken; the working copy is smaller, so they are scaled by
the ratio of widths. Params: `features` (8,000), `camera_model` (else chosen per camera). Output
`sfm_tar`: the undistorted images and the model (`images/`, `images_look/`, `sparse/`,
`sparse_txt/`, `working.json` with the dense stages' sizes) as one uncompressed tar, and
`sfm_stats` (JSON).
"""

from __future__ import annotations

import json
import logging
import shutil
import tarfile
from pathlib import Path

from PIL import Image

from recon import limits, sfm

from . import CAMERA_MODELS
from .mesh_tsdf import _by_photo, _load, _pose_and_intrinsics, world_to_cam

log = logging.getLogger("recon.stages")

# What an `sfm_tar` may unpack to: it comes from another node. Two copies of each photograph
# (matching and look) and the model.
MAX_TAR_BYTES = 32 * 1024**3
MAX_TAR_MEMBERS = 4 * limits.PHOTOGRAPHS

# The dense stages' sizes for a capture with depth, whose working size is the preview's.
_DEPTH_DENSE = {"mesh_dense": {"resolution_level": 1}, "splat": {"max_resolution": 1280}}


def dense_sizes(has_depth: bool | None, long_side: int) -> dict:
    """What OpenMVS and Brush are given. Without depth nothing is capped below the photographs
    they receive; OpenMVS still densifies at half of it (level 1)."""
    if has_depth is not False:
        return _DEPTH_DENSE
    return {
        "mesh_dense": {"resolution_level": 1, "max_resolution": long_side},
        "splat": {"max_resolution": long_side},
    }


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
        found.append(
            sfm.Shot(
                f"{i:06d}.jpg", inputs[name], k, w2c[:3, :3], w2c[:3, 3], inputs.get(f"look/{pid}")
            )
        )
    return found


def run(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    features = int(params.get("features", 8000))
    working = dict(_load(inputs, "preview")).get("working") or {}
    found = shots(inputs, params.get("poses", "prior"))
    names = [n for n in sorted(inputs) if n.startswith("image/")]
    images = [inputs[n] for n in names]
    for name in sorted(n for n in inputs if n.startswith(("image/", "look/"))):
        limits.check_pixels(inputs[name], what=name)
    if len(found) >= 3 and len(found) * 2 >= len(images):
        result = sfm.build(found, workdir / "model", features=features)
        if left := len(images) - len(found):
            log.warning("%d photographs without phone poses were not used", left)
            result["without_poses"] = left
    elif len(images) >= 3:
        # Photographs without poses (an action camera, a DSLR): from the images alone.
        looks = [inputs.get("look/" + n.removeprefix("image/")) for n in names]
        # The preview document can name one too, and it did not pass the job's parameter check.
        camera_model = params.get("camera_model") or working.get("camera_model")
        if camera_model and camera_model not in CAMERA_MODELS:
            raise ValueError(f"camera_model must be one of {', '.join(CAMERA_MODELS)}")
        result = sfm.build_from_images(
            images,
            workdir / "model",
            features=features,
            camera_model=camera_model,
            looks=looks,
        )
    else:
        raise ValueError(f"sfm/colmap needs three photographs, found {len(images)}")
    undistorted = workdir / "model" / "undistorted"
    long_side = 0
    for path in (undistorted / "images").iterdir():
        with Image.open(path) as im:
            long_side = max(long_side, *im.size)
    result["dense"] = dense_sizes(working.get("depth"), long_side)
    result["features"], result["image_long_side"] = features, long_side
    (undistorted / "working.json").write_text(json.dumps(result["dense"]))
    tar = workdir / "sfm.tar"
    with tarfile.open(tar, "w") as t:
        t.add(undistorted, arcname="undistorted")
    out = workdir / "sfm.json"
    out.write_text(json.dumps(result))
    return {"sfm_tar": tar, "sfm_stats": out}


def unpack(tar: Path, into: Path) -> Path:
    """The undistorted folder from an `sfm_tar`."""
    with tarfile.open(tar) as t:
        total = 0
        for count, member in enumerate(t, 1):
            total += member.size
            if count > MAX_TAR_MEMBERS:
                raise limits.LimitError(f"the model holds over {MAX_TAR_MEMBERS} files")
            if total > MAX_TAR_BYTES:
                raise limits.LimitError(f"the model unpacks to over {MAX_TAR_BYTES} bytes")
        t.extractall(into, filter="data")
    model = into / "undistorted"
    # The dense programs decode these; their sizes are read here first.
    for folder in ("images", "images_look"):
        for path in sorted((model / folder).glob("*")):
            limits.check_pixels(path, what=f"{folder}/{path.name}")
    return model


def sizes(model: Path, product: str) -> dict:
    """A dense stage's settings from the model it was given (see `dense_sizes`)."""
    path = model / "working.json"
    return (json.loads(path.read_text()) if path.is_file() else _DEPTH_DENSE)[product]


def use_look(model: Path) -> None:
    """The look photographs in place of the matching ones, where the model has them: same names,
    sizes and undistortion, so the cameras apply unchanged."""
    if (model / "images_look").is_dir():
        shutil.rmtree(model / "images")
        (model / "images_look").rename(model / "images")


__all__ = ["dense_sizes", "run", "shots", "sizes", "unpack", "use_look"]
