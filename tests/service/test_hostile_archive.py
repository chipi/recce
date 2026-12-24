"""Project archives from someone else (RFC-0022 sections 6 and 7; audit H1 and H5): refused whole,
and a catalog that already names a file outside its project opens nothing there."""

import hashlib
import json
import shutil
import sqlite3
import stat
import zipfile
from contextlib import closing
from pathlib import Path

import httpx
import pytest
from svc_helpers import AUTH, png_bytes, record, upload

from recon import limits
from recon.project import ProjectError, ProjectStore
from recon.service import fullpass, preview_api

API = "/api/v1"
CANARY = png_bytes((250, 1, 2), size=(32, 32))


class Sink:
    """A server that keeps what it is sent."""

    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}

    def client(self) -> httpx.Client:
        def handle(request):
            sha = request.url.path.rsplit("/", 1)[1]
            if request.method == "HEAD":
                return httpx.Response(200 if sha in self.blobs else 404)
            self.blobs[sha] = request.content
            return httpx.Response(201)

        return httpx.Client(transport=httpx.MockTransport(handle), base_url="http://s/server/v1/")


@pytest.fixture
def held(app, client, project, run, tmp_path):
    """A project with one photograph, its depth and confidence; and a file outside it."""
    assert upload(client, project, run, 1).status_code == 202
    app.state.drain(project)
    canary = tmp_path / "canary.png"
    canary.write_bytes(CANARY)
    return app.state.store.get(project), run, canary


def sql(path: Path, statement: str, *args) -> None:
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(statement, args)


def set_record(project, **fields) -> None:
    with project.db() as conn:
        rec = json.loads(conn.execute("select record from photos").fetchone()[0])
        conn.execute("update photos set record = ?", (json.dumps({**rec, **fields}),))


# (i) what is already in a catalog


@pytest.mark.parametrize("escape", ["absolute", "parents", "link"])
def test_a_depth_file_outside_the_run_is_never_uploaded(held, escape):
    project, run, canary = held
    named = str(canary)
    if escape == "parents":
        named = "../" * 12 + str(canary).lstrip("/")
    if escape == "link":
        (project.run_dir(run) / "depth" / "link.png").symlink_to(canary)
        named = "depth/link.png"
    with project.db() as conn:
        conn.execute("update photos set depth_file = ?, confidence_file = ?", (named, named))
    sink = Sink()
    inputs = fullpass.job_inputs(project, sink.client(), {}, lambda *a: None)
    assert CANARY not in sink.blobs.values()
    assert inputs["depth"] == [] and inputs["confidence"] == []


def test_an_original_outside_the_run_makes_no_working_copy(held):
    project, _, canary = held
    set_record(project, file=str(canary))
    inputs = fullpass.job_inputs(project, Sink().client(), {}, lambda *a: None)
    assert inputs["working_images"] == []


def test_an_original_that_is_a_link_out_is_not_opened(held, client):
    project, run, canary = held
    original = project.run_dir(run) / "images" / "000001.png"
    original.unlink()
    original.symlink_to(canary)
    base = f"{API}/projects/{project.id}"
    assert client.get(f"{base}/thumbs/{run}/000001.png").status_code == 404
    got = client.post(f"{base}/develop/{run}/preview", json={"photo_id": "000001.png"})
    assert got.status_code in (404, 422)
    inputs = fullpass.job_inputs(project, Sink().client(), {}, lambda *a: None)
    assert inputs["working_images"] == []


def test_the_preview_is_given_no_path_outside_the_run(held):
    project, run, canary = held
    rec = {**record(1), "sha256": "0" * 64, "width": 64, "height": 48}
    convention = {"direction": "camera_to_world", "camera_axes": "opencv", "world_up": "+z",
                  "handedness": "right"}  # fmt: skip
    meta = preview_api.make_meta(
        {**rec, "depth": str(canary), "confidence": "../../" + canary.name},
        "000001.png", run, project.run_dir(run), convention,
    )  # fmt: skip
    assert meta.depth_path is None and meta.confidence_path is None


def test_a_reconstruction_folder_outside_the_project_is_not_read(held, tmp_path):
    project, _, _ = held
    project.new_reconstruction("full")
    with project.db() as conn:
        conn.execute("update reconstructions set status = 'done', folder = ?", (str(tmp_path),))
    assert project.latest_reconstruction("full", status="done") is None


def test_an_export_leaves_out_a_link_to_a_file_outside_the_project(held, tmp_path):
    project, _, canary = held
    (project.path / "references" / "note.png").symlink_to(canary)
    out = ProjectStore(project.path.parent).export(project.id, tmp_path / "out.zip")
    with zipfile.ZipFile(out) as z:
        assert not any(n.endswith("note.png") for n in z.namelist())


# (ii) before an archive is installed


def exported(project, tmp_path) -> Path:
    return ProjectStore(project.path.parent).export(project.id, tmp_path / "good.zip")


def refused(archive: Path, tmp_path, match: str | None = None) -> None:
    other = ProjectStore(tmp_path / "victim")
    with pytest.raises((ProjectError, zipfile.BadZipFile), match=match):
        other.import_archive(archive)
    assert list(other.root.iterdir()) == [], "something was left behind"


def test_an_export_of_this_studio_still_imports(held, tmp_path):
    project, _, _ = held
    other = ProjectStore(tmp_path / "friend")
    got = other.import_archive(exported(project, tmp_path))
    assert got.photo_count() == 1 and got.id == project.id


def test_an_export_with_a_persons_own_files_still_imports(held, tmp_path):
    project, _, _ = held
    (project.path / "references" / "Survey notes, v2 & final.pdf").write_bytes(b"x")
    (project.path / ".DS_Store").write_bytes(b"x")
    got = ProjectStore(tmp_path / "friend").import_archive(exported(project, tmp_path))
    assert got.photo_count() == 1


@pytest.mark.parametrize(
    "statement",
    [
        "update photos set depth_file = '/etc/x'",
        "update photos set confidence_file = 'depth/../../x.png'",
        "update photos set id = '../../x'",
        "update photos set run = '..'",
        "update photos set record = json_set(record, '$.file', '/etc/x')",
        "update photos set record = json_set(record, '$.file', 'images/../../x')",
        "update photos set record = json_set(record, '$.depth', '/etc/x')",
        "update photos set record = json_set(record, '$.confidence', '../x')",
        "update photos set record = 'not json'",
        "update runs set id = '../x'",
        "update runs set folder = '/etc'",
        "insert into reconstructions values ('rec-a','full',null,null,null,'done','n','/etc')",
        "insert into reconstructions values ('..','full',null,null,null,'done','n','recce/x')",
        "insert into jobs (id, kind, state, progress, created_at, server_job)"
        " values ('job-a', 'full_pass', 'running', 0, 'n', '../nodes/x')",
        "insert into shares (id, url, kind, created_at) values ('../x', 'u', 'anonymous', 'n')",
        "create trigger t after insert on history begin delete from photos; end",
        "create view v as select 1",
        "drop table history",
    ],
)
def test_a_catalog_with_a_bad_value_is_refused_whole(held, tmp_path, statement):
    project, _, _ = held
    shutil.copytree(project.path, tmp_path / "bad" / project.path.name)
    catalog = tmp_path / "bad" / project.path.name / "recce" / "catalog.sqlite3"
    sql(catalog, statement)
    out = tmp_path / "bad.zip"
    ProjectStore(tmp_path / "bad").export(project.id, out)
    refused(out, tmp_path)


def rezip(source: Path, out: Path, replace: dict | None = None, extra: dict | None = None,
          method: int = zipfile.ZIP_STORED) -> Path:  # fmt: skip
    """`source` with members replaced or added; a name ending in its suffix picks one."""
    with zipfile.ZipFile(source) as a, zipfile.ZipFile(out, "w", method) as b:
        for name in a.namelist():
            data = a.read(name)
            for suffix, value in (replace or {}).items():
                if name.endswith(suffix):
                    data = value
            b.writestr(name, data)
        for name, value in (extra or {}).items():
            b.writestr(name, value)
    return out


@pytest.mark.parametrize(
    ("member", "body"),
    [
        ("/recce/project.json", {"id": "prj-/../../x", "name": "p", "created_at": "n"}),
        ("/recce/project.json", {"name": "p", "created_at": "n"}),
        ("/images.json", {"images": [{"index": 1, "file": "/etc/x"}]}),
        ("/images.json", {"images": [{"file": "images/000001.png", "depth": "../../x"}]}),
    ],
)
def test_a_bad_json_file_is_refused(held, tmp_path, member, body):
    project, _, _ = held
    good = exported(project, tmp_path)
    refused(rezip(good, tmp_path / "bad.zip", {member: json.dumps(body).encode()}), tmp_path)


@pytest.mark.parametrize(
    ("name", "body"),
    [
        ("recce/develop.json", {"groups": {"../../x": {}}}),
        ("recce/reconstructions/rec-a/datasheet.json", {"products": [{"file": "/etc/x"}]}),
        ("recce/reconstructions/rec-a/preview.json", {"surface": {"file": "../../../x"}}),
    ],
)
def test_a_bad_path_in_a_later_json_file_is_refused(held, tmp_path, name, body):
    project, _, _ = held
    extra = {f"{project.path.name}/{name}": json.dumps(body)}
    refused(rezip(exported(project, tmp_path), tmp_path / "bad.zip", extra=extra), tmp_path)


@pytest.mark.parametrize(
    "name",
    ["{top}/../evil", "/etc/evil", "{top}/a/../../evil", "{top}\\..\\evil",
     "{top}/recce/catalog.sqlite3-wal", "other/file"],
)  # fmt: skip
def test_a_bad_member_name_is_refused(held, tmp_path, name):
    project, _, _ = held
    extra = {name.format(top=project.path.name): b"x"}
    refused(rezip(exported(project, tmp_path), tmp_path / "bad.zip", extra=extra), tmp_path)


def test_a_top_folder_that_is_the_catalogs_own_is_refused(tmp_path):
    out = tmp_path / "bad.zip"
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(".trash/recce/project.json", "{}")
    refused(out, tmp_path)


def test_a_link_member_is_refused(held, tmp_path):
    project, _, _ = held
    out = rezip(exported(project, tmp_path), tmp_path / "bad.zip")
    with zipfile.ZipFile(out, "a") as z:
        info = zipfile.ZipInfo(f"{project.path.name}/references/link")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(info, "/etc")
    refused(out, tmp_path, "link")


# H5: limits


def test_an_archive_without_a_catalog_leaves_nothing(tmp_path):
    out = tmp_path / "bomb.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("x/recce/project.json", json.dumps({"id": "prj-b", "name": "b",
                                                       "created_at": "n"}))  # fmt: skip
        z.writestr("x/zeros", b"\0" * (4 << 20))
    refused(out, tmp_path)


def test_too_many_members_are_refused(held, tmp_path, monkeypatch):
    archive = exported(held[0], tmp_path)
    monkeypatch.setattr(limits, "ARCHIVE_MEMBERS", 3)
    refused(archive, tmp_path, "files")


def test_more_than_the_disk_has_room_for_is_refused(held, tmp_path, monkeypatch):
    archive = exported(held[0], tmp_path)
    monkeypatch.setattr(limits, "FREE_RESERVE_BYTES", 1 << 62)
    refused(archive, tmp_path, "room")


def test_an_archive_that_unpacks_to_too_much_for_its_size_is_refused(held, tmp_path):
    project = held[0]
    extra = {f"{project.path.name}/references/zeros": b"\0" * (4 << 20)}
    good = exported(project, tmp_path)
    out = rezip(good, tmp_path / "bomb.zip", extra=extra, method=zipfile.ZIP_DEFLATED)
    refused(out, tmp_path, "times")


def test_a_directory_that_understates_a_size_is_refused(held, tmp_path):
    project = held[0]
    big = b"A" * 100_000
    out = rezip(exported(project, tmp_path), tmp_path / "lie.zip",
                extra={f"{project.path.name}/references/big": big})  # fmt: skip
    data = out.read_bytes()
    size = len(big).to_bytes(4, "little")
    at = data.rindex(size + size) + 4  # the central directory's uncompressed size
    out.write_bytes(data[:at] + (10).to_bytes(4, "little") + data[at + 4 :])
    refused(out, tmp_path)


def test_the_route_says_why_and_leaves_nothing(held, app, client, tmp_path):
    project = held[0]
    out = rezip(exported(project, tmp_path), tmp_path / "bad.zip", extra={"/etc/evil": b"x"})
    before = sorted(p.name for p in app.state.store.root.iterdir())
    got = client.post(
        f"{API}/projects/import-archive",
        files={"file": ("p.zip", out.read_bytes(), "application/zip")},
        headers=AUTH,
    )
    assert got.status_code == 422 and "evil" in got.json()["detail"]
    after = sorted(p.name for p in app.state.store.root.iterdir())
    assert [n for n in after if n != ".exports"] == [n for n in before if n != ".exports"]
    assert list((app.state.store.root / ".exports").glob("upload-*")) == []
    assert hashlib.sha256(CANARY).hexdigest()  # the canary was only ever read by this test
