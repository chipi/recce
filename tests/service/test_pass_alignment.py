"""The way from one pass's frame into another's, from the photographs both placed."""

import json

import numpy as np
import pytest
from test_fullpass import DATASHEET, start, wait_for
from test_pass_cameras import PHOTO_ONLY, cameras_for, five, studio

from recon.service import pass_cameras
from recon.service.auth import AGENT_ROUTES, ROUTES

__all__ = ["studio"]  # fixture

API = "/api/v1"
PHONE = DATASHEET | {"mesh": {"triangles": 5, "poses": "prior"}}
ROUTE = ("GET", "/api/v1/projects/{project_id}/passes/alignment")

# The later pass's frame: the earlier one's, turned, scaled and shifted.
SCALE = 0.4
TURN = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]])
SHIFT = np.array([5.0, 1.0, -2.0])


def changed(edit):
    """The fake node's cameras, with `edit` applied to the list."""

    def made(body: dict) -> bytes:
        doc = json.loads(cameras_for(body))
        doc["cameras"] = edit(doc["cameras"])
        return json.dumps(doc).encode()

    return made


def moved(cameras: list[dict]) -> list[dict]:
    for c in cameras:
        c["position"] = (SCALE * TURN @ np.array(c["position"]) + SHIFT).tolist()
    return cameras


def two_passes(client, fake, app, tmp_path, first=cameras_for, second=None, sheets=None):
    """(project, the earlier pass, the later one)."""
    pid = five(client, app, tmp_path)
    made = []
    for cameras, sheet in zip(
        (first, second or changed(moved)), sheets or (PHOTO_ONLY, PHOTO_ONLY), strict=True
    ):
        fake.sheet, fake.cameras = sheet, cameras
        job = wait_for(client, pid, start(client, pid))
        assert job["state"] == "done", job
        made.append(job["result"]["reconstruction"])
    assert made[0] != made[1]
    return pid, *made


def aligned(client, pid, a, b) -> dict:
    got = client.get(f"{API}/projects/{pid}/passes/alignment", params={"a": a, "b": b})
    assert got.status_code == 200, got.text
    return got.json()


def test_the_later_pass_is_brought_into_the_earlier_ones_frame(studio, tmp_path):
    client, app, fake = studio

    # Listed backwards, and one misplaced: matched by identity, and the fit is not bent.
    def second(cameras):
        out = moved(cameras)[::-1]
        out[0]["position"] = [40.0, 40.0, 40.0]
        return out

    pid, a, b = two_passes(client, fake, app, tmp_path, second=changed(second))

    got = aligned(client, pid, a, b)

    assert (got["a"], got["b"], got["why"]) == (a, b, None)
    assert got["shared"] == 5 and got["placed"] == {"a": 5, "b": 5}
    fit = got["fit"]
    assert fit["matched"] == 4 and fit["rms"] < 1e-6
    assert fit["scale"] == pytest.approx(1 / SCALE)
    assert np.allclose(fit["rotation"], TURN.T)
    assert np.allclose(fit["translation"], -(TURN.T @ SHIFT) / SCALE)
    assert got["up"] == [0.0, 0.0, 1.0]


def _in_a_line(cameras):
    return [c | {"position": [float(i), 0.0, 0.0]} for i, c in enumerate(cameras)]


@pytest.mark.parametrize(
    ("second", "why", "shared"),
    [
        (lambda c: c[:2], "few_shared", 2),
        (lambda c: [c[i] | {"photo_id": f"other-{i}"} for i in range(5)], "few_shared", 0),
        (_in_a_line, "on_a_line", 5),
        (lambda c: [], "no_cameras", 0),
    ],
)  # fmt: skip
def test_what_cannot_be_lined_up_says_why(studio, tmp_path, second, why, shared):
    client, app, fake = studio
    pid, a, b = two_passes(client, fake, app, tmp_path, second=changed(second))

    got = aligned(client, pid, a, b)

    assert (got["fit"], got["why"], got["shared"]) == (None, why, shared)


def test_cameras_that_do_not_agree_give_the_error_and_the_limit(studio, tmp_path):
    client, app, fake = studio
    elsewhere = [[0, 0, 0], [9, 0, 1], [0, 7, 2], [3, 1, 8], [-6, -5, 1]]

    def scattered(cameras):
        return [c | {"position": p} for c, p in zip(cameras, elsewhere, strict=True)]

    pid, a, b = two_passes(client, fake, app, tmp_path, second=changed(scattered))

    got = aligned(client, pid, a, b)

    assert (got["fit"], got["why"], got["shared"]) == (None, "disagree", 5)
    assert got["error_limit"] == 0.2
    assert got["error_share"] is None or got["error_share"] > got["error_limit"]


@pytest.mark.parametrize(
    ("first_up", "second_up", "up"),
    [
        (False, True, TURN.T @ [0, 0, 1]),  # the later pass's up, carried into the earlier frame
        (True, False, [0, 0, 1]),
        (False, False, None),
    ],
)
def test_the_views_up_is_the_one_a_pass_determined(studio, tmp_path, first_up, second_up, up):
    client, app, fake = studio
    bare = DATASHEET | {"sfm": {"images": 5, "upright": {"determined": False}}}
    sheets = tuple(PHOTO_ONLY if known else bare for known in (first_up, second_up))
    pid, a, b = two_passes(client, fake, app, tmp_path, sheets=sheets)

    got = aligned(client, pid, a, b)["up"]

    assert got is None if up is None else np.allclose(got, up)


def test_only_finished_passes_of_the_project_are_lined_up(studio, tmp_path):
    client, app, fake = studio
    pid, a, b = two_passes(client, fake, app, tmp_path)
    url = f"{API}/projects/{pid}/passes/alignment"
    for name in ("rec-nothing", "", "..", f"{a}/../{b}", "/etc/passwd"):
        for said in ({"a": name, "b": b}, {"a": a, "b": name}):
            got = client.get(url, params=said)
            assert got.status_code == 404, (said, got.text)
            assert got.json()["detail"] == "no such full pass of this project"
    assert client.get(url, params={"a": a}).status_code == 422
    missing = client.get(f"{API}/projects/nope/passes/alignment", params={"a": a, "b": b})
    assert missing.status_code == 404


def test_the_route_is_the_studios_own_and_reads_only(studio, tmp_path):
    assert ROUTES[ROUTE] == "owner" and ROUTE not in AGENT_ROUTES
    client, app, fake = studio
    pid, a, b = two_passes(client, fake, app, tmp_path)
    folder = app.state.store.get(pid).recce_dir / "reconstructions"
    before = {p: p.stat().st_mtime_ns for p in folder.rglob("*") if p.is_file()}
    url = f"{API}/projects/{pid}/passes/alignment"
    code = client.post(f"{API}/pairing/start").json()["code"]
    token = client.post(f"{API}/pair", json={"code": code}).json()["token"]
    phone = {"Authorization": f"Bearer {token}"}

    assert client.get(url, params={"a": a, "b": b}, headers=phone).status_code == 403
    assert (
        client.get(url, params={"a": a, "b": b}, headers={"Authorization": ""}).status_code == 401
    )
    aligned(client, pid, a, b)
    assert {p: p.stat().st_mtime_ns for p in folder.rglob("*") if p.is_file()} == before


def test_two_passes_at_the_phones_poses_share_a_frame_without_cameras(studio, tmp_path):
    client, app, fake = studio
    none = changed(lambda cameras: [])

    pid, a, b = two_passes(
        client, fake, app, tmp_path, first=none, second=none, sheets=(PHONE, PHONE)
    )

    got = aligned(client, pid, a, b)
    assert (got["same_frame"], got["why"]) == (True, None)
    assert got["fit"]["scale"] == 1 and got["fit"]["rotation"] == np.eye(3).tolist()
    assert got["fit"]["translation"] == [0, 0, 0]


@pytest.mark.parametrize(
    ("sheet", "phones"),
    [
        ({"mesh": {"poses": "prior"}}, True),
        ({"mesh": {"poses": "preview"}}, True),
        ({"mesh": {"poses": None}, "sfm": {"registered": 5, "upright": {}}}, False),
        ({"mesh": {"poses": None}, "sfm": {"registered": 5}}, False),
        ({}, False),
    ],
    ids=["the phone's", "refined", "photographs", "photographs, old", "no datasheet"],
)
def test_which_passes_stand_at_the_phones_poses(sheet, phones):
    assert pass_cameras.phones_frame(sheet) is phones
