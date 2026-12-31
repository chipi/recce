"""Surveyed check points given to a project (ADR-0048): the files, the refusals, the figures at
points left out of the fit, who may ask, and what a backup carries."""

import io
import json
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, make_app
from test_roles import phone

from recon.ruler import control_points
from recon.service import check_points

API = "/api/v1"
UNCHECKED = "No accuracy check: no reference or check points were given."
# Cameras on a ring about a model, and the way from the model's frame to the survey's.
W, H, FULL, FOCAL = 192, 144, 3, 250.0
TURN = np.array([[0.36, -0.8, 0.48], [0.8, 0.0, -0.6], [0.48, 0.6, 0.64]])
SCALE, SHIFT = 2.0, np.array([455.0, 434.0, 38.0])
ON_MODEL = np.array(
    [[0.3, 0.2, 0.5], [-0.3, 0.3, 0.5], [0.2, -0.4, 0.5], [-0.4, -0.2, 0.5],
     [0.5, 0.1, -0.2], [0.1, 0.5, 0.2]]
)  # fmt: skip
CAMERAS = 12


def surveyed(points=ON_MODEL):
    return SCALE * points @ TURN.T + SHIFT


def camera(index):
    angle = 2 * np.pi * index / CAMERAS
    eye = np.array([3 * np.cos(angle), 3 * np.sin(angle), 1.5 + 0.4 * (index % 3)])
    z = -eye / np.linalg.norm(eye)
    x = np.cross(z, [0, 0, 1])
    x /= np.linalg.norm(x)
    return np.column_stack([x, np.cross(z, x), z]), eye


def points_csv(found=None):
    found = surveyed() if found is None else found
    return "GCP_label,X,Y,Z\n" + "".join(
        f"P{i},{p[0]},{p[1]},{p[2]}\n" for i, p in enumerate(found)
    )


def observations_csv(cameras=CAMERAS, only=None):
    lines = []
    for index in range(cameras):
        rotation, eye = camera(index)
        local = (ON_MODEL - eye) @ rotation
        u = FULL * (FOCAL * local[:, 0] / local[:, 2] + W / 2)
        v = FULL * (FOCAL * local[:, 1] / local[:, 2] + H / 2)
        lines += [
            f"DSC{index:05d},P{i},{a},{b}\n"
            for i, (a, b) in enumerate(zip(u, v, strict=True))
            if only is None or only(index, i)
        ]
    return "".join(lines)


def solved_pass(app, pid: str, state="arbitrary") -> str:
    """A finished full pass over the ring, and the runs' records of its photographs."""
    project = app.state.store.get(pid)
    run = project.runs_dir / "run-a"
    run.mkdir(parents=True, exist_ok=True)
    records = [
        {
            "file": f"images/{i:06d}.png",
            "source_name": f"DSC{i:05d}.JPG",
            "width": W * FULL,
            "height": H * FULL,
        }
        for i in range(CAMERAS)
    ]
    (run / "images.json").write_text(json.dumps({"images": records}))
    rec, folder = project.new_reconstruction("full")
    rows = []
    for i in range(CAMERAS):
        rotation, eye = camera(i)
        rows.append(
            {"run_id": "run-a", "photo_id": f"{i:06d}.png", "position": eye.tolist(),
             "rotation": rotation.tolist(), "fx": FOCAL, "fy": FOCAL, "cx": W / 2, "cy": H / 2,
             "width": W, "height": H, "model": "PINHOLE"}
        )  # fmt: skip
    (folder / "cameras.json").write_text(json.dumps({"cameras": rows}))
    lens = {"model": "PINHOLE", "params": [FOCAL, FOCAL, W / 2, H / 2]}
    sheet = {"datasheet": 1, "kind": "full", "scale": {"state": state}, "limits": [UNCHECKED]}
    sheet |= {"frame": {"name": "model", "up": "+z"}, "sfm": {"cameras": [lens]}}
    (folder / "datasheet.json").write_text(json.dumps(sheet))
    project.set_reconstruction_status(rec, "done")
    return rec


@pytest.fixture
def app(tmp_path):
    return make_app(tmp_path)


@pytest.fixture
def client(app):
    with TestClient(app, headers=AUTH) as c:
        yield c


@pytest.fixture
def pid(client):
    return client.post(f"{API}/projects", json={"name": "Summit"}).json()["id"]


def give(client, pid, points=None, observations=None, unit="m", place=False):
    """Gives the files and, unless `place`, leaves the points as check points only, as a project
    that had them before ADR-0049 does; test_control_points.py covers the placing."""
    body = {"unit": unit}
    if points is not None:
        body["points"] = points
    if observations is not None:
        body["observations"] = observations
    got = client.put(f"{API}/projects/{pid}/check-points", json=body)
    if got.status_code == 200 and not place:
        url = f"{API}/projects/{pid}/check-points/roles"
        got = client.put(url, json={"placed": False})
    return got


def read(client, pid):
    return client.get(f"{API}/projects/{pid}/check-points").json()


def limits(client, pid):
    return client.get(f"{API}/projects/{pid}/datasheet").json()["limits"]


def by_label(result):
    return {r["label"]: r for r in result["points"]}


def test_nothing_given_leaves_the_datasheets_line(client, app, pid):
    solved_pass(app, pid)
    assert read(client, pid) == {
        "given": None,
        "reconstruction": read(client, pid)["reconstruction"],
        "result": None,
        "limit": None,
        "roles": {},
        "placement": None,
    }
    assert UNCHECKED in limits(client, pid)


def test_points_that_are_right_leave_nothing_over_and_the_unit_is_carried(client, app, pid):
    rec = solved_pass(app, pid)
    got = give(client, pid, points_csv(), observations_csv(), unit="ft")
    assert got.status_code == 200, got.text
    said = read(client, pid)
    result = said["result"]
    assert said["reconstruction"] == rec and said["given"]["unit"] == "ft"
    assert said["given"]["points"] == 6 and said["given"]["observations"] == 6 * CAMERAS
    assert result["state"] == "figure" and result["points_usable"] == 6
    assert result["error"]["points"] == 6 and result["error"]["max"] < 1e-5
    assert by_label(result)["P0"]["photographs"] == CAMERAS
    assert (result["size"]["state"], result["size"]["percent"]) == ("no-size", None)
    (line,) = [x for x in limits(client, pid) if "surveyed points" in x]
    assert line.startswith("Checked at 6 of 6 surveyed points") and " ft typical" in line
    assert UNCHECKED not in limits(client, pid)


def test_a_point_moved_by_a_known_amount_shows_that_amount(client, app, pid):
    solved_pass(app, pid)
    moved = surveyed()
    moved[2] += [0, 0, 0.2]
    give(client, pid, points_csv(moved), observations_csv())
    result = read(client, pid)["result"]
    rows = by_label(result)
    assert rows["P2"]["error"] == pytest.approx(0.2, abs=0.01)
    assert result["error"]["max"] == rows["P2"]["error"]
    assert max(r["error"] for label, r in rows.items() if label != "P2") < rows["P2"]["error"]


def test_a_size_is_compared_with_the_points_in_their_unit(client, app, pid):
    solved_pass(app, pid, state="metric-from-priors")  # a model unit is shown as 1 m
    # In the points' frame a model unit is 2 m, so the model is half the size they say.
    give(client, pid, points_csv(), observations_csv())
    assert read(client, pid)["result"]["size"]["percent"] == pytest.approx(-50)
    give(client, pid, unit="mm")
    assert read(client, pid)["result"]["size"]["percent"] == pytest.approx(49_900)
    give(client, pid, unit="unknown")
    assert read(client, pid)["result"]["size"]["state"] == "unit-unknown"


def test_a_point_seen_once_and_one_in_no_placed_photograph_are_refused_with_why(client, app, pid):
    solved_pass(app, pid)
    seen = observations_csv(only=lambda photo, point: point != 1 or photo == 0)
    seen = "\n".join(x for x in seen.splitlines() if ",P3," not in x) + "\n"
    seen += "other-1,P3,10,10\nother-2,P3,11,11\nDSC00000,elsewhere,1,1\n"
    give(client, pid, points_csv(), seen)
    result = read(client, pid)["result"]
    rows = by_label(result)
    assert rows["P1"]["why"] == "seen in fewer than two placed photographs"
    assert rows["P3"]["why"] == "its photographs are not in this pass: 0 of 2 are placed"
    assert result["points_given"] == 6 and result["points_usable"] == 4
    assert result["error"]["points"] == 4
    assert result["unknown_labels"] == ["elsewhere"]
    assert result["left_out"]["total"] == 2


@pytest.mark.parametrize(("usable", "state"), [(3, "fit"), (2, "none")])
def test_fewer_than_four_usable_points_give_no_independent_figure(client, app, pid, usable, state):
    solved_pass(app, pid, state="metric-from-priors")
    give(client, pid, points_csv(), observations_csv(only=lambda _, point: point < usable))
    said = read(client, pid)
    result = said["result"]
    assert result["state"] == state and result["error"] is None
    assert result["points_usable"] == usable
    assert all(r["error"] is None for r in result["points"])
    assert (result["size"]["percent"] is None) == (state == "none")
    expected = (
        f"No accuracy check: {usable} of 6 surveyed points could be used, and a figure"
        " independent of the fit needs 4."
    )
    if state == "fit":  # three points fit the model, and the fit says how its size compares
        expected += " The model is 50% smaller than the points say."
    assert said["limit"] == expected
    assert said["limit"] in limits(client, pid)


def test_without_a_full_pass_the_points_are_kept_and_not_judged(client, app, pid):
    give(client, pid, points_csv(), observations_csv())
    said = read(client, pid)
    assert said["reconstruction"] is None
    assert said["result"]["why"] == "check points are judged on a full pass"


@pytest.mark.parametrize(
    ("points", "observations", "said"),
    [
        ("a,1,2,3\nb,1,x,3\n", "p,a,1,2\n", "points file: line 2 holds no number"),
        ("a,1,2,3\n\nb,1,2\n", "p,a,1,2\n", "points file: line 3 has not 4 fields"),
        ("a,1,2,nan\n", "p,a,1,2\n", "points file: line 1 holds a number that is out of range"),
        ("a,1,2,1e300\n", "p,a,1,2\n", "points file: line 1 holds a number that is out of range"),
        ("a,1,2,3\na,4,5,6\n", "p,a,1,2\n", "points file: line 2 gives a point a second time"),
        (",1,2,3\n", "p,a,1,2\n", "points file: line 1 holds no usable label"),
        ("a,1,2,3\n", "p,a,1,2\np,a,3,4\n", "observations file: line 2 gives a point in a"),
        ("a,1,2,3\n", "p,a,one,two\nq,a,1,z\n", "observations file: line 2 holds no number"),
        ("a;1;2;3\n", "p,a,1,2\n", "points file: this file seems to use ';' between values"),
        ("\x00\x01binary", "p,a,1,2\n", "points file: line 1"),
        ("", "p,a,1,2\n", "points file: it holds no point"),
    ],
)
def test_a_file_that_is_not_one_of_the_two_formats_is_refused_with_its_line(
    client, pid, points, observations, said
):
    got = give(client, pid, points, observations)
    assert got.status_code == 422, got.text
    assert got.json()["detail"].startswith(said)
    assert read(client, pid)["given"] is None


@pytest.mark.parametrize("observations", [None, "", "photo,label,x,y\n"])
def test_points_given_with_nothing_marked_wait_for_marks(client, app, pid, observations):
    solved_pass(app, pid)
    assert give(client, pid, points_csv(), observations, place=True).status_code == 200
    said = read(client, pid)
    assert said["given"]["points"] == 6 and said["given"]["observations"] == 0
    assert said["result"]["state"] == "none" and said["result"]["error"] is None
    assert said["result"]["why"] == "6 points wait to be marked in the photographs"
    assert said["placement"]["state"] == "not-placed" and set(said["roles"]) == {
        f"P{i}" for i in range(6)
    }
    line = "No accuracy check. Not placed: 6 points wait to be marked in the photographs."
    assert line in limits(client, pid)


def test_too_much_is_refused(client, pid, monkeypatch):
    big = "a,1,2,3\n" + " " * check_points.MOST_BYTES
    assert give(client, pid, big, "p,a,1,2\n").status_code == 422
    wide = "a,1,2,3\n" + "é" * (check_points.MOST_BYTES // 2 + 1)
    assert "larger than 1 MB" in give(client, pid, wide, "p,a,1,2\n").json()["detail"]
    monkeypatch.setattr(check_points, "MOST_POINTS", 2)
    assert "more than 2 points" in give(client, pid, points_csv(), "p,a,1,2\n").json()["detail"]
    assert give(client, pid, "a,1,2,3\n", "p,a,1,2\n", unit="cubit").status_code == 422


def test_one_file_is_replaced_and_the_other_stays_and_both_go(client, app, pid):
    solved_pass(app, pid)
    assert give(client, pid, observations=observations_csv()).status_code == 422  # no points
    give(client, pid, points_csv(), observations_csv())
    moved = surveyed()
    moved[2] += [0, 0, 0.2]
    assert give(client, pid, points_csv(moved)).status_code == 200
    assert read(client, pid)["result"]["error"]["max"] == pytest.approx(0.2, abs=0.01)
    assert give(client, pid, "a,b\nc,d\n").status_code == 422
    assert read(client, pid)["result"]["error"]["max"] == pytest.approx(0.2, abs=0.01)
    assert client.delete(f"{API}/projects/{pid}/check-points").status_code == 200
    assert read(client, pid)["given"] is None and UNCHECKED in limits(client, pid)
    assert client.delete(f"{API}/projects/{pid}/check-points").status_code == 404


def test_a_kept_file_that_came_in_broken_says_so_and_the_datasheet_still_answers(client, app, pid):
    solved_pass(app, pid)
    give(client, pid, points_csv(), observations_csv())
    folder = app.state.store.get(pid).path / "references" / "check_points"
    (folder / "points.csv").write_text("not,a\nfile\n")
    said = read(client, pid)
    assert said["given"]["error"].startswith("points file: line 1")
    assert said["result"]["state"] == "none"
    assert any(x.startswith("No accuracy check: points file") for x in limits(client, pid))


def test_only_the_studio_writes_and_a_phone_reads_the_newest_pass_alone(client, app, pid):
    rec = solved_pass(app, pid)
    give(client, pid, points_csv(), observations_csv())
    other = phone(client)
    url = f"{API}/projects/{pid}/check-points"
    assert other.get(url).status_code == 200
    assert other.get(url, params={"reconstruction": rec}).status_code == 403
    assert other.put(url, json={"unit": "m"}).status_code == 403
    assert other.delete(url).status_code == 403
    assert TestClient(app).get(url).status_code == 401
    assert client.get(url, params={"reconstruction": "rec-nope"}).status_code == 404


def test_an_agent_reads_the_line_in_the_quality_view(client, app, pid):
    solved_pass(app, pid)
    give(client, pid, points_csv(), observations_csv())
    said = client.get(f"{API}/agent-view/projects/{pid}/quality").json()
    statements = [s["untrusted_text"] for s in said["statements"]]
    assert any(s.startswith("Checked at 6 of 6") for s in statements)


def test_the_backup_carries_the_files_and_brings_them_back(client, app, pid, tmp_path):
    give(client, pid, points_csv(), observations_csv())
    catalog = client.get(f"{API}/catalogs").json()["open"]
    got = client.get(f"{API}/catalogs/{catalog}/backup/file?what=lean")
    assert got.status_code == 200, got.text
    with zipfile.ZipFile(io.BytesIO(got.content)) as z:
        names = {n.split("/", 1)[1] for n in z.namelist() if "/" in n}
    files = {f"references/check_points/{n}" for n in ("points.csv", "observations.csv")}
    assert files <= names and "references/check_points/given.json" in names
    other = tmp_path / "elsewhere"
    other.mkdir()
    fresh = make_app(other)
    with TestClient(fresh, headers=AUTH) as into:
        target = into.get(f"{API}/catalogs").json()["open"]
        into.post(
            f"{API}/catalogs/{target}/backup/import",
            content=got.content,
            headers={"content-type": "application/zip"},
        )
        assert read(into, pid)["given"]["points"] == 6


def test_the_ruler_and_the_studio_read_the_same_files_the_same_way(tmp_path):
    path = tmp_path / "object.csv"
    path.write_text("\ufeff" + points_csv())
    assert set(control_points.read_points(path)) == {f"P{i}" for i in range(6)}


def test_one_photograph_named_two_ways_counts_once(client, app, pid):
    solved_pass(app, pid)
    extra = observations_csv(cameras=1).replace("DSC00000,", "DSC00000.JPG,")
    give(client, pid, points_csv(), observations_csv() + extra)
    result = read(client, pid)["result"]
    assert by_label(result)["P0"]["photographs"] == CAMERAS
    assert result["left_out"]["total"] == 6
    assert result["left_out"]["first"][0]["why"] == "the point is given twice in this photograph"


@pytest.mark.parametrize("cameras", [None, "not json", '{"cameras": [{}]}'])
def test_a_pass_whose_cameras_cannot_be_read_is_said_and_breaks_nothing(client, app, pid, cameras):
    rec = solved_pass(app, pid)
    path = app.state.store.get(pid).reconstruction(rec) / "cameras.json"
    if cameras is None:
        path.unlink()
    else:
        path.write_text(cameras)
    give(client, pid, points_csv(), observations_csv())
    result = read(client, pid)["result"]
    assert result["state"] == "none" and result["error"] is None
    assert any(x.startswith("No accuracy check: ") for x in limits(client, pid))
