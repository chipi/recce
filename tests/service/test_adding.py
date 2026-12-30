"""What an addition asks the server for, by what the server says of its render nodes."""

from test_points import farm, full, products_of, project, sheet_of, studio, upload

from recon.service import app as app_module
from recon.service import fullpass

__all__ = ["farm", "studio"]  # fixtures

PHOTOS = ["sfm/colmap", "mesh/openmvs", "datasheet/full"]
NO_DENSE = {
    "name": "mbp",
    "state": "idle",
    "stages": ["sfm/colmap", "splat/brush", "datasheet/full"],
    "memory_gb": 64,
}


def states(sheet: dict) -> dict:
    return {p["step"]: p["state"] for p in sheet["product_states"]}


def told(monkeypatch, view: dict | None) -> None:
    """What the server answers when the Studio asks for its nodes."""
    for module in (app_module, fullpass):
        monkeypatch.setattr(module, "nodes_view", lambda *_, **__: view)


def with_a_dense_mesh(studio, farm) -> tuple[str, str]:
    farm.node("x3", PHOTOS)
    pid, run = project(studio, "camera")
    full(studio, farm, pid)
    farm.node("mbp", ["splat/brush"])
    farm.ran.clear()
    return pid, run


def kept_whole(studio, pid) -> None:
    held = products_of(sheet_of(studio, pid))
    assert {"mesh_dense", "points", "splat"} <= set(held)
    got = studio.get(f"/api/v1/projects/{pid}/files/{held['mesh_dense']['path']}")
    assert got.status_code == 200


def test_where_the_nodes_are_listed_and_able_what_the_pass_holds_is_asked_again(studio, farm):
    pid, _ = with_a_dense_mesh(studio, farm)
    job = full(studio, farm, pid, add=["splat"])
    assert job["answer"]["redo"] is False and farm.ran == ["splat/brush", "datasheet/full"]
    assert states(sheet_of(studio, pid))["dense"] == "made"
    kept_whole(studio, pid)


def test_where_no_listed_node_can_make_it_again_it_is_carried(studio, farm, monkeypatch):
    pid, _ = with_a_dense_mesh(studio, farm)
    told(monkeypatch, {"nodes": [NO_DENSE]})
    full(studio, farm, pid, add=["splat"])
    sheet = sheet_of(studio, pid)
    assert states(sheet)["dense"] == "carried" and states(sheet)["splat"] == "made"
    kept_whole(studio, pid)


def test_where_the_nodes_are_not_listed_what_the_pass_holds_is_carried(studio, farm, monkeypatch):
    pid, _ = with_a_dense_mesh(studio, farm)
    told(monkeypatch, None)
    job = full(studio, farm, pid, add=["splat"])
    assert job["answer"]["redo"] is False and "mesh/openmvs" not in farm.ran
    sheet = sheet_of(studio, pid)
    assert states(sheet)["dense"] == "carried" and states(sheet)["splat"] == "made"
    kept_whole(studio, pid)


def test_an_addition_to_a_pass_out_of_date_still_makes_what_it_held_again(
    studio, farm, monkeypatch
):
    pid, run = with_a_dense_mesh(studio, farm)
    assert upload(studio, pid, run, 4, color=(9, 9, 9), depth=False).status_code == 202
    told(monkeypatch, None)
    assert full(studio, farm, pid, add=["splat"])["answer"]["redo"] is True
    assert "mesh/openmvs" in farm.ran
