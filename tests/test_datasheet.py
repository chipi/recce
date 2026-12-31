"""The full pass's datasheet stage."""

import hashlib
import json

import numpy as np
import pytest
import trimesh
from PIL import Image, ImageFile
from trimesh.visual.material import PBRMaterial
from trimesh.visual.texture import TextureVisuals

from recon import pass_outcome
from recon.capture_set import YUP_TO_ZUP
from recon.stages import datasheet


def test_a_photo_only_pass_counts_what_colmap_registered(tmp_path):
    """Without depth the preview places nothing; COLMAP's model says how many photographs it
    placed (the no-LiDAR desk showed 0 of 89 when COLMAP registered 88, 2026-12-24)."""
    glb = tmp_path / "dense.glb"
    glb.write_bytes(trimesh.creation.box().export(file_type="glb"))
    stats = tmp_path / "sfm.json"
    stats.write_text(json.dumps({"images": 88, "photos": 89, "points": 1000, "scale": "arbitrary"}))
    out = datasheet.run(
        {"mesh_dense_glb": glb, "sfm_stats": stats}, {"counts": {"photos": 89}}, tmp_path
    )
    sheet = json.loads(next(iter(out.values())).read_text())
    assert sheet["registration"] == {"photos": 89, "registered": 88}


def test_a_photo_only_pass_sized_by_markers_says_so(tmp_path):
    glb = tmp_path / "dense.glb"
    glb.write_bytes(trimesh.creation.box().export(file_type="glb"))
    stats = tmp_path / "sfm.json"
    stats.write_text(json.dumps({"images": 40, "scale": "scaled-by-markers", "markers": {
        "metres_per_unit": 0.4, "spread": None, "from": "bars", "bars": 1, "markers": 2,
        "check": 0.004}}))  # fmt: skip
    out = datasheet.run({"mesh_dense_glb": glb, "sfm_stats": stats}, {}, tmp_path)
    sheet = json.loads(next(iter(out.values())).read_text())
    assert sheet["scale"]["state"] == "scaled-by-markers"
    assert sheet["scale"]["markers"]["metres_per_unit"] == 0.4
    assert sheet["mesh"]["unit"] == "m"
    assert "agree within 0.4%" in sheet["scale"]["statement"]


@pytest.mark.parametrize("workflow", [{"id": "drone", "version": 2}, None])
def test_the_datasheet_says_which_workflow_made_it(tmp_path, workflow):
    glb = tmp_path / "dense.glb"
    glb.write_bytes(trimesh.creation.box().export(file_type="glb"))
    params = {"workflow": workflow} if workflow else {}
    out = datasheet.run({"mesh_dense_glb": glb}, params, tmp_path)
    sheet = json.loads(out["datasheet"].read_text())
    assert sheet.get("provenance") == ({"workflow": workflow} if workflow else None)


def test_a_dense_only_pass_from_phone_poses_keeps_the_phones_scale(tmp_path):
    """A LiDAR capture whose workflow makes only the dense mesh is still in the phone's metres
    (the desk came out 'size unknown', 2026-12-24): the model is built at the phone's poses."""
    glb = tmp_path / "dense.glb"
    glb.write_bytes(trimesh.creation.box().export(file_type="glb"))
    stats = tmp_path / "sfm.json"
    stats.write_text(
        json.dumps({"images": 83, "points": 1000})
    )  # built at given poses: no scale key
    preview = tmp_path / "preview.json"
    preview.write_text(json.dumps({"scale_state": "metric-from-priors", "cameras": []}))
    out = datasheet.run(
        {"mesh_dense_glb": glb, "sfm_stats": stats, "preview": preview}, {}, tmp_path
    )
    sheet = json.loads(next(iter(out.values())).read_text())
    assert sheet["scale"]["state"] == "metric-from-priors" and sheet["mesh"]["unit"] == "m"


def _sheet_of(tmp_path, stats: dict, photos: int) -> dict:
    glb = tmp_path / "dense.glb"
    glb.write_bytes(trimesh.creation.box().export(file_type="glb"))
    path = tmp_path / "sfm.json"
    path.write_text(json.dumps(stats))
    out = datasheet.run(
        {"mesh_dense_glb": glb, "sfm_stats": path}, {"counts": {"photos": photos}}, tmp_path
    )
    return json.loads(out["datasheet"].read_text())


def test_a_pass_that_places_few_of_its_photographs_says_so_first(tmp_path):
    models = [{"images": 31}, {"images": 40}, {"images": 12}]
    sheet = _sheet_of(tmp_path, {"images": 31, "models": models}, 155)
    assert sheet["limits"][0] == (
        "A poor result: 31 of 155 photographs placed (20%); 124 are not in the model."
    )
    assert sheet["limits"][1] == (
        "Only 31 of 155 photographs could be placed: the others did not connect to them. The "
        "model covers what those 31 saw. The photographs fell into 3 pieces that do not connect; "
        "the model is the largest (31 photographs); the others hold 40 and 12."
    )
    assert sheet["registration"] == {"photos": 155, "registered": 31, "share": 0.2, "pieces": 3}


def test_a_pass_that_places_most_of_its_photographs_only_states_the_share(tmp_path):
    sheet = _sheet_of(tmp_path, {"images": 143, "models": [{"images": 143}]}, 149)
    assert not any("could be placed" in line for line in sheet["limits"])
    assert sheet["registration"]["share"] == 0.96 and sheet["registration"]["pieces"] == 1


def _textured_glb(path, pieces=2):
    """A dense mesh as OpenMVS writes a large one: a texture of its own per piece, each piece
    placed by its node."""
    scene = trimesh.Scene()
    for k in range(pieces):
        box = trimesh.creation.box(extents=(1.0, 2.0 + k, 3.0))
        material = PBRMaterial(baseColorTexture=Image.new("RGB", (64, 64), (k * 40, 90, 90)))
        box.visual = TextureVisuals(uv=np.zeros((len(box.vertices), 2)), material=material)
        move = trimesh.transformations.rotation_matrix(0.3 * k, (1, 2, 3))
        move[:3, 3] = (5 * k, 0.123456, -k)
        scene.add_geometry(box, geom_name=f"piece{k}", transform=move)
    path.write_bytes(scene.export(file_type="glb"))
    return path


def _as_trimesh_reads_it(path, file_type):
    """The counts and box the datasheet stated when it loaded the whole mesh (stage version 12)."""
    mesh = trimesh.load(path, file_type=file_type, force="mesh", process=False)
    verts = np.asarray(mesh.vertices)
    if file_type == "glb":
        verts = verts @ np.array(YUP_TO_ZUP).T
    return {
        "vertices": len(verts),
        "triangles": len(mesh.faces),
        "bbox_min": verts.min(axis=0).round(4).tolist(),
        "bbox_max": verts.max(axis=0).round(4).tolist(),
    }


def test_a_textured_mesh_is_measured_without_decoding_its_textures(tmp_path, monkeypatch):
    """A 3 GB node was OOM-killed in this stage (2026-12-25): loading the dense mesh as one
    packed every texture into an atlas, 13 GB for four of 8192 px."""
    glb = _textured_glb(tmp_path / "dense")
    want = _as_trimesh_reads_it(glb, "glb")
    decoded = []
    load = ImageFile.ImageFile.load

    def counting(image):
        decoded.append(image.size)
        return load(image)

    monkeypatch.setattr(ImageFile.ImageFile, "load", counting)
    sheet = json.loads(
        datasheet.run({"mesh_dense_glb": glb}, {}, tmp_path)["datasheet"].read_text()
    )
    assert decoded == []
    assert {k: sheet["mesh"][k] for k in want} == want
    assert sheet["products"][0]["sha256"] == hashlib.sha256(glb.read_bytes()).hexdigest()


@pytest.mark.parametrize("encoding", ["binary", "ascii"])
def test_the_fused_mesh_is_measured_as_before(tmp_path, encoding):
    ball = trimesh.creation.icosphere(subdivisions=3, radius=1.234567)
    ball.apply_translation((0.5, -2, 7))
    ball.visual.vertex_colors = [90, 120, 150, 255]
    ply = tmp_path / "mesh"
    ply.write_bytes(ball.export(file_type="ply", encoding=encoding))
    want = _as_trimesh_reads_it(ply, "ply")
    out = datasheet.run({"mesh_ply": ply, "mesh_glb": ply}, {}, tmp_path)
    sheet = json.loads(out["datasheet"].read_text())
    assert {k: sheet["mesh"][k] for k in want} == want


@pytest.mark.parametrize(
    ("relaxed", "sentence"),
    [
        (
            ["r/a"],
            "1 photograph was placed with relaxed thresholds; its position is less certain.",
        ),
        (
            ["r/a", "r/b"],
            "2 photographs were placed with relaxed thresholds; their positions are less certain.",
        ),
    ],
)
def test_the_datasheet_lists_photographs_placed_with_relaxed_thresholds(
    tmp_path, relaxed, sentence
):
    stats = {"images": 9, "models": [{"images": 9}], "relaxed": relaxed}
    sheet = _sheet_of(tmp_path, stats, 10)
    assert sheet["registration"]["relaxed"] == relaxed
    assert sentence in sheet["limits"]


def test_a_pass_with_none_relaxed_says_nothing_of_them(tmp_path):
    sheet = _sheet_of(tmp_path, {"images": 9, "models": [{"images": 9}], "relaxed": []}, 10)
    assert "relaxed" not in sheet["registration"]
    assert not any("relaxed" in line for line in sheet["limits"])


@pytest.mark.parametrize(
    ("guarded", "sentence"),
    [
        (0, None),
        (1, "1 photograph was left out because too few points held it."),
        (3, "3 photographs were left out because too few points held them."),
    ],
)
def test_the_datasheet_says_the_feature_search_and_what_the_guard_left_out(
    tmp_path, guarded, sentence
):
    stats = {"images": 9, "models": [{"images": 9}], "sift": "thorough", "guarded": guarded}
    sheet = _sheet_of(tmp_path, stats, 10)
    assert sheet["registration"]["sift"] == "thorough"
    assert sheet["registration"]["guarded"] == guarded
    said = [line for line in sheet["limits"] if "too few points" in line]
    assert said == ([sentence] if sentence else [])
    assert not any("processor" in line for line in sheet["limits"])


def test_the_datasheet_says_when_the_graphics_card_was_not_used_to_look(tmp_path):
    stats = {"images": 9, "models": [{"images": 9}], "sift": "thorough", "sift_on_cpu": True}
    assert any("processor" in line for line in _sheet_of(tmp_path, stats, 9)["limits"])


def _sheet_with(tmp_path, sfm: dict, params: dict | None = None) -> dict:
    glb = tmp_path / "dense.glb"
    glb.write_bytes(trimesh.creation.box().export(file_type="glb"))
    stats = tmp_path / "sfm.json"
    stats.write_text(json.dumps(sfm))
    out = datasheet.run({"mesh_dense_glb": glb, "sfm_stats": stats}, params or {}, tmp_path)
    return json.loads(out["datasheet"].read_text())


def test_a_marker_scale_states_what_it_assumes_and_never_true_size(tmp_path):
    sheet = _sheet_with(tmp_path, {"images": 40, "scale": "scaled-by-markers", "markers": {
        "metres_per_unit": 0.4, "spread": None, "from": "bars", "bars": 1, "markers": 2,
        "check": 0.004}})  # fmt: skip
    assert sheet["scale"]["statement"] == (
        "Sized from 2 printed markers, assuming the sheet was printed at 100% and lies flat;"
        " they agree within 0.4%."
    )
    assert "True size" not in json.dumps(sheet)


def test_a_refused_marker_scale_is_said_in_plain_words(tmp_path):
    sheet = _sheet_with(tmp_path, {"images": 40, "scale": "arbitrary", "marker_check": {
        "refused": True, "check": 1.4, "markers": 2, "bars": 1,
        "disagreeing": ["the bar between markers 0 and 1 (140.0% off)"]}})  # fmt: skip
    assert sheet["scale"]["state"] == "arbitrary" and "markers" not in sheet["scale"]
    assert any(
        "not used" in line and "the bar between markers 0 and 1" in line for line in sheet["limits"]
    )


def test_any_photograph_left_out_and_any_second_piece_is_said(tmp_path):
    """82 of 100 placed in two pieces held only the coverage and scale limits (review, M3)."""
    models = [{"images": 96}, {"images": 3}]
    sheet = _sheet_with(tmp_path, {"images": 96, "models": models}, {"counts": {"photos": 100}})
    assert "4 of 100 photographs are not in the model." in sheet["limits"]
    assert (
        "The photographs fell into 2 pieces that do not connect; the model is the largest (96"
        " photographs); the other holds 3." in sheet["limits"]
    )
    most = {"images": 19, "models": [{"images": 19}]}
    one = _sheet_with(tmp_path, most, {"counts": {"photos": 20}})
    assert "1 of 20 photographs is not in the model." in one["limits"]


def test_an_undetermined_focal_length_is_a_limit_and_weakens_the_size(tmp_path):
    focal = {"state": "undetermined", "pixels": 1150.0, "parallel_views": True}
    sheet = _sheet_with(tmp_path, {"images": 12, "scale": "scaled-by-markers", "focal": focal,
        "markers": {"markers": 2, "check": 0.004, "bars": 1, "from": "bars",
                    "metres_per_unit": 0.4}})  # fmt: skip
    assert sheet["focal"]["state"] == "undetermined"
    assert (
        "These photographs all look the same way, so the focal length and with it depths and"
        " heights are not determined: they may be off by tens of percent. Add photographs tilted"
        " 20 to 30 degrees." in sheet["limits"]
    )
    assert sheet["scale"]["statement"].endswith("heights and depths do not.")


def test_an_underwater_workflow_says_refraction_is_not_modelled(tmp_path):
    focal = {"state": "from-prior", "pixels": 900.0}
    params = {"workflow": {"id": "uw-dslr", "version": 1}}
    sheet = _sheet_with(tmp_path, {"images": 12, "focal": focal}, params)
    assert any(line.startswith("Refraction at the housing's port") for line in sheet["limits"])
    assert sheet["focal"]["state"] == "undetermined"  # the file's focal length is the in-air one


def test_a_pass_without_a_mesh_states_nothing_of_one(tmp_path):
    out = datasheet.run({}, {}, tmp_path)
    assert "mesh" not in json.loads(out["datasheet"].read_text())


def test_video_estimated_up_and_skipped_guided_matching_are_said(tmp_path):
    upright = {"determined": True, "method": "level camera axes", "confidence": 0.9,
               "from": "how the camera was held"}  # fmt: skip
    sheet = _sheet_with(tmp_path, {"images": 12, "upright": upright, "video_frames": 12,
                                   "matching": {"guided": False, "strategy": "exhaustive"},
                                   "versions": {"pycolmap": "4.2.1"}})  # fmt: skip
    said = " ".join(sheet["limits"])
    assert "estimated from how the camera was held, not measured" in said
    assert "read line by line" in said and "second search for matches" in said
    assert sheet["provenance"]["versions"] == {"pycolmap": "4.2.1"}


@pytest.mark.parametrize(
    "state,sentence,caveat",
    [
        (
            "undetermined",
            "The photographs' test of the focal length could not be completed, so it is not known"
            " whether they hold it: depths and heights may be off by tens of percent.",
            "the test of the focal length could not be completed",
        ),
        (
            "from-prior",
            "The focal length is taken from the camera's file. The photographs' test of it could"
            " not be completed, so it is not known whether they hold it: a wrong value there"
            " changes depths and heights by the same share.",
            "the focal length is taken from the camera's file; the photographs' test of it could"
            " not be completed",
        ),
    ],
)
def test_a_focal_test_that_could_not_be_completed_is_not_called_a_failed_one(
    tmp_path, state, sentence, caveat
):
    focal = {"state": state, "pixels": 900.0, "error_rise": None, "refits_failed": 2}
    outcome = pass_outcome.judge(12, 12, focal=state)
    sfm = {"images": 12, "scale": "scaled-by-markers", "focal": focal, "outcome": outcome,
           "markers": {"markers": 2, "check": 0.004, "bars": 1, "from": "bars",
                       "metres_per_unit": 0.4}}  # fmt: skip
    sheet = _sheet_with(tmp_path, sfm, {"counts": {"photos": 12}})
    said = " ".join(sheet["limits"])
    assert sentence in sheet["limits"]
    assert "do not show how long" not in said and "cannot check" not in said
    assert "not determined" not in said
    assert sheet["outcome"]["reasons"] == [caveat]
    if state == "undetermined":
        assert sheet["scale"]["statement"].endswith("heights and depths may not.")


def test_parallel_views_keep_their_advice_when_the_focal_test_could_not_be_completed(tmp_path):
    focal = {"state": "undetermined", "refits_failed": 2, "parallel_views": True}
    sheet = _sheet_with(tmp_path, {"images": 12, "focal": focal})
    assert any(
        "could not be completed" in line and line.endswith("tilted 20 to 30 degrees.")
        for line in sheet["limits"]
    )


@pytest.mark.parametrize("failed", [0, 1])
def test_one_failed_re_fit_changes_no_words(tmp_path, failed):
    focal = {"state": "undetermined", "refits_failed": failed}
    sheet = _sheet_with(tmp_path, {"images": 12, "focal": focal})
    said = " ".join(sheet["limits"])
    assert "do not show how long" in said and "could not be completed" not in said


@pytest.mark.parametrize("said", ["[1, 2]", '"faces"', "7", "null", "not json"])
def test_dense_statistics_that_are_no_object_do_not_fail_the_sheet(tmp_path, said):
    glb = tmp_path / "dense.glb"
    glb.write_bytes(trimesh.creation.box().export(file_type="glb"))
    stats = tmp_path / "stats.json"
    stats.write_text(said)

    out = datasheet.run(
        {"mesh_dense_glb": glb, "mesh_dense_stats": stats}, {"counts": {"photos": 3}}, tmp_path
    )

    sheet = json.loads(out["datasheet"].read_text())
    assert not any("dense mesh was made with" in line for line in sheet["limits"])


_UNCONFIRMED = (
    "The live preview did not confirm the lens type taken from the maker's name: no result of it"
    " went with this pass."
)


_NAME_ALONE = "The lens type rests on the maker's name alone."


@pytest.mark.parametrize(
    ("why", "said", "not_said"),
    [
        ("no preview", _NAME_ALONE, _UNCONFIRMED),
        ("preview rebuilding", _UNCONFIRMED, _NAME_ALONE),
        ("nothing placed in the preview", _UNCONFIRMED, _NAME_ALONE),
        ("no model in the stored preview", _UNCONFIRMED, _NAME_ALONE),
        ("the stored preview's database was locked", _UNCONFIRMED, _NAME_ALONE),
    ],
)
def test_the_guessed_lens_line_presumes_no_preview_where_there_was_none(
    tmp_path, why, said, not_said
):
    camera = {"camera": "GoPro HERO10", "chosen_by": "camera maker", "model": "OPENCV_FISHEYE"}
    stats = {"images": 9, "cameras": [camera], "preview": {"sent": False, "why": why}}

    limits = _sheet_of(tmp_path, stats, 9)["limits"]

    assert said in limits and not_said not in limits


@pytest.mark.parametrize(
    ("chosen_by", "preview", "said"),
    [
        ("camera maker", {"sent": False, "why": "preview rebuilding"}, True),
        ("camera maker", None, False),
        ("camera maker", {"placed": 1, "photos": 9, "model": "SIMPLE_RADIAL"}, False),
        ("lens name", {"sent": False, "why": "no preview"}, False),
    ],
)
def test_a_guessed_lens_without_the_previews_evidence_is_said(tmp_path, chosen_by, preview, said):
    camera = {"camera": "GoPro HERO10", "chosen_by": chosen_by, "model": "OPENCV_FISHEYE"}
    stats = {"images": 9, "cameras": [camera]} | ({"preview": preview} if preview else {})

    sheet = _sheet_of(tmp_path, stats, 9)

    assert (_UNCONFIRMED in sheet["limits"]) is said


@pytest.mark.parametrize(
    ("count", "sentence"),
    [
        (0, None),
        (1, "1 photograph rests on few points and was not confirmed."),
        (7, "7 photographs rest on few points and were not confirmed."),
    ],
)
def test_the_datasheet_says_how_many_weak_photographs_went_unjudged(tmp_path, count, sentence):
    weak = {"photographs": count} | ({"not_confirmed": count} if count else {})
    sheet = _sheet_of(tmp_path, {"images": 9, "weak": weak}, 9)

    found = [line for line in sheet["limits"] if "few points" in line]
    assert found == ([sentence] if sentence else [])


def test_the_cut_of_the_dense_mesh_is_said(tmp_path):
    from recon.stages.datasheet import _say_dense_cut

    stats = tmp_path / "stats.json"
    inputs = {"mesh_dense_glb": stats, "mesh_dense_stats": stats}

    def said(cut):
        stats.write_text(json.dumps({"cut": cut}))
        limits: list[str] = []
        _say_dense_cut(inputs, limits)
        return limits

    none = {"area_share": 0.0, "triangles": 0}
    assert said({"crop": none}) == []
    assert said({"crop": {"area_share": 0.824, "triangles": 9}}) == [
        "The mesh was cut to the volume the cameras look at; 82% lay outside it."
    ]
    assert said({"crop": {"no_subject": True}}) == [
        "The mesh was not cut to the subject: the cameras do not look at one place."
    ]
    # A stored pass of mesh/openmvs 6 also says what no camera saw: that is passed over.
    unseen = {"area_share": 0.123, "triangles": 9}
    assert said({"unseen": unseen}) == []
    assert said({"unseen": unseen, "crop": {"area_share": 0.0002, "triangles": 3}}) == [
        "The mesh was cut to the volume the cameras look at; less than 0.1% lay outside it."
    ]
    # What another node says is not trusted to be anything.
    for wrong in ({"crop": {"area_share": "1", "triangles": 1}}, {"crop": 3}, 3):
        assert said(wrong) == []


def test_the_rough_surface_is_named_in_the_datasheet(tmp_path):
    glb = tmp_path / "dense.glb"
    glb.write_bytes(trimesh.creation.box().export(file_type="glb"))
    ply = tmp_path / "rough.ply"
    ply.write_bytes(b"a surface")
    stats = tmp_path / "sfm.json"
    stats.write_text(
        json.dumps({"images": 3, "photos": 3, "rough": {"vertices": 7, "triangles": 9}})
    )
    inputs = {"mesh_dense_glb": glb, "sfm_stats": stats, "rough_ply": ply}
    sheet = json.loads(datasheet.run(inputs, {}, tmp_path)["datasheet"].read_text())
    assert sheet["rough"] == {
        "file": "rough.ply",
        "sha256": hashlib.sha256(b"a surface").hexdigest(),
        "vertices": 7,
        "triangles": 9,
    }
    assert "rough" not in [p["kind"] for p in sheet["products"]]
    del inputs["rough_ply"]
    sheet = json.loads(datasheet.run(inputs, {}, tmp_path)["datasheet"].read_text())
    assert "rough" not in sheet


@pytest.mark.parametrize(
    ("source", "extent_m", "said"),
    [
        ("bars", 1.0, None),
        (
            "bars",
            6.0,
            "about 40 times the 15 cm between the two markers, so 1 mm wrong there is 4 cm",
        ),
        (
            "marker sides",
            60.0,
            "about 1200 times the 5 cm of a marker's side, so 1 mm wrong there is 1.2 m",
        ),
    ],
)
def test_a_scene_much_larger_than_the_marker_is_told_what_an_error_there_does(
    source, extent_m, said
):
    words = datasheet._leverage({"from": source}, extent_m)
    assert (words == "") if said is None else (said in words)
