"""The share gateway: read-only serving of published bundles.

`/s/{share_id}/` is one fixed viewer page, shipped with the gateway; every other path under a
share is a data file read from that share's directory. There is no write route, no listing, and
no knowledge of the store or the coordinator.
"""

from __future__ import annotations

import mimetypes
import re
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

_SHARE_ID = re.compile(r"[0-9a-f]{32}")  # 128 bits
_VIEWER = Path(__file__).parent / "viewer" / "index.html"
_TYPES = {".glb": "model/gltf-binary", ".json": "application/json"}
_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "private, max-age=60",
}
# The viewer page's inline module and its pinned three.js CDN are the only code it may run.
_VIEWER_CSP = (
    "default-src 'none'; script-src 'unsafe-inline' https://unpkg.com; "
    "style-src 'unsafe-inline'; connect-src 'self' https://unpkg.com; img-src 'self' data: blob:"
)


def create_gateway(bundles_dir: Path) -> FastAPI:
    root = Path(bundles_dir).resolve()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/s/{share_id}")
    @app.get("/s/{share_id}/")
    @app.get("/s/{share_id}/{path:path}")
    def serve(share_id: str, path: str = ""):
        if not _SHARE_ID.fullmatch(share_id):
            raise HTTPException(404)
        bundle = root / share_id
        if not bundle.is_dir():
            raise HTTPException(404)
        if not path:
            return FileResponse(
                _VIEWER,
                media_type="text/html",
                headers={**_HEADERS, "Content-Security-Policy": _VIEWER_CSP},
            )
        parts = path.split("/")
        if any(p in ("", ".", "..") or "\\" in p or "\x00" in p for p in parts):
            raise HTTPException(404)
        # resolve() follows symlinks, so a link planted in a bundle cannot point outside it.
        try:
            resolved = bundle.joinpath(*parts).resolve(strict=True)
            resolved.relative_to(bundle.resolve(strict=True))
        except (OSError, ValueError):
            raise HTTPException(404) from None
        if not resolved.is_file():
            raise HTTPException(404)
        media = _TYPES.get(resolved.suffix) or mimetypes.guess_type(resolved.name)[0]
        return FileResponse(
            resolved, media_type=media or "application/octet-stream", headers=_HEADERS
        )

    return app
