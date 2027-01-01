"""The scale bars of a project and the marks of their ends (ADR-0051): their file, read as
strictly as the hand marks of surveyed points, since it too can arrive in an archive."""

from __future__ import annotations

import json
import re

from recon.project import scale
from recon.service import hand_marks

FOLDER = "references/bars"
FILE = "bars.json"
ENDS = ("a", "b")
MOST_BARS = 50
MOST_MARKS = 2000  # of all bars together
MOST_BYTES = 1 << 20
MOST_NAME = 100
MOST_METRES = 1e6  # as of a typed distance

WRONG = f"{FILE}: not a file of scale bars"
_ID = re.compile(r"bar-[0-9A-Za-z]{1,60}")
_FIELDS = {"id", "name", "length", "unit", "sigma", "aside", "marks"}
_MARK = {"end", "run_id", "photo_id", "sha256", "x", "y", "width", "height", "at"}


def measured(bar: dict) -> tuple[float, float]:
    """(metres, sigma in metres) of a bar's length, `sigma` being in its own unit; ValueError
    where they are none."""
    metres, sigma = scale.typed(bar["length"], bar["unit"])
    if not metres <= MOST_METRES:
        raise ValueError("the length is too long")
    if bar["sigma"] is not None:
        if not (hand_marks.number(bar["sigma"], 1e9) and bar["sigma"] > 0):
            raise ValueError("how good the length is, is a number above zero")
        sigma = bar["sigma"] * scale.UNITS[bar["unit"]]
    return metres, sigma


def _bar(said: object) -> dict:
    if (
        not isinstance(said, dict)
        or set(said) != _FIELDS
        or not isinstance(said["id"], str)
        or not _ID.fullmatch(said["id"])
        or not isinstance(said["name"], str)
        or not 0 < len(said["name"]) <= MOST_NAME
        or not said["name"].isprintable()
        or not isinstance(said["length"], str)
        or len(said["length"]) > 20
        or not isinstance(said["unit"], str)
        or type(said["aside"]) is not bool
        or not isinstance(said["marks"], list)
        or len(said["marks"]) > MOST_MARKS
    ):
        raise ValueError(WRONG)
    try:
        measured(said)
    except ValueError:
        raise ValueError(WRONG) from None
    for mark in said["marks"]:
        if (
            not isinstance(mark, dict)
            or not hand_marks.fields_of(mark, _MARK)
            or mark["end"] not in ENDS
            or not hand_marks.on_photograph(mark)
        ):
            raise ValueError(WRONG)
    if len({(m["end"], m["run_id"], m["photo_id"]) for m in said["marks"]}) != len(said["marks"]):
        raise ValueError(WRONG)
    return dict(said)


def parse(text: str) -> list[dict]:
    """The bars; ValueError when the file is not one of ours."""
    said = hand_marks.strict_json(text, WRONG)
    if not isinstance(said, dict) or set(said) != {"format", "bars"}:
        raise ValueError(WRONG)
    found = said["bars"]
    if (
        type(said["format"]) is not int
        or said["format"] != 1
        or not isinstance(found, list)
        or len(found) > MOST_BARS
    ):
        raise ValueError(WRONG)
    bars = [_bar(b) for b in found]
    if len({b["id"] for b in bars}) != len(bars) or sum(len(b["marks"]) for b in bars) > MOST_MARKS:
        raise ValueError(WRONG)
    return bars


def text_of(bars: list[dict]) -> str:
    return json.dumps({"format": 1, "bars": bars}, separators=(",", ":"))
