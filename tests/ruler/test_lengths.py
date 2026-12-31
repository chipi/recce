"""Lengths between surveyed points that a model did not use (ADR-0052): what is counted, what is
never left out, and what a point taken out would leave."""

import itertools

import numpy as np
import pytest

from recon.ruler import lengths

SCALE = 2.0
# Six control points over the model, four check points.
MODEL = {
    f"C{i}": np.array(p, float)
    for i, p in enumerate([[0, 0, 0], [4, 0, 0], [0, 3, 0], [4, 3, 1], [2, 1, 2], [1, 2, 1]])
} | {
    f"T{i}": np.array(p, float)
    for i, p in enumerate([[1, 0, 0], [3, 0, 0], [3, 2, 1], [0.5, 2.5, 0]])
}
ROLES = {n: "control" if n.startswith("C") else "check" for n in MODEL}


def surveyed(**moved):
    at = {n: SCALE * p + [100.0, 200.0, 50.0] for n, p in MODEL.items()}
    for name, by in moved.items():
        at[name] = at[name] + by
    return at


def found(survey, roles=ROLES, far=()):
    return lengths.tested(survey, MODEL, roles, SCALE, list(far))


def test_every_pair_of_check_points_is_a_length_and_no_control_point_ends_one():
    said = found(surveyed())
    ends = {frozenset((r["from"], r["to"])) for r in said["rows"]}
    checks = ["T0", "T1", "T2", "T3"]
    assert ends == {frozenset(p) for p in itertools.combinations(checks, 2)}
    assert said["count"] == 6
    assert said["worst"] == pytest.approx(0.0, abs=1e-9)


def test_the_longest_comes_first_and_holds_both_lengths_and_both_ends():
    survey = surveyed(T1=[0.1, 0, 0])
    said = found(survey)
    assert [r["survey"] for r in said["rows"]] == sorted(
        (r["survey"] for r in said["rows"]), reverse=True
    )
    row = next(r for r in said["rows"] if {r["from"], r["to"]} == {"T0", "T1"})
    assert row["survey"] == pytest.approx(4.1)
    assert row["model"] == pytest.approx(4.0)
    assert row["difference"] == pytest.approx(-0.1)
    ends = {row["from"]: row["a"], row["to"]: row["b"]}
    assert np.allclose(ends["T1"], MODEL["T1"])


def test_a_doubtful_check_point_is_counted_and_sets_the_worst():
    survey = surveyed(T1=[0.5, 0, 0])
    said = found(survey, far=["T1"])
    assert said["count"] == 6
    assert said["worst"] == pytest.approx(max(abs(r["difference"]) for r in said["rows"]))
    assert said["worst"] > 0.4
    assert said["without"]["T1"]["count"] == 3
    assert said["without"]["T1"]["worst"] == pytest.approx(0.0, abs=1e-9)


def test_only_a_person_sets_a_point_aside():
    survey = surveyed(T1=[0.5, 0, 0])
    said = found(survey, ROLES | {"T1": "aside"})
    assert said["count"] == 3
    assert all("T1" not in (r["from"], r["to"]) for r in said["rows"])


def test_a_control_point_that_stands_out_is_taken_from_the_fit():
    survey = surveyed(C1=[0.6, 0, 0])
    bent = lengths.tested(survey, MODEL, ROLES, 2.05, ["C1"])
    assert bent["worst"] > 0.05
    # Without it the other control points fit exactly, at the true scale.
    assert bent["without"]["C1"] == {"count": 6, "worst": pytest.approx(0.0, abs=1e-9)}


def test_a_point_with_no_position_and_fewer_than_two_checks_give_no_length():
    positions = {n: p for n, p in MODEL.items() if n not in ("T1", "T2", "T3")}
    said = lengths.tested(surveyed(), positions, ROLES, SCALE, [])
    assert said["count"] == 0 and said["rows"] == [] and said["worst"] is None


def test_many_check_points_list_the_longest_and_the_worst_and_count_all():
    positions = {f"T{i}": np.array([i, (i % 5) * 0.7, 0.0]) for i in range(30)}
    positions |= {n: MODEL[n] for n in MODEL if n.startswith("C")}
    roles = {n: "control" if n.startswith("C") else "check" for n in positions}
    survey = {n: SCALE * p for n, p in positions.items()}
    survey["T7"] = survey["T7"] + [0.0, 0.0, 5.0]
    said = lengths.tested(survey, positions, roles, SCALE, [])
    assert said["count"] == 435
    assert len(said["rows"]) <= lengths.MOST_ROWS + 1
    assert said["worst"] == pytest.approx(max(abs(r["difference"]) for r in said["rows"]))


def test_known_lengths_are_each_sized_by_the_others():
    given = [(1.0, 1.0, 0.002), (2.0, 2.0, 0.002), (1.5, 1.0, 0.002)]
    said = lengths.by_the_others(given)
    assert said[2]["others"] == pytest.approx(1.0)
    assert [s["disagrees"] for s in said] == [False, False, True]
    assert lengths.by_the_others(given[:1]) == [{"others": None, "disagrees": False}]
    two = lengths.by_the_others([given[0], given[2]])
    assert [s["disagrees"] for s in two] == [True, True]
