"""sfm/colmap's memory: what the stage declares, how many threads it takes, who may lease it
(a full pass at 3200 px was OOM-killed twice on a 24 GB node, 2026-12-24)."""

import io
import json

import pycolmap
import pytest
import scene
from PIL import Image

from recon import sfm
from recon.preview import compute
from recon.stages import STAGES, memory, sfm_colmap

B = "/server/v1"


@pytest.fixture
def configured(monkeypatch):
    """A node set to 16 threads, as the X3."""
    monkeypatch.setattr(compute, "_current", compute.Compute(threads=16, gpu=False))


def _photos(tmp_path, size, n=3):
    Image.new("RGB", size, (90, 120, 150)).save(tmp_path / "photo.jpg")
    preview = tmp_path / "preview"
    preview.write_text(json.dumps({"working": {"long_side": max(size), "depth": False}}))
    images = {f"image/r/{i}": tmp_path / "photo.jpg" for i in range(n)}
    return {"preview": preview, **images}


def _run_sfm(tmp_path, monkeypatch, size, cap_gb):
    seen: dict = {}

    def build_from_images(images, out, **kw):
        seen.update(kw)
        (out / "undistorted" / "images").mkdir(parents=True)
        Image.new("RGB", (64, 48)).save(out / "undistorted" / "images" / "0.jpg")
        (out / "undistorted" / "sparse").mkdir()
        pycolmap.Reconstruction().write(out / "undistorted" / "sparse")
        return {"images": len(images)}

    monkeypatch.setattr(sfm, "build_from_images", build_from_images)
    monkeypatch.setenv("RECCE_MAX_MEMORY_GB", str(cap_gb))
    monkeypatch.setattr(sfm_colmap, "total_memory_gb", lambda: 64.0)
    inputs = _photos(tmp_path, size)
    (tmp_path / "out").mkdir()
    STAGES["sfm/colmap"].fn(inputs, {}, tmp_path / "out")
    return seen


def test_sfm_takes_only_the_threads_the_memory_allows(tmp_path, monkeypatch, configured):
    seen = _run_sfm(tmp_path, monkeypatch, (3200, 2400), 24)
    threads = seen["extract_threads"]
    assert 1 <= threads < 16 and seen["max_image_size"] == 3200
    # Measured: 2.29 GB per extraction thread at this size.
    assert threads * 2.29 < 0.85 * 24
    assert seen["threads"] == 16  # what extraction holds does not slow the rest


def test_sfm_keeps_the_configured_threads_where_they_fit(tmp_path, monkeypatch, configured):
    seen = _run_sfm(tmp_path, monkeypatch, (1600, 1200), 24)
    assert seen["threads"] == seen["extract_threads"] == 16
    assert seen["max_image_size"] == 1600


def test_sfm_fails_at_once_when_one_thread_does_not_fit(tmp_path, monkeypatch, configured):
    with pytest.raises(memory.StageMemoryError, match=r"working size of \d+ px or less"):
        _run_sfm(tmp_path, monkeypatch, (3200, 2400), 3)


def _jpeg_blob(server, size):
    buf = io.BytesIO()
    Image.new("RGB", size, (90, 120, 150)).save(buf, "JPEG")
    return scene.put(server, buf.getvalue())


def _sfm_node(server, memory_gb):
    stages = ["sfm/colmap", "mesh/openmvs", "datasheet/full"]
    return server.post(
        f"{B}/agents/register",
        json={
            "name": f"gb{memory_gb}",
            "stages": stages,
            "versions": {s: STAGES[s].version for s in stages},
            "backends": ["cpu"],
            "memory_gb": memory_gb,
        },
    ).json()["agent_id"]


def test_the_lease_refuses_a_node_that_cannot_hold_one_thread(server):
    small = _sfm_node(server, 3)
    image = _jpeg_blob(server, (3200, 2400))
    photos = [{"photo_id": f"{i:06d}.jpg", "sha256": image} for i in range(4)]
    body = {"kind": "full_pass", "recipe": "e2e-1", "inputs": {"working_images": photos}}
    job = server.post(f"{B}/jobs", json=body).json()["job_id"]

    assert server.post(f"{B}/tasks/lease", json={"agent_id": small}).status_code == 204
    stage = server.get(f"{B}/jobs/{job}").json()["stages"][0]
    assert stage["state"] == "waiting for a node"
    assert "3200 px" in stage["reason"] and "GB" in stage["reason"] and "gb3" in stage["reason"]

    big = _sfm_node(server, 8)
    assert server.post(f"{B}/tasks/lease", json={"agent_id": big}).json()["stage"] == "sfm/colmap"


def test_area_bound_stages_need_more_at_a_larger_working_size():
    for name in ("mesh/textured", "mesh/openmvs", "sfm/colmap"):
        stage = STAGES[name]
        assert stage.memory_gb(100, 3200) > stage.memory_gb(100, 1600), name
    splat = STAGES["splat/brush"]
    assert splat.memory_gb(100, 3200, {"splat_resolution": 3200}) > splat.memory_gb(100, 3200)


def test_guided_matching_takes_only_the_threads_its_keypoints_allow():
    """Guided matching peaked at 13.3 GB on 8 threads for one kitchen, against 0.8 GB unguided."""
    from recon.stages import memory

    rich = [19_800, 19_700, 12_900, 12_700, *[4_000] * 145]
    # The largest pair alone is 6.6 GB; a 24 GB node holds four threads, a 64 GB one eight.
    assert memory.guided_threads(24, rich, 8) == 4
    assert memory.guided_threads(64, rich, 8) == 8
    assert memory.guided_threads(10, rich, 8) == 1
    assert memory.guided_threads(8, rich, 8) == 0
    assert memory.guided_threads(10, [8_000] * 149, 8) == 7
