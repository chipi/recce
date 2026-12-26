"""What a client sends: metadata (audit H2), pixels, preset files and staged uploads."""

import io
import json
import time
from pathlib import Path

import pytest
from PIL import Image
from svc_helpers import HEADER, depth_png, png_bytes, record, upload

from recon import develop_import, limits
from recon.service import fullpass, renditions

API = "/api/v1"


def send(client, project, run, meta, image=None, depth=None):
    files = {"image": ("a.png", image or png_bytes(), "image/png")}
    if depth:
        files["depth"] = ("d.png", depth, "image/png")
    return client.post(
        f"{API}/projects/{project}/runs/{run}/photos",
        files=files,
        data={"meta": json.dumps(meta)},
    )


# H2


def test_a_client_cannot_name_a_file_or_a_studio_field(app, client, project, run, tmp_path):
    outside = tmp_path / "outside-depth.png"
    outside.write_bytes(depth_png(777))
    meta = {**record(1), "depth": str(outside), "confidence": str(outside), "file": "/x",
            "held": "no", "source_name": "/x", "surprise": {"path": "/x"}}  # fmt: skip
    meta["intrinsics"]["path"] = "/x"
    meta["pose"]["path"] = "/x"
    assert send(client, project, run, meta).status_code == 202
    app.state.drain(project)
    [seen] = app.state.sessions[-1].metas
    assert seen.depth_path is None and seen.confidence_path is None
    [photo] = app.state.store.get(project).photos(run)
    assert photo["record"]["file"] == "images/000001.png"
    for key in ("depth", "confidence", "held", "source_name", "surprise"):
        assert key not in photo["record"], key
    assert "path" not in photo["record"]["intrinsics"]
    assert "path" not in photo["record"]["pose"]


def test_what_the_phone_sends_is_kept(app, client, project, run):
    meta = {**record(1), "timestamp_ns": 1_766_000_000_000_000_000, "exposure_duration_s": 0.01,
            "exposure_offset": -0.5, "depth_source": "still"}  # fmt: skip
    assert send(client, project, run, meta).status_code == 202
    [photo] = app.state.store.get(project).photos(run)
    for key, value in meta.items():
        assert photo["record"][key] == value, key


@pytest.mark.parametrize(
    "change",
    [
        {"fx": float("nan")},
        {"fy": float("inf")},
        {"fx": 0},
        {"cx": 1e300},
        {"width": 1_000_000_000},
        {"width": 60_000, "height": 60_000},
        {"width": -64},
        {"width": "64"},
    ],
)
def test_absurd_intrinsics_are_refused(client, project, run, change):
    meta = record(1)
    meta["intrinsics"].update(change)
    assert send(client, project, run, meta).status_code == 422


@pytest.mark.parametrize(
    "extra",
    [{"exposure_offset": float("nan")}, {"timestamp_ns": 10**400}, {"index": 10**30}],
)
def test_a_number_that_is_not_one_is_refused(client, project, run, extra):
    assert send(client, project, run, {**record(1), **extra}).status_code == 422


@pytest.mark.parametrize("listed", ["nonsense", 3, None, [1, 2], [None]])
def test_an_end_whose_hashes_are_no_list_is_refused(client, project, run, listed):
    assert upload(client, project, run, 1).status_code == 202
    got = client.post(
        f"{API}/projects/{project}/runs/{run}/end", json={"manifest": {"sha256": listed}}
    )
    assert got.status_code == 422, got.text


def test_a_run_header_takes_only_what_a_capture_says(app, client, project):
    ours = {"workflow": {"id": "../x", "version": 1}, "import": {"found": 1}, "folder": "/x"}
    header = {**HEADER, **ours, "site": "quarry", "source": "folder", "captured": 3}
    run = client.post(f"{API}/projects/{project}/runs", json={"manifest": header}).json()["run_id"]
    kept = app.state.store.get(project).run(run)["header"]
    assert kept["site"] == "quarry" and kept["depth"] == HEADER["depth"]
    assert set(kept) == {"pose_convention", "frame", "clock", "depth", "site"}
    cameras = {"cam0": {"model": "pinhole", "width": 64, "height": 48, "fx": 1, "fy": 1,
                        "cx": 1, "cy": 1, "file": "/x"}}  # fmt: skip
    # With a photograph: a run ended empty is removed, and there is no manifest to read.
    sent = upload(client, project, run, 1).json()["sha256"]
    end = {"manifest": {"manifest": 9, "sha256": [sent], "workflow": "x", "run_id": "y"},
           "cameras": cameras}  # fmt: skip
    assert client.post(f"{API}/projects/{project}/runs/{run}/end", json=end).status_code == 200
    folder = app.state.store.get(project).run_dir(run)
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["manifest"] == 1 and manifest["run_id"] == run and "workflow" not in manifest
    assert "file" not in json.loads((folder / "cameras.json").read_text())["cam0"]


def test_an_end_with_a_number_that_is_not_one_is_refused(client, project, run):
    body = '{"manifest": {}, "cameras": {"cam0": {"fx": NaN}}}'
    got = client.post(
        f"{API}/projects/{project}/runs/{run}/end",
        content=body,
        headers={"Content-Type": "application/json"},
    )
    assert got.status_code == 422, got.text


# Pixels


def test_a_photograph_over_the_pixel_limit_is_refused(client, project, run, monkeypatch):
    monkeypatch.setattr(limits, "IMAGE_PIXELS", 1000)
    got = send(client, project, run, record(1))
    assert got.status_code == 422 and "megapixels" in got.json()["detail"]


@pytest.mark.parametrize("depth", [depth_png(size=(64, 48)), b"\x89PNG\r\n\x1a\nrubbish"])
def test_a_depth_map_too_large_or_unreadable_is_refused(client, project, run, monkeypatch, depth):
    monkeypatch.setattr(limits, "DEPTH_PIXELS", 1000)
    got = send(client, project, run, record(1), depth=depth)
    assert got.status_code == 422 and "depth" in got.json()["detail"]


def test_an_import_rejects_a_photograph_over_the_limit(app, client, project, tmp_path,
                                                      monkeypatch):  # fmt: skip
    folder = tmp_path / "card"
    folder.mkdir()
    (folder / "big.png").write_bytes(png_bytes(size=(64, 48)))
    (folder / "small.png").write_bytes(png_bytes(size=(16, 12)))
    monkeypatch.setattr(limits, "IMAGE_PIXELS", 1000)
    got = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)})
    assert got.status_code == 200, got.text
    result = _imported(client, project, got.json()["run_id"])
    assert result["stored"] == 1 and result["unreadable_names"] == ["big.png"]
    assert "megapixels" in result["refused_reasons"]["big.png"]


def _imported(client, project, run_id) -> dict:
    for _ in range(500):
        runs = client.get(f"{API}/projects/{project}").json()["runs"]
        run = next(r for r in runs if r["run_id"] == run_id)
        if run["ended_at"]:
            return run["import"]
        time.sleep(0.02)
    raise AssertionError("the import did not end")


def test_nothing_stored_is_decoded_over_the_limit(app, client, project, run, monkeypatch):
    """A photograph already in the catalog, as an imported archive brings one."""
    assert upload(client, project, run, 1).status_code == 202
    app.state.drain(project)
    held = app.state.store.get(project)
    decoded = []
    original = Image.Image.convert
    monkeypatch.setattr(limits, "IMAGE_PIXELS", 1000)
    monkeypatch.setattr(
        Image.Image, "convert", lambda self, *a, **k: decoded.append(1) or original(self, *a, **k)
    )
    base = f"{API}/projects/{project}"
    assert client.get(f"{base}/thumbs/{run}/000001.png").status_code == 422
    got = client.post(f"{base}/develop/{run}/preview", json={"photo_id": "000001.png"})
    assert got.status_code == 422
    source = renditions.original_path(held, run, "000001.png")
    assert fullpass.working_copy(source) is None
    with pytest.raises(limits.LimitError):
        renditions.rendition_path(held, run, "000001.png", long_side=16)
    assert decoded == []


def test_a_decompression_bomb_is_not_a_crash(tmp_path, monkeypatch):
    path = tmp_path / "bomb.png"
    path.write_bytes(png_bytes())
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 100)
    assert fullpass.working_copy(path) is None


def test_the_service_gives_pillow_the_same_limit():
    assert Image.MAX_IMAGE_PIXELS == limits.IMAGE_PIXELS


# Preset files

SIZE = limits.SIDECAR_BYTES


def _filled(head: bytes, unit: bytes, tail: bytes = b"") -> bytes:
    return head + unit * ((SIZE - len(head) - len(tail)) // len(unit)) + tail


@pytest.mark.parametrize(
    "data",
    [
        _filled(b"<x:xmpmeta>", b"<crs:a><rdf:Seq>", b"</x:xmpmeta>"),
        _filled(b"", b"<x:xmpmeta"),
        _filled(b"<x:xmpmeta>", b"<crs:Look>", b"</x:xmpmeta>"),
        _filled(b"<x:xmpmeta>", b'crs:a="', b"</x:xmpmeta>"),
        _filled(b"<x:xmpmeta>", b"<crs:a>x", b"</x:xmpmeta>"),
        _filled(b"<x:xmpmeta><crs:a><rdf:Seq>", b"<rdf:li> 1 ", b"</rdf:Seq></x:xmpmeta>"),
    ],
    ids=["open-sequences", "open-packets", "open-profiles", "open-quotes", "open-tags", "pairs"],
)
def test_a_hostile_two_megabytes_is_read_at_once(data):
    started = time.monotonic()
    try:
        develop_import.recipe_from(data)
    except develop_import.NoSettingsError:
        pass
    assert time.monotonic() - started < 1.0


def test_a_curve_with_huge_numbers_is_no_crash():
    data = (
        b"<x:xmpmeta><crs:ToneCurvePV2012><rdf:Seq><rdf:li>" + b"9" * 6000 + b", 1</rdf:li>"
        b'</rdf:Seq></crs:ToneCurvePV2012><rdf:Description crs:Exposure2012="nan"/></x:xmpmeta>'
    )
    recipe, _ = develop_import.recipe_from(data)
    assert recipe.exposure == 0


XMP = b'<x:xmpmeta><rdf:Description crs:Exposure2012="1"/></x:xmpmeta>'


def _preset(client, name, data):
    return client.post(f"{API}/develop/presets/import", files={"file": (name, data)})


def test_a_sidecar_over_the_limit_is_refused(client, monkeypatch):
    monkeypatch.setattr(limits, "SIDECAR_BYTES", 1000)
    assert _preset(client, "a.xmp", XMP).status_code == 200
    assert _preset(client, "a.xmp", XMP + b" " * 1000).status_code == 413


def test_a_developed_photograph_may_be_larger_than_a_sidecar(client, monkeypatch):
    buf = io.BytesIO()
    Image.new("RGB", (64, 48)).save(buf, "JPEG")
    monkeypatch.setattr(limits, "SIDECAR_BYTES", 200)
    assert _preset(client, "a.jpg", buf.getvalue() + XMP + b" " * 1000).status_code == 200
    long_packet = XMP.replace(b"<rdf", b" " * 300 + b"<rdf")
    assert _preset(client, "a.jpg", buf.getvalue() + long_packet).status_code == 422


# Staged uploads


def _start(client, project, **body):
    return client.post(f"{API}/projects/{project}/uploads", json=body)


def test_only_so_many_uploads_are_open_per_token(app, client, project, monkeypatch):
    for _ in range(limits.OPEN_UPLOADS):
        assert _start(client, project).status_code == 200
    got = _start(client, project)
    assert got.status_code == 429 and got.headers["Retry-After"]
    token = app.state.auth.pair(app.state.auth.start_pairing(), "phone")
    other = client.post(
        f"{API}/projects/{project}/uploads",
        json={},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert other.status_code == 200
    # An upload nobody has touched for an hour is not one in progress.
    monkeypatch.setattr(limits, "UPLOAD_IDLE_S", -1)
    assert _start(client, project).status_code == 200


def test_an_upload_declares_at_most_the_limit(client, project):
    assert _start(client, project, count=limits.PHOTOGRAPHS + 1).status_code == 422


def test_staged_bytes_leave_the_reserve_free(app, client, project, monkeypatch):
    upload_id = _start(client, project).json()["run_id"]
    url = f"{API}/projects/{project}/uploads/{upload_id}/files"
    assert client.post(url, files={"file": ("a.png", png_bytes())}).status_code == 200
    monkeypatch.setattr(limits, "FREE_RESERVE_BYTES", 1 << 62)
    got = client.post(url, files={"file": ("b.png", png_bytes((9, 9, 9)))})
    assert got.status_code == 507, got.text


@pytest.mark.parametrize(
    "name",
    ["DSC_0001 (1).png", "Šibenik zaron.png", "Diver's photo, 2.png", "..png", "a\x01b.png"],
)
def test_any_photograph_name_can_be_uploaded_and_keeps_it(app, client, project, name):
    upload_id = _start(client, project).json()["run_id"]
    base = f"{API}/projects/{project}/uploads/{upload_id}"
    got = client.post(f"{base}/files", files={"file": (name, png_bytes())})
    if Path(name).suffix.lower() != ".png":
        assert got.status_code == 422
        return
    assert got.status_code == 200, got.text
    [staged] = (app.state.store.root / ".uploads" / upload_id).iterdir()
    assert staged.name.startswith("000001")
    run_id = client.post(f"{base}/finish").json()["run_id"]
    _imported(client, project, run_id)
    [photo] = app.state.store.get(project).photos(run_id)
    assert photo["record"]["source_name"] == got.json()["photo_id"]
