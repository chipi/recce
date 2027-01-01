"""A project archive from someone else, judged before it is installed (RFC-0022 sections 6, 7):
its member names and sizes from the zip's directory, then, unpacked in a staging folder, every
path, id and file name its catalog and JSON files hold. Anything wrong refuses the whole archive.
"""

import contextlib
import hashlib
import json
import re
import shutil
import sqlite3
import stat
import unicodedata
import zipfile
from contextlib import closing
from pathlib import Path

from recon import limits
from recon.project import layout, measure, shapes
from recon.safe import resolve_within, safe_name

_CATALOG = "recce/catalog.sqlite3"
_TABLES = {
    "runs", "photos", "priors", "reconstructions", "jobs", "shares", "history", "inventory",
    "measurements", "scale_references", "scale_trust", "imported_files", "deleted_photos",
    "set_aside", "shapes",
    "sqlite_sequence", "sqlite_stat1",
}  # fmt: skip
_NEEDED = {"runs", "photos", "history"}
# A server's ids go into request addresses; they may start with "_" or "-", unlike a file's name.
_SEGMENT = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]{0,127}")
# Below this unpacked size a high ratio harms nothing.
_RATIO_FLOOR = 1 << 20
_CHUNK = 1 << 20


class ArchiveError(ValueError):
    """The archive is not one to install; the message says why."""


def unpack(
    archive: Path | zipfile.ZipFile,
    staging: Path,
    apart: dict[str, Path] | None = None,
    only: str | None = None,
) -> Path:
    """The archive's one project folder, or `only` of several, unpacked under `staging` and
    checked. `apart` gives the staging folders of the kinds that are kept outside their
    projects."""
    apart = apart or {}
    opened = isinstance(archive, zipfile.ZipFile)
    with contextlib.nullcontext(archive) if opened else zipfile.ZipFile(archive) as z:
        members = [m for m in z.infolist() if _wanted(m.orig_filename, only)]
        top = _check_members(members)

        def target(info: zipfile.ZipInfo) -> Path:
            relative = info.filename.removesuffix("/").partition("/")[2]
            kept = apart.get(layout.kind_of(relative)) if relative else None
            return kept / relative if kept else staging / info.filename

        found = _extract(z, members, target, _check_sizes(members, staging, target))
    folder = staging / top
    _check_contents(folder, apart.get("results", folder))
    _check_whole(folder, apart.get("originals", folder), found)
    return folder


def _wanted(name: str, only: str | None) -> bool:
    """Not what macOS's "Compress" adds beside the files of a folder."""
    if name.startswith("__MACOSX/") or name.rpartition("/")[2] == ".DS_Store":
        return False
    return only is None or name.partition("/")[0] == only


def _unsafe_part(part: str) -> bool:
    if part in ("", ".", "..") or "\\" in part or len(part.encode()) > 255:
        return True
    # macOS puts a carriage return into the name of a folder's icon file.
    return part != "Icon\r" and any(unicodedata.category(c) == "Cc" for c in part)


def _check_members(members: list[zipfile.ZipInfo]) -> str:
    if len(members) > limits.ARCHIVE_MEMBERS:
        raise ArchiveError(f"the archive holds more than {limits.ARCHIVE_MEMBERS} files")
    tops, names = set(), set()
    for info in members:
        name = info.orig_filename
        parts = name.removesuffix("/").split("/")
        if any(_unsafe_part(p) for p in parts):
            raise ArchiveError(f"unsafe path in the archive: {name[:200]!r}")
        if stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG, stat.S_IFDIR):
            raise ArchiveError(f"a link or a special file in the archive: {name[:200]!r}")
        if name.endswith(("-wal", "-shm")) or name.endswith(_CATALOG + "-journal"):
            raise ArchiveError(f"not part of an export: {name[:200]!r}")
        tops.add(parts[0])
        names.add(name)
    if len(tops) != 1:
        raise ArchiveError("not a Recce project export")
    top = tops.pop()
    # A name with a dot is the catalog's own (.trash, .uploads) or a folder it never lists.
    if top.startswith(".") or not {f"{top}/recce/project.json", f"{top}/{_CATALOG}"} <= names:
        raise ArchiveError("not a Recce project export")
    return top


def _existing(path: Path) -> Path:
    while not path.exists():
        path = path.parent
    return path


def _check_sizes(members: list[zipfile.ZipInfo], staging: Path, target) -> int:
    """The unpacked size the zip's directory declares, within the limits."""
    total = sum(i.file_size for i in members)
    on_disk: dict[int, tuple[Path, int]] = {}
    for info in members:
        kept = target(info)
        there = staging if kept.is_relative_to(staging) else _existing(kept)
        device = there.stat().st_dev
        on_disk[device] = (there, on_disk.get(device, (there, 0))[1] + info.file_size)
    for there, needed in on_disk.values():
        if needed > shutil.disk_usage(there).free - limits.FREE_RESERVE_BYTES:
            raise ArchiveError(f"no room for the archive: it unpacks to {total / 1e9:.1f} GB")
    packed = max(sum(i.compress_size for i in members), 1)
    if total > _RATIO_FLOOR and total > limits.ARCHIVE_RATIO * packed:
        raise ArchiveError(
            f"the archive unpacks to more than {limits.ARCHIVE_RATIO} times its size"
        )
    return total


def _extract(z: zipfile.ZipFile, members: list, place, budget: int) -> dict:
    """What was written: path -> (bytes, sha256)."""
    written, found = 0, {}
    for info in members:
        target = place(info)
        if info.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        digest, start = hashlib.sha256(), written
        with z.open(info) as source, target.open("wb") as out:
            while chunk := source.read(_CHUNK):
                written += len(chunk)
                if written > budget:  # the directory said less than the members hold
                    raise ArchiveError("the archive holds more than it declares")
                digest.update(chunk)
                out.write(chunk)
        found[target] = (written - start, digest.hexdigest())
    return found


def _check_whole(folder: Path, originals: Path, found: dict) -> None:
    """Every photograph the catalog names is there with what was recorded of it: a damaged
    archive does not import as if it were whole."""
    wrong = []
    lost, damaged = _recorded_missing(folder / "recce" / "missing.json")
    with closing(sqlite3.connect(folder / _CATALOG)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("pragma trusted_schema=off")
        for row in conn.execute("select * from photos"):
            p = dict(row)
            record = json.loads(p["record"])
            for name, size, sha in (
                (record.get("file"), p.get("bytes"), p.get("sha256")),
                (p.get("depth_file"), record.get("depth_bytes"), record.get("depth_sha256")),
                (
                    p.get("confidence_file"),
                    record.get("confidence_bytes"),
                    record.get("confidence_sha256"),
                ),
            ):
                if not name:
                    continue
                relative = f"runs/{p['run']}/{name}"
                held = found.get(originals / relative)
                if held is None:
                    if relative not in lost:
                        wrong.append(f"{relative} is missing")
                elif relative in damaged:  # as damaged as the backup says, and no further
                    if damaged[relative] != held[1]:
                        wrong.append(f"{relative} is not what the archive records")
                elif (size and size != held[0]) or (sha and sha != held[1]):
                    wrong.append(f"{relative} is not what was recorded")
    if wrong:
        more = f" (and {len(wrong) - 1} more)" if len(wrong) > 1 else ""
        raise ArchiveError(f"the archive is damaged: {wrong[0]}{more}")


def _recorded_missing(path: Path) -> tuple[set[str], dict[str, str]]:
    """The files the export itself says it could not include, and those a backup took although
    they differ from their record, with the sha256 they had."""
    found, damaged = set(), {}
    if not path.is_file():
        return found, damaged
    for entry in _list(_json(path, "missing.json").get("files"), "missing files"):
        entry = _dict(entry, "a missing file")
        for key in ("run_id", "photo_id"):
            safe_name(entry.get(key), what=f"a missing file's {key}")
        if entry.get("role") not in ("image", "depth", "confidence"):
            raise ArchiveError("a missing file has no such role")
        sha = entry.get("sha256")
        if not isinstance(entry.get("file"), str) or not isinstance(sha, str | None):
            raise ArchiveError("a missing file is not named")
        found.add(entry["file"])
        if "found_sha256" in entry:
            if not isinstance(entry["found_sha256"], str):
                raise ArchiveError("a damaged file has no sha256")
            damaged[entry["file"]] = entry["found_sha256"]
    return found, damaged


def _relative(value: object, folder: str) -> None:
    """A stored file reference as the Studio writes it: `<folder>/<file name>`."""
    head, _, name = str(value).partition("/")
    if head != folder:
        raise ArchiveError(f"not a file in {folder}/: {str(value)[:200]!r}")
    safe_name(name, what=f"a file in {folder}/")


def _segment(value: object, what: str) -> None:
    if not isinstance(value, str) or not _SEGMENT.fullmatch(value):
        raise ArchiveError(f"{what} is not an id: {str(value)[:80]!r}")


def _dict(value: object, what: str) -> dict:
    if not isinstance(value, dict):
        raise ArchiveError(f"{what} is not an object")
    return value


def _list(value: object, what: str) -> list:
    if not isinstance(value, list):
        raise ArchiveError(f"{what} is not a list")
    return value


def _json(path: Path, what: str) -> dict:
    return _dict(json.loads(path.read_bytes()), what)


def _record(record: dict) -> None:
    _relative(record.get("file"), "images")
    for key in ("depth", "confidence"):
        if record.get(key) is not None:
            _relative(record[key], key)


def _check_contents(folder: Path, results: Path) -> None:
    meta = _json(folder / "recce" / "project.json", "project.json")
    safe_name(meta.get("id"), what="the project's id", max_len=64)
    name, created = meta.get("name"), meta.get("created_at")
    if not isinstance(name, str) or not name.strip() or len(name) > 200:
        raise ArchiveError("the project's name is not 1 to 200 characters")
    if not isinstance(created, str):
        raise ArchiveError("the project has no creation time")
    if not all(isinstance(t, str) for t in _list(meta.get("tags") or [], "tags")):
        raise ArchiveError("tags are text")
    _check_catalog(folder)
    _check_json_files(folder, results)


def _check_catalog(folder: Path) -> None:
    with closing(sqlite3.connect(folder / _CATALOG)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("pragma trusted_schema=off")
        found = set()
        for kind, name, sql in conn.execute("select type, name, sql from sqlite_master"):
            virtual = str(sql).lower().startswith("create virtual")
            # A trigger or a view is SQL that would run here later, for whoever wrote it.
            if (
                kind not in ("table", "index")
                or virtual
                or (kind == "table" and name not in _TABLES)
            ):
                raise ArchiveError(f"the catalog holds a {kind} no Studio makes: {name[:80]!r}")
            if kind == "table":
                found.add(name)
        if not _NEEDED <= found:
            raise ArchiveError("the catalog lacks a table")

        def rows(table: str) -> list[dict]:
            if table not in found:
                return []
            return [dict(r) for r in conn.execute(f"select * from {table}")]  # noqa: S608

        _check_rows(folder, rows)
        _check_measured(rows)
        _check_shapes(conn)
        for i in rows("inventory"):
            _segment(i.get("scope_id"), "an inventory's run or job id")
        for r in rows("set_aside"):  # "Delete" removes the file a row names
            safe_name(r.get("run_id"), what="a set-aside file's run id")
            folder_name, _, file_name = str(r.get("file")).partition("/")
            if folder_name != "unreadable":
                raise ArchiveError("a set-aside file is not in its run's folder")
            safe_name(file_name, what="a set-aside file's name", max_len=200)


def _check_rows(folder: Path, rows) -> None:
    for r in rows("runs"):
        safe_name(r.get("id"), what="a run id")
        if r.get("folder") != f"runs/{r['id']}":
            raise ArchiveError(f"a run's folder is not its own: {str(r.get('folder'))[:80]!r}")
    for p in rows("photos"):
        _check_photo(p)
    for p in rows("priors"):
        safe_name(p.get("run"), what="a prior's run id")
        safe_name(p.get("photo"), what="a prior's photograph id")
    for r in rows("reconstructions"):
        safe_name(r.get("id"), what="a reconstruction id")
        if r.get("folder") != f"recce/reconstructions/{r['id']}":
            found = str(r.get("folder"))[:80]
            raise ArchiveError(f"a reconstruction's folder is not its own: {found!r}")
    for j in rows("jobs"):
        _check_job(folder, j)
    for s in rows("shares"):
        _segment(s.get("id"), "a share id")
        if s.get("reconstruction") is not None:
            safe_name(s["reconstruction"], what="a share's reconstruction id")


def _check_measured(rows) -> None:
    for table in ("measurements", "scale_references"):
        for r in rows(table):
            _segment(r.get("id"), "a measurement's id")
            safe_name(r.get("reconstruction"), what="a measurement's reconstruction id")
            for end in ("a", "b"):
                measure.point(json.loads(r.get(end) or "null"), "a measurement's point")
            if not isinstance(r.get("name", r.get("note") or ""), str):
                raise ArchiveError("a measurement's name is text")
    _check_scale_rows(rows)


def _check_scale_rows(rows) -> None:
    for r in rows("scale_references"):
        for key in ("distance_m", "sigma_m"):
            if not isinstance(r.get(key), int | float) or not 0 < r[key] < 1e9:
                raise ArchiveError(f"a scale reference's {key} is not a distance")
        for key in ("pixel", "detail"):
            if r.get(key) is not None and not isinstance(r[key], int | float):
                raise ArchiveError(f"a scale reference's {key} is not a number")
    for r in rows("scale_trust"):
        safe_name(r.get("reconstruction"), what="a scale choice's reconstruction id")
        if r.get("trust") not in measure.TRUSTS:
            raise ArchiveError("a scale choice is the model's or the reference's")


def _check_shapes(conn: sqlite3.Connection) -> None:
    """As strict as a shape made here; the sizes are looked at before a row is read."""
    columns = [r["name"] for r in conn.execute("pragma table_xinfo(shapes)")]
    if not columns:  # no table
        return
    if sorted(columns) != sorted(shapes.COLUMNS):
        raise ArchiveError("the shapes are not those a Studio makes")
    most = (shapes.MOST_SHAPE_BYTES, shapes.MOST_RESULT_BYTES, shapes.MOST_SOURCE_BYTES)
    count, *sizes = conn.execute(
        "select count(*), max(length(shape)), max(length(result)), max(length(source)),"
        " max(max(length(id), length(name), length(kind), length(reconstruction),"
        " length(coalesce(frame, '')), length(created_at))) from shapes"
    ).fetchone()
    if count > shapes.MOST_SHAPES or any(
        (size or 0) > limit for size, limit in zip(sizes, (*most, 256), strict=True)
    ):
        raise ArchiveError("the project's shapes are larger than a Studio makes them")
    for row in conn.execute("select * from shapes"):
        try:
            shapes.check_row(dict(row))
        except (ValueError, TypeError, RecursionError) as exc:
            raise ArchiveError(f"a measured shape is not one: {str(exc)[:200]}") from exc


def _check_photo(p: dict) -> None:
    safe_name(p.get("run"), what="a photograph's run id")
    safe_name(p.get("id"), what="a photograph's id")
    for key, sub in (("depth_file", "depth"), ("confidence_file", "confidence")):
        if p.get(key) is not None:
            _relative(p[key], sub)
    _record(_dict(json.loads(p.get("record") or "null"), "a photograph's record"))


def _check_job(folder: Path, j: dict) -> None:
    _segment(j.get("id"), "a job id")
    if j.get("server_job") is not None:
        _segment(j["server_job"], "a server's job id")
    for value in _dict(json.loads(j.get("result") or "{}"), "a job's result").values():
        if isinstance(value, str) and "/" in value:
            resolve_within(folder, value)


def _check_json_files(folder: Path, results: Path) -> None:
    for path in folder.glob("runs/*/images.json"):
        for record in _list(_json(path, "images.json").get("images"), "images"):
            _record(_dict(record, "an images.json record"))
    develop = folder / "recce" / "develop.json"
    if develop.is_file():
        for run_id in _dict(_json(develop, "develop.json").get("groups"), "groups"):
            safe_name(run_id, what="a run id in develop.json")
    for path in results.glob("recce/reconstructions/*/datasheet.json"):
        for product in _list(_json(path, "datasheet.json").get("products") or [], "products"):
            if isinstance(product, dict) and product.get("file"):
                resolve_within(path.parent, str(product["file"]))
    for path in results.glob("recce/reconstructions/*/preview.json"):
        surface = _json(path, "preview.json").get("surface")
        if surface:
            resolve_within(path.parent, str(_dict(surface, "surface").get("file")))
