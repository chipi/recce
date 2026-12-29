"""Exposure: how a photograph was taken, the smear its movement and shutter give, and what the
coach says of them."""

import json
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from coach_rig import RUN, analyse, by_id, name, outward, ring, values, write
from PIL import ExifTags, Image, ImageFilter

from recon.coach import exposure, findings
from recon.coach import thresholds as limit
from recon.coach.report import readable
from recon.ruler import complete
from recon.ruler.load import Camera

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def small_pictures(monkeypatch):
    monkeypatch.setattr(complete, "LONG_SIDE", 64)


def _turned(index: int, degrees: float, position=(0.0, 0.0, 0.0), focal=1000.0) -> Camera:
    """A camera that looks along +x turned `degrees` about the up axis."""
    a = math.radians(degrees)
    z = np.array([math.cos(a), math.sin(a), 0.0])
    x = np.cross(z, [0, 0, 1])
    rotation = np.column_stack([x, np.cross(z, x), z])
    at = np.array(position, float)
    return Camera(RUN, name(index), rotation, at, focal, focal, 1000, 750, 2000, 1500)


def _smear(cameras, seconds=0.02, step=1.0, working=1000.0, distance=2.0):
    keys = [c.key for c in cameras]
    taken = {
        k: {"seconds": seconds, "taken_s": 100.0 + i * step, "long_side": 4000}
        for i, k in enumerate(keys)
    }
    return exposure.smear(
        keys, {c.key: c for c in cameras}, taken, dict.fromkeys(keys, distance), working
    )


def test_a_known_turning_rate_gives_its_smear():
    # 10 degrees a second, 1/50 s: at a focal length of 500 px at the working size.
    got = _smear([_turned(i, 10.0 * i) for i in range(5)])
    said = got[(RUN, name(2))]
    assert said["turn_deg_s"] == pytest.approx(10.0)
    assert said["speed_per_s"] == 0
    assert said["working"] == pytest.approx(500 * math.radians(10) * 0.02)
    assert said["full"] == pytest.approx(2000 * math.radians(10) * 0.02)
    # Away from the middle of the picture a turn moves points further than at it.
    assert said["followed"] == pytest.approx(said["working"], rel=0.3)


def test_a_known_speed_against_the_distance_gives_its_smear():
    # 0.4 units a second past a subject 2 away is a fifth of the distance each second.
    got = _smear([_turned(i, 0.0, (0.0, 0.4 * i, 0.0)) for i in range(5)])
    said = got[(RUN, name(2))]
    assert said["speed_per_s"] == pytest.approx(0.2)
    assert said["working"] == pytest.approx(500 * 0.2 * 0.02)


def test_photographs_far_apart_in_time_give_no_rate():
    cameras = [_turned(i, 10.0 * i) for i in range(5)]
    assert _smear(cameras, step=limit.RATE_GAP_S + 1) == {}


def _jpeg(path: Path, picture: Image.Image, *, seconds, iso=800, aperture=1.8, f35=26, at=None):
    exif = Image.Exif()
    detail = {
        ExifTags.Base.ExposureTime: seconds,
        ExifTags.Base.ISOSpeedRatings: iso,
        ExifTags.Base.FNumber: aperture,
        ExifTags.Base.FocalLengthIn35mmFilm: f35,
    }
    if at is not None:
        whole, part = divmod(round(at * 100), 100)
        detail[ExifTags.Base.DateTimeOriginal] = f"2026:01:01 10:{whole // 60:02d}:{whole % 60:02d}"
        detail[ExifTags.Base.SubsecTimeOriginal] = f"{part:02d}"
    exif[ExifTags.IFD.Exif] = detail
    picture.save(path, exif=exif, quality=95)


def test_the_files_exif_is_read_and_the_record_goes_first(tmp_path):
    path = tmp_path / "a.jpg"
    _jpeg(path, Image.new("RGB", (64, 48)), seconds=0.03, iso=640, at=12.5)
    said = exposure.photograph(path, None)
    assert (said["seconds"], said["iso"], said["f35"]) == (pytest.approx(0.03), 640, 26)
    assert said["sources"]["seconds"] == "EXIF" and said["taken_s"] % 1 == pytest.approx(0.5)
    assert exposure.ev100(said) == pytest.approx(math.log2(1.8**2 / 0.03) - math.log2(6.4))
    record = {"exposure_duration_s": 0.01, "timestamp_ns": 5_000_000_000}
    said = exposure.photograph(path, record)
    assert said["seconds"] == 0.01 and said["taken_s"] == 5.0
    assert said["sources"]["seconds"] == "images.json exposure_duration_s"


def test_whole_seconds_are_not_taken_for_a_time(tmp_path):
    path = tmp_path / "a.jpg"
    exif = Image.Exif()
    exif[ExifTags.IFD.Exif] = {ExifTags.Base.DateTimeOriginal: "2026:01:01 10:00:00"}
    Image.new("RGB", (8, 8)).save(path, exif=exif)
    assert "taken_s" not in exposure.photograph(path, None)


def _set(
    tmp_path,
    *,
    seconds=1 / 30,
    iso=800,
    aperture=1.8,
    step=0.5,
    soft=True,
    iso_of=None,
    still=False,
    phone=False,
):
    """24 photographs as files with EXIF, round the rig's ring: the faster the ring turns at a
    photograph, the softer it is when `soft`."""
    images = tmp_path / "runs" / RUN / "images"
    images.mkdir(parents=True)
    blocks = np.random.default_rng(0).integers(20, 230, (60, 80, 1), np.uint8).repeat(3, axis=2)
    # Turning from the middle of the room, so that the travel does not take the turn back: round a
    # subject the two cancel at it. `still` hardly turns.
    cameras = ring(arc=0.2, heights=(1.0, 1.0)) if still else outward(heights=(1.0, 1.0))
    records = []
    for i in range(24):
        picture = Image.fromarray(blocks).resize((640, 480), Image.Resampling.NEAREST)
        if not soft and i % 2 == 0:  # softness that has nothing to do with the movement
            picture = picture.filter(ImageFilter.GaussianBlur(1.0))
        if soft and i >= 12:  # the second round, taken twice as fast
            picture = picture.filter(ImageFilter.GaussianBlur(1.5))
        at = i * step if i < 12 else 12 * step + (i - 12) * step / 2
        said = iso_of(i) if iso_of else iso
        _jpeg(
            images / f"{i:06d}.jpg",
            picture,
            seconds=seconds,
            iso=said,
            aperture=aperture,
            at=at if step else None,
        )
        records.append({"file": f"images/{i:06d}.jpg", "index": i})
    (tmp_path / "runs" / RUN / "images.json").write_text(json.dumps({"images": records}))

    def named(sheet):
        for i, p in enumerate(sheet["inputs"]["photos"]):
            p["photo_id"] = f"{i:06d}.jpg"
        sheet["sfm"].pop("measures")
        if phone:
            sheet["mesh"] = {"poses": "prior", "depth_maps": 24, "unit": "m"}

    for i, c in enumerate(cameras):
        c |= {"photo_id": f"{i:06d}.jpg", "fx": 500.0, "fy": 500.0}
    rec = write(tmp_path / "rec-a", cameras=cameras, change=named)
    document = analyse(rec, runs_dir=tmp_path / "runs")
    assert document == analyse(rec, runs_dir=tmp_path / "runs")
    return document


def test_a_slow_shutter_for_the_movement_is_said_with_its_estimate(tmp_path):
    # Bright enough to be no dim light: ISO 100, f/8 at 1/30 s is exposure value 10.9.
    document = _set(tmp_path, iso=100, aperture=8.0)
    f = by_id(document)["shutter-too-slow"]
    said = values(f)
    assert f["kind"] == "estimate" and f["severity"] == "weakens"
    assert said["rank correlation of expected smear with edge width (soft edges)"] >= 0.3
    spread = [
        said["photographs under 3 px of expected smear"],
        said["photographs from 3 to 10 px"],
        said["photographs over 10 px"],
    ]
    assert sum(spread) == 24 and spread[2] > 12
    assert (
        said["upper bound (turn and travel added), median"]
        >= (said["expected smear at the working size, median"])
    )
    assert said["shutter time, median"] == "1/30 s"
    assert all(e["estimate"] for e in f["evidence"] if "px" in e["unit"])
    assert f["check"]["now"] == f"1/30 s; {spread[2]} of 24"
    assert [a["id"] for a in document["plan"][:2]] == ["faster-shutter", "more-light"]
    move = next(a for a in document["plan"] if a["id"] == "move-slower")
    assert move["root_cause"]
    assert "turn no faster than about" in move["do"] and "estimate" in move["do"]
    assert move["answers"][0]["check"] == f["check"]
    assert "light_line" not in document and "explains_note" in document


def test_in_dim_light_with_heavy_smear_the_light_and_the_movement_lead(tmp_path):
    document = _set(tmp_path, iso=1600)
    f = by_id(document)
    assert f["shutter-too-slow"]["severity"] == "blocks" and f["shutter-too-slow"]["root"]
    assert f["shot-in-dim-light"]["severity"] == "limit" and f["shot-in-dim-light"]["root"]
    assert [a["id"] for a in document["plan"][:3]] == [
        "more-light",
        "faster-shutter",
        "move-slower",
    ]
    assert "blurred-photographs" in f["shutter-too-slow"]["explains"]
    assert "shot-in-dim-light" in f["blurred-photographs"]["likely_consequence_of"]
    order = [x["id"] for x in document["findings"]]
    assert order[:2] == ["shutter-too-slow", "shot-in-dim-light"]
    said = readable(document)
    assert "Likely consequences of" in said and "judgement written into the coach" in said


def test_on_a_phone_the_plan_is_light_then_stopping_for_each_photograph(tmp_path):
    document = _set(tmp_path, iso=1600, phone=True)
    assert [a["id"] for a in document["plan"][:2]] == ["more-light", "move-slower"]
    line = document["light_line"]
    assert line["estimate"] and line["text"].startswith("At this light your camera used 1/30 s")
    assert "estimate: At this light" in readable(document)


def test_dim_light_that_did_not_smear_is_no_cause(tmp_path):
    document = _set(tmp_path, iso=1600, still=True)
    f = by_id(document)
    assert "shutter-too-slow" not in f
    assert "root" not in f["shot-in-dim-light"] and "light_line" not in document


def test_dim_light_without_times_is_still_the_cause(tmp_path):
    f = by_id(_set(tmp_path, seconds=1 / 10, iso=1600, step=0))
    assert f["shot-in-dim-light"]["root"]


@pytest.mark.parametrize(
    ("iso", "share", "heavy", "tracks", "severity"),
    [
        (1600, 0.9, 0.6, False, "blocks"),  # dim, and most are heavily smeared
        (1600, 0.9, 0.4, False, "weakens"),
        (None, 0.9, 0.9, False, "weakens"),  # no light in the files: never blocks
        (None, 0.4, 0.0, False, "weakens"),  # many: the blur measure does not demote it
        (None, 0.2, 0.0, False, "note"),
        (None, 0.2, 0.0, True, "weakens"),
    ],
)
def test_the_severity_of_smear(iso, share, heavy, tracks, severity):
    taken = {"a": {"seconds": 1 / 30, "aperture": 1.8, "iso": iso}}
    f = SimpleNamespace(taken=taken)
    assert findings._smear_severity(f, share, heavy, tracks) == severity


def test_a_weak_correlation_does_not_demote_heavy_smear(tmp_path):
    f = by_id(_set(tmp_path, soft=False, iso=100, aperture=8.0))["shutter-too-slow"]
    assert f["severity"] == "weakens" and "does not lower it" in f["because"]


def test_without_times_only_the_handheld_rule_speaks(tmp_path):
    document = _set(tmp_path, seconds=1 / 10, step=0)
    f = by_id(document)
    assert "shutter-too-slow" not in f
    assert f["slower-than-handheld"]["severity"] == "note"
    assert values(f["slower-than-handheld"])["photographs over the rule"] == 24
    why = {n["what"]: n["why"] for n in document["not_assessed"]}
    assert "handheld rule" in why["the expected smear of each photograph"]


def _exposed(count: int, stops: float) -> list[dict]:
    """`count` photographs at one exposure but for the last, `stops` away."""
    keys = [(RUN, name(i)) for i in range(count)]
    taken = {k: {"seconds": 0.01, "aperture": 4.0, "iso": 100.0} for k in keys}
    taken[keys[-1]]["iso"] = 100.0 * 2**stops
    facts_of = SimpleNamespace(taken=taken, given=keys, given_count=count)
    return findings.exposure_jumps(facts_of)


@pytest.mark.parametrize(
    ("count", "stops", "said"),
    [
        (77, 2.0, False),  # 1 pair of 76
        (143, 2.0, False),  # 1 pair of 142
        (22, 2.0, False),  # 1 of 21, under the share
        (21, 2.0, True),  # 1 of 20, at it
        (77, limit.EXPOSURE_JUMP_LARGE_EV - 0.1, False),
        (77, limit.EXPOSURE_JUMP_LARGE_EV, True),
    ],
)
def test_a_jump_of_exposure_is_a_finding_only_when_common_or_very_large(count, stops, said):
    assert bool(_exposed(count, stops)) is said


def test_two_pairs_of_a_long_set_are_no_finding():
    keys = [(RUN, name(i)) for i in range(143)]
    taken = {k: {"seconds": 0.01, "aperture": 4.0, "iso": 100.0} for k in keys}
    taken[keys[70]]["iso"] = 250.0
    facts_of = SimpleNamespace(taken=taken, given=keys, given_count=143)
    assert findings.exposure_jumps(facts_of) == []


def test_daylight_raises_nothing_about_exposure(tmp_path):
    found = by_id(_set(tmp_path, seconds=1 / 1000, iso=100, aperture=8.0))
    assert not {
        "shutter-too-slow",
        "slower-than-handheld",
        "shot-in-dim-light",
        "exposure-changes",
    } & set(found)


def test_dim_light_is_a_limit(tmp_path):
    f = by_id(_set(tmp_path, iso=1600))["shot-in-dim-light"]
    assert f["severity"] == "limit" and values(f)["ISO, median"] == 1600
    assert values(f)["exposure value at ISO 100, median"] < limit.DIM_EV


def test_dim_light_suppresses_the_hypothesis_of_grey_darks(tmp_path, monkeypatch):
    from recon.coach import facts

    real = facts._grey_darks

    def lifted(f, scene):
        real(f, scene)
        f.lifted = {k for k in f.lens if 4 <= int(k[1][:6]) < 10}

    monkeypatch.setattr(facts, "_grey_darks", lifted)
    document = _set(tmp_path / "dim", iso=1600)
    assert "grey-dark-parts" not in by_id(document)
    why = {n["what"]: n["why"] for n in document["not_assessed"]}
    assert "dim light" in why["why the dark parts of some photographs are grey"]
    assert "grey-dark-parts" in by_id(_set(tmp_path / "bright", iso=100, aperture=8.0))


def test_a_jump_of_exposure_between_neighbours(tmp_path):
    f = by_id(_set(tmp_path, iso_of=lambda i: 1600 if i == 5 else 400))["exposure-changes"]
    assert f["severity"] == "note"
    assert [p["photo_id"] for p in f["photographs"]] == ["000004.jpg", "000005.jpg", "000006.jpg"]
    assert values(f)["largest difference"] == pytest.approx(2.0)
    assert f["plan"] == ["lock-exposure"]
