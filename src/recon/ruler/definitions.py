"""The method, figure by figure: the scorecard's `definitions` block, complete enough to document
the ruler from. The numbers come from the code's own constants."""

from __future__ import annotations

from recon.ruler import compare, complete, panel, repeat, views, views_fixed
from recon.ruler.load import MESHES


def _f(unit: str, rule: str) -> dict:
    return {"unit": unit, "rule": rule}


_CAMERAS = {
    "model": "OpenCV camera axes (x right, y down, z forward), rotation camera-to-world,"
    " position the camera centre, pinhole fx fy cx cy with pixel centres at half pixels, world"
    " z-up. A GLB mesh is y-up and is turned z-up into that frame.",
    "source": "cameras.json where the reconstruction has one (the pass's own cameras). Else,"
    " only where datasheet.mesh.poses is 'prior', the posed photographs of the runs' images.json"
    " named in datasheet.inputs.photos (all posed ones where it names none): the phone's poses"
    " and intrinsics. Else there are no cameras, and the camera figures are not measured."
    " `cameras.source` says which.",
    "order": "cameras are ordered by (run_id, photo_id)",
}

_ALIGNMENT = {
    "method": "similarity (scale, rotation, shift) between the camera centres two sets share,"
    " by (run_id, photo_id): least squares (Umeyama) on every triple of them, or on 500 random"
    " triples (seed 0) where there are more than 500, leaving out triples on a line; the fit with"
    " the least median distance wins; inliers are within max(3 x that median, 0.01 x spread),"
    " spread the median distance of the target centres from their per-axis median; least squares"
    " again on the inliers. No fit with fewer than three inliers, or an rms above 0.2 x spread.",
    "code": "recon.service.pass_cameras.similarity",
}

_MAIN = "the first of " + ", ".join(name for name, _ in MESHES) + " that the products folder holds"

_SAMPLING = (
    f"the camera is scaled so that its long side is {views.LONG_SIDE} px; the mesh is ray cast"
    f" (Open3D RaycastingScene, CPU) through {views.SUPERSAMPLE} x {views.SUPERSAMPLE} samples per"
    " pixel and averaged by area; colour is the nearest texel of the mesh's texture, or its vertex"
    " colours interpolated. The photograph is sampled alike: reduced by area to about that detail,"
    " resampled bilinearly into the camera's pinhole, averaged by area. A pixel is compared only"
    " if every sample meets a surface facing the camera and lies inside the photograph."
)

_PHOTOGRAPHS = (
    "undistorted with the lens of datasheet.sfm.cameras (of several, the one whose undistorted"
    " focal lengths are within 0.5 percent of the camera's) and turned as the file's orientation"
    " asks; a phone's photograph stays as stored. Without a lens list, a phone's photograph is a"
    " pinhole with its own intrinsics. A developed or RAW photograph is the project's cached"
    " copy recce/renditions/<recipe>[-<long side>]/ under the recipe the datasheet names."
)

_FRAME = {
    "up": "datasheet.frame.up; +z where it states none",
    "azimuth_zero": "the main axis (first principal direction) of the camera centres on the"
    " ground plane, signed towards the side their spread is skewed to (sign of the sum of cubed"
    " projections; within 1e-6 of even, towards the first camera in order that is off centre)."
    f" Where the main axis is under {views_fixed.NO_MAIN_AXIS} times the one across it (a ring),"
    " from the mean camera centre towards the first camera's. Without cameras, a model axis.",
    "box": "of all the mesh's vertices, between the"
    f" {views_fixed.PERCENTILES[0]}th and {views_fixed.PERCENTILES[1]}th percentiles on each of"
    " the axes: azimuth zero, its quarter turn, up. Its diagonal is `diagonal`. Each mesh has its"
    " own box for its figures; the views take the main mesh's.",
    "fixed_views": f"from the box centre at half the diagonal / sin({views_fixed.FOV_Y_DEG / 2}"
    f" deg): at azimuth 0, 90, 180 and 270 degrees, {views_fixed.ELEVATION_DEG:g} degrees above"
    " the ground plane, and from straight above with azimuth zero at the picture's top. Focal"
    " length and principal point are then set so that the box's eight corners fill"
    f" {views_fixed.FILL:.0%} of a {views_fixed.CELL[0]} x {views_fixed.CELL[1]} picture.",
    "camera_views": "best covered: the camera with the largest covered_share on the main mesh."
    " typical: the camera whose covered_share is nearest the median over all cameras. Ties: the"
    " lower photo_id. Each is drawn from its own pose and intrinsics, turned in quarter turns so"
    " that up is up, with its photograph beside it.",
    "frame_of": "with --frame-of, up, azimuth zero, box, fixed views and camera views are taken"
    " from that reconstruction (its main mesh and cameras), and the view definitions are stated"
    " in its frame; the measured one is brought to it by the alignment above",
}

_PICTURES = {
    "panel": "surfaces seen from behind are left out (up to 6 layers are passed through);"
    f" mesh sampled {panel.SUPERSAMPLE} x {panel.SUPERSAMPLE} and averaged; points drawn one"
    " pixel each, nearest on top, those whose normal faces away left out. panel.png holds the"
    " main mesh and the points, panel_<mesh>.png each other mesh.",
    "hole": "painted magenta: no surface drawn, and the ray meets a fan spanning a boundary loop"
    " (from the mean of its edges' midpoints to each edge). In the fixed outside views only where"
    " the drawn model surrounds the area (its 4-connected region does not reach the picture's"
    " edge). In camera views and compared pairs, every such pixel. No figure is made from the"
    " colour; holes are counted as boundary loops (completeness).",
}

_PLACEMENT = {
    "photographs_given": _f("photographs", "datasheet.registration.photos"),
    "photographs_placed": _f("photographs", "datasheet.registration.registered"),
    "share_placed": _f(
        "share",
        "datasheet.registration.share; where not stated, registered / photos (`field` says)",
    ),
    "pieces": _f("pieces", "datasheet.registration.pieces"),
    "guarded": _f(
        "photographs", "datasheet.registration.guarded: taken out by the agreement check"
    ),
    "reprojection_px": _f("px", "datasheet.sfm.reprojection_px, as the pass stated it"),
    "sparse_points": _f("points", "datasheet.sfm.points"),
    "mean_track_length": _f("photographs per point", "datasheet.sfm.mean_track_length"),
    "sparse_points_per_photograph": _f("points", "not measured: no observations are kept"),
}

_REPEAT = {
    "placed": _f(
        "photographs", "datasheet.registration.registered of each run: values, min, max, range"
    ),
    "same_photographs": _f("yes or no", "the datasheets name the same photograph hashes"),
    "same_stage_versions": _f("yes or no", "the runs' made_with.json state the same versions"),
    "scene_size": _f(
        "model units",
        "largest distance between two camera centres of the measured reconstruction",
    ),
    "common": _f("cameras", "cameras both runs of a pair placed"),
    "fit_inliers": _f("cameras", "inliers of the pair's alignment"),
    "fit_scale": _f("ratio", "scale of the pair's alignment"),
    "position": _f(
        "share of scene_size",
        "every run is first aligned to the measured one, then each pair is aligned; distance"
        " between the two centres of each common camera (inliers or not) / scene_size; median,"
        " 95th percentile (linear interpolation), max",
    ),
    "rotation_deg": _f(
        "degrees", "angle of the rotation between the two orientations; median, p95, max"
    ),
    "over_10x_median": _f(
        "list",
        f"cameras above {repeat.OUTLIER_TIMES_MEDIAN} x the pair's median and above the noise"
        f" floor ({repeat.POSITION_FLOOR:g} of scene_size; {repeat.ROTATION_FLOOR_DEG:g} deg): a"
        " list, not a verdict",
    ),
    "not_measured_when": "a run has no cameras.json of its own: at the phone's poses every run"
    " has the same cameras",
}

_SEEN = {
    "which": f"the cameras in order, every k-th, k = ceil(count / {views.MAX_VIEWS}) (`every_kth`)",
    "photographs": _PHOTOGRAPHS,
    "sampling": _SAMPLING,
    "covered_share": _f("share", "compared pixels / all pixels of the view"),
    "psnr_raw_db": _f(
        "dB",
        "10 log10(255^2 / mean squared difference) over R, G, B of the compared pixels;"
        f" identical pictures count as {compare.PSNR_CAP_DB:g}; none under {compare.MIN_PIXELS}"
        " pixels",
    ),
    "ssim_raw": _f(
        "SSIM (-1 to 1)",
        f"Wang et al. 2004 on luminance 0.299 R + 0.587 G + 0.114 B; Gaussian window"
        f" {compare.SSIM_WINDOW} x {compare.SSIM_WINDOW}, sigma {compare.SSIM_SIGMA}, weighted"
        " means and variances; C1 = (0.01 x 255)^2, C2 = (0.03 x 255)^2; mean over the pixels"
        f" whose whole window is compared; none under {compare.MIN_PIXELS} such pixels",
    ),
    "gain": _f(
        "ratio per channel",
        "per view and channel, the least-squares fit photograph = gain x render + offset over the"
        " compared pixels (gain 1 where the render is flat); the render is then fitted, rounded"
        " and clipped to 0..255",
    ),
    "offset": _f("levels of 255 per channel", "as gain"),
    "psnr_fitted_db": _f("dB", "psnr_raw_db against the fitted render"),
    "ssim_fitted": _f(
        "SSIM (-1 to 1)",
        "ssim_raw against the fitted render; the fit minimises squared error, so it can lower SSIM",
    ),
    "median_and_p10": "over views: median, and 10th percentile (linear interpolation)",
}

_COMPLETENESS = {
    "covered_share": _f(
        "share of the picture's pixels",
        f"one ray per pixel at long side {complete.LONG_SIDE}, every camera; covered when the"
        " first surface the ray meets faces the camera by its triangle's winding. A hole that"
        " shows the back of a far surface is not covered. Sky and far background rightly miss.",
    ),
    "behind_share": _f("share of pixels", "first surface met from behind"),
    "median_p10_min": "over cameras; behind_median is the median behind_share",
    "welding": "vertices at exactly one place (32-bit) become one, across the texture pages;"
    " triangles with two corners at one place are dropped",
    "triangles": _f("triangles", "after welding"),
    "boundary_loops": _f(
        "loops",
        "a boundary edge belongs to exactly one triangle; a loop is a connected set of boundary"
        " edges (loops that touch count once)",
    ),
    "longest_loop_of_diagonal": _f("diagonals", "length of the loop's edges / diagonal"),
    "boundary_length_of_diagonal": _f("diagonals", "length of all boundary edges / diagonal"),
    "edges_of_more_than_two_triangles": _f("edges", "non-manifold edges"),
    "connected_components": _f("pieces", "triangles joined through shared vertices"),
    "largest_component_share": _f("share of triangles", "of the piece with the most"),
    "diagonal": _f("model units", "see frame.box; the mesh's own"),
}

_SCALE = {
    "datasheet_claims": _f("text", "datasheet.scale, as stated"),
    "model_length": _f("model units", "distance between the two points given (z-up frame)"),
    "ratio": _f("model units per metre", "model_length / stated metres"),
    "ratio_median": _f("model units per metre", "over the lengths"),
    "ratio_spread": _f("ratio", "min, max, and (max - min) / median; two or more lengths"),
}

_COST = {
    "rows": "the rows of --usage whose job_id is job-<hex> for datasheet.reconstruction"
    " rec-<hex> (--job-id overrides); outcome 'done' under stages, others under failed_attempts",
    "seconds": _f("s", "the row's wall_s"),
    "peak_memory_gb": _f(
        "GB (1e9 bytes)", "the row's peak_bytes; overall, the largest of the done rows"
    ),
    "attempts": _f("attempts", "the row's attempts"),
    "total_seconds": _f("s", "sum over the done rows"),
    "failed_seconds": _f("s", "sum over the other rows"),
}

_SUMMARY = {
    "placed_share": "placement.share_placed",
    "reprojection": "placement.reprojection_px",
    "repeat_position_median": "median over the compared pairs of their position medians",
    "repeat_position_max": "largest position max of the compared pairs",
    "covered_median": "completeness covered median, per mesh",
    "covered_p10": "completeness covered p10, per mesh",
    "largest_component_share": "per mesh",
    "boundary_length": "boundary_length_of_diagonal, per mesh",
    "seen_ssim_median": "seen views ssim_raw median, per mesh",
    "seen_ssim_p10": "seen views ssim_raw p10, per mesh",
    "total_seconds": "cost.total_seconds",
    "peak_memory": "cost.peak_memory_gb",
}

_LIMITS = [
    "Every figure is descriptive: no threshold and no verdict.",
    "Without a reference these figures show consistency, not truth; scale and accuracy need"
    " known lengths.",
    "Seen views are not held-out views: these photographs made the model.",
    "PSNR and SSIM count covered pixels only, so a mesh that covers less or only easy surfaces"
    " can score higher. They must not rank meshes; read them beside covered_share.",
    "At a phone's poses, an offset between render and photograph is camera error as much as"
    " model error; a dense mesh was then built at refined cameras that an older folder does not"
    " keep.",
    "A phone's set without cameras.json is measured from every posed photograph, those counted"
    " as not placed included.",
    "Runs made by different stage versions are not repeats of one another.",
    "With cameras round a ring the fixed views depend on which photograph is first; --frame-of"
    " takes them from one reconstruction.",
    "'Faces the camera' trusts the triangles' winding.",
    "A developed photograph is compared with the matching copy, not the look the texture may be"
    " made from.",
    "Picture figures are sensitive to exposure and to colour under water.",
]

DEFINITIONS = {
    "cameras": _CAMERAS,
    "main_mesh": _MAIN,
    "meshes": dict(MESHES),
    "alignment": _ALIGNMENT,
    "frame": _FRAME,
    "pictures": _PICTURES,
    "placement": _PLACEMENT,
    "repeatability": _REPEAT,
    "seen_views": _SEEN,
    "completeness": _COMPLETENESS,
    "scale": _SCALE,
    "cost": _COST,
    "summary": _SUMMARY,
    "known_limits": _LIMITS,
}
