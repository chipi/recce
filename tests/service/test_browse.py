"""Where the Studio may look on its own computer, and what an import takes from there."""

import io
import json
import os
import threading
import time

import pytest
from fastapi.testclient import TestClient
from PIL import ExifTags, Image
from svc_helpers import AUTH, make_app, png_bytes

from recon.project import store as st
from recon.service import app as app_mod
from recon.service import browse
from recon.service.browse import NotAPlaceError

API = "/api/v1"


def jpeg(color=(200, 10, 10), model: str | None = None) -> bytes:
    exif = Image.Exif()
    if model:
        exif[ExifTags.Base.Make] = "Canon"
        exif[ExifTags.Base.Model] = model
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), color).save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def put(folder, files: dict[str, bytes]):
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)
    return folder


@pytest.fixture
def media(tmp_path):
    root = tmp_path / "media"
    put(
        root / "EOS" / "DCIM" / "100CANON",
        {
            "IMG_0001.JPG": jpeg(model="Canon EOS R6"),
            "IMG_0001.CR3": b"raw",
            "IMG_0002.JPG": jpeg((1, 2, 3)),
            "._IMG_0002.JPG": b"x",
            "notes.txt": b"x",
        },
    )
    put(root / "STICK", {"a.png": png_bytes()})
    (root / "Macintosh HD").symlink_to("/")
    (root / ".hidden").mkdir()
    put(root / "Recovery", {"a.png": png_bytes()})  # macOS mounts it for itself
    return root


@pytest.fixture
def user(tmp_path):
    home = tmp_path / "user"
    put(home / "shots", {"b.jpg": jpeg((4, 5, 6))})
    put(home / "Library" / "Mail", {"secret.jpg": jpeg()})
    put(home / ".ssh", {"id.jpg": jpeg()})
    put(home / "Recce" / "imports", {"c.jpg": jpeg((7, 8, 9))})
    return home


@pytest.fixture
def app(tmp_path, media, user):
    app = make_app(tmp_path, source_roots=[media], import_from=[])
    app.state.places.mac = False
    return app


@pytest.fixture
def client(app):
    with TestClient(app, headers=AUTH, client=("127.0.0.1", 50000)) as c:
        yield c


@pytest.fixture
def project(client):
    return client.post(f"{API}/projects", json={"name": "Place"}).json()["id"]


def places_of(client):
    return client.get(f"{API}/import/places").json()["places"]


def card_of(client):
    return next(p for p in places_of(client) if p["kind"] == "card")


def settle(client, pid, answer, timeout=10):
    wanted = {r["run_id"] for r in answer["runs"]}
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        runs = client.get(f"{API}/projects/{pid}").json()["runs"]
        if all(r["ended_at"] for r in runs if r["run_id"] in wanted):
            return
        time.sleep(0.02)
    raise AssertionError("the import did not end")


def add(client, pid, **body):
    got = client.post(f"{API}/projects/{pid}/import", json=body)
    assert got.status_code == 200, got.text
    settle(client, pid, got.json())
    return got.json()


def count(client, pid):
    return client.get(f"{API}/projects/{pid}").json()["photo_count"]


def test_cards_come_first_with_their_camera_and_counts_and_links_are_no_mounts(client):
    answer = client.get(f"{API}/import/places").json()
    assert answer["local"] is True
    places = answer["places"]
    assert [(p["kind"], p["label"]) for p in places] == [
        ("card", "EOS"),
        ("volume", "STICK"),
        ("home", "Home"),
        ("folder", "Recce imports"),
    ]
    card = places[0]
    assert card["rel"] == "DCIM" and card["camera"] == "Canon EOS R6"
    assert (card["photographs"], card["raw"]) == (3, 1)


def test_a_browser_on_another_computer_is_not_local(app):
    with TestClient(app, headers=AUTH, client=("192.168.1.9", 1)) as far:
        assert far.get(f"{API}/import/places").json()["local"] is False


def test_browsing_counts_each_folder_and_names_samples(client):
    card = card_of(client)
    got = client.get(f"{API}/import/browse", params={"root": card["root"], "rel": "DCIM"}).json()
    assert got["state"] == "ok" and got["parent"] == ""
    assert got["folders"] == [
        {
            "name": "100CANON",
            "rel": "DCIM/100CANON",
            "photographs": 3,
            "raw": 1,
            "videos": 0,
            "complete": True,
        }
    ]
    assert got["under"] == {"photographs": 3, "raw": 1, "videos": 0, "complete": True}
    inside = client.get(
        f"{API}/import/browse", params={"root": card["root"], "rel": "DCIM/100CANON"}
    ).json()
    assert (
        inside["here"] == {"photographs": 3, "raw": 1, "videos": 0} and inside["parent"] == "DCIM"
    )
    assert inside["samples"] == ["IMG_0001.CR3", "IMG_0001.JPG", "IMG_0002.JPG"]
    top = client.get(f"{API}/import/browse", params={"root": card["root"]}).json()
    assert top["parent"] is None and top["rel"] == ""


def test_the_home_shows_no_hidden_library_or_catalog_folder(client, user):
    (user / "linked").symlink_to(user / "Library")
    got = client.get(f"{API}/import/browse", params={"root": "home"}).json()
    assert [f["name"] for f in got["folders"]] == ["Recce", "shots"]
    # ~/Recce/imports is its own place; the catalog that holds it is not browsed into.
    imports = client.get(f"{API}/import/browse", params={"root": "imports"}).json()
    assert imports["samples"] == ["c.jpg"]


def test_the_studios_own_folders_are_not_looked_into(tmp_path):
    put(tmp_path / "projects" / "p", {"own.jpg": jpeg()})
    put(tmp_path / "shots", {"a.jpg": jpeg()})
    app = make_app(tmp_path)
    places = app.state.places
    root = places.roots()[-1]
    assert root.path == tmp_path.resolve()
    for rel in ("home", "projects", "projects/p"):
        (tmp_path / rel).mkdir(exist_ok=True)
        with pytest.raises(NotAPlaceError):
            places.resolve(root.id, rel)
    names = [f["name"] for f in places.browse(root.id)["folders"]]
    assert "shots" in names and "home" not in names and "projects" not in names


def test_a_catalog_in_the_home_is_left_out_of_it(tmp_path, user):
    app = make_app(tmp_path, import_from=[])
    catalog = user / "Recce"
    put(catalog / "p", {"own.jpg": jpeg()})
    app.state.places._excluded = lambda: [catalog]
    with pytest.raises(NotAPlaceError):
        app.state.places.resolve("home", "Recce/p")
    names = [f["name"] for f in app.state.places.browse("home")["folders"]]
    assert names == ["shots"]
    assert app.state.places.browse("imports")["here"]["photographs"] == 1


@pytest.mark.parametrize(
    "rel",
    [
        "..",
        "../user",
        "shots/../..",
        "/etc",
        "shots\x00",
        ".ssh",
        "Library",
        "Library/Mail",
        "out",
        "out/inner",
        "loop",
        "a" * 5000,
    ],
)
def test_no_path_leaves_its_root(app, client, user, tmp_path, rel):
    put(tmp_path / "outside" / "inner", {"x.jpg": jpeg()})
    (user / "out").symlink_to(tmp_path / "outside")
    (user / "loop").symlink_to(user / "loop")
    with pytest.raises(NotAPlaceError):
        app.state.places.resolve("home", rel)
    got = client.get(f"{API}/import/browse", params={"root": "home", "rel": rel})
    assert got.status_code == 404
    got = client.get(f"{API}/import/thumbnail", params={"root": "home", "rel": f"{rel}/x.jpg"})
    assert got.status_code == 404


def test_a_thumbnail_is_a_small_jpeg_and_writes_nothing(client, user, tmp_path):
    before = sorted(str(p) for p in tmp_path.rglob("*"))
    got = client.get(f"{API}/import/thumbnail", params={"root": "home", "rel": "shots/b.jpg"})
    assert got.status_code == 200 and got.headers["content-type"] == "image/jpeg"
    assert max(Image.open(io.BytesIO(got.content)).size) <= browse.THUMB_PX
    assert sorted(str(p) for p in tmp_path.rglob("*")) == before
    (user / "shots" / "notes.txt").write_bytes(b"x")
    (user / "shots" / "broken.jpg").write_bytes(b"x")
    (user / "shots" / "link.jpg").symlink_to(user / "Library" / "Mail" / "secret.jpg")
    for name in ("notes.txt", "broken.jpg", "link.jpg", "missing.jpg"):
        got = client.get(f"{API}/import/thumbnail", params={"root": "home", "rel": f"shots/{name}"})
        assert got.status_code == 404, name


def test_the_places_and_pictures_are_the_studios_own_to_see(app):
    urls = ["import/places", "import/browse?root=home", "import/thumbnail?root=home&rel=a.jpg"]
    with TestClient(app, headers=AUTH) as owner:
        code = owner.post(f"{API}/pairing/start").json()["code"]
        token = (
            TestClient(app)
            .post(f"{API}/pair", json={"code": code, "client_name": "iPhone"})
            .json()["token"]
        )
    phone = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    for url in urls:
        assert phone.get(f"{API}/{url}").status_code == 403, url
        assert TestClient(app).get(f"{API}/{url}").status_code == 401, url


def test_a_listing_that_waits_is_answered_and_asked_only_once(app, client, monkeypatch):
    places = app.state.places
    release, calls = threading.Event(), []
    real = places._listing

    def slow(root, path):
        calls.append(path)
        release.wait(10)
        return real(root, path)

    monkeypatch.setattr(places, "_listing", slow)
    places.list_wait_s = 0.05
    for _ in range(2):
        got = client.get(f"{API}/import/browse", params={"root": "home"}).json()
        assert got["state"] == "waiting_permission" and got["folders"] == []
    release.set()
    places.list_wait_s = 5
    got = client.get(f"{API}/import/browse", params={"root": "home"}).json()
    assert got["state"] == "ok" and len(calls) == 1


def test_a_folder_that_refuses_is_unreadable(app, client, monkeypatch):
    def refuse(root, path):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(app.state.places, "_listing", refuse)
    got = client.get(f"{API}/import/browse", params={"root": "home"}).json()
    assert got["state"] == "unreadable"


def test_counting_stops_at_its_caps_and_says_so(client, monkeypatch, user):
    put(user / "shots" / "more", {f"{i}.jpg": jpeg() for i in range(5)})
    monkeypatch.setattr(browse, "COUNT_ENTRIES", 2)
    got = client.get(f"{API}/import/browse", params={"root": "home"}).json()
    assert got["under"]["complete"] is False
    monkeypatch.setattr(browse, "COUNT_ENTRIES", 1000)
    monkeypatch.setattr(browse, "MAX_FOLDERS", 1)
    got = client.get(f"{API}/import/browse", params={"root": "home"}).json()
    assert got["truncated"] is True and len(got["folders"]) == 1


def test_on_a_mac_nothing_guarded_is_opened_unasked(app, client, user, monkeypatch):
    for name in ("Pictures", "Desktop", "Downloads"):
        put(user / name, {"x.jpg": jpeg()})
    app.state.places.mac = True
    opened = []
    real = os.scandir

    def watch(path="."):
        opened.append(str(path))
        return real(path)

    monkeypatch.setattr(os, "scandir", watch)
    places = places_of(client)
    assert [p["rel"] for p in places if p["rel"] in ("Pictures", "Desktop", "Downloads")] == [
        "Pictures",
        "Desktop",
        "Downloads",
    ]
    listing = client.get(f"{API}/import/browse", params={"root": "home"}).json()
    rows = {f["name"]: f for f in listing["folders"]}
    assert rows["Pictures"]["complete"] is False and rows["Pictures"]["photographs"] == 0
    guarded = {str((user / n).resolve()) for n in ("Pictures", "Desktop", "Downloads")}
    assert not guarded & set(opened)
    inside = client.get(f"{API}/import/browse", params={"root": "home", "rel": "Pictures"}).json()
    assert inside["here"]["photographs"] == 1


def test_an_import_takes_a_place_or_a_folder_inside_one(client, project, user, tmp_path):
    card = card_of(client)
    assert add(client, project, root=card["root"], rel="DCIM")["found"] == 3
    assert add(client, project, folder=str(user / "shots"))["found"] == 1
    outside = put(tmp_path / "outside", {"x.jpg": jpeg()})
    (user / "out").symlink_to(outside)
    url = f"{API}/projects/{project}/import"
    for body in (
        {"folder": str(outside)},
        {"folder": str(user / "out")},
        {"folder": str(user / "Library" / "Mail")},
        {"folder": str(user)},
        {"folder": "/"},
        {"root": "home"},
        {"root": "home", "rel": "out"},
        {"root": "home", "rel": "../outside"},
        {"root": "nowhere"},
        {"root": "home", "rel": "shots", "folder": str(user / "shots")},
        {},
    ):
        assert client.post(url, json=body).status_code == 422, body


def test_a_second_import_reads_no_file_it_has_and_makes_no_run(client, project, media, monkeypatch):
    # A file that cannot be read is tried again each time: none here.
    (media / "EOS" / "DCIM" / "100CANON" / "IMG_0001.CR3").unlink()
    card = card_of(client)
    first = add(client, project, root=card["root"], rel="DCIM")
    assert first["found"] == 2
    runs = len(client.get(f"{API}/projects/{project}").json()["runs"])

    def read(*_):
        raise AssertionError("a file taken in before was read")

    with monkeypatch.context() as m:
        m.setattr(app_mod, "read_photograph", read)
        m.setattr(app_mod.cs, "sha256_file", read)
        again = add(client, project, root=card["root"], rel="DCIM")
    assert (again["found"], again["runs"], again["already"]) == (0, [], 2)
    assert len(client.get(f"{API}/projects/{project}").json()["runs"]) == runs
    (media / "EOS" / "DCIM" / "100CANON" / "IMG_0003.JPG").write_bytes(jpeg((9, 9, 9)))
    more = add(client, project, root=card["root"], rel="DCIM")
    assert (more["found"], more["already"]) == (1, 2)


def test_a_deleted_photograph_stays_out_until_it_is_brought_back(client, project, user):
    first = add(client, project, root="home", rel="shots")
    run = first["run_id"]
    assert client.delete(f"{API}/projects/{project}/runs/{run}").status_code == 200
    assert count(client, project) == 0
    again = add(client, project, root="home", rel="shots")
    assert (again["found"], again["deleted"], again["runs"]) == (0, 1, [])
    back = add(client, project, root="home", rel="shots", include_deleted=True)
    assert back["found"] == 1 and count(client, project) == 1
    assert add(client, project, root="home", rel="shots")["already"] == 1


def test_a_deleted_photograph_is_known_by_its_bytes_in_another_file(client, project, user):
    first = add(client, project, root="home", rel="shots")
    client.delete(f"{API}/projects/{project}/runs/{first['run_id']}")
    put(user / "copy", {"renamed.jpg": (user / "shots" / "b.jpg").read_bytes()})
    again = add(client, project, root="home", rel="copy")
    assert (again["found"], again["deleted"]) == (0, 1) and count(client, project) == 0


def test_a_catalog_from_before_learns_what_was_deleted(app, client, project, user):
    first = add(client, project, root="home", rel="shots")
    client.delete(f"{API}/projects/{project}/runs/{first['run_id']}")
    held = app.state.store.get(project)
    with held.db() as conn:
        conn.execute("drop table deleted_photos")
        conn.execute("drop table imported_files")
    st._migrated.clear()
    # Its size was not kept then: every file is read to see whether it is that one.
    again = add(client, project, root="home", rel="shots")
    assert (again["runs"], again["deleted"]) == ([], 1) and count(client, project) == 0


def test_an_exported_project_with_what_it_took_in_imports_again(client, project, tmp_path):
    add(client, project, root="home", rel="shots")
    exported = client.get(f"{API}/projects/{project}/export")
    assert exported.status_code == 200
    got = client.post(
        f"{API}/projects/import-archive",
        files={"file": ("p.zip", exported.content, "application/zip")},
    )
    assert got.status_code == 200, got.text


def send(client, project, files: list[tuple[str, bytes]], query=""):
    base = f"{API}/projects/{project}/uploads"
    upload_id = client.post(base, json={"device": "browser"}).json()["run_id"]
    for index, (name, data) in enumerate(files, 1):
        got = client.post(
            f"{base}/{upload_id}/files", files={"file": (name, data)}, data={"index": index}
        )
        assert got.status_code == 200, got.text
    done = client.post(f"{base}/{upload_id}/finish{query}")
    assert done.status_code == 200, done.text
    if done.json()["runs"]:
        settle(client, project, done.json())
    return done.json()


def test_a_browsers_upload_leaves_out_what_is_held_and_deleted(app, client, project):
    a, b, c = jpeg((1, 1, 1)), jpeg((2, 2, 2)), jpeg((3, 3, 3))
    first = send(client, project, [("a.jpg", a)])
    send(client, project, [("b.jpg", b)])
    client.delete(f"{API}/projects/{project}/runs/{first['run_id']}")
    got = send(client, project, [("a.jpg", a), ("b.jpg", b), ("c.jpg", c)], "?only_new=true")
    assert (got["photos"], got["already"], got["deleted"], got["deleted_indices"]) == (1, 1, 1, [1])
    assert count(client, project) == 2
    nothing = send(client, project, [("a.jpg", a)], "?only_new=true")
    assert (nothing["run_id"], nothing["runs"], nothing["deleted"]) == (None, [], 1)
    assert not any((app.state.store.root / ".uploads").glob("upl-*"))
    # A phone deletes its copy on the answer: what it sends is taken.
    assert send(client, project, [("a.jpg", a)])["photos"] == 1
    assert count(client, project) == 3


def test_a_cancelled_upload_frees_its_staging_and_only_its_sender_may(app, client, project):
    base = f"{API}/projects/{project}/uploads"
    upload_id = client.post(base, json={}).json()["run_id"]
    client.post(f"{base}/{upload_id}/files", files={"file": ("a.jpg", jpeg())})
    code = client.post(f"{API}/pairing/start").json()["code"]
    token = (
        TestClient(app)
        .post(f"{API}/pair", json={"code": code, "client_name": "iPhone"})
        .json()["token"]
    )
    other = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    assert other.delete(f"{base}/{upload_id}").status_code == 404
    staged = app.state.store.root / ".uploads" / upload_id
    assert staged.is_dir()
    assert client.delete(f"{base}/{upload_id}").json() == {"ok": True}
    assert not staged.exists()
    got = client.post(f"{base}/{upload_id}/files", files={"file": ("b.jpg", jpeg())})
    assert got.status_code == 404
    assert client.delete(f"{base}/{upload_id}").status_code == 404


def test_a_mac_is_asked_once_for_every_guarded_folder(app, client, user, tmp_path, monkeypatch):
    for name in ("Pictures", "Desktop"):
        (user / name).mkdir()
    assert client.get(f"{API}/import/permissions").json() == {"ask": False}
    app.state.places.mac = True
    assert client.get(f"{API}/import/permissions").json() == {"ask": True}
    real = os.scandir

    def guard(path="."):
        if str(path).endswith("Desktop"):
            raise PermissionError(1, "Operation not permitted")
        return real(path)

    monkeypatch.setattr(os, "scandir", guard)
    got = client.post(f"{API}/import/permissions").json()["places"]
    assert [(p["label"], p["state"]) for p in got] == [
        ("Desktop", "refused"),
        ("Pictures", "allowed"),
        ("EOS", "allowed"),
        ("STICK", "allowed"),
    ]
    assert client.get(f"{API}/import/permissions").json() == {"ask": False}
    assert "asked_at" in json.loads((tmp_path / "home" / "first_run.json").read_text())


def test_the_first_run_can_be_put_off_for_good(app, client):
    app.state.places.mac = True
    assert client.post(f"{API}/import/permissions", json={"skip": True}).json() == {"places": []}
    assert client.get(f"{API}/import/permissions").json() == {"ask": False}


def same_name_same_time(folder, name: str, data: bytes):
    put(folder, {name: data})
    os.utime(folder / name, ns=(1_700_000_000_000_000_000,) * 2)


def padded(color, size=300_000) -> bytes:
    """A JPEG of exactly `size` bytes: what follows a JPEG's end is ignored."""
    data = jpeg(color)
    return data + bytes(size - len(data))


def full_reads(monkeypatch) -> list:
    read: list = []
    for module, name in ((app_mod, "read_photograph"), (app_mod.cs, "sha256_file")):
        real = getattr(module, name)

        def counted(path, real=real):
            read.append(path)
            return real(path)

        monkeypatch.setattr(module, name, counted)
    return read


def runs_of(client, pid):
    return client.get(f"{API}/projects/{pid}").json()["runs"]


def test_two_files_of_one_name_size_and_time_are_both_taken(client, project, user, monkeypatch):
    one, two = padded((1, 1, 1)), padded((250, 250, 250))
    assert len(one) == len(two) and one != two
    same_name_same_time(user / "left", "DSC_0001.jpg", one)
    same_name_same_time(user / "right", "DSC_0001.jpg", two)
    assert add(client, project, root="home", rel="left")["found"] == 1
    other = add(client, project, root="home", rel="right")
    assert (other["found"], other["already"]) == (1, 0) and count(client, project) == 2
    read = full_reads(monkeypatch)
    for rel in ("left", "right"):
        assert add(client, project, root="home", rel=rel)["already"] == 1
    assert read == []


def test_a_row_without_an_edge_hash_is_read_in_full_once(app, client, project, user, monkeypatch):
    add(client, project, root="home", rel="shots")
    with app.state.store.get(project).db() as conn:
        conn.execute("update imported_files set edge_sha256 = null")
    read = full_reads(monkeypatch)
    assert add(client, project, root="home", rel="shots")["already"] == 1
    assert len(read) == 1
    assert add(client, project, root="home", rel="shots")["already"] == 1
    assert len(read) == 1


def test_a_catalog_whose_rows_have_no_edge_column_gains_it(app, client, project):
    add(client, project, root="home", rel="shots")
    held = app.state.store.get(project)
    with held.db() as conn:
        conn.execute("alter table imported_files drop column edge_sha256")
    st._migrated.clear()
    assert add(client, project, root="home", rel="shots")["already"] == 1
    with app.state.store.get(project).db() as conn:
        assert conn.execute("select edge_sha256 from imported_files").fetchone()[0]


@pytest.mark.parametrize("sent_by", ["a browser", "a phone"])
def test_the_first_import_of_what_came_by_upload_makes_no_run(client, project, user, sent_by):
    data = (user / "shots" / "b.jpg").read_bytes()
    send(client, project, [("b.jpg", data)], "?only_new=true" if sent_by == "a browser" else "")
    runs = len(runs_of(client, project))
    got = add(client, project, root="home", rel="shots")
    assert (got["found"], got["runs"], got["already"]) == (0, [], 1)
    assert len(runs_of(client, project)) == runs


def test_the_first_import_of_what_was_imported_before_this_record_makes_no_run(
    app, client, project
):
    add(client, project, root="home", rel="shots")
    with app.state.store.get(project).db() as conn:
        conn.execute("delete from imported_files")
    got = add(client, project, root="home", rel="shots")
    assert (got["runs"], got["already"]) == ([], 1) and len(runs_of(client, project)) == 1


def test_unreadable_files_are_named_and_make_no_run(client, project, user):
    put(user / "bad", {"broken.jpg": b"not a photograph", "empty.png": b""})
    for _ in range(2):
        got = add(client, project, root="home", rel="bad")
        assert (got["found"], got["runs"], got["unreadable"]) == (0, [], 2)
        assert got["not_imported_files"] == [
            {"name": "broken.jpg", "reason": "not a photograph that can be read"},
            {"name": "empty.png", "reason": "not a photograph that can be read"},
        ]
    assert runs_of(client, project) == []


def test_an_unreadable_file_beside_a_new_one_is_recorded_on_its_run(client, project, user):
    put(user / "shots", {"broken.jpg": b"x"})
    got = add(client, project, root="home", rel="shots")
    assert (got["found"], got["unreadable"], len(got["runs"])) == (2, 1, 1)
    assert runs_of(client, project)[0]["import"]["unreadable_names"] == ["broken.jpg"]
    again = add(client, project, root="home", rel="shots")
    assert (again["runs"], again["already"], again["unreadable"]) == ([], 1, 1)


def test_a_browsers_unreadable_upload_makes_no_run(app, client, project):
    got = send(client, project, [("broken.jpg", b"x")], "?only_new=true")
    assert (got["run_id"], got["runs"], got["unreadable"]) == (None, [], 1)
    assert got["not_imported_files"][0]["name"] == "broken.jpg"
    assert runs_of(client, project) == []
    assert not any((app.state.store.root / ".uploads").glob("upl-*"))
    assert not app.state.runtime(app.state.store.get(project)).import_lock.locked()


@pytest.fixture
def dead(app, monkeypatch):
    """A mount named DEAD whose every look blocks, as a share whose server is gone."""
    release = threading.Event()
    places = app.state.places
    real = places._look

    def look(root):
        if root.label == "DEAD":
            release.wait(30)
        return real(root)

    monkeypatch.setattr(places, "_look", look)
    places.mount_wait_s = 0.2
    yield release
    release.set()


def test_a_dead_mount_is_shown_and_stalls_nothing(client, project, media, dead):
    put(media / "DEAD", {"x.jpg": jpeg()})
    began = time.monotonic()
    places = places_of(client)
    by_label = {p["label"]: p for p in places}
    assert by_label["DEAD"]["state"] == "unreadable" and by_label["EOS"]["kind"] == "card"
    assert "state" not in by_label["STICK"]
    gone = by_label["DEAD"]["root"]
    got = client.get(f"{API}/import/browse", params={"root": gone}).json()
    assert got["state"] == "unreadable" and got["folders"] == []
    card = by_label["EOS"]["root"]
    got = client.get(f"{API}/import/browse", params={"root": card, "rel": "DCIM"}).json()
    assert got["state"] == "ok"
    url = f"{API}/projects/{project}/import"
    for body in ({"root": gone}, {"folder": str(media / "DEAD")}):
        got = client.post(url, json=body)
        assert got.status_code == 422 and "does not answer" in got.json()["detail"]
    assert add(client, project, root="home", rel="shots")["found"] == 1
    assert time.monotonic() - began < 8


def test_no_volume_is_opened_before_the_first_run_is_answered(app, client, media, monkeypatch):
    places = app.state.places
    places.mac = True
    opened: list[str] = []

    def watch(real):
        def seen(path=".", *a, **kw):
            opened.append(str(path))
            return real(path, *a, **kw)

        return seen

    monkeypatch.setattr(os, "scandir", watch(os.scandir))
    monkeypatch.setattr(os, "listdir", watch(os.listdir))

    def never(*_):
        raise AssertionError("a volume was probed")

    with monkeypatch.context() as m:
        m.setattr(places, "_has_card", never)
        m.setattr(places, "_card", never)
        answer = client.get(f"{API}/import/places").json()
    assert answer["ask"] is True
    volumes = [p for p in answer["places"] if p["root"].startswith("v-")]
    assert [(p["label"], p["kind"], p["rel"]) for p in volumes] == [
        ("EOS", "volume", ""),
        ("STICK", "volume", ""),
    ]
    assert not any("camera" in p or "photographs" in p for p in volumes)
    mounts = [str((media / name).resolve()) for name in ("EOS", "STICK")]
    assert not [p for p in opened if any(p.startswith(mount) for mount in mounts)]
    client.post(f"{API}/import/permissions", json={"skip": True})
    answer = client.get(f"{API}/import/places").json()
    assert answer["ask"] is False and answer["places"][0]["camera"] == "Canon EOS R6"
