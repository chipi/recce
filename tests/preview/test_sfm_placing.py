"""The cameras are placed twice from one database, and a third time where the two do not agree
(ADR-0060). Made-up models (sfm_synthetic) and a fake mapper for the decision; small real
mappings of a survey_scene set for the wiring."""

import numpy as np
import pycolmap
import pytest
import sfm_synthetic as syn
import survey_scene as ss

from recon import sfm, sfm_checks, sfm_placing
from recon.stages import datasheet, external, memory
from recon.stages.sfm_colmap import _by_photo_id

PHOTOS = 24


def _truth():
    poses, points = syn.orbit(PHOTOS)
    return syn.model([(poses, points)], [(0.0, 0.0)], adjust=False), poses, points


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """The true model of 24 photographs and a database with its verified matches."""
    truth, poses, points = _truth()
    db = tmp_path_factory.mktemp("made") / "database.db"
    syn.database(db, [(poses, points)], [syn.FOCAL], [("OPENCV", syn.FOCAL, True)], ())
    pycolmap.geometric_verification(db)
    return truth, db


def _clone(rec: pycolmap.Reconstruction) -> pycolmap.Reconstruction:
    return pycolmap.Reconstruction(rec)


def _move(rec, image_id: int, shift=(0.0, 0.0, 0.0), turn_deg: float = 0.0) -> None:
    """The camera's centre shifted and the camera turned about it."""
    frame = rec.frame(rec.image(image_id).frame_id)
    pose = frame.rig_from_world
    centre = -pose.rotation.matrix().T @ pose.translation + np.array(shift)
    a = np.radians(turn_deg)
    roll = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    turn = roll @ pose.rotation.matrix()
    frame.rig_from_world = pycolmap.Rigid3d(pycolmap.Rotation3d(turn), -turn @ centre)


def _bent(truth, ids) -> pycolmap.Reconstruction:
    """Those cameras moved together with points of their own, so that every observation is seen
    exactly as before: only matches across the two parts disagree."""
    rec = _clone(truth)
    angle = np.radians(4.0)
    turn = np.array(
        [[np.cos(angle), 0, np.sin(angle)], [0, 1, 0], [-np.sin(angle), 0, np.cos(angle)]]
    )
    shift = np.array([0.4, 0.1, 0.2])
    for point_id in list(rec.points3D):
        point = rec.points3D[point_id]
        xyz = np.array(point.xyz)
        track = [(e.image_id, e.point2D_idx) for e in point.track.elements]
        rec.delete_point3D(point_id)
        for moved, part in (
            (False, [t for t in track if t[0] not in ids]),
            (True, [t for t in track if t[0] in ids]),
        ):
            if len(part) >= 2:
                elements = [pycolmap.TrackElement(i, n) for i, n in part]
                rec.add_point3D(
                    turn @ xyz + shift if moved else xyz,
                    pycolmap.Track(elements=elements),
                    np.zeros(3, np.uint8),
                )
    for image_id in ids:
        pose = rec.image(image_id).cam_from_world()
        own = pose.rotation.matrix() @ turn.T
        rec.frame(rec.image(image_id).frame_id).rig_from_world = pycolmap.Rigid3d(
            pycolmap.Rotation3d(own), pose.translation - own @ shift
        )
    rec.update_point_3d_errors()
    return rec


def _without(rec, ids) -> pycolmap.Reconstruction:
    rec = _clone(rec)
    for image_id in ids:
        rec.deregister_frame(rec.image(image_id).frame_id)
    return rec


def _placed(rec) -> sfm._Placed:
    main = set() if rec is None else sfm._registered(rec)
    return sfm._Placed({}, [] if rec is None else [rec], rec, main, [], set(), {})


class Mapper:
    """Gives back these models, one a call, and counts the calls."""

    def __init__(self, *recs) -> None:
        self.recs, self.turns = list(recs), []

    def __call__(self, turn: int) -> sfm._Placed:
        self.turns.append(turn)
        return _placed(self.recs[turn - 1])


def _confirm(made, first, *others, seconds: float = 1.0):
    _, db = made
    mapper = Mapper(*others)
    kept, said = sfm_placing.confirm(
        _placed(first),
        mapper,
        lambda rec, within: sfm._agreeing(rec, db, within),
        PHOTOS,
        seconds,
    )
    return kept, said, mapper


def test_the_share_explained_tells_a_bent_model_that_the_reprojection_error_does_not(made):
    truth, db = made
    bent = _bent(truth, set(range(13, 25)))
    sound = _clone(truth)
    sound.update_point_3d_errors()

    same = bent.compute_mean_reprojection_error()
    assert same == pytest.approx(sound.compute_mean_reprojection_error(), rel=0.02)
    names = sfm._registered(truth)
    good = sfm_placing.explained(sfm._agreeing(truth, db, 1.0), names)
    bad = sfm_placing.explained(sfm._agreeing(bent, db, 1.0), names)
    assert good > 0.9 and bad < good - 0.2


def test_models_that_differ_by_their_frame_alone_agree(made):
    truth, _ = made
    other = _clone(truth)
    other.transform(
        pycolmap.Sim3d(3.0, pycolmap.Rotation3d(np.array([0.5, 0.5, 0.5, 0.5])), np.ones(3))
    )

    found = sfm_placing.apart(_placed(truth), _placed(other), PHOTOS)

    assert not found.differ and not found.off
    assert found.largest_share < 1e-6 and found.degrees < 1e-4


def test_one_photograph_apart_is_told_but_is_not_a_difference(made):
    truth, _ = made
    for shift in (0.3, 500.0):  # a weakly tied one, and one flung far off
        other = _clone(truth)
        _move(other, 5, shift=(shift, 0, 0))

        found = sfm_placing.apart(_placed(truth), _placed(other), PHOTOS)

        assert not found.differ and found.off == ["000004.jpg"]


def test_cameras_moved_turned_or_missing_are_a_difference(made):
    truth, _ = made
    moved, turned = _clone(truth), _clone(truth)
    for image_id in (3, 9):
        _move(moved, image_id, shift=(0.0, 0.0, 0.2))
        _move(turned, image_id, turn_deg=2.0)

    for other in (moved, turned, _without(truth, (3, 9)), _bent(truth, set(range(13, 25)))):
        assert sfm_placing.apart(_placed(truth), _placed(other), PHOTOS).differ
    assert not sfm_placing.apart(_placed(truth), _placed(_without(truth, (3,))), PHOTOS).differ
    assert sfm_placing.apart(_placed(truth), _placed(None), PHOTOS).differ


def test_two_placings_that_agree_keep_the_first(made):
    truth, _ = made
    first, second = _clone(truth), _clone(truth)
    _move(second, 5, shift=(0.3, 0, 0))

    kept, said, mapper = _confirm(made, first, second)

    assert kept.rec is first and mapper.turns == [1]
    assert said["tries"] == 2 and said["state"] == "agreed" and said["kept"] == 1
    assert said["moved"] == ["000004.jpg"]


def test_a_bent_first_placing_is_put_right(made):
    truth, _ = made
    bent, good, third = _bent(truth, set(range(13, 25))), _clone(truth), _clone(truth)

    kept, said, mapper = _confirm(made, bent, good, third)

    assert kept.rec is good and mapper.turns == [1, 2]
    assert said["tries"] == 3 and said["state"] == "chosen" and said["kept"] == 2
    assert said["explained"][0] < said["explained"][1]
    (pair,) = [p for p in said["apart"] if p["between"] == [1, 2]]
    assert pair["photographs"] >= 12 and pair["largest_share"] > sfm_placing.MOVED_SHARE


def test_a_bent_second_placing_leaves_the_first(made):
    truth, _ = made
    first, bent, third = _clone(truth), _bent(truth, set(range(13, 25))), _clone(truth)

    kept, said, _ = _confirm(made, first, bent, third)

    assert kept.rec is first and said["state"] == "chosen" and said["kept"] == 1


def test_three_that_all_differ_are_said_to(made):
    truth, _ = made
    bent, other = _bent(truth, set(range(13, 25))), _bent(truth, set(range(1, 7)))
    least = _bent(truth, {1, 2})  # three photographs from either, and the best of the three
    _move(least, 3, shift=(0.5, 0, 0))

    kept, said, _ = _confirm(made, bent, other, least)

    assert kept.rec is least and said["tries"] == 3
    assert said["state"] == "unconfirmed" and said["kept"] == 3


@pytest.mark.parametrize(("share", "state"), [(0.015, "close"), (0.05, "chosen")])
def test_small_differences_are_chosen_among_without_a_word(made, share, state):
    """On 13 sound laser-measured sets a fifth of the solves went to a third try over differences
    under 1% of the extent, and one was called unconfirmed."""
    truth, _ = made
    extent = sfm_placing._extent(
        truth, np.array([c for c, _ in sfm_placing._poses(truth).values()])
    )
    off = _clone(truth)
    for image_id in range(1, 6):
        _move(off, image_id, shift=(share * extent, 0, 0))

    _, said, _ = _confirm(made, off, _clone(truth), _clone(truth))

    assert said["tries"] == 3 and said["state"] == state
    assert bool(datasheet._placing_limits({"placing": said})) is (state != "close")


@pytest.mark.parametrize("failed_at", [2, 3])
def test_a_repeat_with_no_model_is_a_difference_and_never_kept(made, failed_at):
    truth, _ = made
    first = _clone(truth)
    repeats = [None, _clone(truth)] if failed_at == 2 else [_bent(truth, set(range(13, 25))), None]

    kept, said, _ = _confirm(made, first, *repeats)

    assert kept.rec is first and said["tries"] == 3
    assert said["state"] == ("chosen" if failed_at == 2 else "unconfirmed")


def test_more_photographs_placed_wrongly_do_not_win(made):
    truth, _ = made
    sound = _without(truth, (24,))
    # All 24 placed, a third of them bent.
    bent = _bent(truth, set(range(17, 25)))
    kept, said, _ = _confirm(made, bent, sound, _clone(sound))
    assert kept.rec is sound and said["placed"] == [24, 23, 23]

    # All the rest alike, and one more photograph that its matches contradict.
    wrong = _clone(truth)
    _move(wrong, 24, shift=(1.0, 1.0, 0.0), turn_deg=20.0)
    chosen = sfm_placing.choose(
        [_placed(wrong), _placed(sound)],
        lambda rec, px: sfm._agreeing(rec, made[1], px),
        PHOTOS,
    )
    assert chosen == 1


def test_more_photographs_placed_rightly_do_win(made):
    truth, _ = made
    fewer = _without(truth, (23, 24))
    full = _clone(truth)

    kept, said, _ = _confirm(made, fewer, full, _clone(truth))

    assert kept.rec is full and said["kept"] == 2


def test_one_photograph_more_does_not_outweigh_the_share():
    """ETH3D meadow, 15 weak photographs: the solve that placed one more explained less and was
    further from the laser positions (64.5 against 49.3 mm rms)."""
    names = [f"{i}" for i in range(15)]

    def placed(count: int, agreeing: int):
        return sfm._Placed({}, [], agreeing, set(names[:count]), [], set(), {})

    def pairs_of(agreeing: int, px: float):
        return [(a, b, agreeing, 1000) for a in names for b in names if a < b]

    assert sfm_placing.choose([placed(15, 828), placed(14, 829)], pairs_of, 15) == 1
    assert sfm_placing.choose([placed(15, 829), placed(14, 828)], pairs_of, 15) == 0
    assert sfm_placing.choose([placed(12, 829), placed(15, 828)], pairs_of, 15) == 1


def test_a_placing_too_long_to_repeat_is_said_to_be_placed_once(made):
    truth, _ = made

    kept, said, mapper = _confirm(made, truth, seconds=sfm_placing.PLACE_AGAIN_MAX_S + 1)

    assert kept.rec is truth and mapper.turns == []
    assert said == {"tries": 1, "state": "once", "kept": 1, "seconds": 3601}


def test_each_try_places_in_another_order(tmp_path):
    """The database is the same; the seed alone leaves the order as it was (measured), so the
    tries also choose the next photograph or the first pair another way."""
    poses, points = syn.orbit(PHOTOS)
    db = tmp_path / "database.db"
    syn.database(db, [(poses, points)], [syn.FOCAL], [("SIMPLE_RADIAL", syn.FOCAL, False)], ())
    pycolmap.geometric_verification(db)

    def order(turn: int, name: str) -> list[int]:
        options = sfm._pipeline(1, turn)
        options.snapshot_path = str(tmp_path / f"snapshots_{name}")
        options.snapshot_frames_freq = 1
        (tmp_path / f"snapshots_{name}").mkdir()
        (tmp_path / name).mkdir()
        models = pycolmap.incremental_mapping(db, tmp_path, tmp_path / name, options=options)
        assert max(m.num_reg_images() for m in models.values()) == PHOTOS
        found: list[int] = []
        for folder in sorted((tmp_path / f"snapshots_{name}").iterdir()):
            new = set(pycolmap.Reconstruction(folder).reg_image_ids()) - set(found)
            found += sorted(new)
        return found

    first, again = order(0, "a"), order(0, "b")
    second, third = order(1, "c"), order(2, "d")

    assert first == again
    assert len({tuple(first), tuple(second), tuple(third)}) == 3
    assert [sfm._pipeline(8, turn).num_threads for turn in (0, 1, 2)] == [8, 7, 7]
    assert sfm._pipeline(1, 2).num_threads == 1 and sfm._pipeline(-1, 2).num_threads == -1


def _only(truth, first: int, last: int) -> pycolmap.Reconstruction:
    """A piece of the model: the photographs of ids `first` to `last` alone."""
    return _without(truth, [i for i in range(1, PHOTOS + 1) if not first <= i <= last])


@pytest.mark.parametrize(
    ("first", "others"),
    [
        ((1, 12), [(13, 24), (13, 24)]),  # two pieces that share nothing
        ((1, 12), [(13, 24), (1, 12)]),
        ((1, 10), [(11, 24), (11, 24)]),  # the other piece is the larger
        ((1, 14), [(13, 24), (13, 24)]),  # they share 2 photographs of 12
        ((1, 12), [None, (13, 24)]),  # one try with no model, one of another piece
    ],
)
def test_another_piece_is_nothing_to_judge_by_and_the_first_stands(made, first, others):
    truth, _ = made
    kept_first = _only(truth, *first)

    kept, said, _ = _confirm(
        made, kept_first, *(None if o is None else _only(truth, *o) for o in others)
    )

    assert kept.rec is kept_first and said["state"] == "pieces" and said["kept"] == 1
    assert datasheet._placing_limits({"placing": said}) == []


def test_a_third_try_of_another_piece_does_not_join_the_choice(made):
    truth, _ = made
    bent, good = _bent(truth, set(range(13, 19))), _clone(truth)
    first, second = _without(bent, range(19, 25)), _without(good, range(19, 25))

    kept, said, _ = _confirm(made, first, second, _only(truth, 17, 24))

    assert kept.rec is second and said["kept"] == 2 and said["explained"][2] is None


@pytest.mark.parametrize("piece", [12, 17])  # under and over 65% of the whole
def test_a_try_that_joins_what_the_first_had_one_piece_of_wins(made, piece):
    truth, _ = made
    first, joined = _only(truth, 1, piece), _clone(truth)

    kept, said, _ = _confirm(made, first, joined, _only(truth, 1, piece))

    assert kept.rec is joined and said["kept"] == 2 and said["state"] != "pieces"


def test_the_score_is_taken_once_for_each_placing(made):
    truth, db = made
    asked = []

    def pairs_of(rec, px):
        asked.append((id(rec), px))
        return sfm._agreeing(rec, db, px)

    bent = _bent(truth, set(range(13, 25)))
    mapper = Mapper(_clone(truth), _clone(truth))
    sfm_placing.confirm(_placed(bent), mapper, pairs_of, PHOTOS, 1.0)

    assert len(asked) == len(set(asked))


def _checked(made, tmp_path, placed):
    _, db = made
    lenses = {n: sfm_checks.Lens(None, False, syn.WIDTH) for n in sfm.keypoint_counts(db)}
    return sfm._checked(
        placed, lenses, 1.0, db_path=db, folder=tmp_path, out=tmp_path, photos=PHOTOS,
        threads=1, on=True,
    )  # fmt: skip


def test_the_pairs_are_not_fitted_again_for_a_repeat(made, tmp_path, monkeypatch):
    def again(*args):
        raise AssertionError("every pair was fitted again")

    monkeypatch.setattr(sfm_checks, "turning_pairs", again)
    first = _placed(made[0])
    first.turned = {"turning": set(), "moving": set(), "still": False}

    kept, said = _checked(made, tmp_path, first)

    assert said["placing"]["state"] == "agreed" and kept.turned is first.turned


def test_a_repeat_that_raises_does_not_fail_the_solve(made, tmp_path, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("the mapper failed")

    monkeypatch.setattr(sfm, "_map", broken)
    first = _placed(made[0])

    kept, said = _checked(made, tmp_path, first)

    assert kept is first and said["placing"]["state"] == "unconfirmed"


@pytest.mark.parametrize(
    "error",
    [
        external.StoppedError(),
        external.StageKilledError("killed"),
        MemoryError(),
        memory.StageMemoryError("out of memory"),
        KeyboardInterrupt(),
    ],
    ids=lambda e: type(e).__name__,
)
def test_a_cancel_or_no_memory_in_a_repeat_goes_through(made, tmp_path, monkeypatch, error):
    def stopped(*args, **kwargs):
        raise error

    monkeypatch.setattr(sfm, "_map", stopped)

    with pytest.raises(type(error)):
        _checked(made, tmp_path, _placed(made[0]))


def _solve(images, folder, **kw) -> dict:
    return sfm.build_from_images(images, folder, features=2000, threads=1, **kw)


def _centres(folder) -> np.ndarray:
    cameras, _ = sfm.model_cameras(folder / "undistorted" / "sparse", 10)
    return np.array([c["position"] for c in cameras])


def test_a_sound_set_is_placed_twice_and_comes_out_as_before(tmp_path):
    images = ss.grid(tmp_path, 0.45)

    checked = _solve(images, tmp_path / "checked")
    once = _solve(images, tmp_path / "once", check_placing=False)

    assert checked["placing"]["tries"] == 2 and checked["placing"]["state"] == "agreed"
    assert "placing" not in once
    np.testing.assert_allclose(
        _centres(tmp_path / "checked"), _centres(tmp_path / "once"), atol=1e-6
    )


def test_a_bent_first_mapping_does_not_reach_the_result(tmp_path, monkeypatch):
    mapping = pycolmap.incremental_mapping
    images = ss.grid(tmp_path, 0.45)
    sound = _solve(images, tmp_path / "sound", check_placing=False)

    def bent_first(*args, **kw):
        models = mapping(*args, **kw)
        if kw["options"].random_seed == sfm.SEED:
            for rec in models.values():
                ids = sorted(rec.reg_image_ids())
                for image_id in ids[: len(ids) // 3]:
                    _move(rec, image_id, shift=(0.0, 0.0, 0.5))
        return models

    monkeypatch.setattr(pycolmap, "incremental_mapping", bent_first)

    got = _solve(images, tmp_path / "bent")

    assert got["placing"]["tries"] == 3 and got["placing"]["state"] == "chosen"
    assert got["placing"]["kept"] == 2 and got["registered"] == sound["registered"]
    found = sfm._onto(
        pycolmap.Reconstruction(tmp_path / "bent" / "sparse" / "0"),
        pycolmap.Reconstruction(tmp_path / "sound" / "sparse" / "0"),
    )
    own = np.array([found * c for c in _centres(tmp_path / "bent")])
    assert np.abs(own - _centres(tmp_path / "sound")).max() < 0.05


def test_the_datasheet_says_it_only_where_something_was_wrong():
    said = datasheet._placing_limits

    assert said({}) == [] and said({"placing": {"tries": 2, "state": "agreed"}}) == []
    (chosen,) = said({"placing": {"tries": 3, "state": "chosen"}})
    assert chosen == (
        "The cameras were placed three times because two tries did not agree; the one the"
        " photographs support best was kept."
    )
    (unsure,) = said({"placing": {"tries": 3, "state": "unconfirmed"}})
    assert "no other try agrees" in unsure and "may be wrong" in unsure
    (once,) = said({"placing": {"tries": 1, "state": "once"}})
    assert "placed once" in once


def test_the_photographs_that_moved_are_named_as_photographs():
    result = {"placing": {"tries": 2, "state": "agreed", "moved": ["000001.jpg"]}}

    _by_photo_id(result, ["image/r/a", "image/r/b"])

    assert result["placing"]["moved"] == ["r/b"]
