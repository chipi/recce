"""What an import is to do, on disk from before its sender hears that the files are held, and
what has become of each file of it.

A record lies in its project at `recce/imports/<id>.json` and goes when every file it names is
stored or set aside. One that says `importing` while no thread works on it is what a quit or a
crash left: it is finished from its staged copies at the next start. One that says `stopped`,
`failed` or `incomplete` waits for "Finish importing", or to be put aside.

`account` is the one answer to where a staged file is, read from the disk and the catalog and
from nothing the import said along the way. Staging is removed only when it says every file of
the record is stored, set aside or deleted by a person.

A catalog is imported into by one Studio at a time: `Locks` holds a lock file in it.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
from collections.abc import Callable
from pathlib import Path
from typing import IO

from recon.capture_set import sha256_file
from recon.project import Project, ProjectStore, imported, inventory
from recon.project.moves import durable_write
from recon.project.store import flush, now_iso
from recon.safe import UnsafeNameError, safe_name
from recon.service import videos

log = logging.getLogger("recon.service")

# A file that was being read this many times when the Studio stopped is not read again.
MOST_ATTEMPTS = 2
# As often may a whole record be taken up with nothing to show for it.
MOST_RESUMES = 3
_READING = ".reading"
# Whose each upload is, beside the stagings and not in them, so that it can be said and the
# upload deleted by its sender after a restart.
_SENDERS = ".senders"


def _folder(project: Project) -> Path:
    return project.recce_dir / "imports"


def _path(project: Project, import_id: str) -> Path:
    return _folder(project) / f"{safe_name(import_id, what='import id')}.json"


def save(project: Project, record: dict) -> None:
    if not project.recce_dir.is_dir():  # deleted: its folder is not made again
        raise OSError(f"the project {project.name} is no longer there")
    path = _path(project, record["id"])
    path.parent.mkdir(exist_ok=True)
    durable_write(path, json.dumps(record).encode())


def remove(project: Project, import_id: str) -> None:
    _path(project, import_id).unlink(missing_ok=True)


def of_project(project: Project) -> list[dict]:
    return _records(_folder(project))


def _records(folder: Path) -> list[dict]:
    out = []
    for path in sorted(folder.glob("*.json")):
        try:
            record = json.loads(path.read_bytes())
            if not isinstance(record, dict) or record.get("id") != path.stem:
                raise ValueError("not an import's record")
        except (OSError, ValueError) as exc:
            log.warning("%s cannot be read: %s", path, exc)
            continue
        out.append(record)
    return out


def uploads_of(catalog: Path) -> dict[str, tuple[Project | None, dict]]:
    """By upload id, the unfinished imports that have staged copies, those of deleted projects
    among them: what a record names is never offered for clearing."""
    out = {}
    for root in (catalog / ".trash", catalog):
        projects, damaged = ProjectStore(root, create=False).survey()
        for project in projects:
            for record in of_project(project):
                out[record["id"]] = (project, record)
        # A damaged project's records still name its staging: it is not there to be cleared.
        for fault in damaged:
            for record in _records(fault.path / "recce" / "imports"):
                out[record["id"]] = (None, record)
    return out


def find(catalogs: list[Path], project_id: str, upload_id: str) -> dict | None:
    for catalog in catalogs:
        if not catalog.is_dir():
            continue
        found = uploads_of(catalog).get(upload_id)
        if found and found[0] is not None and found[0].id == project_id:
            return found[1]
    return None


# whose it is


def _sender_of(staging: Path) -> Path:
    return staging.parent / _SENDERS / staging.name


def note_sender(staging: Path, owner: str, project_id: str) -> None:
    path = _sender_of(staging)
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"sender": owner, "project": project_id}))


def forget_sender(staging: Path) -> None:
    """The staging is gone: whose it was goes with it."""
    _sender_of(staging).unlink(missing_ok=True)


def unfinished_of(shared: Path, catalog: Path, owner: str) -> list[dict]:
    """The uploads in `shared`, a catalog's staging, that are `owner`'s and that nothing has
    taken up: neither finished nor recorded as an import."""
    recorded = uploads_of(catalog)
    out = []
    for folder in sorted(shared.glob("upl-*")):
        if folder.name in recorded:
            continue
        if (catalog / ".uploads" / "finished" / f"{folder.name}.json").is_file():
            continue
        try:
            said = json.loads(_sender_of(folder).read_bytes())
            if said["sender"] != owner:
                continue
            files = [p.stat() for p in folder.iterdir() if p.name != _READING]
            newest = max([s.st_mtime for s in files], default=folder.stat().st_mtime)
            out.append(
                {
                    "upload_id": folder.name,
                    "project_id": said["project"],
                    "bytes": sum(s.st_size for s in files),
                    "at": newest,
                    "folder": folder,
                }
            )
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


# which file was being read


def reading(staging: Path, name: str | None) -> None:
    """Notes the staged file about to be read: what stops the process leaves its name. A plain
    write: it has to outlive the process, not the machine."""
    marker = staging / _READING
    try:
        if name is None:
            marker.unlink(missing_ok=True)
        else:
            marker.write_text(name)
    except OSError:
        log.warning("cannot note what is read in %s", staging)


def was_reading(staging: Path) -> str | None:
    try:
        return (staging / _READING).read_text()
    except OSError:
        return None


# where each file is


def _deleted(project: Project) -> set[str]:
    with project.db() as conn:
        return set(imported.deleted(conn))


def kept_out(project: Project, record: dict) -> set[str]:
    """What a person deleted that this import leaves out."""
    since = _deleted(project) - set(record["deleted_then"])
    return set(record["refused"]) | since


def waits_for(project: Project, run_id: str) -> bool:
    """Whether an unfinished import still has files for this run."""
    return any(
        g.get("run_id") == run_id
        for record in of_project(project)
        for g in (*record.get("runs", []), *record.get("clips", []))
    )


def _complete(project: Project, run_id: str | None, sha: str) -> bool:
    if run_id not in project.run_ids():
        return False
    said = project.run(run_id)["header"].get("video") or {}
    return bool(said.get("complete")) and said.get("sha256") == sha


def _given_up(record: dict, name: str, rows: list[dict], path: Path) -> bool:
    """A file that was refused and is kept with what could not be read, though its bytes are no
    longer those received."""
    made = {g["run_id"] for g in (*record["runs"], *record["clips"])} | {record["id"]}
    return (
        name in record["rejected"]
        and not path.is_file()
        and any(r["run_id"] in made and r["file"] == f"unreadable/{name}" for r in rows)
    )


def account(project: Project, record: dict, verify: bool = True) -> dict[str, str]:
    """By staged file name, where it is: `stored` (an original holds its bytes), `aside`,
    `dropped` (deleted by a person), `staged`, `changed` (staged, not what was received) or
    `missing`. Without `verify` a staged file is not read through: the import compares each
    with its hash as it reads it."""
    staging = project.catalog_layout.where(record["staging"])
    stored = project.known_hashes()
    held_videos = videos.holdings(project)
    # A file being tried again is not accounted for by the copy it was taken from.
    rows = [r for r in set_aside_rows(project) if r["id"] != record.get("replaces")]
    aside = {row["sha256"] for row in rows}
    out = {}
    refused = kept_out(project, record)
    # A video this import reads is in once its own run has the frames; one it only found to be
    # here already, once any run does.
    clips = {g["file"]: g["run_id"] for g in record["clips"]}
    for entry in record["files"]:
        sha, path = entry["sha256"], staging / entry["file"]
        if entry["file"] in clips:
            video = _complete(project, clips[entry["file"]], sha)
        else:
            video = sha in held_videos and held_videos[sha].complete
        if sha in stored or video:
            state = "stored"
        elif sha in aside or _given_up(record, entry["file"], rows, path):
            state = "aside"
        elif sha in refused:
            state = "dropped"
        elif path.is_file():
            whole = not verify or (
                path.stat().st_size == entry["bytes"] and sha256_file(path) == sha
            )
            state = "staged" if whole else "changed"
        else:
            state = "missing"
        out[entry["file"]] = state
    return out


def settle(project: Project, record: dict, state: str) -> bool:
    """The one place staging goes. True when every file of the record is stored, set aside or
    deleted: its staging and the record are removed. Else the record stays, saying `state`, or
    `incomplete` when a file of it is nowhere."""
    found = account(project, record)
    staging = project.catalog_layout.where(record["staging"])
    done = set(found.values()) <= {"stored", "aside", "dropped"}
    if done and staging.is_dir():
        named = set(found) | {_READING}
        strangers = [p for p in staging.iterdir() if p.name not in named and p.suffix != ".part"]
        if strangers:  # something nothing accounts for is never removed
            log.error("%s holds files no record names: %s", staging, strangers[:5])
            done = False
    if done:
        for row in set_aside_rows(project):
            if row["id"] == record.get("replaces"):
                forget_set_aside(project, row, delete_file=True)
        shutil.rmtree(staging, ignore_errors=True)
        forget_sender(staging)
        remove(project, record["id"])
        return True
    lost = "missing" in found.values()
    save(project, record | {"state": "incomplete" if lost else state})
    return False


# what was not taken, kept as received


def set_aside_rows(project: Project) -> list[dict]:
    with project.db() as conn:
        return [dict(r) for r in conn.execute("select * from set_aside order by id")]


def set_aside_path(project: Project, row: dict) -> Path:
    folder, _, name = row["file"].partition("/")
    if folder != "unreadable":
        raise UnsafeNameError("a set-aside file is not in its run's folder")
    run = project.originals_dir(safe_name(row["run_id"], what="run id"))
    return run / folder / safe_name(name, what="set-aside file", max_len=200)


def set_aside(
    project: Project,
    run_id: str,
    path: Path,
    name: str,
    reason: str,
    owner: str | None,
) -> str:
    """A staged copy that was not taken is kept, as received, in its run's `unreadable` folder
    (under the upload's id when it made no run) and listed: its sender may have nothing else.
    Returns its name in that run's folder."""
    relative = f"unreadable/{path.name}"
    target = project.originals_dir(run_id) / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    sha, size = sha256_file(path), path.stat().st_size
    # A crash between the move and the listing leaves a stray that `adopt_stray` lists.
    videos.move_file(path, target)
    for made in (target.parent, target.parent.parent):
        flush(made)
    with project.db(durable_commit=True) as conn:
        conn.execute("delete from set_aside where run_id = ? and file = ?", (run_id, relative))
        conn.execute(
            "insert into set_aside (run_id, file, name, sha256, bytes, reason, owner, at)"
            " values (?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, relative, name, sha, size, reason, owner, now_iso()),
        )
        inventory.put(
            conn,
            "import",
            run_id,
            [inventory.row(relative, "image", "rejected", sha, bytes=size, reason=reason)],
        )
    return relative


def adopt_stray(project: Project, run_id: str, name: str, reason: str, owner: str | None) -> None:
    """A file moved into `unreadable` whose listing a crash lost."""
    relative = f"unreadable/{name}"
    path = project.originals_dir(run_id) / relative
    if not path.is_file():
        return
    if any(r["run_id"] == run_id and r["file"] == relative for r in set_aside_rows(project)):
        return
    with project.db(durable_commit=True) as conn:
        conn.execute(
            "insert into set_aside (run_id, file, name, sha256, bytes, reason, owner, at)"
            " values (?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, relative, name, sha256_file(path), path.stat().st_size, reason, owner,
             now_iso()),
        )  # fmt: skip


def set_aside_view(project: Project) -> list[dict]:
    """The set-aside files that are there, as the Studio lists them."""
    out = []
    for row in set_aside_rows(project):
        path = set_aside_path(project, row)
        if path.is_file():
            keys = ("id", "name", "bytes", "reason", "at")
            out.append({k: row[k] for k in keys} | {"path": str(path)})
    return out


def forget_set_aside(project: Project, row: dict, delete_file: bool) -> None:
    if delete_file:
        set_aside_path(project, row).unlink(missing_ok=True)
    with project.db(durable_commit=True) as conn:
        conn.execute("delete from set_aside where id = ?", (row["id"],))
        conn.execute(
            "delete from inventory where scope_id = ? and item_id = ? and status = 'rejected'",
            (row["run_id"], row["file"]),
        )


def check_set_aside(project: Project) -> list[dict]:
    """The set-aside files that are gone or changed."""
    out = []
    for row in set_aside_rows(project):
        path = set_aside_path(project, row)
        got = sha256_file(path) if path.is_file() else None
        if got != row["sha256"]:
            out.append({"name": row["name"], "state": "missing" if got is None else "mismatch"})
    return out


# one Studio at a time


def _try_lock(held: IO) -> bool:
    try:
        if os.name == "nt":  # one byte at the start, by the process
            import msvcrt

            held.seek(0)
            msvcrt.locking(held.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _let_go(held: IO) -> None:
    """Unlocks, then closes: a program being started has copies of this process's open files until
    it runs, and closing alone leaves the lock with the copy."""
    try:
        if os.name == "nt":
            import msvcrt

            held.seek(0)
            msvcrt.locking(held.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(held, fcntl.LOCK_UN)
    except OSError:
        pass  # closing lets go of what is left
    held.close()


# Held by the one instance that writes: a second one, of the same home or not, in this process
# or another, is refused until it is let go.
IMPORTS = ".uploads/studio.lock"
CAPTURE = ".uploads/finished/capture.lock"  # with the receipts, which no move takes


class Locks:
    """The catalogs this Studio may import into: a lock on `.uploads/studio.lock` in each, kept
    until the Studio ends, so that a second Studio neither takes up this one's imports nor runs
    its own beside them. The system releases it with the process."""

    def __init__(self, name: str = IMPORTS) -> None:
        self.name = name
        self._guard = threading.Lock()
        self._held: dict[Path, IO] = {}
        self._ended = False

    def hold(self, catalog: Path) -> bool:
        path = catalog / self.name
        with self._guard:
            if self._ended:
                return False
            held = self._held.get(catalog)
            if held is not None:
                try:  # a move or a removal replaced the file: the lock was on the old one
                    if os.fstat(held.fileno()).st_ino == path.stat().st_ino:
                        return True
                except OSError:
                    pass
                _let_go(self._held.pop(catalog))
            path.parent.mkdir(parents=True, exist_ok=True)
            held = os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT, 0o600), "r+")
            if not _try_lock(held):
                held.close()
                return False
            self._held[catalog] = held
            return True

    def release(self, catalog: Path | None = None) -> None:
        with self._guard:
            for folder in [catalog] if catalog else list(self._held):
                if held := self._held.pop(folder, None):
                    _let_go(held)

    def end(self) -> None:
        """Everything let go, and nothing taken again: a process that was killed holds no lock,
        and a thread of it that still runs (a test's stand-in for the kill) must not take one
        back from the Studio started after it."""
        with self._guard:
            self._ended = True
        self.release()


Probe = Callable[[Path], str | None]
