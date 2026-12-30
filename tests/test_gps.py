"""The size a model gets from the GPS positions in its photographs' files (recon.gps)."""

import math
from types import SimpleNamespace

import numpy as np
import pytest

from recon import gps
from recon.coach import findings
from recon.project import scale
from recon.service import measure_api
from recon.service.agent_view import safe
from recon.service.share import about_card
from recon.stages import datasheet

METRES_PER_UNIT = 25.0
# A turn of the model against east-north-up: its up is not +z.
_A, _B = math.radians(20), math.radians(50)
TURN = np.array([[1, 0, 0], [0, math.cos(_A), -math.sin(_A)], [0, math.sin(_A), math.cos(_A)]])
TURN = TURN @ np.array(
    [[math.cos(_B), -math.sin(_B), 0], [math.sin(_B), math.cos(_B), 0], [0, 0, 1]]
)


def grid(east: float = 300.0, north: float = 200.0, columns: int = 11, rows: int = 7):
    """Camera centres of a flight in lanes, in metres, the height not quite level."""
    x, y = np.meshgrid(np.linspace(0, east, columns), np.linspace(0, north, rows))
    z = 80 + 2 * np.sin(x / 40)
    return np.stack([x.ravel(), y.ravel(), z.ravel()], axis=1)


def flight(
    truth: np.ndarray,
    noise: tuple[float, float] = (0.0, 0.0),
    at: tuple[float, float] = (45.8, 16.0),
    seed: int = 0,
):
    """`(cameras, fixes)`: the model's cameras, and what a receiver would have written."""
    rng = np.random.default_rng(seed)
    local = truth - truth.mean(axis=0)
    model = local @ TURN / METRES_PER_UNIT + 3.0
    said = local + rng.normal(size=local.shape) * [noise[0], noise[0], noise[1]]
    lat0, lon0 = at
    e2, a = 6.69437999014e-3, 6378137.0
    w = 1 - e2 * math.sin(math.radians(lat0)) ** 2
    meridian, prime = a * (1 - e2) / w**1.5, a / math.sqrt(w)
    cameras, fixes = [], {}
    for i, (position, (east, north, up)) in enumerate(zip(model, said, strict=True)):
        key = f"{i:06d}"
        cameras.append({"photo_id": key, "position": position.tolist()})
        lon = lon0 + math.degrees(east / (prime * math.cos(math.radians(lat0))))
        fixes[key] = {
            "latitude": lat0 + math.degrees(north / meridian),
            "longitude": (lon + 180) % 360 - 180,
            "altitude_m": 120.0 + up,
            "source": "device",
        }
    return cameras, fixes


def judge(cameras: list[dict], fixes: dict) -> dict | None:
    """As a pass does it: the Studio's metres from the fixes, then the node's fit."""
    said = gps.offsets(fixes)
    return gps.evaluate(cameras, said[0] if said else {})


def test_a_grid_flight_gets_its_scale_and_its_up():
    found = judge(*flight(grid()))
    assert found["usable"] and found["used"] == found["with_gps"] == 77
    assert found["metres_per_model_unit"] == pytest.approx(METRES_PER_UNIT, rel=1e-3)
    assert found["uncertainty_rel"] == pytest.approx(gps.DRIFT_M / found["extent_m"])
    assert found["extent_m"] == pytest.approx(300, rel=0.01)
    np.testing.assert_allclose(found["up"], TURN.T @ [0, 0, 1], atol=1e-3)


@pytest.mark.parametrize("seed", range(5))
def test_a_few_metres_of_noise_on_a_long_flight_is_accepted_within_what_it_states(seed):
    found = judge(*flight(grid(), noise=(2.0, 3.0), seed=seed))
    assert found["usable"]
    error = abs(found["metres_per_model_unit"] / METRES_PER_UNIT - 1)
    assert error <= found["uncertainty_rel"] < 0.03
    assert found["residual_m"]["horizontal"]["median"] < 4


@pytest.mark.parametrize("seed", range(5))
def test_an_orbit_of_five_metres_gets_no_size_from_noise(seed):
    turn = np.linspace(0, 2 * math.pi, 40, endpoint=False)
    orbit = np.stack([2.5 * np.cos(turn), 2.5 * np.sin(turn), np.sin(3 * turn)], axis=1)
    found = judge(*flight(orbit, noise=(2.0, 3.0), seed=seed))
    assert not found["usable"] and "metres_per_model_unit" not in found
    assert found["statement"].startswith("GPS in the photographs' files did not give a size:")


def test_one_position_for_every_photograph_gets_no_size():
    cameras, fixes = flight(grid())
    same = fixes["000000"]
    assert not judge(cameras, {key: dict(same) for key in fixes})["usable"]


def test_wild_fixes_are_left_out_and_named():
    cameras, fixes = flight(grid(), noise=(1.0, 1.0))
    wild = [f"{i:06d}" for i in (3, 20, 41, 66)]
    for key in wild:
        fixes[key]["latitude"] += 0.003
    found = judge(cameras, fixes)
    left = set(found["left_out"])
    assert found["usable"] and left == set(wild) and found["used"] == 73
    assert found["residual_m"]["horizontal"]["max"] < 10


def test_a_small_flight_states_a_wider_uncertainty():
    found = judge(*flight(grid(east=40, north=30), noise=(0.3, 0.3)))
    assert found["usable"] and found["uncertainty_rel"] > 0.03


def test_no_gps_says_nothing():
    cameras, _ = flight(grid())
    assert judge(cameras, {}) is None


def test_photographs_without_a_position_or_an_altitude_are_not_counted():
    cameras, fixes = flight(grid())
    for i in range(0, 30):
        del fixes[f"{i:06d}"]
    del fixes["000040"]["altitude_m"]
    found = judge(cameras, fixes)
    assert found["usable"]
    assert (found["placed"], found["with_gps"], found["used"]) == (77, 46, 46)


def test_too_few_positions_are_said():
    cameras, fixes = flight(grid(columns=3, rows=3))
    assert "only 9 placed photographs" in judge(cameras, fixes)["statement"]


def test_a_nearly_straight_flight_gets_a_size_and_no_up():
    line = grid(rows=1, columns=40)
    line[:, 2] = 80
    line[:, 1] = np.random.default_rng(1).normal(size=40)
    found = judge(*flight(line, noise=(0.5, 0.5)))
    assert found["usable"] and found["up"] is None
    assert found["metres_per_model_unit"] == pytest.approx(METRES_PER_UNIT, rel=0.01)


def test_cameras_on_one_line_are_refused():
    line = grid(rows=1, columns=40)
    line[:, 2] = 80
    assert "on one line" in judge(*flight(line))["statement"]


@pytest.mark.parametrize("at", [(-33.9, -70.6), (-16.5, 179.999), (64.1, -21.9)])
def test_the_other_hemispheres_and_the_180th_meridian(at):
    found = judge(*flight(grid(), at=at))
    assert found["usable"]
    assert found["metres_per_model_unit"] == pytest.approx(METRES_PER_UNIT, rel=1e-3)
    np.testing.assert_allclose(found["up"], TURN.T @ [0, 0, 1], atol=1e-3)


def test_what_a_node_is_given_holds_no_place_on_a_map():
    _, fixes = flight(grid(), at=(-33.9, -70.6))
    fixes["000000"] |= {"h_error_m": 3.0, "dop": 1.2}
    said, _ = gps.offsets(fixes)
    assert set(said["000000"]) == {"east", "north", "up", "h_error_m", "dop"}
    assert set(said["000001"]) == {"east", "north", "up"}
    assert all(abs(v) < 400 for at in said.values() for k, v in at.items() if k != "dop")


@pytest.mark.parametrize("at", [(45.8, 16.0), (-16.5, 179.999), (64.1, -21.9)])
def test_the_georeference_is_where_the_offset_leads(at):
    _, fixes = flight(grid(), at=at)
    _, origin = gps.offsets(fixes)
    found = gps.georeference(origin, [120.0, -40.0, -75.0])["origin"]
    zero = gps._ecef(*(np.array(found[k]) for k in ("latitude", "longitude", "altitude_m")))
    back = (zero - gps._centre(origin)) @ gps._axes(origin).T
    np.testing.assert_allclose(back, [120.0, -40.0, -75.0], atol=1e-3)


def test_a_georeference_reaches_neither_an_agent_nor_a_share_card():
    where = gps.georeference(gps.offsets(flight(grid())[1])[1], [0.0, 0.0, 0.0])
    sheet = {"frame": {"name": "model", "georeference": where}, "gps": where, "limits": []}
    assert list(safe(sheet["frame"], "frame")) == ["name"]
    assert "latitude" not in str(safe(sheet)) + str(about_card(sheet, {}))


def judged_stats(**over) -> dict:
    """`sfm_stats.gps` as a node writes it for a sized flight."""
    found = judge(*flight(grid(), noise=(1.0, 1.0)))
    for key in ("rotation", "source_mean", "target_mean", "up"):
        found.pop(key)
    found.pop("metres_per_model_unit")
    return found | {"up_applied": True, "offset_m": [1.0, 2.0, -80.0]} | over


def test_the_datasheet_says_what_gps_did():
    said = judged_stats(left_out=["run-1/000003.jpg"])
    sfm = {"scale": "metric-from-priors", "gps": said}
    state, limits = datasheet._scale_and_limits(True, sfm, {})
    assert state == "metric-from-priors"
    assert "sized by the GPS in their files" in limits[1]
    assert datasheet._statement(state, sfm) == said["statement"]
    assert "1 photograph had a GPS position" in datasheet._gps_limits(sfm, state)[0]
    refused = {"gps": {"usable": False, "statement": "GPS did not give a size: x."}}
    assert datasheet._gps_limits(refused, "arbitrary") == ["GPS did not give a size: x."]
    assert datasheet._statement("arbitrary", refused) == "Size unknown."
    assert datasheet._gps_limits({}, "arbitrary") == []


def test_markers_keep_the_size_and_gps_is_a_check_on_them():
    said = judged_stats(over_markers=0.021, uncertainty_rel=0.006)
    (limit,) = datasheet._gps_limits({"gps": said}, "scaled-by-markers")
    assert limit.startswith("GPS gives up and north, and the markers give the size.")
    assert "2.1% larger." in limit


def test_the_scale_in_force_names_gps_and_not_a_phone():
    own = scale.effective("metric-from-priors", 0.006, [], gps=True)
    assert own["factor"] == 1.0 and own["uncertainty"] == 0.006
    assert "GPS" in own["statement"] and "device" not in own["statement"]
    checked = scale.effective("metric-from-priors", 0.006, [scale.Estimate(1.0, 0.01)], gps=True)
    assert "the GPS in the photographs' files" in checked["statement"]
    assert "not checked" not in checked["statement"] and "phone" not in checked["statement"]
    assert "device's own pose" in scale.effective("metric-from-priors", None, [])["statement"]
    sheet = {"scale": {"state": "metric-from-priors", "gps": judged_stats()}}
    assert measure_api._sheet_scale(sheet)[1] == sheet["scale"]["gps"]["uncertainty_rel"]


def test_the_coach_does_not_ask_a_gps_model_for_a_size():
    def titles(said: dict) -> list[str]:
        facts = SimpleNamespace(sheet={"scale": said}, cannot=lambda *a: None)
        return [f["id"] + " " + f["title"] for f in findings.size(facts)]

    gps_sized = {"state": "metric-from-priors", "statement": "s", "gps": judged_stats()}
    (title,) = titles(gps_sized)
    assert title.startswith("size-not-checked") and "GPS" in title and "phone" not in title
    (title,) = titles({"state": "metric-from-priors", "statement": "s"})
    assert "phone" in title


def test_the_scale_answer_says_when_its_metres_are_gps():
    assert scale.effective("metric-from-priors", 0.006, [], gps=True)["gps"] is True
    assert scale.effective("metric-from-priors", None, [])["gps"] is False
    assert scale.effective("scaled-by-markers", 0.01, [], gps=True)["gps"] is False


def test_the_statement_says_how_far_apart_they_are_and_never_how_good_the_size_is():
    found = {
        "residual_m": {"horizontal": {"median": 0.8}, "vertical": {"median": 1.5}},
        "extent_m": 250.4,
        "uncertainty_rel": 0.008,
    }
    words = gps.statement(found)
    assert "differ by 0.8 m sideways and 1.5 m in height, over 250 m" in words
    assert words.endswith(gps.UNKNOWN_ERROR) and "%" not in words
