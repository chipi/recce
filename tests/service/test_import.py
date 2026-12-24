import hashlib
import io
import time

from PIL import Image
from svc_helpers import png_bytes

API = "/api/v1"


def jpeg_bytes(color=(200, 10, 10), size=(40, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="JPEG")
    return buf.getvalue()


def settle(client, pid, run_id, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        run = next(
            r for r in client.get(f"{API}/projects/{pid}").json()["runs"] if r["run_id"] == run_id
        )
        if run["ended_at"]:
            return run
        time.sleep(0.02)
    raise AssertionError("the import did not end")


def folder_of(tmp_path, files: dict[str, bytes]):
    folder = tmp_path / "shots"
    folder.mkdir()
    for name, data in files.items():
        (folder / name).write_bytes(data)
    return folder


def test_import_stores_every_photograph_as_one_run(client, project, app, tmp_path):
    folder = folder_of(
        tmp_path,
        {
            "b.JPG": jpeg_bytes((1, 2, 3)),
            "a.png": png_bytes((5, 5, 5)),
            "notes.txt": b"x",
            "c.jpeg": jpeg_bytes((9, 9, 9)),
        },
    )
    resp = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)})
    assert resp.status_code == 200 and resp.json()["found"] == 3
    run_id = resp.json()["run_id"]
    run = settle(client, project, run_id)
    assert run["kind"] == "capture_set" and run["device"] == "import" and run["photos"] == 3
    store = app.state.store.get(project)
    stored = store.run(run_id)
    assert stored["header"] == {
        "source": "folder",
        "folder": str(folder),
        "undated": True,
        "import": {"found": 3, "stored": 3, "duplicates": 0, "unreadable": 0, "failed": 0},
    }
    assert stored["pose_convention"] is None
    photos = store.photos(run_id)
    assert [p["format"] for p in photos] == ["png", "jpeg", "jpeg"]  # a, b, c by name
    assert photos[0]["sha256"] == hashlib.sha256(png_bytes((5, 5, 5))).hexdigest()
    assert (photos[0]["width"], photos[0]["height"]) == (64, 48)
    assert (store.run_dir(run_id) / "manifest.json").is_file()
    assert (store.run_dir(run_id) / "cameras.json").is_file()
    what = [h["what"] for h in client.get(f"{API}/projects/{project}").json()["history"]]
    assert (
        f"imported 3 photographs into {run_id} (0 already in the project);"
        " 3 held for want of a focal length"
    ) in what


def test_import_skips_what_the_project_already_holds(client, project, tmp_path):
    folder = folder_of(tmp_path, {"a.png": png_bytes((5, 5, 5)), "b.png": png_bytes((6, 6, 6))})
    first = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)}).json()
    settle(client, project, first["run_id"])
    again = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)}).json()
    run = settle(client, project, again["run_id"])
    assert again["found"] == 2 and run["photos"] == 0
    detail = client.get(f"{API}/projects/{project}").json()
    assert detail["photo_count"] == 2
    assert f"imported 0 photographs into {again['run_id']} (2 already in the project)" in [
        h["what"] for h in detail["history"]
    ]
    assert next(r for r in detail["runs"] if r["run_id"] == again["run_id"])["import"] == {
        "found": 2,
        "stored": 0,
        "duplicates": 2,
        "unreadable": 0,
        "failed": 0,
    }


def test_import_refusals(client, project, tmp_path):
    url = f"{API}/projects/{project}/import"
    assert client.post(url, json={"folder": str(tmp_path / "missing")}).status_code == 422
    afile = tmp_path / "f.png"
    afile.write_bytes(png_bytes())
    assert client.post(url, json={"folder": str(afile)}).status_code == 422
    empty = tmp_path / "empty"
    empty.mkdir()
    assert client.post(url, json={"folder": str(empty)}).status_code == 422
    assert (
        client.post(f"{API}/projects/prj-nope/import", json={"folder": str(empty)}).status_code
        == 404
    )


def test_one_import_at_a_time(client, project, app, tmp_path):
    folder = folder_of(tmp_path, {"a.png": png_bytes()})
    rt = app.state.runtime(app.state.store.get(project))
    assert rt.import_lock.acquire(blocking=False)
    try:
        resp = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)})
        assert resp.status_code == 503
    finally:
        rt.import_lock.release()
    ok = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)})
    assert ok.status_code == 200
    settle(client, project, ok.json()["run_id"])


def test_an_imported_photograph_is_held_for_its_calibration_not_failed(
    client, project, app, tmp_path
):
    # Imported photographs carry no intrinsics: each used to reach the preview, fail there with a
    # traceback and be held as "preview error". It is held, once, for the calibration it lacks.
    folder = folder_of(tmp_path, {"a.png": png_bytes((5, 5, 5)), "b.png": png_bytes((6, 6, 6))})
    seen = []
    publish = app.state.bus.publish
    app.state.bus.publish = lambda pid, kind, data: (
        seen.append((kind, data)),
        publish(pid, kind, data),
    )
    run_id = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)}).json()[
        "run_id"
    ]
    settle(client, project, run_id)
    deadline = time.monotonic() + 10
    while not any(k == "run_ended" for k, _ in seen) and time.monotonic() < deadline:
        time.sleep(0.02)
    kinds = [k for k, _ in seen]
    assert kinds.count("photo_received") == 2 and "run_ended" in kinds
    held = [d for k, d in seen if k == "photo_held"]
    assert [d["reason"] for d in held] == ["no_camera_calibration"] * 2
    assert all(d["run_id"] == run_id for d in held)


def test_a_photograph_with_a_focal_length_is_calibrated_and_sent_to_the_preview(
    client, project, app, tmp_path
):
    from PIL import ExifTags

    exif = Image.Exif()
    exif.get_ifd(ExifTags.IFD.Exif)[ExifTags.Base.FocalLengthIn35mmFilm] = 26
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), (40, 90, 140)).save(buf, "JPEG", exif=exif)
    folder = folder_of(tmp_path, {"phone.jpg": buf.getvalue(), "bare.png": png_bytes((7, 7, 7))})
    held = []
    publish = app.state.bus.publish
    app.state.bus.publish = lambda pid, kind, data: (
        held.append(data["photo_id"]) if kind == "photo_held" else None,
        publish(pid, kind, data),
    )
    run_id = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)}).json()[
        "run_id"
    ]
    settle(client, project, run_id)
    stored = {p["record"]["source_name"]: p for p in app.state.store.get(project).photos(run_id)}
    k = stored["phone.jpg"]["record"]["intrinsics"]
    assert k["source"] == "exif_35mm" and k["cx"] == 32.0
    assert "intrinsics" not in stored["bare.png"]["record"]
    # Only the bare one is held for its calibration; the other went to the preview.
    app.state.drain(project)
    assert stored["bare.png"]["id"] in held


def dated_jpeg(taken: str, color, sub: str | None = None, focal35: int | None = None) -> bytes:
    from PIL import ExifTags

    exif = Image.Exif()
    ifd = exif.get_ifd(ExifTags.IFD.Exif)
    ifd[ExifTags.Base.DateTimeOriginal] = taken
    if sub is not None:
        ifd[ExifTags.Base.SubsecTimeOriginal] = sub
    if focal35:
        ifd[ExifTags.Base.FocalLengthIn35mmFilm] = focal35
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), color).save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def settle_all(client, pid, run_ids):
    return [settle(client, pid, r) for r in run_ids]


def test_a_folder_spanning_two_capture_sessions_becomes_two_runs(client, project, app, tmp_path):
    folder = folder_of(
        tmp_path,
        {
            # Names run against the clock: the runs follow the clock.
            "z1.jpg": dated_jpeg("2026:12:01:09:00:00".replace(":01:", ":01 ", 1), (1, 1, 1)),
            "y2.jpg": dated_jpeg("2026:12:01 09:10:00", (2, 2, 2)),
            "a3.jpg": dated_jpeg("2026:12:01 15:00:00", (3, 3, 3)),
            "b4.jpg": dated_jpeg("2026:12:01 15:05:00", (4, 4, 4)),
            "c5.jpg": dated_jpeg("2026:12:01 15:06:00", (5, 5, 5)),
        },
    )
    answer = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)}).json()
    assert answer["found"] == 5 and answer["run_id"] == answer["runs"][0]["run_id"]
    assert [r["found"] for r in answer["runs"]] == [2, 3]
    assert answer["runs"][0]["captured"] == {
        "from": "2026-12-01T09:00:00",
        "to": "2026-12-01T09:10:00",
    }
    settle_all(client, project, [r["run_id"] for r in answer["runs"]])
    store = app.state.store.get(project)
    names = [
        [p["record"]["source_name"] for p in store.photos(r["run_id"])] for r in answer["runs"]
    ]
    assert names == [["z1.jpg", "y2.jpg"], ["a3.jpg", "b4.jpg", "c5.jpg"]]
    detail = client.get(f"{API}/projects/{project}").json()
    assert [r["import"]["stored"] for r in detail["runs"]] == [2, 3]


def test_the_gap_decides_and_sub_seconds_order_a_burst(tmp_path):
    from recon.service.importing import RUN_GAP_S, capture_time, group_runs

    a, b, c = tmp_path / "a.jpg", tmp_path / "b.jpg", tmp_path / "c.jpg"
    a.write_bytes(dated_jpeg("2026:12:01 09:00:00", (1, 1, 1), sub="75"))
    b.write_bytes(dated_jpeg("2026:12:01 09:00:00", (2, 2, 2), sub="25"))
    c.write_bytes(dated_jpeg("2026:12:01 09:00:00", (3, 3, 3)))
    assert capture_time(a) - capture_time(c) == 0.75 and capture_time(b) - capture_time(c) == 0.25
    times = {a: 0.0, b: 10.0, c: 10.0 + RUN_GAP_S}
    assert [len(g["files"]) for g in group_runs([a, b, c], times)] == [3]
    times[c] += 1
    assert [len(g["files"]) for g in group_runs([a, b, c], times)] == [2, 1]


def test_photographs_without_dates_follow_the_dated_ones_as_their_own_run(
    client, project, app, tmp_path
):
    folder = folder_of(
        tmp_path,
        {
            "a_undated.png": png_bytes((5, 5, 5)),
            "b_undated.png": png_bytes((6, 6, 6)),
            "z_dated.jpg": dated_jpeg("2026:12:01 09:00:00", (9, 9, 9)),
        },
    )
    answer = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)}).json()
    first, second = answer["runs"]
    assert first["found"] == 1 and "captured" in first and "undated" not in first
    assert second["found"] == 2 and second["undated"] is True and "captured" not in second
    settle_all(client, project, [first["run_id"], second["run_id"]])
    store = app.state.store.get(project)
    assert [p["record"]["source_name"] for p in store.photos(second["run_id"])] == [
        "a_undated.png",
        "b_undated.png",
    ]


def test_the_answer_counts_duplicates_and_unreadable_files(client, project, tmp_path):
    folder = folder_of(
        tmp_path,
        {
            "a.png": png_bytes((5, 5, 5)),
            "b.png": png_bytes((5, 5, 5)),
            "broken.jpg": b"not a photograph",
        },
    )
    answer = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)}).json()
    settle(client, project, answer["run_id"])
    detail = client.get(f"{API}/projects/{project}").json()
    assert detail["runs"][0]["import"] == {
        "found": 3,
        "stored": 1,
        "duplicates": 1,
        "unreadable": 1,
        "failed": 0,
        "unreadable_names": ["broken.jpg"],
    }


def test_held_photographs_stay_in_the_snapshot_of_a_fresh_runtime(client, project, tmp_path):
    from svc_helpers import AUTH, TOKEN, make_app

    folder = folder_of(
        tmp_path,
        {
            "bare.png": png_bytes((7, 7, 7)),
            "phone.jpg": dated_jpeg("2026:12:01 09:00:00", (8, 8, 8), focal35=26),
        },
    )
    run_id = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)}).json()[
        "runs"
    ][-1]["run_id"]
    for r in client.get(f"{API}/projects/{project}").json()["runs"]:
        settle(client, project, r["run_id"])
    live = client.get(f"{API}/projects/{project}/preview").json()
    assert live["held"] == [
        {"photo_id": "000001.png", "run_id": run_id, "reason": "no_camera_calibration"}
    ]
    # A restarted engine: a new app over the same projects folder, no session, no events.
    from fastapi.testclient import TestClient

    assert TOKEN and AUTH
    fresh = make_app(tmp_path)
    with TestClient(fresh, headers=AUTH) as again:
        snap = again.get(f"{API}/projects/{project}/preview").json()
    assert snap["held"] == live["held"]


def test_the_sources_route_lists_cards_and_volumes_under_the_mount_roots(tmp_path):
    from fastapi.testclient import TestClient
    from svc_helpers import AUTH, make_app

    root = tmp_path / "media"
    card = root / "EOS_DIGITAL" / "DCIM" / "100CANON"
    card.mkdir(parents=True)
    (card / "IMG_0001.JPG").write_bytes(jpeg_bytes())
    (card / "IMG_0002.JPG").write_bytes(jpeg_bytes((1, 2, 3)))
    (card / "IMG_0001.CR3").write_bytes(b"raw")
    stick = root / "STICK"
    stick.mkdir()
    (stick / "a.png").write_bytes(png_bytes())
    (root / "EMPTY").mkdir()
    app = make_app(tmp_path, source_roots=[root, tmp_path / "no-such-root"])
    with TestClient(app, headers=AUTH) as client:
        sources = client.get(f"{API}/import/sources").json()
        assert (
            client.get(f"{API}/import/sources", headers={"Authorization": "Bearer x"}).status_code
            == 401
        )
    assert sources == [
        {
            "path": str(card),
            "label": "EOS_DIGITAL, DCIM/100CANON",
            "kind": "card",
            "photographs": 3,
        },
        {"path": str(stick), "label": "STICK", "kind": "volume", "photographs": 1},
    ]


def test_photographs_sent_from_a_phone_or_a_browser_become_an_import(client, project, app):
    """The phone's library, a card reader on the phone, or the browser's own computer: files are
    sent one by one and imported like a folder (owner, 2026-12-24)."""
    base = f"{API}/projects/{project}/uploads"
    start = client.post(base, json={"device": "iPhone", "count": 2, "workflow": {"id": "dslr"}})
    assert start.status_code == 200, start.text
    upload = start.json()["run_id"]
    red, blue = jpeg_bytes((200, 10, 10)), jpeg_bytes((10, 10, 200))
    for name, data in (("IMG_0001.JPG", red), ("../IMG_0002.jpg", blue), ("IMG_0001.JPG", red)):
        got = client.post(f"{base}/{upload}/files", files={"file": (name, data, "image/jpeg")})
        assert got.status_code == 200, got.text
        assert got.json()["bytes"] == len(data) and len(got.json()["sha256"]) == 64
    refused = client.post(
        f"{base}/{upload}/files", files={"file": ("notes.txt", b"x", "text/plain")}
    )
    assert refused.status_code == 422
    done = client.post(f"{base}/{upload}/finish").json()
    assert done["photos"] == 2
    run = settle(client, project, done["run_id"])
    assert run["photos"] == 2 and run["device"] == "iPhone"
    assert client.get(f"{API}/projects/{project}").json()["photo_count"] == 2
    # The staging folder is gone, and a repeated finish gets the same answer, not a second import.
    assert not any((app.state.store.root / ".uploads").glob("upl-*"))
    assert client.post(f"{base}/{upload}/finish").json() == done
    assert client.get(f"{API}/projects/{project}").json()["photo_count"] == 2
    assert client.post(f"{base}/nope/files", files={"file": ("a.jpg", red)}).status_code == 404


def test_an_upload_with_nothing_in_it_is_refused(client, project):
    base = f"{API}/projects/{project}/uploads"
    upload = client.post(base, json={}).json()["run_id"]
    assert client.post(f"{base}/{upload}/finish").status_code == 422
