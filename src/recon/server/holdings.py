"""What the server holds for a member, and how it is removed.

Everything is counted from the database: a blob's size is the one written with its grant, and
nothing walks the disk. A removal takes the rows first, in one transaction, and the files after:
stopped in between, it leaves at worst a file nothing names, which the collector removes.

A blob that several jobs name goes only with the last of them, by the rule the collector uses
(`_named`); one that another member holds stays on disk for that member.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from collections.abc import Callable, Iterable
from typing import Any

log = logging.getLogger("recon.server")

FINISHED = ("done", "failed", "cancelled")
DELETIONS_KEPT = 200
DELETIONS_SHOWN = 20
DAY_S = 24 * 3600


class Holdings:
    _db: sqlite3.Connection
    _lock: threading.RLock
    _clock: Callable[[], float]
    _blob_size: Callable[[str], int | None] | None
    blob_mtime: Callable[[str], float | None] | None
    cancel_job: Callable[[str], str | None]
    _named: Callable[..., set[str]]
    _discard: Callable[[Iterable[str]], tuple[int, int]]

    # what is held

    def _job_blobs(self, member_id: str) -> dict[str, tuple[set[str], set[str]]]:
        """By job of the member: the blobs it was given and the blobs made for it."""
        found: dict[str, tuple[set[str], set[str]]] = {}
        jobs = self._db.execute(
            "SELECT job_id, spec, outputs, inventory FROM jobs WHERE member_id=?", (member_id,)
        ).fetchall()
        for job in jobs:
            declared = json.loads(job["inventory"] or "{}").get("items", [])
            given = {item["sha256"] for item in declared if item.get("sha256")}
            spec = json.loads(job["spec"])
            given.update(spec.get("looks", {}).values())
            given.update([spec["solve"]] if "solve" in spec else [])
            outputs = json.loads(job["outputs"] or "{}")
            given.update((outputs.pop("_datasheet", None) or {}).get("inputs", {}).values())
            made = {v for v in outputs.values() if isinstance(v, str)}
            found[job["job_id"]] = (given, made)
        for task in self._db.execute(
            "SELECT job_id, inputs, outputs FROM tasks WHERE member_id=?", (member_id,)
        ):
            if task["job_id"] in found:
                given, made = found[task["job_id"]]
                given.update(json.loads(task["inputs"] or "{}").values())
                made.update(json.loads(task["outputs"] or "{}").values())
        for given, made in found.values():
            given -= made  # an earlier stage's output is the next one's input
        return found

    def _grant_sizes(self, member_id: str) -> dict[str, int]:
        rows = self._db.execute(
            "SELECT sha256, bytes FROM blob_grants WHERE member_id=?", (member_id,)
        ).fetchall()
        return {
            r["sha256"]: r["bytes"]
            if r["bytes"] is not None
            else (self._blob_size(r["sha256"]) if self._blob_size else 0) or 0
            for r in rows
        }

    def _ended(self) -> dict[str, float]:
        rows = self._db.execute(
            "SELECT t.job_id, MAX(a.ended_at) FROM attempts a JOIN tasks t USING (task_id)"
            " GROUP BY t.job_id"
        )
        return {r[0]: r[1] for r in rows if r[1] is not None}

    def held_jobs(self, member_id: str) -> list[dict[str, Any]]:
        """The member's jobs, newest first, with the bytes each names; `only_bytes` is what no
        other of its jobs names."""
        with self._lock:
            blobs, sizes, ended = self._job_blobs(member_id), self._grant_sizes(member_id), None
            count: dict[str, int] = {}
            for given, made in blobs.values():
                for sha in given | made:
                    count[sha] = count.get(sha, 0) + 1
            ended = self._ended()
            rows = self._db.execute(
                "SELECT job_id, state, created_at, spec FROM jobs WHERE member_id=?"
                " ORDER BY created_at DESC, rowid DESC",
                (member_id,),
            ).fetchall()
        out = []
        for row in rows:
            given, made = blobs[row["job_id"]]
            done = row["state"] in FINISHED
            spec = json.loads(row["spec"])
            out.append(
                {
                    "job_id": row["job_id"],
                    "state": row["state"],
                    "created_at": row["created_at"],
                    "ended_at": ended.get(row["job_id"], row["created_at"]) if done else None,
                    "input_bytes": sum(sizes.get(s, 0) for s in given),
                    "output_bytes": sum(sizes.get(s, 0) for s in made),
                    "only_bytes": sum(sizes.get(s, 0) for s in given | made if count[s] == 1),
                    "photos": spec.get("counts", {}).get("photos"),
                    "project": spec.get("project"),
                }
            )
        return out

    def held_uploads(self, member_id: str, now: float) -> dict[str, Any]:
        """What the member sent that no job of its names; `now` by the clock files are stamped
        with."""
        with self._lock:
            sizes = self._unnamed(member_id)
            made = [self.blob_mtime(s) for s in sizes] if self.blob_mtime else []
        known = [t for t in made if t is not None]
        return {
            "count": len(sizes),
            "bytes": sum(sizes.values()),
            "oldest_s": round(now - min(known), 1) if known else None,
        }

    def _unnamed(self, member_id: str) -> dict[str, int]:
        named: set[str] = set()
        for given, made in self._job_blobs(member_id).values():
            named |= given | made
        return {s: n for s, n in self._grant_sizes(member_id).items() if s not in named}

    def finished_before(self, member_id: str, days: float) -> list[str]:
        edge = self._clock() - days * DAY_S
        return [
            j["job_id"]
            for j in self.held_jobs(member_id)
            if j["ended_at"] is not None and j["ended_at"] < edge
        ]

    def share_bytes(self, share_id: str) -> int | None:
        with self._lock:
            row = self._db.execute(
                "SELECT bytes FROM shares WHERE share_id=?", (share_id,)
            ).fetchone()
        return None if row is None else row["bytes"]

    # removing

    def what_frees(self, member_id: str, job_ids: Iterable[str], uploads: bool = False) -> int:
        """The bytes the member would no longer hold: nothing is changed."""
        chosen = set(job_ids)
        with self._lock:
            blobs, sizes = self._job_blobs(member_id), self._grant_sizes(member_id)
            going, staying = set(), set()
            for job_id, (given, made) in blobs.items():
                (going if job_id in chosen else staying).update(given, made)
            freed = sum(sizes.get(s, 0) for s in going - staying)
            if uploads:
                freed += sum(n for s, n in self._unnamed(member_id).items() if s not in going)
        return freed

    def _release(self, member_id: str, shas: set[str]) -> int:
        """End the member's grants of `shas`; the bytes it no longer holds. In a transaction."""
        sizes = self._grant_sizes(member_id)
        gone = [(member_id, s) for s in shas if s in sizes]
        freed = sum(sizes[s] for _, s in gone)
        self._db.executemany("DELETE FROM blob_grants WHERE member_id=? AND sha256=?", gone)
        self._db.execute(
            "UPDATE members SET stored_bytes=MAX(COALESCE(stored_bytes, 0)-?, 0) WHERE member_id=?",
            (freed, member_id),
        )
        return freed

    def remove_jobs(self, member_id: str, job_ids: Iterable[str], by: str) -> tuple[int, int, int]:
        """End these jobs of the member and delete what only they used: how many went, how many
        of them were still unfinished, and the bytes the member no longer holds."""
        with self._lock:
            blobs = self._job_blobs(member_id)
            chosen = [j for j in dict.fromkeys(job_ids) if j in blobs]
            if not chosen:
                return 0, 0, 0
            marks = ",".join("?" * len(chosen))
            running = self._db.execute(
                f"SELECT COUNT(*) FROM jobs WHERE job_id IN ({marks})"  # noqa: S608
                " AND state IN ('queued', 'running')",
                chosen,
            ).fetchone()[0]
            for job_id in chosen:
                self.cancel_job(job_id)
            going, staying = set(), set()
            for job_id, (given, made) in blobs.items():
                (going if job_id in chosen else staying).update(given, made)
            of_these = f"SELECT task_id FROM tasks WHERE job_id IN ({marks})"  # noqa: S608
            with self._db:
                release = going - staying
                # What a node had sent for a task that was not done yet: nobody's now.
                sent = {
                    r["sha256"]
                    for r in self._db.execute(
                        f"SELECT sha256 FROM node_uploads WHERE task_id IN ({of_these})",  # noqa: S608
                        chosen,
                    )
                }
                unsent = f"DELETE FROM node_uploads WHERE task_id IN ({of_these})"  # noqa: S608
                self._db.execute(unsent, chosen)
                freed = self._release(member_id, release)
                # The task rows stay, emptied, as a removed member's do: a node still at one is
                # told it was cancelled.
                self._db.execute(
                    f"UPDATE tasks SET state='cancelled', lease_expires=NULL, inputs='{{}}',"  # noqa: S608
                    " params='{}', outputs=NULL, sizes=NULL, error=NULL, cache_key=NULL,"
                    f" produced_by=NULL WHERE job_id IN ({marks})",
                    chosen,
                )
                self._db.execute(f"DELETE FROM jobs WHERE job_id IN ({marks})", chosen)  # noqa: S608
                self._note_deletion(by, member_id, "jobs", len(chosen), freed)
            # The rows are gone: now the files, but for what anyone else holds or names.
            self._discard((release | sent) - self._named())
        log.info("%d jobs deleted: %d bytes released", len(chosen), freed)
        return len(chosen), running, freed

    def remove_uploads(self, member_id: str, by: str) -> tuple[int, int]:
        """Delete what the member sent and no job of its names, however new."""
        with self._lock:
            sizes = self._unnamed(member_id)
            if not sizes:
                return 0, 0
            with self._db:
                freed = self._release(member_id, set(sizes))
                self._note_deletion(by, member_id, "uploads", len(sizes), freed)
            self._discard(set(sizes) - self._named())
        return len(sizes), freed

    def note_deletion(self, by: str, of: str, what: str, count: int, freed: int) -> None:
        with self._lock, self._db:
            self._note_deletion(by, of, what, count, freed)

    def _note_deletion(self, by: str, of: str, what: str, count: int, freed: int) -> None:
        self._db.execute(
            "INSERT INTO deletions (at, by_member, of_member, what, count, bytes)"
            " VALUES (?,?,?,?,?,?)",
            (self._clock(), by, of, what, count, freed),
        )
        self._db.execute(
            "DELETE FROM deletions WHERE rowid NOT IN"
            " (SELECT rowid FROM deletions ORDER BY rowid DESC LIMIT ?)",
            (DELETIONS_KEPT,),
        )

    def deletions(self, member_id: str | None = None) -> list[dict[str, Any]]:
        """The latest removals, newest first; a member's (`member_id`) are those of its data."""
        with self._lock:
            rows = self._db.execute(
                "SELECT d.*, b.name AS by_name, o.name AS of_name FROM deletions d"
                " LEFT JOIN members b ON b.member_id = d.by_member"
                " LEFT JOIN members o ON o.member_id = d.of_member"
                " WHERE ? IS NULL OR d.of_member=? ORDER BY d.rowid DESC LIMIT ?",
                (member_id, member_id, DELETIONS_SHOWN),
            ).fetchall()
        return [
            {
                "at": r["at"],
                "by": r["by_name"] or r["by_member"],
                "of": r["of_name"] or r["of_member"],
                "what": r["what"],
                "count": r["count"],
                "bytes": r["bytes"],
            }
            for r in rows
        ]
