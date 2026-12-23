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
    (folder / "sub").mkdir()
    (folder / "sub" / "d.png").write_bytes(png_bytes())
    resp = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)})
    assert resp.status_code == 200 and resp.json()["found"] == 3
    run_id = resp.json()["run_id"]
    run = settle(client, project, run_id)
    assert run["kind"] == "capture_set" and run["device"] == "import" and run["photos"] == 3
    store = app.state.store.get(project)
    stored = store.run(run_id)
    assert stored["header"] == {"source": "folder", "folder": str(folder)}
    assert stored["pose_convention"] is None
    photos = store.photos(run_id)
    assert [p["format"] for p in photos] == ["png", "jpeg", "jpeg"]  # a, b, c by name
    assert photos[0]["sha256"] == hashlib.sha256(png_bytes((5, 5, 5))).hexdigest()
    assert (photos[0]["width"], photos[0]["height"]) == (64, 48)
    assert (store.run_dir(run_id) / "manifest.json").is_file()
    assert (store.run_dir(run_id) / "cameras.json").is_file()
    what = [h["what"] for h in client.get(f"{API}/projects/{project}").json()["history"]]
    assert f"imported 3 photographs from {folder} (0 already in the project)" in what


def test_import_skips_what_the_project_already_holds(client, project, tmp_path):
    folder = folder_of(tmp_path, {"a.png": png_bytes((5, 5, 5)), "b.png": png_bytes((6, 6, 6))})
    first = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)}).json()
    settle(client, project, first["run_id"])
    again = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)}).json()
    run = settle(client, project, again["run_id"])
    assert again["found"] == 2 and run["photos"] == 0
    detail = client.get(f"{API}/projects/{project}").json()
    assert detail["photo_count"] == 2
    assert f"imported 0 photographs from {folder} (2 already in the project)" in [
        h["what"] for h in detail["history"]
    ]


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
        assert resp.status_code == 409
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
