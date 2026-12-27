"""Each finding: it fires on the planted condition, with its evidence and photographs, and the
clean set says nothing."""

import json
import math
from pathlib import Path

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
    write,
)
from PIL import Image, ImageDraw, ImageFilter

from recon.coach.actions import ACTIONS
from recon.project.library import REJECTED_REASON
from recon.ruler import RULER_VERSION, complete

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def small_pictures(monkeypatch):
    monkeypatch.setattr(complete, "LONG_SIDE", 64)


def found(tmp_path, **how) -> dict:
    document = analyse(write(tmp_path / "rec-a", **how))
    for f in document["findings"]:
        assert f["evidence"] and all(e["source"] for e in f["evidence"])
        assert set(f["actions"]) <= set(ACTIONS)
        assert set(f["actions"]) <= set(document["actions"])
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
    assert f["actions"][0] == "retake-stretch"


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
    f = found(tmp_path, cameras=cameras)["large-steps"]
    assert ids(f["photographs"]) == [name(6), name(7), name(8)]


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
    assert f["severity"] == "weakens" and f["actions"] == ["tilt-round"]
    both = found(tmp_path / "b", change=off)
    assert values(both["focal-length-off-prior"])["solved"] == 1000.0
    assert "several-lenses" in both


def test_a_room_left_open_is_thin_and_the_cause_is_only_supposed(tmp_path):
    f = found(tmp_path, cameras=outward(), mesh=room(walls=False), points=wall_points())
    thin = f["thin-coverage"]
    assert thin["severity"] == "weakens" and len(thin["photographs"]) == 24
    guess = f["blank-or-glossy-surfaces"]
    assert guess["severity"] == "note" and "hypothesis" in guess["title"]


def test_no_guess_at_the_cause_when_the_photographs_are_blurred(tmp_path):
    def blur(sheet):
        sheet["sfm"]["measures"] = measures(at={i: {"sharpness": 20.0} for i in range(8)})

    f = found(
        tmp_path, cameras=outward(), mesh=room(walls=False), points=wall_points(), change=blur
    )
    assert "thin-coverage" in f and "blank-or-glossy-surfaces" not in f


def test_around_a_subject_the_background_makes_thin_coverage_a_note(tmp_path):
    f = found(tmp_path, mesh=room(walls=False))["thin-coverage"]
    assert f["severity"] == "note"


def test_points_off_the_mesh(tmp_path):
    away = box_points()
    away[:400] += [0, 0, 1.5]
    f = found(tmp_path, points=away)["mesh-misses-points"]
    share = next(v for k, v in values(f).items() if k.startswith("sparse points over"))
    assert share == pytest.approx(400 / 1200, abs=0.02)
    assert f["where"]["positions"][0][2] > 1


@pytest.mark.parametrize(
    ("state", "fid", "severity"),
    [("arbitrary", "size-unknown", "weakens"), ("metric-from-priors", "size-not-checked", "note")],
)
def test_the_size(tmp_path, state, fid, severity):
    f = found(tmp_path, change=lambda s: s.update(scale={"state": state}))[fid]
    assert f["severity"] == severity and "set-distance" in f["actions"]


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


def test_the_preview_gaps_are_one_finding_and_said_to_be_the_previews(tmp_path):
    air = _gap("gap-1", "far", "minor", name(1))
    air["region"] = {"centre": [0.0, 0.0, 1.5], "radius": 0.2}
    filled = _gap("gap-2", "few_photos", "minor", name(0))
    filled["region"] = {"centre": [0.5, 0.0, 0.0], "radius": 0.2}  # on the box's side
    _preview(tmp_path, [air, filled])
    f = found(tmp_path)["preview-gaps"]
    said = values(f)
    assert "live preview, not this pass" in f["title"]
    assert said["open places in the preview"] == 6  # two listed, four left out
    assert said["of the listed ones, checked against the finished mesh"] == 2
    assert said["closed by the full pass"] == 1
    assert said["still open or not checked"] == 5
    assert ids(f["photographs"]) == [name(1)]
    assert f["where"]["positions"] == [[0.0, 0.0, 1.5]]
    assert f["actions"] == ["shoot-at-gaps"] and f["severity"] == "note"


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


def test_too_few_photographs_says_how_many_more(tmp_path):
    cameras = [c for i, c in enumerate(outward()) if i % 4 == 0]

    def fewer(sheet):
        sheet["registration"] = {"photos": 6, "registered": 6, "pieces": 1}
        sheet["inputs"]["photos"] = [{"run_id": RUN, "photo_id": c["photo_id"]} for c in cameras]

    f = found(tmp_path, cameras=cameras, change=fewer, points=wall_points())
    few = f["too-few-photographs"]
    said = values(few)
    assert few["severity"] == "weakens" and len(few["photographs"]) == 6
    assert said["surface seen by fewer than 3"] > 0.1
    median = said["cameras that see a point of the surface, median"]
    more = said.get("photographs to add, at least (estimate)")
    assert more == (math.ceil(6 * (9 / median - 1)) if median else None)
    assert next(iter(f)) == "too-few-photographs"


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


def _looked(tmp_path, change, block=16) -> dict:
    runs = _runs(tmp_path, change, block)
    rec = write(tmp_path / "rec-a", change=lambda s: s["sfm"].pop("measures"))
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
    assert ids(covered["photographs"]) == [name(6), name(7), name(8)]
    assert covered["evidence"][0]["what"].startswith("top right corner")


def test_two_frames_or_scattered_ones_are_not(tmp_path):
    f = _looked(tmp_path, lambda i, p: _finger(p) if i in (6, 7, 12, 18) else p, block=80)
    assert "lens-partly-covered" not in f


def test_a_veil_over_a_stretch(tmp_path):
    def veil(i, picture):
        return Image.blend(picture, Image.new("RGB", picture.size, (215, 215, 215)), 0.4)

    f = _looked(tmp_path, lambda i, p: veil(i, p) if 10 <= i < 15 else p)
    said = f["veiled-photographs"]
    assert ids(said["photographs"]) == [name(i) for i in range(10, 15)]
    assert said["actions"] == ["wipe-lens"] and "cannot tell" in said["because"]
    assert "blurred-photographs" not in f and "lens-partly-covered" not in f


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


def test_a_soft_photograph_with_no_direction_is_left_open(tmp_path):
    f = _looked(tmp_path, lambda i, p: p.filter(ImageFilter.GaussianBlur(2.5)) if i == 4 else p)[
        "blurred-photographs"
    ]
    assert any("cannot tell" in k for k in values(f))
