"""The photographs of a project as a person works on them: listed, flagged, and deleted into the
project's own trash, from which a batch can be put back.

A batch is `.trash/photos/<id>/`: `batch.json`, the listing of what was moved and every catalog
row it took, and the files themselves under `<run>/`. The listing is written before the first
file moves and says what is under way (`deleting`, `restoring`, `done`), so a move that was cut
off is finished at the next open of the project. Both moves can be run again from any point.
"""

from __future__ import annotations

import filecmp
import json
import logging
import os
import shutil
import sqlite3
import threading
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from recon import develop, photo_reason
from recon.capture_set import sha256_file
from recon.project import forgotten, imported, inventory, placement
from recon.project.layout import LocationError, kind_of
from recon.project.store import Project, atomic_write, flush, now_iso
from recon.safe import UnsafeNameError, resolve_within, safe_name

log = logging.getLogger("recon.project")

REJECTED = "rejected"
REJECTED_REASON = "rejected by the person"
DELETED_REASON = "deleted by the person"
# The key of a photograph's record that says a full pass leaves it out, and its two values: the
# import's mark for a stray picture (recon.service.stray), and the person's word against it.
LEFT_OUT = "left_out"
NO_CAMERA_DATA = "no_camera_data"
INCLUDED = "included"
STRAY_REASON = "no camera data and not the size of the others"
# Why a photograph was left out of a pass on purpose: no failure of the pass, nor a change since.
CHOSEN_REASONS = (REJECTED_REASON, STRAY_REASON)
CULL = "cull"
SORTS = {
    "taken": "coalesce(p.taken, '') = '', p.taken, r.rowid, p.idx",
    "name": "fold(p.name), r.rowid, p.idx",
    "run": "r.rowid, p.idx",
    # By what is said of those not placed, the fewest matches first; the rest after them.
    "why": "pl.cause is null, pl.cause, pl.best, r.rowid, p.idx",
}

_RAW = tuple(sorted(s.removeprefix(".") for s in develop.RAW_SUFFIXES))
_HELD = "coalesce(json_extract(p.record, '$.held'), h.reason)"
_STRAY = f"coalesce(json_extract(p.record, '$.{LEFT_OUT}') = '{NO_CAMERA_DATA}', 0)"
_MINE = "i.scope in ('run', 'import') and i.scope_id = p.run and i.item_id = p.id"
_STATUS = f"(select i.status from inventory i where {_MINE} and i.role = 'image' limit 1)"  # noqa: S608
# A phone's ledger records what it could not match under the phone's number for the photograph.
_ITS = (
    "i.scope in ('run', 'import') and i.scope_id = p.run"
    " and i.item_id in (p.id, cast(p.idx as text))"
)
_DAMAGED = (
    f"exists (select 1 from inventory i where {_ITS} and i.status in ('mismatch', 'missing'))"  # noqa: S608
)
# "<role> <status>" of the worst of its files; a refusal counts only under the photograph's name,
# since a refused upload can carry the number another photograph holds.
_BAD = (
    f"(select i.role || ' ' || i.status from inventory i where {_ITS}"  # noqa: S608
    " and (i.status in ('mismatch', 'missing') or (i.status = 'rejected' and i.item_id = p.id))"
    " order by i.status = 'rejected', i.role != 'image', i.role desc limit 1)"
)
_ATTENTION = f"({_HELD} is not null or {_STRAY} or {_BAD} is not null)"
# The folder a photograph's file was on, when that folder was forgotten.
_GONE = (
    f"(select substr(i.reason, 8) from inventory i where {_ITS}"  # noqa: S608
    " and i.role = 'image' and i.status = 'missing' and i.reason like 'was on %' limit 1)"
)
_FILE = {"image": "the image", "depth": "the depth map", "confidence": "the confidence map"}
_WRONG = {"mismatch": "does not match", "missing": "is missing", "rejected": "was refused"}
_FROM = (
    "from photos p join runs r on r.id = p.run"
    " left join temp.held h on h.run = p.run and h.photo = p.id"
    " left join temp.placed pl on pl.run = p.run and pl.photo = p.id"
)
_PHOTO_COLUMNS = (
    "run", "id", "idx", "sha256", "format", "lossy", "width", "height", "taken_at", "sensor",
    "depth_file", "confidence_file", "record", "flag", "name", "taken", "bytes",
)  # fmt: skip
_PRIOR_COLUMNS = (
    "run", "photo", "position", "quaternion", "frame", "source", "sigma", "tracking_state",
)  # fmt: skip
_ITEM_COLUMNS = (
    "scope", "scope_id", "item_id", "role", "bytes", "sha256", "source_sha256",
    "source_frame", "status", "reason", "at",
)  # fmt: skip
_RUN_COLUMNS = (
    "id", "folder", "kind", "device", "started_at", "ended_at", "notes", "pose_convention",
    "header",
)  # fmt: skip

_locks: dict[str, threading.RLock] = {}
_locks_guard = threading.Lock()


class UnknownPhotoError(LookupError):
    """A photograph or a batch that is not there; the message names it."""


def _lock(project: Project) -> threading.RLock:
    with _locks_guard:
        return _locks.setdefault(str(project.path), threading.RLock())


# The list


def _fold(text: object) -> str:
    return str(text or "").casefold()


def _prepare(
    conn: sqlite3.Connection,
    held: dict[tuple[str, str], str],
    placed: dict[tuple[str, str], bool],
    said: dict[tuple[str, str], dict] | None = None,
) -> None:
    """What the preview holds and the last full pass placed, which the catalog does not record,
    joinable for one connection."""
    conn.create_function("fold", 1, _fold, deterministic=True)
    conn.execute(
        "create temp table held (run text, photo text, reason text, primary key (run, photo))"
    )
    conn.executemany(
        "insert into temp.held values (?, ?, ?)",
        [(run, photo, reason) for (run, photo), reason in held.items()],
    )
    conn.execute(
        "create temp table placed (run text, photo text, placed int, cause int, best int,"
        " primary key (run, photo))"
    )
    rows = []
    for key, found in placed.items():
        told = (said or {}).get(key)
        cause = None if told is None else photo_reason.CAUSES.index(told["cause"])
        rows.append((*key, int(found), cause, None if told is None else told["best_inliers"]))
    conn.executemany("insert into temp.placed values (?, ?, ?, ?, ?)", rows)


def _where(filters: dict) -> tuple[str, list]:
    clauses, args = [], []
    if run := filters.get("run"):
        clauses.append("p.run = ?")
        args.append(run)
    if flag := filters.get("flag"):
        clauses.append("p.flag = 'rejected'" if flag == REJECTED else "p.flag is null")
    if status := filters.get("status"):
        if status == "held":
            clauses.append(f"{_HELD} is not null")
        elif status == "attention":
            clauses.append(_ATTENTION)
        elif status == "unplaced":
            clauses.append("pl.placed = 0")
        else:
            clauses.append(f"{_STATUS} = ?")
            args.append(status)
    if q := filters.get("q"):
        clauses.append("instr(fold(p.name), ?) > 0")
        args.append(_fold(q))
    return (" where " + " and ".join(clauses) if clauses else ""), args


def goes_in(photo: dict) -> bool:
    """Whether a full pass takes the photograph (a row of `Project.photos`)."""
    return photo["flag"] != REJECTED and photo["record"].get(LEFT_OUT) != NO_CAMERA_DATA


def _attention(
    bad: str | None, held: str | None, gone: str | None = None, stray: bool = False
) -> str | None:
    """Why a person should look at a photograph: a damaged file, then one left out, then one
    held."""
    if gone is not None:
        return f"missing: was on {gone}"
    if bad is not None:
        role, _, status = bad.partition(" ")
        return f"{_FILE.get(role, role)} {_WRONG[status]}"
    if stray:
        return f"left out: {STRAY_REASON}"
    return None if held is None else f"held: {held.replace('_', ' ')}"


def _row(r: sqlite3.Row) -> dict:
    return {
        "run_id": r["run"],
        "photo_id": r["id"],
        "name": r["name"] or r["id"],
        "taken": r["taken"] or None,
        "width": r["width"],
        "height": r["height"],
        "raw": str(r["format"] or "").lower() in _RAW,
        "bytes": r["bytes"],
        "flag": r["flag"] if r["flag"] == REJECTED else None,
        "held": r["held"],
        "status": r["status"],
        "has_depth": r["depth_file"] is not None,
        "placed": None if r["placed"] is None else bool(r["placed"]),
        "attention": _attention(r["bad"], r["held"], r["gone"], bool(r["stray"])),
        **({"missing_from": r["gone"]} if r["gone"] else {}),
        **({LEFT_OUT: NO_CAMERA_DATA} if r["stray"] else {}),
    }


_SELECT = (
    "select p.run, p.id, p.name, p.taken, p.width, p.height, p.format, p.bytes, p.flag,"
    f" p.depth_file, pl.placed, {_HELD} as held, {_STATUS} as status, {_BAD} as bad,"
    f" {_GONE} as gone, {_STRAY} as stray"
)


def _counts(conn: sqlite3.Connection) -> dict:
    r = conn.execute(
        "select count(*), coalesce(sum(p.flag = 'rejected'), 0),"
        f" coalesce(sum({_HELD} is not null), 0), coalesce(sum({_DAMAGED}), 0) {_FROM}"
    ).fetchone()
    return {"all": r[0], "rejected": r[1], "held": r[2], "damaged": r[3]}


def _filtered(conn: sqlite3.Connection, filters: dict) -> dict:
    """The numbers beside the flag and attention filters, for the run and search chosen."""
    where, args = _where({k: filters.get(k) for k in ("run", "q")})
    r = conn.execute(
        "select count(*), coalesce(sum(p.flag = 'rejected'), 0), coalesce(sum(p.flag is null), 0),"
        f" coalesce(sum({_ATTENTION}), 0) {_FROM}{where}",
        args,
    ).fetchone()
    return {"all": r[0], "rejected": r[1], "picks": r[2], "attention": r[3]}


def _told(row: dict, account: tuple[dict, frozenset]) -> dict:
    """`row` with why the last full pass did not place it, or that it placed it less surely."""
    said, relaxed = account
    key = (row["run_id"], row["photo_id"])
    told = {k: v for k, v in said.get(key, {}).items() if k != "cause"}
    return row | told | ({"relaxed": True} if key in relaxed else {})


def _label(device: str | None, header: str | None, started_at: str) -> str:
    if device != "import":
        return device or "Capture"
    try:
        stamp = json.loads(header or "{}").get("captured", {}).get("from") or started_at
        day = datetime.fromisoformat(str(stamp).removesuffix("Z"))
    except (ValueError, AttributeError):
        return "Import"
    return f"Import, {day.day} {day:%b}"


def listing(
    project: Project,
    filters: dict,
    offset: int,
    limit: int,
    sort: str,
    held: dict[tuple[str, str], str],
) -> dict:
    where, args = _where(filters)
    placed = placement.placed(project)
    account = placement.account(project)
    with project.db() as conn:
        _prepare(conn, held, placed, account[0])
        total = conn.execute(f"select count(*) {_FROM}{where}", args).fetchone()[0]
        photos = conn.execute(
            f"{_SELECT} {_FROM}{where} order by {SORTS[sort]} limit ? offset ?",
            (*args, limit, offset),
        ).fetchall()
        runs = conn.execute(
            "select r.id, r.device, r.header, r.started_at, count(p.id) as photos,"
            " coalesce(sum(p.flag = 'rejected'), 0) as rejected"
            " from runs r left join photos p on p.run = r.id group by r.id order by r.rowid"
        ).fetchall()
        counts = _counts(conn)
        filtered = _filtered(conn, filters)
        unplaced = None
        if placed:
            narrowed = {k: filters.get(k) for k in ("run", "q")} | {"status": "unplaced"}
            left, left_args = _where(narrowed)
            unplaced = conn.execute(f"select count(*) {_FROM}{left}", left_args).fetchone()[0]
    return {
        "total": total,
        "counts": counts,
        "filtered": filtered,
        "unplaced": unplaced,
        "runs": [
            {
                "run_id": r["id"],
                "label": _label(r["device"], r["header"], r["started_at"]),
                "photos": r["photos"],
                "rejected": r["rejected"],
                "started_at": r["started_at"],
            }
            for r in runs
        ],
        "photos": [_told(_row(r), account) for r in photos],
    }


def one(project: Project, run_id: str, photo_id: str, held: dict) -> dict:
    """A photograph's list row, its file in the run's folder and its inventory items."""
    with project.db() as conn:
        _prepare(conn, held, placement.placed(project))
        found = conn.execute(
            f"{_SELECT}, p.record {_FROM} where p.run = ? and p.id = ?",
            (run_id, photo_id),
        ).fetchone()
        if found is None:
            raise UnknownPhotoError(f"no photograph {photo_id} in {run_id}")
        items = [i for i in inventory.items(conn, ("run", "import"), run_id) if i["id"] == photo_id]
    return {
        "row": _told(_row(found), placement.account(project)),
        "file": str(json.loads(found["record"]).get("file", "")),
        "inventory": items,
    }


# The flag


def include(project: Project, photos: Iterable[tuple[str, str]]) -> int:
    """Takes the stray mark off photographs, so the next full pass has them; returns how many had
    it. All of `photos` exist, or nothing changes."""
    named = dict.fromkeys(photos)
    with _lock(project), project.db(durable_commit=True) as conn:
        conn.execute("begin immediate")
        changed = 0
        for run, photo in named:
            found = conn.execute(
                "select record from photos where run = ? and id = ?", (run, photo)
            ).fetchone()
            if found is None:
                raise UnknownPhotoError(f"no photograph {photo} in {run}")
            record = json.loads(found["record"])
            if record.get(LEFT_OUT) != NO_CAMERA_DATA:
                continue
            conn.execute(
                "update photos set record = ? where run = ? and id = ?",
                (json.dumps(record | {LEFT_OUT: INCLUDED}), run, photo),
            )
            changed += 1
    return changed


def set_flag(
    project: Project,
    flag: str | None,
    photos: Iterable[tuple[str, str]] | None = None,
    select: dict | None = None,
    held: dict | None = None,
    most: int = 50_000,
) -> tuple[int, dict]:
    """(how many changed, the counts after). All of `photos` exist, or nothing changes."""
    with _lock(project), project.db(durable_commit=True) as conn:
        # The write lock before the first read: a transaction that reads and then writes is
        # refused at once, not after the busy timeout, when another writer got in between.
        conn.execute("begin immediate")
        _prepare(conn, held or {}, placement.placed(project))
        conn.execute("create temp table chosen (run text, photo text, primary key (run, photo))")
        if photos is not None:
            named = list(photos)
            conn.executemany("insert or ignore into temp.chosen values (?, ?)", named)
            unknown = {
                (r[0], r[1])
                for r in conn.execute(
                    "select c.run, c.photo from temp.chosen c left join photos p"
                    " on p.run = c.run and p.id = c.photo where p.id is null"
                )
            }
            if unknown:
                run, photo = next(k for k in named if k in unknown)
                raise UnknownPhotoError(f"no photograph {photo} in {run}")
        else:
            where, args = _where(select or {})
            conn.execute(
                f"insert into temp.chosen select p.run, p.id {_FROM}{where}",
                args,
            )
            if conn.execute("select count(*) from temp.chosen").fetchone()[0] > most:
                raise ValueError(f"at most {most} photographs in one call: narrow the selection")
        changed = conn.execute(
            "update photos set flag = ?1 where flag is not ?1"
            " and (run, id) in (select run, photo from temp.chosen)",
            (flag,),
        ).rowcount
        counts = _counts(conn)
    return changed, counts


def rejected_keys(project: Project) -> set[tuple[str, str]]:
    with project.db() as conn:
        rows = conn.execute("select run, id from photos where flag = 'rejected'").fetchall()
    return {(r[0], r[1]) for r in rows}


# What was deleted, for those that compare against it


def culled(project: Project, run_id: str) -> set[tuple[str, str]]:
    """(role, sha256) of the run's files the person deleted."""
    with project.db() as conn:
        rows = conn.execute(
            "select role, sha256 from inventory where scope = ? and scope_id = ?", (CULL, run_id)
        ).fetchall()
    return {(r[0], r[1]) for r in rows}


def culled_photo(project: Project, run_id: str, sha256: str) -> str | None:
    """The id of the run's deleted photograph with these bytes."""
    with project.db() as conn:
        row = conn.execute(
            "select item_id from inventory where scope = ? and scope_id = ? and role = 'image'"
            " and sha256 = ?",
            (CULL, run_id, sha256),
        ).fetchone()
    return row[0] if row else None


def highest_culled_index(project: Project, run_id: str) -> int:
    """A deleted photograph's number is not given to another: its batch can come back."""
    with project.db() as conn:
        rows = conn.execute(
            "select item_id from inventory where scope = ? and scope_id = ?", (CULL, run_id)
        ).fetchall()
    numbers = (PurePosixPath(r[0]).stem for r in rows)
    return max((int(n) for n in numbers if n.isdigit()), default=0)


# The trash


def _trash(project: Project) -> Path:
    return project.path / ".trash" / "photos"


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _save(folder: Path, batch: dict) -> None:
    path = folder / "batch.json"
    atomic_write(path, json.dumps(batch).encode())
    flush(path)
    flush(folder)


def _new_folder(project: Project) -> Path:
    root = _trash(project)
    root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    number = 1
    while True:
        folder = root / (stamp if number == 1 else f"{stamp}-{number}")
        try:
            folder.mkdir()
        except FileExistsError:
            number += 1
            continue
        for made in (root, root.parent, project.path):
            flush(made)
        return folder


def _folder_of(project: Project, batch_id: str) -> Path:
    try:
        name = safe_name(batch_id, what="batch id")
    except UnsafeNameError:
        raise UnknownPhotoError("no such batch") from None
    folder = _trash(project) / name
    if not (folder / "batch.json").is_file():
        raise UnknownPhotoError(f"no batch {name} in the trash")
    return folder


def _load(folder: Path) -> dict:
    return json.loads((folder / "batch.json").read_bytes())


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _move(moves: Iterable[tuple[Path, Path]]) -> None:
    """Rename each that is still there; one already moved is left where it is."""
    folders: set[Path] = set()
    for source, target in moves:
        if not source.is_file():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.replace(source, target)
        except FileNotFoundError:  # another process finishing the same batch
            continue
        folders |= {source.parent, target.parent}
    for folder in folders:
        flush(folder)


def _in_batch(project: Project, folder: Path, there: str, write: bool = False) -> Path:
    """A batch's file, in the trash of the location its original is in; checked to be inside
    the batch's folder there."""
    kind = kind_of(f".trash/photos/{folder.name}/{there}")
    project.layout.require(kind, write)
    return resolve_within(project.layout.root(kind) / ".trash" / "photos" / folder.name, there)


def _placed(project: Project, folder: Path, files: Iterable):
    """(path in the project, path in the batch) of every listed file, each checked to be inside.
    Cached files whose disk is not there stay where they are: they are made again."""
    caches = project.layout.available("caches", write=True)
    for here, there in files:
        if kind_of(here) == "caches" and not caches:
            continue
        yield project.layout.file(here, write=True), _in_batch(project, folder, there, write=True)


def _require(project: Project, batch: dict) -> None:
    """Refuses before a row changes when the batch's photographs cannot be seen."""
    listed = [*batch["photos"], batch["other"]]
    if any(kind_of(here) == "originals" for e in listed for here, _ in e["files"]):
        project.layout.require("originals", write=True)


def _batch_trees(project: Project, folder: Path) -> list[Path]:
    """The batch's folder, and those of its files kept in other locations."""
    apart = dict.fromkeys(project.layout.external().values())
    return [folder, *(root / ".trash" / "photos" / folder.name for root in apart)]


def _cache_files(project: Project, run_id: str) -> dict[str, list[Path]]:
    """A run's renditions and thumbnails by the stem of the photograph they were made from."""
    found: dict[str, list[Path]] = {}
    if not project.layout.available("caches", write=True):
        return found
    renditions = project.layout.where("recce/renditions")
    made = [p / run_id for p in renditions.iterdir()] if renditions.is_dir() else []
    for folder in made:
        for path in folder.glob("*.jpg"):
            found.setdefault(path.stem, []).append(path)
    for path in project.layout.where(f"recce/thumbs/{run_id}").glob("*.jpg"):
        found.setdefault(path.stem.split("-")[0].split("_")[0], []).append(path)
    return found


def _entry(
    project: Project,
    row: dict,
    prior: dict | None,
    items: list[dict],
    cache: dict[str, list[Path]],
) -> dict:
    run, photo_id = row["run"], row["id"]
    safe_name(run, what="run id")
    record = json.loads(row["record"])
    files, size = [], 0
    named = (record.get("file"), row["depth_file"], row["confidence_file"])
    # A file on a forgotten disk is listed all the same: brought back, it is wanted here.
    forgot = any(str(i.get("reason") or "").startswith("was on ") for i in items)
    for relative in filter(None, named):
        path = project.stored(run, relative)
        if path is None or not (path.is_file() or forgot):
            continue
        files.append([f"runs/{run}/{relative}", f"{run}/{relative}"])
        size += _size(path)
    for path in cache.get(PurePosixPath(photo_id).stem, []):
        here = project.layout.logical(path)
        parts = PurePosixPath(here).parts
        kept = (
            f"{run}/thumbs/{path.name}"
            if parts[1] == "thumbs"
            else f"{run}/renditions/{parts[2]}/{path.name}"
        )
        files.append([here, kept])
        size += _size(path)
    return {
        "run": run,
        "id": photo_id,
        "row": row,
        "prior": prior,
        "inventory": items,
        "files": files,
        "bytes": size,
    }


def _insert(conn: sqlite3.Connection, table: str, columns: tuple[str, ...], row: dict) -> None:
    marks = ", ".join("?" * len(columns))
    conn.execute(
        f"insert or replace into {table} ({', '.join(columns)}) values ({marks})",  # noqa: S608
        [row.get(c) for c in columns],
    )


def delete_rejected(project: Project, run_id: str | None = None) -> dict | None:
    """Every rejected photograph to the trash as one batch; None when there is none."""
    with _lock(project):
        sql, args = "select * from photos where flag = 'rejected'", []
        if run_id is not None:
            sql, args = sql + " and run = ?", [run_id]
        with project.db() as conn:
            rows = [dict(r) for r in conn.execute(sql + " order by run, idx", args)]
        return _delete(project, rows, None) if rows else None


def delete_run(project: Project, run_id: str) -> dict:
    """A whole run to the trash as one batch: its photographs, its records and its folder."""
    with _lock(project):
        with project.db() as conn:
            rows = [
                dict(r)
                for r in conn.execute("select * from photos where run = ? order by idx", (run_id,))
            ]
        return _delete(project, rows, run_id)


def _delete(project: Project, rows: list[dict], whole_run: str | None) -> dict:
    project.layout.require("originals", write=True)
    wanted = {(r["run"], r["id"]) for r in rows}
    run_ids = sorted({r["run"] for r in rows} | ({whole_run} if whole_run else set()))
    runs, priors, items = {}, {}, {}
    extra_items: list[dict] = []
    with project.db() as conn:
        for run in run_ids:
            runs[run] = dict(conn.execute("select * from runs where id = ?", (run,)).fetchone())
            for p in conn.execute("select * from priors where run = ?", (run,)):
                priors[run, p["photo"]] = dict(p)
            for i in conn.execute(
                "select * from inventory where scope_id = ? and scope in ('run', 'import')", (run,)
            ):
                key = (run, i["item_id"])
                if key in wanted:
                    items.setdefault(key, []).append(dict(i))
                elif run == whole_run:
                    extra_items.append(dict(i))
    caches = {run: _cache_files(project, run) for run in run_ids}
    entries = [
        _entry(
            project,
            r,
            priors.get((r["run"], r["id"])),
            items.get((r["run"], r["id"]), []),
            caches[r["run"]],
        )
        for r in rows
    ]
    others = []
    if whole_run is not None:
        run_folder = f"runs/{safe_name(whole_run, what='run id')}"
        listed = {here for e in entries for here, _ in e["files"]}
        found = dict(project.layout.walk(run_folder, kinds=("originals",)))
        for here in sorted(found, key=PurePosixPath):
            if here not in listed:
                there = f"{whole_run}/{PurePosixPath(here).relative_to(run_folder)}"
                others.append([here, there])
    folder = _new_folder(project)
    batch = {
        "id": folder.name,
        "at": _now(),
        "state": "deleting",
        "run_removed": whole_run,
        "runs": runs,
        "photos": entries,
        "other": {"files": others, "inventory": extra_items},
        "bytes": sum(e["bytes"] for e in entries)
        + sum(_size(project.layout.where(here)) for here, _ in others),
    }
    _save(folder, batch)
    _finish_delete(project, folder, batch)
    return batch


def _trashed_edge(project: Project, folder: Path, entry: dict, record: dict) -> str | None:
    """The edge hash of a deleted photograph, read where the trash now holds it."""
    original = f"runs/{entry['run']}/{record.get('file')}"
    there = next((there for here, there in entry["files"] if here == original), None)
    try:
        if there is None:
            return None
        return imported.edge_sha256(_in_batch(project, folder, there))
    except UnsafeNameError:
        return None


def _finish_delete(project: Project, folder: Path, batch: dict) -> None:
    entries, other = batch["photos"], batch["other"]
    _require(project, batch)
    _move(_placed(project, folder, [f for e in (*entries, other) for f in e["files"]]))
    whole_run = batch["run_removed"]
    with project.db(durable_commit=True) as conn:
        for entry in entries:
            run, photo_id = entry["run"], entry["id"]
            done = conn.execute(
                "delete from photos where run = ? and id = ? and sha256 = ?",
                (run, photo_id, entry["row"]["sha256"]),
            )
            if not done.rowcount:
                continue
            conn.execute("delete from priors where run = ? and photo = ?", (run, photo_id))
            conn.execute(
                "delete from inventory where scope_id = ? and item_id = ?"
                " and scope in ('run', 'import')",
                (run, photo_id),
            )
            record = json.loads(entry["row"]["record"])
            imported.note_deleted(
                conn,
                entry["row"]["sha256"],
                entry["row"].get("name"),
                entry["row"].get("bytes"),
                _trashed_edge(project, folder, entry, record),
            )
            hashes = {"image": entry["row"]["sha256"]} | {
                role: record.get(f"{role}_sha256")
                for role in ("depth", "confidence")
                if entry["row"][f"{role}_file"]
            }
            inventory.put(
                conn,
                CULL,
                run,
                [
                    inventory.row(photo_id, role, "dropped", sha, reason=DELETED_REASON)
                    for role, sha in hashes.items()
                ],
            )
        if whole_run is not None:
            conn.execute(
                "delete from inventory where scope_id = ? and scope in ('run', 'import')",
                (whole_run,),
            )
            conn.execute(
                "delete from runs where id = ? and not exists (select 1 from photos where run = ?)",
                (whole_run, whole_run),
            )
    for run in batch["runs"]:
        if run != whole_run:
            project.write_images_json(run)
    if whole_run is not None:
        for emptied in dict.fromkeys(
            (project.run_dir(whole_run), project.originals_dir(whole_run))
        ):
            _remove_empty(emptied)
    batch["state"] = "done"
    _save(folder, batch)


def _remove_empty(folder: Path) -> None:
    if not folder.is_dir():
        return
    for path in [*sorted(folder.rglob("*"), reverse=True), folder]:
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()


def batches(project: Project) -> list[dict]:
    """The batches in the trash, newest first."""
    out = []
    for listing_file in _trash(project).glob("*/batch.json"):
        try:
            batch = _load(listing_file.parent)
            out.append(
                {
                    "id": listing_file.parent.name,
                    "at": batch["at"],
                    "photos": len(batch["photos"]),
                    "bytes": batch["bytes"],
                }
            )
        except (OSError, ValueError, KeyError, TypeError):
            log.warning("%s: a trash listing cannot be read", project.id, exc_info=True)
    return sorted(out, key=lambda b: (b["at"], b["id"]), reverse=True)


def restore(project: Project, batch_id: str) -> dict:
    """A batch's photographs back, flagged rejected. One whose bytes the project holds again
    stays in the trash and is counted as skipped."""
    with _lock(project):
        folder = _folder_of(project, batch_id)
        batch = _load(folder)
        _require(project, batch)
        if batch["state"] != "done":
            _finish(project, folder, batch)
            batch = _load(folder) if (folder / "batch.json").is_file() else None
            if batch is None:
                raise UnknownPhotoError(f"no batch {batch_id} in the trash")
        known = project.known_hashes()
        coming, staying = [], []
        for entry in batch["photos"]:
            (staying if entry["row"]["sha256"] in known else coming).append(entry)
        _number(project, coming)
        batch["state"] = "restoring"
        batch["coming"] = [e["id"] for e in coming]
        batch["photos"] = coming + staying
        _save(folder, batch)
        _finish_restore(project, folder, batch)
    return {"restored": len(coming), "skipped": len(staying)}


def _number(project: Project, entries: list[dict]) -> None:
    """Where each returning photograph goes: under its own name, or a free one when another
    photograph has that now."""
    taken: dict[str, set[int]] = {}
    for entry in entries:
        run, row = entry["run"], entry["row"]
        if run not in taken:
            taken[run] = {idx for idx, _, _ in project.photo_keys(run)}
        idx = row["idx"]
        names = [here for here, _ in entry["files"] if here.startswith("runs/")]
        if idx in taken[run] or any(project.layout.where(n).exists() for n in names):
            idx = max(taken[run] | {highest_culled_index(project, run)}, default=0) + 1
        taken[run].add(idx)
        suffix = PurePosixPath(entry["id"]).suffix
        entry["as"] = {"idx": idx, "id": entry["id"] if idx == row["idx"] else f"{idx:06d}{suffix}"}


def _returning(entry: dict) -> tuple[dict, list[tuple[str, str]]]:
    """A returning photograph's catalog row and its files as (path in the project, path in the
    batch). Under a new name its caches are not brought back: they are made again."""
    row = dict(entry["row"], flag=REJECTED)
    if entry["as"]["id"] == entry["id"]:
        return row, [(here, there) for here, there in entry["files"]]
    stem = f"{entry['as']['idx']:06d}"
    record = json.loads(row["record"])
    record["index"] = entry["as"]["idx"]
    moves = []
    for here, there in entry["files"]:
        if not here.startswith("runs/"):
            continue
        old = PurePosixPath(here)
        moves.append(((old.parent / f"{stem}{old.suffix}").as_posix(), there))
    for key, column in (("file", None), ("depth", "depth_file"), ("confidence", "confidence_file")):
        if record.get(key):
            old = PurePosixPath(record[key])
            record[key] = (old.parent / f"{stem}{old.suffix}").as_posix()
            if column:
                row[column] = record[key]
    row.update(id=entry["as"]["id"], idx=entry["as"]["idx"], record=json.dumps(record))
    return row, moves


def _insert_returned(
    conn: sqlite3.Connection, batch: dict, returning: list[tuple], back_run: bool
) -> None:
    for entry, row, _ in returning:
        _insert(conn, "photos", _PHOTO_COLUMNS, row)
        if entry["prior"]:
            _insert(conn, "priors", _PRIOR_COLUMNS, {**entry["prior"], "photo": row["id"]})
        conn.execute(
            "delete from inventory where scope = ? and scope_id = ? and item_id = ?",
            (CULL, entry["run"], entry["id"]),
        )
        for item in entry["inventory"]:
            _insert(conn, "inventory", _ITEM_COLUMNS, {**item, "item_id": row["id"]})
    if back_run:
        for item in batch["other"]["inventory"]:
            _insert(conn, "inventory", _ITEM_COLUMNS, item)


def _finish_restore(project: Project, folder: Path, batch: dict) -> None:
    count = len(batch["coming"])
    coming, staying = batch["photos"][:count], batch["photos"][count:]
    removed = batch["run_removed"]
    back_run = removed is not None and bool(coming or not staying)
    returning = [(entry, *_returning(entry)) for entry in coming]
    moves = [m for _, _, files in returning for m in files]
    moves += batch["other"]["files"] if back_run else []
    needed = {e["run"] for e in coming} | ({removed} if back_run else set())
    _require(project, batch)
    for run in needed:
        (project.originals_dir(run) / "images").mkdir(parents=True, exist_ok=True)
        project.run_dir(run).mkdir(parents=True, exist_ok=True)
    _move((kept, here) for here, kept in _placed(project, folder, moves))
    with project.db(durable_commit=True) as conn:
        for run in needed:
            if not conn.execute("select 1 from runs where id = ?", (run,)).fetchone():
                _insert(conn, "runs", _RUN_COLUMNS, batch["runs"][run])
        _insert_returned(conn, batch, returning, back_run)
    for run in needed:
        project.write_images_json(run)
    forgotten.recheck(project, {(row["run"], row["id"]) for _, row, _ in returning})
    if not staying:
        for emptied in _batch_trees(project, folder):
            shutil.rmtree(emptied, ignore_errors=True)
        return
    batch.update(state="done", photos=staying, bytes=sum(e["bytes"] for e in staying))
    batch.pop("coming")
    if back_run:
        batch.update(run_removed=None, other={"files": [], "inventory": []})
    _save(folder, batch)


def _kinds_of(folder: Path) -> set[str]:
    """Where a batch's files are, as far as its listing can be read."""
    try:
        batch = _load(folder)
        listed = [*batch["photos"], batch["other"]]
        return {kind_of(here) for entry in listed for here, _ in entry["files"]}
    except (OSError, ValueError, KeyError, TypeError):
        return set()


def purge(project: Project, batch_id: str) -> int:
    """Remove a batch for good; the bytes of disk it freed."""
    with _lock(project):
        folder = _folder_of(project, batch_id)
        for kind in _kinds_of(folder):
            project.layout.require(kind, write=True)
        trees = [t for t in _batch_trees(project, folder) if t.is_dir()]
        freed = sum(
            _size(p) for t in trees for p in t.rglob("*") if p.is_file() and not p.is_symlink()
        )
        for tree in reversed(trees):  # the listing last
            shutil.rmtree(tree)
    return freed


def _finish(project: Project, folder: Path, batch: dict) -> None:
    if batch["state"] == "deleting":
        _finish_delete(project, folder, batch)
    elif batch["state"] == "restoring":
        _finish_restore(project, folder, batch)


def gather_set_aside(project: Project) -> bool:
    """A file set aside (`runs/<run>/unreadable/`) that a move left in the project's own folder,
    taken to where the photographs are: it may be the only copy. False when the disk is away."""
    if project.layout.location("originals") is None:
        return True
    found = [p for p in project.path.glob("runs/*/unreadable/*") if p.is_file()]
    if found and not project.layout.available("originals", write=True):
        return False
    done = True
    for path in found:
        try:
            _gather(project, path)
        except OSError:  # a full or unwritable disk: the project opens, the file stays
            log.warning("%s cannot be taken to the photographs", path, exc_info=True)
            done = False
    return done


def _gather(project: Project, path: Path) -> None:
    run = path.parent.parent.name
    there = project.originals_dir(run) / "unreadable" / path.name
    differs = there.exists() and not filecmp.cmp(path, there, shallow=False)
    if differs:
        there = there.with_name(f"{path.stem}-{sha256_file(path)[:8]}{path.suffix}")
    if not there.exists():
        there.parent.mkdir(parents=True, exist_ok=True)
        part = there.with_name(there.name + ".part")
        shutil.copy2(path, part)
        flush(part)
        os.replace(part, there)
        flush(there.parent)
    if not filecmp.cmp(path, there, shallow=False):
        log.warning("%s differs from %s: both are kept", path, there)
        return
    if differs:
        _list_set_aside(project, run, there, path.name)
    path.unlink()


def _list_set_aside(project: Project, run: str, path: Path, name: str) -> None:
    relative = f"unreadable/{path.name}"
    with project.db(durable_commit=True) as conn:
        conn.execute("delete from set_aside where run_id = ? and file = ?", (run, relative))
        conn.execute(
            "insert into set_aside (run_id, file, name, sha256, bytes, reason, owner, at)"
            " values (?, ?, ?, ?, ?, ?, ?, ?)",
            (run, relative, name, sha256_file(path), path.stat().st_size,
             "another file of this name was already set aside", None, now_iso()),
        )  # fmt: skip


def repair(project: Project) -> bool:
    """Finish every move that was cut off; False when one has to wait for a disk."""
    done = gather_set_aside(project)
    with _lock(project):
        for listing_file in sorted(_trash(project).glob("*/batch.json")):
            folder = listing_file.parent
            try:
                _finish(project, folder, _load(folder))
            except LocationError as exc:
                log.warning("%s: a trash batch waits: %s", project.id, exc)
                done = False
            except Exception:  # one bad batch must not stop the project opening
                log.exception("%s: the trash batch %s is left unfinished", project.id, folder.name)
    return done
