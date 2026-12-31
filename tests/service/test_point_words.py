"""The words of a placed model's figures (ADR-0049), and of a unit that looks wrong."""

import pytest

from recon.project import scale
from recon.service import point_words


def placement(errors, given):
    values = sorted(errors)
    error = {
        "median": (values[(len(values) - 1) // 2] + values[len(values) // 2]) / 2,
        "max": values[-1],
        "points": len(values),
    }
    return {
        "state": "placed",
        "checked": True,
        "error": error,
        "controls": {"given": 8, "used": 8},
        "checks": {"given": given, "used": len(values)},
    }


@pytest.mark.parametrize(
    ("errors", "given", "said"),
    [
        ([0.03], 1, "At 1 check point: off by 30 mm."),
        ([0.03], 3, "At 1 of 3 check points: off by 30 mm."),
        ([0.03, 0.05], 2, "At 2 check points: off by 30 mm and 50 mm."),
        ([0.05, 0.03], 5, "At 2 of 5 check points: off by 30 mm and 50 mm."),
        ([0.01, 0.02, 0.05], 3, "At 3 check points: 20 mm typical (median), 50 mm largest."),
        ([0.01, 0.02, 0.05], 5, "At 3 of 5 check points: 20 mm typical (median), 50 mm largest."),
    ],
)
def test_check_points_no_pass_can_use_are_counted_in_the_first_line(errors, given, said):
    first = point_words.line(placement(errors, given), "m", None, None)
    assert first == f"{said} Placed on 8 control points."
    shown = placement(errors, given) | {"far": [], "aside": [], "moved": {}, "flipped": False}
    assert point_words.limit(first, shown, "").startswith(said)


def points(factor):
    return {"factor": factor, "relative": None, "controls": 4}


@pytest.mark.parametrize(
    ("base", "factor", "said"),
    [
        (
            "metric-from-priors",
            1000.0,
            "The points' size differs from the phone's positions by 1000 times: check the unit of"
            " the points.",
        ),
        (
            "scaled-by-markers",
            0.3048,
            "The points' size differs from the printed markers by 3.3 times: check the unit of the"
            " points.",
        ),
        ("metric-from-priors", 1.19, None),
        ("metric-from-priors", 0.84, None),
    ],
)
def test_a_wrong_unit_is_said(base, factor, said):
    statement = scale.effective(base, None, [], points=points(factor))["statement"]
    if said is None:
        assert "check the unit" not in statement
    else:
        assert statement.endswith(said), statement


def test_a_typed_distance_and_gps_name_a_wrong_unit_too():
    typed = [scale.Estimate(1.0, 0.01)]
    statement = scale.effective("arbitrary", None, typed, points=points(1000))["statement"]
    assert "differs from your distance by 1000 times" in statement
    statement = scale.effective("metric-from-priors", None, [], gps=True, points=points(0.001))[
        "statement"
    ]
    assert "differs from the GPS in the photographs' files by 1000 times" in statement
