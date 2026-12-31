"""The record of a pass (ADR-0042): everything chosen for it, in the made_with.json beside it."""

import inspect
import json
import zipfile

import pytest
from fastapi.testclient import TestClient
from svc_helpers import AUTH, make_app, upload
from test_points import API, PHOTOS_ONLY, Farm, full, products_of, project, sheet_of

from recon import sfm_pairs, surface
from recon.service import pass_record, products
from recon.stages import STAGES, datasheet, memory, mesh_openmvs, mesh_textured, sfm_colmap

WITH_DATASHEET = [*PHOTOS_ONLY, "splat/brush"]


@pytest.fixture
def farm(tmp_path, request):
    return getattr(request, "param", Farm)(tmp_path)


@pytest.fixture
def studio(tmp_path, farm):
    app = make_app(tmp_path / "studio", server_client_factory=farm.client, poll_interval_s=0.01)
    with TestClient(app, headers=AUTH) as c:
        yield c


def records(studio, pid):
    """Every pass's record, oldest first."""
    project_ = studio.app.state.store.get(pid)
    with project_.db() as conn:
        sql = "select id from reconstructions where kind = 'full' order by rowid"
        ids = [r[0] for r in conn.execute(sql)]
    folders = [project_.path / "recce" / "reconstructions" / rec for rec in ids]
    return [(f.name, pass_record.read(f), f / "made_with.json") for f in folders]


def test_everything_chosen_is_in_the_record(studio, farm, tmp_path):
    farm.node("secret-node-name", PHOTOS_ONLY)
    pid, run = project(studio, "camera")
    assert upload(studio, pid, run, 4, color=(9, 9, 9), depth=False).status_code == 202
    project_ = studio.app.state.store.get(pid)
    out = project_.photos()[-1]
    with project_.db() as conn:
        conn.execute("update photos set flag = 'rejected' where id = ?", (out["id"],))
    full(studio, farm, pid)

    ((_, record, path),) = records(studio, pid)
    assert record["format"] == 1 and record["recce"]["version"]
    workflow = record["workflow"]
    assert (workflow["id"], workflow["version"], workflow["name"]) == (
        "camera", 1, "Camera photographs",
    )  # fmt: skip
    assert workflow["steps"]["dense"] == {"on": True}

    # Every step of the catalogue, switched on or not, with every setting.
    steps = record["steps"]
    assert steps["splat"]["on"] is False
    assert steps["splat"]["settings"]["splat_steps"] == {"value": 15000, "default": True}
    assert steps["sfm"]["settings"]["working_size"] == {"value": None, "default": True}
    assert steps["develop"]["settings"]["look"] == {"value": None, "default": True}

    photos = record["photos"]
    assert [p["run"] for p in photos["sent"]] == [run] * 3
    hashes = {p["id"]: p["sha256"] for p in project_.photos()}
    assert all(hashes[p["photo"]] == p["sha256"] for p in photos["sent"])
    assert photos["left_out"] == [
        {
            "run": run,
            "photo": out["id"],
            "sha256": out["sha256"],
            "reason": "rejected by the person",
        }
    ]
    assert record["develop"][run]["preset"] == "neutral"
    assert record["develop"][run]["matching"] and record["develop"][run]["look"] is None
    assert [r["run"] for r in record["runs"]] == [run]

    assert record["working"]["long_side"] == 3200
    assert record["asked"]["products"] == ["mesh_dense"]
    solve = record["stages"]["sfm/colmap"]
    assert solve["version"] == STAGES["sfm/colmap"].version and solve["state"] == "done"
    assert solve["params"]["features"] == {"value": 8000, "from": "stage"}
    assert solve["params"]["sift"] == {"value": "standard", "from": "stage"}
    assert record["stages"]["mesh/openmvs"]["params"]["crop_to_subject"]["value"] == "off"
    assert record["scale"]["state"] == "scaled-by-markers" and record["scale"]["from_markers"]
    assert record["scale"]["references"] == [] and record["carried"] is None

    text = path.read_text()
    for private in ("secret-node-name", "recce.test", str(tmp_path), '"token"', "studio-token"):
        assert private not in text, private


def test_a_workflow_changed_and_deleted_afterwards_is_still_in_the_record(studio, farm):
    farm.node("node-a", WITH_DATASHEET)
    pid, _ = project(studio, "camera")
    steps = {
        "preview": {"on": False}, "fused": {"on": False}, "texture": {"on": False},
        "dense": {"on": True, "settings": {"resolution_level": 2}, "nodes": ["node-a"]},
    }  # fmt: skip
    made = studio.post(f"{API}/workflows", json={"name": "Wrecks"})
    assert made.status_code in (200, 201), made.text
    wid = made.json()["id"]
    assert studio.put(f"{API}/workflows/{wid}", json={"steps": steps}).is_success
    assert studio.patch(f"{API}/projects/{pid}", json={"workflow": {"id": wid}}).is_success
    full(studio, farm, pid)
    assert studio.patch(f"{API}/projects/{pid}", json={"workflow": {"id": "camera"}}).is_success
    assert studio.delete(f"{API}/workflows/{wid}", params={"force": True}).is_success

    ((_, record, _),) = records(studio, pid)
    assert record["workflow"]["name"] == "Wrecks"
    assert record["workflow"]["steps"]["dense"] == {
        "on": True, "settings": {"resolution_level": 2}, "nodes_named": True,
    }  # fmt: skip
    assert record["steps"]["dense"]["settings"]["resolution_level"] == {
        "value": 2, "default": False,
    }  # fmt: skip
    assert record["steps"]["dense"]["nodes_named"] is True
    assert record["stages"]["mesh/openmvs"]["params"]["resolution_level"] == {
        "value": 2, "from": "job",
    }  # fmt: skip
    assert "targets" not in record["asked"]["params"]


def test_a_pass_added_to_says_what_it_carried_and_from_which(studio, farm):
    farm.node("node-a", WITH_DATASHEET)
    pid, _ = project(studio, "camera")
    full(studio, farm, pid)
    full(studio, farm, pid, add=["splat"])
    (first, before, _), (_, after, _) = records(studio, pid)
    assert before["carried"] is None
    assert after["carried"]["from"] == first and after["asked"]["add"] == ["splat"]
    assert after["steps"]["splat"]["on"] is True
    assert after["stages"]["splat/brush"]["params"]["splat_steps"]["value"] == 15000


def test_a_distance_given_after_the_pass_joins_its_record(studio, farm):
    farm.node("node-a", PHOTOS_ONLY)
    pid, _ = project(studio, "camera")
    full(studio, farm, pid)
    ((rec, _, _),) = records(studio, pid)
    ends = {"a": [0, 0, 0], "b": [1, 0, 0], "reconstruction": rec}
    url = f"{API}/projects/{pid}"
    said = studio.put(f"{url}/scale-reference", json=ends | {"distance": "2.45", "unit": "m"})
    assert said.status_code == 200, said.text
    assert studio.put(f"{url}/scale", json={"reconstruction": rec, "trust": "reference"}).is_success
    ((_, record, _),) = records(studio, pid)
    assert record["scale"]["trust"] == "reference"
    (reference,) = record["scale"]["references"]
    assert reference["distance_m"] == 2.45 and reference["a"] == [0, 0, 0]
    assert record["scale"]["state"] == "scaled-by-markers"

    assert studio.delete(f"{url}/scale-references/{said.json()['id']}").is_success
    assert records(studio, pid)[0][1]["scale"]["references"] == []


def test_a_pass_from_before_the_record_keeps_working(studio, farm):
    farm.node("node-a", WITH_DATASHEET)
    pid, _ = project(studio, "camera")
    full(studio, farm, pid)
    ((rec, record, path),) = records(studio, pid)
    old = {k: record[k] for k in ("recipes", "settings", "versions", "job")}
    path.write_text(json.dumps(old))
    assert pass_record.read(path.parent) is None
    ends = {"a": [0, 0, 0], "b": [1, 0, 0], "reconstruction": rec, "distance": "1", "unit": "m"}
    assert studio.put(f"{API}/projects/{pid}/scale-reference", json=ends).status_code == 200
    assert json.loads(path.read_text()) == old
    assert full(studio, farm, pid, add=["splat"])["answer"]["redo"] is False


@pytest.mark.parametrize(
    "said",
    [
        b'{"format": 1, "recipes": [1], "settings": 4, "versions": 7, "scale": 3, "job": "x"}',
        b'{"recipes": {"r": 5}, "settings": []}',
        b"[" * 100_000,
        b'{"format": "1"}',
    ],
)
def test_nothing_in_a_record_from_elsewhere_is_taken_on_trust(studio, farm, said):
    farm.node("node-a", WITH_DATASHEET)
    pid, _ = project(studio, "camera")
    full(studio, farm, pid)
    ((rec, _, path),) = records(studio, pid)
    path.write_bytes(said)
    ends = {"a": [0, 0, 0], "b": [1, 0, 0], "reconstruction": rec, "distance": "1", "unit": "m"}
    assert studio.put(f"{API}/projects/{pid}/scale-reference", json=ends).status_code == 200
    got = studio.get(f"{API}/projects/{pid}/datasheet")
    assert got.status_code == 200 and isinstance(got.json().get("job", {}), dict)
    assert studio.get(f"{API}/projects/{pid}").status_code == 200
    full(studio, farm, pid, add=["splat"])


@pytest.mark.parametrize("results", [True, False])
def test_the_record_goes_with_an_export_and_comes_back(studio, farm, tmp_path, results):
    farm.node("node-a", PHOTOS_ONLY)
    pid, _ = project(studio, "camera")
    full(studio, farm, pid)
    ((rec, record, _),) = records(studio, pid)
    archive = tmp_path / "out.zip"
    studio.app.state.store.export(pid, archive, results=results)
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
    assert any(n.endswith(f"{rec}/made_with.json") for n in names)
    assert any(n.endswith("datasheet.json") for n in names) is results
    other = make_app(tmp_path / "other")
    got = other.state.store.import_archive(archive)
    assert pass_record.read(got.path / "recce" / "reconstructions" / rec) == record


def test_a_lean_backup_holds_the_record_and_no_result(studio, farm, tmp_path):
    farm.node("node-a", PHOTOS_ONLY)
    pid, _ = project(studio, "camera")
    full(studio, farm, pid)
    ((rec, record, _),) = records(studio, pid)
    (catalog,) = studio.get(f"{API}/catalogs", headers=AUTH).json()["catalogs"]
    at = f"{API}/catalogs/{catalog['id']}/backup"
    got = studio.get(f"{at}/file", params={"what": "lean"})
    assert got.status_code == 200, got.text
    archive = tmp_path / "lean.zip"
    archive.write_bytes(got.content)
    with zipfile.ZipFile(archive) as z:
        held = [n for n in z.namelist() if "/reconstructions/" in n]
    assert held == [n for n in held if n.endswith(f"{rec}/made_with.json")] and held
    other = make_app(tmp_path / "other")
    brought = other.state.store.import_archive(archive, "Reef")
    assert pass_record.read(brought.path / "recce" / "reconstructions" / rec) == record
    assert brought.latest_reconstruction("full", status="done") is None


def test_the_stated_defaults_are_the_stages_own():
    stated = pass_record.STAGE_DEFAULTS
    for name, stage in STAGES.items():
        if name == "datasheet/full":
            continue  # what the server tells it, not what a person chose
        assert set(stated[name]) == set(stage.params), name
    fusion = stated["mesh/tsdf"]
    assert (fusion["voxel_length"], fusion["sdf_trunc"]) == (surface.VOXEL_M, surface.TRUNC_M)
    assert (fusion["depth_trunc"], fusion["min_weight"]) == (
        surface.DEPTH_MAX_M, surface.MIN_WEIGHT,
    )  # fmt: skip
    assert fusion["min_confidence"] == surface.MIN_CONFIDENCE
    assert stated["mesh/textured"]["target_faces"] == mesh_textured.DEFAULT_TARGET_FACES
    assert stated["mesh/textured"]["image_scale"] == mesh_textured.DEFAULT_IMAGE_SCALE
    assert stated["sfm/colmap"]["match_minutes"] == sfm_pairs.MATCH_MINUTES
    assert stated["splat/brush"] == {
        "splat_resolution": memory.SPLAT_RESOLUTION, "splat_steps": memory.SPLAT_STEPS,
    }  # fmt: skip
    solve = inspect.getsource(sfm_colmap.run)
    assert f'params.get("features", {stated["sfm/colmap"]["features"]})' in solve
    assert f'params.get("sift", "{stated["sfm/colmap"]["sift"]}")' in solve


def test_the_record_and_the_staleness_of_a_pass_read_one_file(studio, farm):
    assert pass_record.NAME == products.MADE_WITH


class _MeshSaid(Farm):
    """A node whose dense mesh reports the point distance it was given, the stage's default."""

    def _outputs(self, task):
        made = super()._outputs(task)
        if task["stage"] == "mesh/openmvs":
            steps = [
                {
                    "step": "ReconstructMesh",
                    "drivers": {"min_point_distance": 1.5},
                    "peak_bytes": None,
                }
            ]
            made["mesh_dense_stats"] = json.dumps(mesh_openmvs._stats({}, steps, False)).encode()
        return made


@pytest.mark.parametrize("farm", [_MeshSaid], indirect=True)
def test_the_default_point_distance_is_stated_as_a_value(studio, farm):
    farm.node("node-a", PHOTOS_ONLY)
    pid, _ = project(studio, "camera")
    full(studio, farm, pid)
    ((_, record, _),) = records(studio, pid)
    params = record["stages"]["mesh/openmvs"]["params"]
    assert params["min_point_distance"] == {"value": 1.5, "from": "node"}
    assert not any("reduced" in line for line in sheet_of(studio, pid)["limits"])


class _NoCloud(Farm):
    def _outputs(self, task):
        made = super()._outputs(task)
        if task["stage"] == "mesh/openmvs":
            made["mesh_dense_stats"] = json.dumps({"up_checked": False}).encode()
        return made


@pytest.mark.parametrize("farm", [_NoCloud], indirect=True)
def test_a_report_says_when_the_up_direction_was_not_checked(studio, farm):
    farm.node("node-a", PHOTOS_ONLY)
    pid, _ = project(studio, "camera")
    full(studio, farm, pid)
    assert datasheet.UP_NOT_CHECKED in sheet_of(studio, pid)["limits"]


class _SeamsOff(Farm):
    def _outputs(self, task):
        made = super()._outputs(task)
        if task["stage"] == "mesh/openmvs":
            tool = {"name": "openmvs", "version": "2.4.0", "source": "tools"}
            off = {"options": ["--local-seam-leveling"], "why": "words of the node's own"}
            made["mesh_dense_stats"] = json.dumps({"tool": tool, "switched_off": off}).encode()
        return made


@pytest.mark.parametrize("farm", [_SeamsOff], indirect=True)
def test_the_report_says_beside_the_program_what_was_switched_off(studio, farm):
    farm.node("node-a", PHOTOS_ONLY)
    pid, _ = project(studio, "camera")
    full(studio, farm, pid)
    sheet = sheet_of(studio, pid)
    tool = products_of(sheet)["mesh_dense"]["tool"]
    assert (tool["version"], tool["switched_off"]) == ("2.4.0", datasheet.SEAMS_OFF)
    assert sheet["provenance"]["programs"]["openmvs"] == tool
    ((_, record, _),) = records(studio, pid)
    assert record["programs"]["openmvs"] == tool
