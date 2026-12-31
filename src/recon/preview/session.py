"""The preview engine: one photograph at a time into a growing model.

A photograph with a usable device pose is placed at that pose the moment it lands, and its depth,
when it has some, is fused into a TSDF surface (ADR-0001). Every photograph is then reduced to a
working size, gets COLMAP SIFT features and is matched against neighbours (chosen by prior pose
when it has one, else the latest photographs).

With a device pose the photograph is registered at that pose in one reconstruction, COLMAP's
incremental triangulator makes points from its matches with no adjustment of any pose, and its
tracks confirm it or flag it, one photograph at a time (ADR-0002). Without a device pose it joins a
sparse model through pycolmap's `IncrementalMapper`, which is then the only way it is placed. A
photograph that does not join or is not confirmed is held and retried after later ones and at
`end_run`. See RC-04 §4.

Placing a photograph takes milliseconds and matching it a second or more, so they are separate
calls: `place`, then `match` (in placement order), with `refresh_surface` when `surface_due`. The
three may run on different threads; `add_photo` runs them in turn. Locks are taken in the order
model, refresh, surface, state; a reader takes model, so it waits for the match in flight.
"""

import dataclasses
import logging
import math
import threading
import time
from pathlib import Path

import numpy as np
import pycolmap
from pi_heif import register_heif_opener
from PIL import Image

from recon import decode, lens, limits
from recon import gaps as gap_rules
from recon import model as model_view
from recon import quality as quality_state
from recon import surface as surf
from recon.capture_set import CaptureSetError
from recon.model import Pose
from recon.preview import compute, device_model
from recon.preview.types import Event, PhotoMeta, RunHeader
from recon.service.stopping import PREVIEW_S

log = logging.getLogger("recon.preview")
register_heif_opener()
pycolmap.logging.minloglevel = 2  # COLMAP logs INFO per photo; the preview reports by events

PAIRS_PER_PHOTO = 20
MAX_VIEW_ANGLE_DEG = 90.0
# Partners by "centre" (the nearest cameras) or "look_at" (the nearest points the cameras look at:
# centre plus the photograph's median LiDAR depth along its view; matching plan step 3).
PARTNERS_BY = "centre"
LOOK_AT_MAX_VIEW_ANGLE_DEG = 60.0
MAX_FEATURES = 4000
# SIFT's first octave: -1 doubles the working image before the first octave (COLMAP's default).
SIFT_FIRST_OCTAVE = -1
# Threads and the GPU come from `recon.preview.compute` (every core but one by default). The old
# single thread was measured on 8 photographs of 320 x 240, where start-up dominated; at 1600 px
# and 20 partners a photograph, matching runs pairs in parallel (plan 2026-12-23, step 2).
# A preview seeds on a modest baseline: a hand-held walk gives small angles between neighbours.
INIT_MIN_TRI_ANGLE_DEG = 8.0
INIT_MIN_INLIERS = 40
MAX_SEED_TRIES = 6
ABS_POSE_MIN_INLIERS = 15
# The surface is re-extracted after this many fused photographs or this many seconds, whichever
# comes first, and always at the end of a run.
SURFACE_EVERY_PHOTOS = 5
SURFACE_EVERY_S = 3.0
# The browser copy merges vertices on this grid; the gap rules read the full surface.
SURFACE_DISPLAY_M = 0.04
COVERAGE_SAMPLE_M = 0.05
# Matching a photograph costs about 1.3 s on a laptop core (ARKitScenes 42444858, 300 photos at
# 2 a second): it fell 51 s behind. With more than this many waiting behind it, a photograph the
# device placed is left unchecked, so confirmation stays seconds behind the walk.
MATCH_BACKLOG_MAX = 3


def _solved_lens(comps: dict) -> dict:
    """The lens model and the median solved focal length, as a share of the long side so that it
    holds at any working size, of the largest component; {} without one."""
    largest = max(comps.values(), key=lambda r: r.num_reg_images(), default=None)
    ids = [] if largest is None else largest.reg_image_ids()
    cameras = [largest.camera(largest.image(i).camera_id) for i in ids]
    if not cameras:
        return {}
    share = np.median([c.mean_focal_length() / max(c.width, c.height) for c in cameras])
    return {"model": cameras[0].model.name, "focal_share": round(float(share), 3)}


class PreviewError(RuntimeError):
    """A photograph or run the preview cannot take at all."""


def choose_pairs(
    index: int, photos: list[PhotoMeta], k: int = PAIRS_PER_PHOTO, eligible=None
) -> list[int]:
    """Indices of earlier photographs to match photograph `index` against.

    With a prior on both: the k nearest by camera position among those looking the same way
    (optical axes within 90 degrees). Otherwise the k most recent. Never every other photograph.
    `eligible`, when given, holds the indices that may be chosen (those with features).
    """
    me = photos[index]
    earlier = [j for j in range(index) if eligible is None or j in eligible]
    if me.pose is not None:
        look = PARTNERS_BY == "look_at"
        max_angle = LOOK_AT_MAX_VIEW_ANGLE_DEG if look else MAX_VIEW_ANGLE_DEG
        mine = _look_at(me) if look else me.pose.centre
        ranked = []
        for j in earlier:
            other = photos[j]
            if other.pose is None:
                continue
            if _angle_deg(me.pose.view_direction, other.pose.view_direction) > max_angle:
                continue
            ranked.append((math.dist(mine, _look_at(other) if look else other.pose.centre), j))
        if ranked:
            return [j for _, j in sorted(ranked)[:k]]
    return list(earlier)[-k:]


_DEPTH_CACHE: dict[Path, float] = {}
# Without depth, a photograph is taken to look this far.
LOOK_AT_DEFAULT_M = 1.5


def _median_depth(path: Path | None) -> float:
    if path is None:
        return LOOK_AT_DEFAULT_M
    if path not in _DEPTH_CACHE:
        try:
            d = np.asarray(Image.open(path, formats=("PNG",))).astype(np.float32) / 1000.0
            valid = d[(d > 0.1) & (d < 10)]
            _DEPTH_CACHE[path] = float(np.median(valid)) if valid.size else LOOK_AT_DEFAULT_M
        except OSError:
            _DEPTH_CACHE[path] = LOOK_AT_DEFAULT_M
    return _DEPTH_CACHE[path]


def _look_at(photo: PhotoMeta) -> tuple[float, float, float]:
    depth = _median_depth(photo.depth_path)
    c, v = photo.pose.centre, photo.pose.view_direction
    return (c[0] + v[0] * depth, c[1] + v[1] * depth, c[2] + v[2] * depth)


def _angle_deg(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return math.degrees(math.acos(max(-1.0, min(1.0, dot))))


class PreviewSession:
    """A running preview of one project's capture; Contract 1 of the E2E-1 build plan, amended.

    Runs: `start_run(run_id, header)` declares how a run's poses and intrinsics are read; photos
    name their run in `PhotoMeta.run_id`; a photo of an undeclared run opens it with no header, and
    such a run cannot carry a `pose_record` (the engine never assumes a convention).
    `frame_name` names the frame the priors live in unless a run's header names one.
    """

    def __init__(
        self, workdir: Path, working_long_side: int = 1600, frame_name: str = "priors"
    ) -> None:
        self.workdir = Path(workdir)
        self.working_long_side = working_long_side
        self.frame_name = frame_name
        self._images_dir = self.workdir / "images"
        self._images_dir.mkdir(parents=True, exist_ok=True)
        self._db_path = self.workdir / "database.db"
        self._photos: list[PhotoMeta] = []
        self._by_key: dict[str, PhotoMeta] = {}
        self._names: dict[str, str] = {}
        self._image_ids: dict[str, int] = {}
        self._runs: dict[str, RunHeader] = {}
        self._run_order: list[str] = []
        self._conversions: list[dict] = []
        self._comps: list[pycolmap.Reconstruction] = []
        # A component is drawn when True: the device's own, never an image-made one with priors.
        self._comp_aligned: list[bool] = []
        # The reconstruction of device-posed photographs, an entry of `_comps`; made on the first.
        self._device_ci: int | None = None
        # Per device-posed photograph, what its tracks said at the last judgement.
        self._verdicts: dict[str, device_model.Verdict] = {}
        self._failed_seeds: set[tuple[int, int]] = set()
        self._held: dict[str, dict] = {}
        self._skipped: set[str] = set()
        self._emitted_points: set[tuple[int, int]] = set()
        # The device reconstruction's point table, and the point ids changed since it was read.
        self._table_cache = model_view.PointTableCache()
        self._changed: set[int] = set()
        self._ended = False
        self._received: dict[str, float] = {}
        self._latency: dict[str, dict] = {}
        self._gap_tracker = gap_rules.GapTracker()
        self._rec_id = "rec-" + model_view.short_id(str(self.workdir))
        self._announced: set[str] = set()
        self._surface: surf.Surface | None = None
        self._surface_mesh = None
        self._coverage: surf.Coverage | None = None
        self._coverage_tracker = surf.CoverageTracker(COVERAGE_SAMPLE_M)
        self._edge_tracker = surf.EdgeTracker()
        self._boundary = np.zeros((0, 3))
        self._boundary_kind = np.zeros(0, int)
        self._surface_version = 0
        self._surface_views = 0
        self._views: list = []
        # Whom the gaps speak to; the Studio sets it from the project's workflow.
        self.capture_mode = "phone"
        self._fused_since = 0
        # Counted from creation: a first extraction from one photograph is all holes.
        self._extracted_at = time.monotonic()
        self._depth_m: dict[str, float] = {}
        self._floor_z: float | None = None
        # model: pycolmap's database and components, the gap tracker; held through a match.
        # state: the photograph lists and every dict beside them; held for moments.
        self._model_lock = threading.RLock()
        self._state_lock = threading.RLock()
        self._surface_lock = threading.Lock()
        # One refresh at a time: the coverage and edge trackers are not thread-safe.
        self._refresh_lock = threading.Lock()

    def start_run(self, run_id: str, header: dict | None = None) -> None:
        """Declare a run: its pose convention, frame, clock and depth registration."""
        with self._state_lock:
            if run_id in self._runs:
                raise PreviewError(f"run {run_id} already started")
            self._runs[run_id] = RunHeader.from_dict(header)
            self._run_order.append(run_id)

    def drop_run(self, run_id: str) -> None:
        """Forget a run that had no photographs; one with photographs stays."""
        with self._model_lock, self._state_lock:
            if run_id not in self._runs or any(p.run_id == run_id for p in self._photos):
                return
            del self._runs[run_id]
            self._run_order.remove(run_id)
            before = self._run_order[-1] if self._run_order else None
            self._gap_tracker.forget_run(run_id, before)

    def add_photo(self, image_path: Path, meta: PhotoMeta, on_event=None) -> list[Event]:
        """Take one photograph: place it, refresh the surface when due, then match it.

        `on_event`, when given, receives the placement and surface events as soon as they exist,
        before matching starts; they are then not repeated in the returned list.
        """
        early = self.place(image_path, meta)
        if self.surface_due():
            early += self.refresh_surface()
        if on_event is not None and early:
            on_event(early)
            early = []
        return early + self.match(meta.uid)

    def place(
        self, image_path: Path, meta: PhotoMeta, received: float | None = None
    ) -> list[Event]:
        """Store the photograph and, with a usable prior, place it and fuse its depth.

        `received` is the `time.monotonic()` of its arrival, which the latency record counts from;
        by default, now.
        """
        received = time.monotonic() if received is None else received
        with self._state_lock:
            if meta.run_id not in self._runs:
                self.start_run(meta.run_id)
            if meta.uid in self._names:
                raise PreviewError(f"{meta.uid} was already added")
            meta = self._ingest_pose(meta)
            # The first usable pose makes the frame metric: the limited photographs that came
            # before it, which the snapshot now draws, are placed by event too.
            earlier = (
                [p.uid for p in self._photos if p.pose is not None and not p.prior_usable]
                if meta.prior_usable and not self._has_priors
                else []
            )
            name = f"{len(self._photos):06d}.jpg"
            self._prepare_image(Path(image_path), meta, name)
            self._photos.append(meta)
            self._by_key[meta.uid] = meta
            self._names[meta.uid] = name
            self._received[meta.uid] = received
            self._ended = False
            self._run_order = [r for r in self._run_order if r != meta.run_id] + [meta.run_id]
        if not meta.prior_usable:
            # A pose with limited or lost tracking is drawn where the device put it, marked
            # untrusted, until the images place the photograph; its depth is not fused.
            if meta.pose is None or not self._has_priors:
                return []
            return [self._placed_event(meta.uid)]
        self._fuse(meta, name)
        return [*(self._placed_event(u) for u in earlier), self._placed_event(meta.uid)]

    def match(self, uid: str, behind: int = 0) -> list[Event]:
        """Features, matching and registration for a placed photograph, then the gaps.

        `behind` is how many photographs wait to be matched after this one; past
        `MATCH_BACKLOG_MAX` a photograph the device placed is skipped for now, held as
        `not_checked`, and matched later by `catch_up` (when the matcher is idle) or at the end of
        its run.
        """
        with self._model_lock:
            with self._state_lock:
                index = next(i for i, p in enumerate(self._photos) if p.uid == uid)
                meta, name = self._photos[index], self._names[uid]
                if behind > MATCH_BACKLOG_MAX and meta.prior_usable:
                    self._skipped.add(uid)
                    held = {"type": "photo_held", "photo_id": meta.photo_id}
                    return [{**held, "run_id": meta.run_id, "reason": "not_checked"}]
                self._skipped.discard(uid)
            steps: dict[str, float] = {}
            mark = time.monotonic()

            def lap(step: str) -> None:
                nonlocal mark
                now = time.monotonic()
                steps[step] = round(now - mark, 3)
                mark = now

            iid = self._extract(name, meta)
            lap("extract")
            with self._state_lock:
                self._image_ids[uid] = iid
            self._match(index)
            lap("match")
            events = self._register_pending(trigger=uid)
            lap("register")
            gaps_event = self._gaps_event()
            lap("gaps")
            gaps_event.update(photo_id=meta.photo_id, run_id=meta.run_id)
            with self._state_lock:
                gaps_event["latency_s"] = time.monotonic() - self._received[uid]
                record = self._latency_record(uid)
                record["received_to_gaps_s"] = gaps_event["latency_s"]
                record["match_steps_s"] = steps
            events.append(gaps_event)
            return events

    def release(self) -> None:
        """Let go of the fused surface, for a Studio that stops. Open3D ends a process with exit
        code 1 when a tensor grid is alive as it ends, and a thread frozen at that moment can
        hold this session."""
        held = self._surface_lock.acquire(timeout=PREVIEW_S)
        try:
            if not held:
                log.warning("the surface is still in use after %s s: let go anyway", PREVIEW_S)
            self._surface = None
        finally:
            if held:
                self._surface_lock.release()

    def surface_due(self) -> bool:
        with self._surface_lock:
            if not self._fused_since:
                return False
            return self._fused_since >= SURFACE_EVERY_PHOTOS or (
                time.monotonic() - self._extracted_at >= SURFACE_EVERY_S
            )

    def surface_due_in(self) -> float | None:
        """Seconds until the clock makes a refresh due; None when nothing new is fused."""
        with self._surface_lock:
            if not self._fused_since:
                return None
            if self._fused_since >= SURFACE_EVERY_PHOTOS:
                return 0.0
            return max(0.0, SURFACE_EVERY_S - (time.monotonic() - self._extracted_at))

    def gaps_event(self) -> Event:
        """The current gap list as an event, for a caller that refreshed the surface."""
        return self._gaps_event()

    def catch_up(self, limit: int | None = 1) -> list[Event]:
        """Matches photographs skipped while the matcher was behind, oldest first: `limit` of them,
        or all with `limit=None`. The live view stays fast while the phone sends faster than the
        matcher keeps up; nothing stays unchecked once it has caught up."""
        events: list[Event] = []
        done = 0
        while limit is None or done < limit:
            with self._state_lock:
                waiting = [p.uid for p in self._photos if p.uid in self._skipped]
            if not waiting:
                break
            events += self.match(waiting[0], behind=0)
            done += 1
        return events

    def skipped_count(self) -> int:
        with self._state_lock:
            return len(self._skipped)

    def end_run(self, run_id: str | None = None) -> list[Event]:
        """Every skipped photograph matched, global adjustment, a last retry of held photographs,
        and the run's gap verdicts."""
        events = self.catch_up(limit=None)
        with self._model_lock:
            return events + self._end_run(run_id)

    def _end_run(self, run_id: str | None) -> list[Event]:
        run_id = run_id or (self._run_order[-1] if self._run_order else None)
        if run_id not in self._runs:
            raise PreviewError(f"run {run_id} was never started")
        events: list[Event] = []
        self._ended = True
        if self._comps:
            events += self._register_pending(trigger=None)
            self._refine_globally()
        events += self.refresh_surface()
        with self._state_lock:
            self._run_order = [r for r in self._run_order if r != run_id] + [run_id]
        self._gap_tracker.strict = True
        try:
            self.gaps()
        finally:
            self._gap_tracker.strict = False
        self._gap_tracker.finalise(run_id)
        events.append(self._gaps_event())
        events.append({"type": "run_ended", "run_id": run_id})
        return events

    def snapshot(self) -> dict:
        with self._model_lock:
            with self._state_lock:
                photos, image_ids = list(self._photos), self._drawn_ids()
                depth_m, latencies = dict(self._depth_m), self.latencies()
                surface = (
                    {
                        "version": self._surface_version,
                        "file": "products/surface.glb",
                        "views": self._surface_views,
                    }
                    if self._surface_version
                    else None
                )
                floor_z = self._floor_z
            snap = model_view.snapshot(
                self._visible(),
                photos,
                image_ids,
                scale_state=self.scale_state,
                frame=self._frame_brief(),
                place_by_prior=self._aligned,
            )
            visible = self._visible()
            solved = _solved_lens(visible)
            snap["points"] = model_view.points_payload(
                visible, self._kept_points(model_view.point_ids(visible))
            )
            snap["unaligned"] = self._unaligned()
            held = self._held_view()
            with self._state_lock:
                metas = {uid: self._by_key[uid] for uid in held if uid in self._by_key}
            # What the photo_held events said, so a reload or a reconnecting phone still has it.
            snap["held"] = [
                {"photo_id": m.photo_id, "run_id": m.run_id, "reason": held[uid].get("reason")}
                for uid, m in metas.items()
            ]
        snap["surface"] = surface
        snap["floor_z"] = floor_z
        if solved:
            snap["lens"] = solved
        snap["latency"] = quality_state.latency_summary(latencies)
        for cam in snap["cameras"]:
            cam["depth_m"] = depth_m.get(f"{cam['run_id']}/{cam['photo_id']}")
            self._annotate(cam)
        return snap

    def gaps(self) -> dict:
        with self._model_lock:
            current = self._run_order[-1] if self._run_order else None
            return gap_rules.build_gaps(self._inputs(), self._gap_tracker, self._rec_id, current)

    def quality(self) -> dict:
        with self._model_lock:
            q = quality_state.build_quality(self._inputs())
            q["registration"]["agreement_with_device"] = self._agreement()
            return q

    def _agreement(self) -> list[dict]:
        """The device-posed photographs as their tracks judge them (ADR-0002)."""
        if self._device_ci is None:
            return []
        verdicts = list(self._verdicts.values())
        counted = [v.median_px for v in verdicts if v.confirmed and v.median_px is not None]
        return [
            {
                "component": self._device_ci,
                "cameras": self._comps[self._device_ci].num_reg_images(),
                "confirmed": sum(v.confirmed for v in verdicts),
                "flagged": sum(not v.confirmed for v in verdicts),
                "median_reprojection_px": float(np.median(counted)) if counted else None,
                "agrees": all(v.confirmed for v in verdicts),
            }
        ]

    def datasheet(self) -> dict:
        with self._model_lock:
            return quality_state.build_datasheet(self._inputs(), self._rec_id)

    def latencies(self) -> list[dict]:
        """Per photograph: seconds from receipt to registered and to gaps updated.

        `source_pixels` is the size decoded and reduced; a figure from small frames understates
        the cost of 12 MP HEICs and must say so beside it.
        """
        with self._state_lock:
            return [dict(v) for v in self._latency.values()]

    @property
    def scale_state(self) -> str:
        return "metric-from-priors" if self._aligned else "arbitrary"

    @property
    def conversions(self) -> list[dict]:
        return [dict(c) for c in self._conversions]

    def _latency_record(self, uid: str) -> dict:
        with self._state_lock:
            if uid not in self._latency:
                meta = next(p for p in self._photos if p.uid == uid)
                self._latency[uid] = {
                    "photo_id": meta.photo_id,
                    "run_id": meta.run_id,
                    "source_pixels": meta.width * meta.height,
                    "working_long_side": self.working_long_side,
                    "received_to_placed_s": None,
                    "received_to_registered_s": None,
                    "received_to_gaps_s": None,
                }
            return self._latency[uid]

    def _ingest_pose(self, meta: PhotoMeta) -> PhotoMeta:
        """Convert a wire pose by the run's declared convention and record the conversion."""
        if meta.pose is not None and meta.pose_record is not None:
            raise PreviewError(f"{meta.uid}: give pose or pose_record, not both")
        if meta.pose_record is None:
            return meta
        conv = self._runs[meta.run_id].pose_convention
        if conv is None:
            raise PreviewError(f"{meta.uid}: run {meta.run_id} declares no pose_convention")
        try:
            pose = Pose.from_wire(meta.pose_record, conv)
        except (KeyError, TypeError, ValueError, CaptureSetError) as exc:
            raise PreviewError(f"{meta.uid}: unreadable pose: {exc}") from exc
        note = {
            "what": "pose_convention",
            "run_id": meta.run_id,
            "from": f"{conv.direction},{conv.camera_axes},{conv.world_up}",
            "to": "camera_to_world,opencv,+z",
        }
        if not any(c == note for c in self._conversions):
            self._conversions.append(note)
        return dataclasses.replace(meta, pose=pose, pose_record=None)

    def _scale_of(self, meta: PhotoMeta) -> float:
        return min(1.0, self.working_long_side / max(meta.width, meta.height))

    def _prepare_image(self, src: Path, meta: PhotoMeta, name: str) -> None:
        try:
            limits.check_pixels(src, what=f"{meta.uid}: the photograph")
            with decode.open_still(src) as im:
                im.load()
                scale = self._scale_of(meta)
                working = (round(meta.width * scale), round(meta.height * scale))
                # A developed rendition arrives at the working size already.
                if im.size not in ((meta.width, meta.height), working):
                    raise PreviewError(
                        f"{meta.uid}: decoded {im.size}, meta says {meta.width}x{meta.height}"
                    )
                if im.size != working:
                    im = im.resize(working, Image.Resampling.LANCZOS)
                im.convert("RGB").save(self._images_dir / name, quality=95)
        except (
            OSError,
            limits.LimitError,
            decode.DecodeError,
            decode.DecodeUnavailableError,
            Image.DecompressionBombError,
        ) as exc:
            raise PreviewError(f"{meta.uid}: unreadable image: {exc}") from exc

    def _principal_point_offset(self, meta: PhotoMeta) -> float:
        """COLMAP puts the top-left pixel centre at (0.5, 0.5); a `centre` run puts it at (0, 0)."""
        origin = self._runs[meta.run_id].intrinsics_origin
        offset = 0.5 if origin == "centre" else 0.0
        if offset:
            note = {
                "what": "principal_point",
                "run_id": meta.run_id,
                "from": "pixel_centre_origin",
                "to": "colmap_corner_origin",
                "offset_px": offset,
            }
            if note not in self._conversions:
                self._conversions.append(note)
        return offset

    def _extract(self, name: str, meta: PhotoMeta) -> int:
        scale = self._scale_of(meta)
        w, h = round(meta.width * scale), round(meta.height * scale)
        off = self._principal_point_offset(meta)
        # One focal length: a pinhole with fx != fy is within a pixel or two of it on phones.
        focal = scale * (meta.fx + meta.fy) / 2
        reader = pycolmap.ImageReaderOptions()
        reader.camera_model = lens.PREVIEW_MODEL
        reader.camera_params = f"{focal},{scale * (meta.cx + off)},{scale * (meta.cy + off)},0"
        extraction = pycolmap.FeatureExtractionOptions()
        extraction.sift.max_num_features = MAX_FEATURES
        extraction.sift.first_octave = SIFT_FIRST_OCTAVE
        hw = compute.current()
        extraction.use_gpu = hw.gpu
        extraction.num_threads = hw.threads
        extraction.max_image_size = max(w, h)
        pycolmap.extract_features(
            self._db_path,
            self._images_dir,
            image_names=[name],
            camera_mode=pycolmap.CameraMode.PER_IMAGE,
            reader_options=reader,
            extraction_options=extraction,
            device=hw.device,
        )
        db = pycolmap.Database.open(self._db_path)
        try:
            found = db.read_image_with_name(name)
            if found is None:
                raise PreviewError(f"{meta.uid}: feature extraction wrote nothing")
            return int(found.image_id)
        finally:
            db.close()

    def _match(self, index: int) -> None:
        with self._state_lock:
            photos = list(self._photos)
            eligible = {i for i, p in enumerate(photos) if p.uid in self._image_ids}
        partners = choose_pairs(index, photos, eligible=eligible)
        if not partners:
            return
        mine = self._names[self._photos[index].uid]
        pairs = self.workdir / "pairs.txt"
        lines = (f"{self._names[self._photos[j].uid]} {mine}\n" for j in partners)
        pairs.write_text("".join(lines), encoding="utf-8")
        matching = pycolmap.FeatureMatchingOptions()
        hw = compute.current()
        matching.use_gpu = hw.gpu
        matching.num_threads = hw.threads
        pairing = pycolmap.ImportedPairingOptions()
        pairing.match_list_path = str(pairs)
        pycolmap.match_image_pairs(
            self._db_path,
            matching_options=matching,
            pairing_options=pairing,
            device=hw.device,
        )

    def _mapper(self):
        db = pycolmap.Database.open(self._db_path)
        try:
            cache = pycolmap.DatabaseCache.create(db, pycolmap.DatabaseCacheOptions())
        finally:
            db.close()
        return cache, pycolmap.IncrementalMapper(cache)

    def _options(self) -> pycolmap.IncrementalMapperOptions:
        opts = pycolmap.IncrementalMapperOptions()
        opts.init_min_num_inliers = INIT_MIN_INLIERS
        opts.init_min_tri_angle = INIT_MIN_TRI_ANGLE_DEG
        opts.abs_pose_min_num_inliers = ABS_POSE_MIN_INLIERS
        opts.num_threads = compute.current().threads
        return opts

    def _triangulation_options(self) -> pycolmap.IncrementalTriangulatorOptions:
        tri = pycolmap.IncrementalTriangulatorOptions()
        # With the default, a two-photograph model has no points at all and a third cannot join.
        tri.ignore_two_view_tracks = False
        return tri

    def _register_pending(self, trigger: str | None) -> list[Event]:
        """Join what can join the existing components, then seed new ones from what is left."""
        cache, mapper = self._mapper()
        opts = self._options()
        ba = pycolmap.BundleAdjustmentOptions()
        tri = self._triangulation_options()
        newly: list[str] = []
        for ci, recon in enumerate(list(self._comps)):
            if ci == self._device_ci:
                continue
            mapper.begin_reconstruction(recon)
            newly += self._join_all(cache, mapper, opts, ba, tri)
            mapper.end_reconstruction(False)
        while (seeded := self._seed(cache, mapper, opts, ba, tri)) is not None:
            newly += seeded
        self._triangulate_at_device_poses(cache, mapper, opts, trigger)
        del mapper, cache
        registered = self._registered_ids()
        todo = [p.uid for p in self._matched() if self._image_ids[p.uid] not in registered]
        for uid in todo:
            self._note_hold(uid)
        return self._events_for(newly, todo, trigger)

    def _triangulate_at_device_poses(self, cache, mapper, opts, trigger: str | None) -> None:
        """Register the photographs that can be at their device poses, triangulate, and judge.

        A photograph with no verified pair yet (the first of a run) is registered once a later
        one gives it some. No pose is adjusted. The flagged photographs the trigger was matched
        with are judged again, on the tracks it added; at the end of a run (no trigger) every
        flagged one is. A photograph with a pose whose tracking was limited or lost is not
        trusted at it: once the model has points, its pose is solved from its own tracks
        (`register_next_image`, no adjustment) and it is placed by the images.
        """
        new = [
            p
            for p in self._matched()
            if trigger is not None
            and p.prior_usable
            and p.uid not in self._verdicts
            and cache.exists_image(self._image_ids[p.uid])
        ]
        taken = self._registered_ids()
        limited = [
            p
            for p in self._matched()
            if p.pose is not None
            and not p.prior_usable
            and self._has_priors
            and self._image_ids[p.uid] not in taken
            and cache.exists_image(self._image_ids[p.uid])
        ]
        if not new and not (limited and self._device_ci is not None):
            if trigger is None:
                self._judge([u for u, v in self._verdicts.items() if not v.confirmed])
            return
        recon = self._device_recon()
        # COLMAP's default skips tracks of two photographs: they confirm nothing here (a pose moved
        # along the baseline fits one) and each only adds a point for the gap rules to read.
        tri = pycolmap.IncrementalTriangulatorOptions()
        mapper.begin_reconstruction(recon)
        for meta in new:
            iid = self._image_ids[meta.uid]
            device_model.register(recon, iid, meta.pose)
            mapper.triangulate_image(tri, iid)
            recon.extract_colors_for_image(iid, self._images_dir)
        if recon.num_points3D():
            for meta in limited:
                iid = self._image_ids[meta.uid]
                if mapper.register_next_image(opts, iid):
                    mapper.triangulate_image(tri, iid)
                    recon.extract_colors_for_image(iid, self._images_dir)
        recon.update_point_3d_errors()
        self._changed |= mapper.get_modified_points3D()
        mapper.clear_modified_points3D()
        mapper.end_reconstruction(False)
        if trigger is None:
            flagged = [u for u, v in self._verdicts.items() if not v.confirmed]
        else:
            index = next(i for i, p in enumerate(self._photos) if p.uid == trigger)
            partners = choose_pairs(index, self._photos, eligible=self._eligible())
            flagged = [u for j in partners if (u := self._photos[j].uid) in self._verdicts]
        self._judge([*flagged, *(p.uid for p in new)])

    def _judge(self, uids: list[str]) -> None:
        for uid in uids:
            verdict = self._verdicts.get(uid)
            # A confirmed photograph stays confirmed: only a flagged or new one is judged.
            if verdict is None or not verdict.confirmed:
                judged = device_model.judge(self._comps[self._device_ci], self._image_ids[uid])
                with self._state_lock:
                    self._verdicts[uid] = judged

    def _device_recon(self) -> pycolmap.Reconstruction:
        # The model lock is held; `place` and the readers take the state lock alone, so the
        # lists they walk change under it (lock order: model, refresh, surface, state).
        if self._device_ci is None:
            with self._state_lock:
                self._comps.append(pycolmap.Reconstruction())
                self._comp_aligned.append(True)
                self._device_ci = len(self._comps) - 1
        return self._comps[self._device_ci]

    def _eligible(self) -> set[int]:
        return {i for i, p in enumerate(self._photos) if p.uid in self._image_ids}

    def _join_all(self, cache, mapper, opts, ba, tri) -> list[str]:
        """Try every unregistered photo; a join can unlock another, so repeat until no progress."""
        joined: list[str] = []
        progress = True
        while progress:
            progress = False
            registered = self._registered_ids()
            for p in self._sfm_matched():
                iid = self._image_ids[p.uid]
                # An image with no verified pair is not in the cache; the mapper cannot take it.
                if iid in registered or not cache.exists_image(iid):
                    continue
                if self._join(mapper, opts, ba, tri, iid):
                    joined.append(p.uid)
                    progress = True
                    registered.add(iid)
        return joined

    def _seed(self, cache, mapper, opts, ba, tri) -> list[str] | None:
        """Start a new component from the best unregistered pair, then join what it can.

        The scene splits when a gap in the walk breaks the chain of overlaps; a photograph that
        stays held may still have neighbours among the other held photographs.
        """
        registered = self._registered_ids()
        mine = {self._image_ids[p.uid] for p in self._sfm_matched()}
        pairs = sorted(
            (
                (n, a, b)
                for (a, b), n in model_view.all_verified_pairs(self._db_path).items()
                if n >= INIT_MIN_INLIERS
                and a in mine
                and b in mine
                and a not in registered
                and b not in registered
                and (a, b) not in self._failed_seeds
                and cache.exists_image(a)
                and cache.exists_image(b)
            ),
            reverse=True,
        )
        by_id = {v: k for k, v in self._image_ids.items()}
        for _, a, b in pairs[:MAX_SEED_TRIES]:
            recon = pycolmap.Reconstruction()
            mapper.begin_reconstruction(recon)
            pair = mapper.find_initial_image_pair(opts, a, b)
            # Given a pair it cannot use, COLMAP may return another from the whole database,
            # which here could be device-posed photographs: those are not this model's.
            if pair is not None and not set(pair[0]) <= mine:
                pair = None
            if pair is not None:
                (id1, id2), cam2_from_cam1 = pair
                mapper.register_initial_image_pair(opts, id1, id2, cam2_from_cam1)
                mapper.triangulate_image(tri, id1)
                mapper.triangulate_image(tri, id2)
                mapper.iterative_global_refinement(5, 0.005, opts, ba, tri, False)
            if pair is None or {id1, id2} - {int(i) for i in recon.reg_image_ids()}:
                mapper.end_reconstruction(True)
                self._failed_seeds.add((a, b))
                continue
            with self._state_lock:
                self._comps.append(recon)
                self._comp_aligned.append(False)
            joined = [by_id[id1], by_id[id2], *self._join_all(cache, mapper, opts, ba, tri)]
            mapper.end_reconstruction(False)
            return joined
        return None

    def _join(self, mapper, opts, ba, tri, image_id: int) -> bool:
        if not mapper.register_next_image(opts, image_id):
            return False
        mapper.triangulate_image(tri, image_id)
        mapper.iterative_local_refinement(2, 0.001, opts, ba, tri, image_id)
        return True

    def _note_hold(self, uid: str) -> None:
        entry = self._held.setdefault(uid, {"trials": 0, "since": len(self._photos)})
        entry["trials"] += 1
        entry["reason"] = model_view.not_joined_reason(
            self._db_path, self._image_ids, uid, self._registered_ids()
        )["reason_code"]

    def _flagged(self) -> set[str]:
        """Device-posed photographs whose tracks do not confirm them; they stay at the device."""
        return {u for u, v in self._verdicts.items() if not v.confirmed}

    def _drawn_ids(self) -> dict[str, int]:
        """Image ids, less the flagged photographs (not confirmed)."""
        flagged = self._flagged()
        return {u: i for u, i in self._image_ids.items() if u not in flagged}

    def _matched(self) -> list[PhotoMeta]:
        """Photographs that have been through `match`; later ones are placed only."""
        with self._state_lock:
            return [p for p in self._photos if p.uid in self._image_ids]

    def _sfm_matched(self) -> list[PhotoMeta]:
        """The matched photographs the incremental mapper places: those with no pose at all, or,
        when no photograph has a usable pose, those whose pose is untrusted."""
        return [
            p
            for p in self._matched()
            if not p.prior_usable and (p.pose is None or not self._has_priors)
        ]

    def _registered_ids(self) -> set[int]:
        return {int(i) for r in self._comps for i in r.reg_image_ids()}

    def _comp_of(self, uid: str) -> int | None:
        iid = self._image_ids[uid]
        for ci, recon in enumerate(self._comps):
            if recon.exists_image(iid) and recon.image(iid).has_pose:
                return ci
        return None

    def _visible(self) -> dict[int, pycolmap.Reconstruction]:
        """Components in the one frame the scene draws: with priors, only those aligned to them."""
        has_priors = any(p.pose is not None for p in self._photos)
        return {
            ci: recon
            for ci, recon in enumerate(self._comps)
            if not has_priors or self._comp_aligned[ci]
        }

    @property
    def _has_priors(self) -> bool:
        return any(p.prior_usable for p in self._photos)

    @property
    def _aligned(self) -> bool:
        """In a metric frame: the device's, or a component aligned to it."""
        return self._has_priors or any(self._comp_aligned)

    def _events_for(self, newly: list[str], todo: list[str], trigger: str | None) -> list[Event]:
        now = time.monotonic()
        for uid in newly:
            self._held.pop(uid, None)
        changed = []
        for uid, verdict in self._verdicts.items():
            if verdict.confirmed:
                self._held.pop(uid, None)
                continue
            entry = self._held.setdefault(uid, {"trials": 0, "since": len(self._photos)})
            if entry.get("reason") != verdict.reason:
                changed.append(uid)
            entry["reason"] = verdict.reason
        for uid in newly:
            self._latency_record(uid)["received_to_registered_s"] = now - self._received[uid]
            self._comps[self._comp_of(uid)].extract_colors_for_image(
                self._image_ids[uid], self._images_dir
            )
        events: list[Event] = []
        if self._has_priors:
            events += self._confirmed_events()
        else:
            visible = self._visible()
            events += [
                self._registered_event(uid) for uid in newly if self._comp_of(uid) in visible
            ]
        # Every photograph newly flagged in this pass, or flagged for another reason than
        # before, not only the one that arrived; and the arrival if it did not join.
        for uid in [*changed, *([trigger] if trigger in todo and trigger not in changed else [])]:
            meta = self._by_key[uid]
            events.append(
                {
                    "type": "photo_held",
                    "photo_id": meta.photo_id,
                    "run_id": meta.run_id,
                    "reason": self._held[uid]["reason"],
                }
            )
        return events

    def _registered_event(self, uid: str) -> Event:
        comps = self._visible()
        ci = self._comp_of(uid)
        cam = model_view.camera_dict(comps, self._photos, self._image_ids, uid)
        ids = model_view.point_ids({ci: comps[ci]}) - self._emitted_points
        self._emitted_points |= ids
        return {
            "type": "photo_registered",
            "camera": cam,
            "new_points": model_view.points_payload(comps, ids),
            "latency_s": self._latency[uid]["received_to_registered_s"],
        }

    def _camera(self, uid: str, visible: dict | None = None) -> dict:
        """A camera on the wire, with the median depth its photograph saw (or None)."""
        cam = model_view.camera_dict(
            self._visible() if visible is None else visible,
            self._photos,
            self._drawn_ids(),
            uid,
            place_by_prior=self._aligned,
        )
        cam["depth_m"] = self._depth_m.get(uid)
        return self._annotate(cam)

    def _annotate(self, cam: dict) -> dict:
        """What the tracks say about a camera. At the device pose the images' offset is nil, so
        `agreement_m` is None and `reprojection_px`, the median over its counted tracks, stands
        for it. `tracking_limited` marks a pose the device itself did not trust: until the images
        place the photograph it is drawn there, untrusted (`placed_by: device`, not confirmed)."""
        key = f"{cam['run_id']}/{cam['photo_id']}"
        verdict = self._verdicts.get(key)
        meta = self._by_key.get(key)
        limited = meta is not None and meta.pose is not None and not meta.prior_usable
        cam["tracking_limited"] = limited
        if limited and cam["position"] is None and self._aligned:
            wire = meta.pose.to_wire()
            cam["placed_by"] = "device"
            cam["position"], cam["orientation"] = wire["position"], wire["orientation"]
        if cam["component"] is not None and cam["component"] == self._device_ci:
            cam["agreement_m"] = None
        counted = verdict is not None and verdict.confirmed and verdict.median_px is not None
        cam["reprojection_px"] = round(verdict.median_px, 3) if counted else None
        return cam

    def _placed_event(self, uid: str) -> Event:
        """The photograph at the device's pose, before any matching (ADR-0001)."""
        with self._state_lock:
            cam = self._camera(uid, visible={})
            latency = time.monotonic() - self._received[uid]
            self._latency_record(uid)["received_to_placed_s"] = latency
        return {"type": "photo_placed", "camera": cam, "latency_s": latency}

    def _confirmed_events(self) -> list[Event]:
        """Photographs the images newly confirm, then the points that became visible."""
        visible = self._visible()
        events: list[Event] = []
        by_id = {v: k for k, v in self._image_ids.items()}
        now = time.monotonic()
        drawn = set(self._drawn_ids().values())
        for recon in visible.values():
            for iid in sorted(int(i) for i in recon.reg_image_ids()):
                uid = by_id[iid]
                if uid in self._announced or iid not in drawn:
                    continue
                self._announced.add(uid)
                cam = self._camera(uid, visible)
                self._latency_record(uid)["received_to_registered_s"] = now - self._received[uid]
                if cam["tracking_limited"]:
                    # The images solved its pose; no tracks were judged at a device pose, so it
                    # is placed (by the images), not confirmed.
                    latency = now - self._received[uid]
                    events.append({"type": "photo_placed", "camera": cam, "latency_s": latency})
                else:
                    events.append({"type": "photo_confirmed", "camera": cam})
        if self._device_ci is not None:
            held = {pid for ci, pid in self._emitted_points if ci == self._device_ci}
            gone = held - set(self._comps[self._device_ci].point3D_ids())
            if gone:
                # A track merge deleted points on show. Rare; the picture is sent again whole,
                # since the points carry no ids on the wire.
                self._emitted_points -= {(self._device_ci, pid) for pid in gone}
                events.append(
                    {
                        "type": "points_reset",
                        "points": model_view.points_payload(visible, self._emitted_points),
                        "cameras": [],
                    }
                )
        ids = self._kept_points(model_view.point_ids(visible) - self._emitted_points)
        if ids:
            self._emitted_points |= ids
            pts = model_view.points_payload(visible, ids)
            events.append({"type": "points_added", **pts})
        return events

    def _kept_points(self, ids: set[tuple[int, int]]) -> set[tuple[int, int]]:
        """Points, less those that fewer than two unflagged photographs see.

        A point seen by two photographs the tracks do not flag stands without the flagged ones. One
        that rests on a flagged photograph waits, and shows if that photograph is confirmed. The
        count only grows (a confirmed photograph stays confirmed), so a point shown is never taken
        back. The model keeps the others, so the gap rules and the quality state still read them.
        """
        bad = {self._image_ids[u] for u in self._flagged()}
        if not bad or self._device_ci is None:
            return ids
        recon = self._comps[self._device_ci]
        return {
            (c, i)
            for c, i in ids
            if c != self._device_ci
            or sum(int(e.image_id) not in bad for e in recon.points3D[i].track.elements) >= 2
        }

    def _unaligned(self) -> list[dict]:
        """Image-made components that are in no frame the scene draws: with device poses present,
        the photographs without one have a model of their own, in its own arbitrary frame."""
        visible = self._visible()
        by_id = {v: k for k, v in self._image_ids.items()}
        out = []
        for ci, recon in enumerate(self._comps):
            if ci in visible:
                continue
            photos = [by_id[int(i)] for i in recon.reg_image_ids()]
            out.append(
                {
                    "component": ci,
                    "reason": "component_not_aligned",
                    "photos": [
                        {"run_id": u.split("/", 1)[0], "photo_id": u.split("/", 1)[1]}
                        for u in photos
                    ],
                }
            )
        return out

    def _fuse(self, meta: PhotoMeta, name: str) -> None:
        """Fuse the photograph's depth into the surface; `refresh_surface` extracts it."""
        if meta.depth_path is None or not Path(meta.depth_path).is_file():
            return
        depth = np.asarray(Image.open(meta.depth_path, formats=("PNG",)))
        conf = None
        if meta.confidence_path is not None and Path(meta.confidence_path).is_file():
            conf = np.asarray(Image.open(meta.confidence_path, formats=("PNG",)))
        depth = surf.masked_depth(depth, conf, surf.MIN_CONFIDENCE)
        with Image.open(self._images_dir / name) as im:
            rgb = np.asarray(im.convert("RGB"))
        intr = {
            "fx": meta.fx,
            "fy": meta.fy,
            "cx": meta.cx,
            "cy": meta.cy,
            "width": meta.width,
            "height": meta.height,
        }
        world_to_cam = np.eye(4)
        world_to_cam[:3, :3] = np.asarray(meta.pose.rot, dtype=float)
        world_to_cam[:3, 3] = np.asarray(meta.pose.trans, dtype=float)
        with self._surface_lock:
            if self._surface is None:
                self._surface = surf.Surface()
            if not self._surface.integrate(meta.uid, depth, intr, world_to_cam, rgb):
                return
            self._fused_since += 1
        valid = depth[(depth > 0) & (depth < surf.DEPTH_MAX_M * 1000)]
        with self._state_lock:
            self._depth_m[meta.uid] = round(float(np.median(valid)) / 1000.0, 3)

    def refresh_surface(self) -> list[Event]:
        """Extract the surface from what is fused, write it for the Studio, recompute coverage."""
        with self._refresh_lock:
            return self._refresh_surface()

    def _refresh_surface(self) -> list[Event]:
        steps: dict[str, float] = {}
        t0 = mark = time.monotonic()

        def lap(name: str) -> None:
            nonlocal mark
            now = time.monotonic()
            steps[name] = round(now - mark, 3)
            mark = now

        with self._surface_lock:
            if self._surface is None or not self._fused_since:
                return []
            mesh = self._surface.extract()
            views = list(self._surface.views)
            self._fused_since = 0
            self._extracted_at = time.monotonic()
        lap("extract")
        coverage = self._coverage_tracker.update(mesh, views)
        lap("coverage")
        boundary, away = surf.boundary_edges(mesh)
        boundary_kind = self._edge_tracker.update(boundary, away, views)
        lap("edges")
        floor_z = surf.floor_height(coverage)
        glb = surf.to_glb(mesh, SURFACE_DISPLAY_M)
        lap("glb")
        with self._state_lock:
            self._surface_version += 1
            version = self._surface_version
            products = self.workdir / "products"
            products.mkdir(exist_ok=True)
            tmp = products / "surface.glb.tmp"
            tmp.write_bytes(glb)
            tmp.replace(products / "surface.glb")
            self._surface_mesh, self._coverage, self._boundary = mesh, coverage, boundary
            self._boundary_kind = boundary_kind
            self._floor_z, self._surface_views = floor_z, len(views)
            self._views = views
        return [
            {
                "type": "surface_updated",
                "version": version,
                "file": "products/surface.glb",
                "floor_z": floor_z,
                "triangles": len(mesh.triangles),
                "views": len(views),
                "extract_s": round(time.monotonic() - t0, 3),
                "steps_s": steps,
            }
        ]

    def _refine_globally(self) -> None:
        """Global bundle adjustment of the image-made components; never of the device's."""
        cache, mapper = self._mapper()
        opts = self._options()
        ba = pycolmap.BundleAdjustmentOptions()
        tri = self._triangulation_options()
        for ci, recon in enumerate(self._comps):
            if ci == self._device_ci:
                continue
            mapper.begin_reconstruction(recon)
            mapper.iterative_global_refinement(5, 0.005, opts, ba, tri, False)
            mapper.end_reconstruction(False)
        del mapper, cache

    def _gaps_event(self) -> Event:
        g = self.gaps()
        return {
            "type": "gaps_updated",
            "count": len(g["gaps"]),
            "gaps": g["gaps"],
            "left_out": g.get("left_out", {}),
        }

    def _frame_brief(self) -> dict:
        if not self._aligned:
            return {"name": "model", "up": None}
        return {"name": self._frame_name(), "up": "+z"}

    def _frame_name(self) -> str:
        for run_id in reversed(self._run_order):
            name = self._runs[run_id].frame.get("name")
            if name:
                return name
        return self.frame_name

    def _held_view(self) -> dict[str, dict]:
        """Held photographs, plus those in a component that is not drawn, with its reason."""
        held = dict(self._held)
        for uid in self._skipped:
            held[uid] = {"trials": 0, "since": 0, "reason": "not_checked"}
        visible = self._visible()
        by_id = {v: k for k, v in self._image_ids.items()}
        for ci, recon in enumerate(self._comps):
            if ci in visible:
                continue
            for iid in recon.reg_image_ids():
                held[by_id[int(iid)]] = {
                    "trials": 0,
                    "since": 0,
                    "reason": "component_not_aligned",
                }
        return held

    def _inputs(self) -> model_view.Inputs:
        with self._state_lock:
            return self._inputs_locked()

    def _inputs_locked(self) -> model_view.Inputs:
        return model_view.Inputs(
            comps=self._visible(),
            photos=list(self._photos),
            image_ids=self._drawn_ids(),
            held=self._held_view(),
            db_path=self._db_path,
            aligned=self._aligned,
            frame_name=self._frame_name(),
            ended=self._ended,
            has_priors=any(p.pose is not None for p in self._photos),
            runs=list(self._run_order),
            conversions=self.conversions,
            latencies=self.latencies(),
            coverage=self._coverage,
            boundary=self._boundary,
            boundary_kind=self._boundary_kind,
            floor_z=self._floor_z,
            views=self._views,
            mode=self.capture_mode,
            disagreements=self._disagreements(),
            device=self._device_summary(),
            table=self._point_table(),
        )

    def _point_table(self) -> model_view.PointTable | None:
        """The table of the device reconstruction when it is all that is drawn; only the points
        that changed since the last read are read again."""
        if self._device_ci is None or set(self._visible()) != {self._device_ci}:
            return None
        changed, self._changed = self._changed, set()
        return self._table_cache.update(self._comps[self._device_ci], changed)

    def _disagreements(self) -> list[dict]:
        """Per photograph the tracks contradict: what the pose_disagreement gap reports."""
        return [
            {
                "uid": u,
                "reason": v.reason,
                "reprojection_px": v.median_px,
                "tracks": v.tracks,
                "limit_px": v.limit_px,
            }
            for u, v in self._verdicts.items()
            if v.reason == device_model.DISAGREES
        ]

    def _device_summary(self) -> dict | None:
        """The device-frame judgement in numbers, for the quality state and the datasheet."""
        mine = [p for p in self._photos if p.prior_usable]
        if not mine:
            return None
        registered = self._registered_ids()
        confirmed = [v for v in self._verdicts.values() if v.confirmed]
        medians = [v.median_px for v in confirmed if v.median_px is not None]
        limits = [v.limit_px for v in self._verdicts.values() if v.limit_px]
        return {
            "placed": len(mine),
            "confirmed": len(confirmed),
            "flagged": len(self._verdicts) - len(confirmed),
            "unjudgeable": sum(1 for p in mine if p.uid not in self._verdicts),
            "tracking_limited": sum(
                1 for p in self._photos if p.pose is not None and not p.prior_usable
            ),
            "tracking_limited_placed": sum(
                1
                for p in self._photos
                if p.pose is not None
                and not p.prior_usable
                and self._image_ids.get(p.uid) in registered
            ),
            "reprojection_px": {
                "median": float(np.median(medians)),
                "p95": float(np.percentile(medians, 95)),
                "of": "each confirmed photograph's median over its counted tracks",
            }
            if medians
            else None,
            "limit_px": float(np.median(limits)) if limits else None,
            "limit_deg": device_model.CONFIRM_MAX_REPROJ_DEG,
        }
