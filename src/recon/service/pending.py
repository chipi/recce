"""What an import is to do, on disk from before its sender hears that the files are held.

A record lies in its project at `recce/imports/<id>.json` and goes when every file it names is
stored, or will never be. One that says `importing` while no thread works on it is what a quit or
a crash left: an upload's is finished from its staged copies at the next start, a folder's run is
ended and recorded as broken off. One that says `stopped` or `failed` waits for "Finish
importing".
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from recon.project import Project, ProjectStore
from recon.project.moves import durable_write
from recon.safe import safe_name

log = logging.getLogger("recon.service")


def _folder(project: Project) -> Path:
    return project.recce_dir / "imports"


def _path(project: Project, import_id: str) -> Path:
    return _folder(project) / f"{safe_name(import_id, what='import id')}.json"


def save(project: Project, record: dict) -> None:
    path = _path(project, record["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    durable_write(path, json.dumps(record).encode())


def remove(project: Project, import_id: str) -> None:
    _path(project, import_id).unlink(missing_ok=True)


def of_project(project: Project) -> list[dict]:
    out = []
    for path in sorted(_folder(project).glob("*.json")):
        try:
            record = json.loads(path.read_bytes())
            if not isinstance(record, dict) or record.get("id") != path.stem:
                raise ValueError("not an import's record")
        except (OSError, ValueError) as exc:
            log.warning("%s cannot be read: %s", path, exc)
            continue
        out.append(record)
    return out


def uploads_of(catalog: Path) -> dict[str, tuple[Project, dict]]:
    """By upload id, the unfinished imports of a catalog's projects that have staged copies."""
    out = {}
    for project in ProjectStore(catalog, create=False).list():
        for record in of_project(project):
            if record.get("kind") == "upload":
                out[record["id"]] = (project, record)
    return out
