"""The marks a person makes by hand on surveyed points (ADR-0050): their file, and which of them
can be used. A mark is kept by the photograph's run and id, with the bytes and the size it was made
on: what no longer matches is kept and not used."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass

import numpy as np

from recon.project import Project, library
from recon.ruler import control_points, names
from recon.ruler.load import Runs
from recon.safe import UnsafeNameError, safe_name

FOLDER = "references/check_points"
FILE = "marks.json"
MOST_MARKS = 2000
MOST_BYTES = 1 << 20
MOST_SIDE = 100_000
SHOWN = ("none", "line", "ring")

WRONG = f"{FILE}: not a file of hand marks"
_FIELDS = {
    "label", "run_id", "photo_id", "sha256", "x", "y", "width", "height", "at", "shown",
    "after_figure",
}  # fmt: skip
# There only where the program found the mark's place, and then true (ADR-0053).
CENTRED = "centred"
_SHA = re.compile(r"[0-9a-f]{64}")

Key = tuple[str, str]


@dataclass(frozen=True)
class Row:
    """A mark as it stands: from the observations file (`by` "file") or made by hand. `unused`
    says why it takes no part; `key` is None for a file row that names no photograph."""

    by: str
    label: str
    key: Key | None
    name: str
    pixel: tuple[float, float]
    size: tuple[int, int] | None = None
    unused: str | None = None
    mark: dict | None = None


def _label(value: object) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= control_points.MOST_LABEL
        and value.isprintable()
    )


def number(value: object, most: float) -> bool:
    # Compared first: an integer past a float's range cannot be asked whether it is finite.
    return type(value) in (int, float) and 0 <= value <= most and math.isfinite(value)


def strict_json(text: str, wrong: str) -> object:
    """The JSON of a file that may have come in with an archive; ValueError(`wrong`) where it is
    none, is nested too deeply or holds NaN or Infinity."""

    def constant(_: str):
        raise ValueError(wrong)

    try:
        return json.loads(text, parse_constant=constant)
    except (ValueError, RecursionError):
        raise ValueError(wrong) from None


def on_photograph(said: dict) -> bool:
    """Whether a kept mark's photograph, frame, pixel and time are ones a mark can have."""
    for key in ("run_id", "photo_id"):
        try:
            safe_name(said[key], what=key)
        except (UnsafeNameError, TypeError):
            return False
    sides = (said["width"], said["height"])
    return (
        isinstance(said["sha256"], str)
        and _SHA.fullmatch(said["sha256"]) is not None
        and all(type(v) is int and 0 < v <= MOST_SIDE for v in sides)
        and number(said["x"], said["width"])
        and number(said["y"], said["height"])
        and isinstance(said["at"], str)
        and len(said["at"]) <= 64
    )


def fields_of(said: dict, fields: set[str]) -> bool:
    """Whether a kept mark has `fields`, and beside them at most `centred`, as true."""
    return set(said) - {CENTRED} == fields and said.get(CENTRED, True) is True


def _mark(said: object) -> dict:
    if (
        not isinstance(said, dict)
        or not fields_of(said, _FIELDS)
        or not on_photograph(said)
        or not _label(said["label"])
        or said["shown"] not in SHOWN
        or type(said["after_figure"]) is not bool
    ):
        raise ValueError(WRONG)
    return dict(said)


def parse(text: str) -> tuple[list[dict], list[str], list[str]]:
    """The marks; the labels of points whose error an answer has carried (`seen`); and of those
    whose hand mark was removed after that (`removed`). The file may have come in with an archive;
    ValueError when it is not one of ours."""
    said = strict_json(text, WRONG)
    if not isinstance(said, dict) or set(said) - {"format", "marks", "seen", "removed"}:
        raise ValueError(WRONG)
    marks = said.get("marks")
    lists = said.get("seen", []), said.get("removed", [])
    if (
        type(said.get("format")) is not int
        or said["format"] != 1
        or not isinstance(marks, list)
        or len(marks) > MOST_MARKS
        or not all(isinstance(x, list) and len(x) <= control_points.MOST_LABELS for x in lists)
        or not all(_label(n) for x in lists for n in x)
    ):
        raise ValueError(WRONG)
    found = [_mark(m) for m in marks]
    if len({(m["label"], m["run_id"], m["photo_id"]) for m in found}) != len(found):
        raise ValueError(WRONG)
    return found, sorted(set(lists[0])), sorted(set(lists[1]))


def text_of(marks: list[dict], seen: list[str] = (), removed: list[str] = ()) -> str:
    said = {"format": 1, "marks": marks}
    said |= {k: sorted(v) for k, v in (("seen", seen), ("removed", removed)) if v}
    return json.dumps(said, separators=(",", ":"))


def photographs(project: Project) -> dict[Key, dict]:
    """The project's photographs by (run, photograph), as their catalog rows."""
    with project.db() as conn:
        sql = "select run, id, sha256, flag, width, height, depth_file, record from photos"
        rows = conn.execute(sql).fetchall()
    return {(r["run"], r["id"]): dict(r) for r in rows}


def photograph_unfit(mark: dict, photo: dict | None) -> str | None:
    """Why a kept mark no longer fits its photograph."""
    if photo is None:
        return "the photograph is no longer in the project"
    if photo["sha256"] != mark["sha256"]:
        return "the photograph's file has changed since it was marked"
    # The frame may stand either way: an upright photograph's record holds the stored sides.
    sides = (photo["width"], photo["height"])
    if not all(type(v) is int for v in sides) or sorted(sides) != sorted(
        (mark["width"], mark["height"])
    ):
        return "the photograph's size has changed since it was marked"
    if photo["flag"] == library.REJECTED:
        return "the photograph is rejected"
    return None


def _why_unused(mark: dict, photo: dict | None, labels) -> str | None:
    if mark["label"] not in labels:
        return "the points file no longer names this point"
    return photograph_unfit(mark, photo)


def usable_labels(project: Project, marks: list[dict], surveyed) -> set[str]:
    """The points with a hand mark that still fits its photograph."""
    catalog = photographs(project) if marks else {}
    return {
        m["label"]
        for m in marks
        if not _why_unused(m, catalog.get((m["run_id"], m["photo_id"])), surveyed)
    }


def merged(
    project: Project,
    surveyed: dict,
    seen: list,
    marks: list[dict],
    runs: Runs,
    keys: list[Key],
) -> list[Row]:
    """The one merge of the observations file and the hand marks: `keys` are the photographs the
    file's names are looked for among. For a point and a photograph a usable hand mark wins, and
    the file's row returns when the hand mark goes."""
    catalog = photographs(project) if marks else {}
    hand = [
        Row(
            "hand",
            m["label"],
            (m["run_id"], m["photo_id"]),
            names.name_of((m["run_id"], m["photo_id"]), runs),
            (float(m["x"]), float(m["y"])),
            (m["width"], m["height"]),
            _why_unused(m, catalog.get((m["run_id"], m["photo_id"])), surveyed),
            m,
        )
        for m in marks
    ]
    won = {(r.key, r.label) for r in hand if not r.unused}
    pairs, twice = names.matched(sorted({name for name, _, _ in seen}), keys, runs)
    found = []
    for name, label, pixel in seen:
        key = pairs.get(name)
        why = None
        if (key, label) in won:
            why = "replaced by a hand mark"
        elif key is None:
            why = "two photographs answer to this name" if name in twice else "no such photograph"
        at = (float(pixel[0]), float(pixel[1]))
        found.append(Row("file", label, key, name, at, unused=why))
    return found + hand


def keyed(rows: list[Row]) -> list[tuple[Key, str, np.ndarray, tuple[int, int], str]]:
    """The usable hand marks as `control_points.judged` takes them."""
    return [
        (r.key, r.label, np.array(r.pixel), r.size, r.name)
        for r in rows
        if r.by == "hand" and not r.unused
    ]
