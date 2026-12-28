"""Part 7: what the reconstruction took, from an export of the server's usage table."""

from __future__ import annotations

from pathlib import Path

from recon.ruler import not_measured
from recon.ruler.load import read_json

GB = 1e9
_KEPT = ("photos", "long_side", "started_at", "ended_at", "input_bytes", "output_bytes")


def job_of(sheet: dict) -> str | None:
    """A reconstruction `rec-<hex>` is what the server's job `job-<hex>` made
    (recon.server.coordinator)."""
    said = str(sheet.get("reconstruction") or "")
    return f"job-{said.removeprefix('rec-')}" if said.startswith("rec-") else None


def _attempt(row: dict) -> dict:
    peak = row.get("peak_bytes")
    return {
        "stage": row.get("stage"),
        "node": row.get("node"),
        "seconds": row.get("wall_s"),
        "peak_memory_gb": None if peak is None else peak / GB,
        "attempts": row.get("attempts"),
        "outcome": row.get("outcome"),
    } | {k: row[k] for k in _KEPT if k in row}


def cost(sheet: dict, usage: Path | None, job_id: str | None, recorded: str | None) -> dict:
    made_by = ((sheet.get("provenance") or {}).get("made_by") or {}).get("stages")
    nodes = (
        {"value": made_by, "field": "datasheet.provenance.made_by.stages"}
        if made_by
        else not_measured("the datasheet does not state provenance.made_by.stages")
    )
    job = job_id or recorded or job_of(sheet)
    head = {"nodes_of_the_datasheet": nodes, "job_id": job}
    head["job_id_from"] = (
        "--job-id"
        if job_id
        else "made_with.job.server_job"
        if recorded
        else "datasheet.reconstruction"
    )
    if usage is None:
        return head | not_measured("no --usage given: the Studio's files hold no times")
    if job is None:
        return head | not_measured("the datasheet names no reconstruction: give --job-id")
    rows = read_json(usage)
    if not isinstance(rows, list):
        raise ValueError("--usage: not a list of rows")
    mine = sorted(
        (r for r in rows if isinstance(r, dict) and r.get("job_id") == job),
        key=lambda r: r.get("started_at") or 0,
    )
    if not mine:
        return head | not_measured(f"the usage file holds no row of {job}: --job-id names one")
    done = [_attempt(r) for r in mine if r.get("outcome") == "done"]
    failed = [_attempt(r) for r in mine if r.get("outcome") != "done"]
    seconds = [a["seconds"] for a in done if a["seconds"] is not None]
    peaks = [a["peak_memory_gb"] for a in done if a["peak_memory_gb"] is not None]
    return head | {
        "stages": done,
        "failed_attempts": failed,
        "total_seconds": sum(seconds),
        "failed_seconds": sum(a["seconds"] or 0 for a in failed),
        "peak_memory_gb": max(peaks)
        if peaks
        else not_measured("no row of the job states peak_bytes"),
    }
