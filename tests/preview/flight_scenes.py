"""Made-up drone flights with a known truth, bent as real ones are.

Points and cameras in metres, no photograph rendered. The lens has a term the solved model does
not (k3) and its centre off the middle, which in a flight straight down the adjustment with the
centre held turns into a dome.
"""

from dataclasses import dataclass

import numpy as np
import pycolmap
from sfm_synthetic import HEIGHT, WIDTH, looking

FOCAL = 1300.0
NOISE_PX = 0.4
# k1, k2, p1, p2, k3: the last is what the solved model cannot follow.
LENS = (-0.04, 0.02, 0.0, 0.0, 0.03)
STD = (0.015, 0.015, 0.03)


@dataclass
class Flight:
    rec: pycolmap.Reconstruction  # as the mapper leaves it, in a frame and size of its own
    centres: np.ndarray  # true camera centres by image id - 1, metres
    ground: np.ndarray  # true places of the reconstruction's points, by sorted point id
    names: list[str]

    def positions(self, std=STD, noise=None, seed=5, precise=True, shift=None, taken=None):
        """The photographs' positions by file name: the truth with noise of `noise` (else the
        stated `std`), and `shift` metres per photograph added."""
        draw = np.random.default_rng(seed)
        off = draw.normal(0, 1, (len(self.centres), 3)) * np.array(std if noise is None else noise)
        at = self.centres + off + (0 if shift is None else shift)
        found = {}
        for i, (name, (e, n, u)) in enumerate(zip(self.names, at.tolist(), strict=True)):
            found[name] = {"east": e, "north": n, "up": u}
            if precise:
                found[name]["std_m"] = list(std)
            if taken is not None:
                found[name] |= {"taken": taken[i], "camera": "drone"}
        return found


def nadir(
    rows=8,
    columns=14,
    height=100.0,
    spacing=(30.0, 55.0),
    seed=0,
    tilt=0.0,
    relief=6.0,
    wave=0.0,
    jitter=1.0,
    mapped_focal=1.01,
    hold_focal=False,
    lens=LENS,
    centre=(6.0, -4.0),
    points=3000,
    mapped_k1=None,
) -> Flight:
    """A block flown straight down (`tilt` degrees off it), in legs flown both ways; `wave`
    metres of change in the flying height."""
    draw = np.random.default_rng(seed)
    width, depth = spacing[0] * (columns - 1), spacing[1] * (rows - 1)
    xy = draw.uniform(-1, 1, (points, 2)) * [width / 2 + 30, depth / 2 + 30]
    z = relief * (np.sin(xy[:, 0] / 40) * np.cos(xy[:, 1] / 55)) + draw.normal(0, 0.2, points)
    world = np.c_[xy, z]
    poses, centres = [], []
    for row in range(rows):
        xs = np.linspace(-width / 2, width / 2, columns)
        ahead = 1.0 if row % 2 == 0 else -1.0
        for x in xs if ahead > 0 else xs[::-1]:
            eye = (
                np.array([x, -depth / 2 + row * spacing[1], height])
                + draw.normal(0, 0.3, 3) * jitter
            )
            eye[2] += wave * np.sin(x / 60 + row)
            lean = height * np.tan(np.radians(tilt))
            aim = (
                eye[0] + draw.normal(0, jitter),
                eye[1] + lean * ahead + draw.normal(0, jitter),
                0.0,
            )
            poses.append(looking(eye, aim, up=(ahead, 0.0, 0.0)))
            centres.append(eye)
    true = pycolmap.Camera.create_from_model_name(1, "FULL_OPENCV", FOCAL, WIDTH, HEIGHT)
    true.principal_point_x, true.principal_point_y = WIDTH / 2 + centre[0], HEIGHT / 2 + centre[1]
    true.params = [*true.params[:4], *lens, 0.0, 0.0, 0.0]
    rec = pycolmap.Reconstruction()
    start = pycolmap.Camera.create_from_model_name(1, "OPENCV", FOCAL * mapped_focal, WIDTH, HEIGHT)
    if mapped_k1 is not None:
        # A distortion the solve got wrong and kept: flown straight down, the model domes.
        start.params = [*start.params[:4], mapped_k1, 0.0, 0.0, 0.0]
    rec.add_camera_with_trivial_rig(start)
    seen: list[list[tuple[int, int]]] = [[] for _ in world]
    names = []
    for image_id, pose in enumerate(poses, start=1):
        keypoints = []
        local = world @ pose.rotation.matrix().T + pose.translation
        for index in np.flatnonzero(
            (local[:, 2] > 1) & (np.abs(local[:, :2]) < local[:, 2:]).all(1)
        ):
            at = true.img_from_cam(local[index])
            if at is None or not (0 < at[0] < WIDTH and 0 < at[1] < HEIGHT):
                continue
            seen[index].append((image_id, len(keypoints)))
            keypoints.append(at + draw.normal(0, NOISE_PX, 2))
        names.append(f"{image_id - 1:06d}.jpg")
        image = pycolmap.Image(
            name=names[-1],
            keypoints=np.array(keypoints).reshape(-1, 2),
            camera_id=1,
            image_id=image_id,
        )
        rec.add_image_with_trivial_frame(image, pose)
    ground = []
    for point, track in zip(world, seen, strict=True):
        if len(track) >= 2:
            elements = [pycolmap.TrackElement(i, n) for i, n in track]
            rec.add_point3D(point, pycolmap.Track(elements=elements), np.zeros(3, np.uint8))
            ground.append(point)
    options = pycolmap.BundleAdjustmentOptions()
    options.refine_principal_point = False
    options.refine_focal_length = not hold_focal
    options.refine_extra_params = mapped_k1 is None
    options.print_summary = False
    pycolmap.bundle_adjustment(rec, options)
    # A frame and a size of the mapper's own.
    turn = pycolmap.Rotation3d(np.array([0.3, -0.2, 0.5]))
    rec.transform(pycolmap.Sim3d(0.037, turn, np.array([1.0, 2.0, 3.0])))
    return Flight(rec, np.array(centres), np.array(ground), names)


def _aligned(own: np.ndarray, true: np.ndarray):
    from recon.similarity import umeyama

    scale, turn, shift = umeyama(own, true)
    return scale * own @ turn.T + shift


def ground_error(flight: Flight, rec: pycolmap.Reconstruction) -> tuple[float, float]:
    """The rms of the model's points against the true ground: its shape, after a similarity fit
    on the points; and as the cameras place it, after a fit on the camera centres alone, which is
    what GPS can give (the height shows here)."""
    from recon.similarity import umeyama

    ids = sorted(rec.points3D)
    own = np.array([rec.points3D[i].xyz for i in ids])
    true = flight.ground[np.array(sorted(flight.rec.points3D)).searchsorted(ids)]
    shape = np.sqrt(np.mean(np.sum((_aligned(own, true) - true) ** 2, axis=1)))
    centres = np.array([rec.image(i).projection_center() for i in sorted(rec.reg_image_ids())])
    scale, turn, shift = umeyama(centres, flight.centres)
    height = np.mean((scale * own @ turn.T + shift)[:, 2] - true[:, 2])
    return float(shape), float(height)


def database(path, flight: Flight) -> int:
    """The matching database of a flight: its photographs' keypoints and the matches its tracks
    give, verified. Returns the pairs matched."""
    rec = flight.rec
    camera = pycolmap.Camera.create_from_model_name(1, "OPENCV", FOCAL, WIDTH, HEIGHT)
    camera.has_prior_focal_length = True
    db = pycolmap.Database.open(path)
    try:
        db.write_camera(camera, use_camera_id=True)
        rig = pycolmap.Rig(rig_id=1)
        rig.add_ref_sensor(camera.sensor_id)
        db.write_rig(rig, use_rig_id=True)
        tracks: dict[int, dict[int, int]] = {}
        for image_id in sorted(rec.reg_image_ids()):
            points = rec.image(image_id).points2D
            image = pycolmap.Image(name=flight.names[image_id - 1], camera_id=1, image_id=image_id)
            db.write_image(image, use_image_id=True)
            frame = pycolmap.Frame(frame_id=image_id, rig_id=1)
            frame.add_data_id(image.data_id)
            db.write_frame(frame, use_frame_id=True)
            db.write_keypoints(image_id, np.array([p.xy for p in points], np.float32))
            tracks[image_id] = {p.point3D_id: n for n, p in enumerate(points) if p.has_point3D()}
        pairs = 0
        for a in tracks:
            for b in tracks:
                both = sorted(tracks[a].keys() & tracks[b].keys()) if a < b else []
                if len(both) >= 30:
                    matches = [[tracks[a][i], tracks[b][i]] for i in both]
                    db.write_matches(a, b, np.array(matches, np.uint32))
                    pairs += 1
    finally:
        db.close()
    pycolmap.geometric_verification(path)
    return pairs
