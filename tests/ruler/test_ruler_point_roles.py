"""Which surveyed points place a model and which check it (ADR-0049), and the figures of each."""

import json

import numpy as np
import pytest

from recon.ruler import control_points
from recon.ruler.load import Camera

SEEN = ("a.jpg", "b.jpg")


def grid(columns: int, rows: int, offset=(455.0, 434.0, 38.0)) -> dict[str, np.ndarray]:
    """Points labelled row by row, as a survey walks them."""
    found = [
        np.array([3.0 * c, 2.0 * r, 0.1 * ((c * r) % 3)]) + offset
        for r in range(rows)
        for c in range(columns)
    ]
    return {f"{i + 1:02d}": p for i, p in enumerate(found)}


def seen(surveyed, photographs=SEEN, pixel=(1.0, 2.0)):
    return [(name, label, np.array(pixel)) for label in surveyed for name in photographs]


def held(roles):
    return sorted(n for n, r in roles.items() if r == "check")


def test_ten_points_are_all_control_and_eleven_hold_four():
    ten = grid(5, 2)
    assert set(control_points.default_roles(ten, seen(ten)).values()) == {"control"}
    eleven = ten | {"11": np.array([460.0, 440.0, 39.0])}
    roles = control_points.default_roles(eleven, seen(eleven))
    assert len(held(roles)) == 4 and list(roles.values()).count("control") == 7


@pytest.mark.parametrize(("count", "check"), [(12, 4), (22, 7), (29, 10), (63, 21)])
def test_about_a_third_are_held_from_eleven_on(count, check):
    points = grid(count, 1)
    points = {n: p + np.array([0, (int(n) * 7) % 11, 0]) for n, p in points.items()}
    roles = control_points.default_roles(points, seen(points))
    assert len(held(roles)) == check and len(roles) == count


def test_a_point_seen_in_one_photograph_is_not_a_candidate():
    points = grid(4, 3)
    observations = [o for o in seen(points) if not (o[1] == "03" and o[0] == "b.jpg")]
    observations.append(("A.JPG", "03", np.array([1.0, 2.0])))  # the same photograph again
    roles = control_points.default_roles(points, observations)
    assert "03" not in roles and len(held(roles)) == 4


def test_the_default_split_is_the_same_whatever_the_order_of_the_file():
    points = grid(6, 5)
    first = control_points.default_roles(points, seen(points))
    rng = np.random.default_rng(3)
    for _ in range(5):
        labels = list(points)
        rng.shuffle(labels)
        shuffled = {n: points[n] for n in labels}
        observations = seen(shuffled)
        rng.shuffle(observations)
        assert control_points.default_roles(shuffled, observations) == first


def test_held_points_lie_on_more_than_one_side():
    points = grid(6, 4)
    checks = np.array([points[n] for n in held(control_points.default_roles(points, seen(points)))])
    middle = np.mean(list(points.values()), axis=0)
    for axis in (0, 1):
        assert (checks[:, axis] < middle[axis]).any() and (checks[:, axis] > middle[axis]).any()


def test_the_split_does_not_depend_on_the_model():
    points = grid(5, 4)
    first = control_points.default_roles(points, seen(points))
    other = seen(points, ("x.jpg", "y.jpg", "z.jpg"), pixel=(900.0, 4.0))
    assert control_points.default_roles(points, other) == first


def test_a_kept_role_stays_and_only_new_labels_are_assigned():
    points = grid(5, 3)
    kept = dict.fromkeys(points, "control") | {"01": "aside", "02": "check"}
    more = points | {f"n{i}": np.array([450.0 + 4 * i, 450.0, 38.0]) for i in range(6)}
    roles = control_points.default_roles(more, seen(more), kept)
    assert all(roles[n] == kept[n] for n in points)
    # 21 candidates ask for 7 check points; one is kept, so 6 of the 6 new ones.
    assert held(roles) == ["02", *(f"n{i}" for i in range(6))]
    none = control_points.default_roles(more, seen(more), kept | {"02": "control"}, hold=False)
    assert held(none) == []


def on_a_model(surveyed, scale=2.0):
    """Model positions of the points: the survey scaled down about its own corner."""
    corner = next(iter(surveyed.values()))
    return {n: (p - corner) / scale for n, p in surveyed.items()}


def test_only_the_point_judged_is_left_out_of_its_fit():
    points = grid(4, 3)
    positions = on_a_model(points)
    positions["06"] = positions["06"] + [0, 0, 0.5]  # two that do not fit
    positions["07"] = positions["07"] + [0, 0.4, 0]
    labels = list(points)
    mine = np.array([positions[n] for n in labels])
    theirs = np.array([points[n] for n in labels])
    fits = control_points.left_out_fits(labels, mine, theirs)
    for i, label in enumerate(labels):
        rest = np.arange(len(labels)) != i
        plain, _ = control_points._plain(mine[rest], theirs[rest])
        assert fits[label].scale == pytest.approx(plain.scale, rel=1e-12)


def test_the_placement_drops_no_control_point():
    points = grid(4, 3)
    positions = on_a_model(points)
    positions["06"] = positions["06"] + [0, 0, 0.1]
    roles = dict.fromkeys(points, "control")
    found = control_points.placed(points, positions, roles)
    plain, _ = control_points._plain(
        np.array(list(positions.values())), np.array(list(points.values()))
    )
    assert found["fit"].scale == pytest.approx(plain.scale)
    assert found["far"] == ["06"] and found["state"] == "placed" and not found["checked"]


def camera(rotation):
    return Camera("r", "p", rotation, np.zeros(3), 1, 1, 0, 0, 10, 10)


def test_up_of_the_cameras_is_up_for_a_level_and_a_downward_photograph():
    level = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], float)  # looks along +y, up is +z
    down = np.array([[1, 0, 0], [0, -1, 0], [0, 0, -1]], float)
    for rotation in (level, down):
        up = control_points.cameras_up([camera(rotation)])
        assert up[2] > 0.7
    assert control_points.cameras_up([]) is None


def said(**more):
    return json.dumps({"format": 1, "placed": True, "roles": {"a": "check"}} | more)


def test_a_kept_roles_file_is_read():
    found = control_points.parse_roles(said(chosen="person", coords={"a": "ff"}), "roles.json")
    assert found == {
        "placed": True,
        "chosen": "person",
        "roles": {"a": "check"},
        "coords": {"a": "ff"},
    }


@pytest.mark.parametrize(
    "text",
    [
        "",
        "[1]",
        "[" * 100_000,
        said(format=2),
        said(format=True),
        said(placed=1),
        said(chosen="nobody"),
        said(roles=["a"]),
        said(roles={"a": "pilot"}),
        said(roles={"": "check"}),
        said(roles={"a" * 101: "check"}),
        said(coords={"a": 5}),
        said(coords={"a": "f" * 65}),
        said(extra=1),
    ],
)
def test_a_roles_file_that_is_not_one_is_refused(text):
    with pytest.raises(ValueError, match="not a file of point roles"):
        control_points.parse_roles(text, "roles.json")
