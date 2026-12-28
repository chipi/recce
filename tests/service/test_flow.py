import hashlib
import json

import httpx
from svc_helpers import AUTH, HEADER, collect_events, png_bytes, record, upload

from recon import capture_set

API = "/api/v1"


def test_project_folder_follows_rc03(client, tmp_path):
    pid = client.post(f"{API}/projects", json={"name": "Wreck 2027"}).json()["id"]
    folder = tmp_path / "projects" / "Wreck-2027"
    meta = json.loads((folder / "recce" / "project.json").read_text())
    assert meta["id"] == pid and meta["name"] == "Wreck 2027"
    assert (folder / "runs").is_dir() and (folder / "references").is_dir()
    assert (folder / "recce" / "catalog.sqlite3").is_file()
    listed = client.get(f"{API}/projects").json()
    assert listed == [
        {
            "id": pid,
            "name": "Wreck 2027",
            "created_at": meta["created_at"],
            "photo_count": 0,
            "rejected": 0,
            "latest_photo": None,
            "tags": [],
            "archived": False,
            "protected": False,
            "updated_at": listed[0]["updated_at"],
            "has_full_pass": False,
            "placed_share": None,
            "outcome": None,
            "thumbnail": None,
            "picture_pinned": False,
            "workflow": {
                "id": "iphone",
                "version": 1,
                "name": "iPhone with LiDAR",
                "latest_version": 1,
            },
        }
    ]
    assert client.post(f"{API}/projects", json={"name": "   "}).status_code == 422


def test_unknown_project_or_run_is_404(client, project):
    assert client.get(f"{API}/projects/prj-nope/preview").status_code == 404
    assert client.post(f"{API}/projects/{project}/runs/run-nope/end", json={}).status_code == 404


def test_upload_stores_the_original_and_answers_202(client, project, run, app, tmp_path):
    resp = upload(client, project, run, 1)
    assert resp.status_code == 202
    body = resp.json()
    stored = tmp_path / "projects" / "Test-place" / "runs" / run / "images" / body["photo_id"]
    assert body["photo_id"] == "000001.png"
    assert hashlib.sha256(stored.read_bytes()).hexdigest() == body["sha256"]
    assert (stored.parent.parent / "depth" / "000001.png").is_file()
    assert (stored.parent.parent / "confidence" / "000001.png").is_file()
    app.state.drain(project)
    assert client.get(f"{API}/projects").json()[0]["photo_count"] == 1


def test_upload_is_idempotent_and_checks_the_hash(client, project, run, app):
    first = upload(client, project, run, 1)
    retry = upload(client, project, run, 5, color=(1 * 7 % 255, 20, 30))
    # Same bytes: a phone's retry, not a new photograph.
    assert retry.json()["photo_id"] == first.json()["photo_id"]
    assert retry.json()["status"] == "duplicate"
    bad = record(2) | {"sha256": "0" * 64}
    assert upload(client, project, run, 2, meta=bad).status_code == 422
    app.state.drain(project)
    assert len(app.state.sessions[0].metas) == 1


def test_upload_refusals(client, project, run):
    def post(files=None, data=None, run_id=run):
        return client.post(
            f"{API}/projects/{project}/runs/{run_id}/photos", files=files, data=data
        ).status_code

    good = {"meta": json.dumps(record(1))}
    assert post({"image": ("a.gif", b"GIF89a....", "image/gif")}, good) == 422
    assert post({"image": ("a.png", png_bytes(), "image/png")}, {"meta": "not json"}) == 422
    no_k = record(1) | {"intrinsics": None}
    assert post({"image": ("a.png", png_bytes(), "image/png")}, {"meta": json.dumps(no_k)}) == 422
    bad_depth = {"image": ("a.png", png_bytes(), "image/png"), "depth": ("d", b"xx", "image/png")}
    assert post(bad_depth, good) == 422
    assert post({"image": ("a.png", png_bytes(), "image/png")}, good, run_id="run-nope") == 404


def test_poses_need_a_declared_convention(client, project):
    run_id = client.post(f"{API}/projects/{project}/runs", json={"kind": "capture_set"}).json()[
        "run_id"
    ]
    assert upload(client, project, run_id, 1).status_code == 422
    no_pose = {k: v for k, v in record(1).items() if k != "pose"}
    assert upload(client, project, run_id, 1, meta=no_pose).status_code == 202


def test_bad_convention_is_refused_at_run_start(client, project):
    header = {"pose_convention": {"direction": "sideways", "axes": "opencv", "up": "+z"}}
    resp = client.post(f"{API}/projects/{project}/runs", json={"manifest": header})
    assert resp.status_code == 422


def test_poses_are_converted_on_arrival(client, project, app):
    arkit = {
        "pose_convention": {"direction": "camera_to_world", "axes": "opengl", "up": "+y"},
        "frame": {"name": "arkit"},
    }
    run_id = client.post(f"{API}/projects/{project}/runs", json={"manifest": arkit}).json()[
        "run_id"
    ]
    # ARKit camera at (1, 2, 3) y-up, identity orientation: looks down -z of a y-up world.
    rec = record(1)
    rec["pose"]["position"] = {"x": 1.0, "y": 2.0, "z": 3.0}
    assert upload(client, project, run_id, 1, meta=rec).status_code == 202
    app.state.drain(project)
    session = app.state.sessions[0]
    meta = session.metas[0]
    assert meta.run_id == run_id and meta.photo_id == "000001.png"
    assert meta.depth_path.name == "000001.png" and meta.confidence_path.name == "000001.png"
    centre = meta.pose.centre
    # y-up (1, 2, 3) is z-up (1, -3, 2).
    assert [round(c, 6) for c in centre] == [1.0, -3.0, 2.0]
    assert session.started[0][0] == run_id
    assert session.started[0][1]["pose_convention"]["camera_axes"] == "opengl"


def test_end_run_writes_a_capture_set_the_reader_accepts(client, project, run, app, tmp_path):
    for i in (1, 2):
        assert upload(client, project, run, i).status_code == 202
    sent = {p["sha256"] for p in client.app.state.store.get(project).photos(run)}
    resp = client.post(
        f"{API}/projects/{project}/runs/{run}/end",
        json={"manifest": {"manifest": 1, "sha256": sorted(sent)}, "cameras": {}},
    )
    assert resp.json() == {"ok": True}
    app.state.drain(project)
    run_dir = tmp_path / "projects" / "Test-place" / "runs" / run
    cset = capture_set.load(run_dir)
    assert [f.file for f in cset.frames] == ["images/000001.png", "images/000002.png"]
    assert cset.convention.world_up == "+z" and cset.convention.camera_axes == "opencv"
    assert cset.cameras["cam0"].fx == 50.0
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["run_id"] == run and manifest["depth"] == HEADER["depth"]
    assert app.state.sessions[0].ended == [run]
    assert upload(client, project, run, 3).status_code == 409  # the run has ended


def test_end_run_refuses_a_manifest_that_lists_an_unsent_photograph(client, project, run):
    upload(client, project, run, 1)
    listed = ["f" * 64, hashlib.sha256(png_bytes((7, 20, 30))).hexdigest()]
    resp = client.post(
        f"{API}/projects/{project}/runs/{run}/end", json={"manifest": {"sha256": listed}}
    )
    assert resp.status_code == 409
    assert resp.json()["detail"]["missing"] == ["f" * 64]


def test_reads_before_and_after_a_preview(client, app):
    project = client.post(f"{API}/projects", json={"name": "Reads"}).json()["id"]
    assert client.get(f"{API}/projects/{project}/preview").json()["cameras"] == []
    assert client.get(f"{API}/projects/{project}/gaps").json() == {"gaps": [], "seq": 0}
    assert client.get(f"{API}/projects/{project}/datasheet").status_code == 404
    run = client.post(f"{API}/projects/{project}/runs", json={"manifest": HEADER}).json()["run_id"]
    for i in (1, 2, 3):
        upload(client, project, run, i)
    app.state.drain(project)
    snap = client.get(f"{API}/projects/{project}/preview").json()
    assert snap["scale_state"] == "metric-from-priors" and len(snap["cameras"]) == 3
    assert client.get(f"{API}/projects/{project}/gaps").json()["gaps"] == [{"kind": "few_photos"}]
    assert client.get(f"{API}/projects/{project}/datasheet").json()["kind"] == "preview"


def test_events_stream_in_order_over_a_real_socket(live, app):
    http = httpx.Client(base_url=f"{live.url}{API}", headers=AUTH)
    pid = http.post("/projects", json={"name": "Live"}).json()["id"]
    events, ready, done = collect_events(f"{live.url}{API}/projects/{pid}/events", 8)
    assert ready.wait(5)
    run_id = http.post(
        f"/projects/{pid}/runs", json={"kind": "capture_set", "manifest": HEADER}
    ).json()["run_id"]
    for i in (1, 2, 3):
        files = {"image": (f"{i}.png", png_bytes((i * 9, 1, 1)), "image/png")}
        resp = http.post(
            f"/projects/{pid}/runs/{run_id}/photos",
            files=files,
            data={"meta": json.dumps(record(i))},
        )
        assert resp.status_code == 202
    http.post(f"/projects/{pid}/runs/{run_id}/end", json={})
    assert done.wait(10), events
    names = [e[0] for e in events]
    assert names == [
        "photo_received",
        "photo_registered",
        "photo_received",
        "photo_registered",
        "photo_received",
        "photo_registered",
        "gaps_updated",
        "run_ended",
    ]
    assert events[1][1]["camera"]["direction"] == "camera_to_world"
    assert events[1][1]["new_points"]["rgb"] == [1, 2, 3]
    assert events[6][1] == {"count": 1, "gaps": [{"kind": "few_photos"}]}
    http.close()


def test_events_refuse_without_a_token(live):
    resp = httpx.get(f"{live.url}{API}/projects/prj-x/events")
    assert resp.status_code == 401


def test_a_failing_preview_holds_the_photo_and_keeps_going(tmp_path):
    from fastapi.testclient import TestClient
    from svc_helpers import FakePreview, make_app

    class Broken(FakePreview):
        def add_photo(self, image_path, meta, on_event=None):
            if len(self.metas) == 0:
                self.metas.append(meta)
                raise RuntimeError("boom")
            return super().add_photo(image_path, meta)

    seen = []

    def factory(workdir):
        seen.append(Broken(workdir))
        return seen[-1]

    app = make_app(tmp_path, preview_factory=factory)
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "B"}).json()["id"]
        run_id = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        assert upload(c, pid, run_id, 1).status_code == 202
        assert upload(c, pid, run_id, 2).status_code == 202
        app.state.drain(pid)
        assert c.get(f"{API}/projects").json()[0]["photo_count"] == 2
        assert len(seen[0].metas) == 2  # the worker survived the first failure
