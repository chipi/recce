"""Measured shapes: routes, which mesh, level, the size at each read, honesty (ADR-0054)."""

import csv
import io
import json
import math
import zipfile

import pytest
from shape_helpers import (
    API,
    FLOOR,
    RIM,
    add,
    fake_pass,
    figures,
    listed,
    made,
    notes,
    spots,
    square,
)
from svc_helpers import AUTH
from test_roles import phone

from recon.project import shapes
from test_shapes_bodies import block_on_floor, grid

CORNER = spots([[0, 0, 0], [1, 0, 0], [1, 1, 0]])
PATH = {"spots": CORNER}
BOWTIE = spots([[0, 0, 0], [1, 1, 0], [1, 0, 0], [0, 1, 0]])


@pytest.fixture
def pid(client):
    return client.post(f"{API}/projects", json={"name": "Box"}).json()["id"]


def refer(client, pid, rec, metres, a=(0, 0, 0), b=(1, 0, 0)):
    body = {"reconstruction": rec, "a": list(a), "b": list(b), "distance_m": metres}
    assert client.put(f"{API}/projects/{pid}/scale-reference", json=body).status_code == 200


def code_of(response, status=422):
    assert response.status_code == status, response.text
    detail = response.json()["detail"]
    assert detail["text"].endswith(".")
    return detail["code"]


def test_a_path_answers_in_the_request_and_follows_the_size(client, app, pid):
    rec = fake_pass(app, pid)
    got = add(client, pid, rec, "path", PATH)
    assert got.status_code == 201, got.text
    row = got.json()
    assert row["state"] == "done" and row["name"] == "Path 1" and row["current"] is True
    (f,) = row["figures"]
    assert (f["figure"], f["unit"]) == ("length", "u") and f["value"] == pytest.approx(2.0)
    assert "no_size" in notes(row) and "model's own units" in row["size_from"]
    assert row["source"]["file"] == "mesh_dense.glb" and row["source"]["sha256"] == "d" * 64
    refer(client, pid, rec, 2.0)
    (f,) = listed(client, pid)[0]["figures"]
    assert f["unit"] == "m" and f["value"] == pytest.approx(4.0) and f["plus_minus"] > 0
    assert "spots were picked" in listed(client, pid)[0]["covers"]
    # Nothing of the stored shape changed with the size.
    project = app.state.store.get(pid)
    assert shapes.listed(project)[0]["result"] is None


def test_a_rename_a_hide_and_a_delete(client, app, pid):
    rec = fake_pass(app, pid)
    sid = add(client, pid, rec, "path", PATH, name="  the\nwall ").json()["id"]
    url = f"{API}/projects/{pid}/shapes/{sid}"
    assert listed(client, pid)[0]["name"] == "the wall"
    got = client.patch(url, json={"name": "Edge", "visible": False}).json()
    assert (got["name"], got["visible"]) == ("Edge", False)
    assert client.patch(url, json={"name": " "}).status_code == 422
    assert client.patch(url, json={"shape": PATH}).status_code == 422
    assert client.delete(url).json() == {"deleted": sid}
    assert client.delete(url).status_code == 404 and listed(client, pid) == []


@pytest.mark.parametrize(
    "kind,shape,code",
    [
        ("path", {"spots": spots([[0, 0, 0], [0, 0, 0]])}, "too_close"),
        ("path", {"spots": spots([[0, 0, 0]])}, "bad_shape"),
        ("path", {"spots": spots([[0, 0, 0], [1, 0, 1e9]])}, "bad_shape"),
        (
            "area",
            {"corners": spots([[0, 0, 0], [1, 1, 0], [1, 0, 0], [0, 1, 0]])},
            "outline_crosses",
        ),
        ("volume", {"corners": spots([[0, 0, 0], [1, 0, 0], [2, 0, 0]])}, "in_a_line"),
        ("section", {"ends": spots([[1, 1, 0], [1, 1, 1]])}, "too_close"),
        ("angle", {"plane": spots([[0, 0, 0], [1, 0, 0], [2, 0, 0]]), "other": FLOOR}, "in_a_line"),
    ],
)
def test_a_shape_that_gives_nothing_is_refused_in_words_and_not_kept(
    client, app, pid, kind, shape, code
):
    rec = fake_pass(app, pid)
    assert code_of(add(client, pid, rec, kind, shape)) == code
    assert listed(client, pid) == []


def test_numbers_that_are_not_finite_are_refused(client, app, pid):
    rec = fake_pass(app, pid)
    raw = json.dumps({"reconstruction": rec, "on": "mesh_dense", "kind": "path", "shape": PATH})
    raw = raw.replace("1.0", "NaN")
    got = client.post(
        f"{API}/projects/{pid}/shapes", content=raw, headers={"Content-Type": "application/json"}
    )
    assert got.status_code == 422, got.text
    assert listed(client, pid) == []


def test_unknown_things_are_404_or_422(client, app, pid):
    rec = fake_pass(app, pid)
    assert client.get(f"{API}/projects/prj-nope/shapes").status_code == 404
    assert add(client, pid, "rec-nope", "path", PATH).status_code == 404
    assert add(client, pid, rec, "spline", PATH).status_code == 422
    assert add(client, pid, rec, "path", PATH, on="chair").status_code == 422
    assert client.delete(f"{API}/projects/{pid}/shapes/shp-nope").status_code == 404
    assert client.get(f"{API}/projects/{pid}/shapes/shp-nope/outline").status_code == 404


# 2. Which mesh


@pytest.mark.parametrize(
    "on,code", [("points", "points_or_splat"), ("splat", "points_or_splat"),
                ("rough", "rough_preview")]
)  # fmt: skip
def test_points_splat_and_rough_are_refused(client, app, pid, on, code):
    rec = fake_pass(app, pid)
    assert code_of(add(client, pid, rec, "path", PATH, on=on)) == code


def test_the_preview_and_a_pass_without_a_mesh_are_refused(client, app, pid):
    assert code_of(add(client, pid, "preview", "path", PATH)) == "rough_preview"
    rec = fake_pass(app, pid, files=())
    assert code_of(add(client, pid, rec, "path", PATH)) == "no_mesh"


def test_the_dense_mesh_else_the_fused_one(client, app, pid):
    rec = fake_pass(app, pid, files=("mesh_dense", "mesh_ply"))
    got = add(client, pid, rec, "path", PATH, on="mesh_textured").json()
    assert got["source"]["file"] == "mesh_dense.glb"
    rec = fake_pass(app, pid, files=("mesh_ply",))
    got = add(client, pid, rec, "path", PATH, on="mesh_textured").json()
    assert got["source"]["file"] == "mesh.ply"


TWO_FRAMES = {"sfm": {"scale": "arbitrary", "upright": {}}}


def apart(app, pid, files):
    """A pass whose fused surface stands in another frame than its cameras'."""
    entries = [{"kind": "mesh", "file": "products/mesh.glb", "frame": "the device's"}]
    if "mesh_dense" in files:
        entries.append(
            {"kind": "mesh_dense", "file": "products/mesh_dense.glb", "frame": "the model's own"}
        )
    if "mesh_ply" in files:
        entries.append({"kind": "mesh_ply", "file": "products/mesh.ply", "frame": "the device's"})
    return fake_pass(app, pid, files=files, products=entries, **TWO_FRAMES)


def test_with_two_frames_the_mesh_of_the_spots_frame_is_taken(client, app, pid):
    rec = apart(app, pid, ("mesh_dense", "mesh_ply"))
    on_fused = add(client, pid, rec, "path", PATH, on="mesh_textured").json()
    assert on_fused["source"]["file"] == "mesh.ply"
    assert add(client, pid, rec, "path", PATH).json()["source"]["file"] == "mesh_dense.glb"
    rec = apart(app, pid, ("mesh_dense",))
    assert code_of(add(client, pid, rec, "path", PATH, on="mesh_textured")) == "other_frame"


def test_a_pass_that_is_no_longer_shown_is_read_only(client, app, pid):
    old = fake_pass(app, pid)
    sid = add(client, pid, old, "path", PATH).json()["id"]
    fake_pass(app, pid)
    assert code_of(add(client, pid, old, "path", PATH), 409) == "earlier_pass"
    (row,) = listed(client, pid)
    assert row["current"] is False and row["state"] == "done" and row["id"] == sid


def test_a_changed_mesh_works_the_figure_out_again(client, app, pid):
    rec = fake_pass(app, pid)
    row = made(client, pid, rec, "volume", {"corners": RIM})
    assert figures(row)["above"]["value"] == pytest.approx(4.0, rel=0.02)
    folder = app.state.store.get(pid).reconstruction(rec)
    from shape_helpers import write_glb

    write_glb(folder / "products" / "mesh_dense.glb", grid(0, 4, 0, 4, 80))
    again = listed(client, pid)[0]
    assert again["state"] in ("working", "done")
    from shape_helpers import waited

    assert figures(waited(client, pid, row["id"]))["above"]["value"] == pytest.approx(0, abs=1e-9)


# 3. Up and level


def test_level_is_refused_where_the_pass_does_not_know_how_sure_up_is(client, app, pid):
    rec = fake_pass(app, pid)
    below = {"point": spots([[2, 2, 1]])[0], "below": spots([[0.5, 0.5, 0]])[0]}
    assert code_of(add(client, pid, rec, "height", below)) == "level_unknown"
    wall = spots([[0, 0, 0], [1, 0, 0], [0, 0, 1]])
    assert code_of(add(client, pid, rec, "angle", {"plane": wall})) == "level_unknown"
    row = made(client, pid, rec, "area", {"corners": square(0.1, 0.9, 0.1, 0.9)})
    assert set(figures(row)) == {"surface"} and "level_unknown" in notes(row)


def test_three_spots_of_floor_give_level(client, app, pid):
    rec = fake_pass(app, pid)
    below = {"point": spots([[2, 2, 1]])[0], "below": spots([[0.5, 0.5, 0]])[0], "floor": FLOOR}
    row = made(client, pid, rec, "height", below)
    assert figures(row)["height"]["value"] == pytest.approx(1.0, rel=0.02)
    assert figures(row)["height"]["plus_minus"] > 0
    wall = spots([[0, 0, 0], [1, 0, 0], [0, 0, 1]])
    row = made(client, pid, rec, "angle", {"plane": wall, "floor": FLOOR})
    assert figures(row)["angle"] == {
        "figure": "angle",
        "title": "Angle from level",
        "value": 90.0,
        "unit": "deg",
        "plus_minus": figures(row)["angle"]["plus_minus"],
        "range": None,
    }
    row = made(client, pid, rec, "area", {"corners": square(0.1, 0.9, 0.1, 0.9), "floor": FLOOR})
    assert figures(row)["seen_from_above"]["value"] == pytest.approx(0.64, rel=0.02)


def test_a_floor_picked_too_loosely_gives_no_level(client, app, pid):
    rec = fake_pass(app, pid)
    loose = spots([[0, 0, 0], [0.5, 0, 0], [0, 0.5, 0]], detail=0.2, pixel=0.01)
    wall = spots([[0, 0, 0], [1, 0, 0], [0, 0, 1]])
    got = add(client, pid, rec, "angle", {"plane": wall, "floor": loose})
    assert code_of(got) in ("level_unknown", "in_a_line", "too_close")


def test_a_height_above_a_plane_needs_no_level(client, app, pid):
    rec = fake_pass(app, pid)
    row = made(client, pid, rec, "height", {"point": spots([[2, 2, 1]])[0], "plane": FLOOR})
    assert figures(row)["height"]["value"] == pytest.approx(1.0, rel=0.02)


def test_a_dense_mesh_whose_up_was_not_checked_gives_no_level_figure(client, app, pid):
    from recon.stages.datasheet import UP_NOT_CHECKED

    rec = fake_pass(app, pid, limits=[UP_NOT_CHECKED])
    below = {"point": spots([[2, 2, 1]])[0], "below": spots([[0.5, 0.5, 0]])[0], "floor": FLOOR}
    assert figures(made(client, pid, rec, "height", below))["height"]["value"] > 0
    assert code_of(add(client, pid, rec, "height", below | {"floor": None})) == "bad_shape"
    assert code_of(add(client, pid, rec, "volume", {"corners": RIM})) == "up_not_checked"
    ends = {"ends": spots([[0, 2, 0], [4, 2, 0]])}
    assert code_of(add(client, pid, rec, "section", ends)) == "up_not_checked"
    row = made(client, pid, rec, "area", {"corners": FLOOR})
    assert set(figures(row)) == {"surface"} and "up_not_checked" in notes(row)
    row = made(client, pid, rec, "area", {"corners": FLOOR, "floor": FLOOR})
    assert set(figures(row)) == {"surface", "seen_from_above"}
    row = made(client, pid, rec, "height", {"point": spots([[2, 2, -1]])[0], "plane": FLOOR})
    assert figures(row)["height"]["value"] == pytest.approx(1.0, rel=0.02)
    assert "side_unknown" in notes(row)


def test_a_model_that_was_not_turned_upright_gives_no_level_figure(client, app, pid):
    rec = fake_pass(app, pid, sfm={"upright": {"determined": False}}, frame={"name": "model"})
    assert code_of(add(client, pid, rec, "volume", {"corners": RIM})) == "up_unknown"


# 4 and 5. Computing and honesty


def test_volume_area_and_section_are_worked_out_and_sized(client, app, pid):
    rec = fake_pass(app, pid)
    volume = made(client, pid, rec, "volume", {"corners": RIM})
    assert volume["state"] == "done", volume
    assert figures(volume)["above"]["unit"] == "u3"
    assert figures(volume)["below"]["value"] == pytest.approx(0, abs=0.01)
    section = made(client, pid, rec, "section", {"ends": spots([[0, 2, 0], [4, 2, 0]])})
    assert figures(section)["width"]["value"] == pytest.approx(4.0, rel=0.01)
    assert figures(section)["height"]["value"] == pytest.approx(1.0, rel=0.01)
    assert figures(section)["width"]["plus_minus"] is None and "up_estimated" in notes(section)
    refer(client, pid, rec, 2.0)
    rows = {r["kind"]: r for r in listed(client, pid)}
    above = figures(rows["volume"])["above"]
    assert above["unit"] == "m3" and above["value"] == pytest.approx(32.0, rel=0.02)
    assert above["plus_minus"] > 0
    assert figures(rows["section"])["width"]["value"] == pytest.approx(8.0, rel=0.01)


def test_the_outline_for_drawing(client, app, pid):
    rec = fake_pass(app, pid, block_on_floor(skip=lambda x, y: (x < 1.3) & (y < 1.3)))
    volume = made(client, pid, rec, "volume", {"corners": RIM})
    got = client.get(f"{API}/projects/{pid}/shapes/{volume['id']}/outline").json()
    holes = got["surface"]
    assert holes["nx"] <= 128 and holes["ny"] <= 128 and holes["empty"]
    assert len(holes["u"]) == 3 and holes["cell"] > 0 and got["polylines"] is None
    section = made(client, pid, rec, "section", {"ends": spots([[0, 2, 0], [4, 2, 0]])})
    got = client.get(f"{API}/projects/{pid}/shapes/{section['id']}/outline").json()
    (line, *_) = got["polylines"]
    assert len(line["points"][0]) == 3 and line["closed"] is False and got["capped"] is False
    sid = add(client, pid, rec, "path", PATH).json()["id"]
    got = client.get(f"{API}/projects/{pid}/shapes/{sid}/outline").json()
    assert got["polylines"] is None and got["surface"] is None


def floor_with_hole(share):
    from recon.shapes.mesh import mesh_of

    mesh = grid(0, 1, 0, 1, 200)
    centre = mesh.vertices[mesh.triangles].mean(axis=1)
    side = 0.8 * math.sqrt(share)
    cut = (abs(centre[:, 0] - 0.5) < side / 2) & (abs(centre[:, 1] - 0.5) < side / 2)
    return mesh_of(mesh.vertices, mesh.triangles[~cut])


@pytest.mark.parametrize("kind", ["area", "volume"])
def test_more_than_a_fifth_without_surface_gives_no_figure_and_says_the_share(
    client, app, pid, kind
):
    rec = fake_pass(app, pid, floor_with_hole(0.35))
    row = made(client, pid, rec, kind, {"corners": FLOOR})
    assert row["state"] == "refused" and row["figures"] == []
    # The cut follows whole triangles and lands by 34.5%: which way that rounds is the machine's.
    assert row["reason"]["code"] == "mostly_holes"
    assert row["reason"]["text"].split("%")[0] in ("34", "35")


def test_some_holes_give_a_volume_as_a_range_with_no_plus_minus(client, app, pid):
    rec = fake_pass(app, pid, floor_with_hole(0.08))
    refer(client, pid, rec, 2.0)
    row = made(client, pid, rec, "volume", {"corners": FLOOR})
    for f in row["figures"]:
        assert f["value"] is None and f["plus_minus"] is None
        low, high = f["range"]
        assert low <= high
    assert any("8" in n["text"] and n["code"] == "holes_range" for n in row["notes"])


def test_a_range_covers_the_size_and_the_clicks_and_not_the_holes_alone():
    """Holes alone gave "between 5.84 and 6.04" where the size was 5% uncertain: a volume is then
    uncertain by 15%, whatever the holes do."""
    from recon.service import shape_figures
    from recon.shapes.figure import Size

    one = {"raw": 6.0, "raw_sigma": 0.0, "reasons": []}
    none = {"raw": 0.0, "raw_sigma": 0.0, "reasons": []}
    found = {
        "kind": "volume", "empty_share": 0.04, "reasons": ["holes"], "told": True,
        "twice_share": 0.0, "unjoined_share": 0.0, "widest_hole": 0.1,
        "above": one, "below": none, "above_range": (5.9, 6.1), "below_range": (0.0, 0.0),
    }  # fmt: skip
    ranges = [
        {f["figure"]: f["range"] for f in shape_figures._volume_figures(None, found, s).figures}
        for s in (Size(1.0, 0.025), Size(1.0, None))
    ]
    low, high = ranges[0]["above"]
    assert low == pytest.approx(5.9 * 0.85, abs=0.11) and high == pytest.approx(
        6.1 * 1.15, abs=0.11
    )
    assert ranges[0]["below"] == [0.0, 0.0]
    assert ranges[1]["above"] == [5.9, 6.1]  # not known, which a note says
    found["above"] = one | {"raw_sigma": 0.5}
    low, high = shape_figures._volume_figures(None, found, Size(1.0, None)).figures[0]["range"]
    assert low <= 4.9 and high >= 7.1


def test_some_holes_give_an_area_of_what_is_there_and_the_share_not_counted(client, app, pid):
    rec = fake_pass(app, pid, floor_with_hole(0.08))
    refer(client, pid, rec, 2.0)
    row = made(client, pid, rec, "area", {"corners": FLOOR})
    surface = figures(row)["surface"]
    assert surface["value"] == pytest.approx(4 * 0.64 * 0.92, rel=0.02)
    assert surface["plus_minus"] is None
    assert any("8" in n["text"] and n["code"] == "holes" for n in row["notes"])


def test_a_rough_surface_gives_the_coarse_copys_area_and_says_so(client, app, pid):
    import numpy as np

    noisy = grid(0, 1, 0, 1, 300, lambda x, y: np.random.default_rng(1).normal(0, 0.004, x.shape))
    rec = fake_pass(app, pid, noisy)
    row = made(client, pid, rec, "area", {"corners": FLOOR})
    assert "rough_surface" in notes(row)
    assert figures(row)["surface"]["value"] < 0.9
    assert any("smoothed copy" in n["text"] for n in row["notes"])


def test_a_size_from_gps_has_no_plus_minus(client, app, pid):
    gps = {"usable": True, "uncertainty_rel": 0.003}
    rec = fake_pass(app, pid, scale={"state": "metric-from-priors", "gps": gps})
    row = made(client, pid, rec, "path", PATH)
    (f,) = row["figures"]
    assert f["unit"] == "m" and f["plus_minus"] is None and "size_gps" in notes(row)


def test_a_size_with_no_figure_of_how_sure_has_no_plus_minus(client, app, pid):
    rec = fake_pass(app, pid, state="metric-from-priors")
    (f,) = made(client, pid, rec, "path", PATH)["figures"]
    assert f["plus_minus"] is None


def test_the_size_of_the_other_frame_is_not_used(client, app, pid):
    entries = [
        {"kind": "mesh", "file": "products/mesh.glb", "frame": "the device's", "unit": "m"},
        {"kind": "mesh_dense", "file": "products/mesh_dense.glb", "unit": "model units"},
    ]
    rec = fake_pass(
        app, pid, state="metric-from-priors", products=entries, mesh={"unit": "m"}, **TWO_FRAMES
    )
    row = made(client, pid, rec, "path", PATH)
    assert row["figures"][0]["unit"] == "u" and "size_other_frame" in notes(row)


# 6. Who reads what


def test_a_phone_reads_figures_and_sentences_only(client, app, pid):
    rec = fake_pass(app, pid)
    sid = add(client, pid, rec, "path", PATH).json()["id"]
    other = phone(client)
    (row,) = other.get(f"{API}/projects/{pid}/shapes").json()["shapes"]
    assert set(row) == {
        "id", "kind", "name", "visible", "created_at", "current", "state", "reason", "figures",
        "notes", "covers", "size_from",
    }  # fmt: skip
    assert add(other, pid, rec, "path", PATH).status_code == 403
    assert other.patch(f"{API}/projects/{pid}/shapes/{sid}", json={}).status_code == 403
    assert other.delete(f"{API}/projects/{pid}/shapes/{sid}").status_code == 403
    assert other.post(f"{API}/projects/{pid}/shapes/{sid}/retry").status_code == 403
    assert other.post(f"{API}/projects/{pid}/shapes/{sid}/cancel").status_code == 403
    assert other.get(f"{API}/projects/{pid}/shapes/{sid}/outline").status_code == 403
    assert other.get(f"{API}/projects/{pid}/measurements.csv").status_code == 403


def table(text):
    return list(csv.DictReader(io.StringIO(text)))


def test_one_table_of_distances_and_shapes_guarded_against_formulas(client, app, pid):
    rec = fake_pass(app, pid)
    body = {"reconstruction": rec, "a": [0, 0, 0], "b": [1, 0, 0], "name": "=HYPERLINK(1)"}
    assert client.post(f"{API}/projects/{pid}/measurements", json=body).status_code == 201
    add(client, pid, rec, "path", PATH, name="+1+1")
    made(client, pid, rec, "volume", {"corners": RIM}, name="@SUM(A1)")
    add(client, pid, rec, "path", PATH, name="-cmd")
    refer(client, pid, rec, 2.0)
    got = client.get(f"{API}/projects/{pid}/measurements.csv")
    assert got.status_code == 200 and got.headers["content-type"].startswith("text/csv")
    rows = table(got.text)
    assert list(rows[0]) == [
        "name", "kind", "value", "unit", "plus_minus", "range_low", "range_high",
        "size_rests_on", "notes",
    ]  # fmt: skip
    assert {r["name"] for r in rows} == {"'=HYPERLINK(1)", "'+1+1", "'@SUM(A1)", "'-cmd"}
    assert [r["kind"] for r in rows] == [
        "distance", "path", "volume above", "volume below", "path",
    ]  # fmt: skip
    assert float(rows[0]["value"]) == pytest.approx(2.0) and rows[0]["unit"] == "m"
    assert float(rows[0]["plus_minus"]) > 0 and "distance" in rows[0]["size_rests_on"]


def test_the_table_goes_with_the_exported_model_for_the_owner(client, app, pid):
    rec = fake_pass(app, pid, block_on_floor())
    add(client, pid, rec, "path", PATH, name="Edge")
    url = f"{API}/projects/{pid}/model-export?formats=glb&product=mesh_dense"
    got = client.get(url)
    assert got.status_code == 200, got.text
    with zipfile.ZipFile(io.BytesIO(got.content)) as z:
        assert "Edge" in z.read("measurements.csv").decode()
    other = phone(client).get(url)
    assert other.status_code == 200, other.text
    with zipfile.ZipFile(io.BytesIO(other.content)) as z:
        assert "measurements.csv" not in z.namelist()


def test_a_share_and_an_agent_get_nothing_new(client, app, pid):
    from recon.service.auth import AGENT_ROUTES, ROUTES

    assert not [k for k in AGENT_ROUTES if "shapes" in k[1]]
    assert {p for (m, p), who in ROUTES.items() if who == "phone" and "shapes" in p} == {
        "/api/v1/projects/{project_id}/shapes"
    }
    assert AUTH


# 1 and 7. Shapes stay, and change with the size


def test_export_and_import_keep_the_figures(client, app, pid, tmp_path):
    from recon.project.store import ProjectStore

    rec = fake_pass(app, pid)
    row = made(client, pid, rec, "volume", {"corners": RIM})
    out = app.state.store.export(pid, tmp_path / "box.recce.zip")
    friend = ProjectStore(tmp_path / "friend").import_archive(out)
    (held,) = shapes.listed(friend)
    assert held["id"] == row["id"] and held["result"]["state"] == "done"


def test_no_shape_touches_points_marks_or_what_was_served(client, app, pid):
    rec = fake_pass(app, pid)
    made(client, pid, rec, "volume", {"corners": RIM})
    project = app.state.store.get(pid)
    assert not [f for f in (project.path / "references").rglob("*") if f.is_file()]
