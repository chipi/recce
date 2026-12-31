"""What a paired phone's results page reads: the latest finished full pass in short, and a light
copy of each of its products.

A copy is made when a full pass comes home (the pass does not wait for it), or else at first
request, in a limited child
(recon.stages.child), and kept with the project's caches under
`recce/renditions/phone/<reconstruction>/`: it moves as the caches do and stays out of an export.
The child writes outside the catalog; only a phone's request puts the file in, so
nothing is written into a catalog that is being moved.

The mesh is clustered on a grid, its positions quantised
(KHR_mesh_quantization) and its textures re-encoded; the cloud is thinned; the splat keeps the
gaussians that cover the most and drops the view-dependent colour the viewer does not draw.

The same clustering makes the dense mesh's viewing copy for the Studio's own viewer (`view_mesh`),
kept with the pass's products."""

from __future__ import annotations

import io
import json
import logging
import os
import re
import shutil
import struct
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response

from recon import pointcloud
from recon.project import Project, placement
from recon.project.moves import durable_write
from recon.safe import UnsafeNameError, resolve_within
from recon.service import measure_api, pass_cameras, renditions
from recon.service import products as pass_products
from recon.stages import child, external

log = logging.getLogger("recon.service")

MESH_BYTES = 15_000_000
MESH_FACES = 350_000
TEXTURE_PX = 2048
POINTS = 500_000
SPLATS = 400_000
_MEMORY_GB = 6.0
_TIME_S = 600.0
_JPEG_QUALITY = 85
# The dense mesh's viewing copy, which the Studio's own viewer draws.
VIEW_BYTES = 40_000_000
VIEW_FACES = 1_500_000
# The splat's, at most 84 MB: the Studio's viewer has 1,500,000 drawn 2.3 s after the bytes arrive
# (400,000 in 0.8 s, 2,000,000 in 3.5 s).
STUDIO_SPLATS = 1_500_000
# Attempts in turn, until one is within VIEW_BYTES: (share of VIEW_FACES, texture side).
_VIEW_TRIES = (
    *((share, 4096) for share in (1.0, 0.8, 0.65)),
    *((share, 2048) for share in (0.65, 0.5, 0.4, 0.3)),
    (0.2, 1536),
)
# Children at once, whatever asks for them.
_MAKERS_AT_ONCE = 2
# A copy that was asked for and not asked about again for this long is no longer wanted.
_ABANDON_S = 15.0
_ANSWER_WITHIN_S = 1.0
_STAGING = "recce-phone-"
_BY = " \u00d7 "  # between the sides of a size

# The product a phone shows -> the datasheet's kinds that are it, the first the pass has.
PRODUCTS = {
    "mesh": ("mesh_textured", "mesh", "mesh_dense"),
    "points": ("points",),
    "splat": ("splat",),
}
_STAGES = {
    "mesh": ("mesh/tsdf", "mesh/textured", "mesh/openmvs"),
    "points": ("mesh/openmvs",),
    "splat": ("splat/brush",),
}
# The pass's steps whose failure leaves a phone's product out: the first that failed is said.
_STEPS = {"mesh": ("fused", "textured", "dense"), "points": ("dense",), "splat": ("splat",)}
_STEP_NAMES = {
    "fused": "Mesh",
    "textured": "Textured mesh",
    "dense": "Dense mesh",
    "splat": "Splat",
}
_PENDING = ("waiting", "waiting for a node", "queued", "running")


# making a copy (the child's side)

# Attempts in turn, until one is within MESH_BYTES: (faces, texture side).
_MESH_TRIES = (
    (MESH_FACES, TEXTURE_PX),
    (300_000, TEXTURE_PX),
    (220_000, 1536),
    (150_000, 1024),
    (90_000, 1024),
)


def _parts(src: Path) -> list[dict]:
    """The mesh's pieces in the glTF's y-up frame: `v`, `f`, and `uv` with `image`, or `colour`."""
    import trimesh

    scene = trimesh.load(src, process=False, force="scene")
    out = []
    for node in scene.graph.nodes_geometry:
        transform, name = scene.graph[node]
        geometry = scene.geometry[name]
        faces = getattr(geometry, "faces", None)
        if faces is None or not len(faces):
            continue
        v = trimesh.transform_points(geometry.vertices, transform)
        if src.suffix.lower() == ".ply":  # z up, unlike glTF
            v = np.column_stack([v[:, 0], v[:, 2], -v[:, 1]])
        part = {"v": np.asarray(v, np.float64), "f": np.asarray(faces, np.int32)}
        visual = geometry.visual
        image = None
        if visual.kind == "texture" and visual.uv is not None:
            material = visual.material
            image = getattr(material, "baseColorTexture", None) or getattr(material, "image", None)
        if image is not None:
            uv = np.asarray(visual.uv, np.float64)
            # trimesh counts v from the bottom, glTF from the top.
            uv = np.column_stack([uv[:, 0], 1.0 - uv[:, 1]]).astype(np.float32)
            part |= {"uv": uv, "image": image}
        elif visual.kind == "vertex":
            part["colour"] = np.asarray(visual.vertex_colors, np.float64)
        out.append(part)
    if not out:
        raise ValueError("the mesh has no faces")
    return out


def _mean(values: np.ndarray, groups: np.ndarray, count: int) -> np.ndarray:
    size = np.bincount(groups, minlength=count).clip(1)[:, None]
    summed = [np.bincount(groups, values[:, i], count) for i in range(values.shape[1])]
    return np.column_stack(summed) / size


def _cells(v: np.ndarray, cell: float) -> np.ndarray:
    grid = np.floor((v - v.min(axis=0)) / cell).astype(np.int64)
    span = grid.max(axis=0) + 1
    key = grid[:, 0] + span[0] * (grid[:, 1] + span[1] * grid[:, 2])
    return np.unique(key, return_inverse=True)[1].reshape(-1)


def _clustered(part: dict, target: int) -> dict:
    """At most about `target` faces: vertices in one grid cell become one. The position is the
    cell's, shared by every texture chart through it, so no crack opens along a seam; the texture
    coordinate is the chart's own there, so no face stretches across the atlas."""
    v, f = part["v"], part["f"]
    if len(f) <= target:
        return part
    area = 0.0
    for at in range(0, len(f), 1_000_000):
        a, b, c = (v[f[at : at + 1_000_000, i]] for i in range(3))
        area += float(np.linalg.norm(np.cross(b - a, c - a), axis=1).sum()) / 2
    cell = max(np.sqrt(2 * area / target), 1e-9)
    for attempt in range(16):
        cid = _cells(v, cell)
        nf = cid[f]
        keep = (nf[:, 0] != nf[:, 1]) & (nf[:, 1] != nf[:, 2]) & (nf[:, 0] != nf[:, 2])
        kept = int(keep.sum())
        # Close under the target; past half the tries, anything under it.
        if kept <= target and (kept >= 0.85 * target or attempt >= 8):
            break
        cell *= np.sqrt(max(kept, 1) / target) * (1.04 if kept > target else 1.0)
    cells = int(cid.max()) + 1
    chart = np.zeros(len(v), np.int64)
    if "uv" in part:
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components

        edges = np.concatenate([f[:, :2], f[:, 1:]])
        graph = coo_matrix(
            (np.ones(len(edges), np.int8), (edges[:, 0], edges[:, 1])), shape=(len(v), len(v))
        )
        chart = connected_components(graph, directed=False)[1].astype(np.int64)
    pairs, vertex = np.unique(cid + cells * chart, return_inverse=True)
    vertex = vertex.reshape(-1)
    faces = vertex[f[keep]]
    used, faces = np.unique(faces, return_inverse=True)
    out = {"v": _mean(v, cid, cells)[pairs[used] % cells], "f": faces.reshape(-1, 3)}
    for name in ("uv", "colour"):
        if name in part:
            out[name] = _mean(part[name], vertex, len(pairs))[used]
    if "image" in part:
        out["image"] = part["image"]
    return out


def _jpeg(image, side: int) -> bytes:
    from PIL import Image

    small = image.convert("RGB")
    small.thumbnail((side, side), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    small.save(buf, "JPEG", quality=_JPEG_QUALITY)
    return buf.getvalue()


def _glb(parts: list[dict], side: int, jpegs: dict) -> bytes:
    doc: dict = {
        "asset": {"version": "2.0"},
        "extensionsUsed": ["KHR_mesh_quantization"],
        "extensionsRequired": ["KHR_mesh_quantization"],
        "scene": 0,
        "scenes": [{"nodes": []}],
        "nodes": [],
        "meshes": [],
        "accessors": [],
        "bufferViews": [],
        "materials": [],
    }
    blob = bytearray()

    def view(data: bytes, **more) -> int:
        blob.extend(b"\0" * (-len(blob) % 4))
        doc["bufferViews"].append(
            {"buffer": 0, "byteOffset": len(blob), "byteLength": len(data), **more}
        )
        blob.extend(data)
        return len(doc["bufferViews"]) - 1

    def accessor(data: np.ndarray, kind: str, component: int, count: int, **more) -> int:
        stride = {"byteStride": data.strides[0]} if data.ndim == 2 else {}
        target = 34962 if data.ndim == 2 else 34963
        doc["accessors"].append(
            {
                "bufferView": view(data.tobytes(), target=target, **stride),
                "componentType": component,
                "type": kind,
                "count": count,
                **more,
            }
        )
        return len(doc["accessors"]) - 1

    for i, part in enumerate(parts):
        v, f = part["v"], part["f"]
        low = v.min(axis=0)
        step = (v.max(axis=0) - low) / 65535
        step[step == 0] = 1.0
        q = np.zeros((len(v), 4), "<u2")  # the fourth pads each vertex to a multiple of 4 bytes
        q[:, :3] = np.round((v - low) / step)
        attributes = {
            "POSITION": accessor(
                q,
                "VEC3",
                5123,
                len(v),
                min=[int(x) for x in q[:, :3].min(axis=0)],
                max=[int(x) for x in q[:, :3].max(axis=0)],
            )
        }
        material: dict = {"pbrMetallicRoughness": {"metallicFactor": 0.0}}
        if "uv" in part:
            uv = part["uv"].astype("<f4")
            attributes["TEXCOORD_0"] = accessor(uv, "VEC2", 5126, len(v))
            key = (id(part["image"]), side)
            if key not in jpegs:
                jpegs[key] = _jpeg(part["image"], side)
            doc.setdefault("images", []).append(
                {"bufferView": view(jpegs[key]), "mimeType": "image/jpeg"}
            )
            doc.setdefault("textures", []).append({"source": len(doc["images"]) - 1})
            material["pbrMetallicRoughness"]["baseColorTexture"] = {
                "index": len(doc["textures"]) - 1
            }
        elif "colour" in part:
            rgba = np.full((len(v), 4), 255, np.uint8)
            rgba[:, : part["colour"].shape[1]] = np.round(part["colour"])
            attributes["COLOR_0"] = accessor(rgba, "VEC4", 5121, len(v), normalized=True)
        indices = accessor(f.astype("<u4").reshape(-1), "SCALAR", 5125, f.size)
        doc["materials"].append(material)
        doc["meshes"].append(
            {"primitives": [{"attributes": attributes, "indices": indices, "material": i}]}
        )
        doc["nodes"].append(
            {"mesh": i, "translation": low.tolist(), "scale": step.tolist()}
        )  # fmt: skip
        doc["scenes"][0]["nodes"].append(i)
    blob.extend(b"\0" * (-len(blob) % 4))
    doc["buffers"] = [{"byteLength": len(blob)}]
    text = json.dumps(doc, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    total = 12 + 8 + len(text) + 8 + len(blob)
    return b"".join(
        [
            struct.pack("<4sII", b"glTF", 2, total),
            struct.pack("<I4s", len(text), b"JSON"),
            text,
            struct.pack("<I4s", len(blob), b"BIN\0"),
            bytes(blob),
        ]
    )


def light_mesh(src: Path, dst: Path, tries: tuple = (), limit: int = 0) -> None:
    """A phone's copy of the mesh, unless `tries` and `limit` say another."""
    parts = _parts(src)
    faces = sum(len(p["f"]) for p in parts)
    jpegs: dict = {}
    held, done = 0, []
    for target, side in tries or _MESH_TRIES:
        # One clustering is held at a time: of a large mesh each is hundreds of megabytes.
        if target != held:
            done = []
            done = [_clustered(p, max(1, round(target * len(p["f"]) / faces))) for p in parts]
            held = target
        data = _glb(done, side, jpegs)
        if len(data) <= (limit or MESH_BYTES):
            break
    dst.write_bytes(data)


def light_points(src: Path, dst: Path) -> None:
    if pointcloud.view_copy(src, dst, cap=POINTS):
        return
    head = pointcloud.header(src)
    dtype = pointcloud.layout(head.colours, False)
    with dst.open("wb") as out:
        out.write(pointcloud.header_bytes(head.count, dtype))
        for piece in pointcloud.chunks(src, head):
            rows = np.empty(len(piece), dtype)
            for name in dtype.names:
                rows[name] = piece[name]
            rows.tofile(out)


_SPLAT_FIELDS = (
    *("x", "y", "z", "f_dc_0", "f_dc_1", "f_dc_2", "opacity"),
    *("scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"),
)


def light_splat(src: Path, dst: Path, cap: int = SPLATS) -> None:
    head = pointcloud.header(src)
    if head.dtype is None or not set(_SPLAT_FIELDS) <= set(head.dtype.names):
        raise ValueError("not a gaussian splat")
    scores = np.empty(head.count, np.float32)
    at = 0
    for piece in pointcloud.chunks(src, head):
        # Opacity and scale as the file holds them: a logit and three natural logarithms.
        opacity = 1 / (1 + np.exp(-np.clip(piece["opacity"].astype(np.float64), -30, 30)))
        size = np.exp(
            (piece["scale_0"].astype(np.float64) + piece["scale_1"] + piece["scale_2"]) / 3
        )
        score = opacity * size
        for name in _SPLAT_FIELDS:
            score[~np.isfinite(piece[name])] = -1
        scores[at : at + len(piece)] = score
        at += len(piece)
    usable = np.flatnonzero(scores >= 0)
    if len(usable) > cap:
        usable = usable[np.argpartition(scores[usable], -cap)[-cap:]]
    keep = np.zeros(head.count, bool)
    keep[usable] = True
    dtype = np.dtype([(n, "<f4") for n in _SPLAT_FIELDS])
    with dst.open("wb") as out:
        out.write(pointcloud.header_bytes(len(usable), dtype))
        at = 0
        for piece in pointcloud.chunks(src, head):
            chosen = piece[keep[at : at + len(piece)]]
            at += len(piece)
            rows = np.empty(len(chosen), dtype)
            for name in _SPLAT_FIELDS:
                rows[name] = chosen[name]
            rows.tofile(out)


_MAKERS = {"mesh": light_mesh, "points": light_points, "splat": light_splat}
_SUFFIX = {"mesh": ".glb", "points": ".ply", "splat": ".ply"}


def make(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    """The child's entry (`child.run`)."""
    src = inputs["src"]
    if params["kind"] == "view-splat":
        out = workdir / "view.ply"
        light_splat(src, out, params["cap"])
    elif params["kind"] == "view":
        out = workdir / "view.glb"
        tries = tuple((max(1, int(params["faces"] * s)), side) for s, side in _VIEW_TRIES)
        light_mesh(src, out, tries, params["bytes"])
    else:
        out = workdir / f"light{_SUFFIX[params['kind']]}"
        _MAKERS[params["kind"]](src, out)
    return {"out": out}


# the Studio's side

_slots = threading.BoundedSemaphore(_MAKERS_AT_ONCE)
_guard = threading.Lock()
_install_lock = threading.Lock()
# By the cache's path, which names the reconstruction, the product and its source's size and time.
_making: dict[Path, _Making] = {}
_staging: Path | None = None
_failed: dict[Path, str] = {}


def _staging_base() -> Path:
    """Where copies are made: a folder of the Studio's home (`add_routes`), else of the data
    directory. Never a catalog, and never the system's temporary folder."""
    folder = _staging
    if folder is None:
        data = Path(os.environ.get("RECCE_DATA_DIR", "~/.cache/recce")).expanduser()
        folder = data / "phone-staging"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


def work_folder() -> Path:
    """A folder of its own for one job of the Studio's, removed by the job or, after a Studio
    that was killed, by the next one."""
    return Path(tempfile.mkdtemp(prefix=f"{_STAGING}{os.getpid()}-", dir=_staging_base()))


class _Making:
    """One copy being made, in a folder outside the catalog."""

    def __init__(self, out: Path, product: str, source: Path, held: int = 0) -> None:
        self.out, self.product, self.source = out, product, source
        self.stop, self.done = threading.Event(), threading.Event()
        self.made: Path | None = None
        self.error: str | None = None
        self.asked = time.monotonic()
        self.held = held  # wanted though nobody asks: set before the thread looks
        self.work = work_folder()
        threading.Thread(target=self._run, name="phone-copy", daemon=True).start()

    def _wanted(self, *_: object) -> None:
        if not self.held and time.monotonic() - self.asked > _ABANDON_S:
            self.stop.set()

    def _run(self) -> None:
        try:
            while not _slots.acquire(timeout=0.2):
                self._wanted()
                if self.stop.is_set():
                    return
            try:
                self._wanted()
                if not self.stop.is_set():
                    made = child.run(
                        "phone-copy",
                        {"src": self.source},
                        {"kind": self.product},
                        self.work,
                        memory_gb=_MEMORY_GB,
                        time_s=_TIME_S,
                        stop=self.stop,
                        entry="recon.service.phone_copies:make",
                        measured=self._wanted,
                    )
                    self.made = made["out"]
            finally:
                _slots.release()
        except external.StoppedError:
            pass
        except (child.StageError, child.StageTimeoutError, child.StageMemoryError) as exc:
            # The same file would fail the same way: not tried again while the Studio runs.
            # The child names the exception's class first; a person reads the rest.
            self.error = re.sub(r"^\w+Error: ", "", str(exc))[:200]
            with _guard:
                _failed[self.out] = self.error
        except Exception as exc:  # a full temporary disk, and the like: the next request tries
            log.warning("no light copy of %s: %s", self.source.name, exc)
            self.error = str(exc)[:200]
        finally:
            if self.made is None:
                shutil.rmtree(self.work, ignore_errors=True)
            self.done.set()

    def drop(self) -> None:
        with _guard:
            if _making.get(self.out) is self:
                del _making[self.out]
        shutil.rmtree(self.work, ignore_errors=True)


def _job(out: Path, product: str, source: Path, hold: bool = False) -> _Making:
    with _guard:
        job = _making.get(out)
        if job is None or job.stop.is_set() or (job.done.is_set() and job.made is None):
            job = _making[out] = _Making(out, product, source, held=int(hold))
        else:
            job.held += hold
        job.asked = time.monotonic()
        return job


def _sweep_staging() -> None:
    """The folders a Studio that was killed left behind; its children ended with it."""
    if sys.platform == "win32":  # there, signal 0 is not a question
        return
    for folder in _staging_base().glob(f"{_STAGING}*"):
        pid = folder.name.removeprefix(_STAGING).split("-")[0]
        if not pid.isdigit():
            continue
        try:
            os.kill(int(pid), 0)
        except ProcessLookupError:
            shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            pass


def _glb_faces(path: Path) -> int:
    """The triangles a GLB says it holds, from its JSON chunk alone."""
    with path.open("rb") as fh:
        magic, _, _, length, kind = struct.unpack("<4sIII4s", fh.read(20))
        if magic != b"glTF" or kind != b"JSON":
            raise ValueError("not a GLB")
        doc = json.loads(fh.read(length))
    return sum(
        doc["accessors"][p.get("indices", p["attributes"]["POSITION"])]["count"] // 3
        for mesh in doc["meshes"]
        for p in mesh["primitives"]
        if p.get("mode", 4) == 4
    )


def view_mesh(full: Path, view: Path, stop: threading.Event | None = None) -> bool:
    """Write to `view` a lighter copy of the GLB at `full`, in a limited child; False, and nothing
    written, when `full` is light enough already, no copy can be made or `stop` is set. Never
    raises."""
    return _view(
        full,
        view,
        stop,
        lambda size: size <= VIEW_BYTES and _glb_faces(full) <= VIEW_FACES,
        {"kind": "view", "faces": VIEW_FACES, "bytes": VIEW_BYTES},
    )


def splat_bytes() -> int:
    """What a splat of `STUDIO_SPLATS` takes without its higher colour terms, its header aside."""
    return STUDIO_SPLATS * 4 * len(_SPLAT_FIELDS)


def view_splat(full: Path, view: Path, stop: threading.Event | None = None) -> bool:
    """As `view_mesh`, of a splat: the gaussians that cover the most, and no higher colour terms,
    which the Studio's viewer does not draw."""
    return _view(
        full,
        view,
        stop,
        lambda size: size <= splat_bytes(),
        {"kind": "view-splat", "cap": STUDIO_SPLATS},
    )


def _view(
    full: Path,
    view: Path,
    stop: threading.Event | None,
    light: Callable[[int], bool],
    params: dict,
) -> bool:
    work = None
    try:
        size = full.stat().st_size
        if light(size):
            return False
        work = work_folder()
        while not _slots.acquire(timeout=0.2):
            if stop is not None and stop.is_set():
                return False
        try:
            made = child.run(
                "phone-copy",
                {"src": full},
                params,
                work,
                memory_gb=_MEMORY_GB,
                time_s=_TIME_S,
                stop=stop,
                entry="recon.service.phone_copies:make",
            )["out"]
        finally:
            _slots.release()
        if made.stat().st_size >= size:
            return False
        shutil.move(made, view)
    except external.StoppedError:
        view.unlink(missing_ok=True)
        return False
    except Exception as exc:  # whatever it is, not the pass's failure
        log.warning("no viewing copy of %s: %s", full.name, exc)
        view.unlink(missing_ok=True)
        return False
    finally:
        if work is not None:
            shutil.rmtree(work, ignore_errors=True)
    return True


def _named(rec: Path, product: str, source: Path) -> str:
    was = source.stat()
    name = f"{product}-{was.st_size}-{was.st_mtime_ns}{_SUFFIX[product]}"
    return f"recce/renditions/phone/{rec.name}/{name}"


def _size_file(out: Path) -> Path:
    return out.with_name(out.name + ".size")


def _whole(out: Path) -> bool:
    """Whether the file has the size written down when it was put there."""
    try:
        size = out.stat().st_size
        return size > 0 and int(_size_file(out).read_text()) == size
    except (OSError, ValueError):
        return False


def _cached(project: Project, rec: Path, product: str, source: Path) -> Path | None:
    out = project.layout.where(_named(rec, product, source))
    return out if project.layout.available("caches") and _whole(out) else None


def _install(project: Project, rec: Path, job: _Making) -> Path:
    out = job.out
    with _install_lock:
        if not _whole(out):
            project.layout.require("caches", write=True)
            out.parent.mkdir(parents=True, exist_ok=True)
            latest = project.latest_reconstruction("full", status="done")
            keep = {rec.name, latest.name if latest else rec.name}
            # The copies of an earlier pass are never asked for again. No work is done in
            # these folders, so what is left half written in one is left over.
            for folder in out.parent.parent.iterdir():
                if folder.name not in keep:
                    shutil.rmtree(folder, ignore_errors=True)
                    continue
                for left in [*folder.glob(".making-*"), *folder.glob("*.part")]:
                    if left.is_dir():
                        shutil.rmtree(left, ignore_errors=True)
                    else:
                        left.unlink(missing_ok=True)
            part = out.with_name(out.name + ".part")
            with job.made.open("rb") as src, part.open("wb") as dst:
                shutil.copyfileobj(src, dst)
                dst.flush()
                os.fsync(dst.fileno())
            durable_write(_size_file(out), str(part.stat().st_size).encode())
            os.replace(part, out)
    job.drop()
    return out


def _sources(folder: Path, sheet: dict) -> list[tuple[str, Path]]:
    """(product, file) of a reconstruction as it was just stored: what `latest` lists for it,
    before the Studio has added the paths."""
    listed = {
        p.get("kind"): str(p.get("file") or "")
        for p in sheet.get("products") or []
        if isinstance(p, dict)
    }
    plain = next((f"products/{m.name}" for m in sorted((folder / "products").glob("mesh.*"))), "")
    listed = {"mesh_textured": "products/mesh_textured.glb", "mesh": plain} | listed
    out = []
    for product, kinds in PRODUCTS.items():
        for kind in kinds:
            name = listed.get(kind)
            try:
                if name and resolve_within(folder, name) and (folder / name).is_file():
                    out.append((product, folder / name))
                    break
            except UnsafeNameError:
                continue
    return out


def after_pass(project: Project, folder: Path, sheet: dict) -> None:
    """Start the light copies of a pass that has come home. The pass does not wait for them:
    a phone's request puts in what is ready, so that nothing is written into a catalog by a
    thread a move knows nothing of, and makes what is missing. Never raises."""
    try:
        for product, source in _sources(folder, sheet):
            out = project.layout.where(_named(folder, product, source))
            if out not in _failed and not _cached(project, folder, product, source):
                # Held: nobody asks about it yet, and it is wanted all the same.
                _job(out, product, source, hold=True)
    except Exception:  # whatever it is, not the pass's failure
        log.warning("%s: the light copies were not started", project.id, exc_info=True)


def _ready(project: Project, rec: Path, product: str, source: Path) -> Path | None:
    """The copy in the cache, one made and waiting put in first. For a request only."""
    out = project.layout.where(_named(rec, product, source))
    job = _making.get(out)
    if job is not None and job.done.is_set() and job.made is not None:
        if project.layout.available("caches", write=True):
            try:
                return _install(project, rec, job)
            except OSError:
                log.warning("%s: a light copy was not put in", project.id, exc_info=True)
    return _cached(project, rec, product, source)


def _listed(sheet: dict, product: str) -> dict | None:
    listed = sheet.get("products") or []
    for kind in PRODUCTS[product]:
        for p in listed:
            if isinstance(p, dict) and p.get("kind") == kind and p.get("path"):
                return p
    return None


def _running(project: Project) -> dict | None:
    return next((j for j in project.jobs() if j["state"] in ("queued", "running")), None)


def _latest_job(project: Project) -> dict:
    """`latest_job` for the answer, where the newest full pass asked for is under way or failed."""
    job = next((j for j in project.jobs() if j["kind"] == "full_pass"), None)
    if job is None or job["state"] not in ("queued", "running", "failed"):
        return {}
    said = {"state": job["state"]}
    if job["state"] == "failed":
        said["error"] = str(job["error"] or "")[:300]
    else:
        said["progress"] = job["progress"]
    return {"latest_job": said}


def _products(project: Project, rec: Path, sheet: dict, job: dict | None) -> list[dict]:
    pending = {
        s.get("stage")
        for s in (job or {}).get("stages") or []
        if isinstance(s, dict) and s.get("state") in _PENDING
    }
    failed = {
        f.get("step"): str(f.get("error") or "")
        for f in sheet.get("failed") or []
        if isinstance(f, dict)
    }
    carried = {
        kind
        for state in placement.product_states(sheet)
        if state["state"] == "carried"
        for kind in pass_products.PRODUCT_STEPS[state["step"]][3]
    }
    out = []
    for product in PRODUCTS:
        if found := _listed(sheet, product):
            # A mesh that stands in for another is that one, under the name a phone asks for.
            kind = found.get("same_as") or found["kind"]
            source = project.layout.where(found["path"])
            # What "Full quality" loads: the copy the Studio itself draws, where there is one.
            full = found.get("view_path") or found["path"]
            light = _ready(project, rec, product, source)
            entry = {
                "id": product,
                "kind": kind,
                "state": "ready",
                "bytes": light.stat().st_size if light else None,
                "full_bytes": project.layout.where(full).stat().st_size,
                "path": full,
            }
            if found.get("view_path"):
                entry["viewing"] = True
            if kind in carried:
                entry["carried"] = True
            out.append(entry)
            continue
        entry = {"id": product, "bytes": None, "full_bytes": None, "path": None}
        if pending & set(_STAGES[product]):
            out.append(entry | {"state": "running"})
        elif step := next((s for s in _STEPS[product] if s in failed), None):
            out.append(entry | {"state": "failed", "step": step, "error": failed[step][:300]})
    return out


def _warnings(project: Project, sheet: dict) -> list[str]:
    """What the pass tried or was asked to make and did not."""
    said = []
    for f in sheet.get("failed") or []:
        if isinstance(f, dict):
            step = f.get("step")
            name = _STEP_NAMES.get(step, "A product")
            said.append(f"{name} failed: {str(f.get('error') or '')[:300]}")
    done = next(
        (j for j in project.jobs() if j["kind"] == "full_pass" and j["state"] == "done"), None
    )
    for text in (done or {}).get("warnings") or []:
        if not any(line.split(": ", 1)[-1] in text for line in said):
            said.append(text)
    return said


def _viewpoint(project: Project, rec: Path) -> dict | None:
    """One of the pass's cameras, to look at a splat from: a splat reads well only from near
    where a photograph was taken."""
    try:
        found = pass_cameras.parse((rec / "cameras.json").read_bytes())
    except (OSError, ValueError):
        return None
    if not found["cameras"]:
        return None
    ordered = sorted(found["cameras"], key=lambda c: (c["run_id"], c["photo_id"]))
    camera = ordered[len(ordered) // 2]
    photo = next(
        (
            p
            for p in project.photos()
            if (p["run"], p["id"]) == (camera["run_id"], camera["photo_id"])
        ),
        None,
    )
    camera["upright"] = photo is not None and not renditions.from_phone(photo)
    if found["points"]:
        ahead = np.asarray(found["points"], float)[:, :3] - camera["position"]
        along = ahead @ np.asarray(camera["rotation"], float)[:, 2]
        # Within about 35 degrees of the axis.
        seen = along[(along > 0) & (along**2 > 0.67 * (ahead**2).sum(axis=1))]
        if len(seen):
            camera["depth_m"] = float(np.median(seen))
    return camera


def _asked(project: Project, rec: Path, product: str, source: Path) -> Path | None:
    """The copy for a request, or None while it is being made; 422 with the reason when it
    cannot be."""
    if out := _ready(project, rec, product, source):
        return out
    wanted = project.layout.where(_named(rec, product, source))
    if reason := _failed.get(wanted):
        raise HTTPException(422, reason)
    project.layout.require("caches", write=True)
    job = _job(wanted, product, source)
    job.done.wait(_ANSWER_WITHIN_S)
    if job.error is not None:
        job.drop()
        log.warning("%s: no light copy of the %s: %s", project.id, product, job.error)
        raise HTTPException(422, job.error)
    return None if job.made is None else _install(project, rec, job)


def _line(sheet: dict, factor: Callable[[], float | None]) -> str | None:
    """The pass in a line, from its datasheet, for a pass that says nothing of single photographs:
    one fused at the phone's poses brings no cameras home, so nothing was "placed" by matching.
    `factor` is metres per model unit, None while the size is unknown."""
    registration, mesh = sheet.get("registration"), sheet.get("mesh")
    if not isinstance(registration, dict):
        return None
    used, of = registration.get("registered"), registration.get("photos")
    if type(used) is not int or type(of) is not int:
        return None
    mesh = mesh if isinstance(mesh, dict) else {}
    said = [f"{used} of {of} photographs used"]
    if mesh.get("poses"):
        said.append("positions from the phone")
    metres = factor()
    low, high = mesh.get("bbox_min"), mesh.get("bbox_max")
    if metres is None:
        said.append("size unknown")
    elif all(isinstance(v, list) and len(v) == 3 for v in (low, high)):
        sides = [(b - a) * metres for a, b in zip(low, high, strict=True)]
        digits = 2 if max(sides) < 1 else 1
        said.append(f"about {_BY.join(f'{side:.{digits}f}' for side in sides)} m")
    return " · ".join(said)


def add_routes(
    router: APIRouter,
    project_of: Callable[[str], Project],
    runtime: Callable[[Project], object],
    staging: Path,
    offered: Callable[[Project, dict | None], dict],
) -> None:
    global _staging
    _staging = staging
    _sweep_staging()

    def latest(project: Project) -> tuple[Path | None, dict | None]:
        rec = project.latest_reconstruction("full", status="done")
        if rec is None:
            return None, None
        sheet = runtime(project).full_datasheet()
        return (rec, sheet) if sheet else (None, None)

    @router.get("/projects/{project_id}/phone")
    def phone_summary(project_id: str) -> dict:
        project = project_of(project_id)
        job = _running(project)
        rec, sheet = latest(project)
        if rec is None:
            preview = runtime(project).preview_datasheet() or {}
            registration = preview.get("registration")
            return {
                "name": project.name,
                "pass": None,
                "running": job is not None,
                **_latest_job(project),
                **offered(project, None),
                "products": [],
                "preview": registration if isinstance(registration, dict) else None,
                "warnings": [],
            }
        frame = pass_cameras.frame(sheet)
        photographs = placement.standing(project)

        def factor() -> float | None:
            scales = measure_api.Scales(project, runtime(project).snapshot)
            return scales.effective(rec.name, serve=False)["factor"]

        return {
            "name": project.name,
            "pass": {"reconstruction": rec.name, "made_at": sheet.get("made_at")},
            "running": job is not None,
            **_latest_job(project),
            **offered(project, sheet),
            "products": _products(project, rec, sheet, job),
            "photographs": photographs,
            # A pass that placed nothing by matching is told from its datasheet.
            "line": None if "placed" in (photographs or {}) else _line(sheet, factor),
            "viewpoint": _viewpoint(project, rec),
            "up": frame["up"] is not None,
            "warnings": _warnings(project, sheet),
            "outcome": placement.stated(sheet),
        }

    @router.get("/projects/{project_id}/phone/{product}", response_model=None)
    def phone_product(project_id: str, product: str) -> Response:
        project = project_of(project_id)
        rec, sheet = latest(project)
        found = _listed(sheet, product) if rec is not None and product in PRODUCTS else None
        if found is None:
            raise HTTPException(404, "no such product")
        source = project.layout.where(found["path"])
        out = _asked(project, rec, product, source)
        if out is None:
            return JSONResponse({"state": "making"}, 202)
        full = project.layout.where(found.get("view_path") or found["path"])
        return FileResponse(
            out,
            media_type="model/gltf-binary" if product == "mesh" else "application/octet-stream",
            headers={
                "X-Recce-Bytes": str(out.stat().st_size),
                "X-Recce-Full-Bytes": str(full.stat().st_size),
            },
        )
