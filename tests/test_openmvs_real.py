"""The real OpenMVS writes its GLB y up (review of ec543ce, m6): tests/test_pointcloud.py stands in
a program that turns the mesh itself, so only a node with OpenMVS can say.

Skipped unless `RECCE_CONTAINER_TESTS` or `RECCE_TOOLS_DIR` is set: it densifies, which takes
minutes and memory. On a node that has the image (`recce/openmvs:develop`) or the programs on PATH:

    RECCE_CONTAINER_TESTS=1 uv run pytest tests/test_openmvs_real.py -s

and natively, with the programs installed in a tools folder by `recon.tools`, the listed version
(`<folder>/openmvs/<version>/installed.json`):

    RECCE_TOOLS_DIR=<folder> uv run pytest tests/test_openmvs_real.py -s

The tests run with HOME in a temporary folder, where Docker finds no named context: for an engine
other than the default one, name its settings folder too (`DOCKER_CONFIG=~/.docker
DOCKER_CONTEXT=dev`).
"""

import json
import os
import tarfile

import numpy as np
import pytest
import trimesh

from recon import pointcloud, sfm
from recon.surface import ZUP_TO_YUP

pytestmark = pytest.mark.skipif(
    not (os.environ.get("RECCE_CONTAINER_TESTS") or os.environ.get("RECCE_TOOLS_DIR")),
    reason="set RECCE_CONTAINER_TESTS on a node, or RECCE_TOOLS_DIR",
)


@pytest.mark.integration
@pytest.mark.slow
def test_openmvs_writes_the_glb_y_up(tmp_path):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parent / "preview"))
    import survey_scene as ss

    from recon.stages import mesh_openmvs

    sfm.build_from_images(ss.grid(tmp_path, 0.6, ss.BLOCKS), tmp_path / "model", features=4000)
    with tarfile.open(tmp_path / "sfm.tar", "w") as t:
        t.add(tmp_path / "model" / "undistorted", arcname="undistorted")
    (tmp_path / "work").mkdir()
    made = mesh_openmvs.run({"sfm_tar": tmp_path / "sfm.tar"}, {}, tmp_path / "work")

    tool = json.loads(made["mesh_dense_stats"].read_text())["tool"]
    if os.environ.get("RECCE_TOOLS_DIR"):
        assert tool["source"] == "tools" and tool["version"]

    mesh = trimesh.load(made["mesh_dense_glb"], force="mesh")
    header = pointcloud.header(made["points_ply"])
    cloud = np.memmap(made["points_ply"], header.dtype, "r", header.offset, (header.count,))
    points = np.column_stack([cloud["x"], cloud["y"], cloud["z"]])

    def median_distance(turned: np.ndarray) -> float:
        from scipy.spatial import cKDTree

        return float(np.median(cKDTree(turned).query(mesh.vertices)[0]))

    size = float(np.ptp(points, axis=0).max())
    assert median_distance(trimesh.transform_points(points, ZUP_TO_YUP)) < 0.01 * size
    assert median_distance(points) > 0.05 * size
