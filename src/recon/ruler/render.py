"""Pictures of a mesh and of a point cloud from a pinhole camera, on the CPU."""

from __future__ import annotations

import cv2
import numpy as np
import open3d as o3d
import trimesh

from recon.ruler.load import Camera
from recon.ruler.topology import caps, welded

GREY = 180
# In the pictures a person looks at: the ground where there is no model, and the colour of a ray
# that passes through an opening of the model and meets nothing. No figure is made from them.
BACKGROUND = (20, 23, 28)
HOLE = (112, 58, 98)
_CHUNK = 1 << 20


class Scene:
    def __init__(self, meshes: list) -> None:
        self.meshes = meshes
        self.scene = o3d.t.geometry.RaycastingScene()
        for mesh in meshes:
            self.scene.add_triangles(
                np.asarray(mesh.vertices, np.float32), np.asarray(mesh.faces, np.uint32)
            )
        self._textures: list = [None] * len(meshes)
        self.coloured = all(_colour_kind(m) for m in meshes)
        self._caps: o3d.t.geometry.RaycastingScene | None = None
        self._capped = False

    def through_opening(self, camera: Camera) -> np.ndarray:
        """Which pixels' rays pass through an open boundary of the mesh."""
        if not self._capped:
            self._capped = True
            found = caps(*welded(self.meshes))
            if found:
                self._caps = o3d.t.geometry.RaycastingScene()
                self._caps.add_triangles(found[0].astype(np.float32), found[1].astype(np.uint32))
        if self._caps is None:
            return np.zeros((camera.height, camera.width), bool)
        directions = camera.rays() @ camera.rotation.T
        rays = np.concatenate(
            [np.broadcast_to(camera.position, directions.shape), directions],
            axis=-1,
            dtype=np.float32,
        )
        said = self._caps.cast_rays(o3d.core.Tensor(rays))
        return np.isfinite(said["t_hit"].numpy())

    def holes(self, camera: Camera, hit: np.ndarray, outside: bool) -> np.ndarray:
        """Which pixels without a surface are holes: the ray passes through an open boundary.
        Seen from `outside`, the model has to surround them too: what reaches the picture's edge
        is the ground around the model, not a hole in it (the fan of a scan's ragged rim spans
        nearly all of it)."""
        found = ~hit & self.through_opening(camera)
        if outside:
            _, label = cv2.connectedComponents((~hit).astype(np.uint8), connectivity=4)
            edge = np.concatenate([label[0], label[-1], label[:, 0], label[:, -1]])
            found &= ~np.isin(label, np.unique(edge[edge > 0]))
        return found

    def shown(self, camera: Camera, outside: bool = True, both: bool = False) -> np.ndarray:
        """The picture for a person, holes marked: surfaces seen from behind left out, or with
        `both` drawn like the others."""
        cast = self.cast(camera)
        if not both:
            cast = self.facing_only(camera, cast)
        image = self.colour(cast)
        image[~cast["hit"]] = BACKGROUND
        image[self.holes(camera, cast["hit"], outside)] = HOLE
        return image

    def cast(self, camera: Camera) -> dict:
        """`hit`, `depth` (along the ray, in units of camera z), `part`, `face`, `bary` and
        `facing` for each pixel. A hit is on either side of a triangle; `facing` says it is the
        side the triangle's winding faces."""
        directions = camera.rays() @ camera.rotation.T
        found = self._cast(np.broadcast_to(camera.position, directions.shape), directions)
        shape = (camera.height, camera.width)
        return {name: v.reshape(*shape, *v.shape[1:]) for name, v in found.items()}

    def _cast(self, origins: np.ndarray, directions: np.ndarray) -> dict:
        rays = np.concatenate(
            [origins.reshape(-1, 3), directions.reshape(-1, 3)], axis=1, dtype=np.float32
        )
        found: dict[str, list] = {}
        for start in range(0, len(rays), _CHUNK):
            chunk = rays[start : start + _CHUNK]
            said = self.scene.cast_rays(o3d.core.Tensor(chunk))
            part = said["geometry_ids"].numpy().astype(np.int64)
            normals = said["primitive_normals"].numpy()
            for name, values in (
                ("hit", part < len(self.meshes)),
                ("depth", said["t_hit"].numpy()),
                ("part", part),
                ("face", said["primitive_ids"].numpy().astype(np.int64)),
                ("bary", said["primitive_uvs"].numpy()),
                ("facing", np.einsum("ij,ij->i", normals, chunk[:, 3:]) < 0),
            ):
                found.setdefault(name, []).append(values)
        return {name: np.concatenate(values) for name, values in found.items()}

    def facing_only(self, camera: Camera, cast: dict, layers: int = 6) -> dict:
        """The cast as if surfaces seen from behind were not there, so that a room looked at from
        outside shows its inside: up to `layers` of them are passed through, and what is still
        behind then is a miss."""
        directions = camera.rays() @ camera.rotation.T
        origins = np.broadcast_to(camera.position, directions.shape).copy()
        for _ in range(layers):
            behind = cast["hit"] & ~cast["facing"]
            if not behind.any():
                break
            step = cast["depth"][behind] * (1 + 1e-5) + 1e-5
            origins[behind] += step[:, None] * directions[behind]
            again = self._cast(origins[behind], directions[behind])
            for name, values in again.items():
                cast[name][behind] = values
        cast["hit"] = cast["hit"] & cast["facing"]
        return cast

    def colour(self, cast: dict) -> np.ndarray:
        """RGB of each hit from the mesh's texture or vertex colours, grey where a part has
        neither; black where nothing is hit."""
        image = np.zeros((*cast["hit"].shape, 3), np.uint8)
        for index, mesh in enumerate(self.meshes):
            where = cast["hit"] & (cast["part"] == index)
            if not where.any():
                continue
            b = cast["bary"][where]
            weights = np.column_stack([1 - b.sum(axis=1), b])
            corners = mesh.faces[cast["face"][where]]
            kind = _colour_kind(mesh)
            if kind == "texture":
                uv = np.einsum("ij,ijk->ik", weights, np.asarray(mesh.visual.uv)[corners])
                image[where] = self._sample(index, uv)
            elif kind == "vertex":
                colours = np.asarray(mesh.visual.vertex_colors)[:, :3].astype(float)
                image[where] = np.rint(np.einsum("ij,ijk->ik", weights, colours[corners]))
            else:
                image[where] = GREY
        return image

    def _sample(self, index: int, uv: np.ndarray) -> np.ndarray:
        if self._textures[index] is None:
            self._textures[index] = np.asarray(_texture(self.meshes[index]).convert("RGB"))
        texture = self._textures[index]
        h, w = texture.shape[:2]
        x = np.clip(((uv[:, 0] % 1) * w).astype(int), 0, w - 1)
        # trimesh counts v from the bottom, the picture's rows run from the top.
        y = np.clip(((1 - uv[:, 1] % 1) * h).astype(int), 0, h - 1)
        return texture[y, x]


def _texture(mesh):
    material = getattr(mesh.visual, "material", None)
    return getattr(material, "baseColorTexture", None) or getattr(material, "image", None)


def _colour_kind(mesh) -> str | None:
    visual = mesh.visual
    if isinstance(visual, trimesh.visual.TextureVisuals):
        return "texture" if visual.uv is not None and _texture(mesh) is not None else None
    return "vertex" if visual.kind == "vertex" else None


def points(
    camera: Camera, xyz: np.ndarray, rgb: np.ndarray, normals: np.ndarray | None = None
) -> np.ndarray:
    """The points drawn one pixel each, the nearest on top. With `normals`, points that face away
    from the camera are left out."""
    image = np.zeros((camera.height, camera.width, 3), np.uint8)
    local = (xyz - camera.position) @ camera.rotation
    keep = local[:, 2] > 1e-6
    if normals is not None:
        keep &= np.einsum("ij,ij->i", normals, camera.position - xyz) > 0
    local, rgb = local[keep], rgb[keep]
    u = np.floor(camera.fx * local[:, 0] / local[:, 2] + camera.cx)
    v = np.floor(camera.fy * local[:, 1] / local[:, 2] + camera.cy)
    inside = (u >= 0) & (u < camera.width) & (v >= 0) & (v < camera.height)
    order = np.argsort(-local[inside, 2], kind="stable")
    image[v[inside][order].astype(int), u[inside][order].astype(int)] = rgb[inside][order]
    return image
