"""Exports (recon.service.downloads, ProjectStore.export): each request its own file, a catalog
that agrees with the files beside it, and an import that refuses a damaged archive."""

import io
import json
import os
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, LiveServer, make_app, upload

from recon.project import layout
from recon.service import downloads

API = "/api/v1"


@pytest.fixture
def studio(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as client:
        yield client, app


def captured(client, app, photographs=1) -> tuple[str, str]:
    pid = client.post(f"{API}/projects", json={"name": "Boat"}).json()["id"]
    run = client.post(f"{API}/projects/{pid}/runs", json={"manifest": HEADER}).json()["run_id"]
    for i in range(1, photographs + 1):
        assert upload(client, pid, run, i).status_code == 202
    app.state.drain(pid)
    return pid, run


def names(data: bytes) -> list[str]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.testzip() is None
        return z.namelist()


def images(data: bytes) -> list[str]:
    return [n for n in names(data) if "/images/" in n]


def imported(client, data: bytes):
    return client.post(
        f"{API}/projects/import-archive", files={"file": ("p.zip", data, "application/zip")}
    )


def without(data: bytes, ending: str, replace: bytes | None = None) -> bytes:
    """The archive with one member gone, or holding other bytes."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as z, zipfile.ZipFile(out, "w") as made:
        for info in z.infolist():
            if info.filename.endswith(ending):
                if replace is not None:
                    made.writestr(info.filename, replace)
                continue
            made.writestr(info, z.read(info))
    return out.getvalue()


def test_a_second_export_does_not_cut_the_first_one_short(studio):
    client, app = studio
    pid, run = captured(client, app)
    project = app.state.store.get(pid)
    (project.originals_dir(run) / "images" / "big.bin").write_bytes(os.urandom(40 << 20))
    with LiveServer(app) as srv:
        url = f"{srv.url}{API}/projects/{pid}/export"
        with httpx.stream("GET", url, headers=AUTH, timeout=60) as first:
            chunks = first.iter_bytes(1 << 16)
            got = next(chunks)
            # The second is another size: written over the first, it would end it early.
            second = httpx.get(f"{url}?results=false", headers=AUTH, timeout=60)
            (project.originals_dir(run) / "images" / "big.bin").write_bytes(b"small now")
            third = httpx.get(url, headers=AUTH, timeout=60)
            got += b"".join(chunks)
    assert len(got) > 40 << 20 and names(got)
    assert names(second.content) and len(third.content) < 40 << 20
    assert not list(layout.of_catalog(app.state.store.root).where(".exports").glob("*.zip"))


def test_what_a_killed_studio_left_of_its_exports_is_removed(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as client:
        pid, _ = captured(client, app)
        folder = layout.of_catalog(app.state.store.root).where(".exports")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "exp-left.zip").write_bytes(b"half")
    (folder / "kept.zip").write_bytes(b"a person's")
    with TestClient(make_app(tmp_path), headers=AUTH) as client:
        assert client.get(f"{API}/projects/{pid}/export").status_code == 200
    assert [p.name for p in folder.iterdir()] == ["kept.zip"]


def test_a_photograph_arriving_during_an_export_does_not_make_it_incomplete(studio, monkeypatch):
    client, app = studio
    pid, run = captured(client, app)
    walk, fired = layout.Layout.walk, []

    def arriving(self, *args, **kwargs):
        found = list(walk(self, *args, **kwargs))
        if not fired and "optional" in kwargs:
            fired.append(1)
            assert upload(client, pid, run, 2).status_code == 202
        return iter(found)

    monkeypatch.setattr(layout.Layout, "walk", arriving)
    exported = client.get(f"{API}/projects/{pid}/export")
    monkeypatch.undo()
    assert exported.status_code == 200
    answer = imported(client, exported.content)
    assert answer.status_code == 200, answer.text
    assert answer.json()["photo_count"] == len(images(exported.content))


def test_a_file_gone_while_the_export_writes_fails_it_out_loud(studio, monkeypatch):
    client, app = studio
    pid, run = captured(client, app, 2)
    photo = next((app.state.store.get(pid).originals_dir(run) / "images").iterdir())
    write = zipfile.ZipFile.write

    def gone(self, path, *args, **kwargs):
        photo.unlink(missing_ok=True)
        return write(self, path, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "write", gone)
    answer = client.get(f"{API}/projects/{pid}/export")
    assert answer.status_code == 409 and photo.name in answer.json()["detail"]
    assert not list(layout.of_catalog(app.state.store.root).where(".exports").glob("*.zip"))


@pytest.mark.parametrize("replace", [None, b"not the photograph"])
def test_a_damaged_archive_does_not_import_as_if_whole(studio, replace):
    client, app = studio
    pid, _ = captured(client, app, 2)
    data = client.get(f"{API}/projects/{pid}/export").content
    before = len(client.get(f"{API}/projects").json())
    answer = imported(client, without(data, images(data)[0], replace))
    assert answer.status_code == 422 and "damaged" in answer.json()["detail"], answer.text
    assert len(client.get(f"{API}/projects").json()) == before
    assert imported(client, data).status_code == 200


def test_an_export_not_yet_written_is_not_swept_by_a_later_one(tmp_path):
    exports = downloads.Exports()
    first = exports.new(tmp_path)
    exports.new(tmp_path)  # before the first has a byte
    first.write_bytes(b"being made")
    exports.new(tmp_path)
    assert first.read_bytes() == b"being made"


def lost_one(client, app) -> tuple[str, str, str]:
    """A project of two photographs, one of whose files is gone from the disk."""
    pid, run = captured(client, app, 2)
    photo = sorted((app.state.store.get(pid).originals_dir(run) / "images").iterdir())[0]
    photo.unlink()
    return pid, run, photo.name


def test_what_is_left_of_a_project_can_be_backed_up_and_the_loss_is_said(studio):
    client, app = studio
    pid, run, lost = lost_one(client, app)
    made = client.get(f"{API}/projects/{pid}/export?prepare=true")
    assert made.status_code == 200, made.text
    assert made.json()["missing"] == 1
    assert made.json()["files"] == [f"runs/{run}/images/{lost}"]
    got = TestClient(app, headers=AUTH).get(f"{API}{made.json()['download']}")
    assert got.status_code == 200 and got.headers["x-recce-missing"] == "1"
    assert len(images(got.content)) == 1
    with zipfile.ZipFile(io.BytesIO(got.content)) as z:
        record = json.loads(z.read(next(n for n in z.namelist() if n.endswith("missing.json"))))
    [entry] = record["files"]
    assert entry["file"] == f"runs/{run}/images/{lost}" and entry["role"] == "image"
    assert entry["sha256"] and entry["bytes"] > 0

    answer = imported(client, got.content)
    assert answer.status_code == 200, answer.text
    copy = answer.json()["id"]
    assert answer.json()["photo_count"] == 2
    rows = client.get(f"{API}/projects/{copy}/photos?offset=0&limit=10").json()["photos"]
    said = {r["photo_id"]: r["attention"] for r in rows}
    assert said[lost] == "the image is missing" and sum(a is not None for a in said.values()) == 1
    # And what was imported can be backed up again, still saying so.
    assert client.get(f"{API}/projects/{copy}/export").headers["x-recce-missing"] == "1"


def test_a_whole_project_says_nothing_is_missing(studio):
    client, app = studio
    pid, _ = captured(client, app)
    made = client.get(f"{API}/projects/{pid}/export?prepare=true").json()
    assert (made["missing"], made["files"]) == (0, [])
    data = TestClient(app, headers=AUTH).get(f"{API}{made['download']}").content
    assert not [n for n in names(data) if n.endswith("missing.json")]
