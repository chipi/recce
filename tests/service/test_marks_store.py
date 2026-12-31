"""Hand marks kept beside the observations file (ADR-0050): the merge, what replaces and removes
them, the file that came in with an archive, and roles that no order of marking changes."""

import json

import marks_helpers as m
import numpy as np
import pytest
from fastapi.testclient import TestClient

from recon.ruler import control_points
from recon.service import check_points, hand_marks

ALL = [(label, i) for label in m.LABELS for i in range(8) if m.inside(i, label)]


@pytest.fixture
def client(tmp_path):
    with TestClient(m.made(tmp_path), headers=m.AUTH) as c:
        yield c


def folder(client, pid):
    return client.app.state.store.get(pid).path / "references" / "check_points"


def counts(client, pid):
    return {p["label"]: (p["hand"], p["file"]) for p in m.overview(client, pid)["points"]}


def error(said):
    return said["result"]["error"]


def test_hand_marks_give_exactly_the_figure_the_same_marks_give_in_a_file(client):
    by_file = m.start(client, m.csv_of(ALL))
    by_hand = m.start(client)
    m.mark_all(client, by_hand)
    a, b = m.report(client, by_file), m.report(client, by_hand)
    assert error(a) is not None and error(b) == pytest.approx(error(a), abs=1e-9)
    assert a["roles"] == b["roles"]
    assert a["placement"]["fit"]["scale"] == pytest.approx(b["placement"]["fit"]["scale"], 1e-12)


def test_a_hand_mark_wins_over_the_files_and_the_files_returns(client):
    pid = m.start(client, m.csv_of(ALL))
    x, y = m.at(0, "P1")
    view = m.mark(client, pid, "P1", 0, pixel=(x + 40, y))
    of_photo = [r for r in view["marks"] if r["photo_id"] == m.photo_id(0)]
    assert sorted((r["by"], r["unused"]) for r in of_photo) == [
        ("file", "replaced by a hand mark"),
        ("hand", None),
    ]
    moved = m.report(client, pid)
    assert {"photo": "DSC00000.JPG", "label": "P1", "why": "replaced by a hand mark"} in moved[
        "result"
    ]["left_out"]["first"]
    assert m.unmark(client, pid, "P1", 0).status_code == 200
    back = m.report(client, pid)
    assert back["result"]["left_out"]["total"] == 0
    assert error(back)["max"] < 1e-6 < error(moved)["max"]


def test_a_new_observations_file_replaces_the_files_marks_alone(client):
    pid = m.start(client, m.csv_of(ALL))
    m.mark(client, pid, "P1", 0)
    m.give(client, pid, m.csv_of([("P2", 0), ("P2", 1)]))
    assert counts(client, pid)["P1"] == (1, 0) and counts(client, pid)["P2"] == (0, 2)
    m.give(client, pid, "")
    assert counts(client, pid)["P2"] == (0, 0) and counts(client, pid)["P1"] == (1, 0)


def test_marks_of_a_point_that_is_gone_are_kept_listed_and_unused(client):
    pid = m.start(client)
    m.mark(client, pid, "P6", 0)
    five = m.scene.points_csv(m.scene.surveyed()[:5])
    m.give(client, pid, points=five)
    (gone,) = m.overview(client, pid)["unused"]
    assert gone["label"] == "P6" and gone["why"] == "the points file no longer names this point"
    m.give(client, pid, points=m.scene.points_csv())
    assert counts(client, pid)["P6"] == (1, 0)


def test_delete_removes_the_marks_too(client):
    pid = m.start(client)
    m.mark(client, pid, "P1", 0)
    assert (folder(client, pid) / "marks.json").is_file()
    assert client.delete(f"{m.API}/projects/{pid}/check-points").status_code == 200
    assert not folder(client, pid).exists()


def both_passes_in_one(client, pid):
    """The newest pass with the cameras of the one before it: both runs placed together."""
    project = client.app.state.store.get(pid)
    with project.db() as conn:
        sql = "select id from reconstructions where kind = 'full' order by rowid"
        ids = [row[0] for row in conn.execute(sql)]
    folders = [project.reconstruction(rec) for rec in ids]
    cameras = [
        camera
        for folder_ in folders
        for camera in json.loads((folder_ / "cameras.json").read_text())["cameras"]
    ]
    (folders[-1] / "cameras.json").write_text(json.dumps({"cameras": cameras}))


def test_two_photographs_of_one_name_in_two_runs_are_both_markable(client):
    pid = m.start(client)
    second = m.new_run(client, pid)
    m.scene.build(client.app, client, pid, second)
    runs = [m.run_of(client, pid), second]
    both_passes_in_one(client, pid)
    for run in runs:
        m.mark(client, pid, "P1", 0, run=run)
    view = m.point(client, pid, "P1")
    used = [(r["run_id"], r["name"]) for r in view["marks"] if not r["unused"]]
    assert sorted(used) == sorted((run, "DSC00000.JPG") for run in runs)
    got = client.get(f"{m.API}/projects/{pid}/check-points/observations.csv")
    assert got.headers["x-recce-marks-left-out"] == "2"
    assert got.text == "photo,label,x,y\n"


def test_the_export_is_the_marks_merged_and_reads_back(client):
    pid = m.start(client, m.csv_of([("P1", 0), ("P1", 1)]))
    x, y = m.at(1, "P1")
    m.mark(client, pid, "P1", 1, pixel=(x + 1, y))
    m.mark(client, pid, "P2", 0)
    got = client.get(f"{m.API}/projects/{pid}/check-points/observations.csv")
    assert got.headers["x-recce-marks-left-out"] == "0"
    found = {
        (name, label): tuple(pixel)
        for name, label, pixel in control_points.parse_observations(got.text, "export")
    }
    assert set(found) == {("DSC00000.JPG", "P1"), ("DSC00001.JPG", "P1"), ("DSC00000.JPG", "P2")}
    assert found[("DSC00001.JPG", "P1")] == (x + 1, y)


GOOD = {
    "label": "P1",
    "run_id": "run-a",
    "photo_id": "000000.png",
    "sha256": "0" * 64,
    "x": 10.5,
    "y": 10,
    "width": 1600,
    "height": 1200,
    "at": "2026-12-31T00:00:00+00:00",
    "shown": "none",
    "after_figure": False,
}


def said(*marks, **more):
    return json.dumps({"format": 1, "marks": list(marks)} | more)


HOSTILE = {
    "not json": "{",
    "a list": "[]",
    "deep": "[" * 100_000,
    "another format": json.dumps({"format": 2, "marks": []}),
    "format true": json.dumps({"format": True, "marks": []}),
    "another key": said(extra=1),
    "marks no list": json.dumps({"format": 1, "marks": {}}),
    "mark no object": said(1),
    "a field missing": said({k: v for k, v in GOOD.items() if k != "shown"}),
    "a field more": said(GOOD | {"z": 1}),
    "nan": said(GOOD).replace("10.5", "NaN"),
    "infinity": said(GOOD).replace("10.5", "Infinity"),
    "beyond float": said(GOOD).replace("10.5", "1e999"),
    "x text": said(GOOD | {"x": "1"}),
    "x true": said(GOOD | {"x": True}),
    "outside": said(GOOD | {"x": 1601}),
    "negative": said(GOOD | {"y": -1}),
    "width float": said(GOOD | {"width": 1600.0}),
    "width huge": said(GOOD | {"width": 10**30}),
    "run outside": said(GOOD | {"run_id": "../.."}),
    "photo no text": said(GOOD | {"photo_id": 3}),
    "label empty": said(GOOD | {"label": ""}),
    "label long": said(GOOD | {"label": "a" * 101}),
    "sha": said(GOOD | {"sha256": "x"}),
    "shown": said(GOOD | {"shown": "map"}),
    "after": said(GOOD | {"after_figure": 1}),
    "number past a float": said(GOOD | {"x": 10**400}),
    "twice": said(GOOD, GOOD),
    "too many": said(*[GOOD | {"label": f"P{i}"} for i in range(hand_marks.MOST_MARKS + 1)]),
    "seen no list": said(seen="P1"),
}


@pytest.mark.parametrize("text", HOSTILE.values(), ids=HOSTILE)
def test_a_file_that_is_none_of_ours_is_refused_in_fixed_words(text):
    with pytest.raises(ValueError, match=r"^marks\.json: not a file of hand marks$"):
        hand_marks.parse(text)


def test_a_broken_or_huge_marks_file_is_said_and_the_report_still_answers(client, monkeypatch):
    pid = m.start(client, m.csv_of(ALL))
    path = folder(client, pid) / "marks.json"
    for text in ("{", " " * (check_points.MOST_BYTES + 1)):
        path.write_text(text)
        found = m.report(client, pid)
        # What is shown cannot be recorded, so no error is shown.
        assert error(found) is None
        assert "marks.json cannot be read" in found["placement"]["line"]
        assert any("marks made by hand are not used" in n for n in found["placement"]["notes"])
        assert m.overview(client, pid)["error"]
        got = client.put(
            f"{m.API}/projects/{pid}/check-points/marks",
            json=m.body("P1", 0, m.run_of(client, pid)),
        )
        assert got.status_code == 409 and path.read_text() == text
    assert client.get(f"{m.API}/projects/{pid}/datasheet").status_code == 200


def test_marks_of_unknown_photographs_are_kept_and_unused(client):
    pid = m.start(client)
    mark = GOOD | {"run_id": "run-z"}
    (folder(client, pid) / "marks.json").write_text(said(mark))
    (found,) = m.overview(client, pid)["unused"]
    assert found["why"] == "the photograph is no longer in the project"


def test_roles_are_the_same_whatever_the_order_of_marking(client):
    twelve = m.scene.surveyed()
    twelve = np.vstack([twelve, twelve * 1.0001])
    points = m.scene.points_csv(twelve)
    first = m.start(client, points=points)
    given = m.report(client, first)["roles"]
    assert len(given) == 12 and list(given.values()).count("check") == 4
    for label, index in [("P6", 0), ("P1", 0), ("P1", 1), ("P3", 2), ("P3", 3), ("P6", 1)]:
        m.mark(client, first, label, index)
        assert m.report(client, first)["roles"] == given
    second = m.start(client, points=points)
    for label, index in [("P2", 3), ("P2", 4), ("P5", 2)]:
        m.mark(client, second, label, index)
    assert m.report(client, second)["roles"] == given


def test_points_alone_are_kept_and_the_report_says_they_wait(client):
    pid = m.start(client)
    said_ = m.report(client, pid)
    assert said_["given"] == said_["given"] | {"points": 6, "observations": 0, "error": None}
    assert said_["result"]["state"] == "none" and said_["result"]["error"] is None
    assert said_["placement"]["line"] == (
        "Not placed: 6 points wait to be marked in the photographs."
    )
    assert said_["placement"]["fit"] is None
    limits = client.get(f"{m.API}/projects/{pid}/datasheet").json()["limits"]
    assert any("6 points wait to be marked in the photographs." in x for x in limits)


def test_the_model_is_placed_by_the_third_marked_control_point(client):
    pid = m.start(client)
    for n, label in enumerate(("P1", "P2", "P3"), start=1):
        assert m.report(client, pid)["placement"]["state"] == "not-placed"
        m.mark_all(client, pid, [label], [2, 3, 4])
        state = m.report(client, pid)["placement"]["state"]
        assert state == ("placed" if n == 3 else "not-placed"), n
    notes = m.report(client, pid)["placement"]["notes"]
    assert "Of the 3 points: all marked by hand." in notes
    assert "3 points are not yet marked." in notes


def test_a_mark_changes_the_report_and_the_passes_record(client):
    pid = m.start(client)
    m.mark_all(client, pid, m.LABELS[:4], [0, 1, 2])
    check_points.wait_for_records()
    before = m.report(client, pid)
    project = client.app.state.store.get(pid)
    record = project.latest_reconstruction("full", status="done") / "record.json"
    project.log("noted")
    x, y = m.at(0, "P1")
    m.mark(client, pid, "P1", 0, pixel=(x + 25, y))
    check_points.wait_for_records()
    after = m.report(client, pid)
    assert after["placement"]["fit"] != before["placement"]["fit"]
    if record.is_file():
        files = json.loads(record.read_text())["scale"]["points"]["files"]
        assert set(files) == {"points", "observations", "marks"}


def test_file_and_hand_are_each_counted(client):
    seen = [(label, i) for label in m.LABELS[:3] for i in (0, 1, 2)]
    pid = m.start(client, m.csv_of(seen))
    m.mark_all(client, pid, m.LABELS[3:], [0, 1, 2])
    notes = m.report(client, pid)["placement"]["notes"]
    assert "Of the 6 points: 3 marked by hand, 3 from the file." in notes


def test_a_hand_mark_on_a_point_seen_once_gives_every_label_a_role(client):
    seen = [(label, i) for label in m.LABELS[:4] for i in (2, 4)]
    pid = m.start(client, m.csv_of(seen))
    before = m.report(client, pid)["roles"]
    assert set(before) == set(m.LABELS[:4])
    m.mark(client, pid, "P1", 3)  # a point the file sees twice: nothing changes
    assert set(m.report(client, pid)["roles"]) == set(m.LABELS[:4])
    m.mark(client, pid, "P5", 3)
    first = m.report(client, pid)["roles"]
    assert set(first) == set(m.LABELS)
    assert {n: first[n] for n in before} == before
    other = m.start(client, m.csv_of(seen))
    m.mark(client, other, "P6", 2)
    assert m.report(client, other)["roles"] == first


def test_a_catalog_row_without_a_size_leaves_the_mark_unused_and_answers(client):
    pid = m.start(client)
    m.mark_all(client, pid, ["P1"], [0, 1])
    with client.app.state.store.get(pid).db() as conn:
        conn.execute("update photos set width = null, height = null where id = ?", (m.photo_id(0),))
    (unused,) = m.overview(client, pid)["unused"]
    assert unused["why"] == "the photograph's size has changed since it was marked"


def test_a_unit_that_is_no_word_is_read_as_unknown(client):
    pid = m.start(client)
    (folder(client, pid) / "given.json").write_text('{"unit": []}')
    assert m.report(client, pid)["given"]["unit"] == "unknown"


def test_roles_once_given_stay_when_the_mark_that_gave_them_goes(client):
    seen = m.csv_of([(label, i) for label in m.LABELS[:4] for i in (2, 4)])
    one = m.start(client, seen)
    m.mark(client, one, "P5", 3)
    given = m.report(client, one)["roles"]
    assert m.unmark(client, one, "P5", 3).status_code == 200
    assert m.report(client, one)["roles"] == given
    two = m.start(client, seen)
    m.mark(client, two, "P6", 3)
    m.mark(client, two, "P5", 3)
    assert m.unmark(client, two, "P6", 3).status_code == 200
    assert m.report(client, two)["roles"] == given and set(given) == set(m.LABELS)
