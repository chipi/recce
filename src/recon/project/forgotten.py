"""A location whose disk is gone for good: what the catalog expected there, kept in
`<catalog>/forgotten.json`, and the way back if the disk returns.

Nothing here deletes or overwrites a file, and nothing is ever written to a disk that was
forgotten: its marker stays as it is, so that no other catalog's claim on it changes."""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
from collections.abc import Iterator
from pathlib import Path

from recon import limits
from recon.capture_set import sha256_file
from recon.project import inventory, layout
from recon.project.moves import durable_write
from recon.project.store import Project, flush, now_iso
from recon.safe import UnsafeNameError, resolve_within

log = logging.getLogger("recon.service")

FILE = "forgotten.json"
SHOWN = 100
GONE = "was on "
_PART = ".recce-back"
_lock = threading.Lock()


class NoRoomError(Exception):
    pass


def entries(catalog: Path) -> list[dict]:
    """A record that cannot be read is an error: taken for none, its files would be offered as
    spare."""
    try:
        data = (catalog / FILE).read_bytes()
    except (FileNotFoundError, NotADirectoryError):
        return []
    try:
        return list(json.loads(data)["entries"])
    except (ValueError, KeyError, TypeError) as exc:
        raise OSError(0, f"cannot be read: {exc}", str(catalog / FILE)) from exc


def _save(catalog: Path, found: list[dict]) -> None:
    durable_write(catalog / FILE, json.dumps({"entries": found}).encode())


def waiting(catalog: Path) -> list[dict]:
    """The forgotten locations whose files were neither brought back nor left."""
    now = layout.read_config(catalog).locations
    return [
        e for e in entries(catalog) if not e.get("settled") and str(now.get(e["kind"])) != e["path"]
    ]


# What the catalog knows of its files of one kind


def _file(rel: str, size: int | None, sha: str | None, name: str | None = None) -> dict:
    return {"rel": rel, "bytes": size or 0, "sha256": sha} | ({"name": name} if name else {})


def _photos(project: Project) -> Iterator[dict]:
    for photo in project.photos():
        record = photo["record"]
        for role, relative, sha in inventory.photo_files(photo):
            size = record.get("bytes" if role == "image" else f"{role}_bytes")
            name = (photo["name"] or photo["id"]) if role == "image" else None
            yield _file(f"runs/{photo['run']}/{relative}", size, sha, name)
    for video in inventory.video_files(project):
        yield _file(f"runs/{video['run']}/{video['file']}", None, video["sha256"])
    with project.db() as conn:
        aside = conn.execute("select * from set_aside order by id").fetchall()
    for row in aside:
        rel = f"runs/{row['run_id']}/{row['file']}"
        yield _file(rel, row["bytes"], row["sha256"], row["name"])


def _trashed(project: Project) -> Iterator[dict]:
    for listing in sorted((project.path / ".trash" / "photos").glob("*/batch.json")):
        try:
            batch = json.loads(listing.read_bytes())
            listed = [*batch["photos"], batch["other"]]
        except (OSError, ValueError, KeyError, TypeError):
            log.warning("%s: a trash listing cannot be read: %s", project.id, listing)
            continue
        for entry in listed:
            row = entry.get("row") or {}
            record = json.loads(row.get("record") or "{}")
            hashes = {f"runs/{entry.get('run')}/{record.get('file')}": row.get("sha256")}
            hashes |= {
                f"runs/{entry.get('run')}/{record.get(role)}": record.get(f"{role}_sha256")
                for role in ("depth", "confidence")
            }
            for here, there in entry["files"]:
                if layout.kind_of(here) != "originals":
                    continue
                rel = f".trash/photos/{listing.parent.name}/{there}"
                yield _file(rel, None, hashes.get(here)) | {"was": here}


def _staged(project: Project) -> Iterator[dict]:
    """The staged copies of unfinished imports: the only caches that cannot be made again."""
    for path in sorted((project.recce_dir / "imports").glob("*.json")):
        try:
            record = json.loads(path.read_bytes())
            for f in record["files"]:
                rel = f"{record['staging']}/{f['file']}"
                yield _file(rel, f["bytes"], f["sha256"], f["name"])
        except (OSError, ValueError, KeyError, TypeError):
            log.warning("%s cannot be read", path)


def _files_of(project: Project, kind: str) -> list[dict]:
    if kind == "originals":
        return [*_photos(project), *_trashed(project)]
    return list(_staged(project)) if kind == "caches" else []


def _reconstructions(project: Project) -> list[dict]:
    with project.db() as conn:
        rows = conn.execute("select id, kind, status from reconstructions order by rowid")
        return [dict(r) for r in rows.fetchall()]


def collect(projects: list[tuple[Project, bool]], kind: str) -> list[dict]:
    """Per project, what is expected of `kind`; `projects` are (project, in the trash)."""
    out = []
    for project, trashed in projects:
        found = {
            "id": project.id,
            "name": project.name,
            "trashed": trashed,
            "files": _files_of(project, kind),
            "lost": _reconstructions(project) if kind == "results" else [],
        }
        if found["files"] or found["lost"]:
            out.append(found)
    return out


def summary(entry: dict) -> dict:
    projects = []
    for p in entry["projects"]:
        names = [f["name"] for f in p["files"] if "name" in f]
        projects.append(
            {
                "id": p["id"],
                "name": p["name"],
                "trashed": p["trashed"],
                "files": len(p["files"]),
                "bytes": sum(f["bytes"] for f in p["files"]),
                "photographs": len(names),
                "names": names[:SHOWN],
                "reconstructions": len(p["lost"]),
            }
        )
    totals = ("files", "bytes", "photographs", "reconstructions")
    said = {key: entry.get(key) for key in ("id", "kind", "path", "at")}
    return said | {k: sum(p[k] for p in projects) for k in totals} | {"projects": projects}


def preview(projects: list[tuple[Project, bool]], kind: str, path: Path) -> dict:
    return summary({"kind": kind, "path": str(path), "projects": collect(projects, kind)})


def forget(catalog: Path, kind: str, projects: list[tuple[Project, bool]]) -> dict:
    """The record, then the catalog's rows, then the pointer: cut short anywhere, the location
    is still missing and forgetting it again completes it."""
    config = layout.read_config(catalog)
    old = str(config.locations[kind])
    with _lock:
        found = entries(catalog)
        before = next((e for e in found if (e["kind"], e["path"]) == (kind, old)), None)
        was = {
            (p["id"], r["id"]): r["status"]
            for p in (before["projects"] if before else [])
            for r in p["lost"]
        }
        collected = collect(projects, kind)
        for p in collected:
            for r in p["lost"]:
                if r["status"] == "lost":
                    r["status"] = was.get((p["id"], r["id"]), "lost")
        number = before["id"] if before else f"fgt-{now_iso()}-{len(found)}".replace(":", "")
        entry = {"id": number, "kind": kind, "path": old, "uid": config.uid, "at": now_iso()}
        entry["projects"] = collected
        _save(catalog, [*(e for e in found if e is not before), entry])
    for project, _ in projects:
        if kind == "originals":
            _mark_gone(project, GONE + old)
        elif kind == "results":
            with project.db(durable_commit=True) as conn:
                conn.execute("update reconstructions set status = 'lost'")
    layout.configure(catalog, {kind: None})
    return summary(entry)


def _mark_gone(project: Project, reason: str) -> None:
    places = [
        (p["run"], p["id"], role, sha)
        for p in project.photos()
        for role, _, sha in inventory.photo_files(p)
    ] + [(v["run"], v["id"], "video", v["sha256"]) for v in inventory.video_files(project)]
    inventory.mark_gone(project, places, reason)


# The disk returns


def _tree(catalog: Path, entry: dict) -> Path | None:
    """The catalog's folder on the forgotten disk, while it is connected."""
    location = Path(entry["path"])
    uid = layout.read_config(catalog).uid
    if uid != entry["uid"] or layout._owner(uid, location) is None:
        return None
    return location / uid


def _rooted(tree: Path, sub: str, rel: str) -> Path:
    base = tree if rel.startswith(".uploads/") else tree / sub
    return resolve_within(base, rel)


def _wanted(catalog: Path, entry: dict, projects: list[tuple[Project, bool]]) -> Iterator[tuple]:
    """(project id, file on the forgotten disk, its place now, the sha256 on record) of what the
    catalog still expects: what was deleted since is not asked for again."""
    tree = _tree(catalog, entry)
    if tree is None:
        return
    here = {p.id: p for p, _ in projects}
    for p in entry["projects"]:
        project = here.get(p["id"])
        if project is None:
            continue
        found = _files_of(project, entry["kind"])
        now = {f["rel"] for f in found}
        trashed = {f["was"]: f["rel"] for f in found if "was" in f}
        for f in p["files"]:
            # Deleted since, it is wanted in the trash; restored since, back in its run.
            original = f.get("was", f["rel"])
            places = (f["rel"], trashed.get(original), original)
            rel = next((r for r in places if r in now), None)
            if rel is None:
                continue
            owner = project.catalog_layout if rel.startswith(".uploads/") else project.layout
            yield p["id"], _rooted(tree, p["id"], f["rel"]), owner.where(rel), f["sha256"]
        for r in p["lost"]:
            relative = f"recce/reconstructions/{r['id']}"
            folder = _rooted(tree, p["id"], relative)
            for source in sorted(folder.rglob("*")):
                if source.is_file() and not source.is_symlink() and source.suffix != _PART:
                    rel = f"{relative}/{source.relative_to(folder).as_posix()}"
                    yield p["id"], source, project.layout.where(rel), None


def _lacking(catalog: Path, entry: dict, projects: list) -> tuple[list[tuple], list[str]]:
    """(what is on the forgotten disk and not here, what is here and differs)."""
    lacking, differs = [], []
    for found in _wanted(catalog, entry, projects):
        _, source, target, _ = found
        if not source.is_file() or source.is_symlink():
            continue
        if not target.exists():
            lacking.append(found)
        elif target.stat().st_size != source.stat().st_size:
            differs.append(str(target))
    return lacking, differs


def returned(catalog: Path, projects: list[tuple[Project, bool]]) -> list[dict]:
    """What the Storage page offers: the forgotten locations that are connected again and hold
    files the catalog lacks."""
    out = []
    for entry in waiting(catalog):
        try:
            lacking, differs = _lacking(catalog, entry, projects)
        except (OSError, UnsafeNameError, layout.LocationError) as exc:
            log.warning("%s cannot be looked into: %s", entry["path"], exc)
            continue
        if not lacking and not differs:
            continue
        said = {key: entry[key] for key in ("id", "kind", "path", "at")}
        said |= {"files": len(lacking), "bytes": sum(s.stat().st_size for _, s, _, _ in lacking)}
        out.append(said | {"differs": differs[:SHOWN], "differ": len(differs)})
    return out


def _copy(source: Path, target: Path, expected: str | None) -> str | None:
    """A verified copy that never takes the place of a file that is there: None, "differs" or
    "changed" (the file on the forgotten disk is not what was on record)."""
    sha = sha256_file(source)
    if expected is not None and sha != expected:
        return "changed"
    if target.exists():
        return None if sha256_file(target) == sha else "differs"
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(f".{target.name}{_PART}")
    try:
        part.unlink(missing_ok=True)  # ours, from a copy that was cut short
        shutil.copyfile(source, part)
        flush(part)
        if sha256_file(part) != sha:
            raise OSError("the copy reads back differently")
        try:
            os.link(part, target)
        except FileExistsError:
            return "differs"
        except OSError:  # a disk without hard links
            if target.exists():
                return "differs"
            part.rename(target)
        flush(target.parent)
    finally:
        part.unlink(missing_ok=True)
    return None


def _copy_wanted(wanted: list[tuple]) -> tuple[int, int, list[str], list[str], set[str]]:
    """(files copied, their bytes, what differs, what failed, projects still short of files)."""
    copied = size = 0
    differs, failed, short = [], [], set()
    for project_id, source, target, expected in wanted:
        if source.is_symlink() or not source.is_file():
            if not target.exists():
                short.add(project_id)
            continue
        had = target.exists()
        try:
            refused = _copy(source, target, expected)
        except OSError as exc:
            log.warning("%s cannot be brought back: %s", source, exc)
            failed.append(str(source))
            short.add(project_id)
            continue
        if refused:
            (differs if refused == "differs" else failed).append(str(target))
            short.add(project_id)
        elif not had:
            copied, size = copied + 1, size + source.stat().st_size
    return copied, size, differs, failed, short


def copy_in(source: Path, target: Path) -> bool:
    """A verified copy where there is no file; False when something is in the way or the source
    changed meanwhile."""
    if os.path.lexists(target) or _copy(source, target, None) is not None:
        return False
    return sha256_file(target) == sha256_file(source)


def bring_back(catalog: Path, entry_id: str, projects: list[tuple[Project, bool]]) -> dict:
    """Copies what the catalog expects and lacks into where the kind is now. Run again after
    anything cut it short."""
    entry = next((e for e in waiting(catalog) if e["id"] == entry_id), None)
    if entry is None or _tree(catalog, entry) is None:
        raise KeyError(entry_id)
    wanted = list(_wanted(catalog, entry, projects))
    need = sum(s.stat().st_size for _, s, t, _ in wanted if s.is_file() and not t.exists())
    if wanted and need:
        layout.Layout(catalog, catalog).require(entry["kind"], write=True)
        where = layout.read_config(catalog).locations.get(entry["kind"], catalog)
        if need > shutil.disk_usage(where).free - limits.FREE_RESERVE_BYTES:
            raise NoRoomError(f"not enough room: {need} bytes are to be copied to {where}")
    copied, size, differs, failed, short = _copy_wanted(wanted)
    _found_again(entry, projects, short)
    if not differs and not failed:
        with _lock:
            found = entries(catalog)
            for e in found:
                if e["id"] == entry_id:
                    e["settled"] = "back"
            _save(catalog, found)
    return {"copied": copied, "bytes": size, "differs": differs[:SHOWN], "failed": failed[:SHOWN]}


def _found_again(entry: dict, projects: list[tuple[Project, bool]], short: set[str]) -> None:
    """The rows say again what is so: a file that is there is no longer missing, and a
    reconstruction whose folder came back whole is no longer lost."""
    here = {p.id: p for p, _ in projects}
    for p in entry["projects"]:
        project = here.get(p["id"])
        if project is None:
            continue
        if entry["kind"] == "originals":
            inventory.found_again(project, GONE + entry["path"])
        for r in p["lost"]:
            folder = project.layout.where(f"recce/reconstructions/{r['id']}")
            whole = folder.is_dir() and any(f.is_file() for f in folder.rglob("*"))
            if r["kind"] == "full" and r["status"] == "done":
                whole = (folder / "datasheet.json").is_file()
            if whole and p["id"] not in short:
                with project.db(durable_commit=True) as conn:
                    conn.execute(
                        "update reconstructions set status = ? where id = ? and status = 'lost'",
                        (r["status"], r["id"]),
                    )


def leave(catalog: Path, entry_id: str) -> None:
    with _lock:
        found = entries(catalog)
        entry = next((e for e in found if e["id"] == entry_id), None)
        if entry is None:
            raise KeyError(entry_id)
        entry["settled"] = "left"
        _save(catalog, found)


def recheck(project: Project, keys: set[tuple[str, str]]) -> None:
    """Says at once whether the files of these photographs, (run, id), are there: the rows a
    batch brings back say what was so when it was made."""
    if not project.layout.available("originals"):
        return
    was = {
        f["sha256"]: e["path"]
        for e in entries(project.catalog_layout.catalog)
        if e["kind"] == "originals"
        for p in e["projects"]
        if p["id"] == project.id
        for f in p["files"]
    }
    absent: dict[str, list[tuple]] = {}
    there: set[tuple] = set()
    for photo in project.photos():
        if (photo["run"], photo["id"]) not in keys:
            continue
        for role, relative, sha in inventory.photo_files(photo):
            path = project.stored(photo["run"], relative)
            if path is not None and path.is_file():
                there.add((photo["run"], photo["id"], role))
            else:
                reason = GONE + was[sha] if sha in was else None
                absent.setdefault(reason, []).append((photo["run"], photo["id"], role, sha))
    inventory.present(project, there)
    for reason, places in absent.items():
        inventory.mark_gone(project, places, reason)


def lost_of(project: Project) -> list[dict]:
    """The project's reconstructions that went with a forgotten location."""
    with project.db() as conn:
        rows = conn.execute(
            "select id, kind, created_at from reconstructions where status = 'lost' order by rowid"
        ).fetchall()
    if not rows:
        return []
    where = {
        r["id"]: e["path"]
        for e in entries(project.catalog_layout.catalog)
        if e["kind"] == "results"
        for p in e["projects"]
        if p["id"] == project.id
        for r in p["lost"]
    }
    return [dict(r) | {"was_on": where.get(r["id"], "")} for r in rows]


__all__ = [
    "FILE",
    "NoRoomError",
    "bring_back",
    "entries",
    "forget",
    "leave",
    "lost_of",
    "preview",
    "returned",
    "waiting",
]
