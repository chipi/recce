"""Share bundles: build one (Studio side) and unpack one (server side).

A bundle is data only: a zip of `mesh.glb` and `about.json`. The page that shows it is the
gateway's own fixed viewer, so a bundle carries no code (Amendment 1, item 8).
"""

from __future__ import annotations

import io
import json
import os
import secrets
import shutil
import zipfile
from pathlib import Path
from typing import Any

from .. import __version__
from .access import meta_path, write_json_atomic

SHARE_ID_BYTES = 16  # 128 bits, RC-04 §3.2
BUNDLE_FILES = ("mesh.glb", "about.json")


def about_lines(datasheet: dict[str, Any]) -> list[str]:
    """The About card: sentences drawn from an allow-list of datasheet fields (RC-04 §3.2).

    File names, paths, notes and the georeference are never read.
    """
    lines = [datasheet.get("scale", {}).get("statement", "Size unknown.")]
    reg = datasheet.get("registration")
    if reg:
        lines.append(
            f"Built from {reg.get('registered', 0)} of {reg.get('photos', 0)} photographs."
        )
    mesh = datasheet.get("mesh")
    if mesh:
        lines.append(f"Mesh: {mesh.get('triangles', 0)} triangles.")
    lines.extend(str(x) for x in datasheet.get("limits", []))
    return lines


def build_bundle(mesh_glb: bytes, datasheet: dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mesh.glb", mesh_glb)
        about = {"about": 1, "recce": __version__, "lines": about_lines(datasheet)}
        zf.writestr("about.json", json.dumps(about))
    return buf.getvalue()


class BundleError(ValueError):
    """The zip is not a bundle this server will publish."""


def new_share_id() -> str:
    return secrets.token_hex(SHARE_ID_BYTES)


def unpack_bundle(
    data: bytes, bundles_dir: Path, max_bytes: int, settings: dict[str, Any] | None = None
) -> str:
    """Unpack into `bundles_dir/<share_id>` and return the id.

    Only the two data files are accepted, by exact name, so no path in the zip is ever used.
    Extraction goes to a hidden sibling and is renamed into place, so the gateway never serves a
    half-written bundle. `settings` (kind, expiry, password hash) is written before the rename, so
    a protected share is never visible without its password.
    """
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise BundleError("not a zip file") from exc
    infos = {i.filename: i for i in zf.infolist() if not i.is_dir()}
    if set(infos) != set(BUNDLE_FILES):
        raise BundleError(f"a bundle holds exactly {', '.join(BUNDLE_FILES)}")
    if sum(i.file_size for i in infos.values()) > max_bytes:
        raise BundleError("bundle is too large when unpacked")

    bundles_dir.mkdir(parents=True, exist_ok=True)
    share_id = new_share_id()
    staging = bundles_dir / f".incoming-{share_id}"
    try:
        staging.mkdir()
        for name, info in infos.items():
            with zf.open(info) as src, open(staging / name, "wb") as out:
                shutil.copyfileobj(src, out)
        if settings is not None:
            write_json_atomic(meta_path(bundles_dir, share_id), settings)
        os.rename(staging, bundles_dir / share_id)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        meta_path(bundles_dir, share_id).unlink(missing_ok=True)
        raise
    return share_id
