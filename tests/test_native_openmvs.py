"""A program in a tools folder runs natively, under the agent's memory watch and cancel, and says
which version it is. Stand-in programs: no OpenMVS, Brush or Docker here."""

import dataclasses
import json
import os
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest
import trimesh
from PIL import Image

from recon.agent import Agent, capabilities
from recon.stages import STAGES, child, external, memory, mesh_openmvs
from recon.surface import ZUP_TO_YUP
from recon.tools import catalog
from test_dense_memory import _tar

PROGRAMS = ("InterfaceCOLMAP", "DensifyPointCloud", "ReconstructMesh", "TextureMesh")

# What a run of the stand-ins does is read from `behave.json` beside them.
STAND_IN = """#!{python}
import json, os, signal, subprocess, sys, time
here = os.path.dirname(os.path.abspath(__file__))
name = os.path.basename(__file__)
behave = json.load(open(os.path.join(here, "behave.json")))
with open(os.path.join(here, "ran.jsonl"), "a") as f:
    f.write(json.dumps([sys.argv[0], *sys.argv[1:]]) + "\\n")
print("OpenMVS x64 v9.9.9")
if behave.get("child") == name:
    code = (
        "import os, signal, sys, time\\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\\n"
        "open(sys.argv[1], 'w').write(str(os.getpid()))\\n"
        "held = b'x' * int(sys.argv[2])\\n"
        "time.sleep(60)\\n"
    )
    pid = os.path.join(here, "child.pid")
    subprocess.Popen(
        [sys.executable, "-c", code, pid, str(behave.get("bytes", 0))],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    open(os.path.join(here, "program.pid"), "w").write(str(os.getpid()))
    time.sleep(60)
def ply(path, element, count):
    open(path, "wb").write(
        b"ply\\nformat binary_little_endian 1.0\\nelement %s %d\\nend_header\\n" % (element, count)
    )
if name == "InterfaceCOLMAP":
    open("scene.mvs", "w").write("scene")
if name == "DensifyPointCloud":
    open("scene_dense.mvs", "w").write("dense")
    ply("scene_dense.ply", b"vertex", 1000)
    if os.path.isfile(os.path.join(here, "cloud.ply")):
        open("scene_dense.ply", "wb").write(open(os.path.join(here, "cloud.ply"), "rb").read())
if name == "ReconstructMesh":
    ply("scene_dense_mesh.ply", b"face", 1000)
if name == "TextureMesh":
    open("scene_textured.glb", "wb").write(open(os.path.join(here, "box.glb"), "rb").read())
"""


def _install(tools: Path, name: str, version: str, programs, **behave) -> Path:
    bin_ = tools / name / version / _listed(name).bin
    bin_.mkdir(parents=True)
    for program in programs:
        (bin_ / program).write_text(STAND_IN.format(python=sys.executable))
        (bin_ / program).chmod(0o755)
    (bin_ / "behave.json").write_text(json.dumps(behave))
    trimesh.creation.box().export(bin_ / "box.glb")
    _record(tools / name / version, name, version, bin_, programs)
    return bin_


def _listed(name: str) -> catalog.Download:
    return catalog.load()[name].platforms[catalog.current_platform()]


def _record(folder: Path, name: str, version: str, bin_: Path, programs) -> None:
    """`installed.json` as the installer writes it: the files by path inside the folder."""
    said = {"schema": 1, "program": name, "version": version}
    said |= {"platform": catalog.current_platform(), "sha256": _listed(name).sha256}
    files = {(bin_ / p).relative_to(folder).as_posix(): (bin_ / p).stat().st_size for p in programs}
    (folder / "installed.json").write_text(json.dumps(said | {"files": files}))


@pytest.fixture
def tools(tmp_path, monkeypatch) -> Path:
    folder = tmp_path / "tools"
    folder.mkdir()
    monkeypatch.setenv("RECCE_TOOLS_DIR", str(folder))
    monkeypatch.delenv("RECCE_THREADS", raising=False)
    _roomy(monkeypatch)
    return folder


def _roomy(monkeypatch) -> None:
    """A stage run in this process would take pytest's own peak from what it may use."""
    monkeypatch.setattr(mesh_openmvs, "_limit_bytes", lambda: 32e9)


def _ran(bin_: Path) -> list[list[str]]:
    return [json.loads(line) for line in (bin_ / "ran.jsonl").read_text().splitlines()]


def _make(tmp_path, params=None, name="work"):
    work = tmp_path / name
    work.mkdir()
    tar = tmp_path / "sfm.tar"
    if not tar.is_file():
        tar = _tar(tmp_path, 3, (64, 48))
    made = mesh_openmvs.run({"sfm_tar": tar}, params or {}, work)
    return json.loads(made["mesh_dense_stats"].read_text())


def test_the_tools_folder_comes_before_path_and_the_image(tools, tmp_path, monkeypatch):
    monkeypatch.setattr(capabilities.shutil, "which", lambda exe: f"/elsewhere/{exe}")
    monkeypatch.setattr(capabilities, "_has_image", lambda image: True)
    assert capabilities.tool_path("openmvs") == Path("/elsewhere/DensifyPointCloud")
    bin_ = _install(tools, "openmvs", "2.4.0", PROGRAMS)
    assert capabilities.tool_path("openmvs") == bin_ / "DensifyPointCloud"


def test_only_the_version_this_build_lists_is_used(tools):
    """An older or a newer one on the disk was not tested with this build."""
    for other in ("2.3.0", "2.10.0"):
        _install(tools, "openmvs", other, PROGRAMS)
    assert capabilities.installed("openmvs") is None
    listed = _install(tools, "openmvs", catalog.load()["openmvs"].version, PROGRAMS)
    assert capabilities.installed("openmvs").folder == listed
    (listed / "installed.json").unlink()  # not finished
    assert capabilities.installed("openmvs") is None


@pytest.mark.parametrize(
    "said",
    [
        "not json",
        "[]",
        '{"version": "1", "files": {"../../DensifyPointCloud": 1}}',
        '{"version": "1", "files": {"/bin/DensifyPointCloud": 1}}',
        '{"version": "1", "files": {}}',
        '{"files": {"bin/DensifyPointCloud": 1}}',
    ],
)
def test_an_install_that_cannot_be_believed_is_not_used(tools, said):
    bin_ = _install(tools, "openmvs", "1", PROGRAMS)
    (bin_ / "installed.json").write_text(said)
    assert capabilities.installed("openmvs") is None


def test_without_the_variable_the_order_is_as_before(tmp_path, monkeypatch):
    monkeypatch.delenv("RECCE_TOOLS_DIR", raising=False)
    monkeypatch.setattr(capabilities.shutil, "which", lambda exe: None)
    cached = tmp_path / "openmvs" / "bin" / "DensifyPointCloud"
    cached.parent.mkdir(parents=True)
    cached.write_text("")
    monkeypatch.setattr(capabilities, "_has_image", lambda image: True)
    assert str(capabilities.tool_path("openmvs", tmp_path)) == capabilities.OPENMVS_IMAGE
    monkeypatch.setattr(capabilities, "_has_image", lambda image: False)
    assert capabilities.tool_path("openmvs", tmp_path) == cached


def test_a_tools_folder_program_runs_natively_by_its_full_path(tools, tmp_path, monkeypatch):
    bin_ = _install(tools, "openmvs", "2.4.0", PROGRAMS)
    monkeypatch.setenv("RECCE_THREADS", "3")
    said = _make(tmp_path)
    ran = _ran(bin_)
    assert [r[0] for r in ran] == [str(bin_ / p) for p in PROGRAMS]
    assert all(r[r.index("--max-threads") + 1] == "3" for r in ran)
    assert ran[2][ran[2].index("--min-point-distance") + 1] == "1.5"
    assert said["tool"] == {"name": "openmvs", "version": "2.4.0", "source": "tools"}
    assert "warning" not in said and "min_point_distance" not in said
    assert said["point_distance"] == 1.5


def test_without_a_thread_limit_none_is_passed(tools, tmp_path):
    bin_ = _install(tools, "openmvs", "2.4.0", PROGRAMS)
    _make(tmp_path)
    assert not any("--max-threads" in r for r in _ran(bin_))


def test_the_finest_distance_that_fits_is_taken_and_one_step_down_is_said():
    points = 20_000_000
    finest = memory.reconstruct_gb(points, 1.5) / memory.USABLE
    assert memory.point_distance(finest * 1.001, points) == 1.5
    assert memory.point_distance(finest * 0.999, points) == 2.5


@pytest.mark.parametrize(
    ("points", "gb", "distance"),
    [(14_417_826, 8.93, 1.5), (14_417_826, 4.93, 2.5), (4_342_313, 6.83, 1.5),
     (4_342_313, 4.99, 2.5), (4_342_313, 2.81, 4.0), (14_417_826, 2.73, 6.0)],
)  # fmt: skip
def test_the_estimate_holds_what_was_measured_on_76_photographs(points, gb, distance):
    pixels = 76 * 1600 * 1067
    need = memory.reconstruct_gb(points, distance, pixels)
    # Short by no more than what the share the stage leaves free covers.
    assert need >= gb * memory.USABLE


def test_a_step_of_another_version_is_not_continued(tools, tmp_path, monkeypatch):
    old = _install(tools, "openmvs", "2.4.0", PROGRAMS)
    _make(tmp_path)
    kept = tmp_path / "work" / "undistorted" / "mvs"

    def again(name):
        work = tmp_path / name
        work.mkdir()
        import shutil

        shutil.copytree(kept, work / external.RESUME_DIR)
        made = mesh_openmvs.run({"sfm_tar": tmp_path / "sfm.tar"}, {}, work)
        return json.loads(made["mesh_dense_stats"].read_text())

    said = again("same")
    assert [s["reused"] for s in said["steps"]] == [True] * 4
    assert len(_ran(old)) == 4
    new = _install(tools, "openmvs", "2.5.0", PROGRAMS)
    listed = catalog.load()
    newer = listed | {"openmvs": dataclasses.replace(listed["openmvs"], version="2.5.0")}
    monkeypatch.setattr(catalog, "load", lambda: newer)
    said = again("newer")
    assert [s["reused"] for s in said["steps"]] == [False] * 4
    assert len(_ran(new)) == 4 and said["tool"]["version"] == "2.5.0"


def test_a_program_on_path_says_its_version_as_it_runs(tmp_path, monkeypatch):
    bin_ = _install(tmp_path / "apart", "openmvs", "0", PROGRAMS)
    _roomy(monkeypatch)
    monkeypatch.delenv("RECCE_TOOLS_DIR", raising=False)
    monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ['PATH']}")
    said = _make(tmp_path)
    assert said["tool"] == {"name": "openmvs", "version": "9.9.9", "source": "path"}
    assert [r[0] for r in _ran(bin_)] == [str(bin_ / p) for p in PROGRAMS]


def test_the_image_is_named_by_the_commit_on_its_label(monkeypatch):
    commit = "663dfe49549cbca15194f91345b942c0d20ed61c"
    monkeypatch.setattr(capabilities, "_image_said", lambda image: f"sha256:ab12|{commit}")
    record, mark = capabilities.made_by("openmvs", Path(capabilities.OPENMVS_IMAGE))
    assert record == {"name": "openmvs", "version": commit, "source": "image"}
    assert mark == "image sha256:ab12"
    # A rebuilt image without the label is still told apart.
    monkeypatch.setattr(capabilities, "_image_said", lambda image: "sha256:cd34|<no value>")
    record, mark = capabilities.made_by("openmvs", Path(capabilities.OPENMVS_IMAGE))
    assert record["version"] is None and mark == "image sha256:cd34"


@pytest.mark.parametrize("written", ["as the model is", "turned y up", "turned by its node"])
def test_the_mesh_is_y_up_whichever_way_the_build_writes_it(tools, tmp_path, written):
    """The released 2.4.0 writes the GLB in the model's frame, z up; Recce's image turns it by a
    matrix on the GLB's node."""
    bin_ = _install(tools, "openmvs", "2.4.0", PROGRAMS)
    mesh = trimesh.creation.box((1, 2, 3))
    mesh.apply_translation((4, 5, 6))
    trimesh.PointCloud(mesh.sample(2000, seed=1)).export(bin_ / "cloud.ply")
    if written == "turned y up":
        mesh.apply_transform(ZUP_TO_YUP)
    scene = trimesh.Scene()
    scene.add_geometry(mesh, transform=ZUP_TO_YUP if written == "turned by its node" else None)
    scene.export(bin_ / "box.glb")
    work = tmp_path / "work"
    work.mkdir()
    made = mesh_openmvs.run({"sfm_tar": _tar(tmp_path, 3, (64, 48))}, {}, work)
    said = trimesh.load(made["mesh_dense_glb"], force="mesh")
    assert said.bounds == pytest.approx(np.array([[3.5, 4.5, -6.0], [4.5, 7.5, -4.0]]), abs=1e-4)


# limits without the container


def _gone(pid: int) -> bool:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


def _pids(bin_: Path) -> list[int]:
    return [int((bin_ / n).read_text()) for n in ("program.pid", "child.pid")]


class _Said:
    def __init__(self):
        self.body = None

    def post(self, url, json):
        self.body = json


def test_a_native_step_over_its_limit_is_stopped_with_all_it_started(tools, tmp_path):
    bin_ = _install(
        tools, "openmvs", "2.4.0", PROGRAMS, child="ReconstructMesh", bytes=700_000_000
    )  # fmt: skip
    work = tmp_path / "work"
    work.mkdir()
    with pytest.raises(memory.StageMemoryError) as caught:
        child.run(
            "mesh/openmvs", {"sfm_tar": _tar(tmp_path, 3, (64, 48))}, {}, work,
            memory_gb=0.6, time_s=60, allowed_gb=64,
        )  # fmt: skip
    assert caught.value.oom_confirmed and caught.value.limit_bytes == 600_000_000
    assert all(_gone(pid) for pid in _pids(bin_))

    said = _Said()
    agent = Agent(said, cache_dir=tmp_path / "agent")
    agent._note_failed_step(caught.value, external.read_steps(work))
    agent._report_failure("t1", caught.value)
    assert said.body["not_this_node"] and said.body["retryable"]
    assert said.body["memory"]["step"] == "ReconstructMesh"
    assert said.body["memory"]["oom_confirmed"] is True


@pytest.mark.parametrize(
    ("stage", "tool", "programs", "program"),
    [
        ("mesh/openmvs", "openmvs", PROGRAMS, "DensifyPointCloud"),
        ("splat/brush", "brush", ("brush_app",), "brush_app"),
    ],
)
def test_a_cancelled_pass_leaves_no_program(tools, tmp_path, stage, tool, programs, program):
    bin_ = _install(tools, tool, catalog.load()[tool].version, programs, child=program)
    work = tmp_path / "work"
    work.mkdir()
    stop = threading.Event()

    def cancel():
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and not (bin_ / "child.pid").is_file():
            time.sleep(0.02)
        time.sleep(0.2)
        stop.set()

    threading.Thread(target=cancel, daemon=True).start()
    with pytest.raises(external.StoppedError):
        child.run(
            stage, {"sfm_tar": _tar(tmp_path, 3, (64, 48))}, {}, work,
            memory_gb=None, time_s=60, allowed_gb=64, stop=stop,
        )  # fmt: skip
    assert all(_gone(pid) for pid in _pids(bin_))


# which program made it


def _sheet(tmp_path, stats: dict, splat: dict | None = None) -> dict:
    trimesh.creation.box().export(tmp_path / "mesh_dense.glb")
    (tmp_path / "stats").write_text(json.dumps(stats))
    inputs = {
        "mesh_dense_glb": tmp_path / "mesh_dense.glb",
        "mesh_dense_stats": tmp_path / "stats",
    }
    if splat is not None:
        (tmp_path / "splat.ply").write_bytes(b"ply")
        (tmp_path / "splat_stats").write_text(json.dumps(splat))
        inputs |= {"splat_ply": tmp_path / "splat.ply", "splat_stats": tmp_path / "splat_stats"}
    made = STAGES["datasheet/full"].fn(inputs, {"job_id": "job-x"}, tmp_path)
    return json.loads(made["datasheet"].read_text())


OPENMVS = {"name": "openmvs", "version": "2.4.0", "source": "tools"}
BRUSH = {"name": "brush", "version": None, "source": "path"}


def test_the_datasheet_states_the_programs(tmp_path):
    sheet = _sheet(tmp_path, {"tool": OPENMVS}, {"tool": BRUSH})
    tools = {p["kind"]: p.get("tool") for p in sheet["products"]}
    assert tools["mesh_dense"] == OPENMVS and tools["splat"] == BRUSH
    assert sheet["provenance"]["programs"] == {"openmvs": OPENMVS, "brush": BRUSH}


@pytest.mark.parametrize(
    "tool",
    [None, "openmvs", {"name": "openmvs", "source": "somewhere"}, {"name": "x" * 200}],
)
def test_statistics_without_a_believable_program_state_none(tmp_path, tool):
    sheet = _sheet(tmp_path, {"tool": tool} if tool is not None else {})
    assert all("tool" not in p for p in sheet["products"])
    assert "programs" not in sheet.get("provenance", {})


def test_the_pass_record_carries_the_programs(tmp_path):
    from recon.service import pass_record

    datasheet = {"provenance": {"programs": {"openmvs": OPENMVS}}}
    pass_record.finish(tmp_path, {"made_with": {}, "chosen": {}}, {"stages": []}, datasheet)
    assert pass_record.read(tmp_path)["programs"] == {"openmvs": OPENMVS}


def test_the_splat_says_its_program_only_to_a_server_that_takes_it(tmp_path):
    assert "splat_stats" in STAGES["splat/brush"].optional
    agent = Agent(client=None, cache_dir=tmp_path / "agent")
    assert not agent._server_takes("splat_stats")
    agent.features = frozenset({"splat_stats"})
    assert agent._server_takes("splat_stats")


def test_splat_brush_notes_which_program_ran(tools, tmp_path):
    bin_ = _install(tools, "brush", "0.3.0", ("brush_app",))
    (bin_ / "brush_app").write_text(
        f"#!{sys.executable}\n"
        "import os, sys\n"
        "out = sys.argv[sys.argv.index('--export-path') + 1]\n"
        "os.makedirs(out)\n"
        "open(os.path.join(out, 'splat.ply'), 'w').write('ply')\n"
    )
    _record(bin_.parent, "brush", "0.3.0", bin_, ("brush_app",))  # as installed, at its new size
    work = tmp_path / "work"
    work.mkdir()
    made = STAGES["splat/brush"].fn({"sfm_tar": _tar(tmp_path, 3, (64, 48))}, {}, work)
    said = json.loads(made["splat_stats"].read_text())
    assert said == {"tool": {"name": "brush", "version": "0.3.0", "source": "tools"}}


@pytest.mark.parametrize("wrong", ["another archive", "another platform", "a file cut short"])
def test_an_install_the_installer_would_not_count_is_not_used(tools, wrong):
    bin_ = _install(tools, "openmvs", catalog.load()["openmvs"].version, PROGRAMS)
    record = bin_ / "installed.json"
    said = json.loads(record.read_text())
    if wrong == "another archive":
        record.write_text(json.dumps(said | {"sha256": "1" * 64}))
    elif wrong == "another platform":
        record.write_text(json.dumps(said | {"platform": "any"}))
    else:
        (bin_ / "TextureMesh").write_bytes(b"#!/bin/sh\n")
    assert capabilities.installed("openmvs") is None


def test_a_mesh_with_no_cloud_says_its_up_direction_was_not_checked(tools, tmp_path):
    bin_ = _install(tools, "openmvs", catalog.load()["openmvs"].version, PROGRAMS)
    said = _make(tmp_path)  # the stand-in's cloud is a header alone: no points to hold it to
    assert said["up_checked"] is False
    mesh = trimesh.creation.box((1, 2, 3))
    trimesh.PointCloud(mesh.sample(2000, seed=1)).export(bin_ / "cloud.ply")
    assert "up_checked" not in _make(tmp_path, name="with-cloud")


# the texture of release 2.4.0

_LEVELING_OFF = ["--global-seam-leveling", "0", "--local-seam-leveling", "0"]


def _texture_command(cmds) -> list[str]:
    (found,) = [c for c in cmds if any(str(a).endswith("TextureMesh") for a in c)]
    return [str(a) for a in found]


def _switched(cmd: list[str]) -> list[str]:
    return [
        a for flag in _LEVELING_OFF[::2] if flag in cmd for a in (flag, cmd[cmd.index(flag) + 1])
    ]


def test_release_2_4_0_textures_without_seam_levelling_and_says_so(tools, tmp_path):
    bin_ = _install(tools, "openmvs", "2.4.0", PROGRAMS)
    said = _make(tmp_path)
    assert _switched(_texture_command(_ran(bin_))) == _LEVELING_OFF
    assert said["switched_off"]["options"] == _LEVELING_OFF[::2]
    assert "black patches" in said["switched_off"]["why"]


def test_another_version_keeps_its_own_seam_levelling(tools, tmp_path, monkeypatch):
    listed = catalog.load()
    newer = listed | {"openmvs": dataclasses.replace(listed["openmvs"], version="2.5.0")}
    monkeypatch.setattr(catalog, "load", lambda: newer)
    bin_ = _install(tools, "openmvs", "2.5.0", PROGRAMS)
    said = _make(tmp_path)
    assert _switched(_texture_command(_ran(bin_))) == []
    assert "switched_off" not in said


def test_the_image_keeps_its_own_seam_levelling(tmp_path, monkeypatch):
    commit = "663dfe49549cbca15194f91345b942c0d20ed61c"
    monkeypatch.setattr(capabilities, "_image_said", lambda image: f"sha256:ab12|{commit}")
    monkeypatch.setattr(mesh_openmvs, "_runner", lambda model: (["docker", "run"], "/w"))
    _roomy(monkeypatch)
    cmds = []

    def fake(cmd, cwd, container=None):
        cmds.append(cmd)
        if any(str(a).endswith("TextureMesh") for a in cmd):
            trimesh.creation.box().export(cwd / "scene_textured.glb")
        return type("Done", (), {"returncode": 0, "stdout": "", "stderr": "", "peak_bytes": 0})()

    monkeypatch.setattr(external, "run", fake)
    said = _make(tmp_path)
    assert said["tool"]["source"] == "image"
    assert _switched(_texture_command(cmds)) == []
    assert "switched_off" not in said


_ORANGE, _BLACK, _GREY = (255, 127, 39), (0, 0, 0), (90, 90, 90)


def _textured_box(path: Path, black: int, grey: int) -> None:
    """A box whose texture has `black` and `grey` columns of 100, the rest left unused."""
    image = Image.new("RGB", (400, 400), _ORANGE)
    image.paste(_BLACK, (0, 0, 4 * black, 400))
    image.paste(_GREY, (4 * black, 0, 4 * (black + grey), 400))
    box = trimesh.creation.box()
    uv = np.zeros((len(box.vertices), 2))
    box.visual = trimesh.visual.TextureVisuals(uv=uv, image=image)
    box.export(path)


@pytest.mark.parametrize(("black", "grey", "warned"), [(5, 20, True), (1, 40, False)])
def test_a_texture_with_black_patches_is_not_delivered_silently(
    tools, tmp_path, black, grey, warned
):
    """Orange is what OpenMVS fills unused space with: 5 of 25 used columns are black, a fifth,
    where 5 of 100 would be under the tenth that is said."""
    bin_ = _install(tools, "openmvs", "2.4.0", PROGRAMS)
    _textured_box(bin_ / "box.glb", black, grey)
    said = _make(tmp_path)
    assert ("the texture has black patches" in said.get("warning", "")) is warned
