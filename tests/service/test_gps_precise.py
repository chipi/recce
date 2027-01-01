"""How good a photograph says its position is (ADR-0061): what is read, what counts as precise,
what a node is given of it and what the datasheet says."""

import io
import json

import numpy as np
import pytest
from PIL import ExifTags, Image
from test_gps_pass import held, passed
from test_import import API

from recon import gps
from recon.service import fullpass, importing
from recon.stages import datasheet, sfm_colmap

FIXED = {"RtkFlag": "50", "RtkStdLon": "0.012", "RtkStdLat": "0.011", "RtkStdHgt": "0.025"}
PRECISE = [0.012, 0.011, 0.025]


def xmp(tags: dict, prefix: str = "drone-dji", elements: bool = False) -> bytes:
    if elements:
        body = "".join(f"<{prefix}:{k}>{v}</{prefix}:{k}>" for k, v in tags.items())
        body = f"<rdf:Description>{body}</rdf:Description>"
    else:
        said = " ".join(f'{prefix}:{k}="{v}"' for k, v in tags.items())
        body = f"<rdf:Description {said}/>"
    return f'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF>{body}</rdf:RDF></x:xmpmeta>'.encode()


def jpeg(packet: bytes | None, second: float = 7.5, altitude: float = 80.0) -> bytes:
    exif = Image.Exif()
    said = exif.get_ifd(ExifTags.IFD.GPSInfo)
    t = ExifTags.GPS
    said[t.GPSLatitudeRef], said[t.GPSLatitude] = "S", (33.0, 52.0, second)
    said[t.GPSLongitudeRef], said[t.GPSLongitude] = "W", (70.0, 39.0, 36.0)
    said[t.GPSAltitude] = altitude
    said[t.GPSHPositioningError] = 0.01
    buf = io.BytesIO()
    extra = {"xmp": packet} if packet else {}
    Image.new("RGB", (64, 48), (90, 40, 20)).save(buf, "JPEG", exif=exif, **extra)
    return buf.getvalue()


def entry(tmp_path, data: bytes) -> dict:
    path = tmp_path / "a.jpg"
    path.write_bytes(data)
    importing.forget_all()
    return importing.gps_entry(path)["gps"]


@pytest.mark.parametrize("elements", [False, True])
def test_a_dji_fixed_solution_is_read(tmp_path, elements):
    found = entry(tmp_path, jpeg(xmp(FIXED, elements=elements)))

    assert found["accuracy"] == {"rtk_flag": 50, "std_m": PRECISE}
    assert gps.precise_std(found["accuracy"]) == PRECISE


def test_the_pix4d_accuracy_tags_are_read(tmp_path):
    tags = {"GPSXYAccuracy": "0.02", "GPSZAccuracy": "0.04"}

    found = entry(tmp_path, jpeg(xmp(tags, prefix="Camera", elements=True)))

    assert gps.precise_std(found["accuracy"]) == [0.02, 0.02, 0.04]


@pytest.mark.parametrize(
    "tags",
    [
        None,  # EXIF's horizontal error alone states no height and no fixed solution
        FIXED | {"RtkFlag": "34"},  # float
        FIXED | {"RtkFlag": "16"},
        FIXED | {"RtkFlag": "0"},
        FIXED | {"RtkFlag": "garbled"},
        FIXED | {"RtkStdLon": "0.4"},  # fixed, and says it is not good
        FIXED | {"RtkStdHgt": "0.3"},
        FIXED | {"RtkStdLat": "0"},
        FIXED | {"RtkStdLat": "nan"},
        {"RtkFlag": "50"},  # no deviations: unknown, never precise
        {"RtkStdLon": "1.2", "RtkStdLat": "1.1", "RtkStdHgt": "2.0"},
    ],
)
def test_what_does_not_say_it_is_precise_is_not(tmp_path, tags):
    found = entry(tmp_path, jpeg(None if tags is None else xmp(tags)))

    assert gps.precise_std(found["accuracy"]) is None


def test_the_finer_position_is_taken_where_it_agrees_with_the_exif_one(tmp_path):
    latitude, longitude = -(33 + 52 / 60 + 7.5 / 3600), -(70 + 39 / 60 + 36 / 3600)
    finer = {
        "GpsLatitude": f"{latitude + 2e-5:.9f}",  # 2.2 m
        "GpsLongtitude": f"{longitude:.9f}",  # DJI's spelling
        "AbsoluteAltitude": "+81.250",
    }
    near = entry(tmp_path, jpeg(xmp(FIXED | finer)))
    far = entry(tmp_path, jpeg(xmp(FIXED | finer | {"GpsLatitude": f"{latitude + 1e-2:.9f}"})))

    assert gps._finer(near)["altitude_m"] == 81.25
    assert gps._finer(near)["latitude"] == pytest.approx(latitude + 2e-5)
    assert gps._finer(far) == far


def test_only_a_precise_position_goes_to_a_node_with_its_deviations(tmp_path):
    (tmp_path / "0.jpg").write_bytes(jpeg(xmp(FIXED), 7.5))
    (tmp_path / "1.jpg").write_bytes(jpeg(xmp(FIXED | {"RtkFlag": "34"}), 8.5))
    (tmp_path / "2.jpg").write_bytes(jpeg(None, 9.5))

    document, _ = fullpass.gps_positions(held([{"file": f"{i}.jpg"} for i in range(3)], tmp_path))

    precise, floating, plain = document["photos"]
    assert precise["std_m"] == PRECISE
    assert set(floating) == set(plain) == {"run_id", "photo_id", "east", "north", "up",
                                           "h_error_m"}  # fmt: skip
    assert not any(
        "rtk" in json.dumps(p) or "latitude" in json.dumps(p) for p in document["photos"]
    )


def test_a_record_from_before_accuracy_was_kept_has_its_file_read(tmp_path):
    (tmp_path / "0.jpg").write_bytes(jpeg(xmp(FIXED)))
    old = {"latitude": -33.87, "longitude": -70.66, "altitude_m": 80.0, "source": "device"}

    document, _ = fullpass.gps_positions(held([{"file": "0.jpg", "gps": old}], tmp_path))

    assert document["photos"][0]["std_m"] == PRECISE


def test_the_node_takes_only_deviations_that_are_precise(tmp_path):
    listed = [
        {"run_id": "r", "photo_id": f"{i}.jpg", "east": 1.0, "north": 2.0, "up": 3.0, "std_m": std}
        for i, std in enumerate([PRECISE, [2.0, 2.0, 4.0], "0.01", None])
    ]
    (tmp_path / "positions").write_text(json.dumps({"photos": listed}))
    names = [f"image/r/{i}.jpg" for i in range(4)]
    inputs = {"positions": tmp_path / "positions"}
    for i, name in enumerate(names):
        (tmp_path / f"{i}.jpg").write_bytes(jpeg(None))
        inputs[name] = tmp_path / f"{i}.jpg"

    found = sfm_colmap._positions(inputs, names)

    assert ["std_m" in found[f"{i:06d}.jpg"] for i in range(4)] == [True, False, False, False]


def test_the_datasheet_says_what_was_done_and_warns_of_a_bend():
    sentence = "The drone's precise GPS straightened the model."

    assert datasheet._position_limits({"positions": {"statement": sentence}}) == [sentence]
    assert datasheet._position_limits({"bend_risk": True}) == [datasheet.BEND_RISK]
    assert datasheet._position_limits({}) == []


def test_a_precise_size_is_said_to_be_as_good_as_it_is():
    draw = np.random.default_rng(0)
    truth = np.c_[draw.uniform(0, 400, (60, 2)), draw.uniform(99, 101, 60)]
    cameras = [{"photo_id": str(i), "position": p / 25} for i, p in enumerate(truth)]
    noisy = truth + draw.normal(0, 0.03, truth.shape)
    positions = {
        str(i): dict(zip(("east", "north", "up"), p, strict=True)) for i, p in enumerate(noisy)
    }

    plain = gps.evaluate(cameras, positions)
    precise = gps.evaluate(cameras, positions, precise=True)

    assert plain["uncertainty_rel"] > 10 * precise["uncertainty_rel"] > 0
    assert "precise" not in plain and " cm sideways" in precise["statement"]


def test_an_older_server_gets_the_positions_and_the_datasheet_says_the_solve_did_not_use_them(
    tmp_path, monkeypatch
):
    monkeypatch.setattr("test_gps_pass.gps_jpeg", lambda *_, **__: jpeg(xmp(FIXED)))

    _, _, client, pid = passed(tmp_path / "old", ["positions"])

    sheet = client.get(f"{API}/projects/{pid}/datasheet").json()
    assert fullpass.NO_PRECISE in sheet["limits"] and "georeference" in sheet["frame"]


def test_a_server_that_takes_them_says_nothing_of_it(tmp_path, monkeypatch):
    monkeypatch.setattr("test_gps_pass.gps_jpeg", lambda *_, **__: jpeg(xmp(FIXED)))

    server, _, client, pid = passed(tmp_path / "new", ["positions", "precise_positions"])

    sheet = client.get(f"{API}/projects/{pid}/datasheet").json()
    assert fullpass.NO_PRECISE not in sheet["limits"]
    document = json.loads(server.blobs[server.jobs[0]["inputs"]["positions"]])
    assert document["photos"][0]["std_m"] == PRECISE


def test_a_phones_positions_are_sent_as_before_byte_for_byte():
    fix = {"latitude": -33.87, "longitude": -70.66, "altitude_m": 80.0, "h_error_m": 4.0}
    before = {i: fix | {"latitude": -33.87 + i * 1e-4} for i in range(3)}
    now = {i: f | {"accuracy": None} for i, f in before.items()}

    assert json.dumps(gps.offsets(now)) == json.dumps(gps.offsets(before))


def test_the_datasheet_names_the_files_whose_positions_were_left_out(tmp_path):
    records = [{"file": f"{i}.jpg", "source_name": f"DJI_{i:04d}.JPG"} for i in range(8)]
    sheet = {"limits": [], "sfm": {"positions": {"left_out": [f"r/{i}.jpg" for i in range(7)]}}}

    fullpass._say_left_out_positions(held(records, tmp_path), sheet)

    assert sheet["limits"] == [
        "Photographs whose GPS was left out of the correction: DJI_0000.JPG, DJI_0001.JPG,"
        " DJI_0002.JPG, DJI_0003.JPG, DJI_0004.JPG and 2 more."
    ]


def test_the_warning_of_a_bend_fits_a_person_without_a_drone():
    assert "straight down" in datasheet.BEND_RISK and "With a drone" in datasheet.BEND_RISK
    assert not datasheet.BEND_RISK.startswith("Flown")


def test_positions_that_do_not_fit_a_solve_left_as_it_was_are_not_blamed():
    sfm = {"gps": {"usable": True, "left_out": ["r/1.jpg", "r/2.jpg"], "up_applied": True}}
    refused = sfm | {"positions": {"applied": False}}

    (said,) = datasheet._gps_limits(refused, "metric-from-priors")
    (plain,) = datasheet._gps_limits(sfm, "metric-from-priors")

    assert "a bent model or a wrong position" in said and "where the pictures put" not in said
    assert "where the pictures put them" in plain  # ordinary GPS is said as it was
