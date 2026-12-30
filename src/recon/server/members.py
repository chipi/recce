"""Members of a server, what each owns, and the invitations that make them (RFC-0021 sections 1, 2).

`Ownership` is the part of the coordinator that answers "whose is this": it shares the
coordinator's one connection and lock, so that removing a member and creating a job cannot
interleave.
"""

from __future__ import annotations

import contextlib
import hashlib
import ipaddress
import json
import logging
import secrets
import socket
import sqlite3
import threading
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from typing import Any
from urllib.parse import urlsplit

from .. import limits
from .late import STILL_HELD
from .store import StorageFullError

log = logging.getLogger("recon.server")
OWNER = "owner"
INVITATION_TTL_S = 24 * 3600
_USE_NOTED_EVERY_S = 60.0
_REDEEM_FAILURES = 20
_REDEEM_WINDOW_S = 60.0
_ID_CHARS = 16
_CHUNK = 500  # below SQLite's limit of bound parameters


def new_login_id() -> str:
    """What a login is named by: random, so that it says nothing of the token or its hash."""
    return secrets.token_hex(8)


class RemovedError(Exception):
    """The member was removed while its request was under way."""


class TooManyJobsError(Exception):
    """A member at its number of unfinished jobs (429)."""


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def _is_loopback(host: str) -> bool:
    host = host.rstrip(".").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        try:  # the short forms a resolver takes: 127.1, 2130706433
            address = ipaddress.ip_address(socket.inet_aton(host))
        except OSError:
            return False
    address = getattr(address, "ipv4_mapped", None) or address
    return address.is_loopback or address.is_unspecified


def address_problem(address: str) -> str | None:
    """Why a friend's Studio could not use the address; None when it may."""
    if not address.isprintable() or any(c.isspace() for c in address):
        return "an address has no spaces or control characters"
    try:
        parts = urlsplit(address)
        parts.port  # noqa: B018 -- raises for a port that is no number
    except ValueError:
        return "the address is not a URL"
    if parts.scheme != "https" or not parts.hostname:
        return "the address is https://host:port: an invitation pins the server's certificate"
    if parts.username or parts.password or parts.query or parts.fragment:
        return "the address holds no user, query or fragment"
    if _is_loopback(parts.hostname):
        return "a loopback address reaches only the server's own machine"
    return None


def invitation_line(address: str, code: str, pin: str) -> str:
    """The address holds colons and the others none, so the line is read from its ends."""
    return f"recce-invite:v1:{address.rstrip('/')}:{code}:{pin}"


class FailureLimit:
    """Counts wrong codes in a moving window. It is asked only after a code proved wrong, so it
    never stands between a person and their valid invitation."""

    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._at: deque[float] = deque(maxlen=_REDEEM_FAILURES + 1)

    def failed(self) -> bool:
        """Record one; True when there have been too many."""
        with self._lock:
            now = self._clock()
            while self._at and self._at[0] <= now - _REDEEM_WINDOW_S:
                self._at.popleft()
            self._at.append(now)
            return len(self._at) > _REDEEM_FAILURES


PAIR_WRONG_PER_SOURCE = 5
PAIR_WRONG_PER_CODE = 100
# How long a code a node has reserved lasts, from when it was made.
RESERVED_S = 3600.0
_GB = 1024**3


class Claim:
    """What one upload under way will add to what its member has stored."""

    def __init__(self, member_id: str, sha256: str) -> None:
        self.member_id, self.sha256, self.bytes = member_id, sha256, 0


class Claims:
    """The uploads under way. They have a lock of their own: an upload that ends gives its claim
    up without waiting for the coordinator."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._open: set[Claim] = set()

    def of(self, member_id: str, but: str | None = None) -> int:
        """What the member's uploads will add, those of the blob `but` aside; the same bytes sent
        twice at once are kept once."""
        most: dict[str, int] = {}
        with self._lock:
            for c in self._open:
                if c.member_id == member_id and c.sha256 != but:
                    most[c.sha256] = max(most.get(c.sha256, 0), c.bytes)
        return sum(most.values())

    def keep(self, claim: Claim) -> None:
        with self._lock:
            self._open.add(claim)

    def drop(self, claim: Claim) -> None:
        with self._lock:
            self._open.discard(claim)


class PairingGuard:
    """The pairing code in force and the wrong guesses at it. A wrong guess costs its address and,
    far later, the code: nobody on the network ends another's code with a handful."""

    def __init__(self, coord: Ownership, clock: Callable[[], float]) -> None:
        self._coord, self._clock = coord, clock
        self.lock = threading.Lock()
        self.current: dict[str, Any] = {
            "code": None, "role": "node", "expires": 0.0, "failures": 0, "wrong": {},
        }  # fmt: skip

    def start(self, code: str, role: str, ttl_s: int) -> None:
        with self.lock:
            self.current.update(
                code=code, role=role, expires=self._clock() + ttl_s, failures=0, wrong={},
                made=self._clock(),
            )  # fmt: skip

    def _live(self) -> str | None:
        now = self.current
        return now["code"] if now["code"] and self._clock() <= now["expires"] else None

    def check(self, offered: str, source: str) -> tuple[str | None, tuple[int, str]]:
        """(the role `offered` pairs, _) or (None, (status, why not)). Held under `lock`."""
        source = _network(source)
        live, stored = self._live(), self._coord.stored_code()
        if live is None and stored is None:
            return None, (403, "no valid pairing code")
        if self.current["wrong"].get(source, 0) >= PAIR_WRONG_PER_SOURCE:
            return None, (429, "too many wrong codes from this address: get a new code")
        if live is not None and secrets.compare_digest(live.encode(), offered.encode()):
            return self.current["role"], (0, "")
        if role := self._coord.spend_stored_code(offered, spend=False):
            return role, (0, "")
        self.current["wrong"][source] = self.current["wrong"].get(source, 0) + 1
        self.current["failures"] += 1
        if self.current["failures"] >= PAIR_WRONG_PER_CODE:
            self.current["code"] = None
            self._coord.drop_stored_code()
        return None, (403, "wrong pairing code")

    def reserve(self, offered: str) -> None:
        """A node that is downloading keeps its code: until an hour after it was made. Held
        under `lock`, after `check` passed."""
        if self._live() == offered:
            until = self.current["made"] + RESERVED_S
            self.current["expires"] = max(self.current["expires"], until)

    def spend(self, offered: str) -> None:
        if self._live() == offered:
            self.current["code"] = None
        else:
            self._coord.drop_stored_code()


def _network(host: str) -> str:
    """What guesses are counted against: an IPv6 machine has a whole /64 to guess from."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host
    if address.version == 6 and not address.ipv4_mapped:
        return str(ipaddress.ip_network(f"{address}/64", strict=False))
    return str(address)


class Ownership:
    _db: sqlite3.Connection
    _lock: threading.RLock
    _clock: Callable[[], float]
    _blob_size: Callable[[str], int | None] | None
    _blob_delete: Callable[[str], None] | None

    @contextlib.contextmanager
    def _durable(self) -> Iterator[None]:
        """A transaction that is on the disk when it ends, for what a power cut must not bring
        back: an ended login, a removed member, a spent code (ADR-0032)."""
        nested = self._db.in_transaction  # the setting cannot change inside one
        if not nested:
            self._db.execute("PRAGMA synchronous=full")
        try:
            with self._db:
                yield
        finally:
            if not nested:
                self._db.execute("PRAGMA synchronous=normal")

    def _migrate_members(self) -> None:
        """Everything a server held before it had members is the owner's. A token with no role
        keeps its NULL role."""
        self._db.execute(
            "INSERT OR IGNORE INTO members (member_id, name, role, created_at) VALUES (?,?,?,?)",
            (OWNER, OWNER, OWNER, self._clock()),
        )
        for table in ("jobs", "tasks"):
            self._db.execute(
                f"UPDATE {table} SET member_id=? WHERE member_id IS NULL",  # noqa: S608
                (OWNER,),
            )
        # A token from before roles gets one, once: no token passes both a Studio's routes and a
        # node's.
        self._db.execute(
            "UPDATE tokens SET role='node', member_id=NULL WHERE role IS NULL AND EXISTS"
            "(SELECT 1 FROM agents a WHERE a.token_sha256=tokens.token_sha256)"
        )
        self._db.execute("UPDATE tokens SET role='studio' WHERE role IS NULL")
        self._db.execute(
            "UPDATE tokens SET member_id=? WHERE member_id IS NULL AND role='studio'", (OWNER,)
        )

    def grant_stored_once(self, stored: Callable[[], Iterable[str]]) -> None:
        """The blobs a server from before members holds are the owner's. Once per database: later
        blobs belong to whoever sent or made them."""
        with self._lock, self._db:
            if self._db.execute("SELECT 1 FROM meta WHERE key='grants'").fetchone():
                return
            self._grant(OWNER, stored())
            self._db.execute("INSERT INTO meta VALUES ('grants', '1')")

    # tokens

    def token(self, token_sha256: str) -> dict[str, Any] | None:
        """Who holds the token, None for an unknown one.

        A token with no role that registered an agent is a render node's: it keeps the owner's
        own resources, as it did, and none of the owner's say over members and nodes."""
        with self._lock:
            row = self._db.execute(
                "SELECT role, member_id, EXISTS(SELECT 1 FROM agents a"
                " WHERE a.token_sha256=t.token_sha256) AS agents"
                " FROM tokens t WHERE token_sha256=?",
                (token_sha256,),
            ).fetchone()
        if row is None:
            return None
        studio = row["role"] == "studio" or (row["role"] is None and not row["agents"])
        return {
            "role": row["role"],
            "member_id": row["member_id"],
            "admin": studio and row["member_id"] == OWNER,
        }

    def note_use(self, token_sha256: str, member_id: str | None) -> None:
        now = self._clock()
        with self._lock, self._db:
            for table, key, value in (
                ("tokens", "token_sha256", token_sha256),
                ("members", "member_id", member_id),
            ):
                self._db.execute(
                    f"UPDATE {table} SET last_used=? WHERE {key}=?"  # noqa: S608
                    " AND (last_used IS NULL OR last_used<=?)",
                    (now, value, now - _USE_NOTED_EVERY_S),
                )

    # blobs

    def _grant(self, member_id: str, shas: Iterable[str]) -> None:
        added = 0
        for sha in shas:
            size = (self._blob_size(sha) or 0) if self._blob_size else None
            new = self._db.execute(
                "INSERT OR IGNORE INTO blob_grants (member_id, sha256, bytes) VALUES (?,?,?)",
                (member_id, sha, size),
            ).rowcount
            added += (size or 0) if new else 0
        if added:
            self._db.execute(
                "UPDATE members SET stored_bytes=COALESCE(stored_bytes, 0)+? WHERE member_id=?",
                (added, member_id),
            )

    def _count_stored(self) -> None:
        """Sizes for the grants a database from before the limits holds."""
        if self._blob_size is None:
            return
        with self._lock, self._db:
            unsized = self._db.execute(
                "SELECT DISTINCT sha256 FROM blob_grants WHERE bytes IS NULL"
            ).fetchall()
            if not unsized:
                return
            self._db.executemany(
                "UPDATE blob_grants SET bytes=? WHERE sha256=?",
                [(self._blob_size(r["sha256"]) or 0, r["sha256"]) for r in unsized],
            )
            self._db.execute(
                "UPDATE members SET stored_bytes=(SELECT COALESCE(SUM(bytes), 0) FROM blob_grants g"
                " WHERE g.member_id=members.member_id)"
            )

    # what a member may take of the server

    def limit_defaults(self) -> dict[str, float | int]:
        """What holds a member the owner set nothing for."""
        with self._lock:
            row = self._db.execute("SELECT value FROM meta WHERE key='limits'").fetchone()
        stored = json.loads(row["value"]) if row else {}
        return {
            "max_stored_gb": limits.MEMBER_STORED_GB,
            "max_open_jobs": limits.MEMBER_OPEN_JOBS,
        } | stored

    def set_limit_defaults(self, max_stored_gb: float, max_open_jobs: int) -> None:
        said = json.dumps({"max_stored_gb": max_stored_gb, "max_open_jobs": max_open_jobs})
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO meta VALUES ('limits', ?)", (said,))

    def limits_of(self, member_id: str) -> dict[str, float | int | None]:
        """The member's own where set, else the default; the owner has none unless set."""
        with self._lock:
            row = self._db.execute(
                "SELECT max_stored_gb, max_open_jobs FROM members WHERE member_id=?", (member_id,)
            ).fetchone()
            defaults = self.limit_defaults()
        return {
            name: row[name]
            if row is not None and row[name] is not None
            else (None if member_id == OWNER else defaults[name])
            for name in ("max_stored_gb", "max_open_jobs")
        }

    def stored_bytes(self, member_id: str) -> int:
        with self._lock:
            return self._db.execute(
                "SELECT COALESCE((SELECT stored_bytes FROM members WHERE member_id=?), 0)"
                " + COALESCE((SELECT SUM(bytes) FROM shares WHERE member_id=?), 0)",
                (member_id, member_id),
            ).fetchone()[0]

    def open_jobs(self, member_id: str) -> int:
        with self._lock:
            return self._db.execute(
                "SELECT COUNT(*) FROM jobs WHERE member_id=? AND state IN ('queued', 'running')",
                (member_id,),
            ).fetchone()[0]

    def check_room(self, member_id: str, more: int) -> None:
        """StorageFullError when `more` bytes, with what the member's uploads under way will add,
        would take it over its cap."""
        self._within_cap(member_id, more + self._claims.of(member_id))

    def claim_room(self, claim: Claim, size: int) -> None:
        """Holds `size` bytes of the member's room for an upload, until `end_claim`;
        StorageFullError when they are not there. Asked again as an upload grows past what it
        announced."""
        with self._lock:
            others = self._claims.of(claim.member_id, but=claim.sha256)
            self._within_cap(claim.member_id, others + size)
            claim.bytes = size
            self._claims.keep(claim)

    def end_claim(self, claim: Claim) -> None:
        self._claims.drop(claim)

    def _within_cap(self, member_id: str, more: int) -> None:
        cap = self.limits_of(member_id)["max_stored_gb"]
        if cap is not None and self.stored_bytes(member_id) + more > cap * _GB:
            raise StorageFullError(
                f"this would take what the server has stored for you over {cap:g} GB: delete"
                " finished jobs or shares, or ask the server's owner for more"
            )

    def check_open_jobs(self, member_id: str) -> None:
        cap = self.limits_of(member_id)["max_open_jobs"]
        if cap is not None and self.open_jobs(member_id) >= cap:
            raise TooManyJobsError(
                f"you have {cap} unfinished jobs, as many as this server takes: wait for one, or"
                " cancel one"
            )

    def keep_grant(self, member_id: str, sha256: str) -> None:
        """A grant for bytes just stored; for a removed member the bytes go instead."""
        with self._lock, self._db:
            if self._gone(member_id):
                self._discard([sha256])
                raise RemovedError(member_id)
            self._grant(member_id, [sha256])

    def accept_upload(
        self,
        sha256: str,
        member_id: str | None,
        token_sha256: str,
        grants: bool,
        claim: Claim | None = None,
    ) -> bool:
        """Settle an upload that has just been verified. `grants`: the bytes become the member's.
        What a token uploads while it holds a task is noted against the task, so that it goes with
        the task's member. False when nothing holds the upload, which is then deleted: the task it
        was for is gone."""
        with self._lock, self._db:
            if claim is not None:  # from here on the bytes are stored, not claimed
                self._claims.drop(claim)
            if member_id and self._gone(member_id):
                self._discard([sha256])
                raise RemovedError(member_id)
            held = [
                r["task_id"]
                for r in self._db.execute(
                    "SELECT t.task_id FROM tasks t JOIN agents a ON a.agent_id = t.agent_id"  # noqa: S608
                    f" WHERE {STILL_HELD} AND a.token_sha256=?",
                    (self._late_since(), token_sha256),
                )
            ]
            self._db.executemany(
                "INSERT OR IGNORE INTO node_uploads VALUES (?,?)", ((t, sha256) for t in held)
            )
            if grants:
                if not self.granted(member_id, [sha256]):
                    size = (self._blob_size(sha256) or 0) if self._blob_size else 0
                    try:
                        # Others' claims are not held against bytes that are here.
                        self._within_cap(member_id, size)
                    except StorageFullError:
                        self._discard([sha256])
                        raise
                self._grant(member_id, [sha256])
            elif not held:
                self._discard([sha256])
                return False
        return True

    def _discard(self, shas: Iterable[str]) -> tuple[int, int]:
        """Delete from disk those of `shas` that no grant names and no running or waiting task's
        node sent; how many went, and their bytes."""
        count = freed = 0
        for sha in shas:
            if self._db.execute(
                "SELECT 1 FROM blob_grants WHERE sha256=? UNION ALL"  # noqa: S608
                " SELECT 1 FROM node_uploads n JOIN tasks t ON t.task_id = n.task_id"
                f" WHERE n.sha256=? AND {STILL_HELD} LIMIT 1",
                (sha, sha, self._late_since()),
            ).fetchone():
                continue
            size = self._blob_size(sha) if self._blob_size else None
            if size is None or self._blob_delete is None:
                continue
            try:
                self._blob_delete(sha)
            except OSError:
                log.warning("blob %s could not be deleted", sha, exc_info=True)
                continue
            count, freed = count + 1, freed + size
        return count, freed

    def discard(self, shas: list[str]) -> None:
        """Delete those of `shas` that nobody holds."""
        with self._lock:
            self._discard(shas)

    def granted(self, member_id: str, shas: Iterable[str]) -> set[str]:
        """Those of `shas` the member holds a grant for."""
        wanted, found = list(set(shas)), set()
        with self._lock:
            for i in range(0, len(wanted), _CHUNK):
                some = wanted[i : i + _CHUNK]
                marks = ",".join("?" * len(some))
                found |= {
                    r["sha256"]
                    for r in self._db.execute(
                        "SELECT sha256 FROM blob_grants"  # noqa: S608
                        f" WHERE member_id=? AND sha256 IN ({marks})",
                        (member_id, *some),
                    )
                }
        return found

    def opened_to_owner(self, sha256: str) -> bool:
        """Whether a member who allows the owner's access holds the blob."""
        with self._lock:
            return bool(
                self._db.execute(
                    "SELECT 1 FROM blob_grants g JOIN members m ON m.member_id = g.member_id"
                    " WHERE g.sha256=? AND m.allows_owner_access=1 AND m.removed_at IS NULL",
                    (sha256,),
                ).fetchone()
            )

    def worked_for_others(self, token_sha256: str) -> bool:
        """Whether an agent of this token was ever given another member's task: from then on the
        bytes it uploads may be that member's, late ones included."""
        with self._lock:
            return bool(
                self._db.execute(
                    "SELECT 1 FROM agents a JOIN tasks t"
                    " ON t.agent_id = a.agent_id OR instr(t.holders, a.agent_id) > 0"
                    " WHERE a.token_sha256=? AND t.member_id != ? LIMIT 1",
                    (token_sha256, OWNER),
                ).fetchone()
            )

    # members

    def member(self, member_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM members WHERE member_id=?", (member_id,)
            ).fetchone()
        return None if row is None else dict(row)

    def members(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM members ORDER BY rowid").fetchall()
        return [dict(r) for r in rows]

    def allows_owner(self, member_id: str) -> bool:
        found = self.member(member_id)
        return bool(found and found["allows_owner_access"] and found["removed_at"] is None)

    def set_owner_access(self, member_id: str, allows: bool) -> None:
        with self._lock, self._durable():
            self._db.execute(
                "UPDATE members SET allows_owner_access=? WHERE member_id=? AND removed_at IS NULL",
                (int(allows), member_id),
            )

    def _gone(self, member_id: str) -> bool:
        row = self._db.execute(
            "SELECT removed_at FROM members WHERE member_id=?", (member_id,)
        ).fetchone()
        return row is None or row["removed_at"] is not None

    def _require_member(self, member_id: str) -> None:
        if self._gone(member_id):
            raise RemovedError(member_id)

    def remove_member(self, member_id: str) -> dict[str, int] | None:
        """End a member and delete what it holds: tokens, jobs, cached results, and every blob no
        one else's grant names. What stays is its name, when, and the counts. None for the owner,
        an unknown member or one already removed."""
        with self._lock, self._durable():
            if member_id == OWNER or self._gone(member_id):
                return None
            mine = "SELECT task_id FROM tasks WHERE member_id=?"
            held = {
                r["sha256"]
                for r in self._db.execute(
                    "SELECT sha256 FROM blob_grants WHERE member_id=? UNION"  # noqa: S608
                    f" SELECT sha256 FROM node_uploads WHERE task_id IN ({mine})",
                    (member_id, member_id),
                )
            }
            self._cancel_attempts("member_id=?", member_id)
            self._retire_usage(member_id)
            for table in ("attempts", "node_uploads"):
                self._db.execute(
                    f"DELETE FROM {table} WHERE task_id IN ({mine})",  # noqa: S608
                    (member_id,),
                )
            # The task rows stay, emptied: a node still at one is answered that it was cancelled,
            # and whose work a node's token has done stays known.
            self._db.execute(
                "UPDATE tasks SET state='cancelled', lease_expires=NULL, inputs='{}', params='{}',"
                " outputs=NULL, sizes=NULL, error=NULL, cache_key=NULL, produced_by=NULL"
                " WHERE member_id=?",
                (member_id,),
            )
            jobs = self._db.execute("DELETE FROM jobs WHERE member_id=?", (member_id,)).rowcount
            for table in ("tokens", "blob_grants", "shares", "invitations"):
                self._db.execute(f"DELETE FROM {table} WHERE member_id=?", (member_id,))  # noqa: S608
            blobs, freed = self._discard(held)
            self._db.execute(
                "UPDATE members SET removed_at=?, created_at=NULL, last_used=NULL, stored_bytes=0,"
                " allows_owner_access=0, removed_jobs=?, removed_shares=0, removed_blobs=?,"
                " removed_bytes=? WHERE member_id=?",
                (self._clock(), jobs, blobs, freed, member_id),
            )
            log.info("member %s removed: %d jobs, %d blobs", member_id, jobs, blobs)
        return {"jobs": jobs, "blobs": blobs, "bytes": freed}

    def note_removed_shares(self, member_id: str, shares: int) -> None:
        with self._lock, self._db:
            self._db.execute(
                "UPDATE members SET removed_shares=? WHERE member_id=?", (shares, member_id)
            )

    # invitations

    def invite(self, name: str, member_id: str | None = None) -> tuple[str, float]:
        """A new one-use code and when it stops working; only its hash is kept. With `member_id`
        the code gives that member a new login in place of those it has, its data kept."""
        code = secrets.token_urlsafe(16)
        now = self._clock()
        with self._lock, self._db:
            if member_id:
                self._require_member(member_id)
                self._db.execute(
                    "DELETE FROM invitations WHERE member_id=? AND used_at IS NULL", (member_id,)
                )
            self._db.execute(
                "INSERT INTO invitations (code_sha256, name, created_at, expires_at, member_id)"
                " VALUES (?,?,?,?,?)",
                (_hash(code), name, now, now + INVITATION_TTL_S, member_id),
            )
        log.info("invitation made for %s", name)
        return code, now + INVITATION_TTL_S

    def invitations(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM invitations ORDER BY created_at, rowid"
            ).fetchall()
        return [
            {
                "id": r["code_sha256"][:_ID_CHARS],
                "name": r["name"],
                "created_at": r["created_at"],
                "expires_at": r["expires_at"],
                "used_at": r["used_at"],
                "expired": r["used_at"] is None and self._clock() >= r["expires_at"],
            }
            | ({"member_id": r["member_id"]} if r["used_at"] is None and r["member_id"] else {})
            for r in rows
        ]

    def withdraw_invitation(self, invitation_id: str) -> bool:
        if len(invitation_id) != _ID_CHARS:
            return False
        with self._lock, self._durable():
            return bool(
                self._db.execute(
                    "DELETE FROM invitations WHERE substr(code_sha256, 1, ?)=?",
                    (_ID_CHARS, invitation_id),
                ).rowcount
            )

    def redeem(self, code: str, name: str | None, token_sha256: str) -> str | None:
        """Turn an unused, unexpired code into a member holding the token; None otherwise."""
        offered, now = _hash(code), self._clock()
        with self._lock, self._durable():
            live = self._db.execute(
                "SELECT code_sha256, name, member_id FROM invitations"
                " WHERE used_at IS NULL AND expires_at>?",
                (now,),
            ).fetchall()
            found = None
            for row in live:
                if secrets.compare_digest(row["code_sha256"], offered):
                    found = row
            if found is None:
                return None
            member_id = found["member_id"] or f"mbr-{secrets.token_hex(6)}"
            given = name or found["name"]
            self._db.execute(
                "UPDATE invitations SET used_at=?, member_id=? WHERE code_sha256=?",
                (now, member_id, offered),
            )
            if found["member_id"]:
                if self._gone(member_id):
                    return None
                given = found["name"]
                self._db.execute("DELETE FROM tokens WHERE member_id=?", (member_id,))
            else:
                self._db.execute(
                    "INSERT INTO members (member_id, name, role, created_at)"
                    " VALUES (?,?,'member',?)",
                    (member_id, given, now),
                )
            self._db.execute(
                "INSERT INTO tokens (token_sha256, client_name, created_at, role, member_id,"
                " login_id) VALUES (?,?,?,'studio',?,?)",
                (token_sha256, given, now, member_id, new_login_id()),
            )
        return member_id

    # shares: a folder in the gateway's directory, and here whose it is

    def record_share(self, share_id: str, member_id: str, size: int) -> None:
        with self._lock, self._db:
            self._require_member(member_id)
            self.check_room(member_id, size)
            self._db.execute(
                "INSERT INTO shares (share_id, member_id, bytes) VALUES (?,?,?)",
                (share_id, member_id, size),
            )

    def size_shares(self, size_of: Callable[[str], int]) -> None:
        """Sizes for the shares a database from before the limits lists."""
        with self._lock, self._db:
            unsized = self._db.execute("SELECT share_id FROM shares WHERE bytes IS NULL").fetchall()
            self._db.executemany(
                "UPDATE shares SET bytes=? WHERE share_id=?",
                [(size_of(r["share_id"]), r["share_id"]) for r in unsized],
            )

    # logins ended at once, and the code that pairs the owner's Studio again

    def note_served(self, scheme: str) -> None:
        """What the server last served, `http` or `https`."""
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO meta VALUES ('served', ?)", (scheme,))

    def retire_all_logins(self) -> int:
        with self._lock, self._durable():
            return self._db.execute("DELETE FROM tokens").rowcount

    def keep_pairing_code(self, code: str, role: str, ttl_s: int) -> None:
        """A code that outlives a restart; only its hash is kept."""
        said = {"sha256": _hash(code), "role": role, "expires": self._clock() + ttl_s}
        with self._lock, self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO meta VALUES ('pairing', ?)", (json.dumps(said),)
            )

    def stored_code(self) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT value FROM meta WHERE key='pairing'").fetchone()
        found = json.loads(row["value"]) if row else None
        return found if found and self._clock() <= found["expires"] else None

    def spend_stored_code(self, code: str, spend: bool = True) -> str | None:
        """The role the stored code pairs, None when `code` is not it."""
        with self._lock:
            found = self.stored_code()
            if found is None or not secrets.compare_digest(found["sha256"], _hash(code)):
                return None
            if spend:
                self.drop_stored_code()
        return found["role"]

    def drop_stored_code(self) -> None:
        with self._lock, self._durable():
            self._db.execute("DELETE FROM meta WHERE key='pairing'")

    def share_member(self, share_id: str) -> str | None:
        with self._lock:
            row = self._db.execute(
                "SELECT member_id FROM shares WHERE share_id=?", (share_id,)
            ).fetchone()
        return None if row is None else row["member_id"]

    def forget_share(self, share_id: str) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM shares WHERE share_id=?", (share_id,))
