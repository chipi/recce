"""The preview's quality state (`quality.json`) and datasheet (`datasheet.json`), RC-03 §5.1-5.2.

Version 0 of the quality state: registration, per-photo verdicts, reprojection error, the frame
and the counts the tracks confirm and flag (ADR-0002). Per-region coverage (`regions`) is empty
until the coverage rule is settled (RC-03 §5.2, open); the datasheet therefore carries no
`coverage` and no `accuracy`.
"""

import hashlib
from datetime import UTC, datetime

import numpy as np

from recon import model as mv

QUALITY_VERSION = 1
DATASHEET_VERSION = 1
PRIOR_REASON = "poses from the capture device's own estimate; no scale reference in the scene"


def frame_id(inp: mv.Inputs) -> str:
    key = f"{inp.frame_name}|{inp.scale_state}|{inp.has_priors}"
    return "frm-" + hashlib.sha256(key.encode()).hexdigest()[:8]


def _placement(inp: mv.Inputs) -> dict:
    """How many photographs the device placed and what the tracks made of them (ADR-0002).

    `confirmed` and `flagged` are device-posed photographs the tracks confirm or hold back;
    `unjudgeable` have no verdict: no verified pair, or left unchecked. `reprojection_px` is the
    median and 95th percentile, over the confirmed photographs, of each one's median reprojection
    error; None when none is confirmed. `tracking_limited` photographs carry a pose the device did
    not trust: those the images placed are `placed_by_images`, not `confirmed`, since no
    reprojection verdict was made at a device pose for them.
    """
    dev = inp.device or {}
    by_images = dev.get("tracking_limited_placed", 0)
    return {
        "placed_by_device": sum(p.prior_usable for p in inp.photos),
        "confirmed": len(inp.registered_uids()) - by_images,
        "placed_by_images": by_images,
        "flagged": dev.get("flagged", 0),
        "unjudgeable": dev.get("unjudgeable", 0),
        "tracking_limited": dev.get("tracking_limited", 0),
        "reprojection_px": dev.get("reprojection_px"),
    }


def _reprojection(table: mv.PointTable) -> dict:
    if len(table.error_px) == 0:
        return {
            "mean_px": None,
            "p95_px": None,
            "p99_px": None,
            "max_px": None,
            "mean_track_length": None,
        }
    e = table.error_px
    return {
        "mean_px": float(e.mean()),
        "p95_px": float(np.percentile(e, 95)),
        "p99_px": float(np.percentile(e, 99)),
        "max_px": float(e.max()),
        "mean_track_length": float(table.n_obs.mean()),
    }


def _verdicts(inp: mv.Inputs) -> list[dict]:
    joined = set(inp.registered_uids())
    out = []
    for p in inp.photos:
        if p.uid in joined:
            out.append(
                {
                    "photo_id": p.photo_id,
                    "run_id": p.run_id,
                    "sha256": p.sha256,
                    "verdict": "registered",
                    "reason": None,
                }
            )
        else:
            reason = inp.held.get(p.uid, {}).get("reason", "pending")
            out.append(
                {
                    "photo_id": p.photo_id,
                    "run_id": p.run_id,
                    "sha256": p.sha256,
                    "verdict": "not_joined",
                    "reason": reason,
                }
            )
    return out


def latency_summary(records: list[dict]) -> dict:
    """The two latencies of RC-04 §4.4, in seconds, with the size of the photographs they cost."""

    def stats(key: str) -> dict | None:
        vals = sorted(r[key] for r in records if r.get(key) is not None)
        if not vals:
            return None
        return {
            "n": len(vals),
            "median_s": float(np.median(vals)),
            "p95_s": float(np.percentile(vals, 95)),
            "max_s": vals[-1],
        }

    pixels = sorted({r["source_pixels"] for r in records})
    return {
        "received_to_placed": stats("received_to_placed_s"),
        "received_to_registered": stats("received_to_registered_s"),
        "received_to_gaps_updated": stats("received_to_gaps_s"),
        "source_pixels": pixels,
        "working_long_side": records[0]["working_long_side"] if records else None,
        "note": "Measured on photographs of the source size above, reduced to the working size; "
        "frames smaller than 12 MP understate the decode and reduce cost.",
    }


def _frame_source(inp: mv.Inputs) -> str:
    if inp.has_priors:
        return "the capture device's frame"
    return "similarity fit to prior camera positions" if inp.aligned else "none"


def build_quality(inp: mv.Inputs) -> dict:
    registered = len(inp.registered_uids())
    total = len(inp.photos)
    scale_reason = PRIOR_REASON if inp.aligned else "no pose priors, no markers: size unknown"
    return {
        "quality": QUALITY_VERSION,
        "scale": {"state": inp.scale_state, "reason": scale_reason},
        "registration": {
            "images": total,
            "registered": registered,
            "rate": registered / total if total else 0.0,
            "components": len(inp.comps),
            "component_sizes": inp.component_sizes(),
            **_placement(inp),
        },
        "images": _verdicts(inp),
        "reprojection": _reprojection(
            inp.table if inp.table is not None else mv.point_table(inp.comps)
        ),
        "frame": {
            "id": frame_id(inp),
            "aligned": _frame_source(inp),
            "up": "+z" if inp.aligned else None,
        },
        "regions": [],
        "runs": inp.runs,
        "conversions": inp.conversions,
        "latency": latency_summary(inp.latencies),
    }


def _scale_block(inp: mv.Inputs) -> dict:
    if not inp.aligned:
        return {
            "state": "arbitrary",
            "method": None,
            "references": [],
            "uncertainty_rel": None,
            "statement": "Size unknown.",
        }
    sources = sorted({p.pose_source for p in inp.photos if p.prior_usable and p.pose_source})
    statement = (
        f"Metres, from the capture device's own pose estimates ({'/'.join(sources) or 'device'});"
        " not checked against a reference."
    )
    if not _placement(inp)["reprojection_px"]:
        statement += " The photographs have not confirmed the positions."
    return {
        "state": "metric-from-priors",
        "method": "pose_priors",
        "references": [],
        "uncertainty_rel": None,
        "statement": statement,
    }


def _picture_size(inp: mv.Inputs) -> str:
    """The size reprojection errors were measured at: photographs are reduced, never enlarged."""
    if not inp.latencies or not inp.photos:
        return ""
    largest = max(max(p.width, p.height) for p in inp.photos)
    side = min(inp.latencies[0]["working_long_side"], largest)
    return f" in pictures {side} px on the long side"


def build_datasheet(inp: mv.Inputs, reconstruction_id: str) -> dict:
    registered = len(inp.registered_uids())
    reasons: dict[str, int] = {}
    for v in _verdicts(inp):
        if v["verdict"] != "registered":
            reasons[v["reason"]] = reasons.get(v["reason"], 0) + 1
    placement = _placement(inp)
    if inp.coverage is not None:
        limits = [
            "A preview surface from the capture device's poses and depth; the full pass makes "
            "the finished mesh.",
        ]
    else:
        limits = [
            "A sparse preview: it has points and cameras, no surface; coverage is not measured.",
        ]
    if inp.has_priors:
        px = placement["reprojection_px"]
        err = (
            f", median reprojection error {px['median']:.1f} px (95th percentile {px['p95']:.1f})"
            f"{_picture_size(inp)}"
            if px
            else ""
        )
        limits.append(
            f"The images confirmed {placement['confirmed']} of {len(inp.photos)} photographs"
            f"{err}; {placement['flagged']} are flagged and {placement['unjudgeable']} could not "
            "be judged. Every photograph stands at the device's pose."
        )
    limits.append("No accuracy check: no reference or check points were given.")
    joined = set(inp.registered_uids())
    for p in inp.photos:
        entry = inp.held.get(p.uid)
        if entry is not None and p.uid not in joined and not p.prior_usable:
            limits.append(f"{p.photo_id} did not join the model ({entry['reason']}).")
    return {
        "datasheet": DATASHEET_VERSION,
        "reconstruction": reconstruction_id,
        "kind": "preview",
        "made_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "scale": _scale_block(inp),
        "frame": {
            "name": inp.frame_name if inp.aligned else "model",
            "id": frame_id(inp),
            "axes": {
                "up": "+z" if inp.aligned else None,
                "handedness": "right",
                "units": inp.units,
            },
            "placement": {
                "status": "estimated" if inp.aligned else "none",
                "basis": "device poses, checked per photograph by triangulation"
                if inp.has_priors
                else None,
            },
        },
        "registration": {
            "photos": len(inp.photos),
            "registered": registered,
            "components": len(inp.comps),
            "component_sizes": inp.component_sizes(),
            "not_joined": reasons,
            **placement,
        },
        "products": [],
        "limits": limits,
    }
