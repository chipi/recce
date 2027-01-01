"""A last adjustment of a solved model with control points held softly (RFC-0029, design A).

python run_on_model.py MODEL_DIR POINTS_CSV MARKS_CSV LABEL [LABEL ...]

POINTS_CSV is `label,x,y,z` (metres), MARKS_CSV is `label,photograph,x,y` (pixels of the model's
photographs), the LABELs are the control points; every other marked point is a check point.

The model is the distorted one (`sparse/0`): marks are pixels of the photographs, not of the
undistorted copies. Where the model names the photographs otherwise than the marks do, `--names`
is a CSV `name in the model,name in the marks`. Errors are printed in millimetres.
"""

import argparse
import copy
import csv
import math
from pathlib import Path

import numpy as np
import pycolmap
from scipy.optimize import least_squares

# Keep the adjustment when leaving one control point out gives at most this share of the error the
# similarity fit gives. No share decides well; this one refuses only what the test calls worse
# (README, "Keep or not").
KEEP_RATIO = 1.0
# A control point is named wrong when the adjusted control points sit further from the survey than
# SUSPECT_CHI times the stated sigma, and leaving it out alone brings that under SUSPECT_DROP of it.
SUSPECT_CHI = 1.0
SUSPECT_DROP = 0.65
LEAST_CONTROL = 3
LEAST_ANGLE_DEG = 1.0
LENSES = ("held", "refit", "upgrade")


def seen_by(rec, marks):
    """The marks on placed photographs, as (image id, pixel)."""
    return [(i, np.asarray(xy, float)) for i, xy in marks if rec.image(i).has_pose]


def triangulate(rec, marks):
    """The point the marks' rays meet at, refined by reprojection; None where they cannot fix it."""
    views = []
    for image_id, xy in seen_by(rec, marks):
        image = rec.image(image_id)
        camera = rec.cameras[image.camera_id]
        ray = camera.cam_from_img(xy)
        if ray is None:
            continue
        pose = image.cam_from_world()
        turn, shift = pose.rotation.matrix(), np.array(pose.translation)
        ray = np.append(ray, 1.0)
        views.append((camera, turn, shift, xy, turn.T @ (ray / np.linalg.norm(ray))))
    if len(views) < 2:
        return None
    rays = np.array([v[4] for v in views])
    if np.degrees(np.arccos(np.clip((rays @ rays.T).min(), -1, 1))) < LEAST_ANGLE_DEG:
        return None
    normal, target = np.zeros((3, 3)), np.zeros(3)
    for _, turn, shift, _, ray in views:
        across = np.eye(3) - np.outer(ray, ray)
        normal += across
        target += across @ (-turn.T @ shift)
    start = np.linalg.solve(normal, target)

    def left(point):
        out = []
        for camera, turn, shift, xy, _ in views:
            at = camera.img_from_cam(turn @ point + shift)
            out.extend(np.full(2, 1e4) if at is None else at - xy)
        return np.array(out)

    return least_squares(left, start, x_scale="jac").x


def umeyama(source, target):
    a, b = source - source.mean(0), target - target.mean(0)
    u, d, vt = np.linalg.svd(b.T @ a / len(a))
    sign = np.diag([1.0, 1.0, np.linalg.det(u @ vt)])
    turn = u @ sign @ vt
    scale = np.trace(np.diag(d) @ sign) / (a**2).sum() * len(a)
    return scale, turn, target.mean(0) - scale * turn @ source.mean(0)


def place(rec, surveyed, marks, control):
    """A copy of `rec` moved by the similarity that puts its control points on the survey, or None
    where fewer than three control points can be triangulated or they lie on a line."""
    found = {label: triangulate(rec, marks[label]) for label in control}
    used = [label for label in control if found[label] is not None]
    if len(used) < LEAST_CONTROL:
        return None, used
    target = np.array([surveyed[label] for label in used])
    spread = np.linalg.svd(target - target.mean(0), compute_uv=False)
    if spread[1] < 0.02 * spread[0]:
        return None, used
    scale, turn, shift = umeyama(np.array([found[label] for label in used]), target)
    moved = copy.deepcopy(rec)
    moved.transform(pycolmap.Sim3d(scale, pycolmap.Rotation3d(turn), shift))
    return moved, used


def residual_sigma(rec):
    """The standard deviation per axis of an image residual, from the points' mean errors."""
    rec.update_point_3d_errors()
    errors = np.array([p.error for p in rec.points3D.values() if p.has_error()])
    return float(max(np.median(errors) / 1.2, 0.1)) if len(errors) else 1.0


def _as_opencv(rec):
    for camera in rec.cameras.values():
        if camera.model.name == "SIMPLE_RADIAL":
            focal, cx, cy, k1 = camera.params
            camera.model = pycolmap.CameraModelId.OPENCV
            camera.params = [focal, focal, cx, cy, k1, 0.0, 0.0, 0.0]


def _hold_softly(rec, point_id_marks, target, sigma, pixel_sigma, distance):
    """Three cameras that cannot move, along the three axes, each seeing `target` at its middle.

    A move d of the point across such a camera's axis is f*d/distance pixels. One image residual
    weighs as 1/pixel_sigma, and each axis is seen by two of the three, so that
    f = distance * pixel_sigma / (sqrt(2) * sigma) weighs the survey as 1/sigma on every axis.
    """
    focal = distance * pixel_sigma / (math.sqrt(2.0) * sigma)
    held_cameras, held_frames, elements = [], [], []
    for axis in range(3):
        next_camera = max(max(rec.cameras), max(rec.rigs)) + 1
        next_image = max(max(rec.images), max(rec.frames)) + 1
        camera = pycolmap.Camera.create_from_model_name(
            next_camera, "SIMPLE_PINHOLE", focal, 20000, 20000
        )
        rec.add_camera_with_trivial_rig(camera)
        z = np.eye(3)[axis]
        x = np.eye(3)[(axis + 1) % 3]
        turn = np.vstack([x, np.cross(z, x), z])
        pose = pycolmap.Rigid3d(pycolmap.Rotation3d(turn), -turn @ (target - distance * z))
        image = pycolmap.Image(
            name=f"__held_{next_image}",
            camera_id=next_camera,
            image_id=next_image,
            keypoints=np.array([[10000.0, 10000.0]]),
        )
        rec.add_image_with_trivial_frame(image, pose)
        held_cameras.append(next_camera)
        held_frames.append(rec.image(next_image).frame_id)
        elements.append(pycolmap.TrackElement(next_image, 0))
    for image_id, xy in point_id_marks:
        image = rec.image(image_id)
        image.points2D.append(pycolmap.Point2D(xy))
        elements.append(pycolmap.TrackElement(image_id, len(image.points2D) - 1))
    return held_cameras, held_frames, elements


def adjust(
    placed,
    surveyed,
    marks,
    control,
    sigma,
    lens="upgrade",
    pixel_sigma=None,
    loss="trivial",
    threads=4,
):
    """A copy of `placed` adjusted with the `control` points held softly at their surveyed places.
    Returns it and where the control points ended. `sigma` is metres, one figure or by label."""
    rec = copy.deepcopy(placed)
    if lens == "upgrade":
        _as_opencv(rec)
    pixel_sigma = pixel_sigma or residual_sigma(rec)
    real_cameras, real_images = list(rec.cameras), list(rec.reg_image_ids())
    centres = np.array([rec.image(i).projection_center() for i in real_images])
    cameras, frames, ids = [], [], {}
    for label in control:
        target = np.asarray(surveyed[label], float)
        own = sigma[label] if isinstance(sigma, dict) else sigma
        distance = max(float(np.median(np.linalg.norm(centres - target, axis=1))), 100 * own)
        seen = seen_by(rec, marks[label])
        held_cameras, held_frames, elements = _hold_softly(
            rec, seen, target, own, pixel_sigma, distance
        )
        cameras += held_cameras
        frames += held_frames
        start = triangulate(placed, marks[label])
        ids[label] = rec.add_point3D(
            target if start is None else start,
            pycolmap.Track(elements=elements),
            np.zeros(3, np.uint8),
        )
    options = pycolmap.BundleAdjustmentOptions()
    options.refine_focal_length = lens != "held"
    options.refine_extra_params = lens != "held"
    options.refine_principal_point = False
    options.print_summary = False
    options.ceres.loss_function_type = getattr(pycolmap.LossFunctionType, loss.upper())
    options.ceres.max_num_images_direct_sparse_cpu_solver = 5000
    solver = options.ceres.solver_options
    solver.num_threads = threads
    solver.max_num_iterations = 100
    solver.gradient_tolerance = 1e-6
    config = pycolmap.BundleAdjustmentConfig()
    for image_id in rec.reg_image_ids():
        config.add_image(image_id)
    for camera_id in cameras:
        config.set_constant_cam_intrinsics(camera_id)
    for frame_id in frames:
        config.set_constant_rig_from_world_pose(frame_id)
    if lens == "held":
        for camera_id in real_cameras:
            config.set_constant_cam_intrinsics(camera_id)
    pycolmap.create_default_ceres_bundle_adjuster(options, config, rec).solve()
    return rec, {label: np.array(rec.points3D[i].xyz) for label, i in ids.items()}


def errors_at(rec, surveyed, marks, labels):
    """The distance in metres of each label's triangulation from the survey, None where unseen."""
    out = {}
    for label in labels:
        found = triangulate(rec, marks[label])
        out[label] = None if found is None else float(np.linalg.norm(found - surveyed[label]))
    return out


def chi(surveyed, ended, sigma):
    """The rms, per axis and in sigmas, of where the adjusted control points ended."""
    parts = [
        (ended[label] - surveyed[label]) / (sigma[label] if isinstance(sigma, dict) else sigma)
        for label in ended
    ]
    return float(np.sqrt(np.mean(np.square(parts))))


def study(rec, surveyed, marks, control, sigma, **how):
    """Everything the keep rule and the wrong-point rule read, from control points and photographs
    alone: the adjustment with all of them, and with each left out in turn."""
    placed, used = place(rec, surveyed, marks, control)
    if placed is None:
        return None
    adjusted, ended = adjust(placed, surveyed, marks, used, sigma, **how)
    fitted = {label: triangulate(placed, marks[label]) for label in used}
    out = {
        "placed": placed,
        "adjusted": adjusted,
        "used": used,
        "chi": chi(surveyed, ended, sigma),
        "chi_before": chi(surveyed, fitted, sigma),
        "left_before": {},
        "left_after": {},
        "chi_without": {},
    }
    if len(used) <= LEAST_CONTROL:
        return out
    for label in used:
        rest = [other for other in used if other != label]
        fit, rest = place(rec, surveyed, marks, rest)
        if fit is None:
            continue
        before = errors_at(fit, surveyed, marks, [label])[label]
        again, ends = adjust(fit, surveyed, marks, rest, sigma, **how)
        after = errors_at(again, surveyed, marks, [label])[label]
        if before is None or after is None:
            continue
        out["left_before"][label] = before
        out["left_after"][label] = after
        out["chi_without"][label] = chi(surveyed, ends, sigma)
    return out


def rms(values):
    return float(np.sqrt(np.mean(np.square(list(values))))) if values else float("nan")


def keeps(found, ratio=KEEP_RATIO):
    """Whether to keep the adjusted model; no with too few control points to leave one out."""
    if not found["left_after"]:
        return False
    return rms(found["left_after"].values()) <= ratio * rms(found["left_before"].values())


def wrong_point(found, suspect=SUSPECT_CHI, drop=SUSPECT_DROP):
    """The control point to name as wrong, or None. Needs five, so that four still judge."""
    without = found["chi_without"]
    if len(without) < 5 or found["chi"] <= suspect:
        return None
    label = min(without, key=without.get)
    return label if without[label] < drop * found["chi"] else None


def judged(rec, surveyed, marks, control, sigma, **how):
    """The whole rule: name and drop at most one wrong control point, adjust, decide."""
    found = study(rec, surveyed, marks, control, sigma, **how)
    if found is None:
        return None
    named = wrong_point(found)
    if named is not None:
        found = study(rec, surveyed, marks, [c for c in control if c != named], sigma, **how)
    found["named"] = named
    found["kept"] = keeps(found)
    return found


# reading


def read_points(path):
    with open(path, newline="", encoding="utf-8-sig") as file:
        rows = [row for row in csv.reader(file) if row]
    out = {}
    for row in rows:
        try:
            out[row[0].strip()] = np.array([float(v) for v in row[1:4]])
        except ValueError:
            if out:
                raise
    return out


def read_marks(path, rec, marks_width, names_path=None):
    called = {}
    if names_path:
        with open(names_path, newline="", encoding="utf-8-sig") as file:
            called = {row[0].strip(): row[1].strip() for row in csv.reader(file) if row}
    by_name = {}
    for image_id, image in rec.images.items():
        own = called.get(image.name, image.name)
        for name in {own, Path(own).name, Path(own).stem}:
            by_name.setdefault(name, set()).add(image_id)
    out, unknown = {}, set()
    with open(path, newline="", encoding="utf-8-sig") as file:
        for row in csv.reader(file):
            if not row:
                continue
            label, name = row[0].strip(), row[1].strip()
            try:
                xy = np.array([float(row[2]), float(row[3])])
            except ValueError:
                continue
            ids = by_name.get(name) or by_name.get(Path(name).stem)
            if not ids or len(ids) != 1:
                unknown.add(name)
                continue
            image_id = next(iter(ids))
            if marks_width:
                xy = xy * rec.cameras[rec.images[image_id].camera_id].width / marks_width
            out.setdefault(label, []).append((image_id, xy))
    if unknown:
        print(f"marks on {len(unknown)} names that name no one photograph, left out")
    return out


def sampled(rec, most):
    """`rec` with about `most` tie points, each photograph keeping its share."""
    if not most or len(rec.points3D) <= most:
        return rec
    ids = np.array(sorted(rec.points3D))
    drop = np.random.default_rng(0).choice(ids, len(ids) - most, replace=False)
    out = copy.deepcopy(rec)
    for point_id in drop:
        out.delete_point3D(int(point_id))
    return out


# reporting


def line(name, errors):
    values = [v for v in errors.values() if v is not None]
    if not values:
        return f"{name:>8}: no point can be judged"
    return (
        f"{name:>8}: median {1000 * np.median(values):8.1f}  rms {1000 * rms(values):8.1f}"
        f"  largest {1000 * max(values):8.1f} mm  ({len(values)} points)"
    )


def split(rec, surveyed, marks, control, check, sigma, how):
    found = judged(rec, surveyed, marks, control, sigma, **how)
    if found is None:
        print("too few control points seen to place the model")
        return None
    before = errors_at(found["placed"], surveyed, marks, check)
    after = errors_at(found["adjusted"], surveyed, marks, check)
    print(line("before", before))
    print(line("after", after))
    left = ""
    if found["left_after"]:
        left = (
            f"; control left out: {1000 * rms(found['left_before'].values()):.1f} before,"
            f" {1000 * rms(found['left_after'].values()):.1f} mm after"
        )
    named = f"; named wrong and set aside: {found['named']}" if found["named"] else ""
    print(f"    rule: {'keep' if found['kept'] else 'do not keep'}{left}{named}")
    return before, after


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("model", type=Path)
    parser.add_argument("points", type=Path)
    parser.add_argument("marks", type=Path)
    parser.add_argument("control", nargs="+")
    parser.add_argument("--sigma", type=float, default=0.01, help="survey accuracy, metres")
    parser.add_argument("--lens", choices=LENSES, default="upgrade")
    parser.add_argument("--pixel-sigma", type=float, help="image residual, px; measured if unset")
    parser.add_argument("--marks-width", type=float, help="width the marks' pixels are of")
    parser.add_argument("--names", type=Path, help="CSV: name in the model, name in the marks")
    parser.add_argument("--max-points", type=int, default=0, help="tie points sampled; 0: all")
    parser.add_argument("--halves", type=int, default=5, help="random halves as control")
    parser.add_argument("--no-leave-one-out", action="store_true")
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()

    rec = sampled(pycolmap.Reconstruction(str(args.model)), args.max_points)
    surveyed = read_points(args.points)
    marks = read_marks(args.marks, rec, args.marks_width, args.names)
    if all(c.model.name in ("PINHOLE", "SIMPLE_PINHOLE") for c in rec.cameras.values()):
        print("every camera is a pinhole: an undistorted model takes no marks from the photographs")
    usable = [p for p in surveyed if p in marks and triangulate(rec, marks[p]) is not None]
    missing = [c for c in args.control if c not in usable]
    if missing:
        parser.error(f"control points not seen in two photographs: {', '.join(missing)}")
    # Map coordinates are large: everything is worked about the middle of the survey.
    origin = np.mean([surveyed[p] for p in usable], axis=0)
    surveyed = {p: surveyed[p] - origin for p in usable}
    how = {
        "lens": args.lens,
        "pixel_sigma": args.pixel_sigma or residual_sigma(rec),
        "threads": args.threads,
    }
    print(
        f"{rec.num_reg_images()} photographs, {len(rec.points3D)} points, {len(usable)} surveyed"
        f" points usable; lens {args.lens}, sigma {args.sigma} m, image {how['pixel_sigma']:.2f} px"
    )
    check = [p for p in usable if p not in args.control]
    print(f"\ncontrol as given ({len(args.control)}), check ({len(check)})")
    split(rec, surveyed, marks, args.control, check, args.sigma, how)

    if not args.no_leave_one_out and len(usable) > LEAST_CONTROL:
        print("\nleave one out: all the others control, each judged alone")
        before, after = {}, {}
        for label in usable:
            rest = [p for p in usable if p != label]
            placed, rest = place(rec, surveyed, marks, rest)
            if placed is None:
                continue
            adjusted, _ = adjust(placed, surveyed, marks, rest, args.sigma, **how)
            before |= errors_at(placed, surveyed, marks, [label])
            after |= errors_at(adjusted, surveyed, marks, [label])
            print(f"    {label}: {1000 * before[label]:.1f} -> {1000 * after[label]:.1f} mm")
        print(line("before", before))
        print(line("after", after))

    half = max(LEAST_CONTROL, len(usable) // 2)
    if args.halves and len(usable) > half:
        draw = np.random.default_rng(0)
        for number in range(args.halves):
            control = [str(p) for p in draw.choice(usable, half, replace=False)]
            print(f"\nrandom half {number + 1}: control {' '.join(control)}")
            rest = [p for p in usable if p not in control]
            split(rec, surveyed, marks, control, rest, args.sigma, how)


if __name__ == "__main__":
    main()
