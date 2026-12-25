"""The develop step in the Studio: RAW in, group recipes, renditions, presets and the panel's
routes. RAW files here are JPEG bytes under a RAW name, with rawpy's part replaced; one test reads
a real NEF when the dataset is on the machine."""

import io
import json
import os
import shutil
import threading
import time
import zipfile
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from svc_helpers import AUTH, make_app
from test_fullpass import API, FakeServer, start, wait_for
from test_import import folder_of, jpeg_bytes, settle

from recon import develop
from recon.develop import Recipe
from recon.project import Project
from recon.service import renditions

NEFS = Path.home() / ".cache/recce/datasets/eth3d-raw/pipes/images/dslr_images"


def plain(recipe: Recipe) -> dict:
    """A recipe as it comes back over the wire."""
    return json.loads(json.dumps(recipe.to_dict()))


NEUTRAL = plain(Recipe())
# A Nikon D3X's XYZ to camera matrix.
CAM = np.array([[0.7171, -0.1986, -0.0648], [-0.8085, 1.5555, 0.2718], [-0.2170, 0.2512, 0.7457]])


@pytest.fixture
def raw(monkeypatch):
    """Files named .nef read as JPEG, with a camera white balance of (2, 1, 1.5); the calls of
    `develop.linear` for them are listed."""
    calls: list[tuple] = []
    real = develop.linear

    def linear(path, wb=None, half=False, upright=True, red=0.0):
        if not develop.is_raw(path):
            return real(path, wb, half, upright)
        calls.append((path.name, wb, half) + ((red,) if red else ()))
        with Image.open(path) as im:
            return develop._SRGB_TO_LINEAR16[np.asarray(im.convert("RGB"))]

    def size(path):
        with Image.open(path) as im:
            return im.size

    def luminance(path):
        with Image.open(path) as im:
            return float(np.asarray(im.convert("L")).mean()) / 255.0

    def camera(path, half=False):
        calls.append((path.name, "camera", half))
        with Image.open(path) as im:
            return develop._SRGB_TO_LINEAR16[np.asarray(im.convert("RGB"))]

    monkeypatch.setattr(develop, "linear", linear)
    monkeypatch.setattr(develop, "camera_linear", camera)
    monkeypatch.setattr(develop, "camera_color", lambda path: (CAM, (2.0, 1.0, 1.5)))
    monkeypatch.setattr(develop, "as_shot_wb", lambda path: (2.0, 1.0, 1.5))
    monkeypatch.setattr(develop, "small_luminance", luminance)
    monkeypatch.setattr(renditions, "upright_size", size)
    return calls


def shots(tmp_path, suffix="nef", levels=(60, 90, 30, 200, 120, 150), size=(64, 48)):
    """A folder of dated-by-mtime photographs of different brightness, a minute apart."""
    folder = folder_of(
        tmp_path,
        {f"DSC_{i}.{suffix}": jpeg_bytes((v, v, v), size) for i, v in enumerate(levels)},
    )
    for i in range(len(levels)):
        os.utime(folder / f"DSC_{i}.{suffix}", (1_700_000_000 + 60 * i,) * 2)
    return folder


def imported(client, pid, folder, workflow=None):
    body = {"folder": str(folder)} | ({"workflow": {"id": workflow}} if workflow else {})
    resp = client.post(f"{API}/projects/{pid}/import", json=body)
    assert resp.status_code == 200, resp.text
    # Every run: a folder of two sessions makes two, and the first ends before the second.
    for made in resp.json()["runs"]:
        settle(client, pid, made["run_id"])
    return resp.json()["run_id"]


def groups(client, pid):
    resp = client.get(f"{API}/projects/{pid}/develop")
    assert resp.status_code == 200, resp.text
    return resp.json()


def put(client, pid, gid, body):
    return client.put(f"{API}/projects/{pid}/develop/{gid}", json=body)


def renditions_of(app, pid):
    folder = app.state.store.get(pid).recce_dir / "renditions"
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


def jpeg_mean(data: bytes) -> float:
    return float(np.asarray(Image.open(io.BytesIO(data)).convert("L")).mean())


def test_import_accepts_raw_and_dates_it_by_its_file(raw, client, project, app, tmp_path):
    run_id = imported(client, project, shots(tmp_path))
    store = app.state.store.get(project)
    header = store.run(run_id)["header"]
    wall = [
        time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(1_700_000_000 + 60 * i)) for i in (0, 5)
    ]
    assert header["captured"] == {"from": wall[0], "to": wall[1]}
    photos = store.photos(run_id)
    assert [p["id"] for p in photos][:2] == ["000001.nef", "000002.nef"]
    assert [p["lossy"] for p in photos] == [0] * 6
    assert (photos[0]["width"], photos[0]["height"]) == (64, 48)
    assert (store.run_dir(run_id) / "images" / "000001.nef").read_bytes() == jpeg_bytes(
        (60, 60, 60), (64, 48)
    )


def test_the_card_list_counts_raw(tmp_path):
    from recon.service.browse import Places

    card = tmp_path / "mnt" / "CARD" / "DCIM" / "100NIKON"
    card.mkdir(parents=True)
    (card / "a.NEF").write_bytes(b"x")
    card_found = Places([tmp_path / "mnt"], [], list).places()[0]
    assert (card_found["kind"], card_found["photographs"], card_found["raw"]) == ("card", 1, 1)


def test_a_raw_group_gets_one_white_balance_from_its_workflow(raw, client, project, app, tmp_path):
    run_id = imported(client, project, shots(tmp_path), workflow="uw-dslr")
    [group] = groups(client, project)["groups"]
    assert group["id"] == run_id and group["preset"] == "underwater-lights"
    assert group["matching"]["wb"] == [2.0, 1.0, 1.5]
    assert group["look"]["red"] == develop.PRESETS["underwater-lights"].red


def test_the_preview_reads_the_matching_rendition_of_a_raw(raw, client, project, app, tmp_path):
    seen: list[Path] = []
    rt = app.state.runtime(app.state.store.get(project))
    session = rt._ensure_session()
    real = session.add_photo
    session.add_photo = lambda path, meta, on_event=None: seen.append(path) or real(path, meta)
    folder = shots(tmp_path, levels=(60,))
    # A focal length in the EXIF, so the photograph reaches the preview.
    exif = Image.Exif()
    exif[0x8769] = {0xA405: 28}
    Image.new("RGB", (64, 48), (60, 60, 60)).save(folder / "DSC_0.nef", "JPEG", exif=exif)
    imported(client, project, folder)
    rt.drain()
    assert len(seen) == 1 and "renditions" in seen[0].parts and seen[0].suffix == ".jpg"


def test_a_jpeg_import_stays_neutral_and_untouched(client, project, app, tmp_path):
    run_id = imported(client, project, shots(tmp_path, "jpg", levels=(60, 90)), workflow="camera")
    [group] = groups(client, project)["groups"]
    assert group["preset"] == "neutral" and group["matching"] == NEUTRAL
    assert group["raw"] is False and group["reduced"] is True
    store = app.state.store.get(project)
    assert renditions.developed_path(store, run_id, "000001.jpeg") is None
    assert client.get(f"{API}/projects/{project}/thumbs/{run_id}/000001.jpeg").status_code == 200
    assert (store.recce_dir / "thumbs" / run_id / "000001.jpg").is_file()
    assert renditions_of(app, project) == []


def test_a_captured_run_is_neutral_until_someone_sets_it(client, project, run, app):
    from svc_helpers import upload

    assert upload(client, project, run, 1).status_code == 202
    [group] = groups(client, project)["groups"]
    assert group["name"] == "test" and group["preset"] == "neutral"
    assert group["matching"] == NEUTRAL and group["look"] is None
    assert not (app.state.store.get(project).recce_dir / "develop.json").exists()


def test_the_groups_carry_what_the_panel_shows(raw, client, project, tmp_path):
    run_id = imported(client, project, shots(tmp_path))
    body = groups(client, project)
    assert set(body) == {"groups", "originals_mb"}
    [group] = body["groups"]
    assert set(group) == {
        "id", "name", "photos", "raw", "reduced", "preset", "matching", "look", "level",
        "samples", "renditions", "white_balance",
    }  # fmt: skip
    assert group["id"] == run_id and group["photos"] == 6 and group["raw"] is True
    day = time.localtime(1_700_000_000)
    assert group["name"] == f"Import, {day.tm_mday} Nov, 6 photographs"
    assert [(s["photo_id"], s["label"]) for s in group["samples"]] == [
        ("000005.nef", "Median"),
        ("000003.nef", "Darkest"),
        ("000004.nef", "Brightest"),
        ("000001.nef", "First"),
        ("000006.nef", "Last"),
    ]
    assert set(group["renditions"]) == {"matching_mb", "count"}
    assert body["originals_mb"] > 0


def test_a_changed_recipe_never_serves_a_stale_file(raw, client, project, app, tmp_path):
    run_id = imported(client, project, shots(tmp_path, levels=(60, 90)))
    url = f"{API}/projects/{project}/thumbs/{run_id}/000001.nef"
    before = client.get(url)
    assert before.status_code == 200
    old = groups(client, project)["groups"][0]["matching"]
    got = put(client, project, run_id, {"matching": {**old, "exposure": old["exposure"] + 1}})
    assert got.status_code == 200, got.text
    assert got.json()["matching"]["exposure"] == pytest.approx(old["exposure"] + 1)
    after = client.get(url)
    assert jpeg_mean(after.content) > jpeg_mean(before.content) + 10
    key = Recipe.from_dict(got.json()["matching"]).key()
    assert {n.split("-")[0] for n in renditions_of(app, project)} == {key}
    assert groups(client, project)["groups"][0]["renditions"]["count"] == 1


def test_put_stores_what_is_sent_and_recomputes_nothing(raw, client, project, tmp_path):
    run_id = imported(client, project, shots(tmp_path))
    first = groups(client, project)["groups"][0]["matching"]
    got = put(client, project, run_id, {"preset": "underwater-blue"}).json()
    assert got["preset"] == "underwater-blue" and got["matching"] == first
    assert got["look"]["dehaze"] == develop.PRESETS["underwater-blue"].dehaze
    mine = plain(Recipe(wb=(1.5, 1.0, 1.25), exposure=0.5))
    got = put(client, project, run_id, {"preset": "daylight", "matching": mine}).json()
    assert got["preset"] == "daylight" and got["matching"] == mine
    look = plain(Recipe(saturation=0.3))
    assert put(client, project, run_id, {"look": look}).json()["look"] == look
    kept = put(client, project, run_id, {"matching": mine}).json()
    assert kept["look"] == look and kept["preset"] == "daylight"
    assert put(client, project, run_id, {"look": None}).json()["look"] is None


def test_a_raw_group_carries_its_level_and_reset_is_level_and_preset_look(
    raw, client, project, app, tmp_path
):
    run_id = imported(client, project, shots(tmp_path), workflow="uw-dslr")
    [group] = groups(client, project)["groups"]
    level = group["level"]
    assert set(level) == {"wb", "exposure"} and level["wb"] == [2.0, 1.0, 1.5]
    assert level["exposure"] == group["matching"]["exposure"]
    saved = json.loads((app.state.store.get(project).recce_dir / "develop.json").read_text())
    assert saved["groups"][run_id]["level"] == level
    raw.clear()
    put(client, project, run_id, {"preset": "daylight", "matching": NEUTRAL})
    got = client.post(f"{API}/projects/{project}/develop/{run_id}/reset").json()
    assert got["level"] == level and got["preset"] == "daylight"
    assert got["matching"] == NEUTRAL | level
    daylight = plain(develop.PRESETS["daylight"])
    assert got["look"] == daylight | level
    # Measured once, at import.
    assert raw == []


def test_an_untouched_jpeg_group_has_no_level(client, project, tmp_path):
    imported(client, project, shots(tmp_path, "jpg", levels=(60,)))
    assert groups(client, project)["groups"][0]["level"] == {"wb": None, "exposure": 0.0}


@pytest.mark.parametrize(
    "body",
    [
        {"matching": {"grade": [1, 2]}},
        {"matching": {"wb": [1, 2]}},
        {"matching": {"wb": [1, 0, 1]}},
        {"matching": {"exposure": "up"}},
        {"matching": {"exposure": 1e9}},
        {"matching": "bright"},
        {"matching": None},
        {"look": {"grade": "x"}},
        {"preset": "nope"},
    ],
)
def test_put_refuses_bad_input(raw, client, project, tmp_path, body):
    run_id = imported(client, project, shots(tmp_path, levels=(60,)))
    assert put(client, project, run_id, body).status_code == 422


def test_an_unknown_group_is_404(client, project):
    assert put(client, project, "run-nope", {"preset": "neutral"}).status_code == 404
    assert client.post(f"{API}/projects/{project}/develop/run-nope/reset").status_code == 404


def test_put_and_reset_wait_for_the_full_pass(raw, client, project, app, tmp_path):
    run_id = imported(client, project, shots(tmp_path, levels=(60,)))
    app.state.store.get(project).create_job("full_pass", "http://x")
    assert put(client, project, run_id, {"preset": "daylight"}).status_code == 409
    reset = client.post(f"{API}/projects/{project}/develop/{run_id}/reset")
    assert reset.status_code == 409


def test_reset_brings_the_presets_look_back(raw, client, project, tmp_path):
    run_id = imported(client, project, shots(tmp_path), workflow="uw-dslr")
    first = groups(client, project)["groups"][0]
    put(client, project, run_id, {"matching": NEUTRAL, "look": NEUTRAL})
    got = client.post(f"{API}/projects/{project}/develop/{run_id}/reset").json()
    assert got["matching"] == first["matching"] and got["look"] == first["look"]
    assert got["preset"] == "underwater-lights"


def preview(client, pid, gid, body):
    return client.post(f"{API}/projects/{pid}/develop/{gid}/preview", json=body)


def test_a_preview_develops_without_saving(raw, client, project, app, tmp_path):
    run_id = imported(client, project, shots(tmp_path, levels=(60,), size=(400, 300)))
    saved = groups(client, project)["groups"][0]["matching"]
    raw.clear()
    body = {"photo_id": "000001.nef", "long_side": 200}
    dark = preview(client, project, run_id, body | {"recipe": {**saved, "exposure": -1.0}})
    assert dark.status_code == 200 and dark.headers["content-type"] == "image/jpeg"
    assert Image.open(io.BytesIO(dark.content)).size == (200, 150)
    light = preview(client, project, run_id, body | {"recipe": {**saved, "exposure": 1.0}})
    assert jpeg_mean(light.content) > jpeg_mean(dark.content) + 20
    # One read at half size for both: only the recipe is applied again.
    assert raw == [("000001.nef", (2.0, 1.0, 1.5), True)]
    as_shot = preview(client, project, run_id, body | {"recipe": None})
    assert as_shot.status_code == 200 and raw[-1] == ("000001.nef", None, True)
    assert groups(client, project)["groups"][0]["matching"] == saved


def test_a_preview_of_a_jpeg_as_imported_is_the_file(client, project, tmp_path):
    run_id = imported(client, project, shots(tmp_path, "jpg", levels=(77,)))
    got = preview(client, project, run_id, {"photo_id": "000001.jpeg", "recipe": None})
    assert got.status_code == 200 and jpeg_mean(got.content) == pytest.approx(77, abs=1)


def test_a_preview_refuses_what_it_cannot_do(raw, client, project, tmp_path):
    run_id = imported(client, project, shots(tmp_path, levels=(60,)))
    body = {"photo_id": "000001.nef", "recipe": None}
    assert preview(client, project, run_id, body | {"long_side": 2401}).status_code == 422
    assert preview(client, project, run_id, body | {"photo_id": "x.nef"}).status_code == 404
    bad = body | {"recipe": {"grade": [0]}}
    assert preview(client, project, run_id, bad).status_code == 422


def test_presets_system_and_own(client):
    got = client.get(f"{API}/develop/presets").json()["presets"]
    assert [(p["id"], p["name"]) for p in got] == [
        ("neutral", "Neutral"),
        ("daylight", "Daylight"),
        ("underwater-blue", "Underwater, ambient blue"),
        ("underwater-green", "Underwater, ambient green"),
        ("underwater-lights", "Underwater, with lights"),
    ]
    assert all(p["system"] and p["kind"] == "look" for p in got)
    assert got[0]["recipe"] == NEUTRAL
    body = {"name": "Warm", "kind": "look", "recipe": plain(Recipe(temperature=0.4))}
    balanced = body | {"recipe": {**body["recipe"], "wb": [2.0, 1.0, 1.5]}}
    # A preset carries no white balance: the group's own is applied under it.
    made = client.post(f"{API}/develop/presets", json=balanced).json()
    assert made == {"id": made["id"], "system": False, **body}
    assert client.get(f"{API}/develop/presets").json()["presets"][-1] == made
    assert client.delete(f"{API}/develop/presets/neutral").status_code == 403
    assert client.delete(f"{API}/develop/presets/nope").status_code == 404
    assert client.delete(f"{API}/develop/presets/{made['id']}").json() == {"deleted": made["id"]}
    assert len(client.get(f"{API}/develop/presets").json()["presets"]) == 5
    for bad in (body | {"name": " "}, body | {"kind": "x"}, body | {"recipe": {"wb": [1]}}):
        assert client.post(f"{API}/develop/presets", json=bad).status_code == 422


def test_a_workflow_takes_a_persons_preset_and_refuses_an_unknown_one(
    raw, client, project, tmp_path
):
    body = {"name": "Warm", "kind": "matching", "recipe": Recipe(temperature=0.4).to_dict()}
    mine = client.post(f"{API}/develop/presets", json=body).json()["id"]
    wid = client.post(f"{API}/workflows", json={"name": "Own"}).json()["id"]

    def save(preset):
        step = {"on": True, "settings": {"preset": preset, "look": preset}}
        return client.put(f"{API}/workflows/{wid}", json={"steps": {"develop": step}})

    assert save("nope").status_code == 422
    assert save(mine).status_code == 200
    catalogue = client.get(f"{API}/workflows").json()["catalogue"]
    step = next(s for s in catalogue["steps"] if s["id"] == "develop")
    assert all(s["type"] == "choice" and mine in s["choices"] for s in step["settings"])
    imported(client, project, shots(tmp_path), workflow=wid)
    [group] = groups(client, project)["groups"]
    assert group["preset"] == mine and group["matching"]["temperature"] == 0.0
    assert group["look"]["temperature"] == 0.4
    assert group["look"]["wb"] == group["matching"]["wb"]
    assert group["look"]["exposure"] == group["matching"]["exposure"]


def test_the_full_pass_uploads_matching_renditions_and_records_them(raw, tmp_path):
    fake = FakeServer()
    app = make_app(tmp_path, server_client_factory=fake.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as client:
        pid = client.post(f"{API}/projects", json={"name": "Wreck"}).json()["id"]
        run_id = imported(client, pid, shots(tmp_path, levels=(20, 30)), workflow="uw-dslr")
        app.state.runtime(app.state.store.get(pid)).drain()
        # Intrinsics, so the job has photographs to place.
        project = app.state.store.get(pid)
        with project.db() as conn:
            conn.execute(
                "update photos set record = json_set(record, '$.intrinsics',"
                ' json(\'{"fx":50,"fy":50,"cx":32,"cy":24}\'))'
            )
        matching = groups(client, pid)["groups"][0]["matching"]
        job_id = start(client, pid)
        assert wait_for(client, pid, job_id)["state"] == "done"
        sent = fake.jobs[0]["inputs"]["working_images"]
        expected = renditions.rendition_path(
            project, run_id, "000001.nef", long_side=1600
        ).read_bytes()
        assert jpeg_mean(fake.blobs[sent[0]["sha256"]]) == pytest.approx(jpeg_mean(expected), abs=1)
        assert jpeg_mean(expected) > 40  # from 20: brightened, two stops at most
        sheet = client.get(f"{API}/projects/{pid}/datasheet").json()
        assert sheet["provenance"]["develop"] == {
            run_id: {"key": Recipe.from_dict(matching).key(), "recipe": matching}
        }


def test_an_export_leaves_renditions_out(raw, client, project, app, tmp_path):
    run_id = imported(client, project, shots(tmp_path, levels=(60,)))
    assert client.get(f"{API}/projects/{project}/thumbs/{run_id}/000001.nef").status_code == 200
    data = client.get(f"{API}/projects/{project}/export").content
    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert any(n.endswith("recce/develop.json") for n in names)
    assert not any("renditions" in n for n in names)


def test_concurrent_calls_develop_a_rendition_once(raw, client, project, app, tmp_path):
    run_id = imported(client, project, shots(tmp_path, levels=(60,)))
    app.state.runtime(app.state.store.get(project)).drain()
    store = Project(app.state.store.get(project).path)
    raw.clear()
    got: list[Path] = []
    threads = [
        threading.Thread(
            target=lambda: got.append(
                renditions.rendition_path(store, run_id, "000001.nef", long_side=40)
            )
        )
        for _ in range(8)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(got) == 8 and len(set(got)) == 1 and len(raw) == 1
    assert Image.open(got[0]).size == (40, 30)


def test_a_portrait_jpeg_rendition_keeps_the_originals_orientation(client, project, app, tmp_path):
    folder = tmp_path / "shots"
    folder.mkdir()
    exif = Image.Exif()
    exif[0x0112] = 6
    Image.new("RGB", (60, 40), (90, 90, 90)).save(folder / "p.jpg", "JPEG", exif=exif)
    run_id = imported(client, project, folder)
    assert (
        put(client, project, run_id, {"matching": Recipe(exposure=1).to_dict()}).status_code == 200
    )
    path = renditions.developed_path(app.state.store.get(project), run_id, "000001.jpeg")
    with Image.open(path) as im:
        assert im.size == (60, 40) and im.getexif()[0x0112] == 6


@pytest.mark.skipif(not NEFS.is_dir(), reason="the ETH3D RAW dataset is not on this machine")
def test_a_real_nef_is_imported_and_developed(client, project, app, tmp_path):
    folder = tmp_path / "shots"
    folder.mkdir()
    for name in sorted(p.name for p in NEFS.glob("*.NEF"))[:2]:
        shutil.copy2(NEFS / name, folder / name)
    run_id = imported(client, project, folder, workflow="dslr")
    store = app.state.store.get(project)
    photos = store.photos(run_id)
    assert (photos[0]["width"], photos[0]["height"]) == (6080, 4044)
    assert photos[0]["record"]["intrinsics"]["source"] == "exif_35mm"
    assert store.run(run_id)["header"]["captured"]["from"].startswith("2016-10-30")
    path = renditions.rendition_path(store, run_id, "000001.nef", long_side=1600)
    with Image.open(path) as im:
        assert im.size == (1600, 1064)
    body = {"photo_id": "000001.nef", "recipe": NEUTRAL}
    assert preview(client, project, run_id, body).status_code == 200


def test_a_preset_is_loaded_from_a_lightroom_sidecar_or_a_developed_photograph(client):
    """Import a look: the settings in a sidecar or in an exported photograph become a preset,
    with a report of what was read and what was skipped (owner, 2026-12-24)."""
    xmp = (b'<x:xmpmeta><rdf:Description crs:Exposure2012="+0.50" crs:Contrast2012="+30"'
           b' crs:Clarity2012="+10"/></x:xmpmeta>')  # fmt: skip
    got = client.post(f"{API}/develop/presets/import?kind=look",
                      files={"file": ("Reef_warm.xmp", xmp, "application/xml")})  # fmt: skip
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["preset"]["name"] == "Reef warm" and body["preset"]["kind"] == "look"
    assert not body["preset"]["system"] and body["preset"]["recipe"]["contrast"] == 0.3
    assert body["report"]["read"] == ["Exposure", "Contrast"]
    assert body["report"]["skipped"] == ["Clarity"]
    listed = client.get(f"{API}/develop/presets").json()["presets"]
    assert any(p["id"] == body["preset"]["id"] for p in listed)
    plain = {"file": ("a.jpg", b"\xff\xd8plain", "image/jpeg")}
    refused = client.post(f"{API}/develop/presets/import", files=plain)
    assert refused.status_code == 422 and "XMP" in refused.json()["detail"]


def kelvin_of(wb) -> dict:
    kelvin, tint = develop.wb_to_kelvin(CAM, tuple(wb))
    return {"kelvin": pytest.approx(kelvin, abs=1), "tint": pytest.approx(tint, abs=0.1)}


def test_a_raw_group_shows_its_white_balance_in_kelvin(raw, client, project, tmp_path):
    run_id = imported(client, project, shots(tmp_path))
    [group] = groups(client, project)["groups"]
    level = kelvin_of((2.0, 1.0, 1.5))
    assert group["white_balance"] == level | {"as_shot": level, "look": None}
    look = group["matching"] | {"wb": [2.5, 1.0, 1.2]}
    got = put(client, project, run_id, {"look": look}).json()
    assert got["white_balance"] == level | {"as_shot": level, "look": kelvin_of((2.5, 1.0, 1.2))}
    got = put(client, project, run_id, {"look": look | {"wb": None}}).json()
    assert got["white_balance"]["look"] is None
    put(client, project, run_id, {"look": None})
    mine = group["matching"] | {"wb": [1.5, 1.0, 2.0]}
    got = put(client, project, run_id, {"matching": mine}).json()
    assert got["white_balance"] == kelvin_of((1.5, 1.0, 2.0)) | {"as_shot": level, "look": None}
    reset = client.post(f"{API}/projects/{project}/develop/{run_id}/reset").json()
    assert reset["white_balance"] == level | {"as_shot": level, "look": None}
    # A recipe without a white balance reads the camera's own.
    got = put(client, project, run_id, {"matching": NEUTRAL}).json()
    assert got["white_balance"] == level | {"as_shot": level, "look": None}


def test_a_group_without_a_white_balance_in_kelvin_says_null(
    raw, client, project, tmp_path, monkeypatch
):
    imported(client, project, shots(tmp_path, "jpg", levels=(60,)))
    assert groups(client, project)["groups"][0]["white_balance"] is None

    def none(path):
        raise ValueError("no colour matrix")

    monkeypatch.setattr(develop, "camera_color", none)
    (tmp_path / "raw").mkdir()
    imported(client, project, shots(tmp_path / "raw", levels=(90,)))
    assert [g["white_balance"] for g in groups(client, project)["groups"]] == [None, None]


def balance(client, pid, gid, body):
    return client.post(f"{API}/projects/{pid}/develop/{gid}/white-balance", json=body)


def test_kelvin_and_tint_give_the_multipliers_and_save_nothing(raw, client, project, tmp_path):
    run_id = imported(client, project, shots(tmp_path, levels=(60,)))
    before = groups(client, project)["groups"][0]["matching"]
    got = balance(client, project, run_id, {"kelvin": 5500, "tint": 20})
    assert got.status_code == 200, got.text
    body = got.json()
    assert set(body) == {"wb", "kelvin", "tint"} and body["kelvin"] == 5500 and body["tint"] == 20
    assert body["wb"] == pytest.approx(develop.kelvin_to_wb(CAM, 5500, 20), abs=1e-4)
    assert groups(client, project)["groups"][0]["matching"] == before
    shown = {"photo_id": "000001.nef", "recipe": before | {"wb": body["wb"]}}
    assert preview(client, project, run_id, shown).status_code == 200
    assert balance(client, project, "run-nope", {"kelvin": 5500, "tint": 0}).status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {"kelvin": 1999, "tint": 0},
        {"kelvin": 15001, "tint": 0},
        {"kelvin": 5500, "tint": 151},
        {"kelvin": 5500, "tint": -151},
        {"kelvin": "warm", "tint": 0},
        {"kelvin": 5500},
    ],
)
def test_white_balance_refuses_out_of_range(raw, client, project, tmp_path, body):
    run_id = imported(client, project, shots(tmp_path, levels=(60,)))
    assert balance(client, project, run_id, body).status_code == 422


def pick(client, pid, gid, body):
    return client.post(f"{API}/projects/{pid}/develop/{gid}/pick-neutral", json=body)


def test_white_balance_and_the_picker_refuse_a_reduced_group(client, project, tmp_path):
    run_id = imported(client, project, shots(tmp_path, "jpg", levels=(60,)))
    for got in (
        balance(client, project, run_id, {"kelvin": 5500, "tint": 0}),
        pick(client, project, run_id, {"photo_id": "000001.jpeg", "x": 0.5, "y": 0.5}),
    ):
        assert got.status_code == 422 and "RAW" in got.json()["detail"]


def two_tone(tmp_path):
    """One photograph: a cast grey on the left, black top right, blown out bottom right."""
    folder = tmp_path / "shots"
    folder.mkdir()
    image = Image.new("RGB", (64, 48), (120, 160, 140))
    image.paste((0, 0, 0), (32, 0, 64, 24))
    image.paste((255, 255, 255), (32, 24, 64, 48))
    image.save(folder / "DSC_0.nef", "JPEG", quality=100, subsampling=0)
    return folder


def test_a_picked_neutral_gives_the_multipliers_that_make_it_grey(raw, client, project, tmp_path):
    run_id = imported(client, project, two_tone(tmp_path))
    raw.clear()
    body = {"photo_id": "000001.nef", "x": 0.2, "y": 0.5}
    got = pick(client, project, run_id, body)
    assert got.status_code == 200, got.text
    r, g, b = develop._SRGB_TO_LINEAR16[[120, 160, 140]].astype(float)
    wb = got.json()["wb"]
    assert wb == pytest.approx([g / r, 1.0, g / b], rel=0.02)
    assert {k: got.json()[k] for k in ("kelvin", "tint")} == kelvin_of(wb)
    assert pick(client, project, run_id, body).json() == got.json()
    assert raw == [("000001.nef", "camera", True)]  # read once, then held


@pytest.mark.parametrize(
    "change, status, why",
    [
        ({"x": 0.75, "y": 0.2}, 422, "dark"),
        ({"x": 0.75, "y": 0.8}, 422, "clipped"),
        ({"x": 1.2}, 422, ""),
        ({"y": -0.1}, 422, ""),
        ({"photo_id": "x.nef"}, 404, ""),
    ],
)
def test_the_picker_refuses_what_it_cannot_read(
    raw, client, project, tmp_path, change, status, why
):
    run_id = imported(client, project, two_tone(tmp_path))
    body = {"photo_id": "000001.nef", "x": 0.2, "y": 0.5} | change
    got = pick(client, project, run_id, body)
    assert got.status_code == status and why in str(got.json()["detail"])


@pytest.mark.parametrize(
    "bad",
    [
        {"shadows": 2},
        {"curve": [[0, 0]]},
        {"curve_b": [[1, 1], [0, 0]]},
        {"hsl": {"hue": [0, 0]}},
    ],
)
def test_every_route_with_a_recipe_refuses_bad_new_fields(raw, client, project, tmp_path, bad):
    run_id = imported(client, project, shots(tmp_path, levels=(60,)))
    for got in (
        put(client, project, run_id, {"matching": bad}),
        put(client, project, run_id, {"look": bad}),
        preview(client, project, run_id, {"photo_id": "000001.nef", "recipe": bad}),
        client.post(f"{API}/develop/presets", json={"name": "B", "kind": "look", "recipe": bad}),
    ):
        assert got.status_code == 422 and next(iter(bad)) in got.json()["detail"], got.text


def test_curves_and_hsl_are_saved_and_show_in_the_preview(raw, client, project, tmp_path):
    folder = folder_of(tmp_path, {"DSC_0.nef": jpeg_bytes((60, 60, 180), (64, 48))})
    run_id = imported(client, project, folder)
    mine = plain(
        Recipe(
            curve=((0.0, 0.2), (1.0, 1.0)),
            hsl=develop.HSL(luminance=(0.0,) * 5 + (1.0, 0.0, 0.0)),
            shadows=0.5,
        )
    )
    got = put(client, project, run_id, {"look": mine})
    assert got.status_code == 200 and got.json()["look"] == mine
    body = {"photo_id": "000001.nef"}
    plainly = preview(client, project, run_id, body | {"recipe": NEUTRAL})
    bright = preview(client, project, run_id, body | {"recipe": mine})
    assert jpeg_mean(bright.content) > jpeg_mean(plainly.content) + 20


def test_a_preset_saved_before_curves_still_loads(client, app):
    old = {
        "id": "old-1",
        "name": "Old",
        "kind": "look",
        "recipe": {"recipe": 1, "wb": None, "exposure": 0.5, "grade": [0.0] * 9},
    }
    folder = app.state.catalogs.home / "develop-presets"
    folder.mkdir(parents=True)
    (folder / "old-1.json").write_text(json.dumps(old))
    listed = client.get(f"{API}/develop/presets").json()["presets"][-1]
    assert listed["id"] == "old-1" and listed["recipe"] == plain(Recipe(exposure=0.5))


def test_a_photographs_information_comes_from_its_file(client, project, tmp_path):
    """Image information for the Develop page: size, megapixels, the camera and the exposure
    from EXIF; what a file does not say is left out, never guessed."""
    exif = Image.Exif()
    exif[271], exif[272] = "NIKON CORPORATION", "NIKON D850"
    ifd = exif.get_ifd(0x8769)
    ifd[0x829A], ifd[0x829D], ifd[0x8827] = (1, 125), (28, 10), 400
    ifd[0x920A], ifd[0xA434], ifd[0x9003] = (15, 1), "15mm f/2.8", "2026:03:14 10:20:30"
    folder = tmp_path / "shots"
    folder.mkdir()
    Image.new("RGB", (600, 400), (90, 90, 90)).save(folder / "a.jpg", exif=exif)
    Image.new("RGB", (64, 48), (90, 90, 90)).save(folder / "b.jpg")
    imported(client, project, folder)
    # The dated photograph and the bare one are two capture sessions, so two groups.
    infos = []
    for g in groups(client, project)["groups"]:
        base = f"{API}/projects/{project}/develop/{g['id']}/photos"
        infos.append(client.get(f"{base}/{g['samples'][0]['photo_id']}/info").json())
        assert client.get(f"{base}/nope.jpg/info").status_code == 404
    info, bare = sorted(infos, key=lambda i: -i["width"])
    assert info["width"] == 600 and info["height"] == 400 and info["megapixels"] == 0.24
    assert info["format"] == "JPEG" and info["bytes"] > 0 and not info["raw"]
    assert info["camera"] == "NIKON D850" and info["lens"] == "15mm f/2.8"
    assert info["focal_mm"] == 15 and info["aperture"] == 2.8 and info["iso"] == 400
    assert info["shutter"] == "1/125" and info["taken"] == "2026-03-14T10:20:30"
    assert bare["width"] == 64 and "camera" not in bare and "shutter" not in bare


CREATIVE = ("contrast", "saturation", "red", "dehaze", "temperature", "tint")


def test_an_underwater_workflow_leaves_what_geometry_reads_neutral(raw, client, project, tmp_path):
    imported(client, project, shots(tmp_path), workflow="uw-dslr")
    [group] = groups(client, project)["groups"]
    matching, level = group["matching"], group["level"]
    assert matching == NEUTRAL | {"wb": level["wb"], "exposure": level["exposure"]}
    assert group["look"]["red"] == develop.PRESETS["underwater-lights"].red
    assert group["look"]["dehaze"] == develop.PRESETS["underwater-lights"].dehaze
    assert group["look"]["wb"] == matching["wb"]


def test_choosing_a_preset_makes_a_look_and_leaves_matching(raw, client, project, tmp_path):
    run_id = imported(client, project, shots(tmp_path))
    before = groups(client, project)["groups"][0]["matching"]
    got = put(client, project, run_id, {"preset": "underwater-blue"}).json()
    assert got["matching"] == before and got["look"]["red"] == 1.05
    assert got["look"]["exposure"] == pytest.approx(before["exposure"] + 0.1)
    got = put(client, project, run_id, {"preset": "neutral"}).json()
    assert got["matching"] == before and got["look"] is None


@pytest.mark.parametrize("name", [*CREATIVE, "shadows"])
def test_matching_takes_white_balance_and_exposure_only(raw, client, project, tmp_path, name):
    run_id = imported(client, project, shots(tmp_path))
    before = groups(client, project)["groups"][0]["matching"]
    got = put(client, project, run_id, {"matching": before | {name: 0.2}})
    assert got.status_code == 422 and "look" in got.json()["detail"], got.text
    assert groups(client, project)["groups"][0]["matching"] == before


def test_a_jpeg_groups_white_balance_is_its_temperature_and_tint(client, project, tmp_path):
    run_id = imported(client, project, shots(tmp_path, "jpg", levels=(60,)))
    mine = NEUTRAL | {"temperature": 0.2, "tint": -0.1}
    assert put(client, project, run_id, {"matching": mine}).json()["matching"] == mine


def test_a_stored_creative_matching_recipe_becomes_the_look(raw, client, project, app, tmp_path):
    run_id = imported(client, project, shots(tmp_path, levels=(60,)))
    store = app.state.store.get(project)
    old = plain(develop.PRESETS["underwater-lights"]) | {
        "recipe": 2,
        "wb": [2.0, 1.0, 1.5],
        "exposure": 0.7,
    }
    level = {"wb": [2.0, 1.0, 1.5], "exposure": 0.7}
    entry = {"preset": "underwater-lights", "level": level, "matching": old, "look": None}
    renditions.save_group(store, run_id, entry)
    [group] = groups(client, project)["groups"]
    assert group["matching"] == NEUTRAL | {"wb": [2.0, 1.0, 1.5], "exposure": 0.7}
    assert group["look"] == old | {"recipe": NEUTRAL["recipe"]}
    saved = renditions.load_groups(store)[run_id]
    assert saved["matching"]["red"] == 0.0 and saved["look"]["red"] == 0.45


def test_a_balance_beyond_kelvin_and_tint_says_so_and_is_kept(raw, client, project, tmp_path):
    run_id = imported(client, project, shots(tmp_path))
    before = groups(client, project)["groups"][0]["matching"]
    assert "out_of_range" not in groups(client, project)["groups"][0]["white_balance"]
    strong = before | {"wb": [8.0, 1.0, 1.3]}
    got = put(client, project, run_id, {"matching": strong}).json()
    assert got["white_balance"]["out_of_range"] is True
    assert got["white_balance"]["wb"] == [8.0, 1.0, 1.3]
    assert "out_of_range" not in got["white_balance"]["as_shot"]
    again = put(client, project, run_id, {"matching": got["matching"] | {"exposure": 0.25}})
    assert again.json()["matching"]["wb"] == [8.0, 1.0, 1.3]
    assert groups(client, project)["groups"][0]["matching"]["wb"] == [8.0, 1.0, 1.3]


def test_an_imported_kelvin_is_resolved_through_the_groups_camera(raw, client, project, tmp_path):
    xmp = (b'<x:xmpmeta><rdf:Description crs:WhiteBalance="Custom" crs:Temperature="3200"'
           b' crs:Tint="+5"/></x:xmpmeta>')  # fmt: skip
    made = client.post(
        f"{API}/develop/presets/import", files={"file": ("T.xmp", xmp, "application/xml")}
    ).json()["preset"]
    assert made["recipe"]["light"] == [3200.0, 5.0]
    run_id = imported(client, project, shots(tmp_path))
    before = groups(client, project)["groups"][0]["matching"]
    got = put(client, project, run_id, {"preset": made["id"]}).json()
    assert got["matching"] == before and got["look"]["light"] is None
    assert got["look"]["wb"] == pytest.approx(develop.kelvin_to_wb(CAM, 3200, 5), abs=1e-4)


def test_a_preview_with_red_reads_the_camera_data_with_it(raw, client, project, tmp_path):
    run_id = imported(client, project, shots(tmp_path, levels=(60,)))
    saved = groups(client, project)["groups"][0]["matching"]
    raw.clear()
    body = {"photo_id": "000001.nef", "recipe": saved | {"red": 1.0}}
    assert preview(client, project, run_id, body).status_code == 200
    assert preview(client, project, run_id, body | {"recipe": saved}).status_code == 200
    assert [c[3:] for c in raw] == [(1.0,), ()]
