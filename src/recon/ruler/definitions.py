"""The method, figure by figure: the scorecard's `definitions` block, complete enough to document
the ruler from. The numbers come from the code's own constants."""

from __future__ import annotations

from recon.ruler import (
    agreement,
    between,
    blocks,
    compare,
    complete,
    control_points,
    panel,
    reference_surface,
    repeat,
    surface_views,
    topology,
    views,
    views_fixed,
)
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
    "up": "of the box that boundary lengths are measured against: datasheet.frame.up; +z where"
    " it states none",
    "view_up": "of the fixed views, which no figure is made from: datasheet.frame.up; where it"
    " states none, from the cameras so that they are above what they see. Nine in ten within"
    f" {views_fixed.ONE_WAY_DEG:g} degrees of the mean viewing direction: against that"
    " direction. Else camera centres in a plane: its normal, so that the cameras look down on"
    " the whole, or as they were held. Else the mean of the pictures' up. Else +z."
    " panel.up says which; panel.up_against_cameras is the angle from what the cameras tell."
    " azimuth_zero and box of the views follow this up.",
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
    "panel": "in the fixed views both faces of the mesh and all points are drawn, except where"
    " most cameras stand inside the box (a room): there, and in camera views, surfaces seen from"
    " behind are left out (up to 6 layers are passed through) and so are points facing away;"
    f" mesh sampled {panel.SUPERSAMPLE} x {panel.SUPERSAMPLE} and averaged; points drawn one"
    " pixel each, nearest on top. panel.png holds the"
    " main mesh and the points, panel_<mesh>.png each other mesh.",
    "hole": "painted magenta: no surface drawn, and the ray meets a fan spanning a boundary loop"
    " (from the mean of its edges' midpoints to each edge). In the fixed outside views only where"
    " the drawn model surrounds the area (its 4-connected region does not reach the picture's"
    " edge). In camera views and compared pairs, every such pixel. No figure is made from the"
    " colour; holes are counted as boundary loops (own coverage).",
}

_PLACEMENT = {
    "photographs_given": _f("photographs", "datasheet.registration.photos"),
    "photographs_placed": _f("photographs", "datasheet.registration.registered"),
    "share_placed": _f(
        "share",
        "datasheet.registration.share; where not stated, registered / photos (`field` says). Not"
        " measured where the cameras are the phone's poses: the pictures did not place them.",
    ),
    "posed_share": _f(
        "share",
        "at a phone's poses only: the measured (posed) cameras / datasheet.registration.photos",
    ),
    "confirmed_by_pictures": _f(
        "photographs",
        "at a phone's poses only: datasheet.registration.confirmed, else the number of the"
        " measured photographs a live preview beside the pass marks confirmed (its preview.json;"
        " a solve of its own); else not measured",
    ),
    "pieces": _f("pieces", "datasheet.registration.pieces"),
    "guarded": _f(
        "photographs", "datasheet.registration.guarded: taken out by the agreement check"
    ),
    "reprojection_px": _f(
        "px",
        "datasheet.sfm.reprojection_px, as the pass stated it: pixels of the picture size it"
        " solved at (`sfm.image_long_side`); not the model's accuracy",
    ),
    "sparse_points": _f("points", "datasheet.sfm.points"),
    "mean_track_length": _f("photographs per point", "datasheet.sfm.mean_track_length"),
    "sparse_points_per_photograph": _f("points", "not measured: no observations are kept"),
}

_GAUGES = {
    "scene_size": _f(
        "model units",
        "twice the median distance of the camera centres from their geometric median (Weiszfeld,"
        " 200 steps): a few misplaced cameras do not set it. Every share of the scene's size uses"
        " it; a pair of runs uses that of its run `a`.",
    ),
    "camera_extent_max": _f(
        "model units",
        "largest distance between two camera centres; for reference, no figure is a share of it",
    ),
    "working_distance": _f(
        "model units",
        "for each camera the median distance to the sparse points in front of it that project"
        " into its picture (which points it saw is not kept, and nothing is asked about what"
        " hides them), then the median over cameras",
    ),
}

_SURFACE = {
    "what": "the sparse points cameras.json keeps (every n-th of the model's points by id, at"
    " most 20,000, rounded to 5 decimals, in the frame of the dense products) against each mesh",
    "points": _f("points", "how many are kept"),
    "distance": _f(
        "share of scene_size, and of working_distance",
        "unsigned distance from each point to the nearest triangle (Open3D compute_distance):"
        " median and 90th percentile. It sees surface that is missing or displaced where there"
        " are points; added surface can only lower it.",
    ),
    "within_of_scene_size": _f(
        "share of points",
        "points no farther than "
        + ", ".join(f"{level:.1%}" for level in agreement.LEVELS)
        + " of scene_size: a description at three stated levels, no threshold",
    ),
    "hidden_at_standoff": "the same share at standoffs of 0.5%, 1% and 2% of scene_size; the"
    " summary takes 2%",
    "hidden": _f(
        "share of points",
        f"of the points in the pictures of {agreement.SEEN_BY} cameras or more, those that fewer"
        f" than {agreement.SEEN_BY} of these cameras see past the mesh: a camera sees past it"
        f" when its ray meets no triangle more than {agreement.HIDDEN_BY:.0%} of scene_size"
        " before the point. It sees surface where there is none. Which cameras saw a point is not"
        " kept, so all that have it in their picture are asked: a lower bound.",
    ),
    "limits": "Sparse points lie on texture, where a dense mesh is at its best: blank surfaces"
    " are not tested. The camera stage's own wrong points raise the upper percentiles and the"
    " hidden share. Not measured without sparse points (a phone-pose pass).",
}

_VIEWS = {
    "what": f"{surface_views.SAMPLES} points on each mesh, in proportion to triangle area"
    f" (seed {surface_views.SEED}), and the cameras that see each: the point projects inside the"
    f" picture, its triangle faces the camera within {surface_views.MAX_INCIDENCE_DEG:g} degrees"
    " of head on, and the ray from the camera meets no triangle more than"
    f" {surface_views.TOLERANCE:.1%} of scene_size before it",
    "median_views": _f("cameras", "median over the points"),
    "share_seen_by_fewer_than": _f(
        "share of surface",
        "points seen by fewer than " + ", ".join(map(str, surface_views.FEWER_THAN)) + " cameras",
    ),
    "largest_angle_deg": _f(
        "degrees",
        "for the points seen by two cameras or more, the largest angle between two of their"
        " viewing rays: median, and the share under "
        + " and ".join(f"{d:g}" for d in surface_views.ANGLES_UNDER_DEG)
        + " degrees. A surface seen only from nearly one direction has no depth.",
    ),
    "limits": "Only surface that exists is sampled: where the mesh has a hole nothing is counted,"
    " so it is read beside covered_share. A surface in the wrong place gets the views of where it"
    " is. 'Faces the camera' trusts the triangles' winding.",
}

_REPEAT = {
    "pairs": "every two of the runs, each pair by itself: `a` is the one with the lower"
    " reconstruction id, `b` is brought onto it by one alignment. A pair's figures are therefore"
    " the same in every scorecard it appears in.",
    "comparable": _f(
        "yes or no",
        "the two runs are known to have the same photographs (hashes), the same recorded stage"
        " versions (made_with.json) and the same set of stages that ran. It cannot see a change"
        " in a stage whose version is not recorded. A pair that is not comparable is no repeat;"
        " the summary notes it.",
    ),
    "same_stages_ran": "the datasheets' provenance.made_by.stages name the same set of stages;"
    " part of `comparable`. A change in a stage whose version is not recorded (the product"
    " records two stages' versions) cannot be seen.",
    "placed": _f(
        "photographs", "datasheet.registration.registered of each run: values, min, max, range"
    ),
    "camera_extent_max": _f("model units", "of each run, for reference"),
    "common": _f("cameras", "cameras both runs of a pair placed (listed under `cameras`)"),
    "fit": _f(
        "scale: ratio; inliers: cameras; rms: model units of `a`",
        "the pair's alignment: its scale, its inliers, the rms distance of the inliers (also as a"
        " share of scene_size)",
    ),
    "position": _f(
        "share of a's scene_size",
        "distance between the two centres of each common camera after the alignment, inliers or"
        " not: median, 95th percentile (linear interpolation), max",
    ),
    "position_of_working_distance": _f("share of a's working_distance", "the same differences"),
    "rotation_deg": _f(
        "degrees", "angle of the rotation between the two orientations; median, p95, max"
    ),
    "cameras_over": _f(
        "cameras",
        "absolute bands, comparable between sets: common cameras whose position differs by more"
        " than "
        + " and ".join(f"{v:.0%}" for v in repeat.POSITION_BANDS.values())
        + " of scene_size, and whose orientation differs by more than "
        + " and ".join(f"{v:g}" for v in repeat.ROTATION_BANDS.values())
        + " degrees: per pair, and pooled over the set as the distinct cameras over a band in at"
        " least one pair",
    ),
    "relative_over_10x_median": _f(
        "list",
        f"cameras above {repeat.OUTLIER_TIMES_MEDIAN} x the pair's median and above the noise"
        f" floor ({repeat.POSITION_FLOOR:g} of scene_size; {repeat.ROTATION_FLOOR_DEG:g} deg): a"
        " list, not a verdict",
    ),
    "cameras_across_runs": _f(
        "lists",
        "with three runs or more, for each camera on any over_10x_median list (position or"
        " rotation): unstable_in_every_run when listed in every pair that has it;"
        " placed_differently_in <run> when listed in exactly the pairs with that run, two or more;"
        " else no_pattern",
    ),
    "blocks": _f(
        "lines",
        "the listed cameras of one pattern that follow one another in capture order (the runs'"
        f" images.json; else by id), up to {blocks.MOST_GAP} unlisted photographs between two,"
        " never across runs: first and last photograph, count, median and max of the position"
        " differences (share of scene_size) and of the rotation differences over its cameras and"
        " the pairs that make the pattern",
    ),
    "not_measured_when": "a run of the pair has no cameras.json: at the phone's poses every run"
    " has the same cameras",
}

_SEEN = {
    "which": f"the cameras in order, every k-th, k = ceil(count / {views.MAX_VIEWS}) (`every_kth`)",
    "photographs": _PHOTOGRAPHS,
    "sampling": _SAMPLING,
    "compared_share": _f(
        "share", "compared pixels / all pixels of the view: not own coverage's covered_share"
    ),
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
    "area_share_in_large_pieces": _f(
        "share of area",
        f"area in pieces that each hold {topology.LARGE_PIECE:.0%} of the total area or more,"
        " over the total area",
    ),
    "pieces_for_90_percent_area": _f(
        "pieces", "the fewest pieces, largest first, that together hold 90% of the area"
    ),
    "area_share_in_largest_piece": _f("share of area", "of the piece with the most area"),
    "detached": _f(
        "share of area, and pieces",
        "pieces none of whose vertices is within"
        f" {topology.DETACHED_BEYOND:.0%} of scene_size of the surface of the largest piece (by"
        " area): their area over the whole, and their number. Not measured without cameras.",
    ),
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
    "mesh_seconds": _f(
        "s",
        "sum over the done rows of the stages whose name begins mesh/: those that make a mesh and"
        " its texture (not the camera stage, not the splat)",
    ),
    "failed_seconds": _f("s", "sum over the other rows"),
}

_NAMED = {
    "what": "--views PHOTO_ID or RUN_ID/PHOTO_ID: those cameras listed under seen_views.named, for"
    " looking at disputed cameras. Their figures are made as the sample's are and are NOT added"
    " to the sample, so that asking changes no other figure.",
    "file": f"the pair at long side {views.NAMED_LONG_SIDE} px",
    "covered_share": "as own coverage, for this camera",
    "sparse_points_in_picture": "the sparse points that project into this camera's picture"
    " (occlusion not asked): their number, median distance to the mesh as a share of scene_size,"
    " and share within 1%",
}

_SUMMARY = {
    "placed_share": "placement.share_placed",
    "posed_share": "placement.posed_share",
    "confirmed_by_pictures": "placement.confirmed_by_pictures",
    "repeat_cameras_": "repeat_cameras_over_1pct, _over_5pct, _over_2deg, _over_10deg: the pooled"
    " counts of repeatability.cameras_over, one figure of the set",
    "mesh_seconds": "cost.mesh_seconds",
    "reprojection_px": "placement.reprojection_px. Read it with sparse_points and"
    " mean_track_length: a stricter outlier filter lowers the error while losing points.",
    "sparse_points": "placement.sparse_points",
    "mean_track_length": "placement.mean_track_length",
    "repeat_position_median": "median over the compared pairs of their position medians, of"
    " scene_size; repeat_position_max: the largest pair maximum. A `note` names pairs that are"
    " not comparable. The _working ones are the same, of working_distance.",
    "surface_distance_p90": "surface_agreement of_scene_size p90, per mesh",
    "surface_points_within_1pct": "surface_agreement within 1% of scene_size, per mesh",
    "surface_points_within_2pct": "the same within 2%",
    "surface_hidden_points": "surface_agreement hidden share, per mesh",
    "views_per_surface_median": "views_per_surface median_views, per mesh",
    "surface_seen_by_under_2": "views_per_surface share seen by fewer than 2, per mesh",
    "surface_seen_by_under_3": "views_per_surface share seen by fewer than 3, per mesh",
    "surface_seen_by_under_5": "views_per_surface share seen by fewer than 5, per mesh",
    "view_angle_median": "views_per_surface largest_angle_deg median, per mesh",
    "surface_view_angle_under_10": "views_per_surface share of the surface seen twice or more"
    " whose largest angle is under 10 degrees, per mesh",
    "covered_median": "own coverage: covered median, per mesh",
    "covered_p10": "own coverage: covered p10, per mesh",
    "area_share_in_large_pieces": "per mesh",
    "area_share_in_largest_piece": "per mesh",
    "detached_area_share": "own coverage: detached area_share, per mesh",
    "triangles": "per mesh, after welding; noted where the meshes of one reconstruction differ:"
    " mesh/textured decimates to a fixed count, so they are not the same geometry",
    "boundary_length": "boundary_length_of_diagonal, per mesh",
    "seen_ssim_median": "seen views ssim_raw median, per mesh",
    "seen_ssim_p10": "seen views ssim_raw p10, per mesh",
    "total_seconds": "cost.total_seconds: a step's time depends on the node that ran it, so"
    " totals compare only between passes run on the same nodes",
    "stage_seconds": "seconds of the done rows of each stage, with the node",
    "peak_memory": "cost.peak_memory_gb",
}

_REFERENCE = {
    "what": "part 5 against a reference: cameras, a surface, check points; each alone. `kind` is"
    " the free text of --reference-kind, `files` the files' names.",
    "photograph_names": "a reference names photographs by file name: the run's images.json"
    " `source_name` (the name before the Studio renamed it), else the photograph's id; else the"
    " name without its ending; letters' case does not count. A name two photographs answer to is"
    " left out and listed.",
    "cameras": {
        "input": "a COLMAP text model's folder (images.txt: world-to-camera qw qx qy qz tx ty tz,"
        " OpenCV axes; centre = -R^T t) or a JSON list of {photo, position, rotation"
        " camera-to-world}",
        "scene_size": "twice the median distance of the reference's camera centres (all in the"
        " file) from their geometric median: the same for every run",
        "by_positions": "similarity, model to reference, on the common camera centres (see"
        " alignment.method)",
        "by_orientations": "the turn from the orientations alone: each camera's own"
        " R_reference R_model^T, the one with the least median angle to the others (500 tried,"
        " evenly), then the mean (SVD) of those within max(3 x that median, 1 degree); scale and"
        " shift on the centres with that turn, least squares on those within max(3 x median,"
        " 0.01 x spread). Steadier for rotations where the centres lie near a plane or a line.",
        "position": _f(
            "reference units, and share of the reference's scene size",
            "distance from each aligned camera centre to the reference's: median, p95, max",
        ),
        "rotation_deg": _f("degrees", "angle between aligned and reference orientation"),
        "cameras_over": _f(
            "cameras",
            "positions over 1% and 5% of the reference's scene size, orientations over 2 and 10"
            " degrees: the repeat part's bands, under each alignment",
        ),
        "not_placed": _f(
            "list", "photographs the pass was given, that the reference has and no camera has"
        ),
        "reference_units_per_model_unit": _f(
            "reference units per model unit", "the scale of the alignment on positions"
        ),
    },
    "surface": {
        "input": "PLY points or mesh, or a MeshLab .mlp listing them with their matrices; in its"
        " own units",
        "alignment": "--reference-transform (model to reference: {matrix 4x4} or {scale,"
        " rotation, translation}), else the fit of the reference cameras, else of the check"
        " points; `aligned_by` says which",
        "spacing": "points: the median distance to the nearest other point"
        f" ({reference_surface.SPACING_SAMPLES} asked, seed {reference_surface.SEED}); a mesh:"
        " the median edge length",
        "tolerances": "the spacing times " + ", ".join(map(str, reference_surface.TOLERANCES)),
        "convention": "distance-based precision, recall and F-score as in Tanks and Temples"
        " (Knapitsch et al. 2017); accuracy and completeness as multi-view stereo benchmarks"
        " state them (ETH3D, DTU). Not ETH3D's occlusion-aware tool: nothing is asked about what"
        " the scanner could not see.",
        "accuracy": _f(
            "reference units; shares",
            f"{reference_surface.MODEL_SAMPLES} points on the model's mesh by area, each's"
            " distance to the reference: median and p90, and the share within each tolerance."
            f" A point farther than {reference_surface.OUTSIDE} spacings from the reference is"
            " outside it (the reference does not cover that place): counted as outside_share and"
            " left out. A surface wrong by more than that is therefore not in accuracy; read"
            " outside_share with it.",
        ),
        "completeness": _f(
            "reference units; shares",
            "for the reference's points (a mesh is sampled by area; at most"
            f" {reference_surface.REFERENCE_SAMPLES}), the distance to the model's mesh: median,"
            " p90, share within each tolerance. Parts of the reference that no photograph shows"
            " count as missing.",
        ),
        "fscore": _f("share", "2 P R / (P + R) of the two shares at a tolerance"),
    },
    "control_points": {
        "input": "points `label,X,Y,Z` in survey units; observations `photo,label,x,y`. They are"
        " check points: the pass does not use them. Stored as `control_points`.",
        "pixels": "the photograph at its full size, upright, origin at the top left corner of the"
        " top left pixel (COLMAP's and Pix4D's convention; no half-pixel shift). They are scaled"
        " to the working size of the lens the pass solved, and undistorted with that lens.",
        "triangulation": "for each point seen in two or more placed photographs: the point"
        " nearest all rays, then least squares on the reprojection error in full-size pixels;"
        f" none where the rays are all within {control_points.LEAST_ANGLE_DEG:g} degree or the"
        " point falls behind a camera",
        "fit": "similarity from the triangulated points to the surveyed ones (alignment.method),"
        " about the surveyed points' mean; three usable points or not measured",
        "residual": _f(
            "survey units", "each usable point after the fit, inlier or not: rms, median, max"
        ),
        "surveyed_reprojection_px": _f(
            "full-size pixels",
            "each surveyed point moved into the model by the fit, projected into each placed"
            " photograph that observes it: distance to the observation",
        ),
        "leave_one_out": _f(
            "survey units",
            "least-squares fit without that one point, its error, for every point: the headline"
            " figure where no role is given, as `residual` is left over after a fit to the points"
            " it judges; four usable points or more",
        ),
        "placement": _f(
            "survey units",
            "with `--point-roles`: a least-squares similarity onto every usable control point,"
            " none dropped; `errors` at the check points, which it did not use, and `left_out`"
            f" at each control point from the others; a point more than {control_points.FAR_OUT:g}"
            " times its role's median is named in `far`, and one whose others lie nearly on a line"
            " in `unjudged`. With roles the fit of all points and its figures are left out",
        ),
        "to_mesh": _f(
            "survey units",
            "distance from each surveyed point, moved into the model, to each mesh",
        ),
    },
    "summary": "reference_camera_position_median and _max (reference units), _of_scene (share),"
    " reference_cameras_over_1pct and _5pct: from the alignment on positions."
    " reference_rotation_median: from the alignment on orientations. reference_surface_"
    "accuracy_median, _completeness_median and _fscore (at the middle tolerance), per mesh."
    " reference_control_loo_rms (each check point left out of the fit that judges it: the"
    " headline), _rms and _median (a surveyed point that is itself wrong sets the rms and not"
    " the median). Each carries a note of the reference; compare flags"
    " two groups measured against different ones.",
    "limits": "A reference has its own error and its own coverage: an in-air photogrammetric"
    " model or a publisher's mesh is a reference, not truth. An alignment fitted on the cameras"
    " being judged absorbs a common error of all of them (the whole model moved, turned or"
    " scaled). A surface aligned by the cameras carries the cameras' error.",
}

_LIMITS = [
    "Every figure is descriptive: no threshold and no verdict.",
    "Without a reference these figures show consistency, not truth: a model with few holes and"
    " wrong cameras can score best on own coverage and agreement.",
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
    "SSIM is kind to blur, most on flat surfaces: a render that has lost its detail still scores"
    " high (on three kicker photographs, a copy blurred by a Gaussian of 3 px at long side 480"
    " scored 0.69 to 0.82 against the sharp one).",
    "With several lenses, the one for a photograph is chosen by focal length alone: two cameras"
    " of one model with different distortion cannot be told apart until the datasheet names the"
    " lens of each photograph.",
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
    "gauges": _GAUGES,
    "surface_agreement": _SURFACE,
    "views_per_surface": _VIEWS,
    "repeatability": _REPEAT,
    "seen_views": _SEEN,
    "completeness": _COMPLETENESS,
    "scale": _SCALE,
    "cost": _COST,
    "named_views": _NAMED,
    "reference": _REFERENCE,
    "summary": _SUMMARY,
    "compare": {
        "figures": "every numeric summary figure, per mesh and per stage where it is so: min,"
        " median, max and n of each group; overlap of the two ranges; effect = the gap between"
        " them / the wider range. Repeat figures are one number of a set, made from its pairs:"
        " shown as such with the number of pairs, never as a range or with a verdict. A group"
        f" whose values are within {between.FLAT_WITHIN:.1%} of one another has no spread: it is"
        " compared as one sample, by the difference of the medians, absolute and relative, with"
        " no verdict. Scorecards of another ruler version are refused.",
        "rule": between.RULE,
        "no_spread": between.ONE_SAMPLE,
        "by_chance": "with about 30 rows at 10% each, an unchanged system shows about 3 rows apart"
        " by chance; each table says how many rows it held to the rule",
    },
    "known_limits": _LIMITS,
}
