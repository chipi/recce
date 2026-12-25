"""Photographs taken from a video: what its container says, and the sharp frames of it.

`stage` runs in a short-lived limited process (recon.stages.child): a video is a file from
outside, and its decoder is native code. The container reader above it is plain Python with
bounded reads, so the Studio itself may ask a file its duration.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import struct
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

from PIL import ExifTags, Image

VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".mkv", ".avi"}

# Frames measured in each window: enough to step around a blurred one, few enough that a long
# video is not converted frame by frame.
CANDIDATES = 5
SHARPNESS_SIDE = 640
STILL_SIZE = (64, 36)
# Mean difference of two thumbnails, of 255, under which the camera stood still.
STILL_DIFFERENCE = 2.0
JPEG_QUALITY = 95
SHORT_S = 1.0
SHORT_SHARE = 0.02

_BMFF = (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip", b"pnot")
_MAX_BOXES = 4000
_MAX_META_BYTES = 64 * 1024
_EPOCH_1904 = datetime(1904, 1, 1, tzinfo=UTC)


class VideoError(ValueError):
    """The file is not a video that can be used; the message says why."""


def is_video(path: str | Path) -> bool:
    return Path(path).suffix.lower() in VIDEO_SUFFIXES


def looks_like_video(path: Path) -> bool:
    """Whether the file starts as its suffix says. FFmpeg guesses a format from the content, and
    a playlist under a video's name would have it open other files and addresses."""
    try:
        with path.open("rb") as f:
            head = f.read(12)
    except OSError:
        return False
    suffix = path.suffix.lower()
    if suffix == ".mkv":
        return head[:4] == b"\x1a\x45\xdf\xa3"
    if suffix == ".avi":
        return head[:4] == b"RIFF" and head[8:12] == b"AVI "
    return head[4:8] in _BMFF


# the container


def _boxes(f, start: int, end: int, budget: list[int]) -> Iterator[tuple[bytes, int, int]]:
    """(type, start of the body, end) of each box between two offsets."""
    pos = start
    while pos + 8 <= end and budget[0] > 0:
        budget[0] -= 1
        f.seek(pos)
        head = f.read(16)
        if len(head) < 8:
            return
        size, kind = struct.unpack(">I4s", head[:8])
        header = 8
        if size == 1 and len(head) == 16:
            size, header = struct.unpack(">Q", head[8:])[0], 16
        elif size == 0:
            size = end - pos
        if size < header:
            return
        yield kind, pos + header, min(pos + size, end)
        pos += size


def _read(f, start: int, end: int) -> bytes:
    f.seek(start)
    return f.read(max(0, min(end - start, _MAX_META_BYTES)))


def _movie_header(body: bytes, out: dict) -> None:
    long = body[:1] == b"\x01"
    need = 32 if long else 20
    if len(body) < need:
        return
    created = struct.unpack_from(">Q" if long else ">I", body, 4)[0]
    scale, length = struct.unpack_from(">IQ" if long else ">II", body, 20 if long else 12)
    if scale and length not in (0, 2**32 - 1, 2**64 - 1):
        out["duration_s"] = length / scale
    if created:
        try:
            when = _EPOCH_1904 + timedelta(seconds=created)
        except OverflowError:
            return
        if 1990 <= when.year < 2100:
            out.setdefault("created", when.replace(tzinfo=None))


def _wall_clock(text: str) -> datetime | None:
    try:
        return datetime.strptime(text[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None


def _key_names(body: bytes) -> list[str]:
    names, pos = [], 8
    while pos + 8 <= len(body):
        size = struct.unpack_from(">I", body, pos)[0]
        if size < 8:
            break
        names.append(body[pos + 8 : pos + size].decode("utf-8", "replace"))
        pos += size
    return names


def _values(f, start: int, end: int, budget: list[int]) -> dict[int, str]:
    """Each value by the place of its key in the list of names, counted from 1."""
    found: dict[int, str] = {}
    for index, a, b in _boxes(f, start, end, budget):
        for kind, c, d in _boxes(f, a, b, budget):
            if kind == b"data":
                text = _read(f, c + 8, d).decode("utf-8", "replace")
                found[int.from_bytes(index, "big")] = text.strip("\x00 ")
    return found


def _apple_keys(f, start: int, end: int, budget: list[int], out: dict) -> None:
    """QuickTime's `meta`: a list of key names, and the values by their place in it."""
    # ISO's `meta` has four bytes of version before its boxes; QuickTime's has none.
    if _read(f, start + 4, start + 8) != b"hdlr":
        start += 4
    keys: list[str] = []
    values: dict[int, str] = {}
    for kind, a, b in _boxes(f, start, end, budget):
        if kind == b"keys":
            keys = _key_names(_read(f, a, b))
        elif kind == b"ilst":
            values = _values(f, a, b, budget)
    named = {name: values.get(i) for i, name in enumerate(keys, 1)}
    for key, field in (("make", "make"), ("model", "model")):
        if said := named.get(f"com.apple.quicktime.{key}"):
            out[field] = said[:64]
    # The camera's own clock with its zone; the movie header's is in UTC.
    if when := _wall_clock(named.get("com.apple.quicktime.creationdate") or ""):
        out["created"] = when


def _movie(f, start: int, end: int, budget: list[int], out: dict) -> None:
    for kind, a, b in _boxes(f, start, end, budget):
        if kind == b"mvhd":
            _movie_header(_read(f, a, b), out)
        elif kind == b"meta":
            _apple_keys(f, a, b, budget, out)
        elif kind == b"udta":
            # A GoPro writes its firmware and its telemetry here, and no make anywhere.
            if any(inner in (b"FIRM", b"GPMF") for inner, _, _ in _boxes(f, a, b, budget)):
                out.setdefault("make", "GoPro")


def container(path: Path) -> dict:
    """What the file says of itself: `duration_s`, `created` (the camera's wall clock), `make`,
    `model`; each absent when unsaid. MP4 and QuickTime only; empty for any other."""
    out: dict = {}
    budget = [_MAX_BOXES]
    try:
        with path.open("rb") as f:
            end = os.fstat(f.fileno()).st_size
            for kind, a, b in _boxes(f, 0, end, budget):
                if kind == b"moov":
                    _movie(f, a, b, budget, out)
    except (OSError, struct.error, ValueError):
        return out
    return out


# the frames


def _grey(frame):
    import cv2

    grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    scale = SHARPNESS_SIDE / max(grey.shape)
    if scale < 1:
        grey = cv2.resize(grey, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return grey


def sharpness(grey) -> float:
    import cv2

    return float(cv2.Laplacian(grey, cv2.CV_64F).var())


def _exif(said: dict, offset_s: float, tag: str) -> Image.Exif:
    """The lens names the video: frames of one video are one camera to the reconstruction, which
    estimates its focal length, and two videos are two."""
    exif = Image.Exif()
    detail: dict = {ExifTags.Base.LensModel: f"video {tag}"}
    for base, key in ((ExifTags.Base.Make, "make"), (ExifTags.Base.Model, "model")):
        if said.get(key):
            exif[base] = said[key].encode("ascii", "replace").decode()
    if created := said.get("created"):
        when = created + timedelta(seconds=offset_s)
        detail[ExifTags.Base.DateTimeOriginal] = when.strftime("%Y:%m:%d %H:%M:%S")
        detail[ExifTags.Base.SubsecTimeOriginal] = f"{when.microsecond // 1000:03d}"
    exif[ExifTags.IFD.Exif] = detail
    return exif


class _Keeper:
    """The sharpest frame of each window, unless it shows what the last one kept shows."""

    def __init__(self, out: Path, params: dict, said: dict) -> None:
        self.out, self.params, self.said = out, params, said
        self.frames: list[dict] = []
        self.best: tuple | None = None
        self.last = None

    def offer(self, frame, index: int, offset_s: float) -> None:
        grey = _grey(frame)
        score = sharpness(grey)
        if self.best is None or score > self.best[0]:
            self.best = (score, frame, grey, index, offset_s)

    def flush(self) -> None:
        import cv2
        import numpy as np

        if self.best is None:
            return
        _, frame, grey, index, offset_s = self.best
        self.best = None
        small = cv2.resize(grey, STILL_SIZE, interpolation=cv2.INTER_AREA).astype(np.int16)
        if self.last is not None and float(np.abs(small - self.last).mean()) < STILL_DIFFERENCE:
            return
        self.last = small
        name = f"{self.params['stem']}_f{index:06d}.jpg"
        Image.fromarray(frame[:, :, ::-1]).save(
            self.out / name,
            "JPEG",
            quality=JPEG_QUALITY,
            exif=_exif(self.said, offset_s, self.params["tag"]),
        )
        self.frames.append({"file": name, "index": index, "offset_s": round(offset_s, 3)})
        if shutil.disk_usage(self.out).free < self.params["reserve_bytes"]:
            raise VideoError("the disk is too full for the frames of this video")


def _progress(path: Path, looked: int, kept: int, of: int | None) -> None:
    part = path.with_suffix(".part")
    part.write_text(json.dumps({"looked": looked, "kept": kept, "of": of}))
    os.replace(part, path)


def _open(path: Path, params: dict):
    """(the capture, its nominal rate, its stated duration or None)."""
    import cv2

    if not looks_like_video(path):
        raise VideoError("not a video that can be read")
    cap = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG)
    if not cap.isOpened():
        raise VideoError("not a video that can be read")
    cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)
    pixels = cap.get(cv2.CAP_PROP_FRAME_WIDTH) * cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
    if pixels > params["max_pixels"]:
        raise VideoError(
            f"its frames are {pixels / 1e6:.0f} megapixels, over the limit of"
            f" {params['max_pixels'] / 1e6:g}"
        )
    fps = cap.get(cv2.CAP_PROP_FPS)
    fps = fps if math.isfinite(fps) and 1 <= fps <= 1000 else 30.0
    count = cap.get(cv2.CAP_PROP_FRAME_COUNT)
    duration = count / fps if math.isfinite(count) and count > 0 else None
    return cap, fps, duration


def _too_long(seconds: float, most: float) -> None:
    if seconds > most:
        raise VideoError(f"the video is longer than {most / 60:g} minutes, the most for one")


def extract(path: Path, out: Path, params: dict, progress: Path) -> dict:
    """Write the frames of `path` into `out` as JPEG; returns what was done.

    `params`: `frames_per_second`, `max_frames`, `stem` and `tag` for the names and the camera,
    `max_seconds`, `max_pixels`, `reserve_bytes`."""
    import cv2

    cap, fps, duration = _open(path, params)
    said = container(path)
    duration = duration or said.get("duration_s")
    if duration:
        _too_long(duration, params["max_seconds"])
    window = 1 / params["frames_per_second"]
    if duration:
        # A long video is sampled more thinly, so that its end is not left out.
        window = max(window, duration / params["max_frames"])
    step = max(1, round(fps * window / CANDIDATES))
    of = math.ceil(duration / window) if duration else None
    keeper = _Keeper(out, params, said)
    index, slot, looked, seen = -1, 0, 0, -1.0
    while len(keeper.frames) < params["max_frames"] and cap.grab():
        index += 1
        at = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
        # A container with no or broken timestamps is counted by its nominal rate.
        seen = at if math.isfinite(at) and at > seen else seen + 1 / fps if index else 0.0
        _too_long(max(seen, index / 240), params["max_seconds"])
        now = int(seen / window + 1e-6)
        if now != slot:
            keeper.flush()
            slot = now
            _progress(progress, looked, len(keeper.frames), of)
        if index % step == 0:
            ok, frame = cap.retrieve()
            if ok:
                looked += 1
                keeper.offer(frame, index, seen)
    if len(keeper.frames) < params["max_frames"]:
        keeper.flush()
    cap.release()
    if not keeper.frames:
        raise VideoError("no frame of it can be read")
    _progress(progress, looked, len(keeper.frames), of)
    out = {
        "frames": keeper.frames,
        "looked": looked,
        "duration_s": round(duration or seen, 2),
        "created": said["created"].isoformat() if said.get("created") else None,
    }
    # Short of the stated length by more than rounding, without the frame limit having stopped
    # it: the file is cut off or damaged.
    enough = len(keeper.frames) >= params["max_frames"]
    if duration and not enough and seen < duration - max(SHORT_S, SHORT_SHARE * duration):
        out["ends_early_s"] = round(max(seen, 0.0), 2)
    return out


def stage(inputs: dict[str, Path], params: dict, workdir: Path) -> dict[str, Path]:
    """`extract` as recon.stages.child runs it: frames in `workdir/frames`."""
    # FFmpeg guesses a format from the content: a crafted container must not have it open an
    # address. OpenCV reads this as `key;value` pairs when it opens a file.
    os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "protocol_whitelist;file"
    out = workdir / "frames"
    out.mkdir(exist_ok=True)
    made = extract(inputs["video"], out, params, workdir / "progress.json")
    manifest = workdir / "frames.json"
    manifest.write_text(json.dumps(made))
    return {"manifest": manifest}


__all__ = [
    "VIDEO_SUFFIXES",
    "VideoError",
    "container",
    "extract",
    "is_video",
    "looks_like_video",
    "sharpness",
    "stage",
]
