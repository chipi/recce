"""The share bundle: a zip of data only, `mesh.glb` and `about.json`.

RC-04 section 3.2's allow-list: the mesh and the About card's fields from the datasheet (scale
statement, coverage, accuracy, limits with photo ids replaced by numbers). The mesh is the textured
one when the full pass made it (owner, 2026-12-24): its textures are crops of the photographs,
re-encoded without EXIF. No whole photographs, no georeference, no file names, paths, notes or
EXIF. The share gateway owns the viewer page and loads
these two files into it.
"""

import io
import json
import re
import zipfile
from pathlib import Path

import trimesh

from recon.project import scale
from recon.service.measure_api import told_once


class MeshError(Exception):
    """The mesh is neither a GLB nor something trimesh can turn into one."""


def to_glb(mesh: bytes, suffix: str) -> bytes:
    if mesh[:4] == b"glTF":
        return mesh
    try:
        loaded = trimesh.load(io.BytesIO(mesh), file_type=suffix.lstrip("."), force="mesh")
        return bytes(loaded.export(file_type="glb"))
    except Exception as exc:
        raise MeshError(f"cannot convert the {suffix} mesh to GLB: {exc}") from exc


def scale_sentence(found: dict, own: str) -> str | None:
    """What a share's card says of the size, at the time of publishing, when its author gave a
    distance: None leaves the datasheet's own statement. `found` is the Studio's effective scale,
    `own` the model's statement. A viewer is not told it was measured: nobody here did."""
    if found["state"] == "from-points":
        shown = found["uncertainty"]
        if shown is None:
            return "Size from surveyed control points, not checked."
        return f"Size from surveyed control points (±{scale.SHOWN_SIGMAS * shown * 100:.1f}%)."
    n = found.get("references") or 0
    sized = (found.get("bars") or {}).get("used") or 0
    if not n + sized:
        return None
    given = "a distance its author gave" if n == 1 else f"{n} distances its author gave"
    if sized:
        bars = f"{sized} scale bar{'' if sized == 1 else 's'}"
        distances = f" and {n} distance{'' if n == 1 else 's'}" if n else ""
        given = f"{bars}{distances} its author gave"
    if found["state"] not in ("from-reference", "from-bars"):
        apart = found.get("disagreement") or 0.0
        return f"{own} Compared with {given}: they differ by {abs(apart) * 100:.1f}%."
    shown = scale.SHOWN_SIGMAS * found["uncertainty"]
    said = f"Size from {given} (±{shown * 100:.1f}%)"
    if n + sized == 1:
        return f"{said}, not checked against another."
    spread = found.get("agreement") or 0.0
    word = "which agree within" if found.get("checked") else "which differ by up to"
    return f"{said}, {word} {spread * 100:.1f}%."


def about_card(datasheet: dict, photo_numbers: dict[str, int]) -> dict:
    """The About card's allow-listed fields; photo ids in `limits` become 'photo N'."""
    pattern = (
        re.compile("|".join(re.escape(p) for p in sorted(photo_numbers, key=len, reverse=True)))
        if photo_numbers
        else None
    )

    def scrub(text: str) -> str:
        if pattern is None:
            return text
        return pattern.sub(lambda m: f"photo {photo_numbers[m.group(0)]}", text)

    card: dict = {}
    scale = datasheet.get("scale") or {}
    if scale.get("statement"):
        card["scale"] = {"statement": scale["statement"]}
    if datasheet.get("coverage"):
        card["coverage"] = datasheet["coverage"]
    if datasheet.get("accuracy"):
        card["accuracy"] = datasheet["accuracy"]
    card["limits"] = [scrub(s) for s in told_once(datasheet.get("limits", []))]
    return card


def build_bundle(glb: bytes, datasheet: dict, photo_numbers: dict[str, int]) -> bytes:
    """A deterministic zip, so the same inputs give the same bundle hash."""
    files = {
        "mesh.glb": glb,
        "about.json": json.dumps(
            about_card(datasheet, photo_numbers), indent=1, sort_keys=True
        ).encode(),
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, data)
    return buf.getvalue()


def mesh_path(products: Path) -> Path | None:
    for ext in ("glb", "ply", "bin"):
        p = products / f"mesh.{ext}"
        if p.is_file():
            return p
    return None


def share_mesh_path(products: Path) -> Path | None:
    """The mesh a share carries: the textured GLB when there is one, else the plain mesh."""
    textured = products / "mesh_textured.glb"
    return textured if textured.is_file() else mesh_path(products)


def mesh_extension(data: bytes) -> str:
    if data[:4] == b"glTF":
        return "glb"
    if data[:3] == b"ply":
        return "ply"
    return "bin"
