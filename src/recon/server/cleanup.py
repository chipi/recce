"""What the server gives back (M4 of the first closing review): a job its owner deletes, the
blobs that no grant, job or running task names any more, and those sent for a job that never came.
Everything else is kept until someone deletes it."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable

from .late import STILL_HELD

log = logging.getLogger("recon.server")

# A blob this young is never collected: a Studio uploads first and names it in a job after.
GRACE_S = 3600.0
# A blob that was sent for a job and that no job names is kept this long: a large set takes hours.
UNNAMED_GRANT_GRACE_S = 24 * 3600.0
# An upload that paused no longer than this is still going on.
UPLOAD_ACTIVE_S = 6 * 3600.0
_EVERY_S = 3600.0


class Cleanup:
    _db: sqlite3.Connection
    _lock: threading.RLock
    _blob_size: Callable[[str], int | None] | None
    _blob_delete: Callable[[str], None] | None
    _clock: Callable[[], float]
    _late_since: Callable[[], float]
    job_member: Callable[[str], str | None]
    remove_jobs: Callable[..., tuple[int, int, int]]
    # The store's names and their times, set by the app; None: nothing is collected.
    blob_hashes: Callable[[], Iterable[str]] | None = None
    blob_mtime: Callable[[str], float | None] | None = None
    blob_touch: Callable[[str], None] | None = None
    _collected_at = 0.0
    # When the wall clock was last seen to have jumped forward (`_note_jump`), by that clock.
    _jumped_at = 0.0
    _note_jump: Callable[[float], None]

    def _named(self, where: str = "1", args: tuple = ()) -> set[str]:
        """The blobs the tasks and jobs matching `where` (of `member_id` and `job_id`) name."""
        found: set[str] = set()
        for row in self._db.execute(
            f"SELECT inputs, outputs FROM tasks WHERE {where}",  # noqa: S608
            args,
        ):
            for column in ("inputs", "outputs"):
                found.update(json.loads(row[column] or "{}").values())
        for row in self._db.execute(
            f"SELECT spec, outputs, inventory FROM jobs WHERE {where}",  # noqa: S608
            args,
        ):
            declared = json.loads(row["inventory"] or "{}").get("items", [])
            found.update(item["sha256"] for item in declared if item.get("sha256"))
            spec = json.loads(row["spec"])
            found.update(spec.get("looks", {}).values())
            found.update([spec["solve"]] if "solve" in spec else [])
            outputs = json.loads(row["outputs"] or "{}")
            base = outputs.pop("_datasheet", None) or {}
            found.update(base.get("inputs", {}).values())
            found.update(v for v in outputs.values() if isinstance(v, str))
        return found

    def delete_job(self, job_id: str, by: str | None = None) -> int | None:
        """End the job and release what only it used; the bytes its member no longer holds. None
        for no such job. `by`: the member who asked, else its own."""
        with self._lock:
            member = self.job_member(job_id)
            if member is None:
                return None
            freed = self.remove_jobs(member, [job_id], by or member)[2]
        self.collect_garbage()
        return freed

    def wanted(self, shas: Iterable[str]) -> None:
        """Blobs a request is about to rely on: young again, so not collected under it."""
        if self.blob_touch is None:
            return
        with self._lock:  # not while a collection is reading their times
            for sha in shas:
                self.blob_touch(sha)

    def looked_up(self, sha256: str, allowed: Callable[[], bool]) -> int | None:
        """The size of a blob the caller may hear of, which is then young again; None for one it
        may not, or that is gone. One step under the lock: a yes is not collected under it."""
        with self._lock:
            size = self._blob_size(sha256) if self._blob_size and allowed() else None
            if size is not None:
                self.wanted([sha256])
            return size

    def _withdraw_unnamed_grants(self, named: set[str], now: float) -> None:
        """End the grants of blobs no job or task names that are `UNNAMED_GRANT_GRACE_S` old, of
        a member that has sent or asked about none of its unnamed blobs for `UPLOAD_ACTIVE_S`: the
        job they were sent for never came. While an upload goes on, however long, its first blobs
        are kept."""
        unnamed: dict[str, list[tuple[str, float, int]]] = {}
        rows = self._db.execute("SELECT member_id, sha256, bytes FROM blob_grants").fetchall()
        for row in rows:
            if row["sha256"] in named:
                continue
            made = self.blob_mtime(row["sha256"])
            if made is not None:
                # A time from before a jump of the clock says nothing: its age counts from the jump.
                held = (row["sha256"], max(made, self._jumped_at), row["bytes"] or 0)
                unnamed.setdefault(row["member_id"], []).append(held)
        for member, blobs in unnamed.items():
            if now - max(made for _, made, _ in blobs) < UPLOAD_ACTIVE_S:
                continue
            stale = [
                (sha, size) for sha, made, size in blobs if now - made >= UNNAMED_GRANT_GRACE_S
            ]
            self._db.executemany(
                "DELETE FROM blob_grants WHERE member_id=? AND sha256=?",
                [(member, sha) for sha, _ in stale],
            )
            self._db.execute(
                "UPDATE members SET stored_bytes=MAX(COALESCE(stored_bytes, 0)-?, 0)"
                " WHERE member_id=?",
                (sum(size for _, size in stale), member),
            )

    def collect_garbage(self, every_s: float = 0.0) -> int:
        """Delete the blobs nothing names that are older than `GRACE_S`, a grant counting as a name
        for `UNNAMED_GRANT_GRACE_S`; how many went. With `every_s`, only when the last collection
        was that long ago."""
        if self.blob_hashes is None or self.blob_mtime is None or self._blob_delete is None:
            return 0
        now = time.time()  # file times are the machine's, whatever clock the leases run on
        if now - self._collected_at < every_s:
            return 0
        count = 0
        with self._lock:
            self._collected_at = now
            self._note_jump(self._clock())
            named = self._named()
            named.update(
                r["sha256"]
                for r in self._db.execute(
                    "SELECT n.sha256 FROM node_uploads n JOIN tasks t ON t.task_id = n.task_id"  # noqa: S608
                    f" WHERE {STILL_HELD}",
                    (self._late_since(),),
                )
            )
            with self._db:
                self._withdraw_unnamed_grants(named, now)
            named.update(r["sha256"] for r in self._db.execute("SELECT sha256 FROM blob_grants"))
            for sha in list(self.blob_hashes()):
                made = self.blob_mtime(sha)
                if sha in named or made is None or now - made < GRACE_S:
                    continue
                try:
                    self._blob_delete(sha)
                except OSError:
                    log.warning("blob %s could not be deleted", sha, exc_info=True)
                    continue
                count += 1
        if count:
            log.info("%d blobs that nothing names were deleted", count)
        return count

    def collect_now_and_then(self) -> None:
        self.collect_garbage(every_s=_EVERY_S)
