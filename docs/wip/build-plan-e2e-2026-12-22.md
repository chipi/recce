# Build plan: the whole system end to end, in parallel (2026-12-22)

The owner's direction (2026-12-22): build the full system in parallel, so that when the work is
done the progress can be seen end to end. This note fixes the first end-to-end slice, splits it
into five modules built at the same time, and freezes the contracts between them so the parts fit
when they meet. It follows [RC-04](../photogrammetry/concept/RC-04-technical-architecture.md) and
[RC-03](../photogrammetry/concept/RC-03-data-catalog.md); where this note is narrower, it is a
first slice, not a change of design.

## The slice: E2E-1

Done when this runs on one machine and is watched in a browser:

1. A phone (the real app, or the simulator replaying an ARKitScenes scan) pairs with a Studio
   engine and sends photographs one at a time, each with its ARKit pose, intrinsics and depth.
2. The Studio engine adds each photograph to a running preview (pycolmap, incremental) and sends
   events; the web UI draws each camera as it registers and the sparse points as they grow.
3. The engine computes a gap list (`photo_not_joined`, `few_photos`, `thin_angle`) and the UI
   shows it as cards.
4. "Full pass" sends a job to a Recce server; a render agent pulls its tasks, runs them, and
   returns a mesh; the datasheet states the scale state and the counts.
5. "Share" publishes a bundle; the share gateway serves it at an unguessable link that opens the
   mesh in a browser.

Not in E2E-1, and listed so nobody mistakes the slice for the product: TLS and mutual TLS
(pairing uses a one-time code and a bearer token over plain HTTP on loopback or LAN in this slice;
RC-04 §3.1's TLS comes in E2E-2), the develop module, dense depth and splats (they need CUDA; the
mesh in E2E-1 is fused from the phone's depth with Open3D TSDF, which runs anywhere), protected
shares, Electron packaging, rented machines, the coach, the station.

## The five modules and their owners

| # | Module | Path | Builds |
|---|---|---|---|
| 1 | Preview engine | `src/recon/preview/`, `src/recon/model/`, `src/recon/gaps/`, `src/recon/quality/` | `PreviewSession` (below), gap rules, quality state, datasheet |
| 2 | Studio service | `src/recon/service/`, `src/recon/project/`, `scripts/simulate_phone.py` | The Studio engine's HTTP API and events, the project folder and catalog, pairing, the phone simulator |
| 3 | Server and agent | `src/recon/server/`, `src/recon/agent/`, `src/recon/share/` | Coordinator, store, agent protocol, the TSDF mesh stage, the share gateway |
| 4 | Web UI | `apps/studio/` | SvelteKit app: projects, live scene, gap cards, full pass, share |
| 5 | Capture app | `apps/ios/` | SwiftUI and ARKit app: pair, shoot, send; built on the owner's Mac |

Each module owns only its paths. Shared files (`pyproject.toml`, `uv.lock`, `Makefile`,
`mkdocs.yml`, `src/recon/cli.py`) are changed only at integration. No new Python dependency is
added; the UI's npm packages are those RC-04 §8 lists.

## Amendment 1: after the advisor's review (2026-12-22)

The advisor's readiness review found the architecture ready and the contracts below in need of
these fixes. Where this section and a contract below differ, this section wins.

1. **The run header comes first.** `POST /projects/{id}/runs` carries the manifest header:
   `{"kind", "device", "manifest": {"pose_convention", "frame", "clock", "depth": {"registration"}}}`
   (RC-03 §2). `/end` carries the final manifest (the sha256 list) and `cameras`. Each photo's
   `meta` carries its `intrinsics`. The engine converts every pose on arrival with the run's
   declared convention and records the conversion; it never assumes one.
2. **The simulator declares the data's true convention.** ARKitScenes `.traj` lines are
   world-to-camera, OpenCV camera axes, a z-up world (RC-P8, RC-P10), not ARKit's. The simulator
   sends `pose_convention: {"direction": "world_to_camera", "axes": "opencv", "up": "+z"}` and
   intrinsics from the `.pincam` files. A `--as-arkit` mode converts to ARKit's convention
   (camera-to-world, OpenGL axes, +y up) so the phone's ingest path is exercised before the app
   exists. A `--two-runs` mode splits one scan into two runs.
3. **Originals never travel** (RC-04 constraint 4). A full-pass job's inputs are
   `{"intrinsics", "poses", "depth": [...], "confidence": [...], "preview": "<sha256>",
   "working_images": [...]}` by hash; `working_images` are the preview's reduced images and are
   optional (the TSDF needs none). The Studio never uploads a photograph as taken.
4. **Depth confidence travels with depth.** `PhotoMeta.confidence_path` (8-bit PNG, ARKit's 0, 1,
   2); job inputs carry `confidence`; `mesh/tsdf` keeps confidence 2 by default, as RC-P10 did
   (param `min_confidence`).
5. **One pose type.** `recon.model.Pose`: `cam_from_world`, quaternion `{"x","y","z","w"}` and
   translation `{"x","y","z"}`, OpenCV camera axes, world z up (RC-03 §1). On the wire a camera is
   `{"photo_id", "run_id", "registered", "position": {"x","y","z"}, "orientation":
   {"x","y","z","w"}, "direction": "camera_to_world", "intrinsics": {...}}`; never a bare array
   for a pose. Point clouds may stay flat arrays (`xyz`, `rgb`).
6. **Runs in the preview.** `PhotoMeta.run_id`; `PreviewSession.start_run(run_id, header)` and
   `end_run(run_id)`; each gap records the run that found it and, when closed, the run that
   closed it.
7. **Stages live in `src/recon/stages/`** (RC-04 §7), owned by module 3, imported by both server
   and agent: `Stage(name, version, backends, fn)`; the version goes into the cache key
   (RC-03 §1).
8. **The share bundle is data only.** A bundle holds `mesh.glb` and `about.json`, built from
   RC-04 §3.2's allow-list (scale statement, coverage, accuracy, limits; no file names, paths,
   notes, EXIF, georeference). The gateway serves one fixed viewer page (owned by module 3, in
   `src/recon/share/viewer/`) at `/s/{share_id}/` that loads the bundle's data. Share ids carry at
   least 128 random bits; `POST /shares` returns a URL under `/s/`.
9. **Plain HTTP and bearer tokens stay a slice limit**, on three conditions: pairing answers
   reserve `fingerprint` and `scheme` (null in E2E-1) so TLS is additive; the iOS app's
   `NSAllowsLocalNetworking` exception goes in E2E-2; no capture of an interior leaves loopback or
   the owner's LAN before TLS lands.
10. **E2E-1 proves the two bets.** Added to the done list: the two latencies of RC-04 §4.4
    (photo received to registered, photo received to gaps updated) are measured and shown; and a
    scan replayed as two runs shows the second run closing gaps the first left. `vga_wide` frames
    are 640 by 480, so they understate the cost of decoding and reducing 12 MP HEICs; any latency
    number says so beside it.
11. **Which poses fuse.** `mesh/tsdf` takes a `poses` param: `prior` (the phone's poses; the
    default since the first end-to-end run) or `preview` (registered poses, the prior for held
    photos). On ARKitScenes 42444858 the preview's poses gave 2,273 pieces and a 4.55 m tall room;
    ARKit's gave one piece of 193,573 of 199,768 faces and 2.48 m (2026-12-22).
12. **Layout.** The plan's paths stand for E2E-1 (`src/recon/server/`, `src/recon/project/`,
    `$RECCE_PROJECTS_DIR`); RC-04 §7 and §2.5 are brought in line at integration.
13. **The files route** serves only `recce/reconstructions/*/products/` and refuses any other
    path.
14. **Intrinsics.** The engine converts the principal point to COLMAP's convention (pixel centre
    at 0.5, 0.5) on ingest and records it under `conversions`; checked on a device when the app
    runs.

## Contract 1: the preview engine's Python interface

```python
# src/recon/preview/__init__.py
@dataclass(frozen=True)
class PhotoMeta:  # one record of RC-03 §2.3, already parsed
    photo_id: str  # file name within its run
    sha256: str
    width: int
    height: int
    fx: float
    fy: float
    cx: float
    cy: float  # intrinsics, pixels
    pose: Pose | None  # the prior, converted to the engine's convention
    pose_source: str | None  # "belief", "truth", "device" or None
    tracking_state: str | None
    depth_path: Path | None  # 16-bit PNG, millimetres


class PreviewSession:
    def __init__(self, workdir: Path, working_long_side: int = 1600) -> None: ...
    def add_photo(self, image_path: Path, meta: PhotoMeta) -> list[Event]: ...
    def end_run(self) -> list[Event]: ...  # global adjustment, retry held photos
    def snapshot(self) -> dict: ...  # cameras and points, JSON-ready (below)
    def gaps(self) -> dict: ...  # gaps.json, RC-03 §5.4 field names
    def quality(self) -> dict: ...  # quality.json, RC-03 §5.1
    def datasheet(self) -> dict: ...  # datasheet.json, RC-03 §5.2
```

`Event` is a dict with `type` and a payload; the types are those of contract 2's event stream.
Priors: with pose priors, `snapshot()["scale_state"]` is `metric-from-priors` and the model is in
the priors' frame; without, `arbitrary`.

`snapshot()` shape:

```json
{ "scale_state": "metric-from-priors", "frame": {"name": "arkit", "up": "+z"},
  "cameras": [ {"photo_id": "000001.heic", "registered": true,
                "position": [x, y, z], "quaternion_xyzw": [x, y, z, w],
                "fx": 0, "fy": 0, "cx": 0, "cy": 0, "width": 0, "height": 0} ],
  "points": { "count": 0, "xyz": [ ... flat ... ], "rgb": [ ... flat, 0-255 ... ] } }
```

Positions are camera centres in the world, quaternions camera-to-world in OpenCV camera axes,
world z up (RC-03 §1).

## Contracts 2, 3 and 4: moved (2026-12-23)

The Studio engine's HTTP API and its event stream (contract 2), the Recce server's API
(contract 3) and the agent's stage interface (contract 4) are live contracts and moved to the
technical architecture reference, [RC-TA, "Contracts"](../adr/RC-TA.md#contracts). Amend them
there; the copies in this note are gone so that two versions cannot drift. Contract 1 and
Amendment 1 stay here as the record of the slice. Where the amendment above and RC-TA differ,
RC-TA wins.

## How the five meet

- Modules 1 and 2 meet at contract 1; module 2 depends on a `PreviewSession` and is tested
  against a fake until module 1 lands.
- Modules 2 and 3 meet at contract 3; module 2's full-pass call and module 3's server are tested
  against each other at integration.
- Modules 4 and 5 talk only to contract 2; each is tested against a running module 2, or a mock
  of it, until integration.
- Integration (the coordinator of this build, not a module) merges the five, wires `recon studio`
  and `recon server` and `recon agent` into the CLI, and runs E2E-1 with the simulator.

## Test data

- The phone simulator replays an ARKitScenes scan from `$RECCE_DATA_DIR/datasets/arkitscenes/raw/`
  (`vga_wide` frames, `lowres_wide.traj` poses, `lowres_depth`) as ARKit-convention records, one
  photograph at a time, at a set rate. ARKitScenes is non-commercial: used locally, never
  committed.
- Unit tests use small synthetic fixtures committed under `tests/fixtures/`.
