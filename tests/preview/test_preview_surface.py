"""ADR-0001: with device poses and depth the preview places every photograph at once and grows a
surface; matching only confirms. Synthetic depth of the textured corner, exact by construction."""

import numpy as np
import pytest
import synthetic_scene as sc

from recon import surface as surf
from recon.preview import PhotoMeta, PreviewSession

ARKIT_HEADER = {
    "pose_convention": {
        "direction": "camera_to_world",
        "camera_axes": "opengl",
        "world_up": "+y",
        "handedness": "right",
    },
    "frame": {"name": "arkit"},
    "depth": {"registration": "aligned"},
}
RADIUS = 2.6  # within the phone's depth range; the corner's far side is under 5 m away
AZ = [15, 25, 35, 45, 55, 65, 75]


def feed(session, tmp, run, azimuths, crop=None, start=0, on_event=None):
    events = []
    for n, az in enumerate(azimuths):
        i = start + n
        centre = sc.arc_centre(az, radius=RADIUS)
        img = sc.write_jpeg(tmp / f"{run}-{i}.jpg", sc.render(centre))
        depth = sc.render_depth(centre)
        if crop is not None:
            depth = crop(depth)
        dpath = sc.write_depth(tmp / f"{run}-{i}-depth.png", depth)
        meta = PhotoMeta(
            photo_id=f"{i:06d}.jpg",
            run_id=run,
            sha256=f"{run}{i:060x}",
            width=sc.W,
            height=sc.H,
            fx=sc.FOCAL,
            fy=sc.FOCAL,
            cx=sc.CX,
            cy=sc.CY,
            pose_record=sc.arkit_record(centre),
            pose_source="belief",
            depth_path=dpath,
        )
        events += session.add_photo(img, meta, on_event)
    return events


@pytest.fixture(scope="module")
def one_run(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("surface")
    session = PreviewSession(tmp / "work")
    session.start_run("run-a", ARKIT_HEADER)
    early: list[dict] = []
    events = feed(session, tmp, "run-a", AZ, on_event=early.extend)
    events += session.end_run("run-a")
    return session, early, events


def test_every_photo_is_placed_at_the_device_pose_before_matching(one_run):
    session, early, _ = one_run
    placed = [e for e in early if e["type"] == "photo_placed"]
    assert len(placed) == len(AZ)
    for e in placed:
        assert e["camera"]["placed_by"] == "device"
        assert e["camera"]["position"] is not None
        assert e["latency_s"] >= 0
    snap = session.snapshot()
    assert sum(c["position"] is not None for c in snap["cameras"]) == len(AZ)
    assert snap["scale_state"] == "metric-from-priors"
    assert snap["frame"]["up"] == "+z"


def test_the_device_pose_is_where_the_camera_is_drawn(one_run):
    session, _, _ = one_run
    for cam in session.snapshot()["cameras"]:
        i = int(cam["photo_id"][:6])
        want = sc.arc_centre(AZ[i], radius=RADIUS)
        got = np.array([cam["position"][k] for k in "xyz"])
        assert np.linalg.norm(got - want) < 1e-6


def test_no_camera_moves_during_a_run(one_run):
    _, early, events = one_run
    during = early + [e for e in events if e["type"] != "run_ended"]
    assert not any(e.get("reset") for e in during if e["type"] == "photo_registered")
    assert all(e["type"] != "photo_registered" for e in during)


def test_a_surface_grows_and_is_written_for_the_browser(one_run):
    session, early, events = one_run
    updates = [e for e in early + events if e["type"] == "surface_updated"]
    assert updates and updates[-1]["views"] == len(AZ)
    assert updates[-1]["triangles"] > 1000
    assert (session.workdir / updates[-1]["file"]).is_file()
    snap = session.snapshot()
    assert snap["surface"]["views"] == len(AZ)
    assert abs(snap["floor_z"]) < 0.03
    depths = [c["depth_m"] for c in snap["cameras"]]
    assert all(1.0 < d < 4.0 for d in depths)


def test_no_photo_is_pending_and_confirmation_is_reported(one_run):
    session, _, _ = one_run
    q = session.quality()
    assert all(v["reason"] != "pending" for v in q["images"])
    reg = q["registration"]
    assert reg["placed_by_device"] == len(AZ)
    assert reg["confirmed"] == sum(v["verdict"] == "registered" for v in q["images"])
    if reg["confirmed"]:
        assert reg["confirmed_offset_m"]["median"] < 0.05


def test_a_placed_photo_is_never_a_not_joined_gap(one_run):
    session, _, _ = one_run
    gl = session.gaps()
    assert gl["reconstruction"]["strategy"] == "preview/device-surface"
    assert all(g["kind"] != "photo_not_joined" for g in gl["gaps"])


def test_the_surface_matches_the_corner():
    """Fusion of exact depth puts the surface on the three planes, within a voxel."""
    s = surf.Surface(coloured=False)
    for az in AZ:
        centre = sc.arc_centre(az, radius=RADIUS)
        rot, trans = sc.look_at(centre)
        w2c = np.eye(4)
        w2c[:3, :3], w2c[:3, 3] = rot, trans
        intr = {"fx": sc.FOCAL, "fy": sc.FOCAL, "cx": sc.CX, "cy": sc.CY}
        intr |= {"width": sc.W, "height": sc.H}
        assert s.integrate(f"{az}", sc.render_depth(centre), intr, w2c)
    v = np.asarray(s.extract().vertices)
    dist = np.min(np.abs(v), axis=1)  # distance to the nearest of x=0, y=0, z=0
    assert np.median(dist) < surf.VOXEL_M / 2
    cov = surf.coverage(s.extract(), s.views, 0.05)
    assert np.median(cov.n_views) >= 3


@pytest.mark.parametrize("grey", [200, 255])
def test_surface_colours_stay_in_range(grey):
    """White fuses to 1.0000001 in Open3D; it must not be taken for a 0..255 colour."""
    s = surf.Surface()
    intr = {"fx": sc.FOCAL, "fy": sc.FOCAL, "cx": sc.CX, "cy": sc.CY, "width": sc.W, "height": sc.H}
    for az in (20, 40, 60):
        centre = sc.arc_centre(az, radius=RADIUS)
        rot, trans = sc.look_at(centre)
        w2c = np.eye(4)
        w2c[:3, :3], w2c[:3, 3] = rot, trans
        rgb = np.full((sc.H, sc.W, 3), grey, np.uint8)
        s.integrate(str(az), sc.render_depth(centre), intr, w2c, rgb)
    colours = np.asarray(s.extract().vertex_colors)
    assert np.median(colours) == pytest.approx(grey / 255, abs=0.01)
    glb = surf.to_glb(s.extract(), 0.04)
    import io

    import trimesh

    m = trimesh.load(io.BytesIO(glb), file_type="glb", force="mesh")
    assert np.median(np.asarray(m.visual.vertex_colors)[:, :3]) == pytest.approx(grey, abs=3)


def test_a_region_missed_by_run_one_is_a_gap_that_run_two_closes(tmp_path):
    """RC-P3's hold-out on the preview: run 1's depth stops short; run 2 sees past it."""
    session = PreviewSession(tmp_path / "work")

    def near_only(depth):
        return np.where(depth < 2300, depth, 0).astype(np.uint16)

    session.start_run("run-1", ARKIT_HEADER)
    feed(session, tmp_path, "run-1", AZ, crop=near_only)
    session.end_run("run-1")
    first = {g["id"]: g for g in session.gaps()["gaps"] if g["kind"] == "not_seen"}
    assert first, "run 1's cut-off depth leaves an edge in the surface"
    session.start_run("run-2", ARKIT_HEADER)
    feed(session, tmp_path, "run-2", AZ, start=len(AZ))
    session.end_run("run-2")
    after = {g["id"]: g for g in session.gaps()["gaps"]}
    closed = [g for gid, g in after.items() if gid in first and g["status"]["state"] == "closed"]
    assert closed, "a not_seen gap of run 1 is closed once run 2 sees past the edge"
    assert all(g["closed_in_run"] == "run-2" and g["found_in_run"] == "run-1" for g in closed)
