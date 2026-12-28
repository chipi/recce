"""The small document the camera solve reads in place of the preview's snapshot (ADR-0021): the
`working` block, the poses it uses and what the preview found, so that nothing else of the snapshot
is in the solve's cache key."""

import json

from test_fullpass import fake, fclient, filled, start, wait_for  # noqa: F401 -- fixtures

from recon.service import fullpass as fp

WORKING = {"long_side": 1600, "depth": False}


def _camera(n: int, registered: bool = True, component: int = 0, **kw) -> dict:
    return {
        "photo_id": f"{n}.jpg",
        "run_id": "r",
        "registered": registered,
        "component": component if registered else None,
        "position": {"x": n, "y": 0, "z": 0},
        "orientation": {"x": 0, "y": 0, "z": 0, "w": 1},
        "direction": "camera_to_world",
        "intrinsics": {"fx": 1, "fy": 1, "cx": 1, "cy": 1, "width": 2, "height": 2},
    } | kw


def _snapshot(**kw) -> dict:
    cameras = [_camera(1), _camera(2), _camera(3, component=1), _camera(4, registered=False)]
    lens = {"model": "SIMPLE_RADIAL", "focal_share": 0.71}
    return {"cameras": cameras, "lens": lens} | kw


def test_two_snapshots_that_differ_in_what_the_solve_does_not_read_give_one_document():
    first = _snapshot(latency={"received_to_placed_s": {"p50": 0.1}}, points={"count": 0})
    second = _snapshot(latency={"received_to_placed_s": {"p50": 9.0}}, points={"count": 5000})
    second["cameras"] = [c | {"reprojection_px": 0.4} for c in second["cameras"]]

    assert fp.solve_document(first, WORKING) == fp.solve_document(second, WORKING)
    assert set(fp.solve_document(first, WORKING)) == {"working", "evidence"}


def test_the_evidence_is_what_the_preview_placed_in_its_largest_model():
    said = fp.solve_document(_snapshot(), WORKING)["evidence"]

    assert said == {"placed": 2, "photos": 4, "model": "SIMPLE_RADIAL", "focal_share": 0.71}


def test_a_preview_being_rebuilt_or_without_a_model_is_no_evidence():
    rebuilding = _snapshot(rebuilding={"done": 1, "total": 9})

    assert "evidence" not in fp.solve_document(rebuilding, WORKING)
    assert "evidence" not in fp.solve_document({"cameras": []}, WORKING)


def test_the_poses_of_the_preview_travel_only_where_the_solve_takes_them():
    said = fp.solve_document(_snapshot(), WORKING, poses=True)["cameras"]

    assert [c["photo_id"] for c in said] == ["1.jpg", "2.jpg", "3.jpg"]
    assert set(said[0]) == {
        "photo_id",
        "run_id",
        "registered",
        "position",
        "orientation",
        "direction",
        "intrinsics",
    }


def test_a_pass_sends_the_solve_its_document_beside_the_snapshot(fclient, filled, fake):  # noqa: F811
    assert wait_for(fclient, filled, start(fclient, filled))["state"] == "done"

    inputs = fake.jobs[0]["inputs"]
    solve = json.loads(fake.blobs[inputs["solve"]])
    assert solve["working"] == json.loads(fake.blobs[inputs["preview"]])["working"]
    assert "latency" not in solve and "points" not in solve
