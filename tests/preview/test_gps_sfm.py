"""GPS positions applied to a model of photographs alone (sfm/colmap, synthetic scene)."""

import json

import numpy as np
import pycolmap
import pytest
import synthetic_scene as sc

from recon import markers, sfm
from recon.stages import STAGES

AZIMUTHS = range(0, 100, 10)
PIDS = [f"run-1/{i + 1:06d}.jpg" for i in range(len(AZIMUTHS))]


def metres(at) -> dict:
    return dict(zip(("east", "north", "up"), at, strict=True))


def offsets() -> np.ndarray:
    """Where the photographs were taken, in metres from their mean, as the Studio sends it."""
    centres = np.array([sc.arc_centre(az) for az in AZIMUTHS], float)
    return centres - centres.mean(axis=0)


@pytest.fixture(scope="module")
def photographs(tmp_path_factory):
    folder = tmp_path_factory.mktemp("gps-photographs")
    return [
        sc.write_jpeg(folder / f"in{i}.jpg", sc.render(sc.arc_centre(az)))
        for i, az in enumerate(AZIMUTHS)
    ]


@pytest.fixture(scope="module")
def placed(photographs, tmp_path_factory):
    """The stage run with a `positions` document."""
    work = tmp_path_factory.mktemp("gps-stage")
    preview, positions = work / "preview", work / "positions"
    preview.write_text(json.dumps({"working": {"depth": False}}))
    listed = [
        {"run_id": "run-1", "photo_id": pid.split("/")[1], **metres(at)}
        for pid, at in zip(PIDS, offsets().tolist(), strict=True)
    ]
    positions.write_text(json.dumps({"photos": listed}))
    inputs = {"preview": preview, "positions": positions}
    inputs |= {f"image/{pid}": p for pid, p in zip(PIDS, photographs, strict=True)}
    (work / "out").mkdir()
    out = STAGES["sfm/colmap"].fn(inputs, {"features": 2000}, work / "out")
    return work / "out", out


def test_the_stage_applies_size_up_and_place_to_every_product(placed):
    work, out = placed
    stats = json.loads(out["sfm_stats"].read_text())
    said = stats["gps"]
    assert stats["scale"] == "metric-from-priors" and said["usable"] and said["up_applied"]
    assert stats["upright"] == {"determined": True, "method": "gps positions"}
    cameras = json.loads(out["sfm_cameras"].read_text())["cameras"]
    truth = dict(zip(PIDS, offsets(), strict=True))
    for c in cameras:
        at = np.array(c["position"]) + said["offset_m"]
        assert np.linalg.norm(at - truth[f"{c['run_id']}/{c['photo_id']}"]) < 0.1
    sparse = pycolmap.Reconstruction(work / "model" / "sparse" / "0")
    dense = pycolmap.Reconstruction(work / "model" / "undistorted" / "sparse")
    centres = {img.name: img.projection_center() for img in dense.images.values()}
    for img in sparse.images.values():
        np.testing.assert_allclose(img.projection_center(), centres[img.name], atol=1e-6)


def test_positions_from_one_spot_leave_the_model_as_it_was(placed):
    work, _ = placed
    rec = pycolmap.Reconstruction(work / "model" / "sparse" / "0")
    before = [img.projection_center() for img in rec.images.values()]
    rng = np.random.default_rng(0)
    spot = {img.name: metres(rng.normal(size=3).tolist()) for img in rec.images.values()}
    upright = {"determined": False}
    found, after = sfm._place_by_gps(rec, spot, upright)
    assert not found["usable"] and found["statement"].startswith("GPS in the photographs' files")
    assert after is upright
    np.testing.assert_array_equal(before, [i.projection_center() for i in rec.images.values()])
    assert sfm._settle_gps(found, {"scale": "arbitrary"})["scale"] == "arbitrary"


def test_markers_give_the_size_and_gps_up_and_place(photographs, tmp_path, monkeypatch):
    def found(projections, images, min_views=3):
        # One unit of the model GPS already sized is 0.98 m by the sheet.
        side, bar = markers.SIDE_MM / 1000 / 0.98, markers.BAR_MM / 1000 / 0.98
        square = np.array([[0, 0, 0], [side, 0, 0], [side, side, 0], [0, side, 0]], float)
        return markers.Found({0: square, 1: np.add(square, [0, bar, 0])}, {0: 5, 1: 5})

    monkeypatch.setattr(markers, "locate", found)
    names = [f"{i:06d}.jpg" for i in range(len(photographs))]
    positions = {n: metres(at) for n, at in zip(names, offsets().tolist(), strict=True)}
    stats = sfm.build_from_images(
        photographs, tmp_path / "model", features=2000, positions=positions
    )
    said = stats["gps"]
    assert stats["scale"] == "scaled-by-markers" and said["up_applied"]
    assert said["over_markers"] == pytest.approx(1 / 0.98 - 1, abs=1e-6)
    rec = pycolmap.Reconstruction(tmp_path / "model" / "sparse" / "0")
    for img in rec.images.values():
        # The size is the markers' and the zero's place still holds, to their difference.
        at = img.projection_center() + said["offset_m"]
        assert np.linalg.norm(at - 0.98 * positions_of(positions, img.name)) < 0.1


def positions_of(positions: dict, name: str) -> np.ndarray:
    return np.array([positions[name][k] for k in ("east", "north", "up")])
