"""What arrived whole and what did not, per run and per job (RFC-0022 sections 1 to 3): the one
table in a project's catalog, the check of what a phone says it made against what is held, and
the check of the files at rest.

A file is an item: an id, a role, its bytes and its sha256, with one status. `unverified` is a
file held whose sender declared no hash.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, datetime

from recon import side_by_side
from recon.capture_set import sha256_file

SCHEMA = """
create table if not exists inventory (
  scope text not null, scope_id text not null, item_id text not null, role text not null,
  bytes integer, sha256 text, source_sha256 text, source_frame integer,
  status text not null, reason text,
  at text not null,
  primary key (scope, scope_id, item_id, role)
);
create index if not exists inventory_of on inventory (scope_id);
create table if not exists set_aside (
  id integer primary key, run_id text not null, file text not null, name text not null,
  sha256 text not null, bytes integer not null, reason text not null, owner text,
  at text not null
);
create index if not exists inventory_item on inventory (scope_id, item_id, role);
"""

SCOPES = ("run", "import", "job", "cull")
# The statuses of a file the receiver holds.
HELD = ("verified", "duplicate", "unverified")
_ARRIVED = (*HELD, "mismatch", "rejected")
_COUNTED = ("rejected", "omitted", "missing", "mismatch", "dropped", "unverified")
_COLUMNS = (
    "item_id", "role", "bytes", "sha256", "source_sha256", "source_frame", "status", "reason",
)  # fmt: skip


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def scope_of(header: dict) -> str:
    """A run's scope: one made by an import or an upload records it as such."""
    return "import" if "import" in header else "run"


def row(item_id: str, role: str, status: str, sha256: str | None = None, **more) -> dict:
    return {"item_id": item_id, "role": role, "status": status, "sha256": sha256, **more}


def put(conn: sqlite3.Connection, scope: str, scope_id: str, rows: Iterable[dict]) -> None:
    at = _now()
    conn.executemany(
        "insert or replace into inventory (scope, scope_id, item_id, role, bytes, sha256,"
        " source_sha256, source_frame, status, reason, at)"
        " values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [(scope, scope_id, *(r.get(c) for c in _COLUMNS), at) for r in rows],
    )


def _free_id(conn: sqlite3.Connection, scope_id: str, entry: dict) -> str:
    """The entry's id, or one beside it when a held file already has it: what was refused never
    writes over what is stored."""
    found = conn.execute(
        "select status, sha256 from inventory where scope_id = ? and item_id = ? and role = ?",
        (scope_id, entry["item_id"], entry["role"]),
    ).fetchone()
    if found is None or found["status"] not in HELD:
        return entry["item_id"]
    return f"{entry['item_id']}#{(entry['sha256'] or entry['status'])[:8]}"


def add(conn: sqlite3.Connection, scope: str, scope_id: str, rows: Iterable[dict]) -> None:
    """As `put`, for items that are not held."""
    for entry in rows:
        put(conn, scope, scope_id, [{**entry, "item_id": _free_id(conn, scope_id, entry)}])


def settle(conn: sqlite3.Connection, scope_id: str, stored: Iterable[dict]) -> None:
    """A file has arrived: what was on record as not there for it goes."""
    for entry in stored:
        conn.execute(
            "delete from inventory where scope_id = ? and role = ?"
            " and status in ('missing', 'mismatch', 'rejected', 'dropped')"
            " and (sha256 = ? or (item_id = ? and scope != 'cull'))",
            (scope_id, entry["role"], entry["sha256"], entry["item_id"]),
        )


def items(conn: sqlite3.Connection, scopes: tuple[str, ...], scope_id: str) -> list[dict]:
    marks = ", ".join("?" * len(scopes))
    found = conn.execute(
        f"select * from inventory where scope_id = ? and scope in ({marks})"  # noqa: S608
        " order by item_id, rowid",
        (scope_id, *scopes),
    ).fetchall()
    out = []
    for r in found:
        entry = {
            "id": r["item_id"],
            "role": r["role"],
            "bytes": r["bytes"],
            "sha256": r["sha256"],
            "status": r["status"],
            "at": r["at"],
        }
        kept = ("source_sha256", "source_frame", "reason")
        entry |= {k: r[k] for k in kept if r[k] is not None}
        out.append(entry)
    return out


def counts(found: list[dict]) -> dict:
    by = Counter(i["status"] for i in found)
    return {
        "declared": len(found),
        "received": sum(by[s] for s in _ARRIVED),
        "verified": by["verified"] + by["duplicate"],
        **{status: by[status] for status in _COUNTED},
    }


# The files of a stored photograph


def photo_files(photo: dict) -> Iterator[tuple[str, str, str | None]]:
    """(role, path in the run's folder, the sha256 on record) of a photograph's files. A map
    stored before maps were hashed has none."""
    record = photo["record"]
    yield "image", record["file"], photo["sha256"]
    for role in ("depth", "confidence"):
        if relative := photo[f"{role}_file"]:
            yield role, relative, record.get(f"{role}_sha256")


def video_files(project) -> Iterator[dict]:
    """The videos the project holds, as the runs that keep them say: {"run", "id", "file",
    "sha256"}."""
    with project.db() as conn:
        headers = conn.execute("select id, header from runs order by rowid").fetchall()
    for run, header in headers:
        video = json.loads(header or "{}").get("video")
        if isinstance(video, dict) and video.get("file") and video.get("sha256"):
            yield {
                "run": run,
                "id": video["file"],
                "file": video["file"],
                "sha256": video["sha256"],
            }


def _count(result: dict, where: dict, expected: str | None, there: bool, got: str | None) -> None:
    """One file as it was read, into the verdict of `verify_files`."""
    if there and expected is None:
        result["unhashed"] += 1
        return
    result["checked"] += 1
    if got is None:
        result["missing"].append(where)
    elif got != expected:
        result["mismatch"].append({**where, "expected": expected, "got": got})
    else:
        result["ok"] += 1


def verify_files(
    project,
    progress: Callable[[int, int], None] | None = None,
    photos: list[dict] | None = None,
) -> dict:
    """Every stored original, depth map and confidence map against the catalog's hash; without
    `photos`, the videos too.

    `progress(done, photographs)` is called after each photograph; it may raise to stop."""
    videos = list(video_files(project)) if photos is None else []
    photos = project.photos() if photos is None else photos
    result: dict = {"checked": 0, "ok": 0, "mismatch": [], "missing": [], "unhashed": 0}

    def read(where: dict, relative: str, expected: str | None) -> tuple:
        path = project.stored(where["run"], relative)
        there = path is not None and path.is_file()
        hashed = there and expected is not None
        return where, expected, there, sha256_file(path) if hashed else None

    def read_photo(photo: dict) -> list[tuple]:
        return [
            read({"run": photo["run"], "id": photo["id"], "role": role}, relative, expected)
            for role, relative, expected in photo_files(photo)
        ]

    done = 0

    def take(photo: dict, found: list[tuple]) -> None:
        nonlocal done
        for one in found:
            _count(result, *one)
        done += 1
        if progress is not None:
            progress(done, len(photos))

    side_by_side.in_order(photos, read_photo, take, side_by_side.how_many(), threading.Event())
    for video in videos:
        where = {"run": video["run"], "id": video["id"], "role": "video"}
        _count(result, *read(where, video["file"], video["sha256"]))
    return result


def mark_gone(project, places: list[tuple], reason: str) -> None:
    """The files at `places`, (run, id, role, sha256), are missing for the `reason` given; what
    each was before is kept for when it is whole again."""
    with project.db(durable_commit=True) as conn:
        headers = dict(conn.execute("select id, header from runs").fetchall())
        for run, item_id, role, sha in places:
            done = conn.execute(
                "update inventory set was = case when status in ('missing', 'mismatch')"
                " then was else status end, status = 'missing', reason = ?, at = ?"
                " where scope != 'job' and scope_id = ? and item_id = ? and role = ?",
                (reason, _now(), run, item_id, role),
            )
            if done.rowcount == 0:
                scope = "import" if '"import"' in (headers.get(run) or "") else "run"
                put(conn, scope, run, [row(item_id, role, "missing", sha, reason=reason)])


def mark_damaged(project, places: list[tuple], reason: str) -> None:
    """The files at `places`, (run, id, role, sha256), are not what was recorded of them."""
    with project.db(durable_commit=True) as conn:
        headers = dict(conn.execute("select id, header from runs").fetchall())
        for run, item_id, role, sha in places:
            done = conn.execute(
                "update inventory set was = case when status in ('missing', 'mismatch')"
                " then was else status end, status = 'mismatch', reason = ?, at = ?"
                " where scope != 'job' and scope_id = ? and item_id = ? and role = ?",
                (reason, _now(), run, item_id, role),
            )
            if done.rowcount == 0:
                scope = "import" if '"import"' in (headers.get(run) or "") else "run"
                put(conn, scope, run, [row(item_id, role, "mismatch", sha, reason=reason)])


def gone(project, prefix: str) -> dict[tuple[str, str, str], str]:
    """(run, id, role) of the files missing since a folder was forgotten: the folder."""
    with project.db() as conn:
        found = conn.execute(
            "select scope_id, item_id, role, reason from inventory where status = 'missing'"
            " and substr(reason, 1, ?) = ?",
            (len(prefix), prefix),
        ).fetchall()
    return {(r[0], r[1], r[2]): r[3][len(prefix) :] for r in found}


def gone_of(project, reason: str) -> set[tuple[str, str, str]]:
    with project.db() as conn:
        found = conn.execute(
            "select scope_id, item_id, role from inventory where status = 'missing' and reason = ?",
            (reason,),
        )
        return {tuple(r) for r in found.fetchall()}


def found_again(project, reason: str) -> None:
    """Those missing for `reason` whose files are there again are as they were."""
    wanted = gone_of(project, reason)

    def whole(run: str, relative: str, sha: str | None) -> bool:
        path = project.stored(run, relative)
        return path is not None and path.is_file() and (sha is None or sha256_file(path) == sha)

    there = {
        (photo["run"], photo["id"], role)
        for photo in project.photos()
        for role, relative, sha in photo_files(photo)
        if (photo["run"], photo["id"], role) in wanted and whole(photo["run"], relative, sha)
    } | {
        (video["run"], video["id"], "video")
        for video in video_files(project)
        if (video["run"], video["id"], "video") in wanted
        and whole(video["run"], video["file"], video["sha256"])
    }
    with project.db(durable_commit=True) as conn:
        conn.executemany(
            "update inventory set status = coalesce(was, 'verified'), was = null, reason = null"
            " where scope_id = ? and item_id = ? and role = ? and status = 'missing'"
            " and reason = ?",
            [(*key, reason) for key in there],
        )


def present(project, keys: set[tuple[str, str, str]]) -> None:
    """(run, id, role) whose files are there again are as they were before they were missed."""
    with project.db(durable_commit=True) as conn:
        conn.executemany(
            "update inventory set status = coalesce(was, 'verified'), was = null, reason = null"
            " where scope_id = ? and item_id = ? and role = ? and status = 'missing'"
            " and reason like 'was on %'",
            list(keys),
        )


def record_verification(project, result: dict) -> None:
    """The verdict of `verify_files`, in each run's inventory."""
    bad = {(e["run"], e["id"], e["role"]): ("missing", None) for e in result["missing"]}
    for e in result["mismatch"]:
        bad[e["run"], e["id"], e["role"]] = ("mismatch", f"the file on disk hashes to {e['got']}")
    hashes = {
        (p["run"], p["id"], role): sha for p in project.photos() for role, _, sha in photo_files(p)
    } | {(v["run"], v["id"], "video"): v["sha256"] for v in video_files(project)}
    with project.db() as conn:
        headers = dict(conn.execute("select id, header from runs").fetchall())
        # What a check before this one found wrong and is whole again.
        for r in conn.execute(
            "select scope_id, item_id, role from inventory where scope != 'job'"
            " and status in ('mismatch', 'missing')"
        ).fetchall():
            key = (r["scope_id"], r["item_id"], r["role"])
            if key in hashes and key not in bad:
                conn.execute(
                    "update inventory set status = coalesce(was, 'verified'), reason = null,"
                    " was = null, at = ? where scope_id = ? and item_id = ? and role = ?",
                    (_now(), *key),
                )
        for (run, item_id, role), (status, reason) in bad.items():
            done = conn.execute(
                # What it was before it was found damaged: a repair gives it no better standing.
                "update inventory set was = case when status in ('missing', 'mismatch')"
                # A check knows less than what made it missing: that reason stays.
                " then was else status end, status = ?, reason = case when ? = 'missing'"
                " and reason like 'was on %' then reason else ? end, at = ?"
                " where scope_id = ? and item_id = ? and role = ?",
                (status, status, reason, _now(), run, item_id, role),
            )
            if done.rowcount == 0:
                scope = "import" if '"import"' in (headers.get(run) or "") else "run"
                entry = row(item_id, role, status, hashes[run, item_id, role], reason=reason)
                put(conn, scope, run, [entry])


# The phone's ledger against what is held

_INDEX = re.compile(r"(\d{1,9})(?:\.[A-Za-z0-9]+)?")


def _held_files(project, run_id: str) -> tuple[dict, dict]:
    """By (role, sha256) the photographs holding it, and by (photograph or index, role) the
    sha256 held there."""
    by_hash: dict[tuple[str, str], list[str]] = {}
    by_name: dict[tuple[str | int, str], str] = {}
    for photo in project.photos(run_id):
        for role, relative, sha in photo_files(photo):
            if sha is None:
                path = project.stored(run_id, relative)
                if path is None or not path.is_file():
                    continue
                sha = sha256_file(path)
            by_hash.setdefault((role, sha), []).append(photo["id"])
            by_name[photo["id"], role] = by_name[photo["idx"], role] = sha
    return by_hash, by_name


def _held_as(by_name: dict, item_id: str, role: str) -> str | None:
    if found := by_name.get((item_id, role)):
        return found
    number = _INDEX.fullmatch(item_id)
    return by_name.get((int(number[1]), role)) if number else None


def reconcile(project, run_id: str, ledger: list[dict]) -> dict:
    """What became of each item the sender declares (RFC-0022 section 2). `items` in the
    ledger's order; `missing`, `mismatch` and `unexpected` as `{id, role}`."""
    by_hash, by_name = _held_files(project, run_id)
    with project.db() as conn:
        recorded = items(conn, ("run", "import"), run_id)
        deleted = {(i["role"], i["sha256"]): i for i in items(conn, ("cull",), run_id)}
    refused = {(i["role"], i["sha256"]): i for i in recorded if i["status"] == "rejected"}
    damaged = {(i["role"], i["sha256"]) for i in recorded if i["status"] == "mismatch"}
    seen: Counter = Counter()
    out: dict = {"items": [], "missing": [], "mismatch": [], "unexpected": []}
    for item in ledger:
        role, sha = item["role"], item.get("sha256")
        key, reason = (role, sha), None
        if key in by_hash:
            seen[key] += 1
            status = "verified" if seen[key] <= len(by_hash[key]) else "duplicate"
        elif key in deleted:  # not asked for again: the person removed it
            status, reason = "dropped", deleted[key].get("reason")
        elif item.get("status"):
            status, reason = item["status"], item.get("reason")
        elif key in refused:
            status, reason = "rejected", refused[key].get("reason")
        elif key in damaged or _held_as(by_name, item["id"], role) not in (None, sha):
            status = "mismatch"
        else:
            status = "missing"
        answer = {"id": item["id"], "role": role, "status": status}
        out["items"].append(answer | ({"reason": reason} if reason else {}))
        if status in ("missing", "mismatch"):
            out[status].append({"id": item["id"], "role": role})
    declared = {(item["role"], item.get("sha256")) for item in ledger}
    out["unexpected"] = [
        {"id": photo_id, "role": role}
        for (role, sha), holders in by_hash.items()
        if (role, sha) not in declared
        for photo_id in holders
    ]
    return out


def record_ledger(project, run_id: str, scope: str, ledger: list[dict], found: dict) -> None:
    """A reconciliation in the run's inventory: held files the ledger vouched for are verified,
    and what is not held is listed under the sender's own id."""
    with project.db() as conn:
        conn.execute(
            "delete from inventory where scope_id = ? and status in ('missing', 'dropped')"
            " and scope != 'cull'",
            (run_id,),
        )
        for item, answer in zip(ledger, found["items"], strict=True):
            status = answer["status"]
            if status in ("verified", "duplicate"):
                conn.execute(
                    "update inventory set status = 'verified' where scope_id = ? and role = ?"
                    " and sha256 = ? and status = 'unverified'",
                    (run_id, item["role"], item["sha256"]),
                )
                continue
            on_record = conn.execute(
                "select 1 from inventory where scope_id = ? and role = ? and sha256 = ?"
                " and status = ?",
                (run_id, item["role"], item.get("sha256"), status),
            ).fetchone()
            if on_record:
                continue
            entry = row(
                item["id"],
                item["role"],
                status,
                item.get("sha256"),
                bytes=item.get("bytes"),
                reason=answer.get("reason"),
            )
            add(conn, scope, run_id, [entry])
