"""The pass's cameras in the Studio: stored with the products, served with the transform from the
preview's frame, and the photographs they are drawn with the right way up."""

import io
import json
import math

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import ExifTags, Image
from svc_helpers import AUTH, HEADER, FakePreview, depth_png, make_app, record, upload
from test_fullpass import DATASHEET, FakeServer, start, wait_for
from test_import import folder_of, settle

API = "/api/v1"
PHOTO_ONLY = DATASHEET | {
    "sfm": {"images": 5, "upright": {"determined": True}},
    "frame": {"name": "model", "up": "+z"},
}


def jpeg(color, orientation=1, size=(64, 48)) -> bytes:
    exif = Image.Exif()
    exif.get_ifd(ExifTags.IFD.Exif)[ExifTags.Base.FocalLengthIn35mmFilm] = 26
    if orientation != 1:
        exif[ExifTags.Base.Orientation] = orientation
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def ring(n: int) -> list[tuple[np.ndarray, np.ndarray]]:
    """(centre, camera-to-world) of n cameras on a circle looking at the origin, z up."""
    out = []
    for i in range(n):
        a = 2 * math.pi * i / (n + 1)
        centre = np.array([4 * math.cos(a), 4 * math.sin(a), 1.5 + 0.1 * i])
        z = -centre / np.linalg.norm(centre)
        x = np.cross(z, [0, 0, 1])
        x /= np.linalg.norm(x)
        out.append((centre, np.column_stack([x, np.cross(z, x), z])))
    return out


def cameras_for(body: dict, collinear: bool = False) -> bytes:
    cameras = []
    images = body["inputs"]["working_images"]
    for i, (entry, (centre, rot)) in enumerate(zip(images, ring(len(images)), strict=True)):
        cameras.append(
            {
                "run_id": entry["run_id"],
                "photo_id": entry["photo_id"],
                "position": [float(i), 0.0, 0.0] if collinear else centre.tolist(),
                "rotation": rot.tolist(),
                "width": 64,
                "height": 48,
                "fx": 50.0,
                "fy": 50.0,
                "cx": 32.0,
                "cy": 24.0,
                "model": "PINHOLE",
            }
        )
    return json.dumps({"cameras": cameras, "points": [[0, 0, 0, 200, 100, 50]]}).encode()


# The preview's frame: the pass's, turned, scaled and shifted.
SCALE = 2.5
TURN = np.array([[0.0, -1.0, 0.0], [0.0, 0.0, -1.0], [1.0, 0.0, 0.0]])
SHIFT = np.array([1.0, -2.0, 3.0])


@pytest.fixture
def studio(tmp_path, monkeypatch):
    """(client, app, fake server), the preview placing photographs in a frame of its own."""

    def snapshot(self):
        cameras = []
        for i, (meta, (centre, _)) in enumerate(
            zip(self.metas, ring(len(self.metas)), strict=True)
        ):
            mine = TURN.T @ (centre - SHIFT) / SCALE
            if i == 0:
                mine += [3.0, -2.0, 1.0]  # one the preview misplaced
            x, y, z = (float(v) for v in mine)
            cameras.append(
                {
                    "photo_id": meta.photo_id,
                    "run_id": meta.run_id,
                    "position": {"x": x, "y": y, "z": z},
                    "orientation": {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0},
                }
            )
        return {
            "scale_state": "arbitrary",
            "frame": {"name": "model", "up": None},
            "cameras": cameras,
            "points": {"count": 0, "xyz": [], "rgb": []},
        }

    monkeypatch.setattr(FakePreview, "snapshot", snapshot)
    fake = FakeServer()
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as client:
        yield client, app, fake


def imported(client, app, tmp_path, files: dict[str, bytes]) -> str:
    pid = client.post(f"{API}/projects", json={"name": "Pipes"}).json()["id"]
    folder = folder_of(tmp_path, files)
    run = client.post(f"{API}/projects/{pid}/import", json={"folder": str(folder)}).json()["run_id"]
    settle(client, pid, run)
    app.state.drain(pid)
    return pid


def five(client, app, tmp_path) -> str:
    colours = [(30 * i, 90, 140) for i in range(5)]
    return imported(client, app, tmp_path, {f"{i}.jpg": jpeg(c) for i, c in enumerate(colours)})


def test_a_photo_only_pass_serves_its_cameras_and_the_way_from_the_preview(studio, tmp_path):
    client, app, fake = studio
    fake.sheet, fake.cameras = PHOTO_ONLY, cameras_for
    pid = five(client, app, tmp_path)
    assert client.get(f"{API}/projects/{pid}/full-pass/cameras").status_code == 404
    job = wait_for(client, pid, start(client, pid))
    assert job["state"] == "done", job
    rec = job["result"]["reconstruction"]
    stored = app.state.store.get(pid).recce_dir / "reconstructions" / rec / "cameras.json"
    assert stored.is_file()

    got = client.get(f"{API}/projects/{pid}/full-pass/cameras").json()
    assert got["reconstruction"] == rec and got["frame"] == {"name": "model", "up": "+z"}
    assert got["own_frame"] is True
    assert len(got["cameras"]) == 5 and all(c["upright"] for c in got["cameras"])
    assert got["points"] == [[0, 0, 0, 200, 100, 50]]
    t = got["from_preview"]
    assert t["scale"] == pytest.approx(SCALE) and t["matched"] == 4 and t["rms"] < 1e-6
    assert np.allclose(t["rotation"], TURN) and np.allclose(t["translation"], SHIFT)


def test_shared_cameras_on_a_line_give_no_transform(studio, tmp_path):
    client, app, fake = studio
    fake.sheet, fake.cameras = PHOTO_ONLY, lambda body: cameras_for(body, collinear=True)
    pid = five(client, app, tmp_path)
    assert wait_for(client, pid, start(client, pid))["state"] == "done"
    got = client.get(f"{API}/projects/{pid}/full-pass/cameras").json()
    assert got["from_preview"] is None and len(got["cameras"]) == 5


def test_a_pass_from_a_server_that_sends_no_cameras_still_comes_home(studio, tmp_path):
    client, app, fake = studio
    fake.sheet = PHOTO_ONLY
    pid = five(client, app, tmp_path)
    assert wait_for(client, pid, start(client, pid))["state"] == "done"
    got = client.get(f"{API}/projects/{pid}/full-pass/cameras").json()
    assert got["cameras"] == [] and got["points"] is None and got["from_preview"] is None


def test_a_pass_at_the_phones_poses_keeps_the_previews_frame(studio):
    client, app, fake = studio
    fake.sheet = DATASHEET | {"sfm": {"images": 3, "sim3_scale": 1.001}}
    fake.cameras = cameras_for
    pid = client.post(f"{API}/projects", json={"name": "Room"}).json()["id"]
    run = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
    for i in (1, 2, 3):
        assert upload(client, pid, run, i).status_code == 202
    app.state.drain(pid)
    assert wait_for(client, pid, start(client, pid))["state"] == "done"
    got = client.get(f"{API}/projects/{pid}/full-pass/cameras").json()
    assert got["own_frame"] is False
    assert got["from_preview"]["scale"] == 1.0
    assert got["from_preview"]["rotation"] == np.eye(3).tolist()
    assert got["from_preview"]["translation"] == [0.0, 0.0, 0.0]
    assert not any(c["upright"] for c in got["cameras"])  # the sensor's landscape, as taken
    snap = client.get(f"{API}/projects/{pid}/preview").json()
    assert not any(c.get("upright") for c in snap["cameras"])


@pytest.mark.parametrize(
    "spoil",
    [
        {"run_id": "../../x"},
        {"position": [1.0, float("nan"), 0.0]},
        {"rotation": [[1, 0, 0]]},
        {"fx": "wide"},
    ],
)
def test_cameras_that_are_not_cameras_fail_the_pass(studio, tmp_path, spoil):
    client, app, fake = studio

    def bad(body):
        doc = json.loads(cameras_for(body))
        doc["cameras"][0] |= spoil
        return json.dumps(doc).encode()

    fake.sheet, fake.cameras = PHOTO_ONLY, bad
    pid = five(client, app, tmp_path)
    job = wait_for(client, pid, start(client, pid))
    assert job["state"] == "failed" and "cameras" in job["error"], job


def test_a_paired_phone_may_read_the_cameras(studio):
    from recon.service.auth import ROUTES

    assert ROUTES[("GET", "/api/v1/projects/{project_id}/full-pass/cameras")] == "phone"


def size_of(data: bytes) -> tuple[int, int]:
    with Image.open(io.BytesIO(data)) as im:
        return im.size


def test_an_imported_portrait_photograph_is_upright_everywhere(studio, tmp_path):
    """EXIF orientation 6: stored landscape, taken portrait."""
    client, app, fake = studio
    fake.sheet = PHOTO_ONLY
    pid = imported(client, app, tmp_path, {"p.jpg": jpeg((10, 200, 10), orientation=6)})
    photo = app.state.store.get(pid).photos()[0]
    thumb = client.get(f"{API}/projects/{pid}/thumbs/{photo['run']}/{photo['id']}")
    assert size_of(thumb.content) == (48, 64)
    camera = client.get(f"{API}/projects/{pid}/preview").json()["cameras"][0]
    # The preview's camera is in the pixels as stored: the picture on it is turned back by this.
    assert camera["upright"] is True and camera["turn"] == 90
    assert wait_for(client, pid, start(client, pid))["state"] == "done"
    working = fake.blobs[fake.jobs[0]["inputs"]["working_images"][0]["sha256"]]
    assert size_of(working) == (48, 64)  # what the pass solves its camera on


def test_a_phones_photograph_keeps_the_sensors_landscape(studio):
    client, app, _ = studio
    pid = client.post(f"{API}/projects", json={"name": "Room"}).json()["id"]
    run = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
    sensor = jpeg((10, 200, 10), orientation=6)
    files = {"image": ("1.jpg", sensor, "image/jpeg"), "depth": ("d.png", depth_png(), "image/png")}
    resp = client.post(
        f"{API}/projects/{pid}/runs/{run}/photos", files=files, data={"meta": json.dumps(record(1))}
    )
    assert resp.status_code == 202, resp.text
    app.state.drain(pid)
    photo = app.state.store.get(pid).photos()[0]
    thumb = client.get(f"{API}/projects/{pid}/thumbs/{run}/{photo['id']}")
    assert size_of(thumb.content) == (64, 48)
    camera = client.get(f"{API}/projects/{pid}/preview").json()["cameras"][0]
    assert not camera.get("upright") and not camera.get("turn")


def test_a_pass_says_how_the_photographs_stand_against_it(studio, tmp_path):
    client, app, fake = studio
    fake.sheet, fake.cameras = PHOTO_ONLY, cameras_for
    pid = five(client, app, tmp_path)
    job = wait_for(client, pid, start(client, pid))
    project = app.state.store.get(pid)
    rec = project.recce_dir / "reconstructions" / job["result"]["reconstruction"]
    url = f"{API}/projects/{pid}/full-pass/cameras"
    # A pass that does not list what went in cannot be compared with the project.
    assert client.get(url).json()["photographs"] is None

    stored = project.photos()
    sent = [{"run_id": p["run"], "photo_id": p["id"]} for p in stored]
    sheet = json.loads((rec / "datasheet.json").read_text())
    sheet |= {"made_at": "2026-12-25T09:10:00Z", "inputs": {"photos": sent, "omitted": []}}
    (rec / "datasheet.json").write_text(json.dumps(sheet))
    cameras = json.loads((rec / "cameras.json").read_text())
    cameras["cameras"] = cameras["cameras"][:3]
    (rec / "cameras.json").write_text(json.dumps(cameras))

    got = client.get(url).json()["photographs"]
    assert got["made_at"] == "2026-12-25T09:10:00Z"
    assert (got["stored"], got["sent"], got["placed"]) == (5, 5, 3)
    assert (got["added"], got["removed"]) == (0, 0)
    assert got["runs"] == [{"run_id": sent[0]["run_id"], "sent": 5, "placed": 3}]
    listed = client.get(f"{API}/projects/{pid}/photos", params={"status": "unplaced"}).json()
    assert [(u["run_id"], u["photo_id"], u["name"]) for u in got["unplaced"]] == sorted(
        (p["run_id"], p["photo_id"], p["name"]) for p in listed["photos"]
    )

    # One that was not part of the pass, and one of its own that is gone.
    sheet["inputs"]["photos"] = [*sent[1:], {"run_id": sent[0]["run_id"], "photo_id": "gone.jpg"}]
    (rec / "datasheet.json").write_text(json.dumps(sheet))
    got = client.get(url).json()["photographs"]
    assert (got["added"], got["removed"]) == (1, 1)
