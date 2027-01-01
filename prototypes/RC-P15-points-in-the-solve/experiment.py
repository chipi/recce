"""The runs of RC-P15 on made scenes. Each part writes JSON lines; `report.py` reads them.

python experiment.py PART SCENE FIRST_SEED END_SEED
PART: methods (lens and weighting), grid (control points, sigma, marks, place, with leave one
out), wrong (one control point 10 cm off).
"""

import json
import sys
from pathlib import Path

import numpy as np
import pycolmap
import run_on_model as model
import scenes

pycolmap.logging.minloglevel = 2
RESULTS = Path(__file__).parent / "results"
WRONG_M = 0.10
HOW = {"lens": "upgrade"}
# name: lens, image residual in px (None: measured), its factor, loss
METHODS = {
    "held": ("held", None, 1, "trivial"),
    "refit": ("refit", None, 1, "trivial"),
    "upgrade": ("upgrade", None, 1, "trivial"),
    "upgrade, 1 px": ("upgrade", 1.0, 1, "trivial"),
    "upgrade, pull x3": ("upgrade", None, 3, "trivial"),
    "upgrade, pull x10": ("upgrade", None, 10, "trivial"),
    "upgrade, soft_l1": ("upgrade", None, 1, "soft_l1"),
    "upgrade, cauchy": ("upgrade", None, 1, "cauchy"),
}


def mm(values):
    values = [v for v in values if v is not None]
    if not values:
        return None
    return {
        "median": 1000 * float(np.median(values)),
        "rms": 1000 * model.rms(values),
        "largest": 1000 * max(values),
    }


def judge(found, truth, marks):
    checks = [label for label in marks if label[0] == "K"]
    return mm(model.errors_at(found, truth, marks, checks).values())


def methods(scene):
    for sigma in (0.005, 0.02):
        surveyed, marks, truth, control = scene.survey(6, "edge", sigma, 0.3)
        placed, used = model.place(scene.rec, surveyed, marks, control)
        measured = model.residual_sigma(scene.rec)
        before = judge(placed, truth, marks)
        for name, (lens, pixel, pull, loss) in METHODS.items():
            # pull multiplies the weight of the survey: the image residual's figure is raised.
            adjusted, _ = model.adjust(
                placed, surveyed, marks, used, sigma,
                lens=lens, pixel_sigma=(pixel or measured) * pull, loss=loss,
            )  # fmt: skip
            after = judge(adjusted, truth, marks)
            yield {"method": name, "sigma": sigma, "before": before, "after": after}


def _record(found, truth, marks):
    return {
        "before": judge(found["placed"], truth, marks),
        "after": judge(found["adjusted"], truth, marks),
        "chi": found["chi"],
        "chi_before": found["chi_before"],
        "chi_without": found["chi_without"],
        "left_before": found["left_before"],
        "left_after": found["left_after"],
    }


def grid(scene):
    for count in (4, 6, 10):
        for place in ("middle", "edge"):
            for sigma in (0.005, 0.02, 0.05):
                for mark in (0.3, 1.0):
                    surveyed, marks, truth, control = scene.survey(count, place, sigma, mark)
                    found = model.study(scene.rec, surveyed, marks, control, sigma, **HOW)
                    cell = {"count": count, "place": place, "sigma": sigma, "mark": mark}
                    if found is None:
                        yield cell | {"unplaced": True}
                        continue
                    yield cell | _record(found, truth, marks)


def wrong(scene):
    for count in (4, 6, 10):
        for sigma in (0.005, 0.02, 0.05):
            for mark in (0.3, 1.0):
                surveyed, marks, truth, control = scene.survey(count, "edge", sigma, mark)
                draw = np.random.default_rng([scene.seed, count, 11])
                bad = control[int(draw.integers(count))]
                off = draw.normal(0, 1, 3)
                # Half of them in height, as the summit's two are.
                if draw.random() < 0.5:
                    off = np.array([0.0, 0.0, 1.0])
                right = model.study(scene.rec, surveyed, marks, control, sigma, **HOW)
                surveyed = surveyed | {bad: surveyed[bad] + WRONG_M * off / np.linalg.norm(off)}
                found = model.study(scene.rec, surveyed, marks, control, sigma, **HOW)
                if right is None or found is None:
                    continue
                cell = {"count": count, "sigma": sigma, "mark": mark, "bad": bad}
                record = _record(found, truth, marks)
                record["clean"] = judge(right["adjusted"], truth, marks)
                record["clean_before"] = judge(right["placed"], truth, marks)
                # Without the wrong point, named or not: what dropping each would give is small to
                # keep, so only the bad one's is kept, for the rule to be tuned afterwards.
                rest = [c for c in control if c != bad]
                again = model.study(scene.rec, surveyed, marks, rest, sigma, **HOW)
                record["dropped"] = None if again is None else _record(again, truth, marks)
                yield cell | record


def main():
    part, name, first, end = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
    RESULTS.mkdir(exist_ok=True)
    run = {"methods": methods, "grid": grid, "wrong": wrong}[part]
    for seed in range(first, end):
        rows = [
            json.dumps({"scene": name, "seed": seed} | row) for row in run(scenes.Scene(name, seed))
        ]
        (RESULTS / f"{part}-{name}-{seed}.jsonl").write_text("\n".join(rows) + "\n")
        print(part, name, seed, len(rows), flush=True)


if __name__ == "__main__":
    main()
