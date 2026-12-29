"""A project's passes: the list, which pass a route reads, and that a named pass is only ever one
of the project's own finished full passes."""

import json
import os
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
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


REFUSED_PHONE = "only the Studio itself opens an earlier pass"


def phone(studio) -> TestClient:
    code = studio.post(f"{API}/pairing/start").json()["code"]
    paired = TestClient(studio.app).post(f"{API}/pair", json={"code": code, "client_name": "p"})
    return TestClient(studio.app, headers={"Authorization": f"Bearer {paired.json()['token']}"})


def product_files(studio, pid, rec) -> list[str]:
    folder = store_of(studio, pid).reconstruction(rec)
    return [
        f"recce/reconstructions/{rec}/products/{f.name}" for f in (folder / "products").iterdir()
    ]


def file(client, pid, path):
    return client.get(f"{API}/projects/{pid}/files/{path}")


def made(studio, pid, kind, status, name) -> str:
    held = store_of(studio, pid)
    rec, folder = held.new_reconstruction(kind)
    (folder / "products").mkdir()
    (folder / "products" / name).write_bytes(b"bytes")
    held.set_reconstruction_status(rec, status)
    return f"recce/reconstructions/{rec}/products/{name}"


def refused_to_phone(client, pid, path):
    answer = file(client, pid, path)
    assert (answer.status_code, answer.json()["detail"]) == (403, REFUSED_PHONE), path


def test_a_phone_reads_the_newest_passs_products_and_no_earlier_ones(studio, two):
    newest, earlier = (row["id"] for row in passes(studio, two))
    paired = phone(studio)

    for path in product_files(studio, two, newest):
        assert file(paired, two, path).content == file(studio, two, path).content
    for path in product_files(studio, two, earlier):
        refused_to_phone(paired, two, path)
        assert file(studio, two, path).status_code == 200
    # Whether an earlier pass holds a file is not told either.
    refused_to_phone(paired, two, f"recce/reconstructions/{earlier}/products/none.ply")
    gone = f"recce/reconstructions/{newest}/products/none.ply"
    assert file(paired, two, gone).status_code == 404


@pytest.mark.parametrize(
    "kind, status, name",
    [
        ("full", "running", "mesh.glb"),
        ("full", "failed", "mesh.glb"),
        ("preview", "running", "surface.glb"),
        ("preview", "done", "surface.glb"),
    ],
)
def test_a_phone_reads_no_unfinished_pass_and_no_preview(studio, two, kind, status, name):
    newest = passes(studio, two)[0]["id"]
    path = made(studio, two, kind, status, name)
    paired = phone(studio)

    refused_to_phone(paired, two, path)
    assert file(studio, two, path).content == b"bytes"
    assert file(paired, two, product_files(studio, two, newest)[0]).status_code == 200


def test_a_phone_reads_no_product_file_of_a_project_without_a_full_pass(studio, pid):
    path = made(studio, pid, "preview", "running", "surface.glb")

    refused_to_phone(phone(studio), pid, path)


def test_a_path_that_climbs_reaches_no_more(studio, two):
    newest, earlier = (row["id"] for row in passes(studio, two))
    name = product_files(studio, two, earlier)[0].rsplit("/", 1)[1]
    paired = phone(studio)
    up = f"recce/reconstructions/{newest}/products/%2E%2E/%2E%2E"

    refused_to_phone(paired, two, f"{up}/{earlier}/products/{name}")
    assert file(studio, two, f"{up}/{earlier}/products/{name}").status_code == 200
    for outside in ("/%2E%2E/project.db", "/%2E%2E/%2E%2E/project.db"):
        assert file(paired, two, up + outside).status_code == 404


def test_an_agent_login_reads_no_product_file(studio, two):
    path = product_files(studio, two, passes(studio, two)[0]["id"])[0]
    body = {"name": "Mine", "scope": "read"}
    token = studio.post(f"{API}/agent-logins", json=body).json()["token"]
    agent = TestClient(studio.app, headers={"Authorization": f"Bearer {token}"})

    assert file(agent, two, path).status_code == 403


def test_a_phones_datasheet_names_no_earlier_pass(studio, two):
    earlier = passes(studio, two)[1]["id"]

    def named(client):
        sheet = client.get(f"{API}/projects/{two}/datasheet").json()
        return {p.get("previous") for p in sheet["product_states"]} - {None}

    assert named(studio) == {earlier}
    assert named(phone(studio)) == set()


PICTURE = "/api/v1/projects/{project_id}/passes/{reconstruction}/picture"
JPEG = b"\xff\xd8\xff\xe0 a picture \xff\xd9"


def picture_url(pid, rec):
    return f"{API}/projects/{pid}/passes/{rec}/picture"


def test_a_pass_keeps_the_picture_sent_for_it_and_the_list_says_so(studio, two):
    newest, earlier = (row["id"] for row in passes(studio, two))
    assert [row["picture"] for row in passes(studio, two)] == [None, None]
    assert studio.get(picture_url(two, earlier)).status_code == 404

    put = studio.put(picture_url(two, earlier), content=JPEG)

    assert put.status_code == 200, put.text
    rows = {row["id"]: row for row in passes(studio, two)}
    assert rows[earlier]["picture"] == put.json()["picture"] and rows[newest]["picture"] is None
    assert rows[earlier]["picture_stale"] is False
    got = studio.get(picture_url(two, earlier))
    assert got.content == JPEG and got.headers["content-type"] == "image/jpeg"
    folder = store_of(studio, two).reconstruction(earlier)
    assert (folder / "picture.jpg").read_bytes() == JPEG
    assert not list(folder.glob(".picture*"))


def test_the_picture_is_not_among_the_passs_products(studio, two):
    newest = passes(studio, two)[0]["id"]
    before = sheet_of(studio, two)
    assert studio.put(picture_url(two, newest), content=JPEG).status_code == 200

    assert sheet_of(studio, two) == before
    held = store_of(studio, two)
    logical = held.layout.logical(held.reconstruction(newest) / "picture.jpg")
    assert studio.get(f"{API}/projects/{two}/files/{logical}").status_code == 404


def test_a_picture_is_replaced_only_once_the_pass_has_a_newer_product(studio, two):
    rec = passes(studio, two)[0]["id"]
    folder = store_of(studio, two).reconstruction(rec)
    first = studio.put(picture_url(two, rec), content=JPEG).json()

    again = studio.put(picture_url(two, rec), content=JPEG + b"2")

    assert again.status_code == 200 and again.json() == first
    assert (folder / "picture.jpg").read_bytes() == JPEG
    product = next(p for p in (folder / "products").iterdir() if p.suffix in (".glb", ".ply"))
    later = (folder / "picture.jpg").stat().st_mtime + 5
    os.utime(product, (later, later))
    assert passes(studio, two)[0]["picture_stale"] is True
    os.utime(folder / "picture.jpg", (later - 10, later - 10))
    assert studio.put(picture_url(two, rec), content=JPEG + b"2").status_code == 200
    assert (folder / "picture.jpg").read_bytes() == JPEG + b"2"


def test_the_picture_is_cached_by_the_files_time(studio, two):
    rec = passes(studio, two)[0]["id"]
    studio.put(picture_url(two, rec), content=JPEG)

    got = studio.get(picture_url(two, rec))
    again = studio.get(picture_url(two, rec), headers={"If-None-Match": got.headers["etag"]})

    assert got.headers["cache-control"] == "private, no-cache"
    assert again.status_code == 304 and again.content == b""
    path = store_of(studio, two).reconstruction(rec) / "picture.jpg"
    os.utime(path, (1_000_000_000, 1_000_000_000))
    changed = studio.get(picture_url(two, rec), headers={"If-None-Match": got.headers["etag"]})
    assert changed.status_code == 200 and changed.headers["etag"] != got.headers["etag"]


def test_a_picture_is_taken_only_for_a_finished_full_pass_of_the_project(studio, farm, two):
    for name in _bad(studio, farm, two):
        # Encoded whole, or the client folds `a/../a` into `a` before it is sent.
        sent = quote(name, safe="").replace(".", "%2E")
        put = studio.put(picture_url(two, sent), content=JPEG)
        got = studio.get(picture_url(two, sent))
        assert put.status_code in (404, 405), (name, put.text)
        assert got.status_code in (404, 405), (name, got.text)
    held = store_of(studio, two)
    assert not list(held.path.rglob("picture.jpg"))


@pytest.mark.parametrize("body", [b"", b"\x89PNG not one", JPEG + b"x" * (2 << 20)])
def test_a_picture_is_a_jpeg_of_at_most_2_mb(studio, two, body):
    rec = passes(studio, two)[0]["id"]

    answer = studio.put(picture_url(two, rec), content=body)

    assert answer.status_code == 422, answer.text
    assert passes(studio, two)[0]["picture"] is None


def test_the_pictures_are_the_studios_own(studio, two):
    rec = passes(studio, two)[0]["id"]
    studio.put(picture_url(two, rec), content=JPEG)
    code = studio.post(f"{API}/pairing/start").json()["code"]
    token = studio.post(f"{API}/pair", json={"code": code}).json()["token"]
    phone = {"Authorization": f"Bearer {token}"}

    assert ROUTES["PUT", PICTURE] == ROUTES["GET", PICTURE] == "owner"
    assert not {("PUT", PICTURE), ("GET", PICTURE)} & set(AGENT_ROUTES)
    assert studio.get(picture_url(two, rec), headers=phone).status_code == 403
    assert studio.put(picture_url(two, rec), content=JPEG, headers=phone).status_code == 403
