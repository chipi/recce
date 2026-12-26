"""What the first closing review of the Studio service found, one test or group each."""

import errno
import json
import os
import shutil
import sys
import types
from collections import namedtuple
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, HEADER, make_app, upload
from test_intake import API, begin, phone, send, shot

from recon import limits
from recon.project import store as store_mod
from recon.service import auth as auth_mod
from recon.service import home as home_mod


@pytest.fixture
def studio(tmp_path):
    clients = []

    def start(**kw):
        app = make_app(tmp_path, **kw)
        client = TestClient(app, headers=AUTH, raise_server_exceptions=False)
        client.__enter__()
        clients.append((app, client))
        return app, client

    yield start
    for _app, client in reversed(clients):
        client.__exit__(None, None, None)


def run_of(client, name) -> tuple[str, str]:
    pid = client.post(f"{API}/projects", json={"name": name}).json()["id"]
    body = {"kind": "capture_set", "device": "t", "manifest": HEADER}
    return pid, client.post(f"{API}/projects/{pid}/runs", json=body).json()["run_id"]


# M1, m6, m8: one project that cannot be opened costs only itself


def two_projects(tmp_path, studio):
    app, client = studio()
    good, _ = run_of(client, "Good")
    bad, run = run_of(client, "Zed")
    assert upload(client, bad, run, 1).status_code == 202
    app.state.drain(bad)
    folder = tmp_path / "projects" / "Zed"
    app.state.die()
    for suffix in ("-wal", "-shm"):
        (folder / "recce" / f"catalog.sqlite3{suffix}").unlink(missing_ok=True)
    return good, bad, run, folder


def newer(folder: Path) -> None:
    path = folder / "recce" / "project.json"
    meta = json.loads(path.read_text())
    path.write_text(json.dumps(meta | {"project": store_mod.PROJECT_SCHEMA + 1}))


DAMAGE = {
    "garbage": (lambda f: (f / "recce" / "catalog.sqlite3").write_bytes(b"\x07" * 4096), "damaged"),
    "empty": (lambda f: (f / "recce" / "catalog.sqlite3").write_bytes(b""), "damaged"),
    "torn": (
        lambda f: os.truncate(f / "recce" / "catalog.sqlite3", 6000),
        "damaged",
    ),
    "missing": (lambda f: (f / "recce" / "catalog.sqlite3").unlink(), "missing"),
    "record": (lambda f: (f / "recce" / "project.json").write_text("{"), "project.json"),
    "newer": (newer, "newer Recce"),
}


@pytest.mark.parametrize("damage", DAMAGE)
def test_a_project_that_cannot_be_opened_is_listed_so_and_costs_only_itself(
    tmp_path, studio, damage
):
    good, _bad, run, folder = two_projects(tmp_path, studio)
    DAMAGE[damage][0](folder)
    before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    _app, client = studio()
    listed = client.get(f"{API}/projects")
    assert listed.status_code == 200, listed.text
    [row] = [r for r in listed.json() if r.get("damaged")]
    assert DAMAGE[damage][1] in row["damaged"]["reason"]
    assert row["damaged"]["path"] == str(folder) and row["name"] in ("Zed", folder.name)
    assert client.get(f"{API}/projects/{good}").status_code == 200
    assert client.post(f"{API}/projects", json={"name": "New"}).status_code == 200
    assert client.post(f"{API}/projects/{good}/uploads", json={}).status_code == 200
    assert client.get(f"{API}/catalogs").status_code == 200
    got = client.get(f"{API}/projects/{row['id']}")
    assert got.status_code == 409 and DAMAGE[damage][1] in got.json()["detail"], got.text
    sent = upload(client, row["id"], run, 2)
    assert sent.status_code == 503, "a phone keeps what a 503 refuses"
    assert {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()} == before
    token = phone(client)
    assert not [r for r in client.get(f"{API}/projects", headers=token).json() if "damaged" in r]


def test_a_catalog_damaged_while_the_studio_runs_is_not_a_500(tmp_path, studio):
    app, client = studio()
    good, _ = run_of(client, "Good")
    bad, run = run_of(client, "Zed")
    app.state.drain(bad)
    database = tmp_path / "projects" / "Zed" / "recce" / "catalog.sqlite3"
    for suffix in ("-wal", "-shm"):
        Path(f"{database}{suffix}").unlink(missing_ok=True)
    database.write_bytes(database.read_bytes()[:100] + b"\x07" * 8000)
    assert client.get(f"{API}/projects").status_code == 200
    assert client.get(f"{API}/projects/{good}").status_code == 200
    assert client.get(f"{API}/projects/{bad}").status_code in (409, 503)
    assert upload(client, bad, run, 1).status_code == 503


def test_the_staging_of_a_damaged_projects_import_is_not_offered_for_clearing(
    tmp_path, studio, monkeypatch
):
    from recon.service import app as app_mod

    def full(*args, **kw):
        raise OSError(28, "No space left on device")

    app, client = studio()
    project = client.post(f"{API}/projects", json={"name": "Zed"}).json()["id"]
    monkeypatch.setattr(app_mod, "store_upload", full)
    url = begin(client, project)
    send(client, url, "a.jpg", shot(1))
    client.post(f"{url}/finish")
    app.state.die()
    database = tmp_path / "projects" / "Zed" / "recce" / "catalog.sqlite3"
    for suffix in ("-wal", "-shm"):
        Path(f"{database}{suffix}").unlink(missing_ok=True)
    database.write_bytes(b"")
    app, client = studio()
    items = client.get(f"{API}/storage").json()["catalog"]["staging"]["items"]
    assert [i["kind"] for i in items] == ["pending"]
    client.post(f"{API}/storage/staging/clear", json={"ids": [items[0]["id"]]})
    assert list((tmp_path / "projects" / ".uploads").rglob("*a.jpg"))


def test_an_atomic_write_is_on_the_drive_before_it_takes_the_name(tmp_path, monkeypatch):
    done = []
    real_sync, real_replace = os.fsync, os.replace
    monkeypatch.setattr(os, "fsync", lambda fd: done.append("sync") or real_sync(fd))
    monkeypatch.setattr(
        os, "replace", lambda *a, **k: done.append("replace") or real_replace(*a, **k)
    )
    monkeypatch.setattr(
        Path, "replace", lambda self, to: done.append("replace") or real_replace(self, to)
    )
    store_mod.atomic_write(tmp_path / "x.json", b"{}")
    assert done == ["sync", "replace", "sync"], done


# m1: the Studio's own files


@pytest.mark.parametrize("content", [b"", b"{", b"[1]", b'{"a": 1}'])
def test_an_unreadable_list_of_phones_is_kept_aside_and_said(tmp_path, studio, content):
    app, client = studio()
    phone(client)
    app.state.die()
    tokens = tmp_path / "home" / "tokens.json"
    tokens.write_bytes(content)
    app, client = studio()
    assert client.get(f"{API}/pairings").json() == {"pairings": []}
    [aside] = tokens.parent.glob("tokens.json.damaged-*")
    assert aside.read_bytes() == content
    notices = client.get(f"{API}/notifications").json()["notices"]
    assert any("pair them again" in n["title"] + n["detail"] for n in notices)


@pytest.mark.parametrize("content", [b"", b"{", b"\xff\xfe"])
@pytest.mark.parametrize(
    "name",
    ["servers.json", "first_run.json", "notices.jsonl", "workflows/w-abc123.json",
     "develop-presets/p1.json", "moves/abc123.json", "catalogs.json"],
)  # fmt: skip
def test_every_file_of_the_home_has_a_defined_behaviour_when_it_cannot_be_read(
    tmp_path, studio, name, content
):
    app, client = studio()
    project = client.post(f"{API}/projects", json={"name": "P"}).json()["id"]
    app.state.die()
    path = tmp_path / "home" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    if name == "catalogs.json":  # without it the Studio does not know what is its own
        with pytest.raises(home_mod.CatalogError, match=r"catalogs\.json"):
            studio()
        assert path.read_bytes() == content
        return
    app, client = studio()
    for address in ("/projects", f"/projects/{project}", "/workflows", "/develop/presets",
                    "/notifications", "/storage", "/setup", "/servers"):  # fmt: skip
        got = client.get(f"{API}{address}")
        assert got.status_code == 200, (address, got.text)
    kept = [p for p in path.parent.glob(f"{path.name}*") if p.read_bytes() == content]
    if name != "notices.jsonl":  # a line that is not a notice is passed over
        assert kept, "lost without a word"
        said = client.get(f"{API}/notifications").json()["notices"]
        assert any(path.name in n["title"] + n["detail"] for n in said) == bool(name)


# m2: a full disk during a capture


@pytest.mark.parametrize("how", ["reserve", "enospc"])
def test_a_capture_that_does_not_fit_is_507_and_says_what_holds_the_room(
    tmp_path, studio, monkeypatch, how
):
    _app, client = studio()
    project, run = run_of(client, "Full")
    token = phone(client)
    held = begin(client, project)
    base = f"{API}/projects/{project}/uploads"
    held = f"{base}/{client.post(base, json={}, headers=token).json()['run_id']}"
    client.post(f"{held}/files", files={"file": ("a.jpg", shot(1))}, headers=token)
    if how == "reserve":
        usage = namedtuple("Usage", "total used free")
        free = limits.FREE_RESERVE_BYTES - 1
        monkeypatch.setattr(shutil, "disk_usage", lambda path: usage(free * 2, free, free))
    else:

        def full(path, data):
            raise OSError(errno.ENOSPC, "No space left on device")

        monkeypatch.setattr(store_mod, "write_original", full)
    client.headers.update(token)
    got = upload(client, project, run, 1)
    client.headers.update(AUTH)
    assert got.status_code == 507, got.text
    assert "full" in got.json()["detail"]
    assert got.json()["unfinished_bytes"] == len(shot(1))
    assert len(got.json()["unfinished_uploads"]) == 1


# m3: whose run it is


def test_a_phone_ends_only_its_own_run_or_one_nobody_is_recorded_for(tmp_path, studio):
    _app, client = studio()
    project, studios = run_of(client, "P")
    mine, other = phone(client), phone(client)
    body = {"kind": "capture_set", "device": "t", "manifest": HEADER}
    run = client.post(f"{API}/projects/{project}/runs", json=body, headers=mine).json()["run_id"]
    client.headers.update(mine)
    assert upload(client, project, run, 1).status_code == 202  # an empty run is only removed
    client.headers.update(AUTH)
    url = f"{API}/projects/{project}/runs/{run}/end"
    refused = client.post(url, headers=other)
    assert refused.status_code == 409 and "did not start" in refused.json()["detail"]
    assert client.post(url, headers=mine).status_code == 200
    assert client.post(url, headers=other).status_code == 409
    studios_run = f"{API}/projects/{project}/runs/{studios}/end"
    assert client.post(studios_run, headers=other).status_code == 200


# m5: pairing under someone else's wrong guesses


def test_wrong_codes_from_one_address_neither_clear_a_code_nor_lock_another(tmp_path):
    now = [1000.0]
    held = auth_mod.Auth(tmp_path / "tokens.json", "launch", clock=lambda: now[0])
    code = held.start_pairing()
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(auth_mod.MAX_FAILURES):
        assert held.pair(wrong, "x", "10.0.0.9") is None
    with pytest.raises(auth_mod.PairingLockedError):
        held.pair(wrong, "x", "10.0.0.9")
    assert held.current_code() == code
    assert held.pair(code, "phone", "10.0.0.2"), "another address is not locked out"


def test_wrong_codes_age_and_all_addresses_together_have_a_ceiling(tmp_path):
    now = [1000.0]
    held = auth_mod.Auth(tmp_path / "tokens.json", "launch", clock=lambda: now[0])
    code = held.start_pairing()
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(auth_mod.MAX_FAILURES - 1):
        held.pair(wrong, "x", "10.0.0.9")
    now[0] += auth_mod.FAILURE_WINDOW_S + 1
    assert held.pair(wrong, "x", "10.0.0.9") is None, "old failures are forgotten"
    for n in range(auth_mod.MAX_FAILURES_ALL):
        try:
            held.pair(wrong, "x", f"10.1.{n // 250}.{n % 250}")
        except auth_mod.PairingLockedError:
            break
    with pytest.raises(auth_mod.PairingLockedError):
        held.pair(wrong, "x", "10.2.0.1")


# m7: a phone learns no path of this machine


def test_no_route_a_phone_may_call_tells_it_a_path_of_this_machine(tmp_path, studio):
    app, client = studio(import_from=[tmp_path])
    project, run = run_of(client, "P")
    assert upload(client, project, run, 1).status_code == 202
    client.post(f"{API}/projects/{project}/runs/{run}/end")
    card = tmp_path / "card folder"
    card.mkdir()
    (card / "IMG_1.jpg").write_bytes(shot(3))
    imported = client.post(f"{API}/projects/{project}/import", json={"folder": str(card)})
    assert imported.status_code == 200
    said = f"cannot read {card}/IMG_1.jpg now"
    app.state.notices.add("job_failed", "error", "x", said, "/settings")
    token = phone(client)
    for address in (
        "/projects", f"/projects/{project}", "/catalogs", "/storage", "/notifications",
        f"/projects/{project}/jobs", f"/projects/{project}/runs/{run}/inventory",
        f"/projects/{project}/photos",
    ):  # fmt: skip
        got = client.get(f"{API}{address}", headers=token)
        assert got.status_code == 200, (address, got.text)
        assert str(tmp_path) not in got.text, (address, got.text[:400])
    mine = client.get(f"{API}/catalogs").json()["catalogs"][0]
    theirs = client.get(f"{API}/catalogs", headers=token).json()["catalogs"][0]
    assert (theirs["id"], theirs["name"]) == (mine["id"], mine["name"])
    assert str(tmp_path) in client.get(f"{API}/storage").text, "the Studio itself is told"
    said = client.get(f"{API}/notifications", headers=token).json()["notices"]
    assert any(n["link"] == "/settings" and "IMG_1.jpg now" in n["detail"] for n in said)


# m4: an app too old for this Studio


def test_health_and_pairing_say_the_api_and_an_app_below_the_minimum_is_told(
    tmp_path, studio, monkeypatch
):
    from recon.service import gate

    _app, client = studio()
    assert client.get(f"{API}/health").json() == {
        "ok": True,
        "version": client.get(f"{API}/health").json()["version"],
        "api": 1,
        "min_app_api": 1,
    }
    code = client.post(f"{API}/pairing/start").json()["code"]
    paired = client.post(f"{API}/pair", json={"code": code}).json()
    assert (paired["api"], paired["min_app_api"]) == (1, 1)
    token = {"Authorization": f"Bearer {paired['token']}"}
    one = token | {"X-Recce-App-Api": "1"}
    assert client.get(f"{API}/projects", headers=one).status_code == 200
    monkeypatch.setattr(gate, "MIN_APP_API", 2)
    old = client.get(f"{API}/projects", headers=token | {"X-Recce-App-Api": "1"})
    assert old.status_code == 426 and "update" in old.json()["detail"].lower()
    assert client.get(f"{API}/projects", headers=token).status_code == 200, "no header, no gate"
    assert client.get(f"{API}/health", headers=token | {"X-Recce-App-Api": "1"}).status_code == 200


# m8: newer files of the home and the catalog


def test_a_newer_list_of_catalogs_and_a_newer_catalog_are_refused_and_untouched(tmp_path):
    from recon.project import layout

    home = tmp_path / "home"
    home_mod.Catalogs(home).start(tmp_path / "projects")
    path = home / "catalogs.json"
    held = json.loads(path.read_text())
    path.write_text(json.dumps(held | {"version": 99}))
    before = path.read_bytes()
    with pytest.raises(home_mod.CatalogError, match="newer Recce"):
        home_mod.Catalogs(home).start(tmp_path / "projects")
    assert path.read_bytes() == before
    record = tmp_path / "projects" / "catalog.json"
    record.write_text(json.dumps({"version": 99, "uid": "abc", "locations": {}}))
    with pytest.raises(layout.LocationError, match="newer Recce"):
        layout.read_config(tmp_path / "projects")


# Probes


def test_two_studios_on_one_catalog_do_not_write_one_run(tmp_path, studio):
    _first, one = studio()
    project, run = run_of(one, "P")
    assert upload(one, project, run, 1).status_code == 202
    other = make_app(tmp_path, home=tmp_path / "second-home")
    with TestClient(other, headers=AUTH, raise_server_exceptions=False) as two:
        got = upload(two, project, run, 2, color=(9, 9, 9))
        assert got.status_code == 503 and "another Studio" in got.json()["detail"], got.text
        body = {"kind": "capture_set", "device": "t", "manifest": HEADER}
        assert two.post(f"{API}/projects/{project}/runs", json=body).status_code == 503
    other.state.die()


def test_the_home_is_locked_where_there_is_no_fcntl(tmp_path, monkeypatch):
    held: set[tuple] = set()

    def locking(fd, mode, count):
        at = os.lseek(fd, 0, os.SEEK_CUR)
        key = (os.fstat(fd).st_ino, at)
        if key in held:
            raise OSError(errno.EACCES, "locked")
        held.add(key)

    fake = types.SimpleNamespace(locking=locking, LK_NBLCK=2)
    monkeypatch.setitem(sys.modules, "fcntl", None)
    monkeypatch.setitem(sys.modules, "msvcrt", fake)
    first = home_mod.lock_home(tmp_path / "home", 1)
    with pytest.raises(home_mod.CatalogError, match="another Studio"):
        home_mod.lock_home(tmp_path / "home", 2)
    first.close()


# 64 x 48, made with macOS `sips`: the HEIF library here reads and cannot write.
HEIC = bytes.fromhex(
    "000000246674797068656963000000006d6966314d6950726d6961664d69484268656963000001866d657461"
    "000000000000002168646c72000000000000000070696374000000000000000000000000000000002464696e"
    "660000001c6472656600000000000000010000000c75726c20000000010000000e7069746d00000000000100"
    "00002369696e6600000000000100000015696e666502000000000100006876633100000000e6697072700000"
    "00c56970636f00000013636f6c726e636c78000200020006800000000c636c6c6900cb004000000014697370"
    "650000000000000040000000300000000969726f740000000010706978690000000003080808000000716876"
    "6343010370000000b000000000001ef000fcfdf8f800000b03a00001001740010c01ffff037000000300b000"
    "0003000003001e7024a100010023420101037000000300b0000003000003001ea0142041c18c4e21ee45954d"
    "c080818020a2000100094401c06172c84453640000001969706d610000000000000001000106810203058684"
    "0000001e696c6f630000000044000001000100000001000001ba0000002d000000016d646174000000000000"
    "003d000000292801afa2ee468b2ffff54b7f5f69fffd2c1f6133b44fcdbefff31d6f7e13fa7ff43e6e07099a"
    "9b547e"
)


def test_no_heic_is_parsed_in_the_studios_own_process(tmp_path, studio, monkeypatch):
    from PIL import Image

    from recon import decode

    inside = []
    real_call, real_open = decode.call, Image.open

    def call(fn, *args, **kw):
        inside.append(1)
        try:
            return real_call(fn, *args, **kw)
        finally:
            inside.pop()

    def opened(source, *args, **kw):
        image = real_open(source, *args, **kw)
        assert inside or image.format not in ("HEIF", "TIFF"), f"{image.format} parsed here"
        return image

    app, client = studio()
    project, run = run_of(client, "H")
    monkeypatch.setattr(decode, "call", call)
    monkeypatch.setattr(Image, "open", opened)
    data = HEIC
    meta = {
        "index": 1,
        "intrinsics": {"fx": 50.0, "fy": 50.0, "cx": 32.0, "cy": 24.0, "width": 64, "height": 48},
    }
    got = client.post(
        f"{API}/projects/{project}/runs/{run}/photos",
        files={"image": ("1.heic", data, "image/heic")},
        data={"meta": json.dumps(meta)},
    )
    assert got.status_code == 202, got.text
    client.post(f"{API}/projects/{project}/runs/{run}/end")
    app.state.drain(project)
    base = f"{API}/projects/{project}"
    name = client.get(f"{base}/photos").json()["photos"][0]["photo_id"]
    info = f"/develop/{run}/photos/{name}/info"
    for address in (f"/thumbs/{run}/{name}", f"/photos/{run}/{name}", info):
        assert client.get(base + address).status_code in (200, 404), address
    body = {"photo_id": name, "long_side": 256}
    assert client.post(f"{base}/develop/{run}/preview", json=body).status_code == 200


def test_the_preview_reads_a_heic_in_the_decode_worker(tmp_path, monkeypatch):
    from PIL import Image

    from recon import decode
    from recon.preview.session import PreviewSession

    source = tmp_path / "1.heic"
    source.write_bytes(HEIC)
    inside = []
    real_call, real_open = decode.call, Image.open

    def call(fn, *args, **kw):
        inside.append(1)
        try:
            return real_call(fn, *args, **kw)
        finally:
            inside.pop()

    def opened(where, *args, **kw):
        image = real_open(where, *args, **kw)
        assert inside or image.format not in ("HEIF", "TIFF"), f"{image.format} parsed here"
        return image

    limits.register_heif()
    monkeypatch.setattr(decode, "call", call)
    monkeypatch.setattr(Image, "open", opened)
    session = PreviewSession.__new__(PreviewSession)
    session._images_dir, session.working_long_side = tmp_path, 1600
    meta = types.SimpleNamespace(uid="r/1", width=64, height=48)
    session._prepare_image(source, meta, "1.jpg")
    assert real_open(tmp_path / "1.jpg").size == (64, 48)


def test_a_second_app_is_refused_while_a_run_is_open_and_not_after(tmp_path, studio):
    _first, one = studio()
    project, run = run_of(one, "P")
    assert upload(one, project, run, 1).status_code == 202
    body = {"kind": "capture_set", "device": "t", "manifest": HEADER}
    same_home = make_app(tmp_path)
    with TestClient(same_home, headers=AUTH, raise_server_exceptions=False) as two:
        assert upload(two, project, run, 2, color=(9, 9, 9)).status_code == 503
        assert two.post(f"{API}/projects/{project}/runs", json=body).status_code == 503
        assert one.post(f"{API}/projects/{project}/runs/{run}/end").status_code == 200
        assert two.post(f"{API}/projects/{project}/runs", json=body).status_code == 200
        assert one.post(f"{API}/projects/{project}/runs", json=body).status_code == 503
    same_home.state.die()
