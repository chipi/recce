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
        assert reg["reprojection_px"]["median"] <= 4.0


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


def test_a_region_missed_by_run_one_is_a_gap_that_run_two_closes(tmp_path, monkeypatch):
    """RC-P3's hold-out on the preview: run 1 walks one side of the arc and never looks past
    some edges; run 2 walks the other side and sees past them."""
    from recon.preview import session as s

    # Refresh by count only: the clock makes the gap lists, and so the listed gaps, differ by
    # machine load.
    monkeypatch.setattr(s, "SURFACE_EVERY_S", 1e9)
    session = PreviewSession(tmp_path / "work")
    one, two = [15, 20, 25, 30, 35], [45, 50, 55, 60, 65, 70, 75]
    session.start_run("run-1", ARKIT_HEADER)
    feed(session, tmp_path, "run-1", one)
    session.end_run("run-1")
    first = {g["id"]: g for g in session.gaps()["gaps"] if g["kind"] == "not_seen"}
    assert first, "run 1 leaves edges no photograph looked past"
    session.start_run("run-2", ARKIT_HEADER)
    feed(session, tmp_path, "run-2", two, start=len(one))
    session.end_run("run-2")
    after = {g["id"]: g for g in session.gaps()["gaps"]}
    closed = [g for gid, g in after.items() if gid in first and g["status"]["state"] == "closed"]
    assert closed, "a not_seen gap of run 1 is closed once run 2 sees past the edge"
    assert all(g["closed_in_run"] == "run-2" and g["found_in_run"] == "run-1" for g in closed)


def _corner_surface(azimuths):
    s = surf.Surface(coloured=False)
    intr = {"fx": sc.FOCAL, "fy": sc.FOCAL, "cx": sc.CX, "cy": sc.CY, "width": sc.W, "height": sc.H}
    for az in azimuths:
        centre = sc.arc_centre(az, radius=RADIUS)
        rot, trans = sc.look_at(centre)
        w2c = np.eye(4)
        w2c[:3, :3], w2c[:3, 3] = rot, trans
        s.integrate(f"{az}", sc.render_depth(centre), intr, w2c)
    return s


def test_incremental_coverage_matches_a_full_recount():
    """Cells checked once keep their verdicts; the count after a second batch equals a recount."""
    s = _corner_surface(AZ[:3])
    tracker = surf.CoverageTracker(0.05)
    tracker.update(s.extract(), s.views)
    for az in AZ[3:]:
        centre = sc.arc_centre(az, radius=RADIUS)
        rot, trans = sc.look_at(centre)
        w2c = np.eye(4)
        w2c[:3, :3], w2c[:3, 3] = rot, trans
        intr = {"fx": sc.FOCAL, "fy": sc.FOCAL, "cx": sc.CX, "cy": sc.CY}
        s.integrate(f"{az}", sc.render_depth(centre), intr | {"width": sc.W, "height": sc.H}, w2c)
    mesh = s.extract()
    step = tracker.update(mesh, s.views)
    full = surf.coverage(mesh, s.views, 0.05)
    assert np.array_equal(step.xyz, full.xyz)
    assert np.mean(step.seen == full.seen) > 0.99
    assert np.mean(np.abs(step.n_views - full.n_views) <= 1) > 0.99


def test_edges_are_told_apart_by_what_lay_past_them():
    """A probe past each edge: never looked at, nothing back from near or far, farther, or there."""
    depth = np.full((200, 200), 1.5, np.float32)
    depth[80:120, 80:120] = 0.0
    k = np.array([[100.0, 0, 100], [0, 100.0, 100], [0, 0, 1]])
    view = surf.View("v", np.eye(4), k, depth)
    probe = surf.EDGE_PROBE_M
    mid = np.array(
        [
            [0.0 - probe, 0.0, 1.5],  # into the hole from 1.5 m
            [0.5 - probe, 0.5, 1.5],  # surface at the probe's depth
            [0.5 - probe, 0.5, 1.0],  # the view saw 1.5 m there: free space
            [50.0, 0.0, 1.0],  # outside the view
            [0.0 - probe, 0.0, 3.0],  # into the hole, but from 3 m
        ]
    )
    away = np.tile([1.0, 0.0, 0.0], (len(mid), 1))
    got = surf.classify_edges(mid, away, [view])
    want = [surf.NO_DEPTH, surf.SURFACE, surf.OPEN, surf.FRONTIER, surf.FRONTIER]
    assert got.tolist() == want


def test_a_photo_behind_a_backlog_is_placed_and_left_unchecked(tmp_path):
    session = PreviewSession(tmp_path / "work")
    session.start_run("run-a", ARKIT_HEADER)
    centre = sc.arc_centre(30, radius=RADIUS)
    img = sc.write_jpeg(tmp_path / "a.jpg", sc.render(centre))
    meta = PhotoMeta(
        photo_id="000001.jpg",
        run_id="run-a",
        sha256="a" * 64,
        width=sc.W,
        height=sc.H,
        fx=sc.FOCAL,
        fy=sc.FOCAL,
        cx=sc.CX,
        cy=sc.CY,
        pose_record=sc.arkit_record(centre),
        pose_source="belief",
    )
    placed = session.place(img, meta)
    assert placed[0]["type"] == "photo_placed"
    assert [e["reason"] for e in session.match(meta.uid, behind=4)] == ["not_checked"]
    verdicts = session.quality()["images"]
    assert [v["reason"] for v in verdicts] == ["not_checked"]
    assert session.snapshot()["cameras"][0]["placed_by"] == "device"


def _arc_photo(tmp_path, n, az):
    centre = sc.arc_centre(az, radius=RADIUS)
    img = sc.write_jpeg(tmp_path / f"{n:06d}.jpg", sc.render(centre))
    meta = PhotoMeta(
        photo_id=f"{n:06d}.jpg",
        run_id="run-a",
        sha256=f"{n:064d}",
        width=sc.W,
        height=sc.H,
        fx=sc.FOCAL,
        fy=sc.FOCAL,
        cx=sc.CX,
        cy=sc.CY,
        pose_record=sc.arkit_record(centre),
        pose_source="belief",
    )
    return img, meta


def test_photos_skipped_behind_a_backlog_are_matched_when_it_catches_up(tmp_path):
    """A phone that sends faster than the matcher keeps up (2026-12-23: 51 of 89 photographs of a
    real run stayed `not_checked` for good) gets every photograph checked once the matcher is
    idle."""
    session = PreviewSession(tmp_path / "work")
    session.start_run("run-a", ARKIT_HEADER)
    metas = []
    for n, az in enumerate([0, 8, 16, 24, 32, 40], start=1):
        img, meta = _arc_photo(tmp_path, n, az)
        session.place(img, meta)
        metas.append(meta)
    session.match(metas[0].uid, behind=0)
    session.match(metas[1].uid, behind=0)
    for meta in metas[2:]:
        assert [e["reason"] for e in session.match(meta.uid, behind=4)] == ["not_checked"]
    assert session.skipped_count() == 4
    session.catch_up(limit=1)
    assert session.skipped_count() == 3
    reasons = [v["reason"] for v in session.quality()["images"]]
    assert reasons.count("not_checked") == 3
    session.catch_up(limit=None)
    assert session.skipped_count() == 0
    assert "not_checked" not in [v["reason"] for v in session.quality()["images"]]


def test_the_end_of_a_run_matches_what_was_skipped(tmp_path):
    session = PreviewSession(tmp_path / "work")
    session.start_run("run-a", ARKIT_HEADER)
    metas = []
    for n, az in enumerate([0, 8, 16, 24], start=1):
        img, meta = _arc_photo(tmp_path, n, az)
        session.place(img, meta)
        metas.append(meta)
    session.match(metas[0].uid, behind=0)
    for meta in metas[1:]:
        session.match(meta.uid, behind=4)
    events = session.end_run("run-a")
    assert session.skipped_count() == 0
    assert events[-1]["type"] == "run_ended"
    assert "not_checked" not in [v["reason"] for v in session.quality()["images"]]


def test_incremental_edge_verdicts_match_a_full_pass():
    s = _corner_surface(AZ[:3])
    tracker = surf.EdgeTracker()
    tracker.update(*surf.boundary_edges(s.extract()), s.views)
    s2 = _corner_surface(AZ)
    mid, away = surf.boundary_edges(s2.extract())
    step = tracker.update(mid, away, s2.views)
    assert np.mean(step == surf.classify_edges(mid, away, s2.views)) > 0.99


def test_an_edge_gap_says_why_the_surface_stops(one_run):
    """Each edge gap counts its edges by verdict; a piece mostly seen once says so."""
    session, _, _ = one_run
    edges = [g for g in session.gaps()["gaps"] if g["kind"] in ("not_seen", "no_depth")]
    assert edges
    for g in edges:
        verdicts = g["evidence"]["edge_verdicts"]
        assert sum(verdicts.values()) == g["evidence"]["edge_vertices"]
        once = g["kind"] == "not_seen" and verdicts.get("seen_once", 0) * 2 > sum(verdicts.values())
        want = (
            "Shoot behind this from two sides"
            if once
            else {"not_seen": "Step round", "no_depth": "Move closer"}[g["kind"]]
        )
        assert g["text"]["title"].startswith(want), (g["text"]["title"], verdicts)
        assert g["text"]["where"].startswith(f"{g['evidence']['extent_m']:.1f} m long")
