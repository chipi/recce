"""The preview engine: one photograph at a time into a growing sparse model.

Each photograph is reduced to a working size, gets COLMAP SIFT features, is matched against
neighbours (chosen by prior pose when it has one, else the latest photographs), and joins the model
through pycolmap's `IncrementalMapper`. A photograph that does not join is held and retried after
later ones and at `end_run`. See RC-04 §4.
"""

import dataclasses
import math
import time
from pathlib import Path

import numpy as np
import pycolmap
from pi_heif import register_heif_opener
from PIL import Image

from recon import gaps as gap_rules
from recon import model as model_view
from recon import quality as quality_state
from recon.capture_set import CaptureSetError
from recon.model import Pose
from recon.preview.types import Event, PhotoMeta, RunHeader

register_heif_opener()
pycolmap.logging.minloglevel = 2  # COLMAP logs INFO per photo; the preview reports by events

PAIRS_PER_PHOTO = 20
MAX_VIEW_ANGLE_DEG = 90.0
MAX_FEATURES = 4000
# COLMAP's one-thread-per-core default cost more in start-up than it saved per photograph
# (8 photos of 320x240: 18 s at the default, 8 s at 1 to 2 threads).
WORKER_THREADS = 1
MIN_REGISTERED_FOR_ALIGNMENT = 3
PRIOR_ALIGN_MAX_ERROR_M = 0.5
# A preview seeds on a modest baseline: a hand-held walk gives small angles between neighbours.
INIT_MIN_TRI_ANGLE_DEG = 8.0
INIT_MIN_INLIERS = 40
ABS_POSE_MIN_INLIERS = 15


class PreviewError(RuntimeError):
    """A photograph or run the preview cannot take at all."""


def choose_pairs(index: int, photos: list[PhotoMeta], k: int = PAIRS_PER_PHOTO) -> list[int]:
    """Indices of earlier photographs to match photograph `index` against.

    With a prior on both: the k nearest by camera position among those looking the same way
    (optical axes within 90 degrees). Otherwise the k most recent. Never every other photograph.
    """
    me = photos[index]
    earlier = range(index)
    if me.pose is not None:
        ranked = []
        for j in earlier:
            other = photos[j]
            if other.pose is None:
                continue
            if _angle_deg(me.pose.view_direction, other.pose.view_direction) > MAX_VIEW_ANGLE_DEG:
                continue
            ranked.append((math.dist(me.pose.centre, other.pose.centre), j))
        if ranked:
            return [j for _, j in sorted(ranked)[:k]]
    return list(earlier)[-k:]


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
        self._names: dict[str, str] = {}
        self._image_ids: dict[str, int] = {}
        self._runs: dict[str, RunHeader] = {}
        self._run_order: list[str] = []
        self._conversions: list[dict] = []
        self._recon: pycolmap.Reconstruction | None = None
        self._held: dict[str, dict] = {}
        self._emitted_points: set[int] = set()
        self._aligned = False
        self._ended = False
        self._received: dict[str, float] = {}
        self._latency: dict[str, dict] = {}
        self._gap_tracker = gap_rules.GapTracker()
        self._rec_id = "rec-" + model_view.short_id(str(self.workdir))

    def start_run(self, run_id: str, header: dict | None = None) -> None:
        """Declare a run: its pose convention, frame, clock and depth registration."""
        if run_id in self._runs:
            raise PreviewError(f"run {run_id} already started")
        self._runs[run_id] = RunHeader.from_dict(header)
        self._run_order.append(run_id)

    def add_photo(self, image_path: Path, meta: PhotoMeta) -> list[Event]:
        received = time.monotonic()
        if meta.run_id not in self._runs:
            self.start_run(meta.run_id)
        if meta.uid in self._image_ids:
            raise PreviewError(f"{meta.uid} was already added")
        meta = self._ingest_pose(meta)
        index = len(self._photos)
        name = f"{index:06d}.jpg"
        self._prepare_image(Path(image_path), meta, name)
        self._photos.append(meta)
        self._names[meta.uid] = name
        self._received[meta.uid] = received
        self._ended = False
        self._run_order = [r for r in self._run_order if r != meta.run_id] + [meta.run_id]
        self._image_ids[meta.uid] = self._extract(name, meta)
        self._match(index)
        events = self._register_pending(trigger=meta.uid)
        gaps_event = self._gaps_event()
        gaps_event.update(photo_id=meta.photo_id, run_id=meta.run_id)
        gaps_event["latency_s"] = time.monotonic() - received
        self._latency_record(meta.uid)["received_to_gaps_s"] = gaps_event["latency_s"]
        events.append(gaps_event)
        return events

    def end_run(self, run_id: str | None = None) -> list[Event]:
        """Global adjustment, a last retry of held photographs, and the run's gap verdicts."""
        run_id = run_id or (self._run_order[-1] if self._run_order else None)
        if run_id not in self._runs:
            raise PreviewError(f"run {run_id} was never started")
        events: list[Event] = []
        self._ended = True
        if self._recon is not None:
            events += self._register_pending(trigger=None)
            self._refine_globally()
            if self._align_to_priors():
                events.append(self._reset_event())
        self._run_order = [r for r in self._run_order if r != run_id] + [run_id]
        self.gaps()
        self._gap_tracker.finalise(run_id)
        events.append(self._gaps_event())
        events.append({"type": "run_ended", "run_id": run_id})
        return events

    def snapshot(self) -> dict:
        return model_view.snapshot(
            self._recon,
            self._photos,
            self._image_ids,
            scale_state=self.scale_state,
            frame=self._frame_brief(),
        )

    def gaps(self) -> dict:
        current = self._run_order[-1] if self._run_order else None
        return gap_rules.build_gaps(self._inputs(), self._gap_tracker, self._rec_id, current)

    def quality(self) -> dict:
        return quality_state.build_quality(self._inputs())

    def datasheet(self) -> dict:
        return quality_state.build_datasheet(self._inputs(), self._rec_id)

    def latencies(self) -> list[dict]:
        """Per photograph: seconds from receipt to registered and to gaps updated.

        `source_pixels` is the size decoded and reduced; a figure from small frames understates
        the cost of 12 MP HEICs and must say so beside it.
        """
        return [dict(v) for v in self._latency.values()]

    @property
    def scale_state(self) -> str:
        return "metric-from-priors" if self._aligned else "arbitrary"

    @property
    def conversions(self) -> list[dict]:
        return [dict(c) for c in self._conversions]

    def _latency_record(self, uid: str) -> dict:
        if uid not in self._latency:
            meta = next(p for p in self._photos if p.uid == uid)
            self._latency[uid] = {
                "photo_id": meta.photo_id,
                "run_id": meta.run_id,
                "source_pixels": meta.width * meta.height,
                "working_long_side": self.working_long_side,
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
            with Image.open(src) as im:
                im.load()
                if im.size != (meta.width, meta.height):
                    raise PreviewError(
                        f"{meta.uid}: decoded {im.size}, meta says {meta.width}x{meta.height}"
                    )
                scale = self._scale_of(meta)
                if scale < 1.0:
                    size = (round(meta.width * scale), round(meta.height * scale))
                    im = im.resize(size, Image.Resampling.LANCZOS)
                im.convert("RGB").save(self._images_dir / name, quality=95)
        except OSError as exc:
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
        reader.camera_model = "SIMPLE_RADIAL"
        reader.camera_params = f"{focal},{scale * (meta.cx + off)},{scale * (meta.cy + off)},0"
        extraction = pycolmap.FeatureExtractionOptions()
        extraction.sift.max_num_features = MAX_FEATURES
        extraction.use_gpu = False
        extraction.num_threads = WORKER_THREADS
        extraction.max_image_size = max(w, h)
        pycolmap.extract_features(
            self._db_path,
            self._images_dir,
            image_names=[name],
            camera_mode=pycolmap.CameraMode.PER_IMAGE,
            reader_options=reader,
            extraction_options=extraction,
            device=pycolmap.Device.cpu,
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
        partners = choose_pairs(index, self._photos)
        if not partners:
            return
        mine = self._names[self._photos[index].uid]
        pairs = self.workdir / "pairs.txt"
        lines = (f"{self._names[self._photos[j].uid]} {mine}\n" for j in partners)
        pairs.write_text("".join(lines), encoding="utf-8")
        matching = pycolmap.FeatureMatchingOptions()
        matching.use_gpu = False
        matching.num_threads = WORKER_THREADS
        pairing = pycolmap.ImportedPairingOptions()
        pairing.match_list_path = str(pairs)
        pycolmap.match_image_pairs(
            self._db_path,
            matching_options=matching,
            pairing_options=pairing,
            device=pycolmap.Device.cpu,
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
        opts.num_threads = WORKER_THREADS
        return opts

    def _triangulation_options(self) -> pycolmap.IncrementalTriangulatorOptions:
        tri = pycolmap.IncrementalTriangulatorOptions()
        # With the default, a two-photograph model has no points at all and a third cannot join.
        tri.ignore_two_view_tracks = False
        return tri

    def _register_pending(self, trigger: str | None) -> list[Event]:
        """Seed the model if there is none, then register every photo that can join."""
        cache, mapper = self._mapper()
        opts = self._options()
        ba = pycolmap.BundleAdjustmentOptions()
        tri = self._triangulation_options()
        newly: list[str] = []
        if self._recon is None:
            newly = self._seed(mapper, opts, ba, tri) or []
        else:
            mapper.begin_reconstruction(self._recon)
        if self._recon is not None:
            newly += self._join_all(cache, mapper, opts, ba, tri)
            mapper.end_reconstruction(False)
        del mapper, cache
        registered = self._registered_ids()
        todo = [p.uid for p in self._photos if self._image_ids[p.uid] not in registered]
        for uid in todo:
            self._note_hold(uid)
        return self._events_for(newly, todo, trigger)

    def _join_all(self, cache, mapper, opts, ba, tri) -> list[str]:
        """Try every unregistered photo; a join can unlock another, so repeat until no progress."""
        joined: list[str] = []
        progress = True
        while progress:
            progress = False
            registered = self._registered_ids()
            for p in self._photos:
                iid = self._image_ids[p.uid]
                # An image with no verified pair is not in the cache; the mapper cannot take it.
                if iid in registered or not cache.exists_image(iid):
                    continue
                if self._join(mapper, opts, ba, tri, iid):
                    joined.append(p.uid)
                    progress = True
                    registered.add(iid)
        return joined

    def _seed(self, mapper, opts, ba, tri) -> list[str] | None:
        if len(self._photos) < 2:
            return None
        recon = pycolmap.Reconstruction()
        mapper.begin_reconstruction(recon)
        pair = mapper.find_initial_image_pair(opts, -1, -1)
        if pair is None:
            mapper.end_reconstruction(True)
            return None
        (id1, id2), cam2_from_cam1 = pair
        mapper.register_initial_image_pair(opts, id1, id2, cam2_from_cam1)
        mapper.triangulate_image(tri, id1)
        mapper.triangulate_image(tri, id2)
        mapper.iterative_global_refinement(5, 0.005, opts, ba, tri, False)
        if {id1, id2} - {int(i) for i in recon.reg_image_ids()}:
            mapper.end_reconstruction(True)
            return None
        self._recon = recon
        by_id = {v: k for k, v in self._image_ids.items()}
        return [by_id[id1], by_id[id2]]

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

    def _registered_ids(self) -> set[int]:
        if self._recon is None:
            return set()
        return {int(i) for i in self._recon.reg_image_ids()}

    def _events_for(self, newly: list[str], todo: list[str], trigger: str | None) -> list[Event]:
        now = time.monotonic()
        for uid in newly:
            self._held.pop(uid, None)
            self._latency_record(uid)["received_to_registered_s"] = now - self._received[uid]
            self._recon.extract_colors_for_image(self._image_ids[uid], self._images_dir)
        events: list[Event] = []
        if self._try_align():
            events.append(self._reset_event())
        else:
            events += [self._registered_event(uid) for uid in newly]
        if trigger in todo:
            meta = next(p for p in self._photos if p.uid == trigger)
            events.append(
                {
                    "type": "photo_held",
                    "photo_id": meta.photo_id,
                    "run_id": meta.run_id,
                    "reason": self._held[trigger]["reason"],
                }
            )
        return events

    def _registered_event(self, uid: str) -> Event:
        cam = model_view.camera_dict(self._recon, self._photos, self._image_ids, uid)
        ids = model_view.point_ids(self._recon) - self._emitted_points
        self._emitted_points |= ids
        return {
            "type": "photo_registered",
            "camera": cam,
            "new_points": model_view.points_payload(self._recon, ids),
            "latency_s": self._latency[uid]["received_to_registered_s"],
        }

    def _reset_event(self) -> Event:
        """Aligning to the priors moves the whole model, so every camera and point is re-sent.

        `reset: true` tells the scene to replace what it holds with `cameras` and `new_points`.
        """
        snap = self.snapshot()
        self._emitted_points = model_view.point_ids(self._recon)
        cameras = [c for c in snap["cameras"] if c["registered"]]
        return {
            "type": "photo_registered",
            "camera": cameras[-1] if cameras else None,
            "new_points": snap["points"],
            "reset": True,
            "cameras": cameras,
        }

    def _try_align(self) -> bool:
        if self._aligned or self._recon is None:
            return False
        if self._recon.num_reg_images() < MIN_REGISTERED_FOR_ALIGNMENT:
            return False
        return self._align_to_priors()

    def _align_to_priors(self) -> bool:
        if self._recon is None:
            return False
        names, locations = [], []
        for p in self._photos:
            iid = self._image_ids[p.uid]
            if p.prior_usable and self._recon.exists_image(iid) and self._recon.image(iid).has_pose:
                names.append(self._names[p.uid])
                locations.append(p.pose.centre)
        if len(names) < MIN_REGISTERED_FOR_ALIGNMENT:
            return False
        ransac = pycolmap.RANSACOptions()
        ransac.max_error = PRIOR_ALIGN_MAX_ERROR_M
        sim = pycolmap.align_reconstruction_to_locations(
            self._recon,
            names,
            np.asarray(locations, dtype=np.float64),
            MIN_REGISTERED_FOR_ALIGNMENT,
            ransac,
        )
        if sim is None:
            return False
        self._recon.transform(sim)
        self._aligned = True
        return True

    def _refine_globally(self) -> None:
        cache, mapper = self._mapper()
        opts = self._options()
        mapper.begin_reconstruction(self._recon)
        ba = pycolmap.BundleAdjustmentOptions()
        tri = self._triangulation_options()
        mapper.iterative_global_refinement(5, 0.005, opts, ba, tri, False)
        mapper.end_reconstruction(False)
        del mapper, cache

    def _gaps_event(self) -> Event:
        g = self.gaps()
        return {"type": "gaps_updated", "count": len(g["gaps"]), "gaps": g["gaps"]}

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

    def _inputs(self) -> model_view.Inputs:
        return model_view.Inputs(
            recon=self._recon,
            photos=self._photos,
            image_ids=self._image_ids,
            held=self._held,
            db_path=self._db_path,
            aligned=self._aligned,
            frame_name=self._frame_name(),
            ended=self._ended,
            has_priors=any(p.pose is not None for p in self._photos),
            runs=list(self._run_order),
            conversions=self.conversions,
            latencies=self.latencies(),
        )
