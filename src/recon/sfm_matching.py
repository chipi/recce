"""The camera solve's matching database, kept on the node for a later solve (ADR-0025).

Placing and judging change far more often than extraction and matching, and matching is most of a
solve's time. The database is kept under a step key of its own, which holds what its content
depends on and nothing else:

- each photograph's content hash, in the order the solve names them (capture order);
- the cameras: which photographs share one, the camera model and starting parameters each is given
  at extraction, and whether the focal length is said to be unsure (`port` `unknown`). The lens
  setting, `camera_model`, `port`, the files' focal lengths and the preview's evidence count only
  through these;
- the features asked for, the feature search, and the size photographs are reduced to;
- whether extraction and matching run on a graphics card;
- how the pairs are chosen: every pair, or order and retrieval. `match_minutes` counts only
  through this, and it is decided by the set's size, not by a clock;
- the pycolmap and Pillow versions (Pillow decodes the photographs);
- `MATCH_CODE_VERSION`.

Not in it: the stage's version, the task's cache key, threads, the look copies, GPS positions and
everything about placing and judging. Whether matching was guided is kept beside the database, as
it is decided from the keypoints and the node's memory: a solve reuses the database only when it
would decide the same.

Only the solve from photographs alone keeps one: with the phone's poses, the pairs and cameras
come from the poses.

The node writes `NOTE` in the task's folder for an owner's task; without it nothing is reused or
kept. The stage reads the node's store and never changes it: it leaves what is to be kept in
`OUTBOX` in the task's folder, which the agent moves there (recon.agent.housekeeping).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("recon.stages")

# Raise this when a change to extraction or matching code can change what the database holds.
# tests/preview/test_sfm_matching_kept.py fails when that code changes and this does not.
MATCH_CODE_VERSION = 1

# Free space left beyond the copy and one more of its size, which a lens retry takes (ADR-0018).
KEEP_MARGIN_BYTES = 10**9

NOTE = "recce-matching.json"
OUTBOX = "recce-matching"
RECORD, DATABASE = "record.json", "database.db"


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def pictures_hash(inputs: Mapping[str, str]) -> str:
    """A task's photographs by their content hashes, whatever their names: what the node can know
    of a task before its stage has run."""
    return _digest(sorted(sha for name, sha in inputs.items() if name.startswith("image/")))


def step_key(
    images: Sequence[Path],
    cameras: Sequence[tuple],
    *,
    unsure: bool,
    features: int,
    sift: str,
    max_image_size: int,
    extract_gpu: bool,
    match_gpu: bool,
    strategy: str,
) -> str:
    """The key of the database a solve would make (see the module). `images` are in the order
    they are named; `cameras` are (names, model, starting parameters), and what else verification
    went by (`sfm._key_groups`)."""
    import PIL
    import pycolmap

    hashes = []
    for path in images:
        with path.open("rb") as f:
            hashes.append(hashlib.file_digest(f, "sha256").hexdigest())
    return _digest(
        {
            "step": "sfm/matching",
            "code": MATCH_CODE_VERSION,
            "pycolmap": pycolmap.__version__,
            "pillow": PIL.__version__,
            "pictures": hashes,
            "cameras": [[list(names), *start] for names, *start in cameras],
            "unsure": unsure,
            "features": features,
            "sift": sift,
            "max_image_size": max_image_size,
            "extract_gpu": extract_gpu,
            "match_gpu": match_gpu,
            "strategy": strategy,
        }
    )


def note(
    store: Path,
    task: str,
    from_scratch: bool,
    pictures: str,
    max_bytes: int | None = None,
) -> str:
    """What the node writes to `NOTE`: its store, whose task this is, and the largest database it
    keeps."""
    said = {"store": str(store), "task": task, "from_scratch": from_scratch, "pictures": pictures}
    return json.dumps(said | {"max_bytes": max_bytes})


@dataclass
class Kept:
    """The stage's side: what the node holds, and what this solve leaves for it."""

    workdir: Path
    store: Path
    task: str
    from_scratch: bool
    pictures: str
    key: str = ""
    max_bytes: int | None = None

    @classmethod
    def of(cls, workdir: Path) -> Kept | None:
        """None where the node asks for nothing to be kept."""
        try:
            said = json.loads((workdir / NOTE).read_bytes())
            return cls(
                workdir,
                Path(said["store"]),
                said["task"],
                said["from_scratch"],
                said["pictures"],
                max_bytes=said.get("max_bytes"),
            )
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _say(self, **more: object) -> None:
        folder = self.workdir / OUTBOX
        folder.mkdir(exist_ok=True)
        said = {
            "key": self.key,
            "task": self.task,
            "from_scratch": self.from_scratch,
            "pictures": self.pictures,
            "reused": False,
        }
        (folder / RECORD).write_text(json.dumps(said | more))

    def take(self, key: str, into: Path) -> dict | None:
        """Copy the database kept under `key` to `into`; what was reported of its matching, or
        None where there is none to use. A pass from scratch takes only its own task's."""
        self.key = key
        kept = self.store / key
        try:
            self._say()
            if kept.is_symlink() or any((kept / n).is_symlink() for n in (RECORD, DATABASE)):
                return None
            record = json.loads((kept / RECORD).read_bytes())
            if record["key"] != key or (self.from_scratch and record["task"] != self.task):
                return None
            matched = record["matched"]
            shutil.copyfile(kept / DATABASE, into)
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("the kept matching could not be used: %s", exc)
            into.unlink(missing_ok=True)
            return None
        return matched

    def reused(self) -> None:
        """Say that the kept database serves this solve, so that the node keeps it longer."""
        try:
            self._say(reused=True)
        except OSError as exc:
            log.warning("the use of the kept matching could not be noted: %s", exc)

    def keep(self, database: Path, matched: dict) -> str | None:
        """Leave a copy of the database as matching made it, before placing touches it; why there
        is none otherwise. A copy that is not made costs a later solve its time, never this one."""
        folder = self.workdir / OUTBOX
        part = folder / f"{DATABASE}.part"
        try:
            size = database.stat().st_size
            why = None
            if self.max_bytes is not None and size > self.max_bytes:
                why = "over the size a node keeps"
            elif shutil.disk_usage(self.workdir).free - size < size + KEEP_MARGIN_BYTES:
                why = "too little room on the node's disk"
            if why:
                log.warning("the matching is not kept (%d bytes): %s", size, why)
                return why
            folder.mkdir(exist_ok=True)
            shutil.copyfile(database, part)
            self._say(matched=matched)
            os.replace(part, folder / DATABASE)
        except OSError as exc:
            log.warning("the matching could not be kept: %s", exc)
            part.unlink(missing_ok=True)
            return "the copy failed"
        return None


__all__ = ["KEEP_MARGIN_BYTES", "MATCH_CODE_VERSION", "Kept", "note", "pictures_hash", "step_key"]
