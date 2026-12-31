"""splat/brush: a Gaussian splat trained by Brush (Apache-2.0) from the COLMAP model.

Brush runs as an external process on the node's GPU (Metal on a Mac, Vulkan or CUDA elsewhere).
Inputs: `sfm_tar`; Brush trains on its look photographs when it has them. Params:
`splat_resolution` (default 1,920 px, never above the photographs' long side) and `splat_steps`
(default 15,000). Outputs `splat_ply` and `splat_stats`, which names the Brush that ran. The desk
trained in about 11 minutes at 15,000 steps on a laptop with Apple silicon (overnight plan, phase
3). A splat is sharp
near where the camera stood and hazy elsewhere.
"""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from recon.agent.capabilities import made_by, tool_path

from . import external, memory
from .sfm_colmap import unpack, use_look


def run(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    exe = tool_path("brush")
    if exe is None:
        raise external.ToolMissingError("Brush is not installed on this node")
    model = unpack(inputs["sfm_tar"], workdir)
    use_look(model)
    long_side = 0
    for path in model.glob("images/*"):
        with Image.open(path) as im:
            long_side = max(long_side, *im.size)
    asked = int(params.get("splat_resolution", memory.SPLAT_RESOLUTION))
    size = min(asked, long_side or asked)
    steps = int(params.get("splat_steps", memory.SPLAT_STEPS))
    out = workdir / "export"
    cmd = [
        str(exe),
        str(model),
        "--total-steps", str(steps),
        "--max-resolution", str(size),
        "--export-every", str(steps),
        "--export-path", str(out),
        "--export-name", "splat.ply",
    ]  # fmt: skip
    # In the task folder: a launchd service starts in /, where Brush cannot write.
    done = external.run(cmd, workdir)
    if done.returncode != 0 or not (out / "splat.ply").is_file():
        tail = (done.stderr or done.stdout or "")[-1500:]
        raise RuntimeError(f"Brush failed ({done.returncode}): {tail}")
    stats = workdir / "splat.json"
    stats.write_text(json.dumps({"tool": made_by("brush", Path(exe))[0]}))
    return {"splat_ply": out / "splat.ply", "splat_stats": stats}
