"""The size one, two and three scale bars give, what is said of it, and what a bar that cannot
take part is told."""

import json

import bars_helpers as b
import marks_helpers as m
import pytest
from fastapi.testclient import TestClient
from test_marks_api import turned


@pytest.fixture
def client(tmp_path):
    with TestClient(m.made(tmp_path), headers=m.AUTH) as c:
        yield c


def test_one_bar_sizes_the_model_and_nothing_checks_it(client):
    pid = b.start(client)
    assert b.scale(client, pid)["state"] == "arbitrary"
    b.give(client, pid)
    found = b.scale(client, pid)
    assert found["state"] == "from-bars" and found["factor"] == pytest.approx(b.TIMES, rel=1e-5)
    assert found["checked"] is False and found["agreement"] is None
    assert found["references"] == 0 and found["bars"]["used"] == 1
    assert found["statement"].startswith("Size from 1 bar, within ")
    assert "Unchecked: a second bar would check it. No accuracy check." in found["statement"]
    assert "Each end is seen in 4 photographs." in found["statement"]


def test_exact_marks_give_the_exact_size_whatever_the_unit(client):
    pid = b.start(client)
    b.give(client, pid, length=f"{b.true_length('Red') * 1000 * b.TIMES:.3f}", unit="mm")
    assert b.scale(client, pid)["factor"] == pytest.approx(b.TIMES, rel=1e-5)


def test_how_good_the_length_is_widens_the_answer(client):
    pid = b.start(client)
    bar = b.give(client, pid, sigma=0.02)
    wide = b.scale(client, pid)["uncertainty"]
    assert wide == pytest.approx(0.02 / (b.true_length("Red") * b.TIMES), rel=0.05)
    b.change(client, pid, bar, sigma=None)
    assert b.scale(client, pid)["uncertainty"] < wide / 2


def test_two_and_three_bars_that_agree(client):
    pid = b.start(client)
    b.give(client, pid)
    b.give(client, pid, "Blue")
    two = b.scale(client, pid)
    assert two["checked"] is True and two["factor"] == pytest.approx(b.TIMES, rel=1e-5)
    assert two["statement"].startswith("Size from 2 bars, within ")
    assert "The bars differ by less than 0.1%. No accuracy check." in two["statement"]
    b.give(client, pid, "Green")
    three = b.scale(client, pid)
    assert three["statement"].startswith("Size from 3 bars, within ")
    assert three["uncertainty"] < two["uncertainty"]
    assert three["bars"]["disagreeing"] == [] and three["bars"]["agree"] is True
    rows = b.listing(client, pid)["bars"]
    for row in rows:
        assert row["others"]["unit"] == "m" and row["disagrees"] is False
        assert row["others"]["length"] == pytest.approx(float(row["length"]), rel=1e-4)
        assert abs(row["others"]["apart_percent"]) < 0.01


def test_a_mistyped_length_is_named_among_three(client):
    pid = b.start(client)
    b.give(client, pid)
    b.give(client, pid, "Blue")
    b.give(client, pid, "Green", length=b.said("Green", b.TIMES * 1.1))
    found = b.scale(client, pid)
    assert found["bars"]["disagreeing"] == ["Green"] and found["checked"] is False
    assert (
        "“Green” disagrees with the others: they size it 9.1% shorter than the length given."
        in found["statement"]
    )
    assert found["bars"]["used"] == 3  # named, not dropped
    rows = {r["name"]: r for r in b.listing(client, pid)["bars"]}
    assert rows["Green"]["disagrees"] is True and rows["Red"]["disagrees"] is False
    assert rows["Green"]["others"]["apart_percent"] == pytest.approx(-100 / 11, abs=0.02)


def test_two_bars_that_differ_do_not_say_which_is_wrong(client):
    pid = b.start(client)
    b.give(client, pid)
    b.give(client, pid, "Blue", length=b.said("Blue", b.TIMES * 1.1))
    found = b.scale(client, pid)
    assert found["checked"] is False and found["bars"]["disagreeing"] == []
    assert "The 2 bars differ by " in found["statement"]
    assert "which is wrong cannot be told." in found["statement"]
    assert "disagrees with the others" not in found["statement"]


def test_a_bar_set_aside_takes_no_part_and_is_said(client):
    pid = b.start(client)
    b.give(client, pid)
    b.give(client, pid, "Blue")
    wrong = b.give(client, pid, "Green", length=b.said("Green", b.TIMES * 1.1))
    b.change(client, pid, wrong, aside=True)
    found = b.scale(client, pid)
    assert found["factor"] == pytest.approx(b.TIMES, rel=1e-5) and found["checked"] is True
    assert found["statement"].startswith("Size from 2 bars")
    assert "Set aside by you: “Green”." in found["statement"]
    assert (found["bars"]["given"], found["bars"]["used"], found["bars"]["aside"]) == (3, 2, 1)
    row = b.listing(client, pid)["bars"][2]
    assert row["aside"] is True and row["why"] == "set aside by you" and row["sized"] is None


@pytest.mark.parametrize(
    ("indices", "why"),
    [
        ((0,), "One end of “Red” is marked in 1 photograph; it takes 2."),
        ((), "One end of “Red” is not marked; it takes 2 photographs."),
    ],
)
def test_an_end_seen_too_seldom_gives_nothing_and_is_named(client, indices, why):
    pid = b.start(client)
    bar = b.add(client, pid)
    b.mark_end(client, pid, bar, "Red", "a")
    b.mark_end(client, pid, bar, "Red", "b", indices)
    found = b.scale(client, pid)
    assert found["state"] == "arbitrary" and found["factor"] is None
    assert found["statement"] == f"Size unknown. {why}"
    assert found["bars"]["notes"] == [why] and found["bars"]["used"] == 0


def test_both_ends_short_and_two_ends_at_one_place(client):
    pid = b.start(client)
    b.add(client, pid)
    assert "Neither end of “Red” is marked in 2 photographs." in b.scale(client, pid)["statement"]
    other = b.add(client, pid, "Blue")
    seen = [i for i in b.INDICES if m.inside(i, "P3")][:2]
    for end in "ab":
        for index in seen:
            b.mark(client, pid, other, "Blue", end, index, pixel=b.at("Blue", "a", index))
    assert "The two ends of “Blue” are at one place." in b.scale(client, pid)["statement"]


def test_a_mark_that_disagrees_with_its_end_is_said(client):
    pid = b.start(client)
    bar = b.give(client, pid)
    x, y = b.at("Red", "a", 3)
    view = b.mark(client, pid, bar, "Red", "a", 3, pixel=(x + 40, y))
    assert any(r["flagged"] for r in view["marks"])
    found = b.scale(client, pid)
    assert "A mark of “Red” disagrees with the other marks of its end." in found["statement"]
    assert found["uncertainty"] > 0.005


def test_removing_the_last_bar_returns_the_size_that_was_there(client):
    pid = b.start(client)
    before = b.scale(client, pid)
    bar = b.give(client, pid)
    assert b.scale(client, pid) != before
    b.remove(client, pid, bar)
    assert b.scale(client, pid) == before
    assert before["bars"] is None


def test_the_datasheet_shows_the_size_from_bars(client):
    pid = b.start(client)
    b.give(client, pid)
    got = client.get(f"{b.API}/projects/{pid}/datasheet", params={"kind": "full"})
    assert got.status_code == 200, got.text
    sheet = got.json()
    sheet = sheet.get("datasheet", sheet) if "scale" not in sheet else sheet
    assert sheet["scale"]["state"] == "from-bars" and sheet["scale"]["source"] == "bars"
    assert sheet["scale"]["statement"].startswith("Size from 1 bar")
    assert not any("no reference or check points" in text for text in sheet["limits"])


def test_the_passes_record_names_the_bars_and_their_hash(client):
    pid = b.start(client)
    project = client.app.state.store.get(pid)
    folder = project.latest_reconstruction("full", status="done")
    (folder / "made_with.json").write_text(json.dumps({"format": 1, "scale": {"state": "x"}}))

    def record():
        b.check_points.wait_for_records()
        return json.loads((folder / "made_with.json").read_text())["scale"]

    bar = b.give(client, pid)
    first = record()["bars"]
    assert first["used"] == [bar] and first["factor"] == pytest.approx(b.TIMES, rel=1e-5)
    assert first["chosen"] == [
        {"id": bar, "name": "Red", "length": b.said("Red"), "unit": "m", "sigma": None,
         "aside": False}
    ]  # fmt: skip
    b.change(client, pid, bar, aside=True)
    second = record()["bars"]
    assert second["used"] == [] and second["sha256"] != first["sha256"]
    b.remove(client, pid, bar)
    assert "bars" not in record() and record()["state"] == "x"


@pytest.mark.parametrize("orientation", [3, 6, 8])
def test_bars_on_turned_photographs_give_the_same_size(client, monkeypatch, orientation):
    turned(monkeypatch, orientation)
    pid = b.start(client)
    photos = client.app.state.store.get(pid).photos(m.run_of(client, pid))
    bar = b.add(client, pid)
    for end in "ab":
        for index in b.INDICES:
            b.mark(client, pid, bar, "Red", end, index, photo=photos[index]["id"])
    found = b.scale(client, pid)
    assert found["factor"] == pytest.approx(b.TIMES, rel=1e-4)


def test_a_photograph_rejected_leaves_its_mark_unused_with_the_reason(client):
    pid = b.start(client)
    bar = b.give(client, pid, indices=(0, 1))
    photo = {"run_id": m.run_of(client, pid), "photo_id": m.photo_id(1)}
    body = {"photos": [photo], "flag": "rejected"}
    assert client.patch(f"{b.API}/projects/{pid}/photos", json=body).status_code == 200
    view = client.get(b.url(pid, bar, "a")).json()
    assert [r["unused"] for r in view["marks"] if r["unused"]] == ["the photograph is rejected"]
    assert "Neither end of “Red” is marked in 2 photographs." in b.scale(client, pid)["statement"]


def test_an_end_whose_marks_cannot_be_used_says_why(client):
    pid = b.start(client)
    b.give(client, pid, indices=(0, 1))
    for index in (0, 1):
        photo = {"run_id": m.run_of(client, pid), "photo_id": m.photo_id(index)}
        body = {"photos": [photo], "flag": "rejected"}
        assert client.patch(f"{b.API}/projects/{pid}/photos", json=body).status_code == 200
    said = b.scale(client, pid)["statement"]
    assert "Some marks of “Red” are not used: the photograph is rejected." in said
