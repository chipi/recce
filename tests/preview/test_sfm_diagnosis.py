"""A solve that places no photograph, or a handful, says which of the two it was: the photographs
did not match, or they matched and the cameras could not be placed. Matching databases built by
hand; extraction, matching and mapping are stood in for."""

import json

import numpy as np
import pycolmap
import pytest
from PIL import ExifTags, Image

from recon import sfm
from recon.agent import housekeeping
from recon.stages import STAGES

CONFIG = pycolmap.TwoViewGeometryConfiguration
PHOTOS = 8
PAIRS = PHOTOS * (PHOTOS - 1) // 2
OLD = "no model: the photographs did not match each other"


def _database(path, inliers: dict, prior: bool = True) -> None:
    """`inliers`: (i, j) -> (verified matches, two-view configuration)."""
    db = pycolmap.Database.open(path)
    camera = pycolmap.Camera.create_from_model_name(1, "OPENCV_FISHEYE", 1234.0, 4000, 3000)
    camera.has_prior_focal_length = prior
    camera_id = db.write_camera(camera)
    ids = []
    for i in range(PHOTOS):
        image_id = db.write_image(pycolmap.Image(name=f"{i:06d}.jpg", camera_id=camera_id))
        db.write_keypoints(image_id, np.zeros((500 + 100 * i, 2), np.float32))
        ids.append(image_id)
    for (i, j), (count, config) in inliers.items():
        geometry = pycolmap.TwoViewGeometry()
        geometry.config = config
        geometry.inlier_matches = np.tile(np.arange(count, dtype=np.uint32)[:, None], (1, 2))
        db.write_two_view_geometry(ids[i], ids[j], geometry)
    db.close()


def _every_pair(count: int, config) -> dict:
    return {(i, j): (count, config) for i in range(PHOTOS) for j in range(i + 1, PHOTOS)}


def _fail(tmp_path, monkeypatch, inliers: dict, prior: bool = True, makers=(), **kw) -> str:
    def extract(db_path, *args):
        _database(db_path, inliers, prior)
        return {}, {}

    monkeypatch.setattr(sfm, "_extract_groups", extract)
    monkeypatch.setattr(sfm, "_match", lambda *a: {"strategy": "exhaustive", "pairs": PAIRS})
    monkeypatch.setattr(
        sfm.sfm_checks, "turning_pairs", lambda *a: {"turning": set(), "moving": set()}
    )
    monkeypatch.setattr(pycolmap, "incremental_mapping", lambda *a, **k: {})
    exif = Image.Exif()  # a stated focal length: no other lens type is tried
    exif[ExifTags.IFD.Exif] = {ExifTags.Base.FocalLengthIn35mmFilm: 24}
    files = []
    for i, maker in enumerate(makers or (None,)):
        if maker:
            exif[ExifTags.Base.Make] = maker
        files.append(tmp_path / f"{i}.jpg")
        Image.new("RGB", (64, 48)).save(files[-1], exif=exif)
    with pytest.raises(ValueError, match=r"^no model") as raised:
        sfm.build_from_images((files * PHOTOS)[:PHOTOS], tmp_path / "model", **kw)
    return str(raised.value)


def test_no_verified_pair_is_photographs_that_did_not_match(tmp_path, monkeypatch):
    said = _fail(tmp_path, monkeypatch, {})

    assert said.startswith(f"{OLD} (0 of {PAIRS} pairs tried were verified).")
    assert "overlap" in said


def test_a_few_verified_pairs_are_too_few_and_counted(tmp_path, monkeypatch):
    said = _fail(tmp_path, monkeypatch, {(0, 1): (20, CONFIG.CALIBRATED)})

    assert said.startswith(
        f"no model: too few photographs matched each other (1 of {PAIRS} pairs tried were"
        " verified, median 20 inliers)."
    )
    assert OLD not in said


def test_matched_photographs_and_no_model_are_cameras_not_placed(tmp_path, monkeypatch):
    said = _fail(tmp_path, monkeypatch, _every_pair(150, CONFIG.CALIBRATED))

    assert said.startswith(
        f"no model: the photographs match each other ({PAIRS} of {PAIRS} pairs, best 150 matches),"
        " but the cameras could not be placed."
    )
    assert OLD not in said and "likely cause" not in said
    assert "OPENCV_FISHEYE" in said and "1234 px" in said


def test_mostly_uncalibrated_pairs_blame_the_lens_and_name_what_to_set(tmp_path, monkeypatch):
    inliers = _every_pair(150, CONFIG.UNCALIBRATED) | {(0, 1): (900, CONFIG.CALIBRATED)}

    said = _fail(tmp_path, monkeypatch, inliers, port="unknown", lens="fisheye")

    shown = said.split(" Counts:")[0]
    assert f"{PAIRS - 1} of {PAIRS}" in shown and "likely cause" in shown
    assert "OPENCV_FISHEYE" in shown and "1234 px" in shown and "4000 px" in shown
    assert "Housing port (now: unknown)" in shown and "Try Lens: normal (now: fisheye)." in shown
    assert "Treated as a fisheye" not in shown
    assert "calibration" not in shown  # there is no such setting
    assert len(said) <= 440  # with the node's note, what the Studio keeps
    assert "\n" not in said


def test_cameras_not_placed_as_one_lens_type_name_the_other_to_try(tmp_path, monkeypatch):
    said = _fail(tmp_path, monkeypatch, _every_pair(150, CONFIG.CALIBRATED), lens="fisheye")

    assert "Try Lens: normal (now: fisheye)." in said


def test_a_set_camera_model_is_named_instead_of_the_lens_it_overrides(tmp_path, monkeypatch):
    said = _fail(
        tmp_path, monkeypatch, _every_pair(150, CONFIG.CALIBRATED), camera_model="OPENCV_FISHEYE"
    )

    assert "Try Camera model: not set (now: OPENCV_FISHEYE)." in said
    assert "Try Lens" not in said


@pytest.mark.parametrize("lens", ["normal", "fisheye"])
def test_an_explicit_lens_over_different_cameras_names_auto(tmp_path, monkeypatch, lens):
    said = _fail(
        tmp_path, monkeypatch, _every_pair(150, CONFIG.CALIBRATED), lens=lens,
        makers=("GoPro", "Nikon"),
    )  # fmt: skip

    assert f"Try Lens: auto (now: {lens}), to choose per camera." in said


def test_one_camera_under_an_explicit_lens_still_names_the_other_type(tmp_path, monkeypatch):
    said = _fail(
        tmp_path, monkeypatch, _every_pair(150, CONFIG.CALIBRATED), lens="fisheye",
        makers=("Nikon", "Nikon"),
    )  # fmt: skip

    assert "Try Lens: normal (now: fisheye)." in said


@pytest.mark.parametrize("placed", [None, 3])
@pytest.mark.parametrize("uncalibrated", [25000, 0])
@pytest.mark.parametrize(
    "extra", [{"camera_model": "SIMPLE_RADIAL_FISHEYE"}, {"lens": "fisheye", "differ": True}]
)
def test_the_advice_is_said_within_the_length_the_studio_shows(placed, uncalibrated, extra):
    camera = {"model": "SIMPLE_RADIAL_FISHEYE", "params": [12345.6], "width": 8000, "height": 6000,
              "prior_focal": True, "images": 2280}  # fmt: skip
    found = {
        "photos": 2280, "pairs": 258780, "verified": 123070, "verified_at_least": {"100": 118090},
        "calibrated": 3740, "uncalibrated": uncalibrated, "best_inliers": 84860,
        "photos_with_a_partner": 2280, "keypoints": {"median": 7900}, "cameras": [camera],
        "models": [3, 2], "port": "unknown", "lens": "auto", "guessed": None,
    } | extra  # fmt: skip

    text = sfm.sfm_diagnosis.sentence_and_counts(found, placed)

    assert len(text) <= sfm.sfm_diagnosis.SHOWN_CHARS - sfm.sfm_diagnosis.NOTE_CHARS
    assert ("Try Camera model: not set" if "camera_model" in extra else "Try Lens: auto") in text


def test_without_a_focal_length_the_uncalibrated_share_is_no_evidence(tmp_path, monkeypatch):
    said = _fail(tmp_path, monkeypatch, _every_pair(150, CONFIG.UNCALIBRATED), prior=False)

    assert "likely cause" not in said and "may be the cause" in said


def test_the_failure_carries_the_useful_counts_and_keeps_the_database(tmp_path, monkeypatch):
    inliers = _every_pair(150, CONFIG.UNCALIBRATED) | {(0, 1): (20, CONFIG.CALIBRATED)}

    said = _fail(tmp_path, monkeypatch, inliers)

    assert len(said) <= 440
    assert "keypoints median 850" in said.split(" Counts:")[1]
    kept = tmp_path / "model" / "diagnosis"
    assert (kept / "database.db").is_file()
    record = json.loads((kept / "diagnosis.json").read_text())
    assert record["verified"] == PAIRS and record["models"] == []
    assert record["cameras"][0]["params"][0] == 1234.0
    assert record["verified_at_least"]["30"] == PAIRS - 1
    assert (record["calibrated"], record["uncalibrated"]) == (1, PAIRS - 1)
    assert record["keypoints"] == {"min": 500, "median": 850, "max": 1200}


def test_the_stage_leaves_the_database_where_the_agent_looks(tmp_path, monkeypatch):
    def fail(images, out, **kw):
        (out / "diagnosis").mkdir(parents=True)
        (out / "diagnosis" / "database.db").write_bytes(b"d")
        raise ValueError("no model: here")

    monkeypatch.setattr(sfm, "build_from_images", fail)

    with pytest.raises(ValueError, match="no model"):
        _stage(tmp_path)

    assert (tmp_path / "work" / "diagnosis" / "database.db").is_file()


def _stage(tmp_path):
    preview = tmp_path / "preview"
    preview.write_text(json.dumps({"working": {"depth": False}}))
    inputs = {"preview": preview}
    for i in range(3):
        Image.new("RGB", (64, 48)).save(tmp_path / f"{i}.jpg")
        inputs[f"image/run-1/{i + 1:06d}.jpg"] = tmp_path / f"{i}.jpg"
    (tmp_path / "work").mkdir()
    return STAGES["sfm/colmap"].fn(inputs, {}, tmp_path / "work")


@pytest.mark.parametrize("placed", [None, 3])
@pytest.mark.parametrize("uncalibrated", [11753, 0])
@pytest.mark.parametrize("guessed", [None, "GoPro HERO10 Black"])
def test_the_sentence_a_count_and_the_nodes_note_fit_what_the_studio_shows(
    placed, uncalibrated, guessed
):
    camera = {"model": "OPENCV_FISHEYE", "params": [1234.5], "width": 4000, "height": 3000,
              "prior_focal": True, "images": 228}  # fmt: skip
    found = {
        "photos": 228, "pairs": 25878, "verified": 12307, "verified_at_least": {"100": 11809},
        "calibrated": 374, "uncalibrated": uncalibrated, "best_inliers": 8486,
        "photos_with_a_partner": 228, "keypoints": {"median": 7900}, "cameras": [camera],
        "models": [3, 2], "port": "unknown", "lens": "wide", "guessed": guessed,
    }  # fmt: skip
    note = housekeeping.kept_note("tsk-0123456789ab")

    text = sfm.sfm_diagnosis.sentence_and_counts(found, placed)

    assert len(text + note) <= 500 and len(note) <= sfm.sfm_diagnosis.NOTE_CHARS
    assert " Counts: " in text
    if guessed:
        assert f"because the camera is a {guessed}" in text
