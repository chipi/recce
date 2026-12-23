import math
import threading
from pathlib import Path

import numpy as np
import pytest
import synthetic_scene as sc

from recon.capture_set import CaptureSetError, PoseConvention
from recon.gaps import GapTracker
from recon.model import Pose
from recon.preview import PhotoMeta, PreviewError, PreviewSession, choose_pairs
from recon.preview.types import RunHeader

AZ = [20, 30, 40, 50, 60, 70]

ARKIT_HEADER = {
    "pose_convention": {
        "direction": "camera_to_world",
        "camera_axes": "opengl",
        "world_up": "+y",
        "handedness": "right",
    },
    "frame": {"name": "arkit"},
    "clock": {"epoch": "e1"},
    "depth": {"registration": "aligned"},
}


def meta(i: int, run: str = "run-a", **kw) -> PhotoMeta:
    base = {
        "photo_id": f"{i:06d}.jpg",
        "run_id": run,
        "sha256": f"{i:064x}",
        "width": sc.W,
        "height": sc.H,
        "fx": sc.FOCAL,
        "fy": sc.FOCAL,
        "cx": sc.CX,
        "cy": sc.CY,
    }
    return PhotoMeta(**(base | kw))


def feed(session, tmp_path: Path, azimuths, run="run-a", priors=False, other=False):
    events = []
    for i, az in enumerate(azimuths):
        centre = sc.arc_centre(az)
        img = sc.write_jpeg(tmp_path / f"{run}-{i}.jpg", sc.render(centre, other))
        extra = {"pose_record": sc.arkit_record(centre), "pose_source": "belief"} if priors else {}
        events += session.add_photo(img, meta(i, run, **extra))
    return events


def registered(session: PreviewSession) -> list[dict]:
    return [c for c in session.snapshot()["cameras"] if c["registered"]]


def types(events) -> list[str]:
    return [e["type"] for e in events]


@pytest.fixture(scope="module")
def no_priors(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("noprior")
    session = PreviewSession(tmp / "work")
    session.start_run("run-a", {"pose_convention": {"direction": "camera_to_world"}})
    events = feed(session, tmp, AZ)
    events += session.end_run("run-a")
    return session, events


@pytest.fixture(scope="module")
def with_priors(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("prior")
    session = PreviewSession(tmp / "work")
    session.start_run("run-a", ARKIT_HEADER)
    events = feed(session, tmp, AZ, priors=True)
    events += session.end_run("run-a")
    return session, events


def test_photos_register_one_at_a_time_without_priors(no_priors):
    session, events = no_priors
    assert len(registered(session)) >= 5
    assert "photo_registered" in types(events)
    assert types(events)[-1] == "run_ended"
    snap = session.snapshot()
    assert snap["scale_state"] == "arbitrary"
    assert snap["frame"]["up"] is None
    assert snap["points"]["count"] > 100


def test_snapshot_shape_is_flat_points_and_structured_poses(no_priors):
    session, _ = no_priors
    snap = session.snapshot()
    pts = snap["points"]
    assert len(pts["xyz"]) == 3 * pts["count"] == len(pts["rgb"])
    assert all(0 <= v <= 255 for v in pts["rgb"])
    cam = next(c for c in snap["cameras"] if c["registered"])
    assert set(cam) == {
        "photo_id",
        "run_id",
        "registered",
        "confirmed",
        "component",
        "placed_by",
        "agreement_m",
        "depth_m",
        "position",
        "orientation",
        "direction",
        "intrinsics",
    }
    assert set(cam["position"]) == {"x", "y", "z"}
    assert set(cam["orientation"]) == {"x", "y", "z", "w"}
    assert cam["direction"] == "camera_to_world"
    assert math.isclose(sum(v * v for v in cam["orientation"].values()), 1.0, rel_tol=1e-6)
    assert set(cam["intrinsics"]) == {"fx", "fy", "cx", "cy", "width", "height"}


def test_registered_event_carries_camera_and_new_points(no_priors):
    _, events = no_priors
    ev = next(e for e in events if e["type"] == "photo_registered")
    assert ev["camera"]["registered"] is True
    assert len(ev["new_points"]["xyz"]) == 3 * ev["new_points"]["count"]
    assert ev["latency_s"] > 0


def test_gaps_updated_follows_every_photo_and_carries_the_gaps(no_priors):
    _, events = no_priors
    updates = [e for e in events if e["type"] == "gaps_updated"]
    assert len(updates) >= 6
    assert updates[-1]["count"] == len(updates[-1]["gaps"])
    assert all(e["latency_s"] > 0 for e in updates[:-1])


def test_latencies_are_measured_for_every_photo(no_priors):
    session, _ = no_priors
    rows = session.latencies()
    assert len(rows) == 6
    assert all(r["received_to_gaps_s"] > 0 for r in rows)
    assert sum(r["received_to_registered_s"] is not None for r in rows) >= 5
    lat = session.quality()["latency"]
    assert lat["source_pixels"] == [sc.W * sc.H]
    assert "understate" in lat["note"]


def test_quality_state_fields(no_priors):
    session, _ = no_priors
    q = session.quality()
    assert q["quality"] == 1
    assert q["scale"]["state"] == "arbitrary"
    assert q["registration"]["images"] == 6
    assert q["registration"]["registered"] >= 5
    assert q["registration"]["components"] == 1
    assert len(q["images"]) == 6
    assert q["reprojection"]["mean_px"] < 2.0
    assert q["reprojection"]["p95_px"] >= q["reprojection"]["mean_px"]
    assert q["frame"]["residual_rms_m"] is None


def test_datasheet_without_priors_says_size_unknown(no_priors):
    session, _ = no_priors
    d = session.datasheet()
    assert d["datasheet"] == 1
    assert d["kind"] == "preview"
    assert d["scale"]["state"] == "arbitrary"
    assert d["scale"]["statement"] == "Size unknown."
    assert d["registration"]["photos"] == 6
    assert d["registration"]["registered"] >= 5
    assert d["frame"]["axes"]["units"] == "model"


def test_gap_list_names_its_ruleset_and_thresholds(no_priors):
    session, _ = no_priors
    g = session.gaps()
    assert g["gap_list"] == 1
    assert g["ruleset"] == "gaps-2"
    assert g["thresholds"]["thin_angle_deg"] == 15.0
    assert g["frame"]["scale_state"] == "arbitrary"
    for gap in g["gaps"]:
        assert gap["id"].startswith("gap-")
        assert gap["kind"] in {"photo_not_joined", "few_photos", "thin_angle"}
        assert gap["found_in_run"] == "run-a"
        assert gap["status"]["state"] == "open"
        assert gap["close_when"]


def test_priors_put_the_model_in_their_frame_at_metric_scale(with_priors):
    session, _ = with_priors
    snap = session.snapshot()
    assert snap["scale_state"] == "metric-from-priors"
    assert snap["frame"] == {"name": "arkit", "up": "+z"}
    cams = registered(session)
    assert len(cams) >= 5
    errs = []
    for c in cams:
        i = int(c["photo_id"].split(".")[0])
        truth = sc.arc_centre(AZ[i])
        got = np.array([c["position"][k] for k in "xyz"])
        errs.append(np.linalg.norm(got - truth))
    assert max(errs) < 0.3
    q = session.quality()
    assert q["frame"]["residual_rms_m"] < 0.2
    assert q["frame"]["up"] == "+z"


def test_priors_are_converted_by_the_runs_declared_convention(with_priors):
    session, _ = with_priors
    conv = session.conversions
    kinds = {c["what"] for c in conv}
    assert kinds == {"pose_convention", "principal_point"}
    pose = next(c for c in conv if c["what"] == "pose_convention")
    assert pose["from"] == "camera_to_world,opengl,+y"
    assert pose["to"] == "camera_to_world,opencv,+z"
    pp = next(c for c in conv if c["what"] == "principal_point")
    assert pp["offset_px"] == 0.5
    assert session.quality()["conversions"] == conv


def test_datasheet_with_priors_states_metric_from_priors(with_priors):
    session, _ = with_priors
    d = session.datasheet()
    assert d["scale"]["state"] == "metric-from-priors"
    assert "belief" in d["scale"]["statement"]
    assert d["frame"]["axes"] == {"up": "+z", "handedness": "right", "units": "m"}
    assert d["frame"]["placement"]["status"] == "estimated"


def test_with_priors_cameras_stand_at_the_device_and_never_move(with_priors):
    """ADR-0001: placed on arrival, confirmed later, no reset that moves a camera."""
    _, events = with_priors
    assert not [e for e in events if e.get("reset")]
    placed = [e for e in events if e["type"] == "photo_placed"]
    assert len(placed) == len(AZ)
    assert all(e["camera"]["placed_by"] == "device" for e in placed)
    confirmed = [e for e in events if e["type"] == "photo_confirmed"]
    assert len(confirmed) >= 3
    assert all(e["camera"]["confirmed"] for e in confirmed)
    assert sum(e["count"] for e in events if e["type"] == "points_added") > 0


def test_a_photo_that_cannot_join_is_held_then_becomes_a_gap(tmp_path):
    session = PreviewSession(tmp_path / "work")
    session.start_run("run-a", {})
    feed(session, tmp_path, [30, 38, 46, 54])
    stray = sc.write_jpeg(tmp_path / "stray.jpg", sc.noise_image())
    events = session.add_photo(stray, meta(99))
    held = [e for e in events if e["type"] == "photo_held"]
    assert held
    assert held[0]["photo_id"] == "000099.jpg"
    assert held[0]["run_id"] == "run-a"
    assert held[0]["reason"] in {"no_pairs_matched", "too_few_matches"}
    session.end_run("run-a")
    gaps = [g for g in session.gaps()["gaps"] if g["kind"] == "photo_not_joined"]
    assert [g["evidence"]["photo"]["id"] for g in gaps] == ["000099.jpg"]
    assert gaps[0]["scope"] == "photo"
    assert gaps[0]["evidence"]["solver"]["reason_code"] == held[0]["reason"]
    assert gaps[0]["close_when"] == {"photo_registered": True}
    q = session.quality()
    assert [i["verdict"] for i in q["images"]].count("not_joined") == 1
    assert session.datasheet()["registration"]["not_joined"] == {held[0]["reason"]: 1}


def test_a_narrow_arc_gives_thin_angle_and_a_second_run_settles_it(tmp_path):
    session = PreviewSession(tmp_path / "work")
    session.start_run("run-a", {})
    feed(session, tmp_path, [40, 44, 48, 52], run="run-a")
    session.end_run("run-a")
    first = session.gaps()["gaps"]
    thin = [g for g in first if g["kind"] == "thin_angle"]
    assert thin, [g["kind"] for g in first]
    assert thin[0]["scope"] == "region"
    assert thin[0]["region"]["shape"] == "sphere"
    assert thin[0]["evidence"]["triangulation_angle_deg"]["median"] < 15.0
    assert thin[0]["found_in_run"] == "run-a"
    ids = {g["id"] for g in first}

    session.start_run("run-b", {})
    feed(session, tmp_path, [12, 26, 66, 80], run="run-b")
    session.end_run("run-b")
    after = {g["id"]: g for g in session.gaps()["gaps"]}
    assert ids <= set(after), "a gap of the first run is never dropped"
    for gid in ids:
        g = after[gid]
        assert g["found_in_run"] == "run-a"
        if g["status"]["state"] == "closed":
            assert g["closed_in_run"] == "run-b"
        else:
            assert g["closed_in_run"] is None


def _fake_gap(tracker: GapTracker, kind: str, centre, radius: float, photo=None) -> dict:
    gid = tracker.assign(kind, None if centre is None else np.array(centre, float), radius, photo)
    gap = {"id": gid, "status": {"state": "open"}}
    tracker.remember(gap)
    return gap


def test_tracker_keeps_ids_across_recomputation_and_never_reuses_one():
    t = GapTracker()
    t.begin("r1")
    a = _fake_gap(t, "thin_angle", (0, 0, 0), 1.0)
    t.begin("r1")
    again = _fake_gap(t, "thin_angle", (0.5, 0, 0), 1.0)
    assert again["id"] == a["id"]
    t.begin("r1")
    near, far = (
        _fake_gap(t, "thin_angle", (0.4, 0, 0), 0.3),
        _fake_gap(t, "thin_angle", (9, 0, 0), 1),
    )
    assert near["id"] == a["id"] != far["id"]


def test_tracker_closes_an_earlier_runs_gap_and_drops_the_same_runs():
    t = GapTracker()
    t.begin("r1")
    kept = _fake_gap(t, "thin_angle", (0, 0, 0), 1.0)
    gone = _fake_gap(t, "photo_not_joined", None, 0.0, "r1/000003.jpg")
    t.finalise("r1")
    assert t.closed() == []

    t.begin("r2")
    new = _fake_gap(t, "thin_angle", (50, 0, 0), 1.0)
    t.finalise("r2")
    closed = {g["id"]: g for g in t.closed()}
    assert set(closed) == {kept["id"], gone["id"]}
    assert all(
        g["closed_in_run"] == "r2" and g["status"]["state"] == "closed" for g in closed.values()
    )

    t.begin("r3")
    revived = _fake_gap(t, "thin_angle", (0, 0, 0), 1.0)
    assert revived["id"] not in {kept["id"], gone["id"], new["id"]}

    t.begin("r3")
    _fake_gap(t, "thin_angle", (50, 0, 0), 1.0)
    t.finalise("r3")
    assert {g["id"] for g in t.closed()} == {kept["id"], gone["id"]}


def test_two_photos_give_the_few_photos_gap_for_the_whole_model(tmp_path):
    session = PreviewSession(tmp_path / "work")
    session.start_run("run-a", {})
    feed(session, tmp_path, [30, 45])
    gaps = session.gaps()["gaps"]
    few = [g for g in gaps if g["kind"] == "few_photos"]
    assert len(few) == 1
    assert few[0]["scope"] == "reconstruction"
    assert few[0]["close_when"] == {"registered_photos_min": 3}


def test_gap_ids_survive_recomputation(tmp_path):
    session = PreviewSession(tmp_path / "work")
    session.start_run("run-a", {})
    feed(session, tmp_path, [40, 43, 46, 49])
    a = session.gaps()["gaps"]
    b = session.gaps()["gaps"]
    assert [g["id"] for g in a] == [g["id"] for g in b]


def test_a_pose_record_needs_a_declared_convention(tmp_path):
    session = PreviewSession(tmp_path / "work")
    img = sc.write_jpeg(tmp_path / "a.jpg", sc.render(sc.arc_centre(40)))
    rec = sc.arkit_record(sc.arc_centre(40))
    with pytest.raises(PreviewError, match="no pose_convention"):
        session.add_photo(img, meta(0, pose_record=rec))


def test_pose_and_pose_record_together_are_refused(tmp_path):
    session = PreviewSession(tmp_path / "work")
    session.start_run("run-a", ARKIT_HEADER)
    img = sc.write_jpeg(tmp_path / "a.jpg", sc.render(sc.arc_centre(40)))
    pose = Pose.from_wire(
        sc.arkit_record(sc.arc_centre(40)), PoseConvention("camera_to_world", "opengl", "+y")
    )
    with pytest.raises(PreviewError, match="not both"):
        session.add_photo(img, meta(0, pose=pose, pose_record=sc.arkit_record(sc.arc_centre(40))))


def test_a_size_that_differs_from_the_meta_is_refused(tmp_path):
    session = PreviewSession(tmp_path / "work")
    img = sc.write_jpeg(tmp_path / "a.jpg", sc.render(sc.arc_centre(40)))
    with pytest.raises(PreviewError, match="decoded"):
        session.add_photo(img, meta(0, width=640, height=480))


def test_the_same_photo_id_in_two_runs_is_two_photos(tmp_path):
    session = PreviewSession(tmp_path / "work")
    session.start_run("run-a", {})
    session.start_run("run-b", {})
    feed(session, tmp_path, [30, 40], run="run-a")
    feed(session, tmp_path, [35, 45], run="run-b")
    cams = session.snapshot()["cameras"]
    assert len(cams) == 4
    assert sorted(c["run_id"] for c in cams).count("run-b") == 2
    assert len({(c["run_id"], c["photo_id"]) for c in cams}) == 4


def test_a_run_cannot_start_twice_and_an_unknown_run_cannot_end(tmp_path):
    session = PreviewSession(tmp_path / "work")
    session.start_run("run-a", {})
    with pytest.raises(PreviewError, match="already started"):
        session.start_run("run-a", {})
    with pytest.raises(PreviewError, match="never started"):
        session.end_run("run-z")


def test_pose_from_wire_round_trips_through_the_engine_convention():
    conv = PoseConvention("camera_to_world", "opengl", "+y")
    centre = sc.arc_centre(50)
    pose = Pose.from_wire(sc.arkit_record(centre), conv)
    assert np.allclose(pose.centre, centre, atol=1e-9)
    rot, trans = sc.look_at(centre)
    assert np.allclose(np.array(pose.rot), rot, atol=1e-9)
    assert np.allclose(np.array(pose.trans), trans, atol=1e-9)
    wire = pose.to_wire()
    assert wire["direction"] == "camera_to_world"
    assert set(wire["position"]) == {"x", "y", "z"}
    assert set(wire["orientation"]) == {"x", "y", "z", "w"}


def test_run_header_reads_the_simulators_key_names():
    h = RunHeader.from_dict(
        {
            "manifest": {
                "pose_convention": {"direction": "world_to_camera", "axes": "opencv", "up": "+z"},
                "frame": {"name": "scan"},
            }
        }
    )
    assert h.pose_convention == PoseConvention("world_to_camera", "opencv", "+z")
    assert h.frame == {"name": "scan"}
    assert h.intrinsics_origin == "centre"


def test_run_header_refuses_a_left_handed_world_and_bad_keys():
    with pytest.raises(CaptureSetError, match="left-handed"):
        RunHeader.from_dict({"pose_convention": {"handedness": "left"}})
    with pytest.raises(CaptureSetError, match="unreadable"):
        RunHeader.from_dict({"pose_convention": {"bogus": 1}})
    with pytest.raises(CaptureSetError, match="pixel_origin"):
        RunHeader.from_dict({"intrinsics": {"pixel_origin": "middle"}})


def test_choose_pairs_uses_priors_and_skips_opposite_views():
    def at(x: float, yaw_deg: float = 0.0) -> PhotoMeta:
        a = math.radians(yaw_deg)
        rot = (
            (math.cos(a), 0.0, -math.sin(a)),
            (0.0, 1.0, 0.0),
            (math.sin(a), 0.0, math.cos(a)),
        )
        # camera centre (x, 0, 0): trans = -R c
        trans = (-rot[0][0] * x, -rot[1][0] * x, -rot[2][0] * x)
        return meta(int(x * 10), pose=Pose(rot, trans))

    photos = [at(0.0), at(5.0), at(0.1, 180.0), at(0.2), at(0.3)]
    assert choose_pairs(4, photos, k=2) == [3, 0]
    assert 2 not in choose_pairs(4, photos, k=10)


def test_choose_pairs_without_priors_takes_the_latest():
    photos = [meta(i) for i in range(30)]
    assert choose_pairs(29, photos, k=3) == [26, 27, 28]
    assert choose_pairs(0, photos) == []


def test_a_limited_tracking_state_keeps_a_prior_out_of_the_alignment():
    pose = Pose(((1.0, 0, 0), (0, 1.0, 0), (0, 0, 1.0)), (0.0, 0.0, 0.0))
    assert meta(0, pose=pose, tracking_state="normal").prior_usable
    assert meta(0, pose=pose).prior_usable
    assert not meta(0, pose=pose, tracking_state="limited:excessiveMotion").prior_usable
    assert not meta(0, pose=pose, tracking_state="not_available").prior_usable
    assert not meta(0).prior_usable


def test_a_scene_that_splits_keeps_both_components_in_the_priors_frame(tmp_path):
    session = PreviewSession(tmp_path / "work")
    session.start_run("run-a", ARKIT_HEADER)
    azimuths = [30, 38, 46]
    feed(session, tmp_path, azimuths, run="run-a", priors=True)
    # The same camera poses seeing a room that shares no feature with the first.
    session.start_run("run-b", ARKIT_HEADER)
    feed(session, tmp_path, azimuths, run="run-b", priors=True, other=True)
    stray_centre = sc.arc_centre(40)
    stray = sc.write_jpeg(tmp_path / "stray.jpg", sc.noise_image())
    session.add_photo(
        stray,
        meta(9, "run-b", pose_record=sc.arkit_record(stray_centre), pose_source="belief"),
    )
    session.end_run("run-b")

    snap = session.snapshot()
    cams = snap["cameras"]
    joined = [c for c in cams if c["registered"]]
    assert len(joined) == 6
    assert {c["component"] for c in joined} == {0, 1}
    assert snap["scale_state"] == "metric-from-priors"
    for c in joined:
        i = int(c["photo_id"].split(".")[0])
        got = np.array([c["position"][k] for k in "xyz"])
        assert np.linalg.norm(got - sc.arc_centre(azimuths[i])) < 0.3, c["photo_id"]
    placed = [c for c in cams if not c["registered"]]
    assert len(placed) == 1
    assert placed[0]["placed_by"] == "device"
    assert placed[0]["component"] is None
    assert np.allclose([placed[0]["position"][k] for k in "xyz"], stray_centre, atol=1e-6)

    q = session.quality()["registration"]
    assert q["components"] == 2
    agreement = q["agreement_with_device"]
    assert [a["agrees"] for a in agreement] == [True, True]
    assert all(a["median_offset_m"] <= 0.10 for a in agreement)
    assert q["component_sizes"] == [3, 3]
    # The device placed the stray photograph, so it is not a gap; its verdict says why it is
    # unconfirmed instead of "pending".
    assert all(g["kind"] != "photo_not_joined" for g in session.gaps()["gaps"])
    verdicts = {v["photo_id"]: v for v in session.quality()["images"] if v["run_id"] == "run-b"}
    assert verdicts["000009.jpg"]["reason"] != "pending"


def test_a_component_that_disagrees_with_the_device_is_not_drawn():
    """A component whose cameras sit far from their priors falls back to the priors."""
    from recon.preview import session as s

    class FakeImage:
        def __init__(self, centre):
            self._c = centre

        def projection_center(self):
            return self._c

    class FakeRecon:
        def __init__(self, centres):
            self._c = centres

        def exists_image(self, iid):
            return iid in self._c

        def image(self, iid):
            img = FakeImage(self._c[iid])
            img.has_pose = True
            return img

        def transform(self, sim):
            pass

        def num_reg_images(self):
            return len(self._c)

    session = s.PreviewSession.__new__(s.PreviewSession)
    truth = {i: np.array([float(i), 0.0, 0.0]) for i in range(4)}
    squashed = {i: np.array([0.0, 0.0, 0.0]) for i in range(4)}
    from types import SimpleNamespace as Ns

    photos = [Ns(uid=f"r/{i}", prior_usable=True, pose=Ns(centre=truth[i])) for i in range(4)]
    session._photos = photos
    session._image_ids = {p.uid: i for i, p in enumerate(photos)}
    session._names = {p.uid: f"{i:06d}.jpg" for i, p in enumerate(photos)}
    session._comps = [FakeRecon(squashed)]
    session._comp_aligned = [False]
    session._comp_agreement = {}
    session._comp_outliers = {}
    session._judged_at = {}
    session._state_lock = threading.RLock()
    orig = s.pycolmap.align_reconstruction_to_locations
    s.pycolmap.align_reconstruction_to_locations = lambda *a, **k: object()
    try:
        assert session._align_component(0) is False
    finally:
        s.pycolmap.align_reconstruction_to_locations = orig
    assert session._comp_aligned == [False]
    assert session._comp_agreement[0]["agrees"] is False
    assert session._comp_agreement[0]["max_offset_m"] == 3.0

    # One camera 1.5 m off in a component that otherwise agrees: the component is drawn, that
    # camera is not confirmed and is reported on its own.
    one_off = {i: truth[i] + (np.array([0.0, 1.5, 0.0]) if i == 3 else 0.0) for i in range(4)}
    session._comps = [FakeRecon(one_off)]
    session._comp_aligned = [False]
    s.pycolmap.align_reconstruction_to_locations = lambda *a, **k: object()
    try:
        assert session._align_component(0) is True
    finally:
        s.pycolmap.align_reconstruction_to_locations = orig
    assert session._comp_aligned == [True]
    assert set(session._comp_outliers[0]) == {3}
    assert "r/3" not in session._drawn_ids() and "r/2" in session._drawn_ids()


def test_a_gap_ranked_out_of_the_list_stays_open_and_a_shown_one_keeps_its_place():
    from recon import gaps as g

    t = GapTracker()
    xyz = np.array([[float(i) * 2, 0.0, 0.0] for i in range(7)])

    def groups(sizes):
        # One sample per region keeps the geometry trivial; the size ranks them.
        return [np.full(n, i) for i, n in enumerate(sizes)]

    t.begin("r1")
    left: dict = {}
    shown = g._shown(
        g._candidates(xyz, groups([70, 60, 50, 40, 30, 20, 10]), "far", t, 0.15), "far", t, left
    )
    for c in shown:
        t.remember({"id": c["id"], "status": {"state": "open"}})
    t.shown = {c["id"] for c in shown}
    first = [c["id"] for c in shown]
    assert left == {"far": 2}
    t.finalise("r1")
    t.begin("r2")
    # Run 2: the 5th region shrinks below the 6th, but within the bonus; the 1st falls to last.
    left = {}
    shown = g._shown(
        g._candidates(xyz, groups([5, 60, 50, 40, 25, 30, 10]), "far", t, 0.15), "far", t, left
    )
    ids = [c["id"] for c in shown]
    assert first[4] in ids, "a shown gap within the bonus keeps its place"
    assert first[0] not in ids
    t.finalise("r2")
    assert t.closed() == [], "a gap ranked out is still open, not closed"


def test_a_listed_gap_stays_while_its_region_keeps_half_the_minimum():
    from recon import gaps as g

    t = GapTracker()
    xyz = np.zeros((1, 3))
    full, half, less = np.zeros(40, int), np.zeros(20, int), np.zeros(19, int)
    t.begin("r1")
    first = g._candidates(xyz, [full], "far", t, 0.15)
    t.shown = {first[0]["id"]}
    t.begin("r1")
    kept = g._candidates(xyz, [], "far", t, 0.15, weak=[half])
    assert [c["id"] for c in kept] == [first[0]["id"]]
    t.shown = set()
    t.begin("r1")
    assert g._candidates(xyz, [], "far", t, 0.15, weak=[half]) == [], "a new gap needs the minimum"
    assert len(less) < g.KEEP_SHARE * g.REGION_MIN_SAMPLES


def test_a_drawn_component_is_judged_again_as_it_grows():
    from types import SimpleNamespace as Ns

    from recon.preview import session as s

    session = s.PreviewSession.__new__(s.PreviewSession)
    size = {"n": 5}
    session._comps = [Ns(num_reg_images=lambda: size["n"])]
    session._comp_aligned = [True]
    session._judged_at = {0: 5}
    judged = []
    session._align_component = lambda ci: judged.append(ci) or True
    size["n"] = 5 + s.REJUDGE_EVERY - 1
    assert session._rejudge() is False and judged == []
    size["n"] = 5 + s.REJUDGE_EVERY
    assert session._rejudge() is True and judged == [0]
