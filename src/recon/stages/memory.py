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
# retrieval path's vocabulary is under 0.1 MB a photograph. Both are within the fixed part below.
#
# Guided matching is another matter: each thread holds a score for every keypoint of one photograph
# against every keypoint of the other. Measured 2026-12-24 on synthetic descriptors, 4,000 to 20,000
# keypoints, 1 to 8 threads: 16 to 17 bytes a score, so 1.1 GB a thread at 8,000 keypoints and 6.5
# GB at 20,000 (a richly textured photograph has 2.5 times `features`: one per orientation). The
# same kitchen's exhaustive run peaked at 13.3 GB on 8 threads. `guided_threads` sizes it.
#
#   GB = 1.4 + 0.01 * photographs + threads * pixels * 320 / 1e9, within 0.85 of what is allowed
#
# 320 and 0.85 are the safety factor (1.26 over 298). The 1.4 and 0.01 are for mapping, bundle
# adjustment and undistortion of a real set: not measured.
SIFT_BYTES_PER_PIXEL = 320
GUIDED_BYTES_PER_SCORE = 17
SIFT_MAX_SIDE = 3200  # larger photographs are reduced to this before extraction
SFM_BASE_GB = 1.4
SFM_PER_PHOTO_GB = 0.01
USABLE = 0.85
ASPECT = 0.75  # 4:3, the squarest the cameras here take

# A richly textured photograph has this many keypoints per feature asked for.
KEYPOINTS_PER_FEATURE = 2.5

SPLAT_RESOLUTION = 1920
SPLAT_STEPS = 15_000


class StageMemoryError(Exception):
    """The stage outgrew the memory it may use here: a roomier node may finish it."""


def _sfm_fixed_gb(photos: int) -> float:
    return SFM_BASE_GB + SFM_PER_PHOTO_GB * max(photos, 0)


def _sfm_thread_gb(pixels: float) -> float:
    return pixels * SIFT_BYTES_PER_PIXEL / 1e9


def sfm_gb(photos: int, pixels: float, threads: int) -> float:
    """What the node must be allowed for this many extraction threads."""
    return (_sfm_fixed_gb(photos) + threads * _sfm_thread_gb(pixels)) / USABLE


def sfm_threads(allowed_gb: float, photos: int, pixels: float, configured: int) -> int:
    """The threads that fit, at most `configured`; 0 when not even one does."""
    room = USABLE * allowed_gb - _sfm_fixed_gb(photos)
    return max(0, min(configured, math.floor(room / _sfm_thread_gb(pixels))))


def sfm_side_that_fits(allowed_gb: float, photos: int) -> int:
    """The largest long side (to 100 px) one thread fits at; 0 when there is none."""
    room = max(0.0, USABLE * allowed_gb - _sfm_fixed_gb(photos))
    return int(math.sqrt(room * 1e9 / SIFT_BYTES_PER_PIXEL / ASPECT) // 100 * 100)


def guided_threads(
    allowed_gb: float, photos: int, keypoints: Sequence[int], configured: int
) -> int:
    """The guided matching threads that fit, at most `configured`, even when each is on one of the
    largest pairs; 0 when not even one is. `keypoints` are the photographs' counts."""
    room = (USABLE * allowed_gb - _sfm_fixed_gb(photos)) * 1e9 / GUIDED_BYTES_PER_SCORE
    top = sorted(keypoints, reverse=True)[: configured + 1]
    largest = sorted((a * b for i, a in enumerate(top) for b in top[i + 1 :]), reverse=True)
    threads = 0
    for scores in largest[:configured]:
        room -= scores
        if room < 0:
            break
        threads += 1
    return threads


def sfm_guided_gb(photos: int, features: int) -> float:
    """What a node must be allowed to match guided, on one thread, two richly textured
    photographs."""
    keypoints = KEYPOINTS_PER_FEATURE * features
    return (_sfm_fixed_gb(photos) + keypoints * keypoints * GUIDED_BYTES_PER_SCORE / 1e9) / USABLE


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
    need = sfm_gb(photos, pixels or ASPECT * side * side, 1)
    if params.get("guided") == "required":
        need = max(need, sfm_guided_gb(photos, int(params.get("features", 8000))))
    return need


def mesh_textured(photos: int, long_side: int, params: Mapping) -> float:
    # Every working photograph is held decoded. The coefficient is the living room's at 1600 px
    # (529 photographs); its growth with the area is not measured.
    return 1.0 + 0.01 * photos * _area(long_side, 1600)


def mesh_openmvs(photos: int, long_side: int, params: Mapping) -> float:
    # The desk's coefficient (89 photographs, 1600 px, densified at level 1: 800 px), scaled by the
    # densified area. Not measured at any other size.
    side = long_side / 2 ** params.get("resolution_level", 1)
    side = min(side, params.get("max_resolution") or side)
    return 4.0 + 0.02 * photos * _area(side, 800)


def splat_brush(photos: int, long_side: int, params: Mapping) -> float:
    # The desk's coefficient at Brush's 1280 px, scaled by the trained area. Not measured at any
    # other size.
    side = params.get("splat_resolution", SPLAT_RESOLUTION)
    return 4.0 + 0.02 * photos * _area(min(side, long_side or side), 1280)
