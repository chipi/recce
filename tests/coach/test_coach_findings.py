"""Each finding: it fires on the planted condition, with its evidence and photographs, and the
clean set says nothing."""

import json
import math
import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from coach_rig import (
    RUN,
    analyse,
    box_points,
    by_id,
    camera,
    ids,
    measures,
    name,
    outward,
    ring,
    room,
    values,
    wall_points,
    walls_with_holes,
    write,
)
from PIL import Image, ImageDraw, ImageFilter

from recon.coach import facts, findings, thresholds
from recon.coach.actions import ACTIONS
from recon.project.library import REJECTED_REASON
from recon.ruler import RULER_VERSION, complete

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def small_pictures(monkeypatch):
    monkeypatch.setattr(complete, "LONG_SIDE", 64)


def checked(document: dict) -> dict:
    """What holds for every analysis."""
    planned = {a["id"] for a in document["plan"]}
    guessed = {n for n, t in document["thresholds"].items() if t["from"] == thresholds.GUESS}
    for f in document["findings"]:
        assert f["evidence"] and all(e["source"] for e in f["evidence"])
        assert set(f["plan"]) <= planned <= set(ACTIONS)
        assert set(f["rests_on_guess"]) <= guessed
        assert f["check"]["what"] and f["check"]["should"]
        for e in f["evidence"]:
            if e.get("estimate"):
                assert e["basis"]
                number = str(e["value"])
                assert not re.search(rf"\b{re.escape(number)}\b", f["title"]), f["title"]
    return document


def found(tmp_path, **how) -> dict:
    document = checked(analyse(write(tmp_path / "rec-a", **how)))
    for f in document["findings"]:
        assert f["evidence"]
    return by_id(document)


def test_a_clean_set_has_no_finding(tmp_path):
    assert found(tmp_path) == {}


def _without(*missing):
    def change(sheet):
        sheet["registration"]["registered"] = 24 - len(missing)
        sheet["sfm"]["unplaced"] = [
            {"photo": f"{RUN}/{name(i)}", "why": "too few matches", "best_inliers": 7}
            for i in missing
        ]

    return change


def test_a_stretch_not_placed_blocks_and_is_named(tmp_path):
    missing = range(4, 10)
    cameras = [c for i, c in enumerate(ring()) if i not in missing]
    f = found(tmp_path, cameras=cameras, change=_without(*missing))["photographs-not-placed"]
    assert f["severity"] == "blocks"
    assert ids(f["photographs"]) == [name(i) for i in missing]
    said = values(f)
    assert said["photographs"] == 6
    assert said["photographs with: Too few matches with the others (best: 7)"] == 6
    assert said["consecutive stretch"] == f"{name(4)} to {name(9)}"
    assert f["plan"][0] == "retake-stretch"


def test_scattered_ones_are_said_to_be_scattered(tmp_path):
    cameras = [c for i, c in enumerate(ring()) if i not in (3, 15)]
    f = found(tmp_path, cameras=cameras, change=_without(3, 15))["photographs-not-placed"]
    assert f["severity"] == "weakens"
    assert "consecutive stretch" not in values(f)


def test_pieces_the_agreement_check_and_photographs_left_out(tmp_path):
    def change(sheet):
        sheet["registration"] |= {"pieces": 3, "guarded": 2}
        sheet["inputs"]["omitted"] = [
            {"id": f"{RUN}/000099.png", "reason": "damaged"},
            {"id": f"{RUN}/000098.png", "reason": REJECTED_REASON},
        ]

    f = found(tmp_path, change=change)
    assert f["model-in-pieces"]["severity"] == "blocks"
    assert values(f["model-in-pieces"])["pieces"] == 3
    assert values(f["placement-refused"])["taken out"] == 2
    assert ids(f["photographs-left-out"]["photographs"]) == ["000099.png"]


def test_weak_matching_needs_two_of_the_three(tmp_path):
    def short_only(sheet):
        sheet["sfm"]["mean_track_length"] = 2.2

    def both(sheet):
        sheet["sfm"] |= {"mean_track_length": 2.2, "points": 1000}
        sheet["sfm"]["matching"] = {"strategy": "retrieval", "pairs": 100}

    assert "weak-matching" not in found(tmp_path / "one", change=short_only)
    said = values(found(tmp_path / "two", change=both)["weak-matching"])
    assert said["mean track length"] == 2.2 and said["matching strategy"] == "retrieval"


@pytest.mark.parametrize(
    ("fid", "change"),
    [
        ("blurred-photographs", {"sharpness": 20.0}),
        ("dark-photographs", {"clipped_dark": 0.8}),
        ("blown-photographs", {"clipped_bright": 0.8}),
    ],
)
def test_spoilt_photographs_are_listed(tmp_path, fid, change):
    def plant(sheet):
        sheet["sfm"]["measures"] = measures(at={2: change, 3: change, 4: change})

    f = found(tmp_path, change=plant)[fid]
    assert f["severity"] == "weakens"
    assert ids(f["photographs"]) == [name(2), name(3), name(4)]


def test_one_spoilt_photograph_is_a_note_unless_it_was_not_placed(tmp_path):
    def plant(sheet):
        sheet["sfm"]["measures"] = measures(at={2: {"sharpness": 20.0}})

    def lost(sheet):
        plant(sheet)
        _without(2)(sheet)

    assert found(tmp_path / "a", change=plant)["blurred-photographs"]["severity"] == "note"
    cameras = [c for i, c in enumerate(ring()) if i != 2]
    f = found(tmp_path / "b", cameras=cameras, change=lost)["blurred-photographs"]
    assert f["severity"] == "weakens" and values(f)["of these, not placed"] == 1


def test_photographs_are_measured_when_the_datasheet_states_nothing(tmp_path):
    images = tmp_path / "runs" / RUN / "images"
    images.mkdir(parents=True)
    blocks = np.random.default_rng(0).integers(20, 230, (30, 40), np.uint8)
    for i in range(24):
        picture = Image.fromarray(blocks).resize((640, 480), Image.Resampling.NEAREST)
        if i == 5:
            picture = picture.filter(ImageFilter.GaussianBlur(3))
        picture.save(images / name(i))
    said = [{"file": f"images/{name(i)}", "index": i} for i in range(24)]
    (tmp_path / "runs" / RUN / "images.json").write_text(json.dumps({"images": said}))
    rec = write(tmp_path / "rec-a", change=lambda s: s["sfm"].pop("measures"))
    document = analyse(rec, runs_dir=tmp_path / "runs")
    assert ids(by_id(document)["blurred-photographs"]["photographs"]) == [name(5)]
    assert document["inputs"]["photograph_measures"]["measured"] == 24


def test_one_height(tmp_path):
    f = found(tmp_path, cameras=ring(heights=(1.0,)))["cameras-at-one-height"]
    assert f["severity"] == "note" and len(f["photographs"]) == 24


def test_a_jump_between_neighbours_is_named(tmp_path):
    cameras = ring()
    cameras[7] = camera(7, (3, 0.1, 0.3), target=(6, 0.1, 0.3))  # turned its back on the box

    def ordered(sheet):
        sheet["sfm"]["matching"] = {"strategy": "retrieval", "pairs": 100}

    f = found(tmp_path / "a", cameras=cameras, change=ordered)["large-steps"]
    assert ids(f["photographs"]) == [name(6), name(7), name(8)]

    def every(sheet):
        sheet["sfm"]["matching"] = {"strategy": "exhaustive", "pairs": 276}

    # With every pair tried the order says nothing of what was matched.
    document = analyse(write(tmp_path / "b" / "rec-a", cameras=cameras, change=every))
    assert "large-steps" not in by_id(document)
    unjudged = [n["what"] for n in document["not_assessed"]]
    assert "which photographs are weakly tied into the model" in unjudged


def test_a_walk_that_does_not_close(tmp_path):
    f = found(tmp_path, cameras=ring(arc=270))["walk-around-not-closed"]
    assert 90 <= values(f)["largest arc without a camera"] <= 120


def test_a_forward_walk(tmp_path):
    cameras = [
        camera(i, (-3.8 + 0.2 * i, 2.0, 0.5 + i % 2 * 0.001), target=(10, 2.0, 0.5))
        for i in range(24)
    ]
    assert "forward-walk" in found(tmp_path, cameras=cameras, points=wall_points())


def test_the_lens(tmp_path):
    def unknown(sheet):
        sheet["focal"] = {"state": "undetermined", "parallel_views": True}

    def off(sheet):
        sheet["focal"]["prior_pixels"] = 800.0
        sheet["sfm"]["cameras"] = [{"camera": "one", "images": 20}, {"camera": "two", "images": 4}]

    f = found(tmp_path / "a", change=unknown)["focal-length-undetermined"]
    assert f["severity"] == "weakens" and f["plan"] == ["tilt-round"]
    both = found(tmp_path / "b", change=off)
    assert values(both["focal-length-off-prior"])["solved"] == 1000.0
    assert "several-lenses" in both


def _lenses(*cameras) -> dict | None:
    facts_of = SimpleNamespace(sheet={"sfm": {"cameras": list(cameras)}}, given_count=50)
    return next((f for f in findings.focal_lengths(facts_of) if f["id"] == "several-lenses"), None)


def _solved(width=6000, height=4000, images=20, model="OPENCV", **said) -> dict:
    """A camera as `datasheet.sfm.cameras` holds it: what a file does not say is left out."""
    one = model in ("SIMPLE_PINHOLE", "SIMPLE_RADIAL", "RADIAL")
    focal = [3000.0] if one else [3000.0, 3000.0]
    params = [*focal, width / 2, height / 2, 0.0]
    return {"model": model, "params": params, "images": images} | said


def test_a_camera_without_a_focal_length_is_said_so():
    f = _lenses(_solved(images=40), _solved(width=4000, height=3000, images=2, camera="Sony A7"))
    assert [(e["what"], e["value"], e["unit"]) for e in f["evidence"]] == [
        ("unnamed camera", 40, "photographs, focal length not stated"),
        ("Sony A7", 2, "photographs, focal length not stated"),
    ]
    assert "None" not in json.dumps(f)


@pytest.mark.parametrize(
    ("most", "others", "said"),
    [
        (20, [20], True),  # two cameras used half and half
        (37, [3], True),
        (77, [1], False),  # one stray file: a map, another camera
        (76, [1, 1], False),  # two strays of different kinds
        (8, [1], False),
        (5, [4] * 8, True),  # a zoom moved through: no one setting is large
    ],
)
def test_a_second_lens_is_said_when_it_is_a_real_part_of_the_set(most, others, said):
    cameras = [_solved(images=most, camera="A", focal_mm=24.0)]
    cameras += [_solved(images=n, camera="A", focal_mm=25.0 + i) for i, n in enumerate(others)]
    assert (_lenses(*cameras) is not None) is said


@pytest.mark.parametrize("model", ["OPENCV", "SIMPLE_RADIAL"])
def test_a_camera_turned_on_end_is_the_same_lens(model):
    said = {"camera": "Canon R5", "lens": "RF24", "focal_mm": 24.0}
    upright = _solved(4000, 6000, 3, "SIMPLE_RADIAL", **said)
    assert _lenses(_solved(6000, 4000, 20, model, **said), upright) is None
    other = _solved(images=5, **said | {"focal_mm": 35.0})
    f = _lenses(_solved(6000, 4000, 20, model, **said), upright, other)
    assert f["title"] == "The capture holds 2 camera or lens settings."
    assert [(e["value"], e["unit"]) for e in f["evidence"]] == [
        (23, "photographs at 24.0 mm"),
        (5, "photographs at 35.0 mm"),
    ]
    assert f["check"]["now"] == 5 and f["share"] == 0.1


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ({"camera": "A", "lens": "x"}, {"camera": "A", "lens": "y"}),
        ({"camera": "A"}, {"camera": "B"}),
        ({"camera": "A", "body": "1 of 2"}, {"camera": "A", "body": "2 of 2"}),
    ],
)
def test_two_cameras_are_two_lenses(first, second):
    assert _lenses(_solved(6000, 4000, **first), _solved(4000, 6000, **second))


@pytest.mark.parametrize("model", ["OPENCV", "SIMPLE_RADIAL"])
def test_a_camera_the_files_do_not_name_turned_on_end_is_the_same_lens(model):
    assert _lenses(_solved(6000, 4000, model=model), _solved(4000, 6000)) is None


def test_two_unnamed_cameras_of_other_sizes_are_two_lenses():
    assert _lenses(_solved(6000, 4000), _solved(4000, 3000))


def test_another_pixel_size_is_another_lens():
    said = {"camera": "A", "focal_mm": 24.0}
    assert _lenses(_solved(6000, 4000, **said), _solved(6000, 3376, **said))


def _holed(tmp_path, **how) -> dict:
    """An open box seen from inside turning on the spot: the pictures are mostly empty."""
    return found(tmp_path, cameras=outward(), mesh=room(walls=False), points=wall_points(), **how)


def test_missing_surface_without_a_measured_cause_is_thin_and_only_supposed(tmp_path):
    document = analyse(
        write(
            tmp_path / "rec-a",
            cameras=outward(heights=(0.3, 2.0)),
            mesh=walls_with_holes(),
            points=wall_points(),
        )
    )
    f = by_id(checked(document))
    assert "too-few-photographs" not in f
    assert f["thin-coverage"]["severity"] == "weakens"
    guess = f["blank-or-glossy-surfaces"]
    assert guess["kind"] == "hypothesis" and "hypothesis" in guess["title"]


@pytest.mark.parametrize(
    ("cause", "how", "said"),
    [
        ("cameras-at-one-height", {"heights": (1.0, 1.0)}, "cameras at one height"),
        ("photographs-not-placed", {"missing": range(4, 10)}, "a lost stretch"),
    ],
)
def test_a_measured_cause_suppresses_the_hypothesis(tmp_path, cause, how, said):
    cameras = outward(heights=how.get("heights", (0.3, 2.0)))
    change = None
    if missing := how.get("missing"):
        cameras = [c for i, c in enumerate(cameras) if i not in missing]
        change = _without(*missing)
    document = analyse(
        write(
            tmp_path / "rec-a",
            cameras=cameras,
            mesh=walls_with_holes(),
            points=wall_points(),
            change=change,
        )
    )
    f = by_id(checked(document))
    assert cause in f and "blank-or-glossy-surfaces" not in f
    why = {n["what"]: n["why"] for n in document["not_assessed"]}
    assert said in why["blank or glossy surfaces as a cause of holes"]


def test_scattered_losses_do_not_suppress_it(tmp_path):
    cameras = [c for i, c in enumerate(outward(heights=(0.3, 2.0))) if i != 3]
    f = found(
        tmp_path,
        cameras=cameras,
        mesh=walls_with_holes(),
        points=wall_points(),
        change=_without(3),
    )
    assert "photographs-not-placed" in f and "blank-or-glossy-surfaces" in f


def test_the_suppression_table_names_findings_that_exist():
    assert set(findings.SUPPRESSED_BY) == {"blank-or-glossy-surfaces", "grey-dark-parts"}
    assert set(findings.SUPPRESSED_BY["grey-dark-parts"]) == {"shot-in-dim-light"}
    assert set(findings.SUPPRESSED_BY["blank-or-glossy-surfaces"]) == {
        "too-few-photographs",
        "large-steps",
        "cameras-at-one-height",
        "photographs-not-placed",
        "photographs-not-confirmed",
    }


def test_no_guess_at_the_cause_when_the_photographs_are_blurred(tmp_path):
    def blur(sheet):
        sheet["sfm"]["measures"] = measures(at={i: {"sharpness": 20.0} for i in range(8)})

    f = found(
        tmp_path,
        cameras=outward(heights=(0.3, 2.0)),
        mesh=walls_with_holes(),
        points=wall_points(),
        change=blur,
    )
    assert "thin-coverage" in f and "blank-or-glossy-surfaces" not in f


def _six(sheet):
    cameras = [name(i) for i in range(0, 24, 4)]
    sheet["registration"] = {"photos": 6, "registered": 6, "pieces": 1}
    sheet["inputs"]["photos"] = [{"run_id": RUN, "photo_id": p} for p in cameras]


def test_too_few_photographs_needs_missing_surface_and_thin_views(tmp_path):
    cameras = [c for i, c in enumerate(outward()) if i % 4 == 0]
    f = found(
        tmp_path / "a", cameras=cameras, mesh=walls_with_holes(), points=wall_points(), change=_six
    )
    few = f["too-few-photographs"]
    said = values(few)
    assert few["severity"] == "weakens" and len(few["photographs"]) == 6
    assert said["thinly seen: surface seen by fewer than 3"] > 0.1
    assert said["share with surface, median"] < 0.75 and said["open boundaries"] > 0
    median = said["cameras that see a point of the surface, median"]
    more = [e for e in few["evidence"] if e["what"] == "photographs to add, at least"]
    assert [e["value"] for e in more] == ([math.ceil(6 * (9 / median - 1))] if median else [])
    assert all(e["estimate"] and "guessed target" in e["basis"] for e in more)
    assert few["title"] == "Too few photographs for the size of the place."
    # Thinly seen, and nothing missing: not said.
    whole = found(tmp_path / "b", cameras=cameras, points=wall_points(), change=_six)
    assert "too-few-photographs" not in whole


def test_round_a_subject_the_background_is_not_asked_about(tmp_path):
    document = analyse(write(tmp_path / "rec-a", mesh=room(walls=False)))
    assert "thin-coverage" not in by_id(document)
    assert document["state"]["covered_share_median"]["value"] < 0.75
    assert document["state"]["subject_covered_share_median"]["value"] > 0.9


def test_a_hole_in_the_subject_is_found(tmp_path):
    holed = room(walls=False)
    centres = holed.triangles_center
    holed.update_faces(~((np.abs(centres[:, 0]) > 0.45) & (np.abs(centres[:, 2]) < 0.45)))
    f = found(tmp_path, mesh=holed)["thin-coverage"]
    assert f["title"] == "The subject itself has holes."


def test_a_subject_that_cannot_be_told_apart_is_said_so(tmp_path, monkeypatch):
    monkeypatch.setattr(facts, "subject_covered", lambda *_: None)
    document = analyse(write(tmp_path / "rec-a", mesh=room(walls=False)))
    assert "thin-coverage" not in by_id(document)
    assert "coverage of the subject" in [n["what"] for n in document["not_assessed"]]


def test_points_off_the_mesh(tmp_path):
    away = box_points()
    away[:400] += [0, 0, 1.5]
    f = found(tmp_path, points=away)["mesh-misses-points"]
    share = next(v for k, v in values(f).items() if k.startswith("sparse points over"))
    assert share == pytest.approx(400 / 1200, abs=0.02)
    assert f["where"]["positions"][0][2] > 1


@pytest.mark.parametrize(
    ("state", "fid", "severity"),
    [("arbitrary", "size-unknown", "limit"), ("metric-from-priors", "size-not-checked", "limit")],
)
def test_the_size(tmp_path, state, fid, severity):
    f = found(tmp_path, change=lambda s: s.update(scale={"state": state}))[fid]
    assert f["severity"] == severity and "set-distance" in f["plan"]


def _gap(gid, kind, level, taken):
    return {
        "id": gid,
        "kind": kind,
        "scope": "region",
        "status": {"state": "open"},
        "severity": {"level": level},
        "region": {"centre": [1.0, 2.0, 3.0]},
        "evidence": {"runs": [RUN], "photos": [name(0), name(1), name(2)]},
        "text": {"where": f"1 m from where {taken} was taken", "instruction": "Take 2 more."},
    }


def _preview(tmp_path, gaps, held=()):
    folder = tmp_path / "rec-preview"
    folder.mkdir(parents=True)
    body = {"runs": [RUN], "frame": {"name": "model"}, "gaps": gaps, "left_out": {"far": 4}}
    (folder / "gaps.json").write_text(json.dumps(body))
    (folder / "preview.json").write_text(json.dumps({"held": list(held), "cameras": []}))


@pytest.mark.parametrize("kept_place", [True, False])
def test_the_previews_gaps_are_counted_and_are_no_finding(tmp_path, kept_place):
    air = _gap("gap-1", "far", "minor", name(1))
    air["region"] = {"centre": [0.0, 0.0, 1.5], "radius": 0.2}
    filled = _gap("gap-2", "few_photos", "minor", name(0))
    filled["region"] = {"centre": [0.5, 0.0, 0.0], "radius": 0.2}  # on the box's side
    if kept_place:
        for gap in (air, filled):
            gap["place"] = {"from": {"photo_id": name(0), "run_id": RUN, "distance_m": 1.0}}
    _preview(tmp_path, [air, filled])
    document = analyse(write(tmp_path / "rec-a"))
    assert not [f for f in document["findings"] if "gap" in f["id"]]
    why = {n["what"]: n["why"] for n in document["not_assessed"]}
    said = why["the places the live preview marked to shoot again"]
    # Two listed and four left out; one of the two lies on the box.
    assert "marked 6 places; 2 could be checked" in said and "1 has surface now" in said


def test_a_phone_pass_speaks_of_confirmation_not_placement(tmp_path):
    held = [{"run_id": RUN, "photo_id": name(i), "reason": "too_few_tracks"} for i in (20, 21, 22)]
    _preview(tmp_path, [], held)

    def phone(sheet):
        sheet["mesh"] = {"poses": "prior", "depth_maps": 24, "unit": "m"}
        sheet["registration"] = {"photos": 24, "registered": 21}

    f = found(tmp_path, change=phone)
    assert "photographs-not-placed" not in f
    said = f["photographs-not-confirmed"]
    assert said["severity"] == "weakens"
    assert ids(said["photographs"]) == [name(20), name(21), name(22)]
    assert values(said)["photographs with: too few points shared with the others"] == 3


def test_cost_comes_only_from_a_scorecard(tmp_path):
    rec = write(tmp_path / "rec-a")
    stages = [
        {"stage": "mesh/openmvs", "seconds": 900, "peak_memory_gb": 11.0},
        {"stage": "sfm/colmap", "seconds": 100, "peak_memory_gb": 3.0},
    ]
    card = {
        "ruler_version": RULER_VERSION,
        "measured": {"reconstruction": "rec-abc"},
        "cost": {"stages": stages, "total_seconds": 1000},
    }
    (tmp_path / "card.json").write_text(json.dumps(card))
    f = by_id(analyse(rec, scorecard=tmp_path / "card.json"))["one-step-dominates-time"]
    assert values(f)["share of all steps"] == 0.9 and values(f)["peak memory"] == 11.0

    card["measured"]["reconstruction"] = "rec-other"
    (tmp_path / "card.json").write_text(json.dumps(card))
    other = analyse(rec, scorecard=tmp_path / "card.json")
    assert "one-step-dominates-time" not in by_id(other)
    assert "the scorecard's figures" in [n["what"] for n in other["not_assessed"]]


def _runs(tmp_path, change, block=16) -> Path:
    """24 sharp photographs of blocks that move from one to the next; `change` edits some."""
    images = tmp_path / "runs" / RUN / "images"
    images.mkdir(parents=True)
    rng = np.random.default_rng(0)
    for i in range(24):
        blocks = rng.integers(20, 230, (480 // block, 640 // block, 1), np.uint8).repeat(3, axis=2)
        picture = Image.fromarray(blocks).resize((640, 480), Image.Resampling.NEAREST)
        change(i, picture).save(images / name(i))
    said = [{"file": f"images/{name(i)}", "index": i} for i in range(24)]
    (tmp_path / "runs" / RUN / "images.json").write_text(json.dumps({"images": said}))
    return tmp_path / "runs"


def _looked(tmp_path, change, block=16, cameras=None) -> dict:
    runs = _runs(tmp_path, change, block)
    rec = write(tmp_path / "rec-a", cameras=cameras, change=lambda s: s["sfm"].pop("measures"))
    return by_id(analyse(rec, runs_dir=runs))


def _finger(picture: Image.Image) -> Image.Image:
    blob = Image.new("L", picture.size)
    ImageDraw.Draw(blob).ellipse((470, -130, 800, 180), fill=255)
    skin = Image.new("RGB", picture.size, (196, 140, 112))
    return Image.composite(skin, picture, blob.filter(ImageFilter.GaussianBlur(8)))


def test_a_blob_in_a_corner_of_three_frames_in_a_row_is_a_covered_lens(tmp_path):
    # Large blocks: the rim of the patch is judged by what lies round it, so a busy background
    # hides a soft rim (a limit of the measure).
    f = _looked(tmp_path, lambda i, p: _finger(p) if i in (6, 7, 8) else p, block=80)
    covered = f["lens-partly-covered"]
    assert not any(c.isdigit() for c in covered["title"])
    assert ids(covered["photographs"]) == [name(6), name(7), name(8)]
    assert covered["evidence"][1]["what"].startswith("top right corner")


def test_two_frames_or_scattered_ones_are_not(tmp_path):
    f = _looked(tmp_path, lambda i, p: _finger(p) if i in (6, 7, 12, 18) else p, block=80)
    assert "lens-partly-covered" not in f


def _veil(picture: Image.Image) -> Image.Image:
    return Image.blend(picture, Image.new("RGB", picture.size, (215, 215, 215)), 0.4)


def test_lifted_dark_parts_are_said_as_measured_and_the_cause_as_a_hypothesis(tmp_path):
    f = _looked(
        tmp_path,
        lambda i, p: _veil(p) if 10 <= i < 15 else p,
        cameras=ring(arc=20, heights=(1.0, 1.0)),
    )
    said = f["grey-dark-parts"]
    assert said["kind"] == "hypothesis"
    assert said["title"] == "The dark parts of these photographs are grey."
    assert ids(said["photographs"]) == [name(i) for i in range(10, 15)]
    causes = {k: v for k, v in values(said).items() if k.startswith("cause:")}
    assert len(causes) == 5
    assert causes["cause: dim light and a high ISO"].startswith("cannot be tested")
    assert causes["cause: a smudged lens"].startswith("not favoured")
    # The camera hardly turned, so nothing tells the lens from the scene: no "wipe the lens".
    assert "wipe-lens" not in said["plan"]
    assert "blurred-photographs" not in f and "lens-partly-covered" not in f


def test_a_veil_that_stays_while_the_camera_turns_favours_a_smudge(tmp_path):
    said = _looked(tmp_path, lambda i, p: _veil(p) if 10 <= i < 15 else p)["grey-dark-parts"]
    assert values(said)["cause: a smudged lens"].startswith("favoured")
    assert "wipe-lens" in said["plan"]


def test_a_smeared_photograph_is_said_to_have_moved(tmp_path):
    def smear(i, picture):
        if i != 4:
            return picture
        pixels = np.asarray(picture).astype(np.float32)
        smeared = sum(np.roll(pixels, shift, axis=1) for shift in range(15)) / 15
        return Image.fromarray(smeared.astype(np.uint8))

    f = _looked(tmp_path, smear)["blurred-photographs"]
    cause = next(k for k in values(f) if k.startswith("most likely"))
    assert "movement" in cause and values(f)[cause] == name(4)
    marked = [e["what"] for e in f["evidence"] if e.get("guessed_cause")]
    assert marked == [k for k in values(f) if k.startswith("most likely")]


def test_a_soft_photograph_with_no_direction_is_left_open(tmp_path):
    f = _looked(tmp_path, lambda i, p: p.filter(ImageFilter.GaussianBlur(2.5)) if i == 4 else p)[
        "blurred-photographs"
    ]
    assert any("cannot tell" in k for k in values(f))


def test_files_without_a_camera_name_that_solved_as_the_named_lens_are_that_lens():
    """Four of forty photographs of one Sony had lost their EXIF, and the block led with "use one
    lens": same size, and a solved focal length within half a percent of the named ones."""
    named = _solved(3200, 2134, 36, camera="SONY ILCE-7RM2", lens="Batis 25", focal_mm=25.0)
    unnamed = _solved(3200, 2134, 4, "SIMPLE_RADIAL")
    assert _lenses(named, unnamed) is None
    zoomed = unnamed | {"params": [3600.0, 1600.0, 1067.0, 0.0]}
    assert _lenses(named, zoomed)
