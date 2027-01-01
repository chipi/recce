"""Precise positions in the camera solve (recon.sfm_precise, ADR-0061), on made flights whose
ground is known."""

import json
import re
import shutil

import numpy as np
import pycolmap
import pytest
from flight_scenes import HEIGHT, WIDTH, database, ground_error, nadir
from PIL import Image
from sfm_synthetic import model, orbit

from recon import sfm, sfm_checks, sfm_matching, sfm_precise
from recon.stages import STAGES, datasheet

# A lens the solved model can follow: what is left is the noise.
SOUND = {"lens": (-0.04, 0.02, 0.0, 0.0, 0.0), "centre": (0.0, 0.0), "mapped_focal": 1.0}


@pytest.fixture(scope="module")
def bent():
    """112 photographs straight down from 100 m over 390 by 385 m, solved into a dome."""
    return nadir()


def _straighten(flight, positions, focal="undetermined"):
    """The made solves let the focal length run, which is what `undetermined` says of it."""
    return sfm_precise.straighten(flight.rec, positions, 4, focal_state=focal)


def _split(flight, offset, first=56):
    """`offset` metres added to every position from the `first` on."""
    return (np.arange(len(flight.centres)) >= first)[:, None] * np.array(offset, float)


def test_precise_positions_straighten_a_bent_model(bent):
    shape_before, height_before = ground_error(bent, bent.rec)
    assert shape_before > 1.0 and abs(height_before) > 2.0

    rec, said, adjusted = _straighten(bent, bent.positions())

    shape, height = ground_error(bent, rec)
    assert said["applied"] and len(adjusted) == 112 and not said["focal_held"]
    assert said["used"] == 90 and said["checked"] == 22
    assert shape < 0.1 and abs(height) < 0.3
    assert said["before_m"] > 0.8 and said["after_m"] < 0.1
    assert sfm_precise.statement(said) == (
        "The drone's precise GPS straightened the model: cameras it did not use are 5 cm off,"
        " before 1.2 m."
    )


def test_positions_not_said_to_be_precise_change_nothing(bent):
    rec, said, adjusted = _straighten(bent, bent.positions(precise=False))

    assert rec is bent.rec and said == {} and adjusted is None
    assert sfm_precise.statement(said) is None


@pytest.mark.parametrize("noise", [2.0, 0.3])
def test_a_file_that_claims_a_precision_it_does_not_have_bends_nothing(bent, noise):
    rec, said, adjusted = _straighten(bent, bent.positions(noise=(noise,) * 3))

    assert rec is bent.rec and not said["applied"] and adjusted is None
    assert "was left aside" in sfm_precise.statement(said)


@pytest.mark.parametrize(("count", "by"), [(1, 5.0), (5, 2.0), (3, 0.5)])
def test_wrong_positions_are_left_out_and_named(bent, count, by):
    wrong = np.random.default_rng(3).choice(112, count, replace=False)
    shift = np.zeros((112, 3))
    shift[wrong, 0] = by

    rec, said, _ = _straighten(bent, bent.positions(shift=shift))

    assert said["applied"] and ground_error(bent, rec)[0] < 0.1
    # A wrong one that was held back is not named: the trial does not choose its judges.
    held = set(HELD) & set(wrong.tolist())
    assert set(said["left_out"]) <= {bent.names[i] for i in set(wrong.tolist()) - held}
    assert len(said["left_out"]) >= count - 1 - len(held)


def test_only_precise_photographs_enter_a_mixed_set(bent):
    positions = bent.positions()
    plain = set(bent.names[::3])
    for name in plain:
        del positions[name]["std_m"]
        positions[name]["east"] += 40.0

    rec, said, adjusted = _straighten(bent, positions)

    assert said["applied"] and said["precise"] == said["used"] + said["checked"] == 112 - len(plain)
    assert not set(adjusted) & plain
    assert ground_error(bent, rec)[0] < 0.1


def test_too_few_precise_positions_leave_the_model_and_say_so(bent):
    positions = bent.positions(precise=False)
    for name in bent.names[:19]:
        positions[name]["std_m"] = [0.015, 0.015, 0.03]

    rec, said, _ = _straighten(bent, positions)

    assert rec is bent.rec and said["why"] == "it takes 20 photographs with a precise position"


def test_a_jump_of_a_smaller_flight_leaves_that_flight_out(bent):
    rec, said, _ = _straighten(bent, bent.positions(shift=_split(bent, (0, 0, 58), 84)))

    assert said["applied"] and said["left_out"] == bent.names[84:]
    assert ground_error(bent, rec)[0] < 0.1


@pytest.mark.parametrize("offset", [(0, 0, 58), (1.0, 0, 0)])
def test_a_jump_between_equal_halves_is_not_bent_into_the_model(bent, offset):
    rec, said, _ = _straighten(bent, bent.positions(shift=_split(bent, offset)))

    assert rec is bent.rec and not said["applied"]


@pytest.mark.parametrize("offset", [(0.3, 0, 0), (0, 0, 0.3)])
def test_a_small_drift_between_flights_costs_little(offset):
    sound = nadir(**SOUND)
    before = ground_error(sound, sound.rec)[0]

    rec, said, _ = _straighten(sound, sound.positions(shift=_split(sound, offset)))

    assert said["applied"] and ground_error(sound, rec)[0] < min(before, 0.15)


def test_straight_down_from_exactly_one_height_the_focal_length_is_held():
    flat = nadir(jitter=0.0, mapped_focal=1.03, hold_focal=True, lens=SOUND["lens"])

    rec, said, _ = _straighten(flat, flat.positions())

    shape, height = ground_error(flat, rec)
    assert said["applied"] and said["focal_held"] and shape < 0.2
    # The shape is right and the ground is off by the focal length's error times the height.
    assert 2.0 < abs(height) < 4.0


def test_a_model_that_already_agrees_is_left(bent):
    first, _, _ = _straighten(bent, bent.positions())

    again, said, _ = sfm_precise.straighten(first, bent.positions(), 4, focal_state="undetermined")

    assert again is first and said["why"] == "the cameras already agree with them"
    assert sfm_precise.statement(said).startswith("The cameras already agreed")


def test_the_height_doubt_is_said():
    said = {"applied": True, "after_m": 0.06, "before_m": 0.39, "height_m": 0.7, "left_out": []}

    held = sfm_precise.statement(said | {"focal_held": True})
    free = sfm_precise.statement(said | {"focal_held": False})

    assert "cameras it did not use are 6 cm off, before 39 cm." in held
    assert "The focal length was kept" in held and "70 cm of height" in held
    assert "may be off by 70 cm or more" in free


# the warning for a flight that may be bent


def _upright(rec):
    copy = pycolmap.Reconstruction(rec)
    upright = sfm._make_upright(copy)
    return copy, upright


@pytest.mark.parametrize("tilt", [0.0, 10.0])
def test_a_flight_straight_down_from_one_height_may_be_bent(tilt):
    rec, upright = _upright(nadir(tilt=tilt, **SOUND).rec)

    assert upright["determined"] and sfm_checks.straight_down(rec) is not None
    assert sfm._said_of_positions(rec, {}, upright, metric=False) == {"bend_risk": True}


@pytest.mark.parametrize("kind", ["oblique", "heights", "round the subject", "wall"])
def test_other_captures_are_not_warned(kind):
    if kind == "oblique":
        rec = nadir(tilt=30.0, **SOUND).rec
    elif kind == "heights":
        rec = nadir(wave=15.0, **SOUND).rec
    elif kind == "round the subject":
        poses, points = orbit(40)
        rec = model([(poses, points)], [(0.0, 0.0)])
    else:
        # A walk along a wall: the flight's cameras and ground, stood on edge.
        rec, _ = _upright(nadir(**SOUND).rec)
        rec.transform(
            pycolmap.Sim3d(1.0, pycolmap.Rotation3d(np.array([np.pi / 2, 0, 0])), [0] * 3)
        )
        assert sfm_checks.straight_down(rec) is None
        return
    rec, upright = _upright(rec)

    assert sfm._said_of_positions(rec, {}, upright, metric=False) == {}


def test_no_warning_where_the_solve_was_straightened(bent):
    rec, said, _ = _straighten(bent, bent.positions())
    rec, upright = _upright(rec)

    found = sfm._said_of_positions(rec, said, upright, metric=True)

    assert "bend_risk" not in found and found["positions"]["height_m"] == pytest.approx(
        0.01 * sfm_checks.straight_down(rec)
    )


# a pass with a kept matching database, the path a node takes


class _Held:
    """A node's store holding one matching database (recon.sfm_matching.Kept)."""

    def __init__(self, path, matched):
        self.path, self.matched, self.used = path, matched, False

    def take(self, key, into):
        shutil.copyfile(self.path, into)
        return self.matched

    def reused(self):
        self.used = True


@pytest.fixture(scope="module")
def flown(tmp_path_factory):
    folder = tmp_path_factory.mktemp("flown")
    flight = nadir(rows=4, columns=10, points=1500)
    pairs = database(folder / "kept.db", flight)
    images = []
    for name in flight.names:
        Image.new("RGB", (WIDTH, HEIGHT), (90, 90, 90)).save(folder / name)
        images.append(folder / name)
    return flight, folder / "kept.db", pairs, images


def test_a_pass_on_a_kept_database_places_the_model_by_the_precise_positions(flown, tmp_path):
    flight, db, pairs, images = flown
    said = sfm._matching_options(db, 1, sfm.compute.current(), None, None)[1]
    positions = flight.positions()
    runs = {}
    for name, on in (("with", True), ("without", False)):
        kept = _Held(db, {"mode": "exhaustive", "pairs": pairs, "threads": 1} | said)
        stats = sfm.build_from_images(
            images, tmp_path / name, threads=1, positions=positions, kept=kept,
            precise_positions=on, check_placing=False,
        )  # fmt: skip
        assert kept.used and stats["matching"]["database"] == "reused"
        runs[name] = stats

    stats = runs["with"]
    assert stats["positions"]["applied"] and stats["positions"]["used"] == 32
    assert stats["positions"]["statement"].startswith("The drone's precise GPS straightened")
    assert stats["gps"]["precise"] and stats["gps"]["uncertainty_rel"] < 0.001
    assert "bend_risk" not in stats
    assert "positions" not in runs["without"] and runs["without"]["bend_risk"]
    for name in ("with", "without"):
        rec = pycolmap.Reconstruction(tmp_path / name / "sparse" / "0")
        offset = np.array(runs[name]["gps"]["offset_m"])
        off = [
            np.linalg.norm(im.projection_center() + offset - flight.centres[int(im.name[:6])])
            for im in rec.images.values()
        ]
        rms = float(np.sqrt(np.mean(np.square(off))))
        runs[name] = rms
    assert runs["with"] < 0.1 < runs["without"]


def test_the_stage_as_a_node_runs_it_uses_the_precise_positions(flown, tmp_path, monkeypatch):
    """sfm/colmap from its inputs, on the database the node kept, and the datasheet after it."""
    flight, db, pairs, images = flown
    said = sfm._matching_options(db, 1, sfm.compute.current(), None, None)[1]
    kept = _Held(db, {"mode": "exhaustive", "pairs": pairs, "threads": 1} | said)
    monkeypatch.setattr(sfm_matching.Kept, "of", classmethod(lambda cls, workdir: kept))
    inputs = {f"image/run-1/{p.name}": p for p in images}
    listed = [{"run_id": "run-1", "photo_id": name} | at for name, at in flight.positions().items()]
    (tmp_path / "positions").write_text(json.dumps({"photos": listed}))
    (tmp_path / "preview").write_text(json.dumps({"working": {"depth": False}}))
    inputs |= {"positions": tmp_path / "positions", "preview": tmp_path / "preview"}
    (tmp_path / "out").mkdir()

    out = STAGES["sfm/colmap"].fn(inputs, {}, tmp_path / "out")

    stats = json.loads(out["sfm_stats"].read_text())
    assert kept.used and stats["positions"]["applied"] and stats["positions"]["left_out"] == []
    (tmp_path / "sheet").mkdir()
    sheet = STAGES["datasheet/full"].fn(
        {"sfm_stats": out["sfm_stats"], "preview": inputs["preview"]}, {}, tmp_path / "sheet"
    )
    limits = json.loads(sheet["datasheet"].read_text())["limits"]
    assert stats["positions"]["statement"] in limits and datasheet.BEND_RISK not in limits


# what the independent review found (2027-01-01)

HELD = range(2, 112, 5)  # every fifth position, from the third


def _sound_solve():
    flight = nadir(**SOUND)
    first, _, _ = _straighten(flight, flight.positions())
    return flight, first


def test_a_model_that_agrees_is_not_warned_of_and_is_placed_by_the_precise_positions():
    flight, first = _sound_solve()
    positions = flight.positions()

    again, said, adjusted = sfm_precise.straighten(first, positions, 4, focal_state="undetermined")

    assert again is first and said["why"] == sfm_precise.AGREES
    assert adjusted is not None and len(adjusted) == 112
    turned, upright = _upright(again)
    found = sfm._said_of_positions(turned, dict(said), upright, metric=True)
    assert "bend_risk" not in found
    # Agreeing cameras say nothing of the ground's height, so that is still said.
    assert "how high the ground is" in found["positions"]["statement"].lower()


def test_the_trial_cannot_choose_the_cameras_that_judge_it(bent):
    # Four held-back positions of one corner disagree with what the others make of it.
    corner = [bent.names[i] for i in (2, 7, 12, 17)]
    shift = np.zeros((112, 3))
    shift[[2, 7, 12, 17], 2] = 1.5

    rec, said, _ = _straighten(bent, bent.positions(shift=shift))

    assert rec is bent.rec and not said["applied"]
    assert not set(said.get("left_out", [])) & set(corner)


def test_the_model_a_person_gets_is_the_one_judged_and_owes_nothing_to_the_held_back(bent):
    positions = bent.positions()
    moved = bent.positions()
    for i in HELD:
        moved[bent.names[i]]["east"] += 0.1

    first, said, _ = _straighten(bent, positions)
    second, _, _ = _straighten(bent, moved)

    ids = sorted(first.reg_image_ids())
    a = np.array([first.image(i).projection_center() for i in ids])
    b = np.array([second.image(i).projection_center() for i in ids])
    np.testing.assert_allclose(a, b, atol=2e-3)
    held = [bent.names[i] for i in HELD]
    at = np.array([[positions[n][k] for k in ("east", "north", "up")] for n in held])
    off = np.sort(np.linalg.norm(a[list(HELD)] - at, axis=1))
    kept = off[: len(off) - int(sfm_precise.TRIM * len(off))]
    assert said["checked"] == len(held)
    assert said["after_m"] == pytest.approx(float(np.sqrt(np.mean(kept**2))), rel=0.02)
    assert said["used"] == 112 - len(held)


def test_the_places_residual_is_measured_where_the_solve_did_not_look(bent):
    positions = bent.positions()
    rec, _, adjusted = _straighten(bent, positions)
    rec, upright = _upright(rec)

    found, _ = sfm._place_by_gps(rec, adjusted, upright, precise=True)

    assert found["checked"] == len(HELD) and found["used"] == 112 - len(HELD)
    assert "the solve did not use" in found["statement"]
    # Centimetres of noise, as the positions have: not the fit to its own constraints.
    assert found["residual_m"]["horizontal"]["median"] > 0.01


def test_an_adjustment_that_cannot_align_is_said_and_not_taken_for_a_trial(bent):
    rec = pycolmap.Reconstruction(bent.rec)
    draw = np.random.default_rng(0)
    priors = {
        i: (bent.centres[i - 1] + draw.normal(0, 200, 3), np.full(3, 0.01))
        for i in rec.reg_image_ids()
    }

    with pytest.raises(sfm_precise._RefusedError, match="could not be computed"):
        sfm_precise._adjust(rec, priors, {1}, 4, False, False)


def test_the_height_doubt_is_in_metres_only_where_the_model_is(bent):
    rec, said, _ = _straighten(bent, bent.positions())
    rec, upright = _upright(rec)

    found = sfm._said_of_positions(rec, dict(said), upright, metric=False)

    assert "height_m" not in found["positions"]


@pytest.mark.parametrize(
    "why",
    ["TOO_FEW", "UNFIT", "TOO_MANY", "LINE", "FAR", "NOT_BETTER", "SHAPE", "WORSE", "LENS"],
)
def test_what_is_said_of_a_refusal_is_plain(why):
    text = sfm_precise.statement({"applied": False, "why": getattr(sfm_precise, why)})

    assert "behind the cameras" not in text
    assert len(re.findall(r"\b(?:not|no)\b", text)) <= 1, text


# a few strips straight down, bent by metres (the trial on part of a real flight, 2027-01-01)


@pytest.fixture(scope="module")
def strips():
    """90 photographs in three strips 45 m apart, the lens distortion wrong in the solve and the
    focal length the file's: a dome of metres, every position good."""
    return nadir(
        rows=3, columns=30, spacing=(13.0, 45.0), relief=1.0, jitter=0.3,
        mapped_k1=0.02, mapped_focal=1.0, hold_focal=True,
    )  # fmt: skip


def _focal(rec):
    return rec.cameras[1].params[0]


def test_a_bent_model_of_few_strips_loses_no_good_position(strips):
    assert ground_error(strips, strips.rec)[0] > 4.0

    rec, said, adjusted = _straighten(strips, strips.positions(), "from-prior")

    assert said["applied"] and said["left_out"] == [] and said["focal_held"]
    assert _focal(rec) == _focal(strips.rec) and ground_error(strips, rec)[0] < 0.1
    rec, upright = _upright(rec)
    placed, _ = sfm._place_by_gps(rec, adjusted, upright, precise=True)
    assert placed["usable"] and placed["left_out"] == []


@pytest.mark.parametrize("by", [2.0, 5.0])
def test_wrong_positions_in_a_bent_model_of_few_strips_are_still_found(strips, by):
    wrong = [8, 31, 55, 76]  # none held back
    shift = np.zeros((90, 3))
    shift[wrong, 0] = by

    rec, said, _ = _straighten(strips, strips.positions(shift=shift), "from-prior")

    assert said["applied"] and said["left_out"] == [strips.names[i] for i in wrong]
    assert ground_error(strips, rec)[0] < 0.1


def test_many_wrong_positions_in_a_bent_model_are_refused(strips):
    wrong = np.random.default_rng(3).choice(90, 30, replace=False)
    shift = np.zeros((90, 3))
    shift[wrong] = np.random.default_rng(4).normal(0, 8, (30, 3))

    rec, said, _ = _straighten(strips, strips.positions(shift=shift), "from-prior")

    assert rec is strips.rec and not said["applied"]


def test_a_determined_focal_length_moved_too_far_is_tried_again_held():
    # Seen straight down from exactly one height, a freed focal length runs off.
    flat = nadir(jitter=0.0, mapped_focal=1.0, hold_focal=True, lens=SOUND["lens"])

    rec, said, _ = _straighten(flat, flat.positions(), "determined")

    assert said["applied"] and said["focal_held"] and _focal(rec) == _focal(flat.rec)


def test_a_determined_focal_length_that_barely_moves_is_freed():
    flight = nadir(tilt=20.0)

    rec, said, _ = _straighten(flight, flight.positions(), "determined")

    assert said["applied"] and not said["focal_held"] and _focal(rec) != _focal(flight.rec)


def test_a_refusal_for_too_many_positions_puts_it_on_neither():
    text = sfm_precise.statement({"applied": False, "why": sfm_precise.TOO_MANY})

    assert "fault of either" in text


def test_a_held_focal_length_is_said_with_the_height():
    said = {"applied": True, "after_m": 0.06, "before_m": 2.4, "height_m": 1.2, "left_out": []}

    text = sfm_precise.statement(said | {"focal_held": True})

    assert "The focal length was kept as the solve had it" in text
    assert "each percent of error in it is 1.2 m of height" in text


def test_a_small_block_of_few_strips_keeps_every_position_in_the_first_screen():
    flight = nadir(rows=4, columns=10, points=1500)

    _, said, _ = _straighten(flight, flight.positions())

    assert said["applied"] and said["left_out"] == []
