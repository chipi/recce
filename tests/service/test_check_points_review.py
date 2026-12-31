"""Faults a review found in check points (ADR-0048): what the one line says of the model's size and
of a survey it does not fit, what a broken file puts into it, and when figures are computed."""

import threading
import time

import pytest
import test_check_points as ring
from test_check_points import (
    SHIFT,
    TURN,
    give,
    limits,
    observations_csv,
    points_csv,
    read,
    solved_pass,
    surveyed,
)

from recon.service import check_points
from recon.similarity import umeyama

# The ring's fixtures, under their own names.
app, client, pid = ring.app, ring.client, ring.pid

_NO_SIZE = (
    "The model has no size. The comparison sized it for this check only; the model itself still"
    " has no size."
)


def line_of(client, pid):
    (line,) = [
        x
        for x in limits(client, pid)
        if "surveyed" in x or "accuracy" in x or "fit these points" in x
    ]
    assert line == read(client, pid)["limit"]
    return line


def as_built(points=ring.ON_MODEL):
    """The survey of a model that is exactly to size: a model unit is 1 m."""
    return points @ TURN.T + SHIFT


def test_the_line_of_a_sized_model_says_how_its_size_compares(client, app, pid):
    solved_pass(app, pid, state="metric-from-priors")
    give(client, pid, points_csv(as_built() / 1.04), observations_csv())
    size = read(client, pid)["result"]["size"]
    assert size["words"] == "The model is 4% larger than the points say."
    line = line_of(client, pid)
    assert line.startswith("Checked at 6 of 6 surveyed points")
    assert line.endswith(f"largest. {size['words']}")


def test_the_line_of_an_unsized_model_says_the_fit_sized_it(client, app, pid):
    solved_pass(app, pid)
    give(client, pid, points_csv(), observations_csv())
    assert line_of(client, pid).endswith(f"largest. {_NO_SIZE}")


def test_the_line_with_an_unknown_unit_says_the_fit_sized_it(client, app, pid):
    solved_pass(app, pid, state="metric-from-priors")
    give(client, pid, points_csv(), observations_csv(), unit="unknown")
    assert line_of(client, pid).endswith(
        "The unit of the points is not given, so the model's size is not compared with theirs:"
        " the fit sized the model for this check only."
    )


def test_a_size_agreement_is_never_stated_finer_than_the_points_resolve(client, app, pid):
    solved_pass(app, pid, state="metric-from-priors")
    moved = as_built()
    moved[2] += [0, 0, 0.02]
    moved[4] -= [0, 0.02, 0]
    give(client, pid, points_csv(moved), observations_csv())
    result = read(client, pid)["result"]
    words = result["size"]["words"]
    assert words.startswith("The model's size and the points' agree within ")
    said = float(words.rsplit(" ", 1)[1].rstrip(".%"))
    assert abs(result["size"]["percent"]) < said
    assert said > 0.5


@pytest.mark.parametrize("broken", [b"\xff\xfe\x00", None])
def test_no_exception_text_of_a_file_that_cannot_be_read_is_shown(
    client, app, pid, monkeypatch, broken
):
    solved_pass(app, pid)
    give(client, pid, points_csv(), observations_csv())
    path = app.state.store.get(pid).path / "references" / "check_points" / "points.csv"
    if broken:
        path.write_bytes(broken)
    else:
        real = type(path).read_bytes

        def refused(self):
            if self.name == "points.csv":
                raise PermissionError(13, "Permission denied", "/home/someone/points.csv")
            return real(self)

        monkeypatch.setattr(type(path), "read_bytes", refused)
    said = read(client, pid)
    assert said["given"]["error"] == "the kept file could not be read"
    assert said["limit"] == "No accuracy check: the kept file could not be read."


def test_requests_at_once_compute_the_figures_once(client, app, pid, monkeypatch):
    rec = solved_pass(app, pid)
    give(client, pid, points_csv(), observations_csv())
    project = app.state.store.get(pid)
    check_points._cache.clear()
    calls, real = [], check_points._computed

    def slow(*args):
        calls.append(1)
        time.sleep(0.2)
        return real(*args)

    monkeypatch.setattr(check_points, "_computed", slow)
    folder = project.reconstruction(rec)
    found = []
    threads = [
        threading.Thread(target=lambda: found.append(check_points.judged(project, folder)))
        for _ in range(4)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(calls) == 1 and len(found) == 4


def test_a_photograph_stored_elsewhere_does_not_discard_the_figures(client, app, pid, monkeypatch):
    rec = solved_pass(app, pid)
    give(client, pid, points_csv(), observations_csv())
    project = app.state.store.get(pid)
    check_points._cache.clear()
    calls, real = [], check_points._computed
    monkeypatch.setattr(check_points, "_computed", lambda *a: (calls.append(1), real(*a))[1])
    folder = project.reconstruction(rec)
    check_points.judged(project, folder)
    other = project.runs_dir / "run-b"
    other.mkdir()
    (other / "images.json").write_text('{"images": [{"file": "images/000000.png"}]}')
    own = project.runs_dir / "run-a" / "images.json"
    own.write_text(own.read_text() + "\n")  # written again, the same records
    check_points.judged(project, folder)
    assert len(calls) == 1
    own.write_text(own.read_text().replace("DSC00000", "OTHER000"))
    check_points.judged(project, folder)
    assert len(calls) == 2


def test_few_points_are_all_fitted_whatever_their_labels_say(client, app, pid):
    solved_pass(app, pid, state="metric-from-priors")
    five = ring.ON_MODEL[:5]
    moved = surveyed(five)
    moved[1] += [0, 0, 0.3]
    seen = observations_csv(only=lambda _, point: point < 5)
    give(client, pid, points_csv(moved), seen)
    first = read(client, pid)["result"]
    # All five take part: a model unit is shown as 1 m, the fit says how many of the survey's.
    fitted, _, _ = umeyama(five, moved)
    assert first["size"]["percent"] == pytest.approx((1 / fitted - 1) * 100, abs=1e-4)
    # The same points under labels that sort the other way round.
    renamed = {f"P{i}": f"Q{4 - i}" for i in range(5)}
    points, observations = points_csv(moved), seen
    for old, new in renamed.items():
        points = points.replace(f"{old},", f"{new},")
        observations = observations.replace(f",{old},", f",{new},")
    give(client, pid, points, observations)
    second = read(client, pid)["result"]
    assert second["size"]["percent"] == pytest.approx(first["size"]["percent"])
    errors = {r["label"]: r["error"] for r in second["points"]}
    for row in first["points"]:
        assert errors[renamed[row["label"]]] == pytest.approx(row["error"])


@pytest.mark.parametrize("usable", [3, 6])
def test_a_model_that_does_not_fit_the_points_is_said_as_that(client, app, pid, usable):
    solved_pass(app, pid)
    mirrored = surveyed() * [1, 1, -1]
    mirrored[:, 0] = mirrored[:, 0] + 3 * (mirrored[:, 2] - mirrored[:, 2].mean())
    mirrored[1] += [4, 0, 0]
    give(client, pid, points_csv(mirrored), observations_csv(only=lambda _, p: p < usable))
    result = read(client, pid)["result"]
    assert result["state"] == "none"
    words = result["misfit"]["words"]
    assert words.startswith("The model does not fit these points: ")
    assert " m apart" in words and "% of their spread" in words
    assert words.endswith("Check the unit, the labels and where each point is seen.")
    assert line_of(client, pid) == words


def test_points_nearly_on_a_line_are_warned_of(client, app, pid, monkeypatch):
    solved_pass(app, pid)
    along = [[t, 0.01 * (i % 2), 0.3] for i, t in enumerate((-0.4, -0.2, 0.0, 0.2, 0.4))]
    monkeypatch.setattr(ring, "ON_MODEL", ring.np.array(along))
    give(client, pid, points_csv(surveyed(ring.ON_MODEL)), observations_csv())
    result = read(client, pid)["result"]
    said = (
        "The points lie nearly on a line: the figure says nothing of the model away from that line."
    )
    assert result["near_line"] == said
    assert said in line_of(client, pid)


def test_each_point_says_how_many_pixels_off_it_is_in_its_photographs(client, app, pid):
    solved_pass(app, pid)
    give(client, pid, points_csv(), observations_csv())
    rows = read(client, pid)["result"]["points"]
    assert all(0 <= r["pixels"] < 0.01 for r in rows)
