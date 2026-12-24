"""The Studio's side of each transfer (RFC-0022 sections 2 and 3): what a sender declares
against what arrived, the answers kept so a lost one can be asked for again, and an inventory
as the routes give it."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Iterable
from pathlib import Path

from fastapi import HTTPException

from recon.project import Project, inventory
from recon.project.store import atomic_write, flush
from recon.safe import UnsafeNameError, is_sha256, safe_name

log = logging.getLogger("recon.service")

# A finished upload's answer can be asked for again this long.
FINISHED_UPLOAD_S = 24 * 3600
_DECLARED = {
    "image": ("sha256", "bytes"),
    "depth": ("depth_sha256", "depth_bytes"),
    "confidence": ("confidence_sha256", "confidence_bytes"),
}


class Mismatch(HTTPException):
    """What arrived is not what was declared: the sender sends it again."""

    def __init__(self, code: str, role: str, expected: object, got: object) -> None:
        self.code, self.role, self.expected, self.got = code, role, expected, got
        what = "hash" if code == "hash_mismatch" else "size"
        self.reason = f"the {role}'s {what} is {got}, declared {expected}"
        super().__init__(
            422,
            {
                "code": code,
                "role": role,
                "expected": expected,
                "got": got,
                "message": self.reason,
            },
        )


def declared_hash(value: object, what: str) -> str | None:
    if value is None:
        return None
    if isinstance(value, str) and is_sha256(value.lower()):
        return value.lower()
    raise HTTPException(422, {"code": "invalid_declaration", "message": f"{what} is not a sha256"})


def check_declared(meta: dict, parts: dict[str, bytes], hashes: dict[str, str]) -> dict[str, str]:
    """Each file's status by role; Mismatch for the first that is not what `meta` says."""
    statuses: dict[str, str] = {}
    for role, (sha_key, size_key) in _DECLARED.items():
        sha = declared_hash(meta.get(sha_key), f"meta.{sha_key}")
        size = meta.get(size_key)
        if size is not None and (type(size) is not int or size < 0):
            raise HTTPException(
                422,
                {"code": "invalid_declaration", "message": f"meta.{size_key} is not a size"},
            )
        data = parts.get(role)
        if sha is not None and hashes.get(role) != sha:
            raise Mismatch("hash_mismatch", role, sha, hashes.get(role))
        if size is not None and (data is None or len(data) != size):
            raise Mismatch("size_mismatch", role, size, None if data is None else len(data))
        if data is not None:
            statuses[role] = "verified" if sha else "unverified"
    return statuses


def answer_files(
    parts: dict[str, bytes], hashes: dict[str, str], statuses: dict[str, str]
) -> list[dict]:
    return [
        {"role": role, "bytes": len(data), "sha256": hashes[role], "status": statuses[role]}
        for role, data in parts.items()
    ]


def record_refused(
    project: Project,
    run_id: str,
    meta: str,
    suffix: str | None,
    parts: dict[str, bytes],
    hashes: dict[str, str],
    exc: HTTPException,
) -> None:
    """A photograph the Studio did not take is on record, with why. Never in the way of the
    answer itself."""
    try:
        try:
            index = json.loads(meta).get("index")
        except (ValueError, AttributeError):
            index = None
        if type(index) is int and 0 <= index <= 10**9:
            item_id = f"{index:06d}"
        else:
            item_id = hashes.get("image", "unknown")[:12]
        item_id += f".{suffix}" if suffix else ""
        if isinstance(exc, Mismatch):
            sha = exc.expected if exc.code == "hash_mismatch" else exc.got
            sha = sha if isinstance(sha, str) else hashes.get(exc.role)
            rows = [inventory.row(item_id, exc.role, "mismatch", sha, reason=exc.reason)]
        else:
            detail = exc.detail
            why = detail.get("message") if isinstance(detail, dict) else detail
            rows = [
                inventory.row(
                    item_id, role, "rejected", hashes[role], bytes=len(data), reason=str(why)[:300]
                )
                for role, data in parts.items()
            ]
        with project.db() as conn:
            inventory.add(conn, "run", run_id, rows)
    except Exception:
        log.exception("recording a refused photograph of %s failed", run_id)


# Inventories as the routes give them


def report(scope: str, scope_id: str, found: list[dict], with_items: bool) -> dict:
    out = {"scope": scope, "scope_id": scope_id, **inventory.counts(found)}
    return out | ({"items": found} if with_items else {})


def end_summary(declared: int, items: list[dict]) -> dict:
    held = sum(1 for i in items if i["status"] in inventory.HELD)
    return {"declared": declared, "received": held, "verified": held, "items": items}


def _ledger_path(project: Project, run_id: str) -> Path:
    return project.run_dir(run_id) / "ledger.json"


def save_end(project: Project, run_id: str, summary: dict) -> None:
    path = _ledger_path(project, run_id)
    atomic_write(path, json.dumps(summary).encode())
    flush(path)


def ended_inventory(project: Project, run_id: str) -> dict:
    """What an ended run's sender was told, or for one ended without a ledger, what is on
    record."""
    try:
        found = json.loads(_ledger_path(project, run_id).read_bytes())
        if isinstance(found, dict) and isinstance(found.get("items"), list):
            return found
    except (OSError, ValueError):
        pass
    with project.db() as conn:
        rows = inventory.items(conn, ("run", "import"), run_id)
    keys = ("id", "role", "status", "reason")
    return end_summary(len(rows), [{k: r[k] for k in keys if k in r} for r in rows])


# Finished uploads


def _finished_dir(catalog: Path) -> Path:
    return catalog / ".uploads" / "finished"


def save_finished(
    catalog: Path,
    upload_id: str,
    project_id: str,
    answer: dict,
    clock: Callable[[], float] = time.time,
) -> None:
    folder = _finished_dir(catalog)
    path = folder / f"{safe_name(upload_id, what='upload id')}.json"
    kept = {"project": project_id, "at": clock(), "answer": answer}
    atomic_write(path, json.dumps(kept).encode())
    flush(path)
    flush(folder)
    for old in folder.glob("*.json"):
        try:
            if clock() - old.stat().st_mtime > FINISHED_UPLOAD_S:
                old.unlink()
        except OSError:
            pass


def load_finished(
    catalogs: Iterable[Path],
    upload_id: str,
    project_id: str,
    clock: Callable[[], float] = time.time,
) -> dict | None:
    try:
        name = f"{safe_name(upload_id, what='upload id')}.json"
    except UnsafeNameError:
        return None
    for catalog in catalogs:
        try:
            kept = json.loads((_finished_dir(catalog) / name).read_bytes())
            if kept["project"] == project_id and clock() - kept["at"] <= FINISHED_UPLOAD_S:
                return kept["answer"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return None


def finish_items(
    declared: dict[int, dict], files: dict, mismatched: dict, refused: dict
) -> list[dict]:
    """Per item of a staged upload: `files` is identity -> held file, `mismatched` and
    `refused` identity -> (name, why)."""
    seen: set[str] = set()
    out: list[dict] = []
    done: set = set()

    def one(key: tuple, index: int | None, name: str) -> None:
        done.add(key)
        entry = {"index": index, "name": name}
        if held := files.get(key):
            _, _, sha, status = held
            entry["status"] = "duplicate" if sha in seen else status
            seen.add(sha)
        elif found := mismatched.get(key):
            entry |= {"status": "mismatch", "reason": found[1]}
        elif found := refused.get(key):
            entry |= {"status": "rejected", "reason": found[1]}
        else:
            entry["status"] = "missing"
        out.append(entry)

    for index in sorted(declared):
        one(("index", index), index, declared[index]["name"])
    others = {**refused, **mismatched, **files}
    for key in sorted(others, key=lambda k: (k[0] != "index", str(k[1]).zfill(10), str(k[2:]))):
        if key not in done:
            held = files.get(key)
            name = held[1] if held else others[key][0]
            one(key, key[1] if key[0] == "index" else None, name)
    return out
