"""The Studio home: what belongs to the install, the catalog list, and the first-start move."""

import json
import os
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, TOKEN, make_app

from recon.project import ProjectStore, projects_root
from recon.service import __main__ as studio_main
from recon.service import home as home_mod
from recon.service.auth import Auth
from recon.service.tls import load_or_create

API = "/api/v1"
HOSTS = ["127.0.0.1", "studio.test"]


def old_studio(projects):
    """A projects folder as a Studio from before the home left it."""
    ProjectStore(projects).create("Kept place")
    state = projects / ".studio"
    auth = Auth(state / "tokens.json")
    token = auth.pair(auth.start_pairing(), "phone")
    pin = load_or_create(state / "tls", HOSTS).pin
    files = {
        "server.json": b'{"server": "http://srv:8711", "token": "t"}',
        "notices.jsonl": b'{"id": "ntc-1", "title": "Done", "read": false}\n',
        "marker-sheets": b"3",
        "workflows/mine-abc.json": b'{"versions": []}',
        "develop-presets/warm-abc.json": b'{"id": "warm-abc"}',
    }
    for name, data in files.items():
        path = state / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    os.chmod(state / "server.json", 0o600)
    return token, pin


def snapshot(folder):
    return {
        p.relative_to(folder).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def test_the_default_home_follows_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("RECCE_STUDIO_HOME", str(tmp_path / "mine"))
    assert home_mod.studio_home() == tmp_path / "mine"
    monkeypatch.delenv("RECCE_STUDIO_HOME")
    monkeypatch.setenv("HOME", str(tmp_path / "user"))
    assert home_mod.studio_home() == tmp_path / "user" / ".local/share/recce/studio"


def test_the_first_start_copies_the_studios_files_and_leaves_the_old_ones(tmp_path):
    projects, home = tmp_path / "projects", tmp_path / "home"
    old_studio(projects)
    before = snapshot(projects / ".studio")
    opened = home_mod.Catalogs(home).start(projects)
    assert opened.name == "Default" and opened.path == projects
    assert opened.id.startswith("cat-") and len(opened.id) == 12
    assert snapshot(projects / ".studio") == before
    for name, (data, _) in before.items():
        assert (home / name).read_bytes() == data, name
    for name in ("tokens.json", "server.json", "tls/key.pem"):
        assert (home / name).stat().st_mode & 0o777 == 0o600, name
    listed = json.loads((home / "catalogs.json").read_text())
    assert listed["open"] == opened.id
    assert listed["catalogs"] == [{"id": opened.id, "name": "Default", "path": str(projects)}]


def test_a_paired_phone_stays_paired_across_the_move(tmp_path):
    token, pin = old_studio(tmp_path / "projects")
    app = make_app(tmp_path)
    client = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    assert client.get(f"{API}/projects").status_code == 200
    assert load_or_create(tmp_path / "home" / "tls", HOSTS).pin == pin


def test_a_second_start_changes_nothing(tmp_path):
    projects, home = tmp_path / "projects", tmp_path / "home"
    old_studio(projects)
    home_mod.Catalogs(home).start(projects)
    before = snapshot(home)
    home_mod.Catalogs(home).start(projects)
    home_mod.Catalogs(home).start(None)
    assert snapshot(home) == before


def test_an_interrupted_move_is_finished_at_the_next_start(tmp_path, monkeypatch):
    token, pin = old_studio(tmp_path / "projects")
    write, calls = home_mod._write, []

    def cut_off(path, data, mode):
        calls.append(path)
        if len(calls) == 3:
            raise OSError("disk full")
        write(path, data, mode)

    monkeypatch.setattr(home_mod, "_write", cut_off)
    with pytest.raises(OSError, match="disk full"):
        home_mod.Catalogs(tmp_path / "home").start(tmp_path / "projects")
    assert not (tmp_path / "home" / "catalogs.json").exists()
    monkeypatch.setattr(home_mod, "_write", write)
    make_app(tmp_path)
    assert Auth(tmp_path / "home" / "tokens.json").valid(token)
    assert load_or_create(tmp_path / "home" / "tls", HOSTS).pin == pin
    assert not list((tmp_path / "home").rglob("*.tmp"))


def test_a_copy_that_does_not_match_stops_the_move(tmp_path, monkeypatch):
    old_studio(tmp_path / "projects")
    write = home_mod._write
    monkeypatch.setattr(home_mod, "_write", lambda p, data, mode: write(p, data[:-1], mode))
    with pytest.raises(home_mod.CatalogError, match="does not match"):
        home_mod.Catalogs(tmp_path / "home").start(tmp_path / "projects")
    assert not (tmp_path / "home" / "catalogs.json").exists()
    assert not [p for p in (tmp_path / "home").rglob("*") if p.is_file()]


def test_a_newer_file_in_the_home_is_not_overwritten_by_the_old_one(tmp_path):
    projects, home = tmp_path / "projects", tmp_path / "home"
    old_studio(projects)
    home_mod.Catalogs(home).start(projects)
    (home / "marker-sheets").write_bytes(b"9")
    later = (projects / ".studio" / "marker-sheets").stat().st_mtime + 10
    os.utime(home / "marker-sheets", (later, later))
    (home / "catalogs.json").unlink()
    home_mod.Catalogs(home).start(projects)
    assert (home / "marker-sheets").read_bytes() == b"9"


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"{",
        b"not json",
        b"\xff\xfe",
        b"[]",
        b'{"catalogs": [], "open": "x"}',
        b'{"catalogs": {"a": 1}, "open": "x"}',
        b'{"catalogs": [{"id": 1, "name": "a", "path": "/x"}], "open": "x"}',
    ],
)
def test_a_damaged_list_is_kept_aside_and_the_studio_starts(tmp_path, content, caplog):
    home, projects = tmp_path / "home", tmp_path / "projects"
    home.mkdir()
    for folder in (projects / "Room", tmp_path / "wedding" / "Church"):
        (folder / "recce").mkdir(parents=True)
        (folder / "recce" / "project.json").write_text("{}")
    (tmp_path / "other").mkdir()  # holds no project: not a catalog
    (home / "catalogs.json").write_bytes(content)
    catalogs = home_mod.Catalogs(home)
    assert catalogs.start(projects).path == projects
    [kept] = home.glob("catalogs.json.damaged-*")
    assert kept.read_bytes() == content
    assert [c.path for c in catalogs.all()] == [projects]
    said = catalogs.damaged()
    assert said["kept"] == str(kept) and said["found"] == [str(tmp_path / "wedding")]
    assert "not added" in said["message"]
    catalogs.create("Wedding", str(tmp_path / "wedding"))
    assert catalogs.damaged()["found"] == []
    assert str(kept) in catalogs.warnings[-1] and str(kept) in caplog.text

    again = home_mod.Catalogs(home)
    again.start(projects)
    assert list(home.glob("catalogs.json.damaged-*")) == [kept]
    assert again.damaged()["kept"] == str(kept)
    (home / "catalogs.json").write_bytes(b"{ again")
    again.start(projects)
    assert len(list(home.glob("catalogs.json.damaged-*"))) == 2
    assert kept.read_bytes() == content, "a kept copy is never written over"


def test_the_catalogs_route_says_that_the_list_was_damaged(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / "catalogs.json").write_text("{")
    with TestClient(make_app(tmp_path), headers=AUTH) as client:
        said = client.get("/api/v1/catalogs").json()
        [kept] = home.glob("catalogs.json.damaged-*")
        assert said["damaged"]["kept"] == str(kept) and str(kept) in said["damaged"]["message"]
        assert [c["path"] for c in said["catalogs"]] == [str(tmp_path / "projects")]
        kept.rename(tmp_path / "seen")
        assert "damaged" not in client.get("/api/v1/catalogs").json()


def test_a_named_folder_is_added_when_new_and_does_not_change_the_open_one(tmp_path):
    home = tmp_path / "home"
    first = home_mod.Catalogs(home).start(tmp_path / "projects")
    (tmp_path / "other" / "projects").mkdir(parents=True)
    catalogs = home_mod.Catalogs(home)
    assert catalogs.start(tmp_path / "other" / "projects").id == first.id
    other = catalogs.all()[1]
    assert other.name == "projects" and other.path == tmp_path / "other" / "projects"
    catalogs.set_open(other.id)
    again = home_mod.Catalogs(home)
    assert again.start(tmp_path / "projects").id == other.id, "the one chosen stays open"
    assert [c.id for c in again.all()] == [first.id, other.id]


@pytest.mark.parametrize("listed", [True, False])
def test_a_named_folder_that_is_missing_is_not_made(tmp_path, listed):
    home, disk = tmp_path / "home", tmp_path / "disk" / "cat"
    home_mod.Catalogs(home).start(tmp_path / "projects")
    if listed:
        home_mod.Catalogs(home).create("Disk", str(disk))
        shutil.rmtree(tmp_path / "disk")
    catalogs = home_mod.Catalogs(home)
    catalogs.start(disk)
    assert not (tmp_path / "disk").exists()
    assert len(catalogs.all()) == (2 if listed else 1)
    assert any("not there" in w for w in catalogs.warnings) is not listed


def test_a_missing_open_catalog_is_not_made_again(tmp_path):
    home = tmp_path / "home"
    first = home_mod.Catalogs(home).start(tmp_path / "projects")
    catalogs = home_mod.Catalogs(home)
    gone = catalogs.create("Trips", str(tmp_path / "disk" / "trips"))
    catalogs.start(None)
    catalogs.set_open(gone.id)
    gone.path.rmdir()
    again = home_mod.Catalogs(home)
    assert again.start(None).id == first.id
    assert not gone.path.exists()
    assert json.loads((home / "catalogs.json").read_text())["open"] == gone.id


def test_with_no_catalog_there_none_is_made(tmp_path):
    home = tmp_path / "home"
    first = home_mod.Catalogs(home).start(tmp_path / "disk" / "cat")
    shutil.rmtree(tmp_path / "disk")
    assert home_mod.Catalogs(home).start(None).id == first.id
    assert not (tmp_path / "disk").exists()
    assert not (tmp_path / "env-projects").exists()


@pytest.mark.parametrize("home_at", ["cat/.studio", "cat/deep/home", "cat"])
def test_a_folder_that_holds_the_home_is_no_catalog(tmp_path, home_at):
    home = tmp_path / home_at
    with pytest.raises(home_mod.CatalogError, match="Studio's home"):
        home_mod.Catalogs(home).start(tmp_path / "cat")
    other = home_mod.Catalogs(tmp_path / "elsewhere" / "cat" / "home")
    other.start(tmp_path / "projects")
    with pytest.raises(home_mod.CatalogError, match="Studio's home"):
        other.create("Holds it", str(tmp_path / "elsewhere" / "cat"))
    with pytest.raises(home_mod.CatalogError, match="Studio's home"):
        other.start(tmp_path / "elsewhere" / "cat")


def test_state_in_a_named_folder_that_was_not_moved_is_said(tmp_path):
    home = tmp_path / "home"
    old_studio(tmp_path / "first")
    old_studio(tmp_path / "second")
    claimed = home_mod.Catalogs(home)
    claimed.start(tmp_path / "first")
    assert claimed.warnings == []
    catalogs = home_mod.Catalogs(home)
    catalogs.start(tmp_path / "first")
    assert catalogs.warnings == [], "moved from there"
    catalogs.start(tmp_path / "second")
    (line,) = catalogs.warnings
    assert str(tmp_path / "second") in line and "not used" in line and "\n" not in line


def test_the_home_is_locked_by_one_holder(tmp_path):
    home = tmp_path / "home"
    held = home_mod.lock_home(home, 8710)
    with pytest.raises(home_mod.CatalogError, match=rf"process {os.getpid()}, port 8710.*--home"):
        home_mod.lock_home(home, 8720)
    held.close()
    home_mod.lock_home(home, 8720).close()


def test_a_second_studio_on_a_home_does_not_start(tmp_path, monkeypatch, capsys):
    served = []
    monkeypatch.setattr(studio_main.uvicorn, "run", lambda app, **kw: served.append(app))
    args = ["--home", str(tmp_path / "home"), "--projects-dir", str(tmp_path / "projects")]
    held = home_mod.lock_home(tmp_path / "home", 8710)
    assert studio_main.main(args) == 2
    assert served == [] and "another Studio" in capsys.readouterr().err
    assert not (tmp_path / "home" / "catalogs.json").exists(), "nothing was read or made"
    held.close()
    assert studio_main.main(args) == 0 and len(served) == 1
    home_mod.lock_home(tmp_path / "home", 8710).close()  # released at exit
    assert "Catalog: Default" in capsys.readouterr().err


def test_the_studios_state_is_written_to_the_home(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as c:
        c.post(f"{API}/server", json={"server": "http://127.0.0.1:9", "token": TOKEN})
        c.post(f"{API}/workflows", json={"name": "Mine"})
        c.post(f"{API}/develop/presets", json={"name": "Warm", "kind": "look", "recipe": {}})
        c.get(f"{API}/markers/sheet.pdf")
        code = c.post(f"{API}/pairing/start").json()["code"]
        c.post(f"{API}/pair", json={"code": code})
    app.state.notices.add("job_done", "success", "Done")
    home = tmp_path / "home"
    for name in ("server.json", "tokens.json", "marker-sheets", "notices.jsonl"):
        assert (home / name).is_file(), name
    assert list((home / "workflows").glob("*.json"))
    assert list((home / "develop-presets").glob("*.json"))
    assert not (tmp_path / "projects" / ".studio").exists()


def test_a_test_cannot_reach_this_machines_projects_folder(tmp_path):
    assert Path.home().is_relative_to(tmp_path)
    assert projects_root().is_relative_to(tmp_path)


def test_a_found_folder_is_added_under_the_usual_checks_and_never_made(tmp_path):
    home, found = tmp_path / "home", tmp_path / "wedding"
    home.mkdir()
    (found / "Church" / "recce").mkdir(parents=True)
    (found / "Church" / "recce" / "project.json").write_text("{}")
    (home / "catalogs.json").write_text("{")
    body = {"name": "wedding", "path": str(found), "existing": True}
    with TestClient(make_app(tmp_path), headers=AUTH) as client:
        assert client.get("/api/v1/catalogs").json()["damaged"]["found"] == [str(found)]
        shutil.rmtree(found)  # gone since the list was read
        answer = client.post("/api/v1/catalogs", json=body)
        assert answer.status_code == 409 and "no projects" in answer.json()["detail"]
        assert not found.exists(), "nothing is made where it was"
        (found / "Church" / "recce").mkdir(parents=True)
        (found / "Church" / "recce" / "project.json").write_text("{}")
        said = client.post("/api/v1/catalogs", json=body).json()
        assert [c["name"] for c in said["catalogs"]] == ["Default", "wedding"]
        assert said["damaged"]["found"] == []
        again = client.post("/api/v1/catalogs", json=body)
        assert again.status_code == 409 and "already there" in again.json()["detail"]
