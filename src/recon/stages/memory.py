"""What a stage needs in memory: the server leases by it and sfm/colmap sizes itself to it.
GB are 10^9 bytes, sides are a photograph's long side in pixels."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

# sfm/colmap was OOM-killed twice on 2026-12-24 (3200 px, 16 threads, a 24 GB cap). Measured that
# day with pycolmap 4.2.1's SIFT at first_octave -1, 6 synthetic photographs, peak footprint for
# 1, 2 and 4 threads: 0.66, 1.24, 2.37 GB at 1600x1200 and 2.52, 4.81, 9.27 GB at 3200x2400. That
# is about 298 B per source pixel per extraction thread (321 at one thread, the rest included),
# under 0.25 GB besides, and under 0.1 GB for matching six.
#
# The `thorough` feature search (domain-size pooling) needs no more, so the same figure serves both.
# Measured 2026-12-25, 8 photographs of ETH3D kicker, 1, 2 and 4 threads, standard against
# thorough: 0.71, 1.27, 2.41 and 0.64, 1.15, 2.14 GB at 1600x1200; 2.46, 4.73, 9.24 and 2.20,
# 4.21, 8.21 GB at 3200x2400, so about 295 and 260 B per source pixel per thread.
#
# Unguided matching needs far less than extraction and does not grow with the pairs: 11,026
# exhaustive pairs of 149 photographs, with mapping after them, peaked at 0.8 GB on 8 threads; the
# retrieval path's vocabulary is under 0.1 MB a photograph.
#
# Guided matching is another matter: each thread holds a score for every keypoint of one photograph
# against every keypoint of the other. Measured 2026-12-24 on synthetic descriptors, 4,000 to 20,000
# keypoints, 1 to 8 threads: 16 to 17 bytes a score, so 1.1 GB a thread at 8,000 keypoints and 6.5
# GB at 20,000 (a richly textured photograph has 2.5 times `features`: one per orientation). The
# same kitchen's exhaustive run peaked at 13.3 GB on 8 threads. `guided_threads` sizes it.
#
# The solve's phases run one after another, so what a node needs is the largest of them and each
# takes its own threads, within 0.85 of what is allowed:
#
#   extraction        0.3 + threads * pixels * 320 / 1e9
#   guided matching   0.8 + the scores of the pairs on its threads
#   mapping           1.1 + 0.0075 * photographs
#
# 320 and 0.85 are the safety factor (1.26 over 298). The 0.3 is the "under 0.25 GB besides" above,
# scaled alike. The 0.8 is the largest peak measured of unguided matching with mapping after it,
# which holds what guided matching holds beside its scores.
#
# Mapping follows what the photographs share, about 1 kB an observation, which nobody knows before
# the matching: so the photographs, at the most any set asked for. Measured 2026-12-30 with 8,000
# features, placing alone from a finished database, peak GB: 38 photographs 0.40, 40 0.54, 100 0.59,
# 143 0.64, 200 1.08, 228 1.50, 400 2.00, 800 3.33, so 2.7 to 7.2 MB a photograph over 0.25 GB. In a
# whole solve it starts from what matching left: 0.86 for the 38, and 8.8 for 1,294 (6.6 MB each).
# The base is that 0.86's, and up to 0.4 GB of the rough surface's own process for a small set.
#
# Mapping does not grow with threads; undistortion does, by a few bitmaps each. Measured 2026-12-30,
# each alone on 31 photographs of ETH3D kicker at 3200x2133, 2 and 16 threads: 0.39 and 0.40 GB, and
# 0.42 and 0.98 GB, so 6 bytes a pixel a thread, whatever the allocator is told to keep.
# `undistort_threads` sizes it, with 8.
SIFT_BYTES_PER_PIXEL = 320
GUIDED_BYTES_PER_SCORE = 17
SIFT_MAX_SIDE = 3200  # larger photographs are reduced to this before extraction
SFM_EXTRACT_BASE_GB = 0.3
SFM_MATCH_BASE_GB = 0.8
SFM_MAP_BASE_GB = 1.1
MAP_FEATURES = 8000
SFM_MAP_PER_PHOTO_GB = 0.0075
UNDISTORT_BYTES_PER_PIXEL = 8
USABLE = 0.85
# The share mesh/openmvs fills on the one retry after a kill, on the same node (ADR-0020). A
# choice, not a measurement.
USABLE_TIGHT = 0.70
ASPECT = 0.75  # 4:3, the squarest the cameras here take

# A richly textured photograph has this many keypoints per feature asked for.
KEYPOINTS_PER_FEATURE = 2.5

# mesh/openmvs is four OpenMVS programs, each in a container of its own with its own need. The
# figures are from ONE SET, measured on 2026-12-28 (container cgroup memory.peak, 16 CPUs, a 22 GB
# limit): 226 photographs of 2421 x 1820. They are not known to hold for another.
#
# DensifyPointCloud, depth maps of 1200 x 902: 10.9 GB, 27 minutes, 20,217,631 dense points. That is
# 44.6 bytes a depth pixel with everything in it, and 0.083 points a depth pixel.
# Its lever: the depth maps' size (`--max-resolution`).
DENSIFY_BYTES_PER_DEPTH_PIXEL = 45
DENSE_POINTS_PER_DEPTH_PIXEL = 0.083
# ReconstructMesh. What it holds follows the distance it is given (`--min-point-distance`, in
# pixels, so it bounds the points it keeps by the depth maps' area), and the stage always passes
# one: OpenMVS's own is 1.5, in 2.4.0 and in Recce's image.
# Those points at 2.5 px: 8.43 GB (417 bytes a point, 34.5 a depth pixel), 7.8 million faces. At 4:
# 5.02 GB, 4.2 million. At 6: 4.03 GB, 2.3 million. 1.5 was not measured on this set.
# A second set, on 2026-12-30: 76 photographs of 3200 x 2133, depth maps 1600 x 1067, cgroup
# memory.peak, GB and million faces.
#                      points       1.5 px       2.5 px      4 px        6 px
#   Recce's image      14,417,826   8.93, 12.1   4.93, 6.6   3.29, 3.6   2.73, 1.9
#   OpenMVS 2.4.0      4,342,313    6.83, 5.0    4.99, 4.0   2.81, 2.2   1.66, 1.2
# At 2.5 px that is 38 bytes a depth pixel on both, and 342 and 1,150 a point: a cloud with little
# overlap is kept nearly whole. So the need is taken by the points and by the depth pixels,
# whichever is more. 1.5 px took 1.81 and 1.37 times what 2.5 did: the larger is used.
# Its lever: that distance, at those measured.
RECONSTRUCT_BYTES_PER_DENSE_POINT = 420
RECONSTRUCT_BYTES_PER_DEPTH_PIXEL = 39
# (px, share of the need at 2.5)
RECONSTRUCT_AT_DISTANCE = ((1.5, 1.8), (2.5, 1.0), (4.0, 0.60), (6.0, 0.48))
# TextureMesh, the step that outgrew the node, with full-size pictures: 21.77 GB on 7,768,394 faces
# and 12.97 GB on 2,261,659. So about 1,600 bytes a face, and 9.35 GB that does not depend on the
# faces: 9.4 bytes a picture pixel of all 226 (996 million). The pixel term comes from one picture
# size and was not separated from a base. Half-size pictures saved only 2.5 GB, so they are no
# lever; the faces are.
TEXTURE_BYTES_PER_PIXEL = 9.4
TEXTURE_BYTES_PER_FACE = 1600
TEXTURE_BASE_GB = 0.5  # chosen, not measured
# At 2.5 px on the first set. It is short at 1.5: the second set made 0.094 a depth pixel there with
# Recce's image and 0.038 with 2.4.0. It only says which node is preferred, as the stage counts the
# faces it gets and reduces them to what fits.
DENSE_FACES_PER_DEPTH_PIXEL = 0.032
# CutMesh, the crop (recon.stages.mesh_cut), which runs only where the workflow asks: measured on
# 2026-12-29 on meshes of 5.9, 8.8 and 14.2 million triangles (macOS, peak resident): 2.0, 3.0 and
# 4.7 GB, at most 342 bytes a triangle, in 2 to 6 s. It has no lever. TextureMesh needs more at
# every face count, so it never decides what a node must hold.
CUT_BYTES_PER_FACE = 350
CUT_BASE_GB = 0.2
# The fewest faces the stage reduces a mesh to.
TEXTURE_MIN_FACES = 1_000_000
# The least the stage is taken to need, whatever its steps say. Not measured.
DENSE_BASE_GB = 4.0
# The smallest depth long side the stage reduces to; OpenMVS's own `--min-resolution`.
DENSE_MIN_DEPTH_SIDE = 640
OPENMVS_MAX_RESOLUTION = 2560

SPLAT_RESOLUTION = 1920
SPLAT_STEPS = 15_000


class StageMemoryError(Exception):
    """A confirmed out-of-memory kill of a step, or a stage's own refusal to start one: a roomier
    node may finish it (ADR-0020). The fields go to the server with the failure."""

    def __init__(
        self,
        message: str,
        *,
        step: str | None = None,
        limit_bytes: float | None = None,
        oom_confirmed: bool = False,
        refused_before_start: bool = False,
        need_gb: float | None = None,
        peak_bytes: int = 0,
    ) -> None:
        super().__init__(message)
        self.step = step
        self.limit_bytes = int(limit_bytes) if limit_bytes else None
        self.oom_confirmed = oom_confirmed
        self.refused_before_start = refused_before_start
        self.need_gb = round(need_gb, 2) if need_gb else None
        self.peak_bytes = peak_bytes

    def facts(self) -> dict:
        names = ("step", "limit_bytes", "oom_confirmed", "refused_before_start", "need_gb")
        return {name: getattr(self, name) for name in names}


def _sfm_thread_gb(pixels: float) -> float:
    return pixels * SIFT_BYTES_PER_PIXEL / 1e9


def sfm_extract_gb(pixels: float, threads: int) -> float:
    return (SFM_EXTRACT_BASE_GB + threads * _sfm_thread_gb(pixels)) / USABLE


def sfm_mapping_gb(photos: int) -> float:
    return (SFM_MAP_BASE_GB + SFM_MAP_PER_PHOTO_GB * max(photos, 0)) / USABLE


def sfm_gb(photos: int, pixels: float, threads: int) -> float:
    """What the node must be allowed for extraction on this many threads, and for mapping."""
    return max(sfm_extract_gb(pixels, threads), sfm_mapping_gb(photos))


def sfm_threads(allowed_gb: float, photos: int, pixels: float, configured: int) -> int:
    """The extraction threads that fit, at most `configured`; 0 when not even one does, or
    mapping does not."""
    if sfm_mapping_gb(photos) > allowed_gb:
        return 0
    room = USABLE * allowed_gb - SFM_EXTRACT_BASE_GB
    return max(0, min(configured, math.floor(room / _sfm_thread_gb(pixels))))


def undistort_threads(allowed_gb: float, photos: int, pixels: float, configured: int) -> int:
    """The undistortion threads that fit beside the model, at most `configured`, at least one."""
    room = USABLE * (allowed_gb - sfm_mapping_gb(photos))
    fit = math.floor(room * 1e9 / (pixels * UNDISTORT_BYTES_PER_PIXEL))
    return max(1, min(configured, fit))


def sfm_side_that_fits(allowed_gb: float, photos: int, aspect: float = ASPECT) -> int:
    """The largest long side (to 100 px) the solve fits at; 0 when there is none."""
    if sfm_mapping_gb(photos) > allowed_gb:
        return 0
    room = max(0.0, USABLE * allowed_gb - SFM_EXTRACT_BASE_GB)
    return int(math.sqrt(room * 1e9 / SIFT_BYTES_PER_PIXEL / aspect) // 100 * 100)


def guided_threads(allowed_gb: float, keypoints: Sequence[int], configured: int) -> int:
    """The guided matching threads that fit, at most `configured`, even when each is on one of the
    largest pairs; 0 when not even one is. `keypoints` are the photographs' counts."""
    room = (USABLE * allowed_gb - SFM_MATCH_BASE_GB) * 1e9 / GUIDED_BYTES_PER_SCORE
    top = sorted(keypoints, reverse=True)[: configured + 1]
    largest = sorted((a * b for i, a in enumerate(top) for b in top[i + 1 :]), reverse=True)
    threads = 0
    for scores in largest[:configured]:
        room -= scores
        if room < 0:
            break
        threads += 1
    return threads


def sfm_guided_gb(features: int) -> float:
    """What a node must be allowed to match guided, on one thread, two richly textured
    photographs."""
    keypoints = KEYPOINTS_PER_FEATURE * features
    scores = keypoints * keypoints * GUIDED_BYTES_PER_SCORE / 1e9
    return (SFM_MATCH_BASE_GB + scores) / USABLE


def _area(side: float, measured_at: float) -> float:
    """How much more a per-photograph coefficient measured at `measured_at` px needs at `side`;
    never less than it was measured to."""
    return max(1.0, (side / measured_at) ** 2)


def sfm_colmap(photos: int, long_side: int, params: Mapping) -> float:
    """`params["image_pixels"]`: the pixels of the largest photograph at `long_side`; without it
    the photographs are taken to be 4:3. With `params["guided"]` "required" the node must hold
    guided matching too."""
    side = min(long_side or SIFT_MAX_SIDE, SIFT_MAX_SIDE)
    pixels = params.get("image_pixels")
    if pixels:
        pixels *= min(1.0, side / long_side) ** 2 if long_side else 1.0
    # Mapping holds what the features share, and was measured with 8,000 a photograph.
    features = int(params.get("features", MAP_FEATURES))
    as_measured = math.ceil(photos * max(1.0, features / MAP_FEATURES))
    need = sfm_gb(as_measured, pixels or ASPECT * side * side, 1)
    if params.get("guided") == "required":
        need = max(need, sfm_guided_gb(features))
    return need


def mesh_textured(photos: int, long_side: int, params: Mapping) -> float:
    # Every working photograph is held decoded. The coefficient is the living room's at 1600 px
    # (529 photographs); its growth with the area is not measured.
    return 1.0 + 0.01 * photos * _area(long_side, 1600)


def dense_sizes(has_depth: bool | None, long_side: int) -> dict:
    """What OpenMVS is given when the job says nothing. Without depth nothing is capped below the
    photographs it receives; it still densifies at half of it (level 1). With depth OpenMVS's own
    cap holds.

    The node makes the dense mesh with these, so an estimate of the asked size takes them too."""
    if has_depth is not False:
        return {"mesh_dense": {"resolution_level": 1}}
    return {"mesh_dense": {"resolution_level": 1, "max_resolution": long_side}}


def dense_side(long_side: int, params: Mapping) -> int:
    """The long side of the depth maps OpenMVS makes of photographs of `long_side` when nothing is
    reduced for memory."""
    halved = long_side >> int(params.get("resolution_level", 1))
    halved = max(halved, min(long_side, DENSE_MIN_DEPTH_SIDE))
    return min(halved, int(params.get("max_resolution") or OPENMVS_MAX_RESOLUTION))


def densify_gb(depth_pixels: float) -> float:
    """What DensifyPointCloud holds for this many depth pixels in all the photographs."""
    return depth_pixels * DENSIFY_BYTES_PER_DEPTH_PIXEL / 1e9


def reconstruct_gb(
    points: float, distance: float = RECONSTRUCT_AT_DISTANCE[0][0], depth_pixels: float = 0
) -> float:
    """What ReconstructMesh holds for this many dense points of depth maps of `depth_pixels` in all
    (0: not known), at a measured point distance."""
    share = dict(RECONSTRUCT_AT_DISTANCE)[distance]
    at = max(
        points * RECONSTRUCT_BYTES_PER_DENSE_POINT,
        depth_pixels * RECONSTRUCT_BYTES_PER_DEPTH_PIXEL,
    )
    return at * share / 1e9


def cut_gb(faces: float) -> float:
    """What CutMesh holds for a mesh of `faces`."""
    return CUT_BASE_GB + faces * CUT_BYTES_PER_FACE / 1e9


def texture_gb(photo_pixels: float, faces: float) -> float:
    """What TextureMesh holds for pictures of this many pixels in all and a mesh of `faces`."""
    held = photo_pixels * TEXTURE_BYTES_PER_PIXEL + faces * TEXTURE_BYTES_PER_FACE
    return TEXTURE_BASE_GB + held / 1e9


def faces_that_fit(allowed_gb: float, photo_pixels: float) -> int:
    """The most faces TextureMesh is expected to fit; 0 when the pictures alone do not."""
    room = USABLE * allowed_gb - texture_gb(photo_pixels, 0)
    return max(0, int(room * 1e9 / TEXTURE_BYTES_PER_FACE))


def openmvs_gb(
    depth_pixels: float,
    photo_pixels: float = 0,
    distance: float = RECONSTRUCT_AT_DISTANCE[0][0],
    faces: float | None = None,
) -> float:
    """What OpenMVS must be allowed: the largest of its steps' needs, as far as they are known
    before it starts. `faces` None: as many as the depth maps are expected to give."""
    points = depth_pixels * DENSE_POINTS_PER_DEPTH_PIXEL
    if faces is None:
        faces = depth_pixels * DENSE_FACES_PER_DEPTH_PIXEL
    mesh = reconstruct_gb(points, distance, depth_pixels)
    steps = [densify_gb(depth_pixels), mesh, cut_gb(faces)]
    if photo_pixels:
        steps.append(texture_gb(photo_pixels, faces))
    return max(DENSE_BASE_GB, *steps) / USABLE


def point_distance(allowed_gb: float, points: int, depth_pixels: float = 0) -> float | None:
    """The least measured `--min-point-distance` at which ReconstructMesh fits; None: none does."""
    for distance, _ in RECONSTRUCT_AT_DISTANCE:
        if reconstruct_gb(points, distance, depth_pixels) <= USABLE * allowed_gb:
            return distance
    return None


def dense_side_that_fits(
    allowed_gb: float, sizes: Sequence[tuple[int, int]], params: Mapping
) -> tuple[int, int]:
    """`(asked, fits)`: the depth long side asked for photographs of `sizes` and the largest one,
    no larger, that `allowed_gb` holds; `fits` 0 when not even the smallest does."""
    own = [(dense_side(max(w, h), params), min(w, h) / max(w, h)) for w, h in sizes]
    asked = max(side for side, _ in own)

    def need(cap: int) -> float:
        pixels = sum(min(side, cap) ** 2 * aspect for side, aspect in own)
        return openmvs_gb(pixels, distance=RECONSTRUCT_AT_DISTANCE[-1][0])

    low, high = min(asked, DENSE_MIN_DEPTH_SIDE), asked
    if need(high) <= allowed_gb:
        return asked, asked
    if need(low) > allowed_gb:
        return asked, 0
    while high - low > 1:  # the need grows with the side
        middle = (low + high) // 2
        low, high = (middle, high) if need(middle) <= allowed_gb else (low, middle)
    return asked, low


def dense_reduced(
    side: int | None,
    asked: int | None,
    fewer: bool,
    faces: tuple[int, int] | None = None,
    again: bool = False,
) -> str:
    """`faces`: the mesh's before and after it was reduced. `again`: made with the tighter plan
    after a kill."""
    made = [f"at a reduced size ({side:,} px in place of {asked:,})"] if side else []
    made += ["from fewer points"] if fewer else []
    said = [f"made {' and '.join(made)}"] if made else []
    if faces:
        said.append(f"reduced from {faces[0] / 1e6:.1f} to {faces[1] / 1e6:.1f} million triangles")
    after = ", after the first attempt ran out of memory" if again else ""
    if not said:
        return f"The dense mesh was made with a tighter memory plan{after}."
    return f"The dense mesh was {' and '.join(said)} to fit this node's memory{after}."


def mesh_openmvs(photos: int, long_side: int, params: Mapping) -> float:
    """At the asked size; `long_side` 0 is taken as SIFT_MAX_SIDE."""
    long_side = long_side or SIFT_MAX_SIDE
    side = dense_side(long_side, params)
    return openmvs_gb(photos * side * side * ASPECT, photos * long_side * long_side * ASPECT)


def mesh_openmvs_least(photos: int, long_side: int, params: Mapping) -> float:
    """At the smallest depth size the stage reduces to, the points as far apart as measured and
    the mesh at no more than its fewest faces. The pictures are textured at their own size."""
    long_side = long_side or SIFT_MAX_SIDE
    side = min(dense_side(long_side, params), DENSE_MIN_DEPTH_SIDE)
    pixels = photos * side * side * ASPECT
    return openmvs_gb(
        pixels,
        photos * long_side * long_side * ASPECT,
        RECONSTRUCT_AT_DISTANCE[-1][0],
        min(pixels * DENSE_FACES_PER_DEPTH_PIXEL, TEXTURE_MIN_FACES),
    )


def splat_brush(photos: int, long_side: int, params: Mapping) -> float:
    # The desk's coefficient at Brush's 1280 px, scaled by the trained area. Not measured at any
    # other size.
    side = params.get("splat_resolution", SPLAT_RESOLUTION)
    return 4.0 + 0.02 * photos * _area(min(side, long_side or side), 1280)
