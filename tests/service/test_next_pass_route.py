"""GET /projects/{id}/next-pass: the block "Before the next pass" from a stored pass, for the
Studio and a paired phone."""

import json

import pytest
from test_agent_view import API, NAMED, agent_of, app, passed, start, studio, upload, wait_for
from test_roles import phone

from recon.coach import COACH_VERSION
from recon.service import agent_view

__all__ = ["app", "passed", "studio"]  # fixtures

QUIET = {"coach_version": COACH_VERSION, "findings": [], "not_assessed": []}


@pytest.fixture
def analysed(monkeypatch):
    document = {"now": QUIET}
    monkeypatch.setattr(agent_view.Coaching, "_analyse", staticmethod(lambda *_: document["now"]))
    return document


def folder_of(tmp_path, studio, pid):
    name = studio.get(f"{API}/projects/{pid}/passes").json()[0]["id"]
    return next(tmp_path.rglob(f"{name}/datasheet.json")).parent


def rewrite(folder, pid, run, studio, unplaced: int) -> None:
    """The stored pass as one of photographs alone, with its first photographs not placed."""
    photos = studio.get(f"{API}/projects/{pid}/photos").json()["photos"]
    names = [p["photo_id"] for p in photos]
    sheet = json.loads((folder / "datasheet.json").read_text())
    sheet["inputs"] = {"photos": [{"run_id": run, "photo_id": n} for n in names]}
    sheet["frame"] = {"up": "+z"}
    sheet["registration"] = {"photos": len(names), "registered": len(names) - unplaced}
    sheet["sfm"] = {
        "unplaced": [{"photo": f"{run}/{n}", "why": "too few matches"} for n in names[:unplaced]]
    }
    (folder / "datasheet.json").write_text(json.dumps(sheet))
    camera = {
        "run_id": run,
        "position": [0, 0, 0],
        "rotation": [[1, 0, 0], [0, 0, 1], [0, -1, 0]],
        "width": 100,
        "height": 100,
        "fx": 80,
        "fy": 80,
        "cx": 50,
        "cy": 50,
        "model": "PINHOLE",
    }
    cameras = [camera | {"photo_id": n} for n in names[unplaced:]]
    (folder / "cameras.json").write_text(json.dumps({"cameras": cameras}))


def get(client, pid):
    answer = client.get(f"{API}/projects/{pid}/next-pass")
    assert answer.status_code == 200, answer.text
    return answer.json()


def test_a_project_without_a_pass_has_no_block(studio):
    pid = studio.post(f"{API}/projects", json={"name": "empty"}).json()["id"]
    assert get(studio, pid) == {"state": "none"}


def test_a_phone_reads_the_things_to_do_and_no_path_or_name(tmp_path, studio, passed, analysed):
    pid, run, _, _ = passed
    rewrite(folder_of(tmp_path, studio, pid), pid, run, studio, unplaced=3)
    said = get(phone(studio), pid)
    assert said["state"] == "ready" and said["title"] == "Before the next pass"
    [thing] = said["things"]
    assert thing["why"] == "3 photographs here were not placed: they did not fit with the others."
    assert thing["picture"]["run_id"] == run
    text = json.dumps(said)
    assert NAMED not in text and str(tmp_path) not in text
    assert "keys" not in thing and "map" not in said


def test_the_places_of_a_shown_finding_are_things(tmp_path, studio, passed, analysed):
    pid, run, _, _ = passed
    rewrite(folder_of(tmp_path, studio, pid), pid, run, studio, unplaced=0)
    place = {"frame": "model", "positions": [[0.0, 4.0, 0.0]]}
    analysed["now"] = QUIET | {
        "findings": [
            {"id": "too-few-photographs", "kind": "measured", "where": place},
            # Not among the findings shown by default.
            {"id": "thin-coverage", "kind": "measured", "where": place},
        ]
    }
    said = get(studio, pid)
    [thing] = said["things"]
    assert thing["id"].startswith(f"thin:{run}/") and thing["place"]["centre"] == [0, 4, 0]
    mapped = studio.get(f"{API}/projects/{pid}/next-pass?map=true").json()
    assert len(mapped["map"]["cameras"]) == 5 and mapped["frame"]["up"] == "+z"
    assert said["things"][0]["picture"]["mark"] == {"x": 0.5, "y": 0.5}


def test_a_second_pass_is_held_against_the_one_before(tmp_path, studio, passed, analysed):
    pid, run, _, _ = passed
    rewrite(folder_of(tmp_path, studio, pid), pid, run, studio, unplaced=3)
    assert upload(studio, pid, run, 6).status_code == 202
    assert wait_for(studio, pid, start(studio, pid))["state"] == "done"
    rewrite(folder_of(tmp_path, studio, pid), pid, run, studio, unplaced=0)
    said = get(studio, pid)
    assert said["change"] == "Since the pass before: +4 placed, 1 of 1 place fixed."
    assert said["things"] == []


def test_the_block_waits_while_the_pass_is_read(studio, passed, monkeypatch):
    monkeypatch.setattr(agent_view.Coaching, "of", lambda *_: None)
    said = get(studio, passed[0])
    assert said == {"state": "computing", "retry_after_s": agent_view.COACH_RETRY_S}


def test_an_agent_login_is_refused(app, studio, passed):
    got = agent_of(app, studio).get(f"{API}/projects/{passed[0]}/next-pass")
    assert got.status_code in (401, 403), got.text
