"""Which photographs the latest finished full pass placed, read from what the Studio stored of it:
the datasheet's list of what went in, and the cameras that came out."""

from __future__ import annotations

import json
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path

from recon import pass_outcome, photo_reason
from recon.project.store import Project

# The camera stage's own words (recon.sfm.placement); a datasheet from a node says nothing else.
WHYS = (
    "no features",
    "too few matches",
    "separate piece",
    "not positioned",
    "not positioned reliably",
)


# The view of a pass's model as the Studio took it, in the pass's folder.
CARD_VIEW = "picture.jpg"
# The datasheet's kinds that are a product; cameras and their points are none.
_PRODUCT_KINDS = ("mesh", "mesh_textured", "mesh_dense", "points", "splat")


def _document(path: Path) -> dict:
    try:
        found = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _named(rows: object) -> set[tuple[str, str]]:
    if not isinstance(rows, list):
        return set()
    return {
        (r["run_id"], r["photo_id"])
        for r in rows
        if isinstance(r, dict)
        and isinstance(r.get("run_id"), str)
        and isinstance(r.get("photo_id"), str)
    }


@lru_cache(maxsize=8)
def _read(folder: Path, stamps: tuple[int, int]) -> dict[tuple[str, str], bool]:
    inputs = _document(folder / "datasheet.json").get("inputs")
    sent = _named(inputs.get("photos")) if isinstance(inputs, dict) else set()
    placed = _named(_document(folder / "cameras.json").get("cameras"))
    return {name: name in placed for name in sent}


def placed(project: Project, folder: Path | None = None) -> dict[tuple[str, str], bool]:
    """(run, photograph) -> whether the pass placed it, for those it was given. Empty when there
    is no pass, or it brought no cameras home. The pass is the newest unless `folder` is one."""
    folder = folder or project.latest_reconstruction("full", status="done")
    if folder is None:
        return {}
    try:
        stamps = _stamps(folder)
    except OSError:
        return {}
    return _read(folder, stamps)


def _stamps(folder: Path) -> tuple[int, int]:
    sheet, cameras = ((folder / n).stat().st_mtime_ns for n in ("datasheet.json", "cameras.json"))
    return sheet, cameras


def _pair(key: object) -> tuple[str, str] | None:
    if not isinstance(key, str):
        return None
    run, _, photo = key.partition("/")
    return (run, photo) if run and photo else None


@lru_cache(maxsize=8)
def _account(folder: Path, stamps: tuple[int, int]) -> tuple[dict, frozenset]:
    """For each photograph not placed, what is said of it; and those placed with relaxed
    thresholds. An older datasheet has less of both."""
    sfm = _document(folder / "datasheet.json").get("sfm")
    sfm = sfm if isinstance(sfm, dict) else {}
    measures = sfm.get("measures")
    measures = measures if isinstance(measures, dict) else {}
    median = photo_reason.medians(measures.values())
    listed = sfm.get("unplaced")
    stage = {
        u["photo"]: u
        for u in (listed if isinstance(listed, list) else [])
        if isinstance(u, dict) and isinstance(u.get("photo"), str)
    }
    said = {}
    for (run, photo), found in _read(folder, stamps).items():
        if found:
            continue
        key = f"{run}/{photo}"
        entry, measured = stage.get(key, {}), measures.get(key)
        why = entry.get("why")
        why = why if why in WHYS else None
        best = entry.get("best_inliers")
        best = best if type(best) is int else None
        told = photo_reason.reason(
            measured if isinstance(measured, dict) else None, median, why, best
        )
        if told is None:
            continue
        cause, sentence = told
        said[(run, photo)] = {"why": why, "best_inliers": best, "cause": cause, "said": sentence}
    relaxed = sfm.get("relaxed")
    pairs = (_pair(k) for k in (relaxed if isinstance(relaxed, list) else []))
    return said, frozenset(p for p in pairs if p)


def account(project: Project, folder: Path | None = None) -> tuple[dict, frozenset]:
    """(run, photograph) -> `why`, `best_inliers`, `cause` and `said` for those the latest finished
    full pass did not place; and those it placed with relaxed thresholds. Of the pass in `folder`
    where one is given."""
    folder = folder or project.latest_reconstruction("full", status="done")
    if folder is None:
        return {}, frozenset()
    try:
        stamps = _stamps(folder)
    except OSError:
        return {}, frozenset()
    return _account(folder, stamps)


def standing(project: Project, folder: Path | None = None) -> dict | None:
    """The photographs as they are now against the latest finished full pass: how many it was given
    and placed, which it did not place, and how many were added or taken away since. None when the
    pass does not say what went in.

    A pass at the device's own poses brings no cameras home, so nothing in it was "placed":
    its answer has no `placed`, in all or per run."""
    from recon.project import library  # it imports this module

    folder = folder or project.latest_reconstruction("full", status="done")
    if folder is None:
        return None
    sheet = _document(folder / "datasheet.json")
    inputs = sheet.get("inputs")
    was = placed(project, folder)
    matched = bool(was)
    if not matched and not (folder / "cameras.json").exists() and isinstance(inputs, dict):
        was = dict.fromkeys(_named(inputs.get("photos")), False)
    if not was:
        return None
    omitted = inputs.get("omitted")
    left_out = {
        o["id"]: o.get("reason")
        for o in (omitted if isinstance(omitted, list) else [])
        if isinstance(o, dict) and isinstance(o.get("id"), str)
    }
    photos = project.photos()
    now = {(p["run"], p["id"]) for p in photos if library.goes_in(p)}
    added = sum(
        1
        for run, pid in now - was.keys()
        if left_out.get(f"{run}/{pid}", library.REJECTED_REASON) in library.CHOSEN_REASONS
    )
    runs: dict[str, dict] = {}
    for (run, _), got in sorted(was.items()):
        row = runs.setdefault(run, {"run_id": run, "sent": 0, "placed": 0})
        row["sent"] += 1
        row["placed"] += got
    said, relaxed = account(project, folder)
    made_at = sheet.get("made_at")
    found = {
        "made_at": made_at if isinstance(made_at, str) else None,
        "stored": len(photos),
        "sent": len(was),
        "placed": sum(was.values()),
        "added": added,
        "removed": len(was.keys() - now),
        "runs": list(runs.values()),
        "unplaced": [
            {"run_id": p["run"], "photo_id": p["id"], "name": p["name"] or p["id"]}
            | {k: v for k, v in said.get((p["run"], p["id"]), {}).items() if k != "cause"}
            for p in sorted(photos, key=lambda p: (p["run"], p["id"]))
            if was.get((p["run"], p["id"])) is False
        ],
        "relaxed": [{"run_id": run, "photo_id": pid} for run, pid in sorted(relaxed & now)],
    }
    if not matched:
        del found["placed"]
        for row in found["runs"]:
            del row["placed"]
        found["unplaced"] = []
    return found


def share(project: Project) -> float | None:
    """The datasheet's `registration.share` of the latest finished full pass."""
    folder = project.latest_reconstruction("full", status="done")
    if folder is None:
        return None
    found = _document(folder / "datasheet.json").get("registration")
    value = found.get("share") if isinstance(found, dict) else None
    return float(value) if type(value) in (int, float) and 0 <= value <= 1 else None


def stated(sheet: dict) -> dict | None:
    """A full pass's outcome: the datasheet's, else the solve's, else, for a pass stored before
    outcomes, judged from its registration as the datasheet does."""
    sfm = sheet.get("sfm")
    for found in (sheet.get("outcome"), sfm.get("outcome") if isinstance(sfm, dict) else None):
        if not isinstance(found, dict):
            continue
        if found.get("state") not in (pass_outcome.PARTIAL, pass_outcome.COMPLETE):
            continue
        # A node's words: only text, printable and bounded.
        reasons = found.get("reasons")
        said = [
            "".join(c for c in r if c.isprintable())[:300]
            for r in (reasons if isinstance(reasons, list) else [])[:8]
            if isinstance(r, str)
        ]
        return {"state": found["state"], "poor": found.get("poor") is True, "reasons": said}
    found = sheet.get("registration")
    if not isinstance(found, dict):
        return None
    photos, registered = found.get("photos"), found.get("registered")
    if type(photos) is not int or type(registered) is not int or photos <= 0:
        return None
    return pass_outcome.judge(registered, photos)


_PRODUCT_STEPS = ("fused", "textured", "dense", "splat")
_PRODUCT_STATES = ("made", "failed", "carried", "skipped", "not asked")


def product_states(sheet: dict) -> list[dict]:
    """What became of each product, as a datasheet says it: only known words, bounded."""
    listed = sheet.get("product_states")
    return [
        {k: str(v)[:500] for k, v in p.items() if k in ("step", "state", "error", "previous")}
        for p in (listed if isinstance(listed, list) else [])[:8]
        if isinstance(p, dict)
        and p.get("step") in _PRODUCT_STEPS
        and p.get("state") in _PRODUCT_STATES
    ]


def passed(folder: Path | None) -> dict:
    """What a full pass says of itself on a job: the cameras' `outcome`, `registration`, and what
    became of each product. An older pass says nothing of its products."""
    if folder is None:
        return {"outcome": None}
    sheet = _document(folder / "datasheet.json")
    products = product_states(sheet)
    found = sheet.get("registration")
    registration = {
        k: found[k]
        for k in ("photos", "registered")
        if isinstance(found, dict) and type(found.get(k)) is int
    }
    if all(p["state"] in ("made", "not asked") and "error" not in p for p in products):
        return {"outcome": stated(sheet)}
    return {"outcome": stated(sheet), "product_states": products, "registration": registration}


def outcome(folder: Path | None) -> dict | None:
    return None if folder is None else stated(_document(folder / "datasheet.json"))


def _full_passes(project: Project) -> Iterator[tuple[Path, bool]]:
    """Each finished full pass, newest first, and whether it holds a product."""
    with project.db() as conn:
        rows = conn.execute(
            "select id from reconstructions where kind = 'full' and status = 'done'"
            " order by rowid desc"
        ).fetchall()
    for row in rows:
        folder = project.reconstruction(row["id"])
        if folder is None:
            continue
        listed = _document(folder / "datasheet.json").get("products")
        holds = isinstance(listed, list) and any(
            isinstance(p, dict) and p.get("file") and p.get("kind") in _PRODUCT_KINDS
            for p in listed
        )
        yield folder, holds


def holds_products(project: Project) -> bool:
    return any(holds for _, holds in _full_passes(project))


def kept_picture(project: Project) -> Path | None:
    """After a pass without a product, the picture of the newest pass that has one and was on
    screen; None where the project's own picture stands."""
    passes = _full_passes(project)
    newest = next(passes, None)
    if newest is None or newest[1]:
        return None
    pictures = (folder / CARD_VIEW for folder, holds in passes if holds)
    return next((p for p in pictures if p.is_file()), None)
