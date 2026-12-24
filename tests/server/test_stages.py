import json

import numpy as np
import pytest
import scene
import trimesh

from recon.stages import STAGES, mesh_tsdf


def _inputs(tmp_path, n=4, conf_value=2, with_images=False, cameras=True):
    d = tmp_path / "in"
    d.mkdir()
    files = {}
    snap = scene.snapshot(n)
    if not cameras:
        snap["cameras"] = []
    (d / "preview").write_text(json.dumps(snap))
    (d / "poses").write_text(
        json.dumps({p: scene.pose(i) for i, p in enumerate(scene.photo_ids(n))})
    )
    (d / "intrinsics").write_text(json.dumps({p: scene.INTRINSICS for p in scene.photo_ids(n)}))
    files["preview"], files["poses"] = d / "preview", d / "poses"
    files["intrinsics"] = d / "intrinsics"
    for pid in scene.photo_ids(n):
        (d / f"d-{pid}").write_bytes(scene.depth_png())
        (d / f"c-{pid}").write_bytes(scene.png(conf_value, np.uint8))
        files[f"depth/{pid}"], files[f"confidence/{pid}"] = d / f"d-{pid}", d / f"c-{pid}"
        if with_images:
            from PIL import Image

            Image.new("RGB", (scene.W, scene.H), (200, 30, 30)).save(d / f"i-{pid}.png")
            files[f"image/{pid}"] = d / f"i-{pid}.png"
    return files


def _run(tmp_path, params=None, **kw):
    inputs = _inputs(tmp_path, **kw)
    out = tmp_path / "out"
    out.mkdir()
    return STAGES["mesh/tsdf"].fn(inputs, params or {}, out)


def test_registry_carries_versions_and_backends():
    for stage in STAGES.values():
        assert stage.version and stage.backends and callable(stage.fn)
    # A splat needs a GPU; everything else also runs on a CPU.
    assert [n for n, s in STAGES.items() if "cpu" not in s.backends] == ["splat/brush"]


def test_cache_key_changes_with_version_inputs_and_params():
    s = STAGES["mesh/tsdf"]
    base = s.cache_key({"a": "1" * 64}, {"voxel_length": 0.02})
    assert base == s.cache_key({"a": "1" * 64}, {"voxel_length": 0.02})
    assert base != s.cache_key({"a": "2" * 64}, {"voxel_length": 0.02})
    assert base != s.cache_key({"a": "1" * 64}, {"voxel_length": 0.05})
    bumped = type(s)(s.name, str(int(s.version) + 1), s.backends, s.fn)
    assert base != bumped.cache_key({"a": "1" * 64}, {"voxel_length": 0.02})


def test_mesh_is_a_floor_in_z_up_world(tmp_path):
    out = _run(tmp_path)
    mesh = trimesh.load(out["mesh_ply"])
    assert len(mesh.faces) > 100
    lo, hi = mesh.bounds
    assert hi[0] - lo[0] > 1.2 and abs(hi[2]) < 0.05 and abs(lo[2]) < 0.05
    glb = trimesh.load(out["mesh_glb"], file_type="glb", force="mesh")
    assert abs(glb.bounds[1][1]) < 0.05  # the browser copy is y-up: the floor is at y = 0


def test_low_confidence_depth_is_dropped_by_default(tmp_path):
    with pytest.raises(ValueError, match="nothing to fuse"):
        _run(tmp_path, conf_value=1)


def test_min_confidence_param_lets_it_through(tmp_path):
    assert _run(tmp_path, {"min_confidence": 1}, conf_value=1)["mesh_ply"].exists()


@pytest.mark.parametrize("mode", ["preview", "prior"])
def test_prior_is_the_fallback_for_unregistered_photos(tmp_path, mode):
    # An empty preview registers nothing, so both modes land on the prior.
    assert _run(tmp_path, {"poses": mode}, cameras=False)["mesh_ply"].exists()


def test_no_pose_anywhere_is_an_error(tmp_path):
    inputs = _inputs(tmp_path)
    del inputs["poses"]
    (tmp_path / "out").mkdir()
    snap = json.loads(inputs["preview"].read_text())
    snap["cameras"] = []
    inputs["preview"].write_text(json.dumps(snap))
    with pytest.raises(ValueError, match="nothing to fuse"):
        mesh_tsdf.run(inputs, {}, tmp_path / "out")


def test_bad_poses_param(tmp_path):
    with pytest.raises(ValueError, match=r"params\.poses"):
        _run(tmp_path, {"poses": "magic"})


def test_working_images_colour_the_mesh(tmp_path):
    out = _run(tmp_path, with_images=True)
    colours = np.asarray(trimesh.load(out["mesh_ply"]).visual.vertex_colors)[:, :3]
    assert colours[:, 0].mean() > 150 > colours[:, 1].mean() + 100


@pytest.mark.parametrize(("mode", "floor_z"), [("preview", 0.0), ("prior", 5.0)])
def test_poses_param_chooses_which_pose_fuses(tmp_path, mode, floor_z):
    inputs = _inputs(tmp_path)
    prior = json.loads(inputs["poses"].read_text())
    for p in prior.values():
        p["position"]["z"] += 5.0  # the prior disagrees with the preview by 5 m
    inputs["poses"].write_text(json.dumps(prior))
    (tmp_path / "out").mkdir()
    out = STAGES["mesh/tsdf"].fn(inputs, {"poses": mode}, tmp_path / "out")
    mesh = trimesh.load(out["mesh_ply"])
    assert abs(mesh.bounds[1][2] - floor_z) < 0.05


def test_two_runs_with_the_same_photo_ids_both_fuse(tmp_path):
    """What the Studio sends: list records keyed by run and photo, as in a two-run project."""
    d = tmp_path / "in"
    d.mkdir()
    ids = scene.photo_ids(4)
    runs = {"run-a": range(0, 4), "run-b": range(4, 8)}
    poses, intr, cams, files = [], [], [], {}
    for run, steps in runs.items():
        for pid, i in zip(ids, steps, strict=True):
            key = {"photo_id": pid, "run_id": run}
            poses.append({**key, **scene.pose(i)})
            intr.append({**key, **scene.INTRINSICS})
            cams.append({**key, "registered": False})
            (d / f"d-{run}-{pid}").write_bytes(scene.depth_png())
            (d / f"c-{run}-{pid}").write_bytes(scene.png(2, np.uint8))
            files[f"depth/{run}/{pid}"] = d / f"d-{run}-{pid}"
            files[f"confidence/{run}/{pid}"] = d / f"c-{run}-{pid}"
    snap = {**scene.snapshot(0), "cameras": cams}
    for name, body in (("preview", snap), ("poses", poses), ("intrinsics", intr)):
        (d / name).write_text(json.dumps(body))
        files[name] = d / name
    out = tmp_path / "out"
    out.mkdir()
    one = STAGES["mesh/tsdf"].fn({k: v for k, v in files.items() if "run-b" not in k}, {}, out)
    out2 = tmp_path / "out2"
    out2.mkdir()
    both = STAGES["mesh/tsdf"].fn(files, {}, out2)
    span = [np.ptp(trimesh.load(p["mesh_ply"]).vertices[:, 0]) for p in (one, both)]
    # Run b's cameras continue along x, so fusing both runs makes a longer floor than run a alone.
    assert span[1] > span[0] + 1.0


def _textured(tmp_path, with_images=True, params=None):
    inputs = _inputs(tmp_path, with_images=with_images)
    (tmp_path / "out").mkdir()
    fused = STAGES["mesh/tsdf"].fn(inputs, {}, tmp_path / "out")
    inputs["mesh_ply"] = fused["mesh_ply"]
    (tmp_path / "tex").mkdir()
    return STAGES["mesh/textured"].fn(inputs, params or {}, tmp_path / "tex")


def test_textured_mesh_is_painted_from_the_working_images(tmp_path):
    out = _textured(tmp_path)
    stats = json.loads(out["texture_stats"].read_text())
    assert stats["textured"] and stats["textured_share"] > 0.9
    scene_ = trimesh.load(out["mesh_textured_glb"])
    part = next(g for name, g in scene_.geometry.items() if name.startswith("view_"))
    pixel = np.asarray(part.visual.material.baseColorTexture.convert("RGB"))[0, 0]
    assert pixel[0] > 150 > pixel[1] + 100  # the images are red


def test_working_images_smaller_than_the_photograph_scale_the_intrinsics(tmp_path):
    from PIL import Image

    inputs = _inputs(tmp_path, with_images=True)
    for name in [n for n in inputs if n.startswith("image/")]:
        Image.open(inputs[name]).resize((scene.W // 2, scene.H // 2)).save(inputs[name])
    (tmp_path / "out").mkdir()
    inputs["mesh_ply"] = STAGES["mesh/tsdf"].fn(inputs, {}, tmp_path / "out")["mesh_ply"]
    (tmp_path / "tex").mkdir()
    out = STAGES["mesh/textured"].fn(inputs, {}, tmp_path / "tex")
    assert json.loads(out["texture_stats"].read_text())["textured_share"] > 0.9


def test_without_working_images_there_is_no_textured_mesh_and_no_error(tmp_path):
    out = _textured(tmp_path, with_images=False)
    assert "mesh_textured_glb" not in out
    assert json.loads(out["texture_stats"].read_text())["textured"] is False


def test_target_faces_decimates_before_texturing(tmp_path):
    out = _textured(tmp_path, params={"target_faces": 50})
    stats = json.loads(out["texture_stats"].read_text())
    assert stats["faces"] <= 50 < stats["fused_faces"]


def test_the_mesh_input_has_no_file_extension_on_an_agent(tmp_path):
    """The agent stores inputs by hash, without a suffix (found on the first full pass)."""
    inputs = _inputs(tmp_path, with_images=True)
    (tmp_path / "out").mkdir()
    ply = STAGES["mesh/tsdf"].fn(inputs, {}, tmp_path / "out")["mesh_ply"]
    bare = tmp_path / "in" / "0f3a9c"
    bare.write_bytes(ply.read_bytes())
    inputs["mesh_ply"] = bare
    (tmp_path / "tex").mkdir()
    out = STAGES["mesh/textured"].fn(inputs, {}, tmp_path / "tex")
    assert json.loads(out["texture_stats"].read_text())["textured_share"] > 0.9


def test_the_datasheet_states_the_texture_and_lists_the_textured_mesh(tmp_path):
    out = _textured(tmp_path, params={"target_faces": 50})
    sheet_inputs = {
        "preview": tmp_path / "in" / "preview",
        "mesh_ply": tmp_path / "tex" / "fused.ply",
        "mesh_glb": out["mesh_textured_glb"],
        "texture_stats": out["texture_stats"],
        "mesh_textured_glb": out["mesh_textured_glb"],
    }
    (tmp_path / "ds").mkdir()
    sheet_path = STAGES["datasheet/full"].fn(sheet_inputs, {"job_id": "job-x"}, tmp_path / "ds")
    sheet = json.loads(sheet_path["datasheet"].read_text())
    assert sheet["texture"]["textured"] and sheet["texture"]["faces"] <= 50
    product = next(p for p in sheet["products"] if p["kind"] == "mesh_textured")
    assert product["file"] == "products/mesh_textured.glb" and product["triangles"] <= 50
    assert any("decimated" in limit for limit in sheet["limits"])


def test_the_full_pass_opens_heic_photographs():
    from PIL import Image

    import recon.service.fullpass  # noqa: F401  (registers the opener)

    assert ".heic" in Image.registered_extensions()


@pytest.mark.parametrize("given", ["mesh_ply", "vertices", "node"])
def test_the_datasheet_measures_in_the_frame_it_states(tmp_path, given):
    """The product GLBs are y-up (recon.export); the frame the datasheet states is z-up."""
    from recon.surface import ZUP_TO_YUP

    box = trimesh.creation.box(extents=(2.4, 2.15, 0.57))  # 0.57 m high
    if given == "mesh_ply":
        inputs = {"mesh_ply": tmp_path / "a1", "mesh_glb": tmp_path / "a1"}
        inputs["mesh_ply"].write_bytes(box.export(file_type="ply"))
    else:
        scene_ = trimesh.Scene()
        if given == "vertices":
            scene_.add_geometry(box.apply_transform(ZUP_TO_YUP))
        else:
            scene_.add_geometry(box, transform=ZUP_TO_YUP)
        inputs = {"mesh_dense_glb": tmp_path / "a2"}
        inputs["mesh_dense_glb"].write_bytes(scene_.export(file_type="glb"))
    inputs["preview"] = tmp_path / "preview"
    inputs["preview"].write_text(json.dumps({"frame": {"name": "arkit", "up": "+z"}}))
    out = STAGES["datasheet/full"].fn(inputs, {"job_id": "job-x"}, tmp_path)
    sheet = json.loads(out["datasheet"].read_text())
    size = np.subtract(sheet["mesh"]["bbox_max"], sheet["mesh"]["bbox_min"])
    assert sheet["frame"]["up"] == "+z"
    assert size == pytest.approx([2.4, 2.15, 0.57], abs=1e-3)
