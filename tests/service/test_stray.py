"""A stray picture, without camera data and not the size of the others, is left out of a full
pass until a person includes it (a dataset's overview was placed as a 78th camera, 2026-12-27)."""

import json

import httpx
from PIL import ExifTags, Image
from test_fullpass import DATASHEET, FakeServer, sha
from test_import import API, dated_jpeg, folder_of, jpeg_bytes, settle

from recon.service import fullpass as fp
from recon.service import products, stray

WHY = "no camera data and not the size of the others"
ODD = (21, 17)


def shots(n: int = 12) -> dict[str, bytes]:
    return {
        f"d{i:02d}.jpg": dated_jpeg(f"2026:12:01 09:00:{i:02d}", (i * 7, i, i), focal35=24)
        for i in range(n)
    }


def bring(client, project, tmp_path, files: dict[str, bytes], name: str = "a") -> None:
    (tmp_path / name).mkdir()
    folder = folder_of(tmp_path / name, files)
    answer = client.post(f"{API}/projects/{project}/import", json={"folder": str(folder)}).json()
    for r in answer["runs"]:
        settle(client, project, r["run_id"])


def sent(app, project, job_id: str | None = None) -> dict:
    server = FakeServer().client("http://s", "server-token")
    return fp.job_inputs(app.state.store.get(project), server, {}, lambda *a: None, job_id=job_id)


def listed(client, project) -> dict[str, dict]:
    rows = client.get(f"{API}/projects/{project}/photos").json()["photos"]
    return {r["name"]: r for r in rows}


def detail(client, project) -> dict:
    return client.get(f"{API}/projects/{project}").json()


def test_a_stray_picture_is_left_out_of_the_pass_and_said_so(client, project, app, tmp_path):
    bring(client, project, tmp_path, shots() | {"overview.png": jpeg_bytes((9, 90, 9), ODD)})
    row = listed(client, project)["overview.png"]
    assert row["left_out"] == "no_camera_data" and row["flag"] is None
    assert row["attention"] == f"left out: {WHY}"

    inputs = sent(app, project)
    assert len(inputs["working_images"]) == 12
    assert [o["reason"] for o in inputs["omitted"]] == [WHY]

    said = detail(client, project)["strays"]
    assert said["suggested"] == []
    (one,) = said["left_out"]
    assert (one["name"], one["width"], one["height"], one["rest"]) == (
        "overview.png",
        21,
        17,
        [40, 30],
    )

    deleted = client.post(f"{API}/projects/{project}/photos/delete-rejected").json()
    assert deleted["deleted"] == 0 and "overview.png" in listed(client, project)

    agent = client.get(f"{API}/agent-view/projects/{project}/photos").json()["photographs"]
    assert any(WHY in str(p["attention"]) for p in agent)


def test_the_datasheet_counts_it_and_include_brings_it_into_the_next_pass(
    client, project, app, tmp_path
):
    bring(client, project, tmp_path, shots() | {"overview.png": jpeg_bytes((9, 90, 9), ODD)})
    kept = app.state.store.get(project)
    job = kept.create_job("full_pass", "http://s")
    inputs = sent(app, project, job)
    mesh = b"glTF-dense"
    listing = {"inputs": {"photos": [], "omitted": inputs["omitted"]}}
    sheet = json.dumps(DATASHEET | listing).encode()
    blobs = {sha(mesh): mesh, sha(sheet): sheet}
    served = httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, content=blobs[r.url.path.split("/")[-1]])
        ),
        base_url="http://s/server/v1/",
    )
    outputs = {"mesh_dense_glb": sha(mesh), "datasheet": sha(sheet)}
    got = fp._store_outputs(kept, served, {"outputs": outputs}, job)
    folder = kept.latest_reconstruction("full", status="done")
    written = json.loads((folder / "datasheet.json").read_text())
    assert got["omitted"] == 1
    assert f"1 photograph was left out: {WHY}." in written["limits"]

    sent_ids = [
        {"run_id": w["run_id"], "photo_id": w["photo_id"]} for w in inputs["working_images"]
    ]
    pass_sheet = {"inputs": {"photos": sent_ids, "omitted": inputs["omitted"]}}
    assert products.why_stale(kept, pass_sheet, folder, {}) is None

    row = listed(client, project)["overview.png"]
    named = {"photos": [{"run_id": row["run_id"], "photo_id": row["photo_id"]}]}
    answer = client.post(f"{API}/projects/{project}/photos/include", json=named)
    assert answer.json() == {"changed": 1}
    assert "left_out" not in listed(client, project)["overview.png"]
    assert len(sent(app, project)["working_images"]) == 13
    assert "strays" not in detail(client, project)
    assert products.why_stale(kept, pass_sheet, folder, {}) == "photographs were added or removed"


def test_a_set_without_any_camera_data_is_untouched(client, project, app, tmp_path):
    files = {f"s{i:02d}.png": jpeg_bytes((i * 9, 1, 1)) for i in range(12)}
    bring(client, project, tmp_path, files | {"odd.png": jpeg_bytes((9, 90, 9), ODD)})
    assert len(sent(app, project)["working_images"]) == 13
    assert "strays" not in detail(client, project)


def with_make(color, size) -> bytes:
    import io

    exif = Image.Exif()
    exif[ExifTags.Base.Make] = "Voigt"
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def test_a_second_camera_with_a_manual_lens_is_untouched(client, project, app, tmp_path):
    """Many pictures without camera data, one size among themselves; and one that names its
    camera and no focal length."""
    second = {f"m{i:02d}.jpg": jpeg_bytes((1, i * 9, 1), (60, 40)) for i in range(8)}
    bring(client, project, tmp_path, shots() | second | {"named.jpg": with_make((3, 3, 3), ODD)})
    assert len(sent(app, project)["working_images"]) == 21
    assert "strays" not in detail(client, project)


def named_shots(n: int = 12) -> dict[str, bytes]:
    """Photographs that name their camera and state no 35 mm equivalent: an import gives them no
    intrinsics."""
    return {f"n{i:02d}.jpg": with_make((i * 7, i, i), (60, 40)) for i in range(n)}


def test_a_stray_among_photographs_without_a_35mm_equivalent_is_left_out(
    client, project, app, tmp_path
):
    """Aukerman's 77 Sony photographs state a focal length and no 35 mm equivalent, so none had
    intrinsics, nothing was there to compare with, and the publisher's overview picture stayed in
    (seen in a browser on a fresh import, 2026-12-28)."""
    bring(client, project, tmp_path, named_shots() | {"overview.png": jpeg_bytes((9, 90, 9), ODD)})
    assert listed(client, project)["overview.png"]["left_out"] == "no_camera_data"
    assert len(sent(app, project)["working_images"]) == 12
    (one,) = detail(client, project)["strays"]["left_out"]
    assert one["name"] == "overview.png"


def test_two_among_two_hundred_are_strays_and_thirty_are_not():
    def photo(i: int, size, data: bool) -> dict:
        record = {"intrinsics": {}} if data else {}
        return {"run": "r", "id": str(i), "width": size[0], "height": size[1], "record": record}

    def found(with_data: int, without: int) -> int:
        photos = [photo(i, (4000, 3000), True) for i in range(with_data)]
        photos += [photo(1000 + i, (1000, 800), False) for i in range(without)]
        return len(stray.among(photos, lambda p: False))

    assert found(198, 2) == 2
    assert found(170, 30) == 0
    # Upright or on its side, the size of the others is the size of the others.
    turned = [photo(i, (4000, 3000), True) for i in range(20)] + [photo(99, (3000, 4000), False)]
    assert stray.among(turned, lambda p: False) == []
    # A video's frame has no camera data and is no stray.
    frame = photo(98, (640, 480), False)
    frame["record"]["video"] = {"sha256": "x", "frame": 1}
    assert stray.among([*turned, frame], lambda p: False) == []


def test_a_project_is_only_told_about_what_it_already_held(client, project, app, tmp_path):
    """The rule marks what an import brings. A picture that was there before stays in the pass,
    and the Studio suggests it."""
    bring(client, project, tmp_path, {"overview.png": jpeg_bytes((9, 90, 9), ODD)}, "first")
    bring(client, project, tmp_path, shots(), "second")
    assert "left_out" not in listed(client, project)["overview.png"]
    assert len(sent(app, project)["working_images"]) == 13
    said = detail(client, project)["strays"]
    assert said["left_out"] == [] and [s["name"] for s in said["suggested"]] == ["overview.png"]
