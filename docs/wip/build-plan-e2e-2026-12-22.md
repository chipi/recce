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

## Contract 2: the Studio engine's HTTP API

Base `http://127.0.0.1:<port>/api/v1`. Every request except `GET /health` and `POST /pair`
carries `Authorization: Bearer <token>`. JSON unless stated.

| Method and path | Body | Answer |
|---|---|---|
| `GET /health` | | `{"ok": true, "version": "..."}` |
| `POST /pairing/start` | | `{"code": "6 digits", "expires_in_s": 300, "addresses": ["http://..."]}`; the Studio UI shows it |
| `POST /pair` | `{"code": "...", "client_name": "iPhone"}` | `{"token": "...", "studio_name": "..."}`; single use |
| `GET /projects` | | `[{"id", "name", "created_at", "photo_count", "latest_photo": {"run_id", "photo_id"} or null}]` |
| `GET /projects/{id}` | | The row above with `runs` (`run_id`, `kind`, `device`, `started_at`, `ended_at`, `photos`), oldest first, and `history` (`at`, `who`, `what`), newest first |
| `POST /projects` | `{"name"}` | `{"id"}`; creates the project folder (RC-03 §3) under `$RECCE_PROJECTS_DIR` (default `~/Recce`) |
| `POST /projects/{id}/runs` | `{"kind": "capture_set", "device": "..."}` | `{"run_id"}` |
| `POST /projects/{id}/runs/{run_id}/photos` | multipart: `image` (HEIC, JPEG or PNG), `depth` (optional 16-bit PNG), `confidence` (optional 8-bit PNG), `meta` (JSON: one `images.json` record of RC-03 §2.2 with the version-2 fields of §2.3) | `202 {"photo_id", "sha256"}`; the preview runs after the answer |
| `POST /projects/{id}/runs/{run_id}/end` | `{"manifest": {...}, "cameras": {...}}` | `{"ok": true}` |
| `GET /projects/{id}/events` | | Server-sent events, below |
| `POST /projects/{id}/import` | `{"folder": "/path"}` | `{"run_id", "found", "runs": [{"run_id", "found", "captured": {"from", "to"} or "undated": true}]}`; the engine reads JPEG, PNG and HEIC from the folder on its own computer, skips bytes the project holds, splits the photographs into runs by EXIF capture time (a gap over 30 minutes starts a run; undated ones form the last run), and ends each run. `run_id` is the first run. Each run's row in `GET /projects/{id}` carries `import`: `{"found", "stored", "duplicates", "unreadable", "failed"}`. `409` while another import runs, `422` for a folder it cannot use |
| `GET /import/sources` | | `[{"path", "label", "kind": "card" or "volume", "photographs"}]`: camera card folders (`DCIM/<folder>`) and removable volumes under `/media/<user>`, `/run/media/<user>` and `/Volumes` that hold photographs; the path is what `POST /projects/{id}/import` takes |
| `GET /projects/{id}/preview` | | `snapshot()` with `seq`, and `held`: `[{"photo_id", "run_id", "reason"}]`, the photographs stored but never sent to the preview (an import without a focal length: `no_camera_calibration`), read from the catalog |
| `GET /projects/{id}/gaps` | | `gaps.json` with `seq` |
| `GET /projects/{id}/datasheet` | | `datasheet.json` of the latest reconstruction |
| `POST /projects/{id}/full-pass` | `{"server": "http://...", "server_token": "..."}` | `{"job_id"}` |
| `GET /projects/{id}/jobs` | | `[{"job_id", "kind", "state", "progress", "created_at", "server", "error", "stages"}]`, newest first |
| `GET /projects/{id}/jobs/{job_id}` | | `{"state": "queued|running|done|failed", "progress": 0..1, "stages": [{"stage", "state", "attempts"}], "result": {...}}` |
| `POST /projects/{id}/shares` | `{"kind": "anonymous" or "protected", "password"?, "expires_in_s"?}` | `{"url", "share_id"}`; `password` (8 to 256 characters) is required for `protected` and refused for `anonymous`, `expires_in_s` is 1 second to 365 days, anything else is `422`; `502` when the server cannot enforce the lifetime (the share is taken down) |
| `GET /projects/{id}/shares` | | `[{"share_id", "url", "kind", "created_at", "reconstruction", "revoked_at", "server", "expires_at", "expired", "views"}]`, newest first; `expires_at` is null for a link that never ends, `views` is the gateway's count read through the server and null when the server does not say |
| `DELETE /projects/{id}/shares/{share_id}` | | `{"ok": true, "revoked_at"}`; removes the share on the Recce server it lives on first: `409` when the server in hand is another one, `502` when the server does not remove it; only its own "no such share" counts as gone |
| `GET /projects/{id}/files/{path}` | | A product file (mesh) for the viewer |

Events (`event: <type>`, `data: <json>`): `photo_received {photo_id}`, `photo_registered
{camera, new_points: {xyz, rgb}}` (camera as in `snapshot()`), `photo_held {photo_id, reason}`,
`gaps_updated {count, gaps}`, `run_ended {}`, `job_status {job_id, state, progress, stages}`.
Each event carries `id: <seq>`, numbered per project; `preview` and `gaps` return the `seq` read
before their snapshot, so a client drops the buffered events at or below it.

With device poses ([ADR-0001](../adr/ADR-0001-preview-poses-from-the-device.md), 2026-12-23) a
photograph is placed when it lands and never moves: `photo_placed {camera}`, then
`photo_confirmed {camera}` when the images join it (`confirmed`, `agreement_m`), `points_added
{count, xyz, rgb}`, `points_reset {points, cameras}` after the end-of-run adjustment, and
`surface_updated {version, file, floor_z, triangles, views}` for the TSDF surface the preview
grows from the depth. `gaps_updated` also carries `left_out`, the count per kind of the smaller
gaps it does not list. `photo_registered` and its `reset` remain for photographs without device
poses. Cameras carry `placed_by` (`device` or `images`) and `depth_m`; the snapshot carries
`surface`, `floor_z` and `latency`.

The phone talks only to this API (pair, start a run, send photos, end the run).

## Contract 3: the Recce server's API

Base `http://<host>:<port>/server/v1`, bearer token per client (the Studio's and each agent's;
E2E-1 issues them from a pairing code as in contract 2).

| Method and path | Body | Answer |
|---|---|---|
| `PUT /blobs/{sha256}` | raw bytes | `201`; the store refuses bytes whose hash differs |
| `HEAD /blobs/{sha256}` | | `200` or `404`, so the Studio uploads only what is missing |
| `GET /blobs/{sha256}` | | raw bytes |
| `POST /jobs` | `{"kind": "full_pass", "inputs": {"photos": [{"sha256", "meta"}], "depth": [...], "preview": "<sha256 of snapshot JSON>"}, "recipe": "e2e-1"}` | `{"job_id"}` |
| `GET /jobs/{job_id}` | | `{"state", "progress", "stages": [{"stage", "state", "attempts"}], "outputs": {"mesh": "<sha256>", "datasheet": "<sha256>"}}`; stages in recipe order |
| `POST /agents/register` | `{"name", "backends": ["cpu", "cuda", ...], "memory_gb", "stages": ["mesh/tsdf", ...]}` | `{"agent_id"}` |
| `POST /tasks/lease` | `{"agent_id"}` | `200 {"task_id", "stage", "inputs", "params", "lease_s": 60}` or `204` |
| `POST /tasks/{task_id}/heartbeat` | | `{"lease_s": 60}` |
| `POST /tasks/{task_id}/complete` | `{"outputs": {"name": "<sha256>"}}` | `{"ok": true}` |
| `POST /tasks/{task_id}/fail` | `{"error"}` | `{"ok": true}` |
| `POST /shares` | `{"bundle": "<sha256 of a zip>", "kind": "anonymous" or "protected", "password"?, "expires_in_s"?}` | `{"share_id", "url", "kind", "expires_at"}`; the server stores a salted scrypt hash, never the password; `400` for a protected share without a password of 8 to 256 characters, a password on an anonymous one, or a lifetime outside 1 second to 365 days |
| `GET /shares` | | `[{"share_id", "kind", "created_at", "expires_at", "expired", "views"}]`, newest first |
| `DELETE /shares/{share_id}` | | `{"ok": true}`; removes the bundle, its settings and its view count; the id is 32 lowercase hex characters, anything else is `404` |

The share gateway is a separate process: `GET /s/{share_id}/` serves the bundle's `index.html`
(a three.js viewer of the mesh and the About card); it reads only its own bundle directory. An
expired share answers `410` with a short page. A protected share answers `401` with a password
form until `POST /s/{share_id}/` (form field `password`) succeeds with `303` and a one-hour signed
cookie scoped to `/s/{share_id}/`; five wrong passwords per share in five minutes answer `429`. The
gateway counts each served index page in `.views/` beside the bundles; settings live in `.meta/`.

## Contract 4: the agent's stage interface

```python
# src/recon/agent/stages.py
Stage = Callable[
    [dict[str, Path], dict, Path], dict[str, Path]
]  # inputs, params, workdir -> outputs
STAGES: dict[str, Stage] = {"mesh/tsdf": ..., "datasheet/full": ...}
```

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
