"""The sharpest threat (PRD-0004): a mark led by the survey checks nothing. No marking answer
holds a surveyed position, a pixel made from one, an order of photographs made from one, or an
error against the survey."""

import json

import marks_helpers as m
import numpy as np
import pytest
from fastapi.testclient import TestClient

from recon.service import check_points


@pytest.fixture
def client(tmp_path):
    with TestClient(m.made(tmp_path), headers=m.AUTH) as c:
        yield c


def answers(client, pid):
    """Every marking answer there is for the project, as sent."""
    texts = [client.get(f"{m.API}/projects/{pid}/check-points/marks").text]
    for label in m.LABELS:
        url = f"{m.API}/projects/{pid}/check-points/marks/point"
        texts.append(client.get(url, params={"label": label}).text)
    return texts


def numbers(found):
    if isinstance(found, dict):
        for key, value in found.items():
            assert not {"error", "survey", "survey_at", "at", "origin", "fit"} & {key} or (
                value is None
            ), key
            yield from numbers(value)
    elif isinstance(found, list):
        for value in found:
            yield from numbers(value)
    elif isinstance(found, float | int) and not isinstance(found, bool):
        yield float(found)


def test_no_answer_holds_a_surveyed_coordinate_or_an_error_against_one(client):
    pid = m.start(client)
    wrong = m.scene.surveyed()
    wrong[4] += [0.0, 0.0, 0.05]  # so that there is an error to leak
    m.give(client, pid, points=m.scene.points_csv(wrong))
    for label in m.LABELS:
        m.mark_all(client, pid, [label], [0, 1, 2])
    report = m.report(client, pid)
    errors = [r["error"] for r in report["result"]["points"] if r["error"] is not None]
    errors += [report["result"]["error"]["max"], report["result"]["error"]["median"]]
    survey_at = [v for r in report["result"]["points"] for v in r["survey_at"] or []]
    known = [*wrong.ravel(), *errors, *report["placement"]["origin"], *survey_at]
    known += [report["placement"]["fit"]["scale"]] if report["placement"]["fit"] else []
    known = [v for v in known if abs(v) > 1e-3 and abs(v - 1) > 1e-3]
    for text in answers(client, pid):
        for number in numbers(json.loads(text)):
            assert all(abs(number - v) > 1e-6 * max(1.0, abs(v)) for v in known), number


def test_another_survey_changes_no_guide_and_no_order_of_photographs(client):
    pid = m.start(client)
    m.mark(client, pid, "P1", 0)
    m.mark_all(client, pid, ["P2"], [0, 1])
    m.mark_all(client, pid, ["P3"], [0, 1, 2])

    def views():
        out = []
        for label in m.LABELS:
            view = m.point(client, pid, label)
            out.append(json.dumps([view["photographs"], view["quality"], view["marks"]]))
        return out

    first = views()
    rng = np.random.default_rng(5)
    other = rng.uniform(-1000, 1000, m.scene.TARGETS.shape)
    m.give(client, pid, points=m.scene.points_csv(other))
    assert views() == first


def test_shown_is_what_the_server_showed_before_the_mark(client):
    pid = m.start(client)
    body = m.body("P1", 0, m.run_of(client, pid)) | {"shown": "ring"}
    got = client.put(f"{m.API}/projects/{pid}/check-points/marks", json=body)
    assert got.status_code == 422  # a client cannot say it
    shown = []
    for index in (0, 1, 2):
        view = m.mark(client, pid, "P1", index)
        shown.append(next(r["shown"] for r in view["marks"] if r["photo_id"] == m.photo_id(index)))
    assert shown == ["none", "line", "ring"]
    # A nudge keeps the most that was ever shown of the point there.
    again = m.mark(client, pid, "P1", 0)
    assert next(r["shown"] for r in again["marks"] if r["photo_id"] == m.photo_id(0)) == "ring"
    note = "2 marks were made with a ring from earlier marks shown."
    assert note in m.report(client, pid)["placement"]["notes"]


def late(view):
    return {r["photo_id"]: r["after_figure"] for r in view["marks"]}


NOTE = "1 check point was marked again after its error could be seen."


def one_held_and_marked(client):
    """P6 held back by hand, the controls marked and then the check point, no answer with an
    error asked for in between."""
    pid = m.start(client)
    body = {"placed": True, "roles": {"P6": "check"}}
    assert client.put(f"{m.API}/projects/{pid}/check-points/roles", json=body).status_code == 200
    for label in ("P1", "P2", "P3", "P6"):
        m.mark_all(client, pid, [label], [2, 3])
    m.mark(client, pid, "P6", 4)
    check_points.wait_for_records()  # the record computes the figure and serves it to nobody
    return pid


def test_marking_alone_sets_no_flag_though_the_error_could_be_computed(client):
    pid = one_held_and_marked(client)
    assert not any(late(m.point(client, pid, "P6")).values())
    assert NOTE not in m.report(client, pid)["placement"]["notes"]


def by_report(client, pid):
    assert m.report(client, pid)["result"]["error"] is not None


def by_datasheet(client, pid):
    limits = client.get(f"{m.API}/projects/{pid}/datasheet").json()["limits"]
    assert any(x.startswith("At 1 check point: ") for x in limits)


def by_photographs(client, pid):
    url = f"{m.API}/projects/{pid}/check-points/photographs"
    got = client.get(url, params={"point": "P6"}).json()
    assert got["photographs"][0]["survey"] is not None


@pytest.mark.parametrize("served", [by_report, by_datasheet, by_photographs])
def test_a_mark_changed_after_its_error_was_served_is_flagged(client, served):
    pid = one_held_and_marked(client)
    served(client, pid)
    x, y = m.at(4, "P6")
    again = m.mark(client, pid, "P6", 4, pixel=(x + 2, y))
    assert late(again) == {m.photo_id(2): False, m.photo_id(3): False, m.photo_id(4): True}
    assert NOTE in m.report(client, pid)["placement"]["notes"]


def test_deleting_and_marking_again_does_not_clear_it(client):
    pid = one_held_and_marked(client)
    m.report(client, pid)
    for index in (2, 3, 4):
        assert m.unmark(client, pid, "P6", index).status_code == 200
    assert NOTE in m.report(client, pid)["placement"]["notes"]  # removing alone is a change
    assert late(m.mark(client, pid, "P6", 2)) == {m.photo_id(2): True}


def roles(client, pid, changes, placed=True):
    body = {"placed": placed, "roles": changes}
    assert client.put(f"{m.API}/projects/{pid}/check-points/roles", json=body).status_code == 200


def test_setting_a_check_point_aside_and_back_hides_nothing(client):
    pid = one_held_and_marked(client)
    m.report(client, pid)
    roles(client, pid, {"P6": "aside"})
    x, y = m.at(4, "P6")
    again = m.mark(client, pid, "P6", 4, pixel=(x + 2, y))
    roles(client, pid, {"P6": "check"})
    assert late(again)[m.photo_id(4)] is True
    assert NOTE in m.report(client, pid)["placement"]["notes"]


CONTROL = "1 control point was marked again after a check error could be seen."


def test_a_control_point_moved_after_a_check_error_was_served_is_flagged(client):
    pid = one_held_and_marked(client)
    m.report(client, pid)
    x, y = m.at(2, "P1")
    moved = m.mark(client, pid, "P1", 2, pixel=(x + 2, y))
    assert late(moved)[m.photo_id(2)] is True
    notes = m.report(client, pid)["placement"]["notes"]
    assert CONTROL in notes and NOTE not in notes


def test_hiding_the_check_points_does_not_hide_a_tuned_control(client):
    pid = one_held_and_marked(client)
    m.report(client, pid)
    roles(client, pid, {"P6": "aside"})
    x, y = m.at(2, "P1")
    m.mark(client, pid, "P1", 2, pixel=(x + 2, y))
    roles(client, pid, {"P6": "check"})
    assert CONTROL in m.report(client, pid)["placement"]["notes"]


def test_a_control_mark_removed_after_a_check_error_was_served_is_said(client):
    pid = one_held_and_marked(client)
    m.report(client, pid)
    assert m.unmark(client, pid, "P1", 2).status_code == 200
    assert CONTROL in m.report(client, pid)["placement"]["notes"]


def test_a_first_marking_of_a_point_without_a_position_does_not_count(client):
    pid = one_held_and_marked(client)
    m.report(client, pid)
    first = m.mark(client, pid, "P4", 2)
    second = m.mark(client, pid, "P4", 4)
    assert not any(late(second).values()) and not any(late(first).values())
    assert CONTROL not in m.report(client, pid)["placement"]["notes"]
    third = m.mark(client, pid, "P4", 5)  # it had a position: an addition counts
    assert late(third)[m.photo_id(5)] is True
    assert CONTROL in m.report(client, pid)["placement"]["notes"]


def one_frame(client, pid):
    """The scene's pass says its cameras were turned apart from the fused surface: here they were
    not, so that the points size the model."""
    project = client.app.state.store.get(pid)
    path = project.latest_reconstruction("full", status="done") / "datasheet.json"
    sheet = json.loads(path.read_text())
    del sheet["sfm"]["upright"]
    path.write_text(json.dumps(sheet))


def test_a_scale_that_carries_the_check_error_is_recorded_as_served(client):
    pid = one_held_and_marked(client)
    one_frame(client, pid)
    got = client.get(f"{m.API}/projects/{pid}/scale").json()
    assert got["state"] == "from-points" and got["uncertainty"] is not None
    x, y = m.at(4, "P6")
    assert late(m.mark(client, pid, "P6", 4, pixel=(x + 2, y)))[m.photo_id(4)] is True


HIDDEN = "not shown: this project's folder cannot be written"


def test_an_error_that_cannot_be_recorded_as_served_is_not_served(client, monkeypatch):
    pid = one_held_and_marked(client)
    one_frame(client, pid)

    def refuse(*a, **kw):
        raise PermissionError("read only")

    monkeypatch.setattr(check_points, "write_marks", refuse)
    said = m.report(client, pid)
    assert said["result"]["error"] is None
    assert all(r["error"] is None and r["survey_at"] is None for r in said["result"]["points"])
    assert HIDDEN in said["placement"]["line"] and HIDDEN in said["limit"]
    limits = client.get(f"{m.API}/projects/{pid}/datasheet").json()["limits"]
    assert any(HIDDEN in x for x in limits) and not any("At 1 check point" in x for x in limits)
    url = f"{m.API}/projects/{pid}/check-points/photographs"
    got = client.get(url, params={"point": "P6"}).json()
    assert all(s["survey"] is None for s in got["photographs"])
    scale = client.get(f"{m.API}/projects/{pid}/scale").json()
    assert scale["uncertainty"] is None
