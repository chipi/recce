"""Points triangulated at the device's poses, and the per-photograph verdict on them (ADR-0002).

A photograph the device placed is registered in a `pycolmap.Reconstruction` at that pose, never
moved. COLMAP's incremental triangulator makes tracks from the matches between it and the earlier
photographs. The photograph is confirmed when enough of those tracks, seen at enough parallax,
land on its keypoints; a pose that is wrong shows as tracks that do not close.
"""

from dataclasses import dataclass

import numpy as np
import pycolmap

from recon.model import Pose

# COLMAP's own `abs_pose_min_num_inliers` (30): the count at which it trusts a pose it estimated.
CONFIRM_MIN_TRACKS = 30
# COLMAP's `filter_max_reproj_error` (4 px): a track observation farther than this is an outlier.
CONFIRM_MAX_REPROJ_PX = 4.0
# A track seen at under about 2 degrees fixes its depth only to about 1/20 of the range (a pixel in
# a 530 px focal length is 0.1 degree), which hides a pose off by 0.15 m at 3 m; wider ones do not.
CONFIRM_MIN_TRI_ANGLE_DEG = 2.0
# A track of two photographs is consistent with a pose moved along the baseline between them, so
# it cannot catch the error the device is likeliest to make while walking: only tracks of three or
# more photographs count (found on the synthetic corner: a 0.3 m shift along the arc passed).
CONFIRM_MIN_TRACK_VIEWS = 3

TOO_FEW_TRACKS = "too_few_tracks"
DISAGREES = "disagrees_with_device"


@dataclass(frozen=True)
class Verdict:
    """What the tracks say about one photograph's device pose.

    A track counts when it has `CONFIRM_MIN_TRACK_VIEWS` photographs and a triangulation angle of
    at least `CONFIRM_MIN_TRI_ANGLE_DEG`. `tracks` is how many of those reproject within
    `CONFIRM_MAX_REPROJ_PX`; `median_px` is the median error of all of them. A photograph needs
    `CONFIRM_MIN_TRACKS` of the first and a median under the limit, so a few tracks that land by
    chance among many that do not confirm nothing. `reason` is None when confirmed, else
    `TOO_FEW_TRACKS` or `DISAGREES`.
    """

    tracks: int
    observed: int
    median_px: float | None
    reason: str | None

    @property
    def confirmed(self) -> bool:
        return self.reason is None


def register(recon: pycolmap.Reconstruction, image_id: int, pose: Pose) -> None:
    """Give an image of `recon` the device's pose (`cam_from_world`)."""
    image = recon.image(image_id)
    cam_from_world = pycolmap.Rigid3d(
        pycolmap.Rotation3d(np.asarray(pose.rot, dtype=float)),
        np.asarray(pose.trans, dtype=float),
    )
    image.frame.set_cam_from_world(image.camera_id, cam_from_world)
    recon.register_frame(image.frame_id)


def judge(recon: pycolmap.Reconstruction, image_id: int) -> Verdict:
    """Confirm or flag one registered image by the tracks it is in."""
    image = recon.image(image_id)
    seen = image.get_observation_points2D()
    if len(seen) == 0:
        return Verdict(0, 0, None, TOO_FEW_TRACKS)
    xy = np.array([p.xy for p in seen])
    points = [recon.points3D[p.point3D_id] for p in seen]
    xyz = np.array([p.xyz for p in points])
    cam_from_world = image.cam_from_world().matrix()
    pixels = image.camera.img_from_cam(xyz @ cam_from_world[:, :3].T + cam_from_world[:, 3])
    error = np.linalg.norm(pixels - xy, axis=1)
    angle, views = _rays(recon, image_id, xyz, points)
    wide = (angle >= CONFIRM_MIN_TRI_ANGLE_DEG) & (views >= CONFIRM_MIN_TRACK_VIEWS)
    good = wide & (error <= CONFIRM_MAX_REPROJ_PX)
    median = float(np.median(error[wide])) if wide.any() else None
    if int(wide.sum()) < CONFIRM_MIN_TRACKS:
        reason = TOO_FEW_TRACKS
    elif int(good.sum()) < CONFIRM_MIN_TRACKS or median > CONFIRM_MAX_REPROJ_PX:
        reason = DISAGREES
    else:
        reason = None
    return Verdict(int(good.sum()), len(seen), median, reason)


def _rays(recon, image_id: int, xyz: np.ndarray, points: list) -> tuple:
    """Per point: the triangulation angle this image's track gives, and the track's photographs.

    The angle is the widest, over the other photographs in the track, of the angle at the point
    between this image's ray and theirs. It is not the track's widest pairwise angle: two other
    photographs far apart do not widen it, because only a ray against this image's own says how
    well this image's pose is pinned. A track with no other photograph has angle 0.
    """
    own, other = [], []
    for k, p in enumerate(points):
        for element in p.track.elements:
            j = int(element.image_id)
            if j != image_id:
                own.append(k)
                other.append(j)
    out = np.zeros(len(points))
    if not own:
        return out, np.ones(len(points), int)
    centres = {i: np.asarray(recon.image(i).projection_center()) for i in set(other)}
    centre = np.asarray(recon.image(image_id).projection_center())
    own_a = np.asarray(own)
    ray_own = centre - xyz[own_a]
    ray_other = np.array([centres[i] for i in other]) - xyz[own_a]
    cos = np.einsum("ij,ij->i", ray_own, ray_other) / (
        np.linalg.norm(ray_own, axis=1) * np.linalg.norm(ray_other, axis=1)
    )
    np.maximum.at(out, own_a, np.degrees(np.arccos(np.clip(cos, -1.0, 1.0))))
    return out, 1 + np.bincount(own_a, minlength=len(points))
