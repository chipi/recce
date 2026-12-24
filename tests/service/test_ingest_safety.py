"""Uploads and imports keep every photograph, and large uploads stay off the system temp folder."""

import asyncio
import io
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.formparsers import MultiPartParser
from svc_helpers import AUTH, make_app, png_bytes
from test_import import folder_of, jpeg_bytes, settle

from recon.service import app as app_mod

API = "/api/v1"


def begin(client, project, **body):
    base = f"{API}/projects/{project}/uploads"
    return base + "/" + client.post(base, json=body).json()["run_id"]


def send(client, url, name, data, **fields):
    return client.post(f"{url}/files", files={"file": (name, data, "image/jpeg")}, data=fields)


def stored_names(app, project):
    return sorted(p["record"]["source_name"] for p in app.state.store.get(project).photos())


def test_two_uploaded_files_with_one_name_are_both_stored(client, project, app):
    url = begin(client, project, count=2)
    for colour in ((200, 0, 0), (0, 0, 200)):
        assert send(client, url, "DSC_0001.JPG", jpeg_bytes(colour)).status_code == 200
    done = client.post(f"{url}/finish")
    assert done.status_code == 200, done.text
    assert done.json()["photos"] == 2
    settle(client, project, done.json()["run_id"])
    assert stored_names(app, project) == ["DSC_0001.JPG", "DSC_0001.JPG"]


def test_finish_says_what_has_not_arrived(client, project, app):
    url = begin(client, project, count=3)
    send(client, url, "a.jpg", jpeg_bytes((1, 1, 1)), index="1")
    send(client, url, "c.jpg", jpeg_bytes((3, 3, 3)), index="3")
    refused = client.post(f"{url}/finish")
    assert refused.status_code == 409, refused.text
    detail = refused.json()["detail"]
    assert (detail["declared"], detail["received"], detail["missing"]) == (3, 2, 1)
    assert detail["missing_indices"] == [2]
    # The upload is still there: the missing one is sent and it finishes.
    send(client, url, "b.jpg", jpeg_bytes((2, 2, 2)), index="2")
    done = client.post(f"{url}/finish").json()
    assert done["photos"] == 3
    settle(client, project, done["run_id"])


def test_finish_partial_imports_what_arrived(client, project):
    url = begin(client, project, count=3)
    send(client, url, "a.jpg", jpeg_bytes((1, 1, 1)))
    done = client.post(f"{url}/finish?partial=true")
    assert done.status_code == 200, done.text
    assert (done.json()["photos"], done.json()["missing"]) == (1, 2)
    settle(client, project, done.json()["run_id"])


def test_a_retried_file_counts_once(client, project):
    url = begin(client, project, count=2)
    for _ in range(2):
        send(client, url, "a.jpg", jpeg_bytes((1, 1, 1)))
    assert client.post(f"{url}/finish").status_code == 409


def test_a_refused_file_is_reported_not_waited_for(client, project):
    url = begin(client, project, count=2)
    send(client, url, "a.jpg", jpeg_bytes((1, 1, 1)))
    assert send(client, url, "notes.txt", b"x").status_code == 422
    done = client.post(f"{url}/finish")
    assert done.status_code == 200, done.text
    assert done.json()["refused"] == ["notes.txt"]
    settle(client, project, done.json()["run_id"])


def test_a_folder_import_reads_the_subfolders(client, project, app, tmp_path):
    card = tmp_path / "DCIM"
    for sub, colour in (("100CANON", (1, 2, 3)), ("101CANON", (4, 5, 6))):
        (card / sub).mkdir(parents=True)
        (card / sub / "IMG_0001.JPG").write_bytes(jpeg_bytes(colour))
    for hidden in (".Trashes", "$RECYCLE.BIN", "System Volume Information"):
        (card / hidden).mkdir()
        (card / hidden / "old.jpg").write_bytes(jpeg_bytes((9, 9, 9)))
    (card / "100CANON" / "._IMG_0001.JPG").write_bytes(b"mac resource fork")
    answer = client.post(f"{API}/projects/{project}/import", json={"folder": str(card)})
    assert answer.status_code == 200, answer.text
    assert answer.json()["found"] == 2
    settle(client, project, answer.json()["run_id"])
    assert stored_names(app, project) == ["IMG_0001.JPG", "IMG_0001.JPG"]


def test_a_capped_import_says_how_many_were_left_out(client, project, tmp_path, monkeypatch):
    monkeypatch.setattr(app_mod, "MAX_IMPORT_PHOTOS", 2)
    folder = folder_of(tmp_path, {f"{i}.png": png_bytes((i, i, i)) for i in range(5)})
    answer = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)}).json()
    assert (answer["found"], answer["not_imported"]) == (2, 3)
    settle(client, project, answer["run_id"])
    detail = client.get(f"{API}/projects/{project}").json()
    assert detail["runs"][0]["import"]["not_imported"] == 3
    assert any("3 more were not imported" in h["what"] for h in detail["history"])


def test_staging_stays_when_a_photograph_could_not_be_stored(client, project, app, monkeypatch):
    store = app_mod.store_upload

    def full_disk(project_, rt, run_id, record, up, **kept):
        if record["source_name"] == "b.jpg":
            raise OSError(28, "No space left on device")
        return store(project_, rt, run_id, record, up, **kept)

    monkeypatch.setattr(app_mod, "store_upload", full_disk)
    url = begin(client, project)
    for name, data in (("a.jpg", jpeg_bytes((1, 1, 1))), ("b.jpg", jpeg_bytes((2, 2, 2)))):
        send(client, url, name, data)
    send(client, url, "c.jpg", b"not a photograph")
    done = client.post(f"{url}/finish").json()
    run = settle(client, project, done["run_id"])
    result = run["import"]
    assert (result["stored"], result["failed"], result["unreadable"]) == (1, 1, 1)
    assert result["failed_names"] == ["b.jpg"] and result["unreadable_names"] == ["c.jpg"]
    kept = Path(result["kept_in"])
    assert kept.is_dir() and len(list(kept.glob("*b.jpg"))) == 1


def test_an_uploaded_file_over_the_limit_is_refused(client, project, monkeypatch):
    monkeypatch.setattr(app_mod, "MAX_UPLOAD_BYTES", 100)
    url = begin(client, project)
    refused = send(client, url, "big.nef", b"x" * 101)
    assert refused.status_code == 413, refused.text
    assert "200 MB" in refused.json()["detail"] or "larger than" in refused.json()["detail"]


def test_uploaded_files_are_written_off_the_event_loop(client, project, monkeypatch):
    on_loop = []
    opened = Path.open

    def watched(self, mode="r", *a, **kw):
        if self.name.endswith(".part"):
            try:
                asyncio.get_running_loop()
                on_loop.append(self.name)
            except RuntimeError:
                pass
        return opened(self, mode, *a, **kw)

    monkeypatch.setattr(Path, "open", watched)
    url = begin(client, project)
    assert send(client, url, "a.jpg", jpeg_bytes((1, 1, 1))).status_code == 200
    assert on_loop == []


@pytest.fixture
def spooled(monkeypatch):
    """Every temporary file made, with a spool threshold any upload passes."""
    monkeypatch.setattr(tempfile, "tempdir", None)
    monkeypatch.setattr(MultiPartParser, "spool_max_size", 16)
    made: list[Path] = []
    inner = tempfile.TemporaryFile

    def recorded(*a, **kw):
        # Where the file goes, read as the call is made: Linux gives such a file no name, so
        # there is no path to record afterwards.
        made.append(Path(kw.get("dir") or tempfile.gettempdir()) / "spooled")
        return inner(*a, **kw)

    monkeypatch.setattr(tempfile, "TemporaryFile", recorded)
    return made


def test_uploads_spool_on_the_catalogs_disk_and_follow_a_switch(tmp_path, spooled):
    stale = tmp_path / "projects" / ".uploads" / "tmp" / "tmp-left-over"
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"x")
    app = make_app(tmp_path)
    with TestClient(app, headers=AUTH) as client:
        assert not stale.exists()
        pid = client.post(f"{API}/projects", json={"name": "P"}).json()["id"]
        url = begin(client, pid)
        spooled.clear()
        assert send(client, url, "a.jpg", jpeg_bytes((1, 1, 1))).status_code == 200
        assert spooled and {p.parent for p in spooled} == {
            tmp_path / "projects" / ".uploads" / "tmp"
        }
        client.post(f"{url}/finish")

        other = client.post(f"{API}/catalogs", json={"name": "Two", "path": str(tmp_path / "two")})
        cid = next(c["id"] for c in other.json()["catalogs"] if c["name"] == "Two")
        settle_import(client, pid)
        assert client.post(f"{API}/catalogs/{cid}/open").status_code == 200
        pid = client.post(f"{API}/projects", json={"name": "Q"}).json()["id"]
        url = begin(client, pid)
        spooled.clear()
        send(client, url, "a.jpg", io.BytesIO(jpeg_bytes((2, 2, 2))).getvalue())
        assert {p.parent for p in spooled} == {tmp_path / "two" / ".uploads" / "tmp"}
    assert tempfile.tempdir is None


def settle_import(client, pid):
    for run in client.get(f"{API}/projects/{pid}").json()["runs"]:
        settle(client, pid, run["run_id"])


def test_the_whole_machine_and_the_home_folder_are_too_much_to_search(tmp_path):
    from recon.service.importing import too_broad

    inside = Path.home() / "Pictures" / "dive"
    assert too_broad(Path(Path.home().anchor))
    assert too_broad(Path.home())
    assert too_broad(Path.home().parent)
    assert not too_broad(inside)
    assert not too_broad(tmp_path / "card" / "DCIM")
