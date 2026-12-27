"""GPS in a photograph's file is kept with its record, and goes no further."""

import io

import httpx
import pytest
from PIL import ExifTags, Image
from test_agent_view import agent_of
from test_import import API, folder_of, settle

from recon.service import fullpass, importing
from recon.stages import camera_meta


def gps_jpeg(color=(90, 40, 20), lat="S", lon="W", **tags) -> bytes:
    exif = Image.Exif()
    exif.get_ifd(ExifTags.IFD.Exif)[ExifTags.Base.FocalLengthIn35mmFilm] = 24
    said = exif.get_ifd(ExifTags.IFD.GPSInfo)
    t = ExifTags.GPS
    said[t.GPSLatitudeRef], said[t.GPSLatitude] = lat, (33.0, 52.0, 7.5)
    said[t.GPSLongitudeRef], said[t.GPSLongitude] = lon, (70.0, 39.0, 36.0)
    for name, value in tags.items():
        said[getattr(t, name)] = value
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def fix_of(tmp_path, data: bytes):
    path = tmp_path / "a.jpg"
    path.write_bytes(data)
    importing.forget_all()
    return importing.gps_entry(path).get("gps")


def test_the_position_is_read_with_its_signs_and_errors(tmp_path):
    data = gps_jpeg(GPSAltitudeRef=b"\x01", GPSAltitude=12.5, GPSDOP=1.5, GPSHPositioningError=3.0)
    found = fix_of(tmp_path, data)
    assert found["latitude"] == pytest.approx(-(33 + 52 / 60 + 7.5 / 3600))
    assert found["longitude"] == pytest.approx(-(70 + 39 / 60 + 36 / 3600))
    assert (found["altitude_m"], found["dop"], found["h_error_m"]) == (-12.5, 1.5, 3.0)
    assert found["source"] == "device"


@pytest.mark.parametrize("data", [gps_jpeg(GPSStatus="V"), gps_jpeg(lat="?"), b"\xff\xd8\xff"])
def test_what_is_no_fix_is_no_position(tmp_path, data):
    assert fix_of(tmp_path, data) is None


def test_an_import_keeps_the_position_and_shows_and_sends_it_nowhere(
    client, project, app, tmp_path
):
    plain = io.BytesIO()
    Image.new("RGB", (64, 48), (1, 2, 3)).save(plain, "JPEG")
    folder = folder_of(tmp_path, {"flown.jpg": gps_jpeg(), "plain.jpg": plain.getvalue()})
    run_id = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)}).json()[
        "run_id"
    ]
    settle(client, project, run_id)
    stored = {p["record"]["source_name"]: p for p in app.state.store.get(project).photos(run_id)}
    assert stored["flown.jpg"]["record"]["gps"]["latitude"] < 0
    assert "gps" not in stored["plain.jpg"]["record"]
    shown = [
        client.get(f"{API}/projects/{project}").text,
        client.get(f"{API}/projects/{project}/photos").text,
        client.get(f"{API}/projects/{project}/photos/{run_id}/{stored['flown.jpg']['id']}").text,
    ]
    agent = agent_of(app, client)
    at = f"/api/v1/agent-view/projects/{project}"
    for route in ("", "/photos", f"/photos/{run_id}/{stored['flown.jpg']['id']}"):
        answer = agent.get(at + route)
        assert answer.status_code == 200, f"{route}: {answer.text}"
        shown.append(answer.text)
    assert not any("latitude" in text or "33.86" in text for text in shown)

    # What a full pass would give a Recce server, byte for byte.
    sent: list[bytes] = []

    def server(request: httpx.Request) -> httpx.Response:
        if request.method == "PUT":
            sent.append(request.content)
        return httpx.Response(404 if request.method == "HEAD" else 201)

    there = httpx.Client(transport=httpx.MockTransport(server), base_url="http://there/")
    opened = app.state.store.get(project)
    fullpass.job_inputs(opened, there, {"cameras": []}, lambda *_: None)
    assert len(sent) >= 4  # two working copies and the documents
    for blob in sent:
        assert b"latitude" not in blob and b"33.86" not in blob
        if blob.startswith(b"\xff\xd8"):
            with Image.open(io.BytesIO(blob)) as im:
                assert not im.getexif().get_ifd(ExifTags.IFD.GPSInfo)


@pytest.mark.parametrize("camera", [True, False])
def test_a_working_copy_carries_no_position(tmp_path, camera):
    path = tmp_path / "a.jpg"
    path.write_bytes(gps_jpeg())
    said = camera_meta.read(path) if camera else None
    with Image.open(io.BytesIO(fullpass.working_copy(path, camera=said))) as im:
        assert not im.getexif().get_ifd(ExifTags.IFD.GPSInfo)
