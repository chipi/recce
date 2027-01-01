"""One GPS height per flight (recon.gps, ADR-0055): the drone's height reading set anew between
two flights."""

import json
import math
from datetime import datetime, timedelta

import numpy as np
import pytest

from recon import gps, sfm
from recon.stages import datasheet, sfm_colmap
from test_gps import TURN

PER_UNIT = 2.13  # metres a model unit
JUMP = 58.0
START = datetime(2026, 5, 1, 10, 0, 0)
DRONE = "ACME|Q1|abc123"


def block(count: int, east=(0.0, 150.0), north=(0.0, 100.0), seed: int = 0) -> np.ndarray:
    """A flight in lanes, in metres of one common frame, the height not level."""
    columns = math.ceil(math.sqrt(count * 1.5))
    rows = math.ceil(count / columns)
    x, y = np.meshgrid(np.linspace(*east, columns), np.linspace(*north, rows))
    x, y = x.ravel()[:count], y.ravel()[:count]
    z = 80 + 6 * np.sin(x / 23 + seed) + 4 * np.cos(y / 17)
    return np.stack([x, y, z], axis=1)


def lat_lon(local: np.ndarray) -> list[tuple[float, float]]:
    lat0, lon0, e2, a = 45.8, 16.0, 6.69437999014e-3, 6378137.0
    w = 1 - e2 * math.sin(math.radians(lat0)) ** 2
    meridian, prime = a * (1 - e2) / w**1.5, a / math.sqrt(w)
    return [
        (
            lat0 + math.degrees(n / meridian),
            lon0 + math.degrees(e / (prime * math.cos(math.radians(lat0)))),
        )
        for e, n, _ in local
    ]


def capture(
    blocks: list[np.ndarray],
    jumps: list[float],
    minutes: list[float] | None = None,
    noise: tuple[float, float] = (0.2, 0.3),
    model_of: dict | None = None,
    cameras_by_block: list[str] | None = None,
    seed: int = 1,
):
    """`(cameras, positions)`: every block's true places in the model, and what the receiver
    wrote: each block's heights off by its jump. `model_of` moves a block's model cameras off its
    truth (a wrong join)."""
    rng = np.random.default_rng(seed)
    minutes = minutes or [9.0 * i for i in range(len(blocks))]
    truth = np.concatenate(blocks)
    middle = truth.mean(axis=0)
    cameras, fixes, extra = [], {}, {}
    i = 0
    for b, (part, jump, at) in enumerate(zip(blocks, jumps, minutes, strict=True)):
        placed = (model_of or {}).get(b, lambda p: p)(part)
        said = part + rng.normal(size=part.shape) * [noise[0], noise[0], noise[1]]
        said = said - middle + [0, 0, jump]
        model = (placed - middle) @ TURN / PER_UNIT + 3.0
        for k, ((lat, lon), high, position) in enumerate(
            zip(lat_lon(said), said[:, 2], model, strict=True)
        ):
            key = f"{i:06d}"
            cameras.append({"photo_id": key, "position": position.tolist()})
            fixes[key] = {"latitude": lat, "longitude": lon, "altitude_m": 200.0 + high}
            taken = START + timedelta(minutes=at, seconds=3 * k)
            extra[key] = {
                "taken": taken.strftime("%Y:%m:%d %H:%M:%S.00"),
                "camera": (cameras_by_block or [DRONE] * len(blocks))[b],
            }
            i += 1
    positions, _ = gps.offsets(fixes)
    return cameras, {key: at | extra[key] for key, at in positions.items()}


def two_flights(**kw):
    return capture([block(84), block(62, east=(90, 250), seed=2)], [0.0, JUMP], **kw)


def untimed(positions: dict) -> dict:
    return {k: {n: v for n, v in at.items() if n != "taken"} for k, at in positions.items()}


def same(cameras, positions, other) -> None:
    assert json.dumps(gps.evaluate(cameras, positions)) == json.dumps(gps.evaluate(cameras, other))


def test_two_flights_whose_heights_stand_apart_give_size_and_up():
    cameras, positions = two_flights()
    assert not gps.evaluate(cameras, untimed(positions))["usable"]
    found = gps.evaluate(cameras, positions)
    assert found["usable"] and found["used"] == found["with_gps"] == 146 and not found["left_out"]
    assert found["metres_per_model_unit"] == pytest.approx(PER_UNIT, rel=2e-3)
    np.testing.assert_allclose(found["up"], TURN.T @ [0, 0, 1], atol=3e-3)
    flights = found["flights"]
    assert flights["count"] == 2 and flights["not_judged"] == 0
    assert flights["offsets_m"] == pytest.approx([0.0, JUMP], abs=0.5)
    assert flights["jump_m"] == pytest.approx(JUMP, abs=0.5)
    assert found["residual_m"]["vertical"]["max"] < 3
    assert "height reading jumped by 58 m between two flights" in found["statement"]
    assert "heights above sea level" in found["statement"]
    assert gps.DRIFT_M / 260 <= found["uncertainty_rel"] < 0.03


def test_a_small_drift_sideways_between_flights_does_not_bend_the_size():
    """A real theatre 21 m across (2027-01-01): the receiver stood 1.6 m aside in the second flight.
    One place for both bent the fit, and the GPS was refused or 1.3% wrong."""
    for seed in range(4):
        low, high = block(84, (0, 21), (0, 17)), block(62, (0, 16), (0, 19), seed=3)
        low[:, 2] += np.linspace(0, 14, 84)
        high[:, 2] += np.linspace(0, 8, 62)
        drift = {1: lambda p: p + np.array([1.17, -1.16, 0])}
        cameras, positions = capture(
            [low, high], [0, JUMP], noise=(0.15, 0.1), model_of=drift, seed=seed
        )
        found = gps.evaluate(cameras, positions)
        assert found["usable"], found["statement"]
        assert found["metres_per_model_unit"] == pytest.approx(PER_UNIT, rel=0.006)
        assert found["flights"]["jump_m"] == pytest.approx(JUMP, abs=0.5)
        assert found["flights"]["sideways_m"] == pytest.approx(1.65, abs=0.3)


def test_the_first_flight_in_time_gives_the_places_height():
    cameras, positions = two_flights()
    found = gps.evaluate(cameras, positions)
    turn = np.array(found["rotation"])
    mapped = found["metres_per_model_unit"] * np.array([c["position"] for c in cameras]) @ turn.T
    shift = np.array(found["target_mean"]) - found["metres_per_model_unit"] * turn @ np.array(
        found["source_mean"]
    )
    up = np.array([positions[c["photo_id"]]["up"] for c in cameras])
    miss = (mapped + shift)[:, 2] - up
    assert abs(np.median(miss[:84])) < 0.3
    assert np.median(miss[84:]) == pytest.approx(-JUMP, abs=0.5)


def test_three_flights_each_get_their_own_height():
    cameras, positions = capture(
        [block(60), block(50, east=(80, 220), seed=2), block(40, north=(60, 170), seed=4)],
        [0.0, JUMP, -30.0],
    )
    found = gps.evaluate(cameras, positions)
    assert found["usable"] and found["used"] == 150
    assert found["flights"]["offsets_m"] == pytest.approx([0.0, JUMP, -30.0], abs=0.5)
    assert "by up to 88 m between 3 flights" in found["statement"]


def test_a_jump_within_the_noise_of_the_height_splits_nothing():
    cameras, positions = capture(
        [block(84), block(62, east=(90, 250), seed=2)], [0.0, 2.0], noise=(1.0, 3.0)
    )
    found = gps.evaluate(cameras, positions)
    assert found["usable"] and "flights" not in found
    same(cameras, positions, untimed(positions))


def test_a_small_jump_splits_nothing_even_where_many_positions_are_left_out():
    cameras, positions = capture(
        [block(84), block(62, east=(90, 250), seed=2)], [0.0, 2.0], noise=(1.0, 3.0)
    )
    for key in list(positions)[::5]:
        positions[key]["north"] += 300.0
    found = gps.evaluate(cameras, positions)
    assert "flights" not in found
    same(cameras, positions, untimed(positions))


def _turned(axis: int, degrees: float):
    a = math.radians(degrees)
    i, j = [k for k in range(3) if k != axis]

    def move(part):
        turn = np.eye(3)
        turn[i, i] = turn[j, j] = math.cos(a)
        turn[i, j], turn[j, i] = -math.sin(a), math.sin(a)
        return (part - part.mean(axis=0)) @ turn.T + part.mean(axis=0)

    return move


@pytest.mark.parametrize(
    "wrong",
    [
        _turned(2, 5.0),
        _turned(0, 5.0),
        lambda p: (p - p.mean(axis=0)) * 1.03 + p.mean(axis=0),
        lambda p: np.add(p, [5.0, 0.0, 0.0]),
        lambda p: np.add(p, [0.0, 5.0, 0.0]),
    ],
    ids=["turned", "tilted", "scaled", "moved-east", "moved-north"],
)
def test_flights_wrongly_joined_are_refused(wrong):
    cameras, positions = two_flights(model_of={1: wrong})
    found = gps.evaluate(cameras, positions)
    assert not found["usable"] and "flights" not in found
    assert "One height a flight did not help" in found["statement"]
    assert "metres_per_model_unit" not in found


def test_a_short_flight_is_left_out_and_named():
    cameras, positions = capture(
        [block(84), block(62, east=(90, 250), seed=2), block(6, east=(0, 20), seed=5)],
        [0.0, JUMP, 25.0],
    )
    found = gps.evaluate(cameras, positions)
    assert found["usable"] and found["used"] == 146
    assert found["flights"]["count"] == 2 and found["flights"]["not_judged"] == 6
    assert found["left_out"] == [f"{i:06d}" for i in range(146, 152)]


def test_a_flight_on_a_line_cannot_carry_a_height_of_its_own():
    line = block(62, north=(50, 50), seed=2)
    line[:, 1], line[:, 2] = 50.0, 80.0
    cameras, positions = capture([block(84), line], [0.0, JUMP])
    found = gps.evaluate(cameras, positions)
    assert not found["usable"] and "flights" not in found


def test_no_times_or_equal_times_split_nothing():
    cameras, positions = two_flights()
    equal = {k: at | {"taken": "2026:05:01 10:00:00"} for k, at in positions.items()}
    assert not gps.evaluate(cameras, equal)["usable"]
    same(cameras, equal, untimed(positions))
    unreadable = {k: at | {"taken": "yesterday"} for k, at in positions.items()}
    same(cameras, unreadable, untimed(positions))


def test_one_flight_is_as_it_was():
    cameras, positions = capture([block(84)], [0.0])
    for key in list(positions)[:20]:
        positions[key]["up"] += 60.0
    same(cameras, positions, untimed(positions))


def test_a_set_whose_plain_fit_works_is_as_it_was_whatever_its_times():
    cameras, positions = capture([block(84), block(62, east=(90, 250), seed=2)], [0.0, 0.0])
    assert gps.evaluate(cameras, positions)["usable"]
    same(cameras, positions, untimed(positions))


def test_photographs_of_a_phone_in_three_sittings_are_as_they_were():
    parts = [block(20, east=(0, 12), north=(0, 8), seed=s) for s in range(3)]
    for p in parts:
        p[:, 2] = 1.6
    cameras, positions = capture(
        parts, [0.0, 12.0, -9.0], noise=(5.0, 10.0), cameras_by_block=["Phone|P|"] * 3
    )
    assert not gps.evaluate(cameras, positions)["usable"]
    same(cameras, positions, untimed(positions))


def test_a_break_shorter_than_a_landing_is_one_flight():
    cameras, positions = two_flights(minutes=[0.0, 5.0])  # the first flight takes 4.2 minutes
    assert not gps.evaluate(cameras, positions)["usable"]


def test_two_cameras_at_once_are_two_flights():
    cameras, positions = two_flights(minutes=[0.0, 0.0], cameras_by_block=[DRONE, "ACME|Q2|"])
    found = gps.evaluate(cameras, positions)
    assert found["usable"] and found["flights"]["jump_m"] == pytest.approx(JUMP, abs=0.5)


def judged(**kw) -> dict:
    cameras, positions = two_flights(**kw)
    found = gps.evaluate(cameras, positions)
    found |= {"up_applied": True, "turn": np.array(found["rotation"])}
    return sfm._settle_gps(found, {"scale": "arbitrary"})


def test_the_datasheet_says_the_jump_with_either_size():
    said = judged()["gps"]
    assert "jumped by 58 m" in datasheet._statement("metric-from-priors", {"gps": said})
    assert not any(
        "jumped" in s for s in datasheet._gps_limits({"gps": said}, "metric-from-priors")
    )
    marked = said | {"over_markers": 0.01}
    limits = datasheet._gps_limits({"gps": marked}, "scaled-by-markers")
    assert any("jumped by 58 m" in s for s in limits)


def test_photographs_not_judged_are_not_called_misfits():
    said = judged()["gps"]
    said["left_out"] = ["r/1.jpg"] * 6
    said["flights"] = said["flights"] | {"not_judged": 6}
    limits = datasheet._gps_limits({"gps": said}, "metric-from-priors")
    assert not any("does not fit" in s for s in limits)
    assert any(s.startswith("6 photographs") and "could not be judged by itself" in s
               for s in limits)  # fmt: skip


def test_photographs_without_a_time_are_not_called_a_small_flight():
    cameras, positions = two_flights()
    for key in ("000000", "000001", "000002"):
        del positions[key]["taken"]
    found = gps.evaluate(cameras, positions)
    assert found["flights"]["not_judged"] == found["flights"]["untimed"] == 3
    limits = datasheet._gps_limits({"gps": found | {"up_applied": True}}, "metric-from-priors")
    assert limits == [
        "3 photographs say no time of capture, so their flight is not known; their GPS was left"
        " out of the fit."
    ]


@pytest.mark.parametrize("apart,said", [(0.4, False), (1.65, True)])
def test_flights_taken_up_sideways_are_told_over_a_metre(apart, said):
    found = {"flights": {"count": 2, "jump_m": 58.0, "sideways_m": apart}}
    text = gps.jumped(found)
    assert ("apart sideways" in text) == said
    assert "first flight that could be judged" in text


def test_the_georeference_says_whose_height_it_is():
    origin = {"latitude": 45.8, "longitude": 16.0, "altitude_m": 200.0}
    plain = gps.georeference(origin, [0, 0, 0])
    assert "flight" not in plain["note"]
    said = gps.georeference(origin, [0, 0, 0], jump_m=58.2)
    assert "first flight" in said["note"] and "58 m" in said["note"]
    assert said["origin"] == plain["origin"]


def test_the_node_reads_when_and_by_which_camera_from_the_working_copy(tmp_path):
    from PIL import Image

    from recon.stages import camera_meta

    meta = {"make": "ACME", "model": "Q1", "body": "abc123", "taken": "2026:05:01 10:00:00"}
    Image.new("RGB", (8, 8)).save(tmp_path / "a.jpg", exif=camera_meta.to_exif(meta))
    listed = [{"run_id": "r", "photo_id": "1.jpg", "east": 1.0, "north": 2.0, "up": 3.0}]
    (tmp_path / "positions").write_text(json.dumps({"photos": listed}))
    inputs = {"positions": tmp_path / "positions", "image/r/1.jpg": tmp_path / "a.jpg"}
    (got,) = sfm_colmap._positions(inputs, ["image/r/1.jpg"]).values()
    assert got["taken"] == "2026:05:01 10:00:00" and got["camera"] == "ACME|Q1|abc123"
