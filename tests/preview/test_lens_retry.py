"""A person's lens setting wins; under `auto`, a camera taken for a fisheye by its maker's name is
placed again as a normal lens on the matches already made. Synthetic scenes (survey_scene); where a
lens has to fail, the mapping is stood in for."""

import json
from pathlib import Path

import numpy as np
import pycolmap
import pytest
import survey_scene as ss
from PIL import ExifTags, Image

from recon import sfm
from recon import workflows as wf
from recon.stages import STAGES, datasheet

_TAG = ExifTags.Base
GOPRO = ("GoPro", "HERO10 Black")


def _set(
    folder: Path, make: str = GOPRO[0], model: str = GOPRO[1], lens: str | None = None
) -> list:
    images = ss.grid(folder, 0.45)
    f35 = round(ss.FOCAL * np.hypot(36, 24) / np.hypot(ss.W, ss.H))
    for path in images:
        exif = Image.Exif()
        exif[_TAG.Make], exif[_TAG.Model] = make, model
        detail = {_TAG.FocalLengthIn35mmFilm: f35} | ({_TAG.LensModel: lens} if lens else {})
        exif[ExifTags.IFD.Exif] = detail
        with Image.open(path) as im:
            picture = im.copy()
        picture.save(path, quality=95, exif=exif)
    return images


def _kinds(db_path) -> set[str]:
    db = pycolmap.Database.open(db_path)
    try:
        return {c.model.name for c in db.read_all_cameras()}
    finally:
        db.close()


def _raw_matches(db_path) -> list:
    db = pycolmap.Database.open(db_path)
    try:
        ids, matches = db.read_all_matches()
        return sorted((i, m.tobytes()) for i, m in zip(ids, matches, strict=True))
    finally:
        db.close()


class Stand:
    """Placing fails for every camera type in `failing`; matching runs once and is counted."""

    def __init__(self, monkeypatch, failing: tuple[str, ...]) -> None:
        self.matched, self.tried, self.raw = 0, [], []
        match, mapping = pycolmap.match_exhaustive, pycolmap.incremental_mapping

        def counted(*args, **kw):
            self.matched += 1
            return match(*args, **kw)

        def placing(db_path, *args, **kw):
            kinds = _kinds(db_path)
            # Lens types as tried: not a continuation, nor the checking placing (ADR-0060).
            if "input_path" not in kw and kw["options"].random_seed == sfm.SEED:
                self.tried.append("fisheye" if "OPENCV_FISHEYE" in kinds else "normal")
                self.raw.append(_raw_matches(db_path))
            fails = ("fisheye" if "OPENCV_FISHEYE" in kinds else "normal") in failing
            return {} if fails else mapping(db_path, *args, **kw)

        monkeypatch.setattr(pycolmap, "match_exhaustive", counted)
        monkeypatch.setattr(pycolmap, "incremental_mapping", placing)


def _build(folder: Path, images, **kw) -> dict:
    return sfm.build_from_images(images, folder / "model", features=2000, threads=4, **kw)


def test_auto_places_again_as_a_normal_lens_on_the_matches_already_made(tmp_path, monkeypatch):
    stand = Stand(monkeypatch, failing=("fisheye",))

    got = _build(tmp_path, _set(tmp_path), port="unknown")

    assert stand.tried == ["fisheye", "normal"] and stand.matched == 1
    assert stand.raw[0] == stand.raw[1] and stand.raw[0]
    assert got["registered"] == got["photos"]
    assert got["lens"] == {
        "tried": ["fisheye", "normal"],
        "solved_as": "normal",
        "first_chosen_by": "camera maker",
    }
    (camera,) = got["cameras"]
    assert camera["model"] == "OPENCV" and camera["chosen_by"] == "second try"
    assert abs(got["focal"]["pixels"] / ss.FOCAL - 1) < 0.15
    (line,) = [x for x in datasheet._lens_limits(got, {}, False) if "fisheye" in x]
    assert "GoPro HERO10 Black" in line and "placed as a normal lens" in line


def test_both_types_failing_says_both_were_tried(tmp_path, monkeypatch):
    stand = Stand(monkeypatch, failing=("fisheye", "normal"))

    with pytest.raises(ValueError, match="no model") as raised:
        _build(tmp_path, _set(tmp_path), port="unknown")

    said = str(raised.value)
    assert stand.tried == ["fisheye", "normal"] and stand.matched == 1
    assert "Tried as a fisheye" in said and "as a normal lens" in said
    assert len(said) <= 440


@pytest.mark.parametrize(
    ("setting", "kw", "lens_name", "chosen_by"),
    [
        ("normal", {}, None, "lens setting"),
        ("fisheye", {}, None, "lens setting"),
        ("wide", {}, None, "lens setting"),
        ("auto", {"camera_model": "OPENCV_FISHEYE"}, None, "camera model setting"),
        ("auto", {}, "Fisheye 3mm", "lens name"),
    ],
)
def test_what_is_not_guessed_is_never_tried_again(
    tmp_path, monkeypatch, setting, kw, lens_name, chosen_by
):
    stand = Stand(monkeypatch, failing=("fisheye", "normal"))

    with pytest.raises(ValueError, match="no model") as raised:
        _build(tmp_path, _set(tmp_path, lens=lens_name), lens=setting, **kw)

    expected = "normal" if setting == "normal" else "fisheye"
    assert stand.tried == [expected]
    assert "Tried as" not in str(raised.value)
    groups = sfm._camera_groups(_set(tmp_path, lens=lens_name), tmp_path / "again")
    lens = "fisheye" if setting == "wide" else setting
    _, said = sfm._model_for(groups[0], False, kw.get("camera_model"), None, lens)
    assert said == chosen_by


def test_normal_overrides_the_makers_name(tmp_path):
    got = _build(tmp_path, _set(tmp_path), lens="normal")

    (camera,) = got["cameras"]
    assert "FISHEYE" not in camera["model"] and camera["chosen_by"] == "lens setting"
    assert got["registered"] == got["photos"] and "lens" not in got


def test_fisheye_forces_a_camera_nothing_would_take_for_one(tmp_path, monkeypatch):
    stand = Stand(monkeypatch, failing=("fisheye",))

    with pytest.raises(ValueError, match="no model"):
        _build(tmp_path, _set(tmp_path, "SONY", "ILCE-7M4"), lens="fisheye")

    assert stand.tried == ["fisheye"]


def test_a_normal_lens_that_fails_under_auto_is_not_tried_as_a_fisheye(tmp_path, monkeypatch):
    stand = Stand(monkeypatch, failing=("normal",))

    with pytest.raises(ValueError, match="no model"):
        _build(tmp_path, _set(tmp_path, "SONY", "ILCE-7M4"))

    assert stand.tried == ["normal"]


def test_a_guessed_fisheye_that_solves_is_not_tried_again(tmp_path, monkeypatch):
    stand = Stand(monkeypatch, failing=())

    got = _build(tmp_path, _set(tmp_path), port="unknown")

    assert stand.tried == ["fisheye"] and "lens" not in got
    assert got["cameras"][0]["chosen_by"] == "camera maker"


def test_a_workflow_saved_with_wide_still_loads_as_fisheye(tmp_path):
    store = wf.WorkflowStore(tmp_path)
    made = store.create("Reef", {"id": "uw-action"})
    path = tmp_path / "workflows" / f"{made['id']}.json"
    doc = json.loads(path.read_text())
    doc["versions"][-1]["steps"]["sfm"]["settings"]["lens"] = "wide"
    path.write_text(json.dumps(doc))

    again = store.get(made["id"])

    assert wf.resolve(again)["sfm"]["settings"]["lens"] == "fisheye"
    assert again["steps"]["sfm"]["settings"]["lens"] == "fisheye"


@pytest.mark.parametrize("lens", ["auto", "normal", "fisheye", "wide"])
def test_the_stage_takes_every_value_of_the_lens_setting(lens):
    assert lens in STAGES["sfm/colmap"].params["lens"].choices


def test_a_camera_whose_files_say_nothing_is_tried_as_a_fisheye(tmp_path, monkeypatch):
    stand = Stand(monkeypatch, failing=("normal",))

    got = _build(tmp_path, ss.grid(tmp_path, 0.45))

    assert stand.tried == ["normal", "fisheye"] and stand.matched == 1
    assert stand.raw[0] == stand.raw[1] and stand.raw[0]
    assert got["lens"] == {
        "tried": ["normal", "fisheye"],
        "solved_as": "fisheye",
        "first_chosen_by": None,
    }
    (camera,) = got["cameras"]
    assert camera["model"] == "OPENCV_FISHEYE" and camera["chosen_by"] == "second try"
    (line,) = [x for x in datasheet._lens_limits(got, {}, False) if "fisheye" in x]
    assert "no focal length" in line and "placed as a fisheye" in line


def test_nothing_said_and_both_types_failing_says_both_were_tried(tmp_path, monkeypatch):
    stand = Stand(monkeypatch, failing=("fisheye", "normal"))

    with pytest.raises(ValueError, match="no model") as raised:
        _build(tmp_path, ss.grid(tmp_path, 0.45))

    said = str(raised.value)
    assert stand.tried == ["normal", "fisheye"]
    assert "Tried as a normal lens and as a fisheye" in said and len(said) <= 440


@pytest.mark.parametrize("tag", [_TAG.FocalLengthIn35mmFilm, _TAG.FocalLength])
def test_a_stated_focal_length_gets_no_fisheye_retry(tmp_path, monkeypatch, tag):
    stand = Stand(monkeypatch, failing=("fisheye", "normal"))
    images = ss.grid(tmp_path, 0.45)
    for path in images:
        exif = Image.Exif()
        exif[ExifTags.IFD.Exif] = {tag: 24}
        with Image.open(path) as im:
            picture = im.copy()
        picture.save(path, quality=95, exif=exif)

    with pytest.raises(ValueError, match="no model") as raised:
        _build(tmp_path, images)

    assert stand.tried == ["normal"] and "Tried as" not in str(raised.value)


@pytest.mark.parametrize(
    "kw", [{"lens": "normal"}, {"camera_model": "OPENCV"}], ids=["setting", "camera-model"]
)
def test_what_a_person_said_of_a_silent_camera_is_not_overridden(tmp_path, monkeypatch, kw):
    stand = Stand(monkeypatch, failing=("fisheye", "normal"))

    with pytest.raises(ValueError, match="no model"):
        _build(tmp_path, ss.grid(tmp_path, 0.45), **kw)

    assert stand.tried == ["normal"]
