"""The two files of check points, read strictly: what is no number and what is no comma."""

import pytest

from recon.ruler import control_points


@pytest.mark.parametrize("number", ["1_0", "\u0661\u0660", "\uff11"])
def test_only_plain_digits_are_a_number(number):
    with pytest.raises(ValueError, match="line 2 holds no number"):
        control_points.parse_points(f"a,1,2,3\nb,{number},2,3\n", "points file")


@pytest.mark.parametrize(("mark", "called"), [(";", "';'"), ("\t", "tabs")])
def test_another_separator_is_named(mark, called):
    text = mark.join(["a", "1", "2", "3"]) + "\n"
    with pytest.raises(ValueError, match=f"this file seems to use {called} between values"):
        control_points.parse_points(text, "points file")


def test_map_coordinates_in_millimetres_pass():
    found = control_points.parse_points("a,500000000,9999000000,120000\n", "points file")
    assert found["a"][1] == 9_999_000_000
    with pytest.raises(ValueError, match="out of range"):
        control_points.parse_points("a,1,2,1e12\n", "points file")
