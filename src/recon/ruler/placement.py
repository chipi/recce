"""Part 1: what the datasheet states about placing the photographs; nothing is computed again,
except the share placed where it states only the two counts."""

from __future__ import annotations

from recon.ruler import not_measured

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
    out = {name: stated(sheet, *at) for name, at in FIELDS.items()}
    given, placed = out["photographs_given"], out["photographs_placed"]
    if "not_measured" in out["share_placed"] and "value" in given and "value" in placed:
        out["share_placed"] = {
            "value": placed["value"] / given["value"] if given["value"] else 0.0,
            "field": "registration.registered / registration.photos: the datasheet states no share",
        }
    out["sparse_points_per_photograph"] = not_measured(
        "cameras.json holds a sample of the sparse points without which photographs saw each"
    )
    return out
