"""Made-up models with a known lens centre: points, cameras that see them with pixel noise, and
the adjustment the mapper makes, which holds the principal point in the middle."""

import numpy as np
import pycolmap

WIDTH, HEIGHT, FOCAL = 1600, 1200, 1300.0
NOISE_PX = 0.4


def looking(eye, at, up=(0.0, 0.0, 1.0)) -> pycolmap.Rigid3d:
    """Camera from world, OpenCV axes."""
    eye, at = np.array(eye, float), np.array(at, float)
    z = (at - eye) / np.linalg.norm(at - eye)
    x = np.cross(z, up if abs(z @ np.array(up)) < 0.99 else (0.0, 1.0, 0.0))
    x /= np.linalg.norm(x)
    turn = np.vstack([x, np.cross(z, x), z])
    return pycolmap.Rigid3d(pycolmap.Rotation3d(turn), -turn @ eye)


def _rolled(pose: pycolmap.Rigid3d, angle: float) -> pycolmap.Rigid3d:
    cos, sin = np.cos(angle), np.sin(angle)
    roll = np.array([[cos, -sin, 0], [sin, cos, 0], [0, 0, 1]])
    turn = roll @ pose.rotation.matrix()
    return pycolmap.Rigid3d(pycolmap.Rotation3d(turn), roll @ pose.translation)


def orbit(count: int, seed: int = 0, roll: bool = True) -> tuple[list, np.ndarray]:
    """Cameras round a block of points, at changing heights, each aimed a little aside; with
    `roll`, every third one held on its side, which is what tells a lens centre best."""
    draw = np.random.default_rng(seed)
    points = draw.uniform(-1.0, 1.0, (1200, 3))
    poses = []
    for i in range(count):
        angle = 2 * np.pi * i / count
        eye = (5 * np.cos(angle), 5 * np.sin(angle), 2.0 * np.sin(3 * angle) + 0.5)
        pose = looking(eye, draw.uniform(-0.6, 0.6, 3))
        poses.append(_rolled(pose, np.pi / 2) if roll and i % 3 == 0 else pose)
    return poses, points


def nadir(count: int, seed: int = 0) -> tuple[list[pycolmap.Rigid3d], np.ndarray]:
    """A flight straight down over flat ground: the lens centre and a sideways shift look alike."""
    draw = np.random.default_rng(seed)
    points = np.c_[draw.uniform(-3, 3, (500, 2)), np.zeros(500)]
    side = int(np.ceil(np.sqrt(count)))
    eyes = [(x, y, 5.0) for x in np.linspace(-1.5, 1.5, side) for y in np.linspace(-1.5, 1.5, side)]
    return [looking(e, (e[0], e[1], 0.0)) for e in eyes[:count]], points


def model(
    scenes: list[tuple[list[pycolmap.Rigid3d], np.ndarray]],
    centres: list[tuple[float, float]],
    camera_model: str = "OPENCV",
    seed: int = 0,
    adjust: bool = True,
) -> pycolmap.Reconstruction:
    """One camera per entry of `scenes` (its poses), all seeing the first one's points; each
    camera's true principal point is `centres[i]` pixels off the middle. With `adjust`, the model
    starts from the middle and is adjusted with the centre held, as the mapper leaves it."""
    draw = np.random.default_rng(seed)
    points = scenes[0][1]
    rec = pycolmap.Reconstruction()
    seen: list[list[tuple[int, int]]] = [[] for _ in points]
    image_id = 0
    for camera_id, ((poses, _), off) in enumerate(zip(scenes, centres, strict=True), start=1):
        true = pycolmap.Camera.create_from_model_name(camera_id, camera_model, FOCAL, WIDTH, HEIGHT)
        true.principal_point_x = WIDTH / 2 + off[0]
        true.principal_point_y = HEIGHT / 2 + off[1]
        start = pycolmap.Camera(true.todict())
        if adjust:
            start.principal_point_x, start.principal_point_y = WIDTH / 2, HEIGHT / 2
        rec.add_camera_with_trivial_rig(start)
        for pose in poses:
            image_id += 1
            keypoints = []
            for index, point in enumerate(points):
                at = true.img_from_cam(pose * point)
                if at is None or not (0 < at[0] < WIDTH and 0 < at[1] < HEIGHT):
                    continue
                seen[index].append((image_id, len(keypoints)))
                keypoints.append(at + draw.normal(0, NOISE_PX, 2))
            image = pycolmap.Image(
                name=f"{image_id - 1:06d}.jpg",
                keypoints=np.array(keypoints).reshape(-1, 2),
                camera_id=camera_id,
                image_id=image_id,
            )
            rec.add_image_with_trivial_frame(image, pose)
    for point, track in zip(points, seen, strict=True):
        if len(track) >= 2:
            elements = [pycolmap.TrackElement(i, n) for i, n in track]
            rec.add_point3D(point, pycolmap.Track(elements=elements), np.zeros(3, np.uint8))
    if adjust:
        options = pycolmap.BundleAdjustmentOptions()
        options.refine_principal_point = False
        pycolmap.bundle_adjustment(rec, options)
    return rec


def position_error(rec: pycolmap.Reconstruction, poses: list[pycolmap.Rigid3d]) -> float:
    """The rms of the camera centres against the true ones, after the model is fitted to them."""
    true = np.array([-p.rotation.matrix().T @ p.translation for p in poses])
    own = np.array([rec.image(i).projection_center() for i in sorted(rec.reg_image_ids())])
    # Umeyama: pycolmap's estimate gives nothing for cameras on a line.
    a, b = own - own.mean(axis=0), true - true.mean(axis=0)
    u, d, vt = np.linalg.svd(b.T @ a)
    sign = np.diag([1.0, 1.0, np.linalg.det(u @ vt)])
    scale = np.trace(np.diag(d) @ sign) / (a**2).sum()
    moved = scale * a @ (u @ sign @ vt).T + true.mean(axis=0)
    return float(np.sqrt(np.mean(np.sum((moved - true) ** 2, axis=1))))
