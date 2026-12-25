"""The server package leaves out what renders (scripts/dist_platforms.py --package server): a
server that imports one of those libraries would not start on the machine it was installed on."""

import subprocess
import sys

RENDERING = "open3d pycolmap cv2 rawpy trimesh scipy skimage shapely networkx rtree segno lib3mf"

PROGRAM = """
import sys, pathlib
import recon.cli, recon.server.__main__
from recon.server import ServerConfig, create_app
from recon.stages import check_job_params
create_app(ServerConfig(root=pathlib.Path(sys.argv[1])))
check_job_params({"voxel_length": 0.01, "sdf_trunc": 0.05})
print(" ".join(sorted(set(sys.argv[2].split()) & set(sys.modules))))
"""


def test_a_server_runs_without_any_rendering_library(tmp_path):
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", PROGRAM, str(tmp_path / "s"), RENDERING],
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    assert done.stdout.strip() == ""
