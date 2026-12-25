"""How far a phone photograph is turned to stand up. The phone stores sensor-landscape pixels with
no EXIF orientation, so only its pose says it. The Studio computes the same for live cameras
(`uprightTurn` in apps/studio/src/lib/model.ts); tests/fixtures/upright_turn.json holds both to
one answer."""

from __future__ import annotations

import json

from recon.project import Project
from recon.service.preview_api import wire_pose
from recon.service.renditions import from_phone


def upright_turn(orientation: dict | None, upright: bool = False) -> int:
    """Clockwise degrees (0, 90, 180, 270) for a camera-to-world wire orientation in the engine's
    z-up world; 0 without one, and for pixels that are upright already."""
    if not orientation or upright:
        return 0
    x, y, z, w = (orientation[k] for k in "xyzw")
    x_up = 2 * (x * z - w * y)  # world z of the camera's x axis (image right)
    y_up = 2 * (y * z + w * x)  # world z of its y axis (image down)
    if abs(y_up) >= abs(x_up):
        return 0 if y_up < 0 else 180
    return 270 if x_up > 0 else 90


def of_rows(project: Project, rows: list[dict]) -> list[int]:
    """The turn of each Library row, in one reading of the catalog for the page."""
    keys = [(r["run_id"], r["photo_id"]) for r in rows]
    if not keys:
        return []
    marks = ",".join("(?,?)" for _ in keys)
    with project.db() as conn:
        found = conn.execute(
            "select p.run, p.id, p.record, p.depth_file, r.pose_convention from photos p"  # noqa: S608
            f" join runs r on r.id = p.run where (p.run, p.id) in (values {marks})",
            [part for key in keys for part in key],
        ).fetchall()
    turns = {(f["run"], f["id"]): _turn(f) for f in found}
    return [turns.get(key, 0) for key in keys]


def _turn(found) -> int:
    try:
        record = json.loads(found["record"])
        photo = {"record": record, "depth_file": found["depth_file"]}
        if not from_phone(photo) or not (pose := record.get("pose")):
            return 0
        convention = json.loads(found["pose_convention"] or "null")
        return upright_turn(wire_pose(pose, convention)["orientation"])
    except (KeyError, TypeError, ValueError):  # a pose that cannot be read turns nothing
        return 0
