"""The bar routes: who may ask, what is refused, a kept file that is not ours, and what an archive
brings back."""

import json
import re

import bars_helpers as b
import marks_helpers as m
import pytest
from fastapi.testclient import TestClient
from test_roles import phone

from recon.service import bar_marks

ROUTES = [
    ("GET", "bars", None),
    ("POST", "bars", {"length": "1", "unit": "m"}),
    ("PATCH", "bars/bar-1", {"name": "x"}),
    ("DELETE", "bars/bar-1", None),
    ("GET", "bars/bar-1/ends/a", None),
    ("PUT", "bars/bar-1/ends/a", {"run_id": "r", "photo_id": "p", "x": 1, "y": 1}),
    ("DELETE", "bars/bar-1/ends/a?run_id=r&photo_id=p", None),
]


@pytest.fixture
def client(tmp_path):
    with TestClient(m.made(tmp_path), headers=m.AUTH) as c:
        yield c


def agent(client):
    made = client.post(f"{b.API}/agent-logins", json={"name": "a", "scope": "act"}).json()
    return TestClient(client.app, headers={"Authorization": f"Bearer {made['token']}"})


@pytest.mark.parametrize(("method", "path", "body"), ROUTES)
def test_only_the_studios_owner_reaches_the_bar_routes(client, method, path, body):
    pid = b.start(client)
    url = f"{b.API}/projects/{pid}/{path}"
    assert phone(client).request(method, url, json=body).status_code == 403
    assert TestClient(client.app).request(method, url, json=body).status_code == 401
    assert agent(client).request(method, url, json=body).status_code in (403, 404)
    shared = TestClient(client.app, headers={"Authorization": "Bearer share-link"})
    assert shared.request(method, url, json=body).status_code == 401


def test_a_phone_and_an_agent_get_counts_and_words_only(client):
    pid = b.start(client)
    b.give(client, pid)
    b.give(client, pid, "Blue", indices=(0,))
    got = phone(client).get(f"{b.API}/projects/{pid}/scale")
    assert got.status_code == 200
    seen = agent(client).get(f"{b.API}/agent-view/projects/{pid}")
    assert seen.status_code == 200, seen.text
    for text in (got.text, json.dumps(seen.json()["about"])):
        assert not re.search(r"\.png|DSC\d|photo_id|run_id|\"x\"|\"marks\"|position\"", text), text
    assert got.json()["bars"]["given"] == 2 and got.json()["state"] == "from-bars"


def test_the_end_view_is_the_point_views_shape(client):
    pid = b.start(client)
    bar = b.add(client, pid)
    one = b.mark(client, pid, bar, "Red", "a", 0)
    m.give(client, pid)
    point = m.mark(client, pid, "P1", 0)
    assert set(one) == set(point) | {"bar", "end"}
    assert set(one["quality"]) == set(point["quality"])
    assert set(one["marks"][0]) == set(point["marks"][0])
    assert set(one["photographs"][0]) == set(point["photographs"][0])
    assert one["label"] == "Red, end A" and (one["bar"], one["end"]) == (bar, "a")
    assert {p["guide"]["kind"] for p in one["photographs"] if p["guide"]} == {"line"}
    two = b.mark(client, pid, bar, "Red", "a", 1)
    assert two["photographs"][0]["guide"]["kind"] == "ring"


def test_a_mark_is_moved_and_removed(client):
    pid = b.start(client)
    bar = b.give(client, pid)
    b.mark(client, pid, bar, "Red", "a", 0, pixel=(10.0, 10.0))
    view = client.get(b.url(pid, bar, "a")).json()
    assert [r["x"] for r in view["marks"] if r["photo_id"] == m.photo_id(0)] == [10.0]
    params = {"run_id": m.run_of(client, pid), "photo_id": m.photo_id(0)}
    assert client.delete(b.url(pid, bar, "a"), params=params).status_code == 200
    assert len(client.get(b.url(pid, bar, "a")).json()["marks"]) == 3
    assert client.delete(b.url(pid, bar, "a"), params=params).status_code == 404


def test_bars_are_named_edited_and_listed(client):
    pid = b.start(client)
    got = client.post(f"{b.API}/projects/{pid}/bars", json={"length": "2,5", "unit": "cm"})
    row = got.json()["bars"][0]
    assert (row["name"], row["length"], row["unit"], row["aside"]) == ("Bar 1", "2.5", "cm", False)
    b.add(client, pid, "Red", length="1")
    changed = b.change(client, pid, row["id"], name="Pole", length="3", unit="ft")["bars"][0]
    assert (changed["name"], changed["length"], changed["unit"]) == ("Pole", "3", "ft")


@pytest.mark.parametrize(
    "body",
    [
        {"length": "0", "unit": "m"},
        {"length": "-1", "unit": "m"},
        {"length": "abc", "unit": "m"},
        {"length": "9" * 401, "unit": "m"},
        {"length": "2000000", "unit": "m"},
        {"length": "1", "unit": "yd"},
        {"length": "1"},
        {"unit": "m"},
        {"length": "1", "unit": "m", "sigma": 0},
        {"length": "1", "unit": "m", "sigma": -1},
        {"length": "1", "unit": "m", "name": "  "},
        {"length": "1", "unit": "m", "name": "x" * 101},
        {"length": "1", "unit": "m", "id": "bar-1"},
    ],
)
def test_what_cannot_be_a_bar_is_refused(client, body):
    pid = b.start(client)
    assert client.post(f"{b.API}/projects/{pid}/bars", json=body).status_code == 422, body
    assert b.listing(client, pid)["bars"] == []


@pytest.mark.parametrize("value", ["NaN", "Infinity", "1e999", "9" * 401])
def test_numbers_that_are_none_are_refused(client, value):
    pid = b.start(client)
    bar = b.add(client, pid)
    headers = {"content-type": "application/json"}
    body = f'{{"length": "1", "unit": "m", "sigma": {value}}}'
    got = client.post(f"{b.API}/projects/{pid}/bars", content=body, headers=headers)
    assert got.status_code == 422, got.text
    body = json.dumps({"run_id": m.run_of(client, pid), "photo_id": m.photo_id(0), "y": 1})
    body = body[:-1] + f', "x": {value}}}'
    got = client.put(b.url(pid, bar, "a"), content=body, headers=headers)
    assert got.status_code == 422, got.text


def test_unknown_bars_ends_and_photographs_and_marks_outside(client):
    pid = b.start(client)
    bar = b.add(client, pid)
    body = {"run_id": m.run_of(client, pid), "photo_id": m.photo_id(0), "x": 5, "y": 5}
    assert client.put(b.url(pid, "bar-nope", "a"), json=body).status_code == 404
    assert client.put(b.url(pid, bar, "c"), json=body).status_code == 404
    assert client.get(b.url(pid, bar, "c")).status_code == 404
    for change, status in (
        ({"run_id": "run-z"}, 404),
        ({"photo_id": "../x"}, 404),
        ({"x": -1}, 422),
        ({"y": 1201}, 422),
        ({"z": 1}, 422),
    ):
        got = client.put(b.url(pid, bar, "a"), json=body | change)
        assert got.status_code == status, (change, got.text)
    assert client.delete(f"{b.API}/projects/{pid}/bars/bar-nope").status_code == 404
    patched = client.patch(f"{b.API}/projects/{pid}/bars/bar-nope", json={"aside": True})
    assert patched.status_code == 404


def test_no_more_bars_and_marks_than_the_file_holds(client, monkeypatch):
    pid = b.start(client)
    monkeypatch.setattr(bar_marks, "MOST_BARS", 1)
    monkeypatch.setattr(bar_marks, "MOST_MARKS", 1)
    bar = b.add(client, pid)
    got = client.post(f"{b.API}/projects/{pid}/bars", json={"length": "1", "unit": "m"})
    assert got.status_code == 422
    b.mark(client, pid, bar, "Red", "a", 0)
    body = {"run_id": m.run_of(client, pid), "photo_id": m.photo_id(1), "x": 5, "y": 5}
    assert client.put(b.url(pid, bar, "a"), json=body).status_code == 422
    b.mark(client, pid, bar, "Red", "a", 0)  # moving one is no new mark


@pytest.mark.parametrize(
    "text",
    ["{", "[" * 100_000, '{"format": 1, "bars": [{"id": 1}]}', " " * (bar_marks.MOST_BYTES + 1)],
    ids=["cut", "deep", "types", "huge"],
)
def test_a_kept_file_that_is_not_ours_is_said_and_nothing_is_written_over_it(client, text):
    pid = b.start(client)
    b.give(client, pid)
    project = client.app.state.store.get(pid)
    path = project.layout.file("references/bars/bars.json")
    path.write_text(text)
    found = b.scale(client, pid)
    assert found["state"] == "arbitrary"
    assert found["statement"].startswith("Size unknown. The scale bars are not used: ")
    listed = b.listing(client, pid)
    assert listed["bars"] == [] and listed["error"].startswith("bars.json: ")
    got = client.post(f"{b.API}/projects/{pid}/bars", json={"length": "1", "unit": "m"})
    assert got.status_code == 409
    assert path.read_text() == text


def test_bars_and_marks_of_unknown_photographs_are_kept_and_unused(client):
    pid = b.start(client)
    bar = b.give(client, pid)
    project = client.app.state.store.get(pid)
    path = project.layout.file("references/bars/bars.json")
    said = json.loads(path.read_text())
    for mark in said["bars"][0]["marks"]:
        mark["run_id"] = "run-gone"
    path.write_text(json.dumps(said))
    view = client.get(b.url(pid, bar, "a")).json()
    assert {r["unused"] for r in view["marks"]} == {"the photograph is no longer in the project"}


def test_bars_go_with_an_export_and_size_the_model_after_the_import(client, tmp_path):
    pid = b.start(client)
    b.give(client, pid)
    b.give(client, pid, "Blue")
    before = b.scale(client, pid)
    got = client.get(f"{b.API}/projects/{pid}/export")
    assert got.status_code == 200, got.text
    (tmp_path / "other").mkdir()
    with TestClient(m.made(tmp_path / "other"), headers=m.AUTH) as into:
        files = {"file": ("p.zip", got.content, "application/zip")}
        made = into.post(f"{b.API}/projects/import-archive", files=files)
        assert made.status_code == 200, made.text
        new = into.get(f"{b.API}/projects").json()[0]["id"]
        after = b.scale(into, new)
        assert after["factor"] == pytest.approx(before["factor"], rel=1e-9)
        assert after["statement"] == before["statement"]


def test_a_length_that_is_none_is_refused_in_a_bars_own_words(client):
    pid = m.start(client)
    said = client.post(f"{b.API}/projects/{pid}/bars", json={"length": "abc", "unit": "m"}).json()
    assert "length is a number above zero" in said["detail"]
    assert "distance" not in said["detail"]
