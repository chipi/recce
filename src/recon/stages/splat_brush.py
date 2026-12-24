"""splat/brush: a Gaussian splat trained by Brush (Apache-2.0) from the COLMAP model.

Brush runs as an external process on the node's GPU (Metal on a Mac, Vulkan or CUDA elsewhere).
Inputs: `sfm_tar`. Params: `steps` (default 15,000), `max_resolution` (1,280 px). Output
`splat_ply`. The desk trained in about 11 minutes at 15,000 steps on a MacBook (overnight plan,
phase 3). A splat is sharp near where the camera stood and hazy elsewhere.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from recon.agent.capabilities import tool_path

from .sfm_colmap import unpack


def run(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    exe = tool_path("brush")
    if exe is None:
        raise RuntimeError("Brush is not installed on this node")
    model = unpack(inputs["sfm_tar"], workdir)
    steps = int(params.get("steps", 15_000))
    out = workdir / "export"
    cmd = [
        str(exe),
        str(model),
        "--total-steps", str(steps),
        "--max-resolution", str(int(params.get("max_resolution", 1280))),
        "--export-every", str(steps),
        "--export-path", str(out),
        "--export-name", "splat.ply",
    ]  # fmt: skip
    # In the task folder: a launchd service starts in /, where Brush cannot write.
    done = subprocess.run(cmd, capture_output=True, text=True, cwd=workdir)  # noqa: S603
    if done.returncode != 0 or not (out / "splat.ply").is_file():
        tail = (done.stderr or done.stdout or "")[-1500:]
        raise RuntimeError(f"Brush failed ({done.returncode}): {tail}")
    return {"splat_ply": out / "splat.ply"}
