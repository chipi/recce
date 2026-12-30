"""GET /projects/{id}/next-pass: the block "Before the next pass" from a stored pass, for the
Studio and a paired phone."""

import json

import numpy as np
import pytest
from test_agent_view import API, NAMED, agent_of, app, passed, start, studio, upload, wait_for
from test_roles import phone

from recon import next_pass, rough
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


def wall() -> rough.Surface:
    """A square of wall at y = 4, seen by two photographs everywhere."""
    side = 40
    x, z = np.meshgrid(np.linspace(-2, 2, side), np.linspace(-1.5, 1.5, side))
    vertices = np.column_stack([x.ravel(), np.full(side**2, 4.0), z.ravel()]).astype(np.float32)
    at = np.arange(side**2).reshape(side, side)
    a, b, c, d = (at[i : side - 1 + i, j : side - 1 + j].ravel() for i in (0, 1) for j in (0, 1))
    triangles = np.vstack([np.column_stack([a, b, c]), np.column_stack([b, d, c])])
    count = len(vertices)
    return rough.Surface(
        vertices,
        triangles.astype(np.int32),
        np.full((count, 3), 90, np.uint8),
        np.full(count, 2, np.uint8),
        np.full(count, 3, np.uint8),
        np.zeros(count, np.uint16),
    )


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
    assert mapped["plan_page"] is True and "plan_page" not in said
    assert [sorted(c) for c in mapped["cameras"]] == [["photo_id", "position", "run_id"]] * 5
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


def test_the_block_does_not_wait_for_the_coach(tmp_path, studio, passed, monkeypatch):
    pid, run, _, _ = passed
    rewrite(folder_of(tmp_path, studio, pid), pid, run, studio, unplaced=3)
    monkeypatch.setattr(agent_view.Coaching, "of", lambda *_, **__: None)
    said = get(studio, pid)
    assert said["state"] == "ready" and [t["id"].split(":")[0] for t in said["things"]] == [
        "missed"
    ]
    assert said["more"] == {"state": "computing", "retry_after_s": agent_view.COACH_RETRY_S}
    assert said["rough"] is None and next_pass.NO_ROUGH in said["cannot_tell"]


def test_the_rough_surfaces_places_are_told_with_its_address(tmp_path, studio, passed, analysed):
    pid, run, _, _ = passed
    folder = folder_of(tmp_path, studio, pid)
    rewrite(folder, pid, run, studio, unplaced=0)
    (folder / "products").mkdir(exist_ok=True)
    # A wall four units ahead of the five cameras, which all stand in one spot.
    rough.write(folder / "products" / "rough.ply", wall())
    said = get(phone(studio), pid)
    address = said["rough"]["url"]
    assert address == (
        f"{API}/projects/{pid}/files/recce/reconstructions/{folder.name}/products/rough.ply"
    )
    assert said["rough"]["few_views"] == rough.FEW_VIEWS and "more" not in said
    thing = said["things"][0]
    assert thing["id"].startswith(f"thin:{run}/") and thing["why"] == "Only 2 photographs see it."
    assert thing["picture"]["run_id"] == run and thing["places"][0]["place"]["radius"] > 0
    got = phone(studio).get(address)
    assert got.status_code == 200 and got.content.startswith(b"ply")
    text = json.dumps(said)
    assert NAMED not in text and str(tmp_path) not in text


def test_a_rough_surface_that_cannot_be_read_is_as_none(tmp_path, studio, passed, analysed):
    pid, run, _, _ = passed
    folder = folder_of(tmp_path, studio, pid)
    rewrite(folder, pid, run, studio, unplaced=0)
    (folder / "products").mkdir(exist_ok=True)
    (folder / "products" / "rough.ply").write_bytes(b"ply\nnonsense")
    said = get(studio, pid)
    assert said["state"] == "ready" and said["rough"] is None


def test_an_agent_login_is_refused(app, studio, passed):
    got = agent_of(app, studio).get(f"{API}/projects/{passed[0]}/next-pass")
    assert got.status_code in (401, 403), got.text


def test_a_coach_that_fails_does_not_take_the_block_with_it(tmp_path, studio, passed, monkeypatch):
    pid, run, _, _ = passed
    rewrite(folder_of(tmp_path, studio, pid), pid, run, studio, unplaced=3)

    def fails(*_, **__):
        raise ValueError("a damaged file")

    monkeypatch.setattr(agent_view.Coaching, "of", fails)
    said = get(studio, pid)
    assert said["state"] == "ready" and [t["id"].split(":")[0] for t in said["things"]] == [
        "missed"
    ]
    # Nothing more is coming, and nothing is claimed that the coach would have to look at.
    assert "more" not in said and next_pass.NO_HOLES not in said["cannot_tell"]
