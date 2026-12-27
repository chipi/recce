"""Part 1: what the datasheet states about placing the photographs; nothing is computed again,
except the share placed where it states only the two counts. At a phone's poses nothing was
placed by the pictures: what is said is how many were posed, and how many the live preview's
pictures confirmed."""

from __future__ import annotations

from recon.ruler import not_measured
from recon.ruler.load import Camera, Reconstruction, read_json

BY_THE_PHONE = "the pictures did not place them: the phone did"

FIELDS = {
    "photographs_given": ("registration", "photos"),
    "photographs_placed": ("registration", "registered"),
    "share_placed": ("registration", "share"),
    "pieces": ("registration", "pieces"),
    "guarded": ("registration", "guarded"),
    "reprojection_px": ("sfm", "reprojection_px"),
    "sparse_points": ("sfm", "points"),
    "mean_track_length": ("sfm", "mean_track_length"),
}


def stated(sheet: dict, block: str, field: str) -> dict:
    value = (sheet.get(block) or {}).get(field)
    if value is None:
        return not_measured(f"the datasheet does not state {block}.{field}")
    return {"value": value, "field": f"datasheet.{block}.{field}"}


def placement(sheet: dict) -> dict:
    by_pictures = not_measured("the cameras are not the phone's poses: see share_placed")
    out = {name: stated(sheet, *at) for name, at in FIELDS.items()}
    given, placed = out["photographs_given"], out["photographs_placed"]
    if "not_measured" in out["share_placed"] and "value" in given and "value" in placed:
        out["share_placed"] = {
            "value": placed["value"] / given["value"] if given["value"] else 0.0,
            "field": "registration.registered / registration.photos: the datasheet states no share",
        }
    out["posed_share"] = out["confirmed_by_pictures"] = by_pictures
    out["sparse_points_per_photograph"] = not_measured(
        "cameras.json holds a sample of the sparse points without which photographs saw each"
    )
    return out


def _confirmed(rec: Reconstruction, cameras: list[Camera]) -> dict:
    """How many of the measured photographs the pictures confirmed, as the datasheet or the live
    preview beside the pass says (the preview is a solve of its own)."""
    registration = rec.sheet.get("registration") or {}
    if "confirmed" in registration:
        return {"value": registration["confirmed"], "field": "datasheet.registration.confirmed"}
    keys = {c.key for c in cameras}
    found = []
    for folder in sorted(rec.folder.resolve().parent.iterdir()):
        path = folder / "preview.json"
        if not path.is_file():
            continue
        said = read_json(path).get("cameras") or []
        mine = [c for c in said if (c.get("run_id"), c.get("photo_id")) in keys]
        if mine:
            found.append((len(mine), folder.name, sum(c.get("confirmed") is True for c in mine)))
    if not found:
        return not_measured("neither the datasheet nor a live preview beside it says")
    seen, name, confirmed = max(found)
    return {"value": confirmed, "of": seen, "field": f"{name}/preview.json: cameras[].confirmed"}


def at_phone_poses(out: dict, rec: Reconstruction, cameras: list[Camera]) -> dict:
    """`placement` for a pass measured from the phone's poses."""
    given = out["photographs_given"].get("value")
    out["share_placed"] = not_measured(BY_THE_PHONE)
    out["posed_share"] = (
        {"value": len(cameras) / given, "field": "posed cameras / registration.photos"}
        if given
        else not_measured("the datasheet does not state registration.photos")
    )
    out["confirmed_by_pictures"] = _confirmed(rec, cameras)
    return out
