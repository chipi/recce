"""What the live preview found decides which lens type `auto` tries first for a camera that only
its maker's name makes a fisheye (ADR-0021). Synthetic scenes (survey_scene); where a lens has to
fail, the mapping is stood in for."""

import json

import pycolmap
import pytest
import survey_scene as ss
from PIL import Image
from test_lens_retry import Stand, _build, _set

from recon import sfm
from recon.stages import datasheet, sfm_colmap

# The twelve photographs of `ss.grid`, as a preview that placed eleven as a normal lens says it.
PLACED = {"placed": 11, "photos": 12, "model": "SIMPLE_RADIAL", "focal_share": 0.7}


def _extracted(tmp_path, images, preview, lens="auto", camera_model=None):
    groups = sfm._camera_groups(images, tmp_path / "images")
    sfm._extract_groups(
        tmp_path / "database.db", tmp_path / "images", groups, sfm._extraction(200, 2, 500),
        pycolmap.Device.cpu, camera_model, None, lens, preview=preview,
    )  # fmt: skip
    db = pycolmap.Database.open(tmp_path / "database.db")
    try:
        (camera,) = db.read_all_cameras()
    finally:
        db.close()
    return groups[0]["chosen_by"], camera


def test_a_preview_that_placed_most_as_a_normal_lens_goes_first(tmp_path, monkeypatch):
    stand = Stand(monkeypatch, failing=("fisheye",))

    got = _build(tmp_path, _set(tmp_path), port="unknown", preview=PLACED)

    assert stand.tried == ["normal"]
    (camera,) = got["cameras"]
    assert camera["model"] == "OPENCV" and camera["chosen_by"] == "live preview"
    assert got["preview"] == PLACED | {"order_changed": "GoPro HERO10 Black"}
    (line,) = [x for x in datasheet._lens_limits(got, {}, False) if "live preview" in x]
    assert "11 of 12" in line and "GoPro HERO10 Black" in line and "normal lens first" in line


def test_the_fisheye_stays_the_second_candidate(tmp_path, monkeypatch):
    stand = Stand(monkeypatch, failing=("normal",))

    got = _build(tmp_path, _set(tmp_path), port="unknown", preview=PLACED)

    assert stand.tried == ["normal", "fisheye"] and stand.matched == 1
    assert got["lens"]["first_chosen_by"] == "live preview"
    assert got["cameras"][0]["model"] == "OPENCV_FISHEYE"
    lines = [x for x in datasheet._lens_limits(got, {}, False) if "fisheye" in x]
    (line,) = lines
    assert "live preview" in line and "placed them as a fisheye" in line
    assert "focal length" not in line


def test_both_failing_after_a_preview_says_what_was_tried(tmp_path, monkeypatch):
    stand = Stand(monkeypatch, failing=("normal", "fisheye"))

    with pytest.raises(ValueError, match="no model") as raised:
        _build(tmp_path, _set(tmp_path), port="unknown", preview=PLACED)

    said = str(raised.value)
    assert stand.tried == ["normal", "fisheye"]
    assert "as the live preview did, and as a fisheye" in said and len(said) <= 440
    assert "no focal length" not in said


@pytest.mark.parametrize(
    "preview",
    [
        None,
        PLACED | {"placed": 7},  # under 65% of the pass's photographs
        PLACED | {"model": "OPENCV_FISHEYE"},
    ],
    ids=["none", "placed-few", "fisheye"],
)
def test_without_the_evidence_the_makers_name_decides(tmp_path, preview):
    chosen_by, camera = _extracted(tmp_path, _set(tmp_path), preview)

    assert chosen_by == "camera maker" and camera.model.name == "OPENCV_FISHEYE"


def test_a_handful_placed_is_no_evidence(tmp_path):
    preview = PLACED | {"placed": 5, "photos": 5}

    chosen_by, _ = _extracted(tmp_path, _set(tmp_path)[:5], preview)

    assert chosen_by == "camera maker"


def test_photographs_of_other_cameras_are_not_counted_for_the_guessed_one():
    def groups(guessed, others):
        return [
            {"meta": {"make": "GoPro"}, "names": [f"g{i}" for i in range(guessed)]},
            {"meta": {"make": "SONY"}, "names": [f"s{i}" for i in range(others)]},
        ]

    said = PLACED | {"placed": 30}

    # All thirty placed may be the Sony's.
    assert not sfm._preview_says_normal(groups(10, 30), said)
    assert sfm._preview_says_normal(groups(30, 2), said)


@pytest.mark.parametrize(
    ("lens", "camera_model", "lens_name", "chosen_by"),
    [
        ("fisheye", None, None, "lens setting"),
        ("normal", None, None, "lens setting"),
        ("auto", "OPENCV_FISHEYE", None, "camera model setting"),
        ("auto", None, "Fisheye 3mm", "lens name"),
    ],
)
def test_the_evidence_overrides_nothing_a_person_or_a_lens_name_said(
    tmp_path, lens, camera_model, lens_name, chosen_by
):
    images = _set(tmp_path, lens=lens_name)

    said, camera = _extracted(tmp_path, images, PLACED, lens, camera_model)

    assert said == chosen_by
    assert ("FISHEYE" in camera.model.name) is (lens != "normal")


def test_the_previews_focal_length_is_not_taken(tmp_path):
    images = _set(tmp_path)

    _, camera = _extracted(tmp_path, images, PLACED | {"focal_share": 3.0})

    assert camera.mean_focal_length() == pytest.approx(ss.FOCAL, rel=0.05)


@pytest.mark.parametrize(
    ("registered", "warned"), [(2, True), (111, True), (112, False), (228, False)]
)
def test_far_fewer_placed_than_the_preview_is_warned_of(registered, warned):
    result = {"warning": "226 of 228 photographs were not placed"}

    sfm_colmap._compare_preview(result, PLACED | {"placed": 223, "photos": 228}, registered)

    assert ("live preview placed 223" in result["warning"]) is warned
    assert result["warning"].startswith("226 of 228 photographs were not placed")


def test_a_pass_without_a_warning_gets_the_previews_alone():
    result = {}

    sfm_colmap._compare_preview(result, PLACED, 3)

    assert result["warning"] == "The live preview placed 11 photographs, and this pass only 3."


@pytest.mark.parametrize(
    ("said", "taken"),
    [
        (PLACED, PLACED),
        (PLACED | {"placed": "many"}, None),
        (PLACED | {"model": 3}, None),
        (None, None),
        ("placed", None),
    ],
)
def test_the_stage_takes_the_evidence_from_its_document(tmp_path, monkeypatch, said, taken):
    images = ss.grid(tmp_path, 0.45)
    document = tmp_path / "preview.json"
    document.write_text(json.dumps({"working": {"depth": False}, "evidence": said}))
    inputs = {"preview": document} | {f"image/r/{p.name}": p for p in images}
    seen = {}

    def built(images, names, workdir, **kw):
        seen.update(kw)
        raise ValueError("enough")

    monkeypatch.setattr(sfm_colmap, "_from_images", built)

    with pytest.raises(ValueError, match="enough"):
        sfm_colmap.run(inputs, {}, tmp_path)

    assert seen["preview"] == taken


@pytest.mark.parametrize(
    "share", [None, "0.7", True, 0, -1, float("inf"), float("nan"), 1e9, [0.7]]
)
def test_the_evidence_is_only_what_the_stage_reads(share):
    said = PLACED | {"focal_share": share, "junk": "x" * 1000}

    assert sfm_colmap._evidence({"evidence": said}) == {
        k: PLACED[k] for k in ("placed", "photos", "model")
    }


def test_extra_keys_of_the_evidence_are_dropped():
    assert sfm_colmap._evidence({"evidence": PLACED | {"junk": {"a": 1}}}) == PLACED


def _stats_of(tmp_path, monkeypatch, document: dict) -> dict:
    """The stats of a solve given `document`, with the solving itself left out."""
    images = ss.grid(tmp_path, 0.45)
    path = tmp_path / "preview.json"
    path.write_text(json.dumps({"working": {"depth": False}} | document))
    inputs = {"preview": path} | {f"image/r/{p.name}": p for p in images}

    def built(images, names, workdir, **kw):
        folder = workdir / "model" / "undistorted" / "images"
        folder.mkdir(parents=True)
        Image.new("RGB", (8, 8)).save(folder / "000000.jpg")
        return {"images": 3, "registered": 3, "photos": len(images), "models": []}

    monkeypatch.setattr(sfm_colmap, "_from_images", built)
    monkeypatch.setattr(sfm_colmap, "_measures", lambda *a: {})
    monkeypatch.setattr(sfm_colmap, "_cameras_document", lambda *a: {})
    return json.loads(sfm_colmap.run(inputs, {}, tmp_path)["sfm_stats"].read_text())


def test_the_stats_say_that_no_evidence_was_sent_and_why(tmp_path, monkeypatch):
    note = {"sent": False, "why": "preview rebuilding"}

    stats = _stats_of(tmp_path, monkeypatch, {"preview": note | {"junk": 1}})

    assert stats["preview"] == note


@pytest.mark.parametrize("note", [None, "no", {"sent": True, "why": "x"}, {"sent": False}])
def test_a_note_that_is_not_whole_is_not_passed_on(tmp_path, monkeypatch, note):
    assert "preview" not in _stats_of(tmp_path, monkeypatch, {"preview": note})
