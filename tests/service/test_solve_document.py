"""The small document the camera solve reads in place of the preview's snapshot (ADR-0021): the
`working` block, the poses it uses and what the preview found, so that nothing else of the snapshot
is in the solve's cache key."""

import contextlib
import json
import logging
import sqlite3
import subprocess
import sys
import time

import pycolmap
import pytest
from test_fullpass import fake, fclient, filled, start, wait_for  # noqa: F401 -- fixtures
from test_working_images import Blobs, photo, project_of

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


def _stored_preview(folder, model: str = "SIMPLE_RADIAL") -> None:
    """A preview's database: one camera of `model` per photograph."""
    db = pycolmap.Database.open(folder / "database.db")
    try:
        for n in range(2):
            camera = pycolmap.Camera.create_from_model_name(0, model, 500.0, 640, 480)
            camera_id = db.write_camera(camera)
            db.write_image(pycolmap.Image(name=f"{n:06d}.jpg", camera_id=camera_id))
    finally:
        db.close()


def _without_lens() -> dict:
    """A `preview.json` stored before the preview said what lens it solved with."""
    snapshot = _snapshot()
    del snapshot["lens"]
    return snapshot


def test_a_stored_preview_without_the_lens_takes_it_from_its_database(tmp_path):
    _stored_preview(tmp_path)

    said = fp.solve_document(_without_lens(), WORKING, folder=lambda: tmp_path)

    # No focal share: the database holds the starting focal length, not a solved one.
    assert said["evidence"] == {"placed": 2, "photos": 4, "model": "SIMPLE_RADIAL"}
    assert "preview" not in said


@pytest.mark.parametrize("content", [None, b"", b"not a database"])
def test_without_a_database_to_read_no_evidence_is_sent_and_why(tmp_path, content):
    if content is not None:
        (tmp_path / "database.db").write_bytes(content)

    said = fp.solve_document(_without_lens(), WORKING, folder=lambda: tmp_path)

    assert "evidence" not in said
    assert said["preview"] == {"sent": False, "why": "no model in the stored preview"}


def test_a_locked_database_is_not_waited_on_for_long_and_is_said(tmp_path):
    _stored_preview(tmp_path)
    with contextlib.closing(sqlite3.connect(tmp_path / "database.db")) as writer:
        # COLMAP's own journal mode, WAL, lets a reader in beside a writer.
        writer.execute("pragma journal_mode=delete")
        writer.execute("begin exclusive")
        began = time.monotonic()
        said = fp.solve_document(_without_lens(), WORKING, folder=lambda: tmp_path)
        took = time.monotonic() - began

    assert said["preview"] == {"sent": False, "why": "the stored preview's database was locked"}
    assert took < 3


_KILLED_STUDIO = """
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute("pragma journal_mode=wal")
db.execute("pragma wal_autocheckpoint=0")
db.execute("update cameras set model = model")
db.execute("create table made_after (x)")
db.commit()
os._exit(0)
"""


@pytest.mark.parametrize("shm", [True, False])
def test_the_database_a_killed_studio_left_in_wal_mode_is_read(tmp_path, shm):
    _stored_preview(tmp_path)
    database = tmp_path / "database.db"
    subprocess.run([sys.executable, "-c", _KILLED_STUDIO, str(database)], check=True)  # noqa: S603
    assert (tmp_path / "database.db-wal").stat().st_size > 0
    if not shm:
        (tmp_path / "database.db-shm").unlink()

    said = fp.solve_document(_without_lens(), WORKING, folder=lambda: tmp_path)

    assert said["evidence"] == {"placed": 2, "photos": 4, "model": "SIMPLE_RADIAL"}


@pytest.mark.parametrize(
    ("snapshot", "why"),
    [
        ({"cameras": []}, "no preview"),
        (_snapshot(rebuilding={"done": 1, "total": 9}), "preview rebuilding"),
        ({"cameras": [_camera(1, registered=False)]}, "nothing placed in the preview"),
    ],
)
def test_a_document_without_evidence_says_why(snapshot, why):
    assert fp.solve_document(snapshot, WORKING)["preview"] == {"sent": False, "why": why}


def _sent_solve(tmp_path, snapshot, database: bool) -> dict:
    project, _ = project_of(tmp_path, [photo()])
    rec_id, folder = project.new_reconstruction("preview")
    project.set_reconstruction_status(rec_id, "done")
    if database:
        _stored_preview(folder)
    server = Blobs()
    inputs = fp.job_inputs(project, server.client, snapshot, lambda *a: None)
    return json.loads(server.blobs[inputs["solve"]])


def test_an_earlier_passes_kept_snapshot_takes_the_lens_from_the_stored_preview(tmp_path):
    # What adding a product sends: the earlier pass's `snapshot.json`, written without a lens.
    said = _sent_solve(tmp_path, _without_lens(), database=True)

    assert said["evidence"] == {"placed": 2, "photos": 4, "model": "SIMPLE_RADIAL"}


def test_the_studio_logs_that_evidence_was_withheld(tmp_path, caplog):
    with caplog.at_level(logging.INFO, logger="recon.service"):
        said = _sent_solve(tmp_path, _without_lens(), database=False)

    assert said["preview"]["sent"] is False
    assert "no model in the stored preview" in caplog.text
