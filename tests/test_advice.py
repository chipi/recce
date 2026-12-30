"""Advice for the next capture (recon.advice)."""

import pytest

from recon import advice

# A preview that grew a surface: what the photographs covered was measured.
MEASURED = {"surface": {"version": 1}}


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
    flat = advice.advise({"cameras": [_cam(i) for i in range(20)]} | MEASURED, {"gaps": []})
    assert [i["id"] for i in flat["items"]] == ["height"]
    varied = advice.advise(
        {"cameras": [_cam(i, z=0.4 + i * 0.08) for i in range(20)]} | MEASURED, {"gaps": []}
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


def _cams(n=20):
    return [_cam(i, z=0.4 + i * 0.08) for i in range(n)]


def _open(**counts):
    return [{"kind": k, "status": {"state": "open"}} for k, n in counts.items() for _ in range(n)]


def test_nothing_measured_is_never_called_covered():
    empty = advice.advise({}, {})
    assert empty["summary"] == "Coverage was not measured for this capture."
    photos = {"cameras": _cams(9), "held": [{"photo_id": "000030.heic", "reason": "blur"}]}
    out = advice.advise(photos, {"gaps": []})
    assert out["summary"] == (
        "Coverage was not measured for this capture. The preview placed 9 of 10 photos."
    )


def test_an_open_place_is_never_called_covered_and_every_kind_counts():
    gaps = {"gaps": _open(not_seen=5, few_photos=4, far=4, grazing=5, no_depth=5)}
    out = advice.advise({"cameras": _cams()} | MEASURED, gaps)
    assert out["items"] == []
    assert out["summary"] == (
        "23 places still need photos: 5 with a hidden side, 5 seen only from the side and"
        " 5 shiny or dark."
    )
    one = advice.advise({"cameras": _cams()} | MEASURED, {"gaps": _open(grazing=1)})
    assert one["summary"] == "1 place still needs photos: 1 seen only from the side."


def test_a_closed_gap_is_no_open_place():
    gaps = {"gaps": [{"kind": "not_seen", "status": {"state": "closed"}}]}
    out = advice.advise({"cameras": _cams()} | MEASURED, gaps)
    assert out["summary"].startswith("Nothing to change")


def test_left_out_photographs_and_too_few_are_not_covered():
    left = {"gaps": _open(photo_not_joined=2)}
    out = advice.advise({"cameras": _cams()} | MEASURED, left)
    assert out["summary"] == "2 photos are left out."
    few = {"gaps": [{"kind": "few_photos", "scope": "reconstruction"}]}
    out = advice.advise({"cameras": _cams(2)} | MEASURED, few)
    assert out["summary"] == "Too few photos to say what is missing."


@pytest.mark.parametrize("kind", advice.KINDS)
def test_parallel_views_lead_the_advice(kind):
    sheet = {"focal": {"state": "undetermined"}}
    gaps = {"gaps": [], "left_out": {"not_seen": 40}}
    out = advice.advise({"cameras": _cams()} | MEASURED, gaps, kind, datasheet=sheet)
    first = out["items"][0]
    assert first["id"] == "tilt" and first["priority"] == 0 and len(first["short"]) <= 34
    assert "20 to 30 degrees" in first["title"] + first["do"]
    assert first["why"] == "Shot straight on only, heights and depths can come out badly wrong."


@pytest.mark.parametrize("sheet", [None, {}, {"focal": None}, {"focal": "undetermined"},
                                   {"focal": {"state": "determined"}}])  # fmt: skip
def test_without_that_field_there_is_no_tilt_advice(sheet):
    out = advice.advise({"cameras": _cams()}, {"gaps": []}, datasheet=sheet)
    assert [i["id"] for i in out["items"]] == []


def test_the_workflows_mode_wins_over_a_guess_and_a_choice_over_both():
    snap = {"cameras": _cams()}
    assert advice.advise(snap, {}, mode="diver")["kind"] == "diver"
    assert advice.advise(snap, {}, "drone", mode="diver")["kind"] == "drone"
    assert advice.advise(snap, {})["kind"] == "phone"


def test_the_words_of_a_finding_and_of_a_place_are_public():
    short, title, do, why = advice.words("tilt")
    assert "tilt" in title.lower() and do and why and short
    words = advice.place_words()
    words.clear()  # a copy: the advice keeps its own
    assert advice.place_words()["not_seen"] == "with a hidden side"


def test_beside_a_full_pass_the_preview_does_not_say_that_nothing_is_left():
    snapshot = {"cameras": _cams()} | MEASURED
    out = advice.advise(snapshot, {"gaps": []}, datasheet={"kind": "full"})
    assert out["summary"] == "The preview has no open place."
