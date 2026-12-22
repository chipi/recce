import json
import sqlite3

import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, TOKEN, make_app, png_bytes, record, upload

from recon import capture_set
from recon.project import ProjectStore, projects_root
from recon.service import create_app
from recon.service.preview_api import NullPreview, default_preview_factory, normalize_convention

API = "/api/v1"


def test_convention_accepts_the_plans_names_and_the_readers():
    plan = normalize_convention({"direction": "world_to_camera", "axes": "opencv", "up": "+z"})
    reader = normalize_convention(
        {"direction": "world_to_camera", "camera_axes": "opencv", "world_up": "+z"}
    )
    assert (
        plan
        == reader
        == {
            "direction": "world_to_camera",
            "camera_axes": "opencv",
            "world_up": "+z",
            "handedness": "right",
        }
    )
    for bad in (
        {"direction": "world_to_camera", "axes": "opencv"},
        {"direction": "world_to_camera", "axes": "opencv", "up": "+z", "extra": 1},
        {"direction": "world_to_camera", "axes": "opencv", "up": "+z", "handedness": "left"},
    ):
        with pytest.raises(capture_set.CaptureSetError):
            normalize_convention(bad)


def test_projects_dir_follows_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("RECCE_PROJECTS_DIR", str(tmp_path / "mine"))
    assert projects_root() == tmp_path / "mine"
    app = create_app(launch_token=TOKEN, preview_factory=lambda w: NullPreview(w))
    with TestClient(app, headers=AUTH) as c:
        c.post(f"{API}/projects", json={"name": "Here"})
    assert (tmp_path / "mine" / "Here" / "recce" / "project.json").is_file()


def test_same_name_twice_gets_two_folders(tmp_path):
    store = ProjectStore(tmp_path)
    a, b = store.create("Site"), store.create("Site")
    assert a.path != b.path and {p.id for p in store.list()} == {a.id, b.id}


def test_catalog_rows_follow_rc03(client, project, run, app, tmp_path):
    upload(client, project, run, 1)
    app.state.drain(project)
    db = sqlite3.connect(tmp_path / "projects" / "Test-place" / "recce" / "catalog.sqlite3")
    tables = {r[0] for r in db.execute("select name from sqlite_master where type = 'table'")}
    assert {"runs", "photos", "priors", "reconstructions", "history"} <= tables
    photo = db.execute("select id, sha256, format, lossy, width, height from photos").fetchone()
    assert (
        photo[0] == "000001.png" and photo[2] == "png" and photo[3] == 0 and photo[4:] == (64, 48)
    )
    prior = db.execute("select frame, source, tracking_state from priors").fetchone()
    assert prior == ("arkit", "belief", "normal")
    kinds = [r[0] for r in db.execute("select kind from reconstructions")]
    assert kinds == ["preview"]
    assert (
        db.execute(
            "select count(*) from history where what like '%converted on arrival%'"
        ).fetchone()[0]
        == 1
    )


def test_without_module_one_the_service_still_runs(tmp_path, monkeypatch):
    monkeypatch.setattr("recon.service.preview_api._module", lambda name: None)
    assert isinstance(default_preview_factory(tmp_path), NullPreview)
    app = make_app(tmp_path, preview_factory=default_preview_factory)
    with TestClient(app, headers=AUTH) as c:
        pid = c.post(f"{API}/projects", json={"name": "N"}).json()["id"]
        run_id = c.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
        assert (
            c.post(
                f"{API}/projects/{pid}/runs/{run_id}/photos",
                files={"image": ("a.png", png_bytes(), "image/png")},
                data={"meta": json.dumps(record(1))},
            ).status_code
            == 202
        )
        app.state.drain(pid)
        assert c.get(f"{API}/projects/{pid}/preview").json()["cameras"] == []
