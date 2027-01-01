"""The size the scale bars of a project give a pass (ADR-0051): the kept bars, which of their
marks can be used, where the pass's cameras put each end, and what is said of them.

A bar's end is marked like a surveyed point and is none: it has no role, takes part in no figure
against a survey and records nothing of what was served."""

from __future__ import annotations

import hashlib
import logging
import threading
from dataclasses import dataclass
from pathlib import Path

from recon.project import Project, measure, scale
from recon.project.store import atomic_write
from recon.ruler import bars as bar_math
from recon.ruler import names
from recon.safe import UnsafeNameError
from recon.service import bar_marks, check_points, hand_marks, pass_record
from recon.service.marking_views import Key, Photographed, name_of

log = logging.getLogger("recon.service")

write_lock = threading.Lock()

_UNKEPT = f"{bar_marks.FILE}: the kept file could not be read"
_UNPLACED = "no full pass has placed the photographs yet"
_WAIT = "Scale bars wait for a full pass."
_PREVIEW = "Scale bars size a full pass, not the preview."
_UNREADABLE = "The pass's cameras or the photographs' records cannot be read."
_APART = (
    "Scale bars give this pass no size: its fused surface and its cameras are in different frames."
)


def _file(project: Project, write: bool = False) -> Path:
    return project.layout.file(f"{bar_marks.FOLDER}/{bar_marks.FILE}", write=write)


def read(project: Project) -> tuple[list[dict], str | None]:
    """The bars, and why the kept file (it may have come in with an archive) cannot be used."""
    try:
        path = _file(project)
        if not path.is_file():
            return [], None
        if path.stat().st_size > bar_marks.MOST_BYTES:
            return [], f"{bar_marks.FILE}: larger than {bar_marks.MOST_BYTES >> 20} MB"
        # Fixed words only: an exception's own can name a folder.
        text = path.read_bytes().decode("utf-8-sig")
    except (OSError, UnicodeError, UnsafeNameError, ValueError):
        return [], _UNKEPT
    try:
        return bar_marks.parse(text), None
    except ValueError as exc:
        return [], str(exc)


def write(project: Project, bars: list[dict]) -> None:
    """Under `write_lock`."""
    text = bar_marks.text_of(bars).encode()
    if len(text) > bar_marks.MOST_BYTES:
        raise ValueError(f"more than {bar_marks.FILE} holds")
    atomic_write(_file(project, write=True), text)


@dataclass(frozen=True)
class Mark:
    """A kept mark as it stands; `unused` says why it takes no part."""

    key: Key
    name: str
    pixel: tuple[float, float]
    unused: str | None
    centred: bool = False


class Bars(Photographed):
    """The bars of a project over its photographs and, where `folder` is a full pass, the
    cameras of those `only` names; all of them with `only` None."""

    def __init__(
        self, project: Project, folder: Path | None, only: set[Key] | None = None, marked=False
    ) -> None:
        super().__init__(project, folder)
        self.bars, self.error = read(project)
        if marked:
            only = {(m["run_id"], m["photo_id"]) for b in self.bars for m in b["marks"]}
        self.cameras, self.shots = self.placed(only)

    def bar(self, bar_id: str) -> dict | None:
        return next((b for b in self.bars if b["id"] == bar_id), None)

    def marks(self, bar: dict, end: str) -> list[Mark]:
        found = []
        for mark in bar["marks"]:
            if mark["end"] != end:
                continue
            key = (mark["run_id"], mark["photo_id"])
            pixel = (float(mark["x"]), float(mark["y"]))
            why = hand_marks.photograph_unfit(mark, self.catalog.get(key))
            why = why or self.unfit(key, pixel, (mark["width"], mark["height"]))
            name = names.name_of(key, self.runs)
            found.append(Mark(key, name, pixel, why, mark.get(hand_marks.CENTRED, False)))
        return found

    def usable(self, bar: dict, end: str) -> list[Mark]:
        return [m for m in self.marks(bar, end) if not m.unused]


def _times(count: int) -> str:
    return f"{count} photograph{'' if count == 1 else 's'}"


def _too_seldom(name: str, counts: dict[str, int]) -> str | None:
    short = [n for n in counts.values() if n < 2]
    if not short:
        return None
    if len(short) == 2:
        return f"Neither end of “{name}” is marked in 2 photographs."
    if not short[0]:
        return f"One end of “{name}” is not marked; it takes 2 photographs."
    return f"One end of “{name}” is marked in {_times(short[0])}; it takes 2."


@dataclass
class Assessed:
    """Each bar's reason for taking no part, by id, and what the others say together."""

    why: dict[str, str]
    spans: dict[str, bar_math.Span]
    judged: bar_math.Judged | None
    said: scale.Bars


def _one(found: Bars, bar: dict, unusable: str | None) -> tuple[str | None, tuple | None]:
    """Why a bar takes no part, or (its span, the photographs each end is seen in)."""
    name = bar["name"]
    ends = {end: found.usable(bar, end) for end in bar_marks.ENDS}
    if bar["aside"]:
        return "set aside by you", None
    if found.folder is None:
        return _UNPLACED, None
    if unusable:
        return unusable, None
    if short := _too_seldom(name, {end: len(marks) for end, marks in ends.items()}):
        return short, None
    if not found.shots:
        return _UNREADABLE, None
    marks = {end: [(name_of(m.key), m.pixel) for m in of] for end, of in ends.items()}
    span = bar_math.span(marks["a"], marks["b"], found.shots)
    if span.one_place:
        return f"The two ends of “{name}” are at one place.", None
    if span.length is None:
        unplaced = next(reason for reason in span.why.values() if reason)
        return f"One end of “{name}” has no position: {unplaced}.", None
    return None, (span, [len(of) for of in ends.values()])


def _unused(found: Bars, bar: dict) -> str | None:
    """Why marks of an end that is seen too seldom are not used, where it has such."""
    reasons = (m.unused for end in bar_marks.ENDS for m in found.marks(bar, end))
    reason = next((r for r in reasons if r), None)
    return reason and f"Some marks of “{bar['name']}” are not used: {reason}."


def assess(found: Bars, unusable: str | None = None) -> Assessed:
    """What the bars say of the pass `found` was made over; `unusable` is why the pass takes no
    bar at all."""
    why: dict[str, str] = {}
    spans: dict[str, bar_math.Span] = {}
    measured, seen, flagged, unused = [], [], [], []
    for bar in found.bars:
        reason, sized = _one(found, bar, unusable)
        if sized is None:
            why[bar["id"]] = reason
            if not bar["aside"] and not unusable and (note := _unused(found, bar)):
                unused.append(note)
            continue
        span, counts = sized
        spans[bar["id"]] = span
        measured.append(bar_math.Measured(bar["id"], span, *bar_marks.measured(bar)))
        seen += counts
        if span.flagged:
            flagged.append(bar["name"])
    judged = bar_math.judged(measured) if measured else None
    said = _said(found, why, judged, seen, flagged, unusable)
    said.notes += unused
    return Assessed(why, spans, judged, said)


def _percent(fraction: float) -> str:
    return f"{abs(fraction) * 100:.1f}%"


def _compared(names_of: dict[str, str], judged: bar_math.Judged) -> list[str]:
    if judged.spread is None:
        return []
    named = [f"“{names_of[key]}”" for key in judged.disagreeing]
    if len(named) == 1:
        apart = judged.others[judged.disagreeing[0]].apart
        way = "longer" if apart > 0 else "shorter"
        return [
            f"{named[0]} disagrees with the others: they size it {_percent(apart)} {way} than"
            " the length given."
        ]
    if named:
        listed = f"{', '.join(named[:-1])} and {named[-1]}"
        return [f"{listed} disagree with the others, and which is wrong is not certain."]
    if not judged.agree:
        return [
            f"The {len(judged.estimates)} bars differ by {_percent(judged.spread)}, more than"
            " their marks and lengths explain; which is wrong cannot be told."
        ]
    if judged.spread < 0.001:
        return ["The bars differ by less than 0.1%."]
    return [f"The bars differ by {_percent(judged.spread)}."]


def _said(
    found: Bars,
    why: dict[str, str],
    judged: bar_math.Judged | None,
    seen: list[int],
    flagged: list[str],
    unusable: str | None,
) -> scale.Bars:
    names_of = {b["id"]: b["name"] for b in found.bars}
    aside = [b["name"] for b in found.bars if b["aside"]]
    compared = []
    if judged:
        low, high = min(seen), max(seen)
        span = f"{low}" if low == high else f"{low} to {high}"
        compared = [f"Each end is seen in {span} photographs.", *_compared(names_of, judged)]
    notes = [f"A mark of “{name}” disagrees with the other marks of its end." for name in flagged]
    if unusable:
        notes.append(unusable)
    elif found.folder is not None:
        # A reason of its own, as a sentence; those set aside are named together.
        notes += [why[b["id"]] for b in found.bars if b["id"] in why and not b["aside"]]
        notes = list(dict.fromkeys(notes))
    if aside:
        notes.append(f"Set aside by you: {', '.join(f'“{n}”' for n in aside)}.")
    return scale.Bars(
        len(found.bars),
        list(judged.estimates.values()) if judged else [],
        len(aside),
        judged.spread if judged else None,
        judged.agree if judged else None,
        [names_of[key] for key in judged.disagreeing] if judged else [],
        compared,
        notes,
    )


def of_pass(project: Project, folder: Path) -> tuple[Bars, Assessed]:
    """The bars over a full pass. One whose products stand in two frames takes none: a bar's size
    is of the cameras' frame."""
    found = Bars(project, folder, marked=True)
    return found, assess(found, _APART if check_points._apart(folder) else None)


def _full_pass(project: Project, rec: str) -> Path | None:
    with project.db() as conn:
        sql = "select 1 from reconstructions where id = ? and kind = 'full' and status = 'done'"
        full = conn.execute(sql, (rec,)).fetchone()
    return project.reconstruction(rec) if full else None


def said_of(project: Project, rec: str) -> scale.Bars | None:
    """What the bars say of the reconstruction `rec`; None where the project has none."""
    bars, error = read(project)
    if error:
        return scale.Bars(0, [], notes=[f"The scale bars are not used: {error}."])
    if not bars:
        return None
    folder = None if rec == measure.PREVIEW else _full_pass(project, rec)
    if folder is None:
        full = project.latest_reconstruction("full", status="done")
        return scale.Bars(len(bars), [], notes=[_PREVIEW if full else _WAIT])
    return of_pass(project, folder)[1].said


def _block(project: Project, folder: Path) -> dict | None:
    """What a pass's record says of the bars: what was chosen, and what they give."""
    bars, error = read(project)
    if error or not bars:
        return None
    judged = of_pass(project, folder)[1].judged
    keys = ("id", "name", "length", "unit", "sigma", "aside")
    return {
        "sha256": hashlib.sha256(bar_marks.text_of(bars).encode()).hexdigest(),
        "chosen": [{k: b[k] for k in keys} for b in bars],
        "used": list(judged.estimates) if judged else [],
        "factor": judged.factor if judged else None,
        "uncertainty": judged.relative if judged else None,
    }


_noting = threading.Lock()


def record(project: Project, rec: str) -> None:
    """The record of a pass says what the bars are now (ADR-0042); nothing where it keeps none."""
    try:
        folder = project.reconstruction(rec)
        if folder is None or pass_record.read(folder) is None:
            return
        # Whoever writes last has read the bars last.
        with _noting:
            pass_record.note_bars(project, rec, _block(project, folder))
    except Exception:  # the bars are kept; the record is behind
        log.warning("the record of %s was not updated", rec, exc_info=True)


def record_after(project: Project) -> None:
    """The records of every full pass, after the answer: a mark's answer does not wait."""

    def write_all() -> None:
        found, shown = check_points._full_passes(project)
        for rec in sorted(found, key=lambda rec: rec != shown):
            record(project, rec)

    check_points._later(write_all)
