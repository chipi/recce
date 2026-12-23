"""The preview's quality state (`quality.json`) and datasheet (`datasheet.json`), RC-03 §5.1-5.2.

Version 0 of the quality state: registration, per-photo verdicts, reprojection error, the frame and
its residual against the priors. Per-region coverage (`regions`) is empty until the coverage rule
is settled (RC-03 §5.2, open); the datasheet therefore carries no `coverage` and no `accuracy`.
"""

import hashlib
import math
from datetime import UTC, datetime

import numpy as np

from recon import model as mv

QUALITY_VERSION = 1
DATASHEET_VERSION = 1
PRIOR_REASON = "poses from the capture device's own estimate; no scale reference in the scene"


def frame_id(inp: mv.Inputs) -> str:
    key = f"{inp.frame_name}|{inp.scale_state}|{inp.has_priors}"
    return "frm-" + hashlib.sha256(key.encode()).hexdigest()[:8]


def _offsets(inp: mv.Inputs) -> list[float]:
    """Per confirmed photograph with a usable prior: matched centre to prior centre, metres."""
    errs = []
    for p in inp.photos:
        iid = inp.image_ids.get(p.uid)
        if not p.prior_usable or iid is None:
            continue
        for recon in inp.comps.values():
            if recon.exists_image(iid) and recon.image(iid).has_pose:
                errs.append(math.dist(recon.image(iid).projection_center(), p.pose.centre))
    return errs


def residual_rms_m(inp: mv.Inputs) -> float | None:
    """RMS distance between registered camera centres and their prior positions, in metres."""
    errs = _offsets(inp) if inp.aligned else []
    if not errs:
        return None
    return float(np.sqrt(np.mean(np.square(errs))))


def _placement(inp: mv.Inputs) -> dict:
    """How many photographs the device placed and how many the images confirmed (ADR-0001)."""
    errs = _offsets(inp)
    return {
        "placed_by_device": sum(p.prior_usable for p in inp.photos),
        "confirmed": len(inp.registered_uids()),
        "confirmed_offset_m": {
            "median": round(float(np.median(errs)), 4),
            "max": round(float(max(errs)), 4),
        }
        if errs
        else None,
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
        "reprojection": _reprojection(mv.point_table(inp.comps)),
        "frame": {
            "id": frame_id(inp),
            "aligned": _frame_source(inp),
            "residual_rms_m": residual_rms_m(inp),
            "up": "+z" if inp.aligned else None,
        },
        "regions": [],
        "runs": inp.runs,
        "conversions": inp.conversions,
        "latency": latency_summary(inp.latencies),
    }


def _scale_block(inp: mv.Inputs, residual: float | None) -> dict:
    if not inp.aligned:
        return {
            "state": "arbitrary",
            "method": None,
            "references": [],
            "uncertainty_rel": None,
            "statement": "Size unknown.",
        }
    sources = sorted({p.pose_source for p in inp.photos if p.prior_usable and p.pose_source})
    if residual is None:
        statement = "Metres from the capture device's poses; the fit residual is not known."
    else:
        statement = (
            "Metres, from the capture device's own pose estimates "
            f"({'/'.join(sources) or 'device'}); fit residual {residual * 100:.1f} cm RMS."
        )
    return {
        "state": "metric-from-priors",
        "method": "pose_priors",
        "references": [],
        "uncertainty_rel": None,
        "statement": statement,
    }


def build_datasheet(inp: mv.Inputs, reconstruction_id: str) -> dict:
    registered = len(inp.registered_uids())
    residual = residual_rms_m(inp)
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
        off = placement["confirmed_offset_m"]
        agree = f", {off['median'] * 100:.1f} cm from the device (median)" if off else ""
        limits.append(
            f"The images confirmed {placement['confirmed']} of {len(inp.photos)} photographs"
            f"{agree}; the rest stand at the device's poses unchecked."
        )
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
        "scale": _scale_block(inp, residual),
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
                "residual_rms_m": residual,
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
