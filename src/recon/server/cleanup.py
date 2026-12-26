"""What the server gives back (M4 of the first closing review): a job its owner deletes, and the
blobs that no grant, job or running task names any more. Everything else is kept until someone
deletes it."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable

log = logging.getLogger("recon.server")

# A blob this young is never collected: a Studio uploads first and names it in a job after.
GRACE_S = 3600.0
_EVERY_S = 3600.0


class Cleanup:
    _db: sqlite3.Connection
    _lock: threading.RLock
    _blob_size: Callable[[str], int | None] | None
    _blob_delete: Callable[[str], None] | None
    # The store's names and their times, set by the app; None: nothing is collected.
    blob_hashes: Callable[[], Iterable[str]] | None = None
    blob_mtime: Callable[[str], float | None] | None = None
    _collected_at = 0.0

    def _named(self, where: str = "1", args: tuple = ()) -> set[str]:
        """The blobs the tasks and jobs matching `where` (of `member_id` and `job_id`) name."""
        found: set[str] = set()
        for row in self._db.execute(
            f"SELECT inputs, outputs FROM tasks WHERE {where}",  # noqa: S608
            args,
        ):
            for column in ("inputs", "outputs"):
                found.update(json.loads(row[column] or "{}").values())
        for row in self._db.execute(f"SELECT spec, outputs FROM jobs WHERE {where}", args):  # noqa: S608
            found.update(json.loads(row["spec"]).get("looks", {}).values())
            outputs = json.loads(row["outputs"] or "{}")
            base = outputs.pop("_datasheet", None) or {}
            found.update(base.get("inputs", {}).values())
            found.update(v for v in outputs.values() if isinstance(v, str))
        return found

    def delete_job(self, job_id: str) -> int | None:
        """End the job and release what only it used; the bytes its member no longer holds. None
        for no such job."""
        with self._lock, self._db:
            job = self._db.execute(
                "SELECT member_id FROM jobs WHERE job_id=?", (job_id,)
            ).fetchone()
            if job is None:
                return None
            member = job["member_id"]
            mine = self._named("job_id=?", (job_id,))
            self.cancel_job(job_id)
            release = mine - self._named("member_id=? AND job_id!=?", (member, job_id))
            freed = 0
            for sha in release:
                row = self._db.execute(
                    "SELECT bytes FROM blob_grants WHERE member_id=? AND sha256=?", (member, sha)
                ).fetchone()
                if row is None:
                    continue
                freed += row["bytes"] or 0
                self._db.execute(
                    "DELETE FROM blob_grants WHERE member_id=? AND sha256=?", (member, sha)
                )
            self._db.execute(
                "UPDATE members SET stored_bytes=MAX(COALESCE(stored_bytes, 0)-?, 0)"
                " WHERE member_id=?",
                (freed, member),
            )
            # The task rows stay, emptied, as a removed member's do: a node still at one is told
            # it was cancelled.
            self._db.execute(
                "UPDATE tasks SET state='cancelled', lease_expires=NULL, inputs='{}', params='{}',"
                " outputs=NULL, sizes=NULL, error=NULL, cache_key=NULL, produced_by=NULL"
                " WHERE job_id=?",
                (job_id,),
            )
            self._db.execute("DELETE FROM jobs WHERE job_id=?", (job_id,))
        log.info("job %s deleted: %d bytes released", job_id, freed)
        self.collect_garbage()
        return freed

    def collect_garbage(self, every_s: float = 0.0) -> int:
        """Delete the blobs nothing names that are older than `GRACE_S`; how many went. With
        `every_s`, only when the last collection was that long ago."""
        if self.blob_hashes is None or self.blob_mtime is None or self._blob_delete is None:
            return 0
        now = time.time()  # file times are the machine's, whatever clock the leases run on
        if now - self._collected_at < every_s:
            return 0
        count = 0
        with self._lock:
            self._collected_at = now
            named = self._named()
            for table in ("blob_grants", "node_uploads"):
                where = (
                    " WHERE task_id IN (SELECT task_id FROM tasks WHERE state IN"
                    " ('leased', 'queued'))"
                    if table == "node_uploads"
                    else ""
                )
                named.update(
                    r["sha256"]
                    for r in self._db.execute(f"SELECT sha256 FROM {table}{where}")  # noqa: S608
                )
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
