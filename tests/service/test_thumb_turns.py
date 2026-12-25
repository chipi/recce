"""Library thumbnails stand up: a phone capture's rows say how far to turn them, and a mirrored
photograph is turned where its thumbnail is made."""

import io
import json
from pathlib import Path

import pytest
from PIL import Image
from svc_helpers import record, upload
from test_import import folder_of, settle

from recon.service import turn

API = "/api/v1"
CASES = json.loads((Path(__file__).parents[1] / "fixtures" / "upright_turn.json").read_text())


@pytest.mark.parametrize("case", CASES, ids=[c["case"] for c in CASES])
def test_the_turn_is_the_one_the_studio_computes(case):
    assert turn.upright_turn(case["orientation"], case.get("upright", False)) == case["turn"]


def test_library_rows_of_a_phone_capture_say_how_far_to_turn_them(client, project, run):
    held = {c["case"]: c["orientation"] for c in CASES}
    landscape, portrait = record(1), record(2)
    landscape["pose"]["orientation"] = held["held landscape, upright"]
    portrait["pose"]["orientation"] = held["held portrait"]
    for i, meta in ((1, landscape), (2, portrait)):
        assert upload(client, project, run, i, meta=meta).status_code == 202
    rows = client.get(f"{API}/projects/{project}/photos").json()["photos"]
    assert [r["turn"] for r in rows] == [0, 90]
    row = rows[1]
    one = client.get(f"{API}/projects/{project}/photos/{row['run_id']}/{row['photo_id']}")
    assert one.json()["turn"] == 90
    # The bytes stay as stored: the other views turn them by the camera.
    thumb = Image.open(io.BytesIO(client.get(row["thumb"]).content))
    assert thumb.width > thumb.height


@pytest.mark.parametrize("orientation", [2, 4, 5, 7])
def test_a_mirrored_photograph_is_righted_in_its_thumbnail(client, project, tmp_path, orientation):
    im = Image.new("RGB", (40, 30), (220, 0, 0))
    im.paste((0, 0, 220), (20, 0, 40, 30))  # red left, blue right, as stored
    im.paste((0, 220, 0), (0, 15, 40, 30))  # green below
    exif = Image.Exif()
    exif[0x0112] = orientation
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=95, exif=exif)
    folder = folder_of(tmp_path, {"a.jpg": buf.getvalue()})
    began = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)}).json()
    settle(client, project, began["run_id"])
    (row,) = client.get(f"{API}/projects/{project}/photos").json()["photos"]
    assert row["turn"] == 0
    got = Image.open(io.BytesIO(client.get(row["thumb"]).content)).convert("RGB")
    want = Image.open(io.BytesIO(buf.getvalue()))
    from PIL import ImageOps

    want = ImageOps.exif_transpose(want).convert("RGB")
    assert got.size == want.size
    for x, y in ((5, 5), (got.width - 5, got.height - 5), (got.width - 5, 5)):
        assert (
            max(
                abs(a - b) for a, b in zip(got.getpixel((x, y)), want.getpixel((x, y)), strict=True)
            )
            < 60
        )
