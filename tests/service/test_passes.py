"""A project's passes: the list, which pass a route reads, and that a named pass is only ever one
of the project's own finished full passes."""

import json

import pytest
from test_pass_delivers import farm, studio, with_splat
from test_points import API, project, sheet_of

from recon.service.auth import AGENT_ROUTES, ROUTES

__all__ = ["farm", "studio"]  # fixtures

PASSES = ("GET", "/api/v1/projects/{project_id}/passes")


@pytest.fixture
def pid(studio):
    return project(studio, "camera")[0]


@pytest.fixture
def two(studio, farm, pid):
    """A pass with a dense mesh and a splat, then one whose dense mesh failed."""
    with_splat(studio, farm, pid)
    with_splat(studio, farm, pid, ["mesh/openmvs"], from_scratch=True)
    return pid


def passes(studio, pid) -> list[dict]:
    answer = studio.get(f"{API}/projects/{pid}/passes")
    assert answer.status_code == 200, answer.text
    return answer.json()


def store_of(studio, pid):
    return studio.app.state.store.get(pid)


def states(row):
    return {p["step"]: p["state"] for p in row["products"]}


def test_the_passes_are_listed_newest_first_with_what_each_made(studio, two):
    newest, earlier = passes(studio, two)

    assert [newest["shown"], earlier["shown"]] == [True, False]
    assert newest["id"] == sheet_of(studio, two)["products"][0]["path"].split("/")[2]
    assert newest["id"] != earlier["id"] and newest["made_at"] >= earlier["made_at"]
    assert newest["workflow"]["id"] == "camera" and newest["workflow"]["name"]
    assert newest["outcome"]["state"] == "complete"
    assert (newest["placed"], newest["total"]) == (3, 3)
    assert states(earlier) == {"fused": "not asked", "textured": "not asked", "dense": "made",
                               "splat": "made"}  # fmt: skip
    assert states(newest)["dense"] == "failed" and states(newest)["splat"] == "made"
    folder = store_of(studio, two).reconstruction(earlier["id"])
    assert earlier["bytes"] == sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())
    assert earlier["points"] == 50 and newest["points"] is None
    assert earlier["scale"] == json.loads((folder / "datasheet.json").read_text())["scale"]["state"]


def test_only_the_settings_that_differ_from_the_defaults_are_listed(studio, two):
    folder = store_of(studio, two).reconstruction(passes(studio, two)[0]["id"])
    path = folder / "made_with.json"
    made = json.loads(path.read_text())
    made["settings"] = {"min_confidence": 1, "working_size": 2000, "lens": "fisheye", "other": 3}
    path.write_text(json.dumps(made))

    assert passes(studio, two)[0]["settings"] == {"working_size": 2000, "lens": "fisheye"}
    path.unlink()
    assert passes(studio, two)[0]["settings"] is None


def test_a_pass_from_before_product_states_says_what_it_made_and_no_more(studio, two):
    folder = store_of(studio, two).reconstruction(passes(studio, two)[1]["id"])
    sheet = json.loads((folder / "datasheet.json").read_text())
    del sheet["product_states"]
    (folder / "datasheet.json").write_text(json.dumps(sheet))

    assert passes(studio, two)[1]["products"] == [
        {"step": "dense", "state": "made"},
        {"step": "splat", "state": "made"},
    ]


def test_a_running_or_failed_pass_is_not_listed(studio, two):
    held = store_of(studio, two)
    running, _ = held.new_reconstruction("full")
    failed, _ = held.new_reconstruction("full")
    held.set_reconstruction_status(failed, "failed")

    assert not {running, failed} & {row["id"] for row in passes(studio, two)}


def test_a_project_with_no_pass_has_an_empty_list(studio, pid):
    assert passes(studio, pid) == []


def test_the_list_is_the_studios_own():
    assert ROUTES[PASSES] == "owner" and PASSES not in AGENT_ROUTES


ROUTES_OF_A_PASS = ("datasheet", "full-pass/cameras", "findings")


def read(studio, pid, route, rec=None, **kw):
    said = {} if rec is None else {"reconstruction": rec}
    return studio.get(f"{API}/projects/{pid}/{route}", params=said, **kw)


def pass_read(answer) -> str:
    body = answer.json()
    # A datasheet's `reconstruction` is the engine's own name; its product paths are the Studio's.
    if "products" not in body:
        return body["reconstruction"]
    return next(p["path"] for p in body["products"] if p.get("path")).split("/")[2]


@pytest.mark.parametrize("route", ROUTES_OF_A_PASS)
def test_a_reading_route_reads_the_newest_or_the_pass_named(studio, two, route):
    newest, earlier = (row["id"] for row in passes(studio, two))

    assert pass_read(read(studio, two, route)) == newest
    assert pass_read(read(studio, two, route, earlier)) == earlier
    assert pass_read(read(studio, two, route, newest)) == newest


def test_an_earlier_passs_datasheet_is_its_own(studio, two):
    earlier = passes(studio, two)[1]["id"]

    sheet = read(studio, two, "datasheet", earlier).json()

    assert sheet["kind"] == "full"
    assert {p["kind"] for p in sheet["products"] if p.get("path")} >= {"mesh_dense", "splat"}
    assert (
        sheet["job"]["studio_job"] == studio.get(f"{API}/projects/{two}/jobs").json()[1]["job_id"]
    )
    scale = studio.get(f"{API}/projects/{two}/scale", params={"reconstruction": earlier})
    assert scale.json()["reconstruction"] == earlier


def _bad(studio, farm, pid) -> list[str]:
    """Names that are not a finished full pass of `pid`."""
    other = project(studio, "camera")[0]
    with_splat(studio, farm, other)
    theirs = passes(studio, other)[0]["id"]
    held = store_of(studio, pid)
    running, _ = held.new_reconstruction("full")
    failed, _ = held.new_reconstruction("full")
    held.set_reconstruction_status(failed, "failed")
    preview, _ = held.new_reconstruction("preview")
    held.set_reconstruction_status(preview, "done")
    mine = passes(studio, pid)[0]["id"]
    return [theirs, running, failed, preview, "rec-nothing", "", "..", f"../reconstructions/{mine}",
            f"{mine}/../{mine}", "/etc/passwd", f"recce/reconstructions/{mine}"]  # fmt: skip


@pytest.mark.parametrize("route", ROUTES_OF_A_PASS)
def test_a_name_that_is_not_a_finished_pass_of_this_project_is_refused(studio, farm, two, route):
    for name in _bad(studio, farm, two):
        answer = read(studio, two, route, name)
        assert answer.status_code == 404, (name, answer.text)
        assert answer.json()["detail"] == "no such full pass of this project", name


def test_a_pass_whose_folder_is_gone_is_refused(studio, two):
    earlier = passes(studio, two)[1]["id"]
    folder = store_of(studio, two).reconstruction(earlier)
    folder.rename(folder.with_name("moved-away"))

    assert read(studio, two, "datasheet", earlier).status_code == 404


def test_reading_an_earlier_pass_changes_nothing_of_what_is_shown(studio, two):
    before = sheet_of(studio, two)
    earlier = passes(studio, two)[1]["id"]
    for route in ROUTES_OF_A_PASS:
        assert read(studio, two, route, earlier).status_code == 200

    assert sheet_of(studio, two) == before
    assert [row["shown"] for row in passes(studio, two)] == [True, False]


def test_a_paired_phone_reads_the_newest_alone(studio, two):
    earlier = passes(studio, two)[1]["id"]
    code = studio.post(f"{API}/pairing/start").json()["code"]
    token = studio.post(f"{API}/pair", json={"code": code}).json()["token"]
    phone = {"headers": {"Authorization": f"Bearer {token}"}}

    for route in ("datasheet", "full-pass/cameras"):
        assert read(studio, two, route, **phone).status_code == 200
        assert read(studio, two, route, earlier, **phone).status_code == 403
    assert studio.get(f"{API}/projects/{two}/passes", **phone).status_code == 403
