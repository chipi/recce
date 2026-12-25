"""Advice for the next capture (recon.advice)."""

from recon import advice


def _cam(i, z=1.2, depth=1.0):
    return {"photo_id": f"{i:06d}.heic", "run_id": "r", "placed_by": "device", "depth_m": depth,
            "position": {"x": i * 0.1, "y": 0.0, "z": z}}  # fmt: skip


def test_a_run_of_unmatched_frames_comes_first_in_the_capture_kinds_words():
    cams = [_cam(i, z=1.0 + (i % 5) * 0.3) for i in range(1, 41)]
    held = [{"photo_id": f"{i:06d}.heic", "reason": "no_pairs_matched"} for i in (10, 11, 12, 30)]
    out = advice.advise({"cameras": cams, "held": held}, {"gaps": []})
    first = out["items"][0]
    assert out["kind"] == "phone" and first["id"] == "unmatched"
    assert "10 to 12" in first["title"] and "30" not in first["title"]  # a lone frame is no run
    diver = advice.advise({"cameras": cams, "held": held}, {"gaps": []}, kind="diver")
    assert "strobes" in diver["items"][0]["do"]


def test_one_height_is_noticed_and_a_varied_walk_is_not():
    flat = advice.advise({"cameras": [_cam(i) for i in range(20)]}, {"gaps": []})
    assert [i["id"] for i in flat["items"]] == ["height"]
    varied = advice.advise(
        {"cameras": [_cam(i, z=0.4 + i * 0.08) for i in range(20)]}, {"gaps": []}
    )
    assert varied["items"] == [] and varied["summary"].startswith("Nothing to change")


def test_gaps_left_out_of_the_list_still_count():
    cams = [_cam(i, z=0.4 + i * 0.08) for i in range(20)]
    gaps = {"gaps": [{"kind": "not_seen"}], "left_out": {"not_seen": 40, "far": 2}}
    out = advice.advise({"cameras": cams}, gaps, kind="drone")
    assert [i["id"] for i in out["items"]] == ["edges"]
    item = out["items"][0]
    assert item["title"].startswith("Fly wider: 41 places") and "Fly a line" in item["do"]


def test_without_depth_it_is_a_camera_and_tracking_advice_is_left_out():
    cams = [_cam(i, z=0.4 + i * 0.08, depth=None) for i in range(1, 41)]
    held = [{"photo_id": f"{i:06d}.heic", "reason": "disagrees_with_device"} for i in range(1, 6)]
    out = advice.advise({"cameras": cams, "held": held}, {"gaps": []})
    assert out["kind"] == "camera" and out["items"] == []
