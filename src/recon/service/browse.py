"""Where the Studio may look on its own computer, and what a folder there holds.

A place is a root's id and a path under it. Nothing outside a root is listed, counted, shown or
imported (owner, 2026-12-25): the home folder, every attached card, disk and network mount,
`~/Recce/imports`, and each folder named with `--import-from`.
"""

from __future__ import annotations

import hashlib
import io
import os
import sys
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path

from PIL import ExifTags, Image, ImageOps

from recon import decode, develop, limits, video
from recon.safe import UnsafeNameError, resolve_within
from recon.service.importing import (
    IMPORT_SUFFIXES,
    SYSTEM_FOLDERS,
    embedded_preview,
    left_out,
)

# What macOS asks a person about before an app reads it; counting them unasked would raise the
# question behind a page that only lists places.
PROTECTED = ("Desktop", "Documents", "Downloads", "Pictures")
_PACKAGES = (".photoslibrary",)
MAX_FOLDERS = 500
SAMPLES = 6
MAX_VIDEOS = 50
COUNT_ENTRIES = 40_000
COUNT_S = 2.0
# How long an answer waits for a listing before it says the computer is waiting for permission.
LIST_WAIT_S = 5.0
PROBE_WAIT_S = 1.0
# How long a mount has to say it is there before it is shown as not answering.
MOUNT_WAIT_S = 2.0
# Volumes macOS mounts for itself: never a place photographs are.
_SYSTEM_VOLUMES = frozenset(
    {"Recovery", "Preboot", "VM", "Update", "Data", "xarts", "iSCPreboot", "Hardware"}
)
CARD_TTL_S = 30.0
THUMB_PX = 192
THUMB_CACHE = 300


def _others(count: int) -> dict:
    """The count of what is not supported, said only when there is some."""
    return {"not_supported": count} if count else {}


class NotAPlaceError(ValueError):
    """A place outside what the Studio may look at."""


@dataclass(frozen=True)
class Root:
    id: str
    path: Path
    label: str
    kind: str  # "volume" | "home" | "folder"
    answers: bool = True  # False: a dead share or a disk that hangs; nothing of it is opened


def _hidden_name(name: str) -> bool:
    low = name.lower()
    return name.startswith(".") or low in SYSTEM_FOLDERS or low.endswith(_PACKAGES)


def _id(prefix: str, path: Path) -> str:
    return f"{prefix}-{hashlib.sha256(str(path).encode('utf-8', 'surrogatepass')).hexdigest()[:12]}"


def _identity(path: Path) -> tuple[int, int] | None:
    # By device and file number: a file system that ignores case spells one folder two ways.
    try:
        found = path.stat()
    except (OSError, ValueError):
        return None
    return found.st_dev, found.st_ino


class Slow:
    """Work that may sit on a permission prompt or a dead network mount: on its own thread, and
    a second request for the same thing waits for that thread, not another."""

    def __init__(self, most: int = 8) -> None:
        self.most = most
        self._jobs: dict[object, tuple[threading.Thread, list, float]] = {}
        self._lock = threading.Lock()

    def _start(self, key: object, work: Callable[[], object]) -> tuple | None:
        with self._lock:
            job = self._jobs.get(key)
            if job is None:
                if sum(t.is_alive() for t, *_ in self._jobs.values()) >= self.most:
                    return None
                box: list = []

                def go() -> None:
                    try:
                        box.append((True, work()))
                    except Exception as exc:
                        box.append((False, exc))

                thread = threading.Thread(target=go, daemon=True)
                job = self._jobs[key] = (thread, box, time.monotonic())
                thread.start()
        return job

    def _finish(self, key: object, job: tuple | None, wait_s: float) -> tuple[bool, object]:
        if job is None:
            return False, None
        thread, box, began = job
        # Counted from the start: what has been silent this long already costs nothing more.
        thread.join(max(0.0, began + wait_s - time.monotonic()))
        if thread.is_alive():
            return False, None
        with self._lock:
            if self._jobs.get(key) is job:
                del self._jobs[key]
        ok, value = box[0]
        if not ok:
            raise value
        return True, value

    def run(self, key: object, work: Callable[[], object], wait_s: float) -> tuple[bool, object]:
        """(True, what `work` returned), or (False, None) while it has not returned."""
        return self._finish(key, self._start(key, work), wait_s)

    def run_all(self, work: dict, wait_s: float) -> dict:
        """What each piece of work returned, all at once; a piece that has not returned is left
        out, and one that raised returns None."""
        jobs = {key: self._start(key, one) for key, one in work.items()}
        out = {}
        for key, job in jobs.items():
            try:
                done, value = self._finish(key, job, wait_s)
            except OSError:
                done, value = True, None
            if done:
                out[key] = value
        return out


class _Budget:
    def __init__(self, entries: int | None = None, seconds: float | None = None) -> None:
        self.left = COUNT_ENTRIES if entries is None else entries
        self.until = time.monotonic() + (COUNT_S if seconds is None else seconds)

    def spend(self) -> bool:
        self.left -= 1
        return self.left >= 0 and time.monotonic() < self.until


def _described(name: str, path: Path) -> dict:
    """A video's row in a folder: its duration from the container's header, nothing decoded."""
    out: dict = {"name": name}
    if (seconds := video.container(path).get("duration_s")) is not None:
        out["duration_s"] = round(seconds, 1)
    return out


class Places:
    def __init__(
        self,
        mounts: list[Path],
        named: list[Path],
        excluded: Callable[[], list[Path]],
        mac: bool | None = None,
    ) -> None:
        """`mounts` are the folders whose children are mounted cards, disks and shares; `named`
        the folders of `--import-from`; `excluded` what is the Studio's own."""
        self.mounts = [Path(m) for m in mounts]
        self.named = [Path(n).expanduser() for n in named]
        self._excluded = excluded
        self.mac = sys.platform == "darwin" if mac is None else mac
        self.slow = Slow()
        self.mount_slow = Slow(most=64)
        self.list_wait_s = LIST_WAIT_S
        self.mount_wait_s = MOUNT_WAIT_S
        self._cards: dict[tuple, tuple[float, dict]] = {}

    @property
    def home(self) -> Path:
        return Path.home()

    # roots

    def _mounts(self) -> list[Root]:
        """What is under the mount folders, by name: no mount itself is touched."""
        parents = {os.path.abspath(m) for m in self.mounts}
        listings = self.mount_slow.run_all(
            {("names", str(m)): lambda m=m: sorted(os.listdir(m)) for m in self.mounts},
            self.mount_wait_s,
        )
        out = []
        for parent in self.mounts:
            for name in listings.get(("names", str(parent))) or []:
                path = os.path.abspath(parent / name)
                if not _hidden_name(name) and path not in parents:
                    out.append(Root(_id("v", Path(path)), Path(path), name, "volume"))
        return out

    def _folders(self) -> list[Root]:
        imports = self.home / "Recce" / "imports"
        return [
            Root("imports", imports, "Recce imports", "folder"),
            *(Root(_id("f", n), n, n.name or str(n), "folder") for n in self.named),
        ]

    @staticmethod
    def _look(root: Root) -> Path | None:
        """Where a mount or a named folder is; None when it is not one to show."""
        try:
            # A link under the mount folders is not a mount: /Volumes/Macintosh HD points at /.
            if (root.kind == "volume" and root.path.is_symlink()) or not root.path.is_dir():
                return None
            if root.kind == "volume" and root.path.name in _SYSTEM_VOLUMES:
                return None
            path = root.path.resolve()
        except OSError:
            return None
        return None if root.kind == "volume" and path == Path(path.anchor) else path

    def _probe(self, candidates: list[Root]) -> list[Root]:
        """The candidates that are there, and those that did not answer, marked so."""
        found = self.mount_slow.run_all(
            {("root", str(r.path)): lambda r=r: self._look(r) for r in candidates},
            self.mount_wait_s,
        )
        out, seen = [], set()
        for root in candidates:
            key = ("root", str(root.path))
            if key not in found:
                out.append(replace(root, answers=False))
            elif (path := found[key]) is not None and path not in seen:
                seen.add(path)
                out.append(replace(root, path=path))
        return out

    def volumes(self) -> list[Root]:
        return self._probe(self._mounts())

    def folders(self) -> list[Root]:
        return self._probe(self._folders())

    def _home_root(self) -> list[Root]:
        return [Root("home", self.home.resolve(), "Home", "home")] if self.home.is_dir() else []

    def roots(self) -> list[Root]:
        return [*self.volumes(), *self._home_root(), *self.folders()]

    def root(self, root_id: str) -> Root:
        """One root, without waiting on any other."""
        if root_id == "home":
            candidates = self._home_root()
        else:
            named = [r for r in (*self._mounts(), *self._folders()) if r.id == root_id]
            candidates = self._probe(named)
        if not candidates:
            raise NotAPlaceError("that place is not there")
        return candidates[0]

    # what may be looked at

    def _barred(self, root: Root) -> set[tuple[int, int]]:
        """The folders inside or at `root` that are never looked into. A root named inside one
        of them, as ~/Recce/imports is inside the catalog ~/Recce, is itself allowed."""
        out = set()
        folders = [Path(f) for f in (*self._excluded(), self.home / "Library")]
        # One on a dead disk is left out: nothing on that disk is looked at.
        found = self.mount_slow.run_all(
            {("own", str(f)): lambda f=f: (f.resolve(), _identity(f)) for f in folders},
            self.mount_wait_s,
        )
        for answer in found.values():
            if answer and answer[0] not in root.path.parents and answer[1]:
                out.add(answer[1])
        return out

    def skipper(self, root: Root) -> Callable[[Path], bool]:
        barred = self._barred(root)
        return lambda folder: _hidden_name(folder.name) or _identity(folder) in barred

    def resolve(self, root_id: str, rel: str = "") -> tuple[Root, Path]:
        """The root and the path of a place; NotAPlaceError for anything it may not look at,
        a link among it."""
        root = self.root(root_id)
        if not root.answers:
            raise NotAPlaceError("that disk does not answer")
        if "\x00" in rel or Path(rel).is_absolute():
            raise NotAPlaceError("not a path inside that place")
        parts = [p for p in rel.split("/") if p]
        if any(p in (".", "..") or _hidden_name(p) for p in parts):
            raise NotAPlaceError("not a folder the Studio looks into")
        barred = self._barred(root)
        path = root.path
        try:
            if _identity(path) in barred:
                raise NotAPlaceError("that is the Studio's own folder")
            for part in parts:
                path = path / part
                if path.is_symlink():
                    raise NotAPlaceError("links are not followed")
                if _identity(path) in barred:
                    raise NotAPlaceError("not a folder the Studio looks into")
            if parts:
                resolve_within(root.path, "/".join(parts))
        except (OSError, UnsafeNameError) as exc:
            raise NotAPlaceError("that path cannot be followed") from exc
        return root, path

    def locate(self, folder: Path) -> tuple[Root, str]:
        """The place a folder's own path is, the nearest root first."""
        roots = self.roots()
        # Said of the path's text first: following it onto a dead disk would not return.
        given = Path(os.path.abspath(folder))
        if any(r.path == given or r.path in given.parents for r in roots if not r.answers):
            raise NotAPlaceError("that disk does not answer")
        try:
            path = folder.resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            raise NotAPlaceError("that path cannot be followed") from exc
        holding = [r for r in roots if r.answers and (path == r.path or r.path in path.parents)]
        for root in sorted(holding, key=lambda r: len(r.path.parts), reverse=True):
            rel = "" if path == root.path else path.relative_to(root.path).as_posix()
            try:
                self.resolve(root.id, rel)
            except NotAPlaceError:
                continue
            return root, rel
        raise NotAPlaceError("outside what the Studio may import from")

    # listing

    def _protected(self, path: Path) -> bool:
        return (
            self.mac
            and path.name.lower() in (p.lower() for p in PROTECTED)
            and _identity(path.parent) == _identity(self.home)
        )

    def _entries(
        self, folder: Path, skip: Callable[[Path], bool]
    ) -> Iterator[tuple[str, Path, bool | None]]:
        """(name, path, is a folder) of what may be shown: folders, photographs and videos; with
        None what looks like one of those and is not taken, to be counted."""
        with os.scandir(folder) as found:
            for entry in found:
                path = Path(entry.path)
                folder_like = entry.is_dir(follow_symlinks=False)
                if not folder_like and left_out(path, entry.is_symlink()):
                    yield entry.name, path, None
                elif entry.name.startswith(".") or entry.is_symlink():
                    continue
                elif folder_like:
                    if not skip(path):
                        yield entry.name, path, True
                elif entry.is_file(follow_symlinks=False):
                    if path.suffix.lower() in IMPORT_SUFFIXES or video.is_video(path):
                        yield entry.name, path, False

    def count(self, folder: Path, skip: Callable[[Path], bool], budget: _Budget) -> dict:
        """The photographs and videos in a folder and every folder under it, as far as the
        budget goes."""
        photographs = raw = videos = others = 0
        complete = True
        todo = [folder]
        while todo and complete:
            where = todo.pop()
            if self._protected(where):
                complete = False
                continue
            try:
                for _, path, is_folder in self._entries(where, skip):
                    if not budget.spend():
                        complete = False
                        break
                    if is_folder is None:
                        others += 1
                    elif is_folder:
                        todo.append(path)
                    elif video.is_video(path):
                        videos += 1
                    else:
                        photographs += 1
                        raw += develop.is_raw(path)
            except OSError:
                complete = False
        return {
            "photographs": photographs,
            "raw": raw,
            "videos": videos,
            **_others(others),
            "complete": complete and not todo,
        }

    def _listing(self, root: Root, path: Path) -> dict:
        skip = self.skipper(root)
        folders, files = [], []
        others, cut = 0, False
        for seen, (name, found, is_folder) in enumerate(self._entries(path, skip)):
            if seen >= limits.LISTED_ENTRIES:
                cut = True
                break
            if is_folder is None:
                others += 1
                continue
            (folders if is_folder else files).append((name, found))
        folders.sort(key=lambda f: (f[0].casefold(), f[0]))
        files.sort(key=lambda f: (f[0].casefold(), f[0]))
        moving = [f for f in files if video.is_video(f[1])]
        files = [f for f in files if not video.is_video(f[1])]
        budget = _Budget()
        rows = [
            {"name": name, "path": found, **self.count(found, skip, budget)}
            for name, found in folders[:MAX_FOLDERS]
        ]
        here = {
            "photographs": len(files),
            "raw": sum(develop.is_raw(f) for _, f in files),
            "videos": len(moving),
            **_others(others),
        }
        truncated = cut or len(folders) > MAX_FOLDERS
        return {
            "here": here,
            "under": {
                "photographs": here["photographs"] + sum(r["photographs"] for r in rows),
                "raw": here["raw"] + sum(r["raw"] for r in rows),
                "videos": here["videos"] + sum(r["videos"] for r in rows),
                **_others(others + sum(r.get("not_supported", 0) for r in rows)),
                "complete": not truncated and all(r["complete"] for r in rows),
            },
            "folders": rows,
            "samples": [name for name, _ in files[:SAMPLES]],
            "videos": [_described(name, found) for name, found in moving[:MAX_VIDEOS]],
            "truncated": truncated,
        }

    def browse(self, root_id: str, rel: str = "") -> dict:
        parts = [p for p in rel.split("/") if p]
        empty = {
            "root": root_id,
            "rel": "/".join(parts),
            "path": "",
            "parent": "/".join(parts[:-1]) if parts else None,
            "state": "ok",
            "here": {"photographs": 0, "raw": 0, "videos": 0},
            "under": {"photographs": 0, "raw": 0, "videos": 0, "complete": False},
            "folders": [],
            "samples": [],
            "videos": [],
            "truncated": False,
        }
        root = self.root(root_id)
        if not root.answers:
            return {**empty, "path": str(root.path), "state": "unreadable"}
        root, path = self.resolve(root_id, rel)
        rel = empty["rel"]
        empty["path"] = str(path)
        try:
            done, found = self.slow.run(
                ("list", str(path)), lambda: self._listing(root, path), self.list_wait_s
            )
        except (FileNotFoundError, NotADirectoryError) as exc:
            raise NotAPlaceError("that folder is not there") from exc
        except OSError:
            return {**empty, "state": "unreadable"}
        if not done:
            return {**empty, "state": "waiting_permission"}
        folders = [
            {
                **{k: v for k, v in row.items() if k != "path"},
                "rel": "/".join([*parts, row["name"]]),
            }
            for row in found["folders"]
        ]
        return {**empty, **found, "folders": folders}

    # places

    def _a_photograph(self, folder: Path, skip: Callable[[Path], bool]) -> Path | None:
        """One photograph under a folder, a JPEG rather than a RAW: its EXIF is quicker to
        read."""
        budget = _Budget(entries=2000)
        todo = [folder]
        while todo:
            try:
                entries = sorted(self._entries(todo.pop(), skip))
            except OSError:
                continue
            files = [
                path
                for _, path, is_folder in entries
                if is_folder is False and not video.is_video(path)
            ]
            if files:
                return min(files, key=develop.is_raw)
            todo += [path for _, path, is_folder in entries if is_folder and budget.spend()]
        return None

    def _card(self, root: Root) -> dict:
        """A card's counts and camera."""
        dcim = root.path / "DCIM"
        key = (str(root.path), _identity(root.path), dcim.stat().st_mtime_ns)
        held = self._cards.get(key)
        if held and time.monotonic() - held[0] < CARD_TTL_S:
            return held[1]
        skip = self.skipper(root)
        counted = self.count(dcim, skip, _Budget())
        found = {k: counted[k] for k in ("photographs", "raw", "videos")}
        one = self._a_photograph(dcim, skip)
        if one and (camera := camera_of(one)):
            found["camera"] = camera
        self._cards = {k: v for k, v in self._cards.items() if k[0] != key[0]}
        self._cards[key] = (time.monotonic(), found)
        return found

    @staticmethod
    def _has_card(root: Root) -> bool:
        dcim = root.path / "DCIM"
        return not dcim.is_symlink() and dcim.is_dir()

    def _volume_places(self, volumes: list[Root], names_only: bool) -> list[dict]:
        answering = [] if names_only else [r for r in volumes if r.answers]
        cards = self.mount_slow.run_all(
            {("dcim", str(r.path)): lambda r=r: self._has_card(r) for r in answering},
            self.mount_wait_s,
        )
        out = []
        for root in volumes:
            place = {"root": root.id, "rel": "", "label": root.label, "kind": "volume"}
            key = ("dcim", str(root.path))
            if not root.answers or (root in answering and key not in cards):
                place["state"] = "unreadable"
            elif cards.get(key):
                place |= {"rel": "DCIM", "kind": "card"}
                try:
                    done, found = self.slow.run(
                        ("card", str(root.path)), lambda r=root: self._card(r), PROBE_WAIT_S
                    )
                except OSError:
                    done, found = False, None
                if done:
                    place |= found
            out.append(place)
        return sorted(out, key=lambda p: (p["kind"] != "card", p["label"].casefold()))

    def places(self, names_only: bool = False) -> list[dict]:
        """Cards first, then other mounts, the home folder and the named folders. Nothing macOS
        asks about under the home folder is opened here; with `names_only`, no mounted volume
        is either."""
        out = self._volume_places(self.volumes(), names_only)
        if self.home.is_dir():
            out.append({"root": "home", "rel": "", "label": "Home", "kind": "home"})
        for root in self.folders():
            place = {"root": root.id, "rel": "", "label": root.label, "kind": "folder"}
            out.append(place if root.answers else place | {"state": "unreadable"})
        for name in ("Pictures", "Desktop", "Downloads"):
            path = self.home / name
            if path.is_dir() and not path.is_symlink():
                out.append({"root": "home", "rel": name, "label": name, "kind": "folder"})
        return out


def camera_of(path: Path) -> str | None:
    """The camera's make and model from a photograph's EXIF."""
    try:
        return decode.call(read_camera, path)
    except (decode.DecodeError, decode.DecodeUnavailableError, OSError):
        return None


def read_camera(path: str) -> str | None:
    """`camera_of` in the decode worker."""
    path = Path(path)

    def read(source) -> str | None:
        held = source.getvalue() if isinstance(source, io.BytesIO) else source
        if limits.png_without_exif(held):
            return None
        try:
            limits.check_pixels(held)
            with Image.open(source) as im:
                exif = im.getexif()
        except Exception:  # any decoder error means there is no EXIF to read
            return None
        make, model = (
            str(exif.get(tag, "")).replace("\x00", "").strip()
            for tag in (ExifTags.Base.Make, ExifTags.Base.Model)
        )
        if not model.lower().startswith(make.split(" ")[0].lower()):
            model = f"{make} {model}"
        return model.strip()[:60] or None

    found = read(path)
    if found is None and develop.is_raw(path) and (preview := embedded_preview(path)):
        found = read(io.BytesIO(preview))
    return found


class Thumbnails:
    """Small JPEGs of files that are not in a project, held in memory and never written."""

    def __init__(self) -> None:
        self._held: OrderedDict[tuple, bytes] = OrderedDict()
        self._lock = threading.Lock()
        self._slots = threading.Semaphore(3)

    def get(self, path: Path) -> bytes | None:
        """None for a file that is no picture that can be shown."""
        try:
            found = path.stat()
        except OSError:
            return None
        if found.st_size > limits.PHOTOGRAPH_BYTES:
            return None
        key = (str(path), found.st_size, found.st_mtime_ns)
        with self._lock:
            if key in self._held:
                self._held.move_to_end(key)
                return self._held[key]
        with self._slots:
            try:
                made = self._make(path)
            except decode.DecodeUnavailableError:
                return None  # nothing is known of the file: asked again the next time
        # A file that cannot be shown is remembered as such: one that hangs costs its wait once.
        with self._lock:
            self._held[key] = made
            while len(self._held) > THUMB_CACHE:
                self._held.popitem(last=False)
        return made

    @staticmethod
    def _make(path: Path) -> bytes | None:
        try:
            return decode.call(make_thumbnail, path, limits.IMAGE_PIXELS)
        except (decode.DecodeError, OSError):
            return None


def make_thumbnail(path: str, most_pixels: int) -> bytes | None:
    """A browsed file's small JPEG, in the decode worker: the file is in no project yet."""
    path = Path(path)
    try:
        source: Path | io.BytesIO = path
        if develop.is_raw(path):
            preview = embedded_preview(path)
            if preview is None:
                return None
            limits.check_pixels(preview, what="the preview", most=most_pixels)
            source = io.BytesIO(preview)
        else:
            limits.check_pixels(path, what="the photograph", most=most_pixels)
        with Image.open(source) as im:
            im.draft("RGB", (THUMB_PX, THUMB_PX))
            small = ImageOps.exif_transpose(im).convert("RGB")
        small.thumbnail((THUMB_PX, THUMB_PX))
        out = io.BytesIO()
        small.save(out, "JPEG", quality=80)
    except Exception:  # decoders and LibRaw share no base class
        return None
    return out.getvalue()
