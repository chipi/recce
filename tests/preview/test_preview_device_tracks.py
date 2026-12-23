"""Per-photograph confirmation from points triangulated at the device poses (ADR-0002)."""

import numpy as np
import pytest
import synthetic_scene as sc

from recon.model import Pose
from recon.preview import PhotoMeta, PreviewSession
from recon.preview.device_model import CONFIRM_MIN_TRACKS

AZ = [20, 26, 32, 38, 44, 50, 56, 62]
SHIFTED = (3, 5)
SHIFT_M = 0.3
UP = np.array([0.0, 0.0, 1.0])


def photo(i: int, centre: np.ndarray, shift: np.ndarray | None = None) -> PhotoMeta:
    """A photograph of the corner; `shift` moves its device pose, not the camera that took it."""
    rot, _ = sc.look_at(centre)
    stated = centre if shift is None else centre + shift
    pose = Pose(tuple(tuple(float(v) for v in row) for row in rot), tuple(-rot @ stated))
    return PhotoMeta(
        photo_id=f"{i:06d}.jpg",
        run_id="run-a",
        sha256=f"{i:064x}",
        width=sc.W,
        height=sc.H,
        fx=sc.FOCAL,
        fy=sc.FOCAL,
        cx=sc.CX,
        cy=sc.CY,
        pose=pose,
        pose_source="belief",
    )


def replay(tmp_path, shifted=()):
    session = PreviewSession(tmp_path / "work")
    session.start_run("run-a", {})
    events = []
    for i, az in enumerate(AZ):
        centre = sc.arc_centre(az)
        img = sc.write_jpeg(tmp_path / f"{i}.jpg", sc.render(centre))
        shift = None
        if i in shifted:
            # Up for the first, away from the corner for the next: not along the line of motion,
            # which near-collinear cameras leave weakly observable (ADR-0002, consequences).
            radial = centre - sc.TARGET
            radial = np.array([radial[0], radial[1], 0.0])
            shift = SHIFT_M * (UP if i == shifted[0] else radial / np.linalg.norm(radial))
        events += session.add_photo(img, photo(i, centre, shift))
    events += session.end_run("run-a")
    return session, events


@pytest.fixture(scope="module")
def correct(tmp_path_factory):
    return replay(tmp_path_factory.mktemp("correct"))


@pytest.fixture(scope="module")
def perturbed(tmp_path_factory):
    return replay(tmp_path_factory.mktemp("perturbed"), shifted=SHIFTED)


def confirmed_ids(session) -> set[int]:
    return {int(c["photo_id"][:6]) for c in session.snapshot()["cameras"] if c["confirmed"]}


def test_photographs_at_their_correct_poses_all_confirm(correct):
    session, events = correct
    assert confirmed_ids(session) == set(range(len(AZ)))
    announced = [e["camera"]["photo_id"] for e in events if e["type"] == "photo_confirmed"]
    assert sorted(announced) == sorted(set(announced)) and len(announced) == len(AZ)
    for cam in session.snapshot()["cameras"]:
        assert cam["placed_by"] == "device"
        assert cam["agreement_m"] is None
        assert cam["reprojection_px"] <= 2.0
    (agreement,) = session.quality()["registration"]["agreement_with_device"]
    assert agreement["flagged"] == 0 and agreement["agrees"] is True


def test_the_first_photograph_is_confirmed_by_the_tracks_the_next_ones_add(correct):
    _, events = correct
    order = [
        (e["type"], e.get("camera", {}).get("photo_id", e.get("photo_id")))
        for e in events
        if e["type"] in {"photo_held", "photo_confirmed"}
    ]
    assert ("photo_held", "000000.jpg") in order, "no earlier photograph to triangulate with"
    held, confirmed = ("photo_held", "000000.jpg"), ("photo_confirmed", "000000.jpg")
    assert order.index(held) < order.index(confirmed)


def test_poses_moved_by_0_3_m_are_flagged_and_only_those(perturbed):
    session, events = perturbed
    assert confirmed_ids(session) == set(range(len(AZ))) - set(SHIFTED)
    held = {e["photo_id"]: e["reason"] for e in events if e["type"] == "photo_held"}
    for i in SHIFTED:
        assert held[f"{i:06d}.jpg"] in {"too_few_tracks", "disagrees_with_device"}
    verdicts = {v["photo_id"]: v for v in session.quality()["images"]}
    for i in SHIFTED:
        assert verdicts[f"{i:06d}.jpg"]["verdict"] == "not_joined"
        assert verdicts[f"{i:06d}.jpg"]["reason"] in {"too_few_tracks", "disagrees_with_device"}
    (agreement,) = session.quality()["registration"]["agreement_with_device"]
    assert agreement["flagged"] == len(SHIFTED) and agreement["agrees"] is False


def test_a_flagged_photograph_stays_at_its_device_pose_and_nothing_is_withdrawn(perturbed):
    session, events = perturbed
    assert not [e for e in events if e.get("reset")]
    cams = {int(c["photo_id"][:6]): c for c in session.snapshot()["cameras"]}
    for i in SHIFTED:
        assert cams[i]["placed_by"] == "device" and cams[i]["position"] is not None
        assert not cams[i]["confirmed"]
    # A photograph announced as confirmed is never reported held afterwards.
    confirmed_at: dict[str, int] = {}
    for n, e in enumerate(events):
        if e["type"] == "photo_confirmed":
            confirmed_at[e["camera"]["photo_id"]] = n
    for n, e in enumerate(events):
        if e["type"] == "photo_held" and e["photo_id"] in confirmed_at:
            assert n < confirmed_at[e["photo_id"]]
    assert sum(1 for e in events if e["type"] == "photo_confirmed") == len(AZ) - len(SHIFTED)


def test_points_are_triangulated_at_the_device_poses_and_no_pose_moves(correct):
    session, events = correct
    assert sum(e["count"] for e in events if e["type"] == "points_added") > 0
    assert not [e for e in events if e["type"] == "photo_registered"]
    recon = session._comps[session._device_ci]
    assert recon.num_points3D() > CONFIRM_MIN_TRACKS
    for cam in session.snapshot()["cameras"]:
        i = int(cam["photo_id"][:6])
        img = recon.image(session._image_ids[f"run-a/{cam['photo_id']}"])
        assert np.allclose(img.projection_center(), sc.arc_centre(AZ[i]), atol=1e-6)


def test_a_session_with_no_device_poses_makes_no_device_model(tmp_path):
    session = PreviewSession(tmp_path / "work")
    session.start_run("run-a", {})
    for i, az in enumerate(AZ[:4]):
        centre = sc.arc_centre(az)
        img = sc.write_jpeg(tmp_path / f"{i}.jpg", sc.render(centre))
        meta = photo(i, centre)
        session.add_photo(img, PhotoMeta(**{**meta.__dict__, "pose": None}))
    assert session._device_ci is None
    assert session.quality()["registration"]["agreement_with_device"] == []
    assert session.snapshot()["scale_state"] == "arbitrary"


def test_flagged_photographs_raise_a_pose_disagreement_gap_with_the_judgement(perturbed):
    session, _ = perturbed
    contradicted = {
        uid.split("/")[1]: v
        for uid, v in session._verdicts.items()
        if v.reason == "disagrees_with_device"
    }
    assert contradicted, "the synthetic walk must contradict at least one moved pose"
    gaps = [g for g in session.gaps()["gaps"] if g["kind"] == "pose_disagreement"]
    assert gaps
    listed = {j["photo"]: j for g in gaps for j in g["evidence"]["judgements"]}
    assert set(listed) == set(contradicted)
    for photo, row in listed.items():
        assert row["reason"] == "disagrees_with_device"
        assert row["reprojection_px"] == pytest.approx(contradicted[photo].median_px, abs=0.01)
    for g in gaps:
        assert g["scope"] == "region" and g["evidence"]["limit_px"] == 4.0
        assert g["evidence"]["median_reprojection_px"] > 4.0


def test_a_clean_walk_raises_no_pose_disagreement_gap(correct):
    session, _ = correct
    assert not [g for g in session.gaps()["gaps"] if g["kind"] == "pose_disagreement"]


def test_quality_and_datasheet_count_confirmed_flagged_and_unjudgeable(perturbed):
    session, _ = perturbed
    reg = session.quality()["registration"]
    assert reg["placed_by_device"] == len(AZ)
    assert reg["confirmed"] == len(AZ) - len(SHIFTED)
    assert reg["flagged"] == len(SHIFTED) and reg["unjudgeable"] == 0
    assert reg["reprojection_px"]["median"] <= 4.0
    assert reg["reprojection_px"]["p95"] >= reg["reprojection_px"]["median"]
    sheet = session.datasheet()
    assert sheet["registration"]["flagged"] == len(SHIFTED)
    assert "residual_rms_m" not in sheet["frame"]["placement"]
    assert "px reprojection error" in sheet["scale"]["statement"]
    assert any("flagged" in line for line in sheet["limits"])
    assert "residual_rms_m" not in session.quality()["frame"]


def test_points_a_flagged_photograph_made_stay_out_of_the_picture(perturbed):
    session, events = perturbed
    flagged = {session._image_ids[u] for u, v in session._verdicts.items() if not v.confirmed}
    recon = session._comps[session._device_ci]
    touching = sum(
        sum(int(e.image_id) not in flagged for e in p.track.elements) < 2
        for p in recon.points3D.values()
    )
    assert touching > 0
    shown = session.snapshot()["points"]["count"]
    assert shown == recon.num_points3D() - touching
    # Nothing is shown and taken back, and what the events add is what the snapshot holds.
    assert not [e for e in events if e["type"] == "points_reset"]
    held = sum(e["count"] for e in events if e["type"] == "points_added")
    assert held == shown


def test_a_mixed_session_keeps_the_unposed_photographs_model_unaligned(tmp_path):
    session = PreviewSession(tmp_path / "work")
    session.start_run("run-a", {})
    for i, az in enumerate([20, 30, 40, 50]):
        centre = sc.arc_centre(az)
        img = sc.write_jpeg(tmp_path / f"posed{i}.jpg", sc.render(centre))
        session.add_photo(img, photo(i, centre))
    unposed = []
    for k, az in enumerate([20, 30, 40, 50]):
        centre = sc.arc_centre(az)
        img = sc.write_jpeg(tmp_path / f"free{k}.jpg", sc.render(centre, other=True))
        meta = photo(10 + k, centre)
        unposed.append(meta.photo_id)
        session.add_photo(img, PhotoMeta(**{**meta.__dict__, "pose": None}))
    session.end_run("run-a")
    snap = session.snapshot()
    cams = {c["photo_id"]: c for c in snap["cameras"]}
    assert snap["scale_state"] == "metric-from-priors"
    assert sum(c["confirmed"] for c in cams.values()) == 4
    for pid in unposed:
        assert not cams[pid]["confirmed"] and cams[pid]["position"] is None
    assert {u["reason"] for u in snap["unaligned"]} == {"component_not_aligned"}
    listed = [p["photo_id"] for u in snap["unaligned"] for p in u["photos"]]
    assert sorted(listed) == sorted(unposed)
    verdicts = {v["photo_id"]: v["reason"] for v in session.quality()["images"]}
    assert {verdicts[pid] for pid in unposed} == {"component_not_aligned"}
    assert session.quality()["registration"]["components"] == 1


# The loops the table and the gap clusters used before they were vectorised, kept as the reference
# their outputs are compared with.
def _reference_table(comps):
    xyz, n_obs, ang, err, imgs = [], [], [], [], []
    for recon in comps.values():
        if recon.num_points3D() == 0:
            continue
        centres = {
            int(i): np.asarray(recon.image(i).projection_center()) for i in recon.reg_image_ids()
        }
        for pid in sorted(recon.point3D_ids()):
            p = recon.points3D[pid]
            ids = [int(e.image_id) for e in p.track.elements][:12]
            ids = [i for i in ids if i in centres]
            if len(ids) < 2:
                continue
            rays = np.array([centres[i] - p.xyz for i in ids])
            rays /= np.linalg.norm(rays, axis=1, keepdims=True)
            cos = np.clip(rays @ rays.T, -1.0, 1.0).min()
            xyz.append(p.xyz)
            n_obs.append(p.track.length())
            ang.append(np.degrees(np.arccos(cos)))
            err.append(p.error)
            imgs.append(sorted(set(ids)))
    return np.array(xyz), np.array(n_obs), np.array(ang), np.array(err), imgs


def _reference_clusters(table, flag_of_cell):
    from scipy import ndimage

    from recon import gaps as g

    idx, _ = g._cells(table)
    shape = tuple(idx.max(axis=0) + 1)
    cell_points: dict[tuple, list[int]] = {}
    for i, c in enumerate(map(tuple, idx)):
        cell_points.setdefault(c, []).append(i)
    marked = np.zeros(shape, dtype=bool)
    for c, pts in cell_points.items():
        if len(pts) >= g.CELL_MIN_POINTS and flag_of_cell(np.array(pts)):
            marked[c] = True
    labels, _n = ndimage.label(marked, structure=np.ones((3, 3, 3)))
    groups: dict[int, list[int]] = {}
    for c, pts in cell_points.items():
        if labels[c]:
            groups.setdefault(int(labels[c]), []).extend(pts)
    return [np.array(v) for v in groups.values()]


@pytest.mark.parametrize("which", ["correct", "perturbed"])
def test_the_vectorised_point_table_and_gap_clusters_match_the_loops_they_replaced(which, request):
    from recon import gaps as g
    from recon import model as mv

    session, _ = request.getfixturevalue(which)
    comps = session._visible()
    table = mv.point_table(comps)
    xyz, n_obs, ang, err, imgs = _reference_table(comps)
    assert len(table.xyz) == len(xyz) > 500
    assert np.array_equal(table.xyz, xyz)
    assert np.array_equal(table.n_obs, n_obs)
    assert np.array_equal(table.error_px, err)
    assert np.allclose(table.angle_deg, ang, rtol=0, atol=1e-9)
    assert table.images == imgs
    # The session's incrementally kept table is the table built afresh.
    kept = session._inputs().table
    assert kept is not None
    for field in ("xyz", "n_obs", "angle_deg", "error_px", "image_matrix"):
        assert np.array_equal(getattr(kept, field), getattr(table, field)), field

    flags = [
        lambda pts: float(np.median(table.angle_deg[pts])) < g.THIN_ANGLE_DEG,
        lambda pts: float(np.median(table.n_obs[pts])) <= g.FEW_PHOTOS_MAX_OBS,
        lambda pts: len(pts) % 2 == 0,
        lambda pts: True,
    ]
    for flag in flags:
        new, old = g._clusters(table, flag), _reference_clusters(table, flag)
        assert len(new) == len(old)
        assert all(np.array_equal(a, b) for a, b in zip(new, old, strict=True))

    inp = session._inputs()
    by_image = {inp.image_ids[p.uid]: p for p in inp.photos if p.uid in inp.image_ids}
    for pts in [*g._clusters(table, flags[3]), np.arange(len(table.xyz))]:
        seen = {by_image[i] for q in pts for i in table.images[q] if i in by_image}
        assert g._photos_of(table, pts, inp) == {
            "photos": sorted(p.photo_id for p in seen),
            "runs": sorted({p.run_id for p in seen}),
        }
