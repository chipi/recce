"""The sharpest threat (PRD-0004): a mark led by the survey checks nothing. No marking answer
holds a surveyed position, a pixel made from one, an order of photographs made from one, or an
error against the survey."""

import json

import marks_helpers as m
import numpy as np
import pytest
from fastapi.testclient import TestClient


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
    note = "Later photographs were marked with the point's place from earlier marks shown."
    assert note in m.report(client, pid)["placement"]["notes"]


def late(view):
    return {r["photo_id"]: r["after_figure"] for r in view["marks"]}


def test_a_check_point_marked_after_its_error_could_be_seen_is_flagged(client):
    pid = m.start(client)
    roles = m.report(client, pid)["roles"]
    # Six points are all control; one is held back by hand.
    assert set(roles.values()) == {"control"}
    body = {"placed": True, "roles": {"P6": "check"}}
    assert client.put(f"{m.API}/projects/{pid}/check-points/roles", json=body).status_code == 200
    # Its own two marks, before the model is placed: no error yet.
    m.mark_all(client, pid, ["P6"], [2, 3])
    for label in ("P1", "P2", "P3"):
        m.mark_all(client, pid, [label], [2, 3])
    assert m.report(client, pid)["result"]["error"] is not None
    assert not any(late(m.point(client, pid, "P6")).values())
    control = m.mark(client, pid, "P2", 4)
    assert not any(late(control).values())
    again = m.mark(client, pid, "P6", 4)
    assert late(again) == {m.photo_id(2): False, m.photo_id(3): False, m.photo_id(4): True}
    notes = m.report(client, pid)["placement"]["notes"]
    assert "1 check point was marked again after its error could be seen." in notes


def test_removing_the_marks_does_not_hide_that_the_error_was_seen(client):
    pid = m.start(client)
    body = {"placed": True, "roles": {"P6": "check"}}
    client.put(f"{m.API}/projects/{pid}/check-points/roles", json=body)
    for label in ("P1", "P2", "P3", "P6"):
        m.mark_all(client, pid, [label], [2, 3])
    for index in (2, 3):
        assert m.unmark(client, pid, "P6", index).status_code == 200
    view = m.mark(client, pid, "P6", 2)
    assert late(view) == {m.photo_id(2): True}
