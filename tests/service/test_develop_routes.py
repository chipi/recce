"""The develop step in the Studio: RAW in, group recipes, renditions, presets and the panel's
routes. RAW files here are JPEG bytes under a RAW name, with rawpy's part replaced; one test reads
a real NEF when the dataset is on the machine."""

import io
import json
import os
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


@pytest.fixture
def raw(monkeypatch):
    """Files named .nef read as JPEG, with a camera white balance of (2, 1, 1.5); the calls of
    `develop.linear` for them are listed."""
    calls: list[tuple] = []
    real = develop.linear

    def linear(path, wb=None, half=False, upright=True):
        if not develop.is_raw(path):
            return real(path, wb, half, upright)
        calls.append((path.name, wb, half))
        with Image.open(path) as im:
            return develop._SRGB_TO_LINEAR16[np.asarray(im.convert("RGB"))]

    def size(path):
        with Image.open(path) as im:
            return im.size

    def luminance(path):
        with Image.open(path) as im:
            return float(np.asarray(im.convert("L")).mean()) / 255.0

    monkeypatch.setattr(develop, "linear", linear)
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
    run_id = resp.json()["run_id"]
    settle(client, pid, run_id)
    return run_id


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
    from recon.service.importing import list_sources

    card = tmp_path / "mnt" / "CARD" / "DCIM" / "100NIKON"
    card.mkdir(parents=True)
    (card / "a.NEF").write_bytes(b"x")
    assert list_sources([tmp_path / "mnt"])[0]["photographs"] == 1


def test_a_raw_group_gets_one_white_balance_from_its_workflow(raw, client, project, app, tmp_path):
    run_id = imported(client, project, shots(tmp_path), workflow="uw-dslr")
    [group] = groups(client, project)["groups"]
    assert group["id"] == run_id and group["preset"] == "underwater-lights"
    assert group["matching"]["wb"] == [2.0, 1.0, 1.5]
    assert group["matching"]["red"] == develop.PRESETS["underwater-lights"].red
    assert group["matching"]["exposure"] != develop.PRESETS["underwater-lights"].exposure
    assert group["look"] is None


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
        "samples", "renditions",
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
    mine = plain(Recipe(wb=(1.5, 1.0, 1.25), exposure=0.5))
    got = put(client, project, run_id, {"preset": "daylight", "matching": mine}).json()
    assert got["preset"] == "daylight" and got["matching"] == mine
    look = plain(Recipe(saturation=0.3))
    assert put(client, project, run_id, {"look": look}).json()["look"] == look
    kept = put(client, project, run_id, {"matching": mine}).json()
    assert kept["look"] == look and kept["preset"] == "daylight"
    assert put(client, project, run_id, {"look": None}).json()["look"] is None


def test_a_raw_group_carries_its_level_and_reset_is_preset_plus_level(
    raw, client, project, app, tmp_path
):
    run_id = imported(client, project, shots(tmp_path), workflow="uw-dslr")
    [group] = groups(client, project)["groups"]
    level, preset = group["level"], develop.PRESETS["underwater-lights"]
    assert set(level) == {"wb", "exposure"} and level["wb"] == [2.0, 1.0, 1.5]
    assert level["exposure"] == pytest.approx(group["matching"]["exposure"] - preset.exposure)
    saved = json.loads((app.state.store.get(project).recce_dir / "develop.json").read_text())
    assert saved["groups"][run_id]["level"] == level
    raw.clear()
    put(client, project, run_id, {"preset": "daylight", "matching": NEUTRAL})
    got = client.post(f"{API}/projects/{project}/develop/{run_id}/reset").json()
    assert got["level"] == level and got["preset"] == "daylight"
    daylight = plain(develop.PRESETS["daylight"])
    assert got["matching"] == {
        **daylight,
        "wb": level["wb"],
        "exposure": pytest.approx(daylight["exposure"] + level["exposure"]),
    }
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


def test_reset_brings_the_workflows_look_back(raw, client, project, tmp_path):
    run_id = imported(client, project, shots(tmp_path), workflow="uw-dslr")
    first = groups(client, project)["groups"][0]
    put(client, project, run_id, {"matching": NEUTRAL, "look": NEUTRAL})
    got = client.post(f"{API}/projects/{project}/develop/{run_id}/reset").json()
    assert got["matching"] == first["matching"] and got["look"] is None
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
    assert all(p["system"] and p["kind"] == "matching" for p in got)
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
    assert group["preset"] == mine and group["matching"]["temperature"] == 0.4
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
        assert jpeg_mean(expected) > 60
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
        (folder / name).symlink_to(NEFS / name)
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
