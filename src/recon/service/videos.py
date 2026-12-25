"""Videos among the files an import is given: which are new, and the frames of one.

The video is the original: it is kept once in the project, under the run that first read it, and
that run's header names it. Its frames are photographs of a run of their own. A video whose
frames were taken is remembered with the other imported files, so that one deleted from the
project stays out."""

from __future__ import annotations

import errno
import hashlib
import json
import logging
import os
import shutil
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from recon import limits, video
from recon.capture_set import sha256_file
from recon.project import Project, imported, inventory, mounts
from recon.project.store import flush
from recon.safe import UnsafeNameError, safe_name
from recon.service import adding
from recon.stages import child, external

log = logging.getLogger("recon.service")

_CHUNK = 1 << 20
_PROGRESS_S = 1.0


@dataclass
class Job:
    """One video to read: the file, the name it is known by, and how its frames are chosen."""

    path: Path
    name: str
    settings: dict
    defaults: bool
    # What a folder's file is remembered by; none for a sender's staged copy, which is moved
    # into the project instead of copied.
    key: imported.Key | None = None
    # What the inventory says of the video once held: `unverified` when its sender gave no hash.
    status: str = "verified"
    # The sha256 of a staged copy as it was received.
    expected: str | None = None


@dataclass
class _Held:
    run: str | None = None  # the run whose folder holds the video
    file: str | None = None
    settings: dict | None = None
    complete: bool = False
    frames: set[str] = field(default_factory=set)


def why_unreadable(path: Path) -> str | None:
    """Why an import would not take this video, found without decoding it."""
    try:
        size = path.stat().st_size
    except OSError as exc:
        return f"could not be read: {exc.strerror or exc}"[:300]
    if size > limits.VIDEO_BYTES:
        most = limits.VIDEO_BYTES / 1024**3
        return f"the video is larger than {most:g} GB, the most for one"
    return None if video.looks_like_video(path) else "not a video that can be read"


def holdings(project: Project) -> dict[str, _Held]:
    """By sha256, the videos the project's runs say they took frames from."""
    with project.db() as conn:
        headers = conn.execute("select id, header from runs order by rowid").fetchall()
    out: dict[str, _Held] = {}
    for run, header in headers:
        said = json.loads(header or "{}").get("video")
        if not isinstance(said, dict) or not isinstance(said.get("sha256"), str):
            continue
        held = out.setdefault(said["sha256"], _Held())
        if held.file is None and said.get("file"):
            held.run, held.file = run, said["file"]
        held.settings = held.settings or said.get("settings")
        held.complete |= bool(said.get("complete"))
        held.frames |= set(said.get("frames") or [])
    return out


class _Seen:
    """The files remembered as taken in: a video among them is known without reading it."""

    def __init__(self, project: Project) -> None:
        with project.db() as conn:
            self.rows = imported.seen(conn)
            self.gone = set(imported.deleted(conn))
        self.hashes = {sha for rows in self.rows.values() for sha, _ in rows}
        self.sizes = {key[1] for key in self.rows}

    def sha_of(self, path: Path) -> str | None:
        """The file's hash where it may be one taken in; None for a file that is new."""
        key = adding.file_key(path)
        if key is None or key[1] not in self.sizes:
            return None
        edge = imported.edge_sha256(path)
        for sha, known_edge in self.rows.get(key, []):
            if edge is not None and known_edge == edge:
                return sha
        try:
            return sha256_file(path)
        except OSError:
            return None


def sort_videos(
    project: Project,
    paths: list[Path],
    include_deleted: bool,
    hashes: dict[Path, str] | None = None,
) -> adding.Sorted:
    """Sort videos as `adding.sort_files` sorts photographs. A video whose frames a person has
    deleted is left out as deleted until `include_deleted` asks for them."""
    held, seen = holdings(project), _Seen(project)
    out = adding.Sorted(gone=seen.gone)
    twins = adding.Twins(hashes)
    for path in paths:
        sha = hashes[path] if hashes is not None else seen.sha_of(path)
        found = held.get(sha) if sha else None
        lost = bool(found and found.frames & seen.gone)
        if found and found.complete and not lost:
            out.already.append(path)
        elif (lost or (found is None and sha in seen.hashes)) and not include_deleted:
            out.deleted.append(path)
        elif why := why_unreadable(path):
            out.unreadable.append((path, why))
        elif twins.of(path):
            out.already.append(path)
        else:
            out.add.append(path)
    return out


# reading one


class _Run:
    """What a video's run says of the reading, in the header the import page polls."""

    def __init__(self, project: Project, run_id: str, job: Job, settings: dict) -> None:
        self.project, self.run_id = project, run_id
        self.said = {
            "name": job.name,
            "state": "copying",
            "looked": 0,
            "kept": 0,
            "settings": settings,
            "defaults": job.defaults,
        }

    def report(self, **fields) -> None:
        self.said.update(fields)
        header = self.project.run(self.run_id)["header"]
        self.project.update_run_header(
            self.run_id, {"import": {**header.get("import", {}), "video": self.said}}
        )


def _file_name(name: str) -> str:
    try:
        return safe_name(name[-120:], max_len=130)
    except UnsafeNameError:
        return f"video{Path(name).suffix.lower()}"


def move_file(source: Path, target: Path) -> None:
    """`os.replace`, or across disks a copy that is read back before the source goes."""
    try:
        os.replace(source, target)
        return
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
    part = target.with_name(target.name + ".part")
    try:
        shutil.copyfile(source, part)
        flush(part)
        if sha256_file(part) != sha256_file(source):
            raise OSError("the copy of the video reads back differently")
        os.replace(part, target)
        flush(target.parent)
        source.unlink()
    finally:
        part.unlink(missing_ok=True)


def video_path(project: Project, run_id: str, name: str) -> Path:
    """Where a run keeps the video it reads."""
    return project.originals_dir(run_id) / "video" / _file_name(name)


def _bring_in(job: Job, target: Path, stop: threading.Event) -> str:
    """The video into the project at `target`; its sha256. A staged copy is moved, a folder's
    file is copied and read back."""
    target.parent.mkdir(parents=True, exist_ok=True)
    size = job.path.stat().st_size
    if size > limits.VIDEO_BYTES:
        raise video.VideoError("the video is larger than the most for one")
    moved = job.key is None
    # A staged copy on the originals' own disk takes no room to move.
    stays = moved and mounts.same_device(job.path, target.parent)
    if not stays and size > shutil.disk_usage(target.parent).free - limits.FREE_RESERVE_BYTES:
        raise video.VideoError("the disk is too full for this video")
    if moved:
        move_file(job.path, target)
    digest = hashlib.sha256()
    part = target.with_name(target.name + ".part")
    try:
        with (target if moved else job.path).open("rb") as source:
            out = None if moved else part.open("wb")
            try:
                while chunk := source.read(_CHUNK):
                    if stop.is_set():
                        raise external.StoppedError
                    digest.update(chunk)
                    if out:
                        out.write(chunk)
            finally:
                if out:
                    out.close()
        if not moved:
            part.replace(target)
        flush(target)
        flush(target.parent)
        if not moved and sha256_file(target) != digest.hexdigest():
            target.unlink()
            raise OSError("the copy of the video reads back differently")
    finally:
        part.unlink(missing_ok=True)
    return digest.hexdigest()


def _extract(run: _Run, source: Path, params: dict, work: Path, stop: threading.Event) -> dict:
    """The frames of `source` in `work/frames`, made by a limited child; what it did."""
    done = threading.Event()

    def follow() -> None:
        while not done.wait(_PROGRESS_S):
            try:
                said = json.loads((work / "progress.json").read_bytes())
                run.report(looked=said["looked"], kept=said["kept"], of=said["of"])
            except (OSError, ValueError, KeyError):
                continue

    follower = threading.Thread(target=follow, name="video-progress", daemon=True)
    follower.start()
    try:
        made = child.run(
            "video/frames",
            {"video": source},
            params,
            work,
            memory_gb=limits.VIDEO_MEMORY_GB,
            time_s=limits.VIDEO_DECODE_S,
            stop=stop,
            entry="recon.video:stage",
        )
    finally:
        done.set()
        follower.join()
    return json.loads(made["manifest"].read_bytes())


def _reason(exc: Exception) -> str:
    """What to say of a video that could not be read, without the child's type name."""
    text = str(exc)
    for kind in ("VideoError: ", "LimitError: "):
        text = text.removeprefix(kind)
    return text[:300]


def _record(project: Project, run_id: str, kept: dict | None, said: dict) -> None:
    """The run header's `video`, and the video's own line in the inventory when this run's
    folder is the one that holds it."""
    project.update_run_header(run_id, {"video": said})
    if kept:
        with project.db() as conn:
            inventory.put(conn, "import", run_id, [kept])


def _remember(project: Project, job: Job, sha: str, size: int, edge: str | None) -> None:
    key = job.key or (job.name, size, 0)
    adding.remember(project, [(key, sha, edge)])


def take(
    project: Project,
    run_id: str,
    job: Job,
    stop: threading.Event,
    store: Callable[[list[Path], dict[Path, tuple[str, int]], str], int],
) -> str:
    """Read one video into its run: "done", or "cancelled", "refused" (the file is no video that
    can be used) or "failed". A staged copy of one that is not done goes back where it was.

    `store(frames, sources, sha256)` stores the frames as the run's photographs and returns how
    many could not be stored; `sources` gives each frame the video's sha256 and its index."""
    held = holdings(project)
    run = _Run(project, run_id, job, job.settings)
    work = project.catalog_layout.where(f".uploads/video-{run_id}")
    target = video_path(project, run_id, job.name)
    try:
        if stop.is_set():
            raise external.StoppedError
        run.report()
        project.layout.require("originals", write=True)
        project.layout.require("caches", write=True)
        sha = _bring_in(job, target, stop)
        if job.expected and sha != job.expected:
            raise OSError("the staged copy changed: it is not what was received")
        size = target.stat().st_size
        edge = imported.edge_sha256(target)
        # A video read before is read as it was then, so that its frames are the same files.
        before = held.get(sha)
        settings = (before and before.settings) or job.settings
        work.mkdir(parents=True, exist_ok=True)
        params = {
            **settings,
            "stem": target.stem[:100],
            "tag": sha[:8],
            "max_seconds": limits.VIDEO_SECONDS,
            "max_pixels": limits.IMAGE_PIXELS,
            "reserve_bytes": limits.FREE_RESERVE_BYTES,
        }
        run.report(state="reading", settings=settings)
        made = _extract(run, target, params, work, stop)
        frames = [work / "frames" / f["file"] for f in made["frames"]]
        sources = {p: (sha, f["index"]) for p, f in zip(frames, made["frames"], strict=True)}
        hashes = [sha256_file(p) for p in frames]

        said = {"name": job.name, "sha256": sha, "bytes": size, "settings": settings}
        kept = None
        elsewhere = before and before.run != run_id and before.file
        elsewhere = elsewhere and project.stored(before.run, before.file)
        if elsewhere and elsewhere.is_file():
            said["stored_in"] = before.run
        else:
            relative = f"video/{target.name}"
            said["file"] = relative
            kept = inventory.row(relative, "video", job.status, sha, bytes=size)
        _record(project, run_id, kept, said | {"frames": hashes, "complete": False})
        run.report(
            state="storing",
            looked=made["looked"],
            kept=len(frames),
            of=None,
            duration_s=made["duration_s"],
        )
        failed = store(frames, sources, sha)
        cancelled = stop.is_set()
        if "stored_in" in said:
            _drop_copy(job, target, done=not cancelled and not failed)
        if not cancelled and not failed:
            _record(project, run_id, None, said | {"frames": hashes, "complete": True})
            _remember(project, job, sha, size, edge)
        state = "cancelled" if cancelled else "failed" if failed else "done"
        if state == "done" and (short := made.get("ends_early_s")) is not None:
            said_of = f"{_clock(short)} of {_clock(made['duration_s'])}"
            run.report(state="done_short", reason=f"the video ends early at {said_of}")
        else:
            run.report(state=state)
        return state
    except external.StoppedError:
        _give_up(job, target)
        run.report(state="cancelled")
        return "cancelled"
    except Exception as exc:
        # One video that cannot be read does not end the import.
        reason = _reason(exc)
        refused = _unusable(exc)
        log.log(logging.WARNING if refused else logging.ERROR, "importing %s: %s", job.path, exc)
        _give_up(job, target)
        state = "refused" if refused else "failed"
        run.report(state=state, reason=reason)
        return state
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _drop_copy(job: Job, target: Path, done: bool) -> None:
    """A second copy of a video another run keeps goes only once its frames are in: until then
    it may be the one they are taken from."""
    if not done:
        _give_up(job, target)
        return
    target.unlink()
    if not any(target.parent.iterdir()):
        target.parent.rmdir()


def _unusable(exc: Exception) -> bool:
    """Whether the file itself is why: no video, or one over a limit. A crash, a time or memory
    limit and a full disk say nothing about it, and it can be read again."""
    said = str(exc)
    if "disk is too full" in said:
        return False
    if isinstance(exc, video.VideoError):
        return True
    return isinstance(exc, child.StageError) and said.startswith(("VideoError:", "LimitError:"))


def _clock(seconds: float) -> str:
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes:02d}:{seconds:02d}"


def _give_up(job: Job, target: Path) -> None:
    """The project keeps no video it has no frames of. A staged copy goes back where it was:
    its sender may have nothing else."""
    if not target.is_file():
        return
    if job.key is None:
        if job.path != target:
            move_file(target, job.path)
        else:
            return
    else:
        target.unlink()
    if not any(target.parent.iterdir()):
        target.parent.rmdir()


def rehome(project: Project, run_id: str) -> None:
    """Before a run is deleted: a video it keeps that other runs' frames came from moves to one
    of them, which keeps it from then on."""
    mine = project.run(run_id)["header"].get("video") or {}
    if not mine.get("file") or not mine.get("sha256"):
        return
    others = [
        other
        for other in project.run_ids()
        if other != run_id
        and (project.run(other)["header"].get("video") or {}).get("sha256") == mine["sha256"]
    ]
    source = project.stored(run_id, mine["file"])
    if not others or source is None or not source.is_file():
        return
    heir = others[0]
    project.layout.require("originals", write=True)
    target = project.originals_dir(heir) / mine["file"]
    target.parent.mkdir(parents=True, exist_ok=True)
    move_file(source, target)
    flush(target.parent)
    for other in (*others, run_id):
        said = project.run(other)["header"]["video"]
        said.pop("stored_in", None)
        said.pop("file", None)
        said |= {"file": mine["file"]} if other == heir else {"stored_in": heir}
        project.update_run_header(other, {"video": said})
    with project.db() as conn:
        conn.execute(
            "update inventory set scope_id = ? where scope_id = ? and item_id = ?"
            " and role = 'video'",
            (heir, run_id, mine["file"]),
        )


__all__ = ["Job", "holdings", "sort_videos", "take", "why_unreadable"]
