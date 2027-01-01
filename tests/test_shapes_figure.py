import math

import pytest

from recon.project.scale import end_sigma
from recon.shapes.figure import Size, angle_figure, figure, rounded, spot_sigma


def test_size_part_grows_with_the_dimension():
    size = Size(2.0, 0.01)
    for dimension, unit in ((1, "m"), (2, "m2"), (3, "m3")):
        got = figure(10.0, 0.0, size, dimension)
        assert got.unit == unit
        assert got.raw == pytest.approx(10.0 * 2.0**dimension)
        assert got.raw_sigma == pytest.approx(dimension * 0.01 * got.raw)


def test_picking_adds_in_quadrature_and_follows_the_size():
    got = figure(10.0, 0.3, Size(2.0, 0.02), 1)
    assert got.raw_sigma == pytest.approx(math.hypot(0.6, 0.4))
    assert got.uncertainty == 2.0  # 2 sigma = 1.44: 1 would state a third less
    assert got.value == 20.0


def test_without_a_size_the_figure_is_in_model_units():
    got = figure(10.0, 0.1, Size(None), 2)
    assert (got.unit, got.raw) == ("u2", 10.0)
    assert got.raw_sigma == pytest.approx(0.1)
    assert "no_size" in got.reasons


def test_a_size_nothing_checks_gives_no_uncertainty():
    got = figure(10.0, 0.1, Size(2.0, None), 1)
    assert got.value == 20.0
    assert got.uncertainty is None
    assert "size_not_checked" in got.reasons


def test_unknown_picking_gives_no_uncertainty_and_keeps_the_reason():
    got = figure(10.0, None, Size(1.0, 0.01), 1, ("up_unknown",))
    assert got.uncertainty is None
    assert got.reasons == ("up_unknown",)


@pytest.mark.parametrize(
    ("value", "shown", "figures", "expected"),
    [
        (12.3456, 0.0204, None, (12.35, 0.02)),
        (12.3456, 0.0234, None, (12.35, 0.03)),
        (1234.5, 37.0, None, (1230.0, 40.0)),
        (12.3456, 0.149, None, (12.3, 0.2)),  # to the nearest would state a third less
        (12.3456, 0.96, None, (12.0, 1.0)),
        (12345.0, 3.0, 3, (12300.0, 100.0)),  # three figures at most; never stated finer
        (123.456, 10.0, 3, (120.0, 10.0)),  # beyond 5 %: two figures
        (0.0, 0.02, 3, (0.0, 0.02)),
        (12.3456, None, None, (12.3, None)),
    ],
)
def test_rounding(value, shown, figures, expected):
    assert rounded(value, shown, figures) == pytest.approx(expected)


def test_angles_are_whole_degrees():
    got = angle_figure(44.6, 0.2)
    assert (got.value, got.uncertainty, got.unit) == (45.0, 1.0, "deg")
    assert angle_figure(44.6, None, ("up_unknown",)).uncertainty is None


def test_spot_sigma_is_the_rule_of_scale():
    assert spot_sigma(4.0, 0.001, 0.02) == end_sigma(4.0, 0.001, 0.02)
