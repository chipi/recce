"""Which of the files offered to a project are new to it, decided before any run is made: an
import that adds nothing makes none.

A file is left out without a full read only when its name, size, time and edge hash are those of
one taken in before. Anything that could be a photograph the project holds, or held, and cannot
be told apart so cheaply, is read in full: a photograph is never passed over on its name."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from recon import capture_set as cs
from recon.project import Project, imported

# Why a file is no photograph that can be stored; None for one that is.
Probe = Callable[[Path], str | None]


@dataclass
class Sorted:
    add: list[Path] = field(default_factory=list)
    # A file with the same bytes as one in `add`, by that one.
    twins: dict[Path, list[Path]] = field(default_factory=dict)
    unreadable: list[tuple[Path, str]] = field(default_factory=list)
    already: list[Path] = field(default_factory=list)
    deleted: list[Path] = field(default_factory=list)
    gone: set[str] = field(default_factory=set)


def file_key(path: Path) -> imported.Key | None:
    try:
        found = path.stat()
    except OSError:
        return None
    return path.name, found.st_size, found.st_mtime_ns


def remember(project: Project, rows: list[tuple[imported.Key, str, str | None]]) -> None:
    if not rows:
        return
    with project.db() as conn:
        for key, sha, edge in rows:
            imported.remember(conn, key, sha, edge)


def _full(path: Path) -> str | None:
    try:
        return cs.sha256_file(path)
    except OSError:
        return None


class _Held:
    """What the project holds and held, as far as a candidate file needs it."""

    def __init__(self, project: Project) -> None:
        self.project = project
        with project.db() as conn:
            self.seen = imported.seen(conn)
            gone = imported.deleted(conn)
        self.known = project.known_hashes()
        self.gone = set(gone)
        self._gone_sizes: dict[int | None, list[str | None]] = {}
        for size, edge in gone.values():
            self._gone_sizes.setdefault(size, []).append(edge)
        self._stored: dict[int | None, list[dict]] = {}
        for photo in project.photos():
            self._stored.setdefault(photo["bytes"], []).append(photo)
        self._edges: dict[tuple[str, str], str | None] = {}

    def _stored_edge(self, photo: dict) -> str | None:
        key = (photo["run"], photo["id"])
        if key not in self._edges:
            path = self.project.stored(photo["run"], photo["record"].get("file") or "")
            self._edges[key] = None if path is None else imported.edge_sha256(path)
        return self._edges[key]

    def could_be(self, size: int, edge: str | None) -> bool:
        """Whether a file of this size and edge hash may be a photograph held or deleted. An
        unknown size or edge on either side may be."""
        if None in self._gone_sizes:
            return True
        if any(e is None or edge is None or e == edge for e in self._gone_sizes.get(size, [])):
            return True
        for photo in [*self._stored.get(size, []), *self._stored.get(None, [])]:
            stored = self._stored_edge(photo)
            if stored is None or edge is None or stored == edge:
                return True
        return False

    def matches(self, path: Path, key: imported.Key, learned: list) -> set[str]:
        """The hashes, held or deleted, this file's bytes are known to have; empty for a file
        that is new."""
        rows = self.seen.get(key, [])
        sized = self._gone_sizes.keys() | self._stored.keys()
        if not rows and not sized & {key[1], None}:
            return set()
        edge = imported.edge_sha256(path)
        found = {sha for sha, e in rows if edge is not None and e == edge}
        if found:
            return found
        unfilled = any(e is None for _, e in rows)
        if not unfilled and not self.could_be(key[1], edge):
            return set()
        sha = _full(path)
        if sha is None or (sha not in self.known and sha not in self.gone):
            return set()
        learned.append((key, sha, edge))
        return {sha}


class _Twins:
    """Files of one set with the same bytes, read in full only when size and edges agree."""

    def __init__(self, hashes: dict[Path, str] | None) -> None:
        self.hashes = hashes
        self._first: dict[object, list[Path]] = {}

    def of(self, path: Path) -> Path | None:
        """The earlier file with these bytes; else None, and this one is kept to compare."""
        if self.hashes is not None:
            key: object = self.hashes[path]
        else:
            size = file_key(path)
            key = (size and size[1], imported.edge_sha256(path))
        alike = self._first.setdefault(key, [])
        if alike:
            if self.hashes is not None:
                return alike[0]
            sha = _full(path)
            if same := next((p for p in alike if sha and _full(p) == sha), None):
                return same
        alike.append(path)
        return None


def sort_files(
    project: Project,
    files: list[Path],
    include_deleted: bool,
    probe: Probe,
    hashes: dict[Path, str] | None = None,
) -> Sorted:
    """Sort `files` into what an import would add and what it would not. With `hashes`, the
    files are a sender's staged copies, whose names and times say nothing."""
    held = _Held(project)
    out = Sorted(gone=held.gone)
    twins = _Twins(hashes)
    learned: list[tuple[imported.Key, str, str | None]] = []
    for path in files:
        if hashes is not None:
            matches = {hashes[path]}
        else:
            key = file_key(path)
            matches = held.matches(path, key, learned) if key else set()
        if matches & held.known:
            out.already.append(path)
        elif matches & held.gone and not include_deleted:
            out.deleted.append(path)
        elif why := probe(path):
            out.unreadable.append((path, why))
        elif first := twins.of(path):
            out.twins.setdefault(first, []).append(path)
        else:
            out.add.append(path)
    remember(project, learned)
    return out
