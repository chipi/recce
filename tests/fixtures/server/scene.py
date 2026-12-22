"""A tiny synthetic depth scene: a floor plane seen from above by a few cameras, no dataset."""

from __future__ import annotations

import hashlib
import io
import json

import httpx
import numpy as np
from PIL import Image
from scipy.spatial.transform import Rotation

W, H = 64, 48
INTRINSICS = {"fx": 60.0, "fy": 60.0, "cx": W / 2, "cy": H / 2, "width": W, "height": H}
HEIGHT_M = 1.0

# Looking straight down: camera x = world x, camera y = -world y, camera z = -world z.
_R_DOWN = np.array([[1.0, 0, 0], [0, -1.0, 0], [0, 0, -1.0]])


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def png(value: int, dtype=np.uint16) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(np.full((H, W), value, dtype=dtype)).save(buf, format="PNG")
    return buf.getvalue()


def depth_png(depth_mm: int = int(HEIGHT_M * 1000)) -> bytes:
    return png(depth_mm)


def pose(i: int, step_m: float = 0.4) -> dict:
    x, y, z, w = Rotation.from_matrix(_R_DOWN).as_quat()
    return {
        "position": {"x": i * step_m, "y": 0.0, "z": HEIGHT_M},
        "orientation": {"x": x, "y": y, "z": z, "w": w},
        "direction": "camera_to_world",
    }


def photo_ids(n: int) -> list[str]:
    return [f"{i:06d}.jpg" for i in range(n)]


def snapshot(n: int = 4, scale_state: str = "metric-from-priors") -> dict:
    return {
        "scale_state": scale_state,
        "frame": {"name": "arkit", "up": "+z"},
        "cameras": [
            {
                "photo_id": pid,
                "run_id": "run-a",
                "registered": True,
                **pose(i),
                "intrinsics": INTRINSICS,
            }
            for i, pid in enumerate(photo_ids(n))
        ],
        "points": {"count": 0, "xyz": [], "rgb": []},
    }


def put(client: httpx.Client, data: bytes, base: str = "/server/v1") -> str:
    client.put(f"{base}/blobs/{sha(data)}", content=data).raise_for_status()
    return sha(data)


def upload_scene(client: httpx.Client, n: int = 4, conf_value: int = 2) -> dict:
    """Upload the scene's blobs and return the body of POST /jobs (Amendment 1, item 3)."""
    ids = photo_ids(n)
    depth, conf = put(client, depth_png()), put(client, png(conf_value, np.uint8))
    return {
        "kind": "full_pass",
        "recipe": "e2e-1",
        "inputs": {
            "intrinsics": {pid: INTRINSICS for pid in ids},
            "poses": {pid: pose(i) for i, pid in enumerate(ids)},
            "preview": put(client, json.dumps(snapshot(n)).encode()),
            "depth": [{"photo_id": pid, "sha256": depth} for pid in ids],
            "confidence": [{"photo_id": pid, "sha256": conf} for pid in ids],
        },
    }
