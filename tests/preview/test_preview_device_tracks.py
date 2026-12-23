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
    assert not [e for e in events if e["type"] in {"points_reset"} or e.get("reset")]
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
