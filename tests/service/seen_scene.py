"""A synthetic project to see check points and the printed sheet in: photographs of a flat ground
with targets and the sheet on it, taken through a lens with distortion, uploaded to the Studio,
and a finished full pass with their cameras."""

import io
import json

import cv2
import numpy as np
import pycolmap
import trimesh
from PIL import Image

from recon import markers

API = "/api/v1"
FULL_W, FULL_H = 1600, 1200
# The lens is solved at half the photographs' size.
W, H = FULL_W // 2, FULL_H // 2
LENS = {"model": "SIMPLE_RADIAL", "params": [700.0, W / 2, H / 2, -0.08]}
CAMERAS = 8
# The ground is z = 0, in metres; the sheet lies on it with its first marker's ID 0.
TARGETS = np.array(
    [[-0.45, -0.3, 0], [0.45, -0.32, 0], [0.42, 0.3, 0], [-0.4, 0.33, 0], [0.2, 0.02, 0],
     [-0.22, -0.05, 0]]
)  # fmt: skip
TURN = np.array([[0.36, -0.8, 0.48], [0.8, 0.0, -0.6], [0.48, 0.6, 0.64]])
SURVEY_SCALE, SHIFT = 1.0, np.array([455.0, 434.0, 38.0])
GROUND_M, GROUND_PX = 2.4, 3600  # the ground's picture: metres across, pixels across


def lens() -> pycolmap.Camera:
    return pycolmap.Camera(model=LENS["model"], params=LENS["params"], width=W, height=H)


def camera(index: int) -> tuple[np.ndarray, np.ndarray]:
    angle = 2 * np.pi * index / CAMERAS + 0.3
    eye = np.array([0.6 * np.cos(angle), 0.6 * np.sin(angle), 0.85 + 0.08 * (index % 3)])
    z = -eye / np.linalg.norm(eye)
    x = np.cross(z, [0, 0, 1])
    x /= np.linalg.norm(x)
    return np.column_stack([x, np.cross(z, x), z]), eye


def observed(index: int, point: np.ndarray) -> np.ndarray:
    """Where a point of the model is in a photograph, in pixels of its full size."""
    rotation, eye = camera(index)
    local = (point - eye) @ rotation
    return np.asarray(lens().img_from_cam(local.reshape(1, 3)))[0] * (FULL_W / W)


def surveyed(points: np.ndarray = TARGETS) -> np.ndarray:
    return SURVEY_SCALE * points @ TURN.T + SHIFT


def _ground_px(x: float, y: float) -> tuple[int, int]:
    step = GROUND_PX / GROUND_M
    return round((x + GROUND_M / 2) * step), round((GROUND_M / 2 - y) * step)


def ground() -> np.ndarray:
    rng = np.random.default_rng(3)
    speckle = rng.integers(105, 165, (GROUND_PX // 12, GROUND_PX // 12), dtype=np.uint8)
    picture = cv2.resize(speckle, (GROUND_PX, GROUND_PX), interpolation=cv2.INTER_CUBIC)
    picture = cv2.cvtColor(picture, cv2.COLOR_GRAY2RGB)
    step = GROUND_PX / GROUND_M
    # The sheet, its centres 150 mm apart, beside the middle of the ground.
    sheet = np.array(markers.sheet_image(0))
    size = (round(0.210 * step), round(0.297 * step))
    sheet = cv2.resize(sheet, size, interpolation=cv2.INTER_AREA)
    left, top = _ground_px(-0.1, 0.2)
    picture[top : top + size[1], left : left + size[0]] = sheet[..., None]
    r = round(0.035 * step)
    for x, y, _ in TARGETS:
        at = _ground_px(x, y)
        cv2.circle(picture, at, r + 8, (250, 250, 250), -1, cv2.LINE_AA)
        for start in (0, 90, 180, 270):
            colour = (20, 20, 20) if start % 180 == 0 else (250, 250, 250)
            cv2.ellipse(picture, at, (r, r), 0, start, start + 90, colour, -1, cv2.LINE_AA)
    return picture


def photograph(index: int, floor: np.ndarray) -> np.ndarray:
    u, v = np.meshgrid(np.arange(FULL_W) + 0.5, np.arange(FULL_H) + 0.5)
    pixels = np.stack([u, v], axis=-1).reshape(-1, 2) * (W / FULL_W)
    rays = np.asarray(lens().cam_from_img(pixels))[:, :2]
    rotation, eye = camera(index)
    rays = np.c_[rays, np.ones(len(rays))] @ rotation.T
    on = eye + rays * (-eye[2] / rays[:, 2])[:, None]
    step = floor.shape[1] / GROUND_M
    x = ((on[:, 0] + GROUND_M / 2) * step - 0.5).reshape(FULL_H, FULL_W).astype(np.float32)
    y = ((GROUND_M / 2 - on[:, 1]) * step - 0.5).reshape(FULL_H, FULL_W).astype(np.float32)
    return cv2.remap(floor, x, y, cv2.INTER_LINEAR, borderValue=(40, 40, 40))


def points_csv(found: np.ndarray | None = None) -> str:
    found = surveyed() if found is None else found
    return "label,X,Y,Z\n" + "".join(
        f"P{i + 1},{p[0]:.6f},{p[1]:.6f},{p[2]:.6f}\n" for i, p in enumerate(found)
    )


def observations_csv(noise_px: float = 0.0) -> str:
    rng = np.random.default_rng(7)
    lines = []
    for index in range(CAMERAS):
        for i, target in enumerate(TARGETS):
            at = observed(index, target) + rng.normal(0, noise_px, 2)
            if 0 < at[0] < FULL_W and 0 < at[1] < FULL_H:
                lines.append(f"DSC{index:05d},P{i + 1},{at[0]:.3f},{at[1]:.3f}\n")
    return "".join(lines)


def _marker_centres() -> dict[str, list[float]]:
    # The sheet's picture starts at (-0.1, 0.2) m; its markers' centres are on its middle line.
    return {str(k): [0.005, 0.2 - (0.065 + 0.15 * k), 0.0] for k in (0, 1)}


def _upload(client, project: str, run: str, index: int, picture: np.ndarray) -> None:
    buf = io.BytesIO()
    Image.fromarray(picture).save(buf, "PNG", compress_level=1)
    meta = {
        "index": index,
        "sensor": "cam0",
        "source_name": f"DSC{index:05d}.JPG",
        "intrinsics": {
            "fx": 1400.0, "fy": 1400.0, "cx": FULL_W / 2, "cy": FULL_H / 2,
            "width": FULL_W, "height": FULL_H,
        },
    }  # fmt: skip
    got = client.post(
        f"{API}/projects/{project}/runs/{run}/photos",
        files={"image": (f"{index}.png", buf.getvalue(), "image/png")},
        data={"meta": json.dumps(meta)},
    )
    assert got.status_code == 202, got.text


def build(app, client, project: str, run: str, *, sheet_said: bool = True) -> str:
    """Uploads the photographs into `run` and records a finished full pass; its name."""
    floor = ground()
    for index in range(CAMERAS):
        _upload(client, project, run, index, photograph(index, floor))
    app.state.drain(project)
    found = app.state.store.get(project)
    # What the upload's record cannot say of an imported photograph, the import would.
    photos = found.photos(run)
    listed = found.runs_dir / run / "images.json"
    images = json.loads(listed.read_text())
    for index, record in enumerate(images["images"]):
        record["source_name"] = f"DSC{index:05d}.JPG"
    listed.write_text(json.dumps(images))
    rec, folder = found.new_reconstruction("full")
    cameras = []
    for index, photo in enumerate(photos):
        rotation, eye = camera(index)
        cameras.append(
            {"run_id": run, "photo_id": photo["id"], "position": eye.tolist(),
             "rotation": rotation.tolist(), "fx": 700.0, "fy": 700.0, "cx": W / 2, "cy": H / 2,
             "width": W, "height": H, "model": "PINHOLE"}
        )  # fmt: skip
    (folder / "cameras.json").write_text(json.dumps({"cameras": cameras}))
    scale: dict = {"state": "arbitrary", "statement": "Size unknown."}
    if sheet_said:
        said = {"from": "bars", "bars": 1, "markers": 2, "check": 0.001, "metres_per_unit": 1.0}
        said["reference_points"] = _marker_centres()
        statement = "Sized from 2 printed markers."
        scale = {"state": "scaled-by-markers", "statement": statement, "markers": said}
    products = folder / "products"
    products.mkdir(exist_ok=True)
    (products / "mesh.glb").write_bytes(_ground_mesh(floor))
    sheet = {
        "datasheet": 1,
        "kind": "full",
        "reconstruction": rec,
        "scale": scale,
        "frame": {"name": "model", "up": "+z"},
        "sfm": {"cameras": [LENS | {"width": W, "height": H}], "upright": {"determined": True}},
        "registration": {"photos": CAMERAS, "registered": CAMERAS},
        "products": [{"kind": "mesh", "file": "products/mesh.glb"}],
        "limits": ["No accuracy check: no reference or check points were given."],
    }
    (folder / "datasheet.json").write_text(json.dumps(sheet))
    found.set_reconstruction_status(rec, "done")
    return rec


def _ground_mesh(floor: np.ndarray) -> bytes:
    """The ground as a mesh with vertex colours, so that the view has a model."""
    n, half = 180, 0.75
    xs = np.linspace(-half, half, n)
    vertices = np.array([[x, y, 0.0] for y in xs for x in xs])
    colours = np.array([floor[_ground_px(x, y)[::-1]] for y in xs for x in xs])
    faces = []
    for r in range(n - 1):
        for c in range(n - 1):
            a = r * n + c
            faces += [[a, a + 1, a + n + 1], [a, a + n + 1, a + n]]
    # A GLB is y-up; the model is z-up.
    turned = vertices[:, [0, 2, 1]] * [1, 1, -1]
    mesh = trimesh.Trimesh(turned, faces, vertex_colors=colours, process=False)
    return trimesh.exchange.gltf.export_glb(trimesh.Scene(mesh))
