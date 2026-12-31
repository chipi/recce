"""The lengths the Studio shows as tested, and the lengths a person gave (ADR-0052): who gets
them, and that showing an error against the survey is recorded (ADR-0050)."""

import itertools
import json

import bars_helpers as b
import marks_helpers as m
import numpy as np
import pytest
import test_check_points as ring
import test_control_points as cp
from fastapi.testclient import TestClient
from test_check_points import API, solved_pass
from test_roles import phone

from recon.service import check_points

# The ring's fixtures, under their own names.
app, client, pid, twelve = ring.app, ring.client, ring.pid, cp.twelve


def checks_of(said):
    return cp.of(said, "check")


def report(client, pid, who=None):
    return (who or client).get(f"{API}/projects/{pid}/check-points").json()


def kept_marks(app, pid):
    path = app.state.store.get(pid).path / "references/check_points/marks.json"
    return json.loads(path.read_text()) if path.is_file() else {}


def moved(label, by=0.1):
    at = cp.survey()
    at[int(label[1:])] += [0, 0, by]
    return at


def test_the_answer_holds_the_lengths_between_check_points(client, app, pid):
    solved_pass(app, pid)
    said = cp.give(client, pid)
    checks = checks_of(said)
    found = said["lengths"]
    assert found["count"] == len(list(itertools.combinations(checks, 2))) == 6
    assert {r[k] for r in found["rows"] for k in ("from", "to")} == set(checks)
    first = found["rows"][0]
    at = cp.survey()
    ends = [at[int(first[k][1:])] for k in ("from", "to")]
    assert first["survey"] == pytest.approx(np.linalg.norm(ends[0] - ends[1]))
    assert first["model"] == pytest.approx(first["survey"], abs=1e-4)
    assert np.allclose(first["a"], cp.GRID[int(first["from"][1:])], atol=1e-5)
    assert found["worst"] < 1e-4


def test_a_check_point_that_stands_out_stays_in_the_worst(client, app, pid):
    solved_pass(app, pid)
    bad = checks_of(cp.give(client, pid))[0]
    said = cp.give(client, pid, moved(bad))
    assert cp.rows(said)[bad]["far"]
    found = said["lengths"]
    assert found["count"] == 6 and found["worst"] > 0.02
    assert found["without"][bad]["worst"] < 1e-4 < found["worst"]


def test_showing_a_length_is_recorded_as_showing_an_error(client, app, pid):
    solved_pass(app, pid)
    checks = checks_of(cp.give(client, pid))
    assert set(checks) <= set(kept_marks(app, pid)["seen"])
    path = app.state.store.get(pid).path / "references/check_points/marks.json"
    path.unlink()
    report(client, pid)
    assert set(checks) <= set(kept_marks(app, pid)["seen"])


def test_no_length_is_served_where_showing_it_cannot_be_recorded(client, app, pid, monkeypatch):
    solved_pass(app, pid)
    cp.give(client, pid)
    (app.state.store.get(pid).path / "references/check_points/marks.json").unlink()

    def refuse(*args, **kwargs):
        raise OSError("read only")

    monkeypatch.setattr(check_points, "write_marks", refuse)
    found = report(client, pid)["lengths"]
    assert set(found) == {"withheld"} and "cannot be written" in found["withheld"]


def test_a_placed_model_with_no_check_point_has_no_tested_length(client, app, pid):
    solved_pass(app, pid)
    cp.give(client, pid)
    said = cp.roles(client, pid, roles={n: "control" for n in checks_of(report(client, pid))})
    assert said["lengths"] is None


def test_no_placement_no_length(client, app, pid):
    solved_pass(app, pid)
    cp.give(client, pid)
    assert cp.roles(client, pid, placed=False)["lengths"] is None


def test_a_phone_gets_the_figures_and_one_length(client, app, pid):
    solved_pass(app, pid)
    cp.give(client, pid)
    owner = report(client, pid)["lengths"]
    got = report(client, pid, phone(client))["lengths"]
    assert got["count"] == owner["count"] and got["worst"] == owner["worst"]
    assert got["rows"] == owner["rows"][:1] and got["without"] == {}


def test_a_pass_with_two_frames_has_no_length_to_draw(tmp_path):
    with TestClient(m.made(tmp_path), headers=m.AUTH) as c:
        pid = m.start(c, m.scene.observations_csv())
        said = report(c, pid)
        assert said["placement"]["covers"] and said["lengths"] is None


def test_a_phone_gets_no_position_made_of_a_hand_mark(tmp_path):
    with TestClient(m.made(tmp_path), headers=m.AUTH) as c:
        pid = m.start(c)
        b.one_frame(c, pid)
        for label in m.LABELS:
            m.mark_all(c, pid, [label], [0, 1, 2])
        said = c.put(
            f"{m.API}/projects/{pid}/check-points/roles",
            json={"placed": True, "roles": {m.LABELS[-1]: "check", m.LABELS[-2]: "check"}},
        ).json()
        assert said["lengths"]["rows"][0]["a"] is not None
        got = report(c, pid, phone(c))["lengths"]
        assert got["count"] == said["lengths"]["count"]
        assert got["rows"][0]["a"] is None and got["rows"][0]["b"] is None


def known(client, pid, who=None):
    return (who or client).get(f"{b.API}/projects/{pid}/known-lengths")


@pytest.fixture
def reef(tmp_path):
    with TestClient(m.made(tmp_path), headers=m.AUTH) as c:
        yield c


def test_known_lengths_are_told_as_the_others_size_them(reef):
    pid = b.start(reef)
    b.give(reef, pid)
    b.give(reef, pid, "Blue")
    b.give(reef, pid, "Green", length=b.said("Green", b.TIMES * 1.1))
    found = known(reef, pid).json()["lengths"]
    assert found[0]["name"] == "Green" and found[0]["disagrees"]
    assert found[0]["given_m"] == pytest.approx(b.true_length("Green") * b.TIMES * 1.1, abs=1e-5)
    assert found[0]["others_m"] == pytest.approx(b.true_length("Green") * b.TIMES, rel=1e-2)
    assert all(len(f["a"]) == 3 and f["kind"] == "bar" for f in found)
    assert [f["disagrees"] for f in found[1:]] == [False, False]


def test_one_bar_has_no_others(reef):
    pid = b.start(reef)
    b.give(reef, pid)
    (only,) = known(reef, pid).json()["lengths"]
    assert only["others_m"] is None and only["said"].endswith(" m")
    assert only["model_m"] == pytest.approx(only["given_m"], rel=1e-3)


def test_known_lengths_are_the_owners_alone(reef):
    pid = b.start(reef)
    assert known(reef, pid, phone(reef)).status_code == 403
    assert known(reef, pid).json()["lengths"] == []
