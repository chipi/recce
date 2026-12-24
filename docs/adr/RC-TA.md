# RC-TA: Technical architecture reference

> Status · v0.1 · 2026-12-24
> Mode · Reference: read by linking into a section, never end to end
> Sources · [RC-04 Technical Architecture](../photogrammetry/concept/RC-04-technical-architecture.md) v0.5 ·
> [RC-03 Data Catalog](../photogrammetry/concept/RC-03-data-catalog.md) · the code in `src/recon`, `apps/studio` and
> `apps/ios` at the head of 2026-12-23
> Anchors · §components/X · §contracts/X · §constraints · §stack · §map

RC-TA says what is true about the architecture now: which components exist, what crosses between
them, what no change may break, which technologies are locked, and where each open question and
settled decision stands. RC-04 holds the reasoning behind each choice; this page holds the state.
It is amended whenever a build lands, an RFC opens or closes, or an ADR is accepted (see
"Changelog").

Build status words: **built** means the code is in the repository and its tests run in `make test`;
**planned** means a document decides it and no code exists; **partial** says what is missing.

## Components

The components RC-04 §3 names and the code holds. The first end-to-end slice, E2E-1, builds every one except the station.

| Anchor | Component | Responsibility | Code | Status, 2026-12-23 |
|---|---|---|---|---|
| §components/capture-app | Capture app | Takes photographs with ARKit's pose, intrinsics and depth; sends each to a Studio as it is taken | `apps/ios/` | Built. Pairs with a typed address and a six-digit code over plain HTTP; no QR, no TLS |
| §components/studio-engine | Studio engine | The person's workbench service: projects, runs, photographs, the preview, the gap list, import from a folder, full passes and shares as a client; keeps the catalogs, one open; serves the built UI | `src/recon/service/`, `src/recon/project/`, `recon studio` | Built (contract 2) |
| §components/preview-engine | Preview engine | Places each photograph, confirms it by triangulation at its device pose, grows the TSDF surface, computes coverage and the gap list | `src/recon/preview/`, `model/`, `gaps/`, `quality/`, `surface.py` | Built (ADR-0001: the device pose places; ADR-0002: its own tracks confirm or flag it; ADR-0003: within 1 degree, and skipped photographs are matched later) |
| §components/studio-ui | Studio UI | The pages of RC-05: projects, pairing, live scene, report, jobs, shares, import, settings | `apps/studio/` | Built (SvelteKit); Electron shell planned |
| §components/server | Recce server | Accepts full-pass jobs, splits them into tasks, leases tasks to agents, keeps blobs by hash, accepts shares | `src/recon/server/`, `recon server` | Partial: the coordinator, the blob store and the share endpoint are built (contract 3); placement uses stage and its version, backend, memory and the job's node targets, not cost or privacy; the web module is not built |
| §components/share-gateway | Share gateway | Serves published bundles to anyone with the link, read-only | `src/recon/share/`, `recon share` | Partial: anonymous and password-protected shares, expiry and view counts are built; per-recipient invites are planned |
| §components/render-agent | Render agent | Pulls a leased task, fetches inputs by hash, runs one stage, returns outputs by hash | `src/recon/agent/`, `src/recon/stages/`, `recon agent` | Built (contract 4); stages `mesh/tsdf`, `mesh/textured` and `datasheet/full` on cpu, cuda, mps and rocm backends |
| §components/station | Station | The Studio in a mode for a robot's operator | none | Planned |

Components RC-04 names that no code holds yet: the MCP server (`mcp` is a dependency, nothing
imports it), the recipe loader, the Electron shell, the
agent container files (`agents/`) and the rented-pool declarations (`infra/`).

**Deployments** (RC-04 §3.1). The laptop alone runs the Studio engine, a Recce server and an
agent as three processes today; "built into the Studio" is planned. A server at home and a rented
server run the same program.

## Contracts

Every contract below is live: the code answers it. Three Recce processes expose HTTP:

| Anchor | Process | Base | Authentication |
|---|---|---|---|
| §contracts/engine-api | Studio engine | `/api/v1` | Bearer token from pairing, or the launch token |
| §contracts/server-api | Recce server | `/server/v1` | Bearer token per client, from its own pairing |
| §contracts/share-gateway | Share gateway | `/s/{share_id}/` | None: the link is the capability |

All three speak plain HTTP in E2E-1; TLS and mutual TLS are planned (RC-04 §3.1). Contract
numbers 2 to 4 keep the numbering of the build plan they were written in; contract 1, the preview
engine's Python interface, is internal and stays in the
[build plan](../wip/build-plan-e2e-2026-12-22.md) (a dated working note).

### Rules that hold across the contracts

- **A run starts with its header.** `POST /projects/{id}/runs` carries
  `{"kind", "device", "manifest": {"pose_convention", "frame", "clock", "depth": {"registration"}}}`
  (RC-03 §2); `/end` carries the final manifest (the sha256 list) and `cameras`; each photograph's
  `meta` carries its `intrinsics`. The engine converts every pose on arrival with the declared
  convention and records the conversion; it never assumes one.
- **One pose type.** `recon.model.Pose` holds `cam_from_world` as a quaternion
  `{"x","y","z","w"}` and a translation `{"x","y","z"}`, OpenCV camera axes, world z up (RC-03
  §1). On the wire a camera is `{"photo_id", "run_id", "registered", "position": {"x","y","z"},
  "orientation": {"x","y","z","w"}, "direction": "camera_to_world", "intrinsics": {...}}`;
  never a bare array for a pose. Point clouds stay flat arrays (`xyz`, `rgb`).
- **Originals never travel** (constraint C4). A full-pass job's inputs are `{"intrinsics",
  "poses", "depth": [...], "confidence": [...], "preview": "<sha256>", "working_images": [...]}`
  by hash. `working_images` are reduced, re-encoded copies (long side 1600 px with depth, 3200 px
  without, never upscaled) and are optional for the TSDF; `mesh/textured` paints the mesh with them
  and, without them, writes only its statistics. `look_images`, the same photographs developed by a
  light group's look, are read by the texture and the splat.
- **Depth confidence travels with depth.** `PhotoMeta.confidence_path` is an 8-bit PNG with
  ARKit's 0, 1 and 2; `mesh/tsdf` keeps confidence 2 by default (`min_confidence`). The Studio's
  full pass asks for 1: medium confidence within 3 m. Flying pixels at depth edges are dropped at
  every confidence.
- **Which poses fuse.** `mesh/tsdf` takes a `poses` param: `prior` (the phone's poses, the
  default) or `preview` (registered poses, the prior for held photographs).
- **The recipe `e2e-1`** is `mesh/tsdf`, then `mesh/textured` (the fused mesh decimated and
  painted from the working images, with the poses it was fused with), then `datasheet/full`. The
  Studio keeps it as the product `mesh_textured`, and a share carries it in place of the plain
  mesh (its textures are crops of the photographs without EXIF; RC-04 section 3.2).
- **A stage's version is in its cache key** (RC-03 §1): `Stage(name, version, backends, fn)`.
- **The share bundle is data only:** `mesh.glb` and `about.json`, built from RC-04 §3.2's
  allow-list; the gateway serves one fixed viewer page of its own at `/s/{share_id}/`. A share id
  carries at least 128 random bits.
- **The files route** serves only `recce/reconstructions/*/products/` and refuses any other path.
- **Intrinsics.** The engine converts the principal point to COLMAP's convention (pixel centre at
  0.5, 0.5) on ingest and records it under `conversions`.

### contracts/engine-api

The Studio engine's HTTP API (contract 2). Copied from the build plan as it stood on 2026-12-23. The import and share
rows are the likeliest to go stale: check them against `src/recon/service/app.py` and amend this
page when they differ.

Base `http://127.0.0.1:<port>/api/v1` for the Studio UI; a phone uses `https://<address>:<port>/api/v1`
and pins the certificate's public key (`recon studio --no-tls` keeps plain HTTP). Every request
except `GET /health` and `POST /pair` carries `Authorization: Bearer <token>`. JSON unless stated.

| Method and path | Body | Answer |
|---|---|---|
| `GET /health` | | `{"ok": true, "version": "..."}` |
| `POST /pairing/start` | | `{"code": "6 digits", "expires_in_s": 300, "addresses": ["https://host:port", ...], "scheme": "https" or "http", "fingerprint": "sha256/<base64 SPKI>" or null, "studio_name", "pair_url": "recce://pair?v=1&code=...&name=...&fp=...&addr=...&addr=...", "catalog": {"id", "name"}}`; addresses leave out bridge interfaces and list a MagicDNS name first; the Studio UI shows it |
| `GET /pairing/qr` | | `image/svg+xml`: the QR of `pair_url` for the live pairing code (starts one when none is live; never extends a code) |
| `POST /pair` | `{"code": "...", "client_name": "iPhone"}` | `{"token": "...", "studio_name": "...", "scheme": "...", "fingerprint": "sha256/..." or null, "catalog": {"id", "name"}}`; single use |
| `GET /catalogs` | | `{"open": id, "catalogs": [catalog]}`; a catalog is `{"id", "name", "path", "exists", "open", "projects", "bytes", "disk": {"free_bytes", "total_bytes"}}`; `projects`, `bytes` and `disk` are null when its folder is missing, and `bytes` is null while its first count runs longer than 2 s (ask again) |
| `POST /catalogs` | `{"name", "path"?}` | As `GET /catalogs`, the new one last; the path defaults to a folder named from the name beside the first catalog's; an existing catalog folder is taken in; `409` for a path that is, holds or is inside another catalog, is in or holds the Studio's home, or is not empty and not a catalog; `422` for a relative path or a name not of 1 to 200 characters |
| `POST /catalogs/{id}/open` | | As `GET /catalogs`; `409` with the reason while a full pass, an import or an archive import runs in the open catalog, or when the folder is missing |
| `PATCH /catalogs/{id}` | `{"name"}` | As `GET /catalogs` |
| `DELETE /catalogs/{id}?delete_files=&confirm=` | | As `GET /catalogs`; takes it off the list; `delete_files=true` with `confirm` as its exact name also deletes its projects, trash, exports and uploads, and the folder when nothing else is left in it; `409` for the open one, a wrong `confirm` or a run still open in it; with `delete_files`, also for an unfinished import or upload, or a folder that holds the home |
| `GET /storage` | | `{"home": {"path", "bytes", "disk"}, "catalog": {"id", "name", "path", "bytes", "disk", "parts": {"originals", "results", "caches", "catalog"}}}` for the open catalog; `bytes` and `parts` are null while they are counted or when the folder is missing |
| `GET /events` | | Server-sent events of the Studio: `catalog_opened {id, name}` |
| `GET /projects` | | `[{"id", "name", "created_at", "photo_count", "latest_photo": {"run_id", "photo_id"} or null, "workflow": {"id", "version", "name", "latest_version"}}]`; `name` and `latest_version` are null when the workflow no longer exists |
| `GET /projects/{id}` | | The row above with `runs` (`run_id`, `kind`, `device`, `started_at`, `ended_at`, `photos`), oldest first, and `history` (`at`, `who`, `what`), newest first |
| `POST /projects` | `{"name", "workflow"?: {"id"}}` | `{"id"}`; creates the project folder (RC-03 §3) in the open catalog's folder; the workflow defaults to `iphone`, an unknown one is `422` |
| `POST /projects/{id}/runs` | `{"kind": "capture_set", "device": "..."}` | `{"run_id", "catalog": {"id", "name"}}` |
| `POST /projects/{id}/runs/{run_id}/photos` | multipart: `image` (HEIC, JPEG or PNG), `depth` (optional 16-bit PNG), `confidence` (optional 8-bit PNG), `meta` (JSON: one `images.json` record of RC-03 §2.2 with the version-2 fields of §2.3) | `202 {"photo_id", "sha256"}`; the preview runs after the answer |
| `POST /projects/{id}/runs/{run_id}/end` | `{"manifest": {...}, "cameras": {...}}` | `{"ok": true}` |
| `GET /projects/{id}/events` | | Server-sent events, below |
| `POST /projects/{id}/import` | `{"folder": "/path", "workflow"?: {"id"}}` | `{"run_id", "found", "runs": [{"run_id", "found", "captured": {"from", "to"} or "undated": true}], "not_imported", "unreadable_folders", "message"?}`; the engine reads JPEG, PNG, HEIC and camera RAW from the folder and every folder under it on its own computer (hidden and system folders are passed over, links are not followed), at most 50,000 files; `not_imported` counts those over the limit (`message` says so) and `unreadable_folders` the folders it could not open. It skips bytes the project holds, splits the photographs into runs by EXIF capture time (a gap over 30 minutes starts a run; undated ones form the last run; a RAW file with no EXIF to read is dated by the file), and ends each run. `run_id` is the first run. `503` with `Retry-After` while another import runs; `422` for a folder that is the file system's root, the home folder or above it, holds no photograph or cannot be read, or an unknown workflow; a chosen workflow is recorded in each run's header |
| `GET /import/sources` | | `[{"path", "label", "kind": "card" or "volume", "photographs"}]`: camera card folders (`DCIM/<folder>`) and removable volumes under `/media/<user>`, `/run/media/<user>` and `/Volumes` that hold photographs; the path is what `POST /projects/{id}/import` takes |
| `POST /projects/{id}/uploads` | `{"device"?, "count"?, "workflow"?: {"id"}}` | `{"run_id"}`, the upload's id; `count` is how many files the sender intends |
| `POST /projects/{id}/uploads/{upload_id}/files` | multipart: `file`, and `index` (optional, the file's place in the batch) | `{"photo_id", "sha256", "bytes"}`, `photo_id` being the file's name; two files with one name are both kept, and a file sent again under its `index` (without one, its name and content) counts once; `413` over 200 MB, `422` for a file that is not a photograph or past 50,000 files, `507` when the disk is full |
| `POST /projects/{id}/uploads/{upload_id}/finish?partial=` | | `{"run_id", "photos", "runs", "missing", "refused": [name]}`; the files are imported as a folder's are. `409` while fewer files than `count` have arrived or been refused, unless `partial=true`: `detail` is `{"message", "declared", "received", "missing", "missing_indices"}` (the last only when every file carried an `index`, at most 100); `422` when the upload holds no photograph; `503` with `Retry-After` while another import runs in the project |
| `GET /projects/{id}/preview` | | `snapshot()` with `seq`, and `held`: `[{"photo_id", "run_id", "reason"}]`, the photographs stored but never sent to the preview (an import without a focal length: `no_camera_calibration`), read from the catalog |
| `GET /projects/{id}/gaps` | | `gaps.json` with `seq` |
| `GET /projects/{id}/datasheet` | | `datasheet.json` of the latest reconstruction |
| `GET /projects/{id}/model-export?formats=&product=&size_mm=&fill=&wall_mm=&base=&bed_mm=` | | A zip of the latest full pass's model in the asked formats (`obj`, `ply`, `glb`, `stl`, `3mf`) with `report.json`, repeated in the `X-Recce-Export` header; `409` without a finished full pass; `422` for options out of range, and when only print formats are asked and no print file is made (it is not watertight) |
| `GET /server` | | `{"server": null}`, or `{"server", "reachable": false, "error"}`, or `{"server", "reachable": true, "name", "version", "warning"?}`; `warning` says the server speaks an older or newer protocol than the Studio, the token is a render node's, or the server refuses it |
| `POST /server` | `{"server", "token"}` | As `GET /server` |
| `DELETE /server` | | `{"server": null}` |
| `GET /pairings` | | `{"pairings": [{"id", "client_name", "paired_at", "last_used_at"}]}`, the paired phones; times are epoch seconds, null where not recorded |
| `DELETE /pairings/{id}` | | `{"removed": id}`; the phone's token stops working and its event streams close; `404` for an unknown one |
| `POST /projects/{id}/full-pass` | `{"server"?: "http://...", "server_token"?: "...", "products"?}` | `{"job_id"}`; without a server in the body, the saved one; the project's workflow at its version gives the node targets and settings, and the products when the body names none; the job and the datasheet record its id and version; `409` when the workflow cannot be used; `403` when a paired phone names a server |
| `GET /projects/{id}/jobs` | | `[{"job_id", "kind", "state", "progress", "created_at", "server", "error", "stages"}]`, newest first |
| `GET /projects/{id}/jobs/{job_id}` | | `{"state": "queued, running, done, failed or cancelled", "progress": 0..1, "stages": [{"stage", "state", "attempts"}], "result": {...}}` |
| `POST /projects/{id}/jobs/{job_id}/cancel` | | `{"job_id", "state"}`; cancels the job on the Recce server first and answers `502` when the server does not cancel it; a finished job is left alone and its state reported |
| `POST /projects/{id}/shares` | `{"kind": "anonymous" or "protected", "password"?, "expires_in_s"?}` | `{"url", "share_id"}`; `password` (8 to 256 characters) is required for `protected` and refused for `anonymous`, `expires_in_s` is 1 second to 365 days, anything else is `422`; `502` when the server cannot enforce the lifetime (the share is taken down); without a server in the body the saved or last used one, and `403` when a paired phone names one |
| `GET /projects/{id}/shares` | | `[{"share_id", "url", "kind", "created_at", "reconstruction", "revoked_at", "server", "expires_at", "expired", "views"}]`, newest first; `expires_at` is null for a link that never ends, `views` is the gateway's count read through the server the share lives on and null when the Studio has no token for it or the server does not say |
| `DELETE /projects/{id}/shares/{share_id}` | | `{"ok": true, "revoked_at"}`; removes the share on the Recce server it lives on first, with the token of the last full pass or of the saved server, so a restart does not strand a share; `409` when neither is that server, `502` when the server does not remove it; only its own "no such share" counts as gone |
| `GET /projects/{id}/files/{path}` | | A product file (mesh) for the viewer |
| `PATCH /projects/{id}` | `{"name"?, "tags"?, "archived"?, "workflow"?: {"id", "version"?}}` | The project's row; a `version` left out is the latest; an unknown workflow or version is `422` |
| `GET /workflows` | | `{"catalogue": {"phases", "steps"}, "workflows": [{"id", "name", "system", "version", "description", "used_by": {"<version>": [{"id", "name"}]}, "used_elsewhere": n}]}`; `used_by` is the open catalog's projects, `used_elsewhere` counts those of other catalogs |
| `GET /workflows/{id}?version=` | | `{"id", "name", "system", "version", "versions", "description", "based_on", "steps"}`; every step of the catalogue with `on`, `settings` and `nodes` |
| `POST /workflows` | `{"name", "from"?: {"id", "version"?}}` | The new workflow, a duplicate when `from` is given |
| `PUT /workflows/{id}` | `{"name"?, "description"?, "steps"}` | The workflow as a new version, or the same one when nothing changes; `403` for a system workflow, `422` for steps that do not fit the catalogue |
| `DELETE /workflows/{id}` | | `{"deleted"}`; `403` for a system workflow, `409` naming the projects of any catalog that use it, or a catalog whose folder is missing (`?force=true` passes over the missing ones) |
| `GET /workflows/{id}/export` | | The workflow as a JSON attachment |
| `POST /workflows/import` | multipart: `file` | The workflow, under a new id when its own is taken; never a system workflow |
| `GET /develop/presets` | | `{"presets": [{"id", "name", "system", "kind", "recipe"}]}`; the system presets, then a person's |
| `POST /develop/presets` | `{"name", "kind": "matching" or "look", "recipe"}` | The preset, without a white balance; `422` for a recipe that is not one |
| `DELETE /develop/presets/{id}` | | `{"deleted"}`; `403` for a system preset |
| `GET /projects/{id}/develop` | | `{"groups": [{"id", "name", "photos", "raw", "reduced", "preset", "matching", "look", "level": {"wb", "exposure"}, "white_balance": {"kelvin", "tint", "as_shot": {"kelvin", "tint"}, "look": {"kelvin", "tint"} or null} or null, "samples": [{"photo_id", "label"}], "renditions": {"matching_mb", "count"}}], "originals_mb"}`; a group is one run and `id` is its run id; `white_balance` is null without RAW |
| `PUT /projects/{id}/develop/{group_id}` | `{"preset"?, "matching"?, "look"?}` | The group; what is sent is stored as it is, and `preset` is only the name shown; `409` while a full pass runs |
| `POST /projects/{id}/develop/{group_id}/reset` | | The group as its preset on its level; `409` while a full pass runs |
| `POST /projects/{id}/develop/{group_id}/white-balance` | `{"kelvin": 2000..15000, "tint": -150..150}` | `{"wb": [r, g, b], "kelvin", "tint"}`; computes only; `422` for a group without RAW or a value out of range |
| `POST /projects/{id}/develop/{group_id}/pick-neutral` | `{"photo_id", "x": 0..1, "y": 0..1}` | `{"wb": [r, g, b], "kelvin", "tint"}` that make the picked patch neutral; `kelvin` and `tint` are null without a camera matrix; `422` for a photograph that is not RAW and for a clipped or almost black patch |
| `POST /projects/{id}/develop/{group_id}/preview` | `{"photo_id", "recipe": recipe or null, "long_side"?}` | A JPEG developed by that recipe, nothing saved; null is the photograph as imported; `long_side` defaults to 1400, at most 2400 |

### contracts/event-stream

The engine's event stream (the second half of contract 2).

Events (`event: <type>`, `data: <json>`): `photo_received {photo_id}`, `photo_registered
{camera, new_points: {xyz, rgb}}` (camera as in `snapshot()`), `photo_held {photo_id, run_id, reason, detail?}` (a
photograph the preview refuses is held as `preview_error`, with the error in `detail`, and
recorded in the catalog), `gaps_updated {count, gaps}`, `run_ended {}`, `job_status {job_id,
state, progress, stages}`. The snapshot's `held` joins the catalog's held photographs and the
preview's flagged ones.
Each event carries `id: <seq>`, numbered per project; `preview` and `gaps` return the `seq` read
before their snapshot, so a client drops the buffered events at or below it.

With device poses ([ADR-0001](ADR-0001-preview-poses-from-the-device.md), 2026-12-23) a
photograph is placed when it lands and never moves: `photo_placed {camera}`, then
`photo_confirmed {camera}` when its tracks confirm it (a photograph whose device pose was untrusted and the images solved gets a second `photo_placed` with `placed_by` images instead; [ADR-0002](ADR-0002-confirm-per-photograph-by-triangulation.md);
`confirmed`, `reprojection_px`), `photo_held {photo_id, reason}` with `too_few_tracks` or
`disagrees_with_device` when they do not (sent for every photograph newly flagged or flagged for
another reason, not only the one that arrived), `points_added {count, xyz, rgb}`, `points_reset
{points, cameras}` (cameras empty) when a track merge deleted points on show and the picture is
sent again whole, and
`surface_updated {version, file, floor_z, triangles, views}` for the TSDF surface the preview
grows from the depth. `gaps_updated` also carries `left_out`, the count per kind of the smaller
gaps it does not list. `photo_registered` and its `reset` remain for photographs without device
poses. Cameras carry `placed_by` (`device` or `images`), `depth_m` and `reprojection_px`; the
snapshot carries `surface`, `floor_z`, `latency` and `unaligned`, the photographs without a device
pose whose model is in a frame of its own and is not drawn.

`GET /events` is the Studio's own stream and carries `catalog_opened {id, name}`.

The phone talks only to this API (pair, read the open catalog, start a run, send photos, end the
run).

**Who may call what.** There are two kinds of token: the Studio's own (the launch token) and a
paired phone's. A phone is refused (`403`) where a route reads the machine's disk, changes where
photographs go, admits or removes devices, or destroys; `401` is a token that is unknown or removed.
The table is the one in `src/recon/service/auth.py`.

| A paired phone may | Only the Studio's own token may |
|---|---|
| Read `/projects`, a project, its preview, gaps, advice | Delete, export, import a project |
| Create a project and a run; send photographs, end a run | Import a folder; list `/import/sources` |
| Upload files and finish an upload | Save or forget the server (`/server`) |
| Read events (project and Studio) | Name a server in a full pass or a share |
| Read `/workflows` and one workflow | Create, save, import, delete workflows |
| Read `/catalogs` | Create, open, rename, remove catalogs |
| | Pause, resume, unpair nodes; a node pair code |
| | Start phone pairing (and its QR); list, remove phones |
| Preview a develop recipe; read a white balance | Rename, tag, archive a project; set its picture |
| | Start or cancel a full pass; publish or remove a share |
| | Save, import, delete develop presets; change or reset a group's recipe |
| | Mark notifications read |

The guard lists the refused routes; every other route accepts either token. A route added without
a guard is open to a phone: [RFC-0022](../rfc/RFC-0022-integrity-and-hostile-payloads.md) §9 turns
that default round.

**A missing catalog folder.** When the open catalog's folder is missing, `GET /projects`
is empty and every write and single-project route answers `503`.

**The open catalog** ([ADR-0004](ADR-0004-catalogs-and-storage-locations.md)). Every project route
answers for the open catalog. Four routes also answer for a catalog left behind, so that work in
progress finishes where it started: the photographs and the end of a run that was open at the
switch, and the files and the finish of an upload started before it. A restart of the Studio ends
this.

**Where a Studio keeps things.** The Studio's home (`--home`, `$RECCE_STUDIO_HOME`, default
`~/.local/share/recce/studio`) holds `tls/`, `tokens.json`, `server.json`, `workflows/`,
`develop-presets/`, `notices.jsonl`, `marker-sheets` and `catalogs.json`. A catalog's folder holds
its projects, `.trash`, `.exports` and `.uploads`; a multipart body spools to `.uploads/tmp` on
that disk, not to the system's temporary folder. One Studio process serves a home, held by a
lock. The first start of a home takes the projects
folder (`--projects-dir`, else `$RECCE_PROJECTS_DIR`, default `~/Recce`) as the catalog "Default"
and copies the files listed above from its `.studio/`, leaving the old ones. Later,
`--projects-dir` adds the catalog in that folder when new; the Studio opens the one last open. A
missing catalog folder is never made again.

### contracts/server-api

The Recce server's API (contract 3). Copied from the build plan as it stood on 2026-12-23. The share rows
are the likeliest to go stale: check them against `src/recon/server/app.py` and amend this page
when they differ.

Base `http://<host>:<port>/server/v1`, bearer token per client (the Studio's and each agent's;
E2E-1 issues them from a pairing code as in contract 2).

**Roles.** A pairing code carries a role, `node` (the default) or `studio`
(`recon server pair-code --studio`), and the token has it. Jobs, nodes and shares take a `studio`
token; registering, leasing and reporting on tasks take a `node` token; the other role gets `403`.
A `node` token reads only the inputs of the tasks it holds and uploads only while it holds one, and
acts only on its own agents. A token from before roles keeps every right until it is paired again.

**Versions.** `recon.SERVER_PROTOCOL` (2) is the protocol between server, Studios and agents, in
`GET /health` and the answer to `POST /pair`. An agent refuses a server of another protocol, and the
Studio's `GET /server` warns. Update in this order: the server, then the nodes (with the install
line), then the Studios. The database records a schema number (2), and an older server refuses a
database written by a newer one.

| Method and path | Body | Answer |
|---|---|---|
| `PUT /blobs/{sha256}` | raw bytes | `201`; the store refuses bytes whose hash differs; `403` for a node that holds no task |
| `HEAD /blobs/{sha256}` | | `200` or `404`, so the Studio uploads only what is missing; `403` for a node asking for what is not an input of its task, as `GET` |
| `GET /blobs/{sha256}` | | raw bytes |
| `POST /jobs` | `{"kind": "full_pass", "inputs": {"intrinsics", "poses", "preview": "<sha256 of snapshot JSON>", "depth": [...], "confidence": [...], "working_images": [...], "look_images": [...]}, "recipe": "e2e-1", "params": {"products"?, "targets"?: {"<stage>": ["<node name>"]}, "workflow"?: {"id", "version"}}}` | `{"job_id"}`; `400` for targets of another shape or an unknown stage; a targeted stage waits for its nodes |
| `GET /jobs/{job_id}` | | `{"state", "progress", "stages": [{"stage", "state", "attempts", "reason"?}], "outputs": {"mesh": "<sha256>", "datasheet": "<sha256>"}, "error"?}`; stages in recipe order; a queued stage no live node can take has the state `waiting for a node` and the `reason` (none paired offers it, offline or paused, another version, aimed elsewhere, memory or backend) |
| `POST /jobs/{job_id}/cancel` | | `{"job_id", "state"}`; an unfinished job becomes `cancelled`, its queued and leased tasks are cancelled, and the holder of a leased one gets `409` on its next call; a finished job is left alone; `404` for an unknown job |
| `POST /agents/register` | `{"name", "backends": ["cpu", "cuda", ...], "memory_gb", "stages": ["mesh/tsdf", ...], "versions": {"<stage>": "<version>"}, "machine"?}` | `{"agent_id"}` |
| `POST /tasks/lease` | `{"agent_id"}` (required) | `200 {"task_id", "stage", "inputs", "params", "lease_s": 60, "cache_key", "version"}` or `204`; a task goes only to an agent that offers its stage at the server's version, and a task of a targeted stage only to a listed name; `404` for an unknown agent, `403` for another pairing's |
| `POST /tasks/{task_id}/heartbeat` | `{"agent_id"}` | `{"lease_s": 60}`; `409` when the lease is lost |
| `POST /tasks/{task_id}/complete` | `{"agent_id", "outputs": {"name": "<sha256>"}}` | `{"ok": true}`; the same result sent again is accepted |
| `POST /tasks/{task_id}/fail` | `{"agent_id", "error", "retryable"?}` | `{"ok": true}`; a `retryable` failure (the network, the node) queues the task again while attempts remain, any other fails the job |
| `GET /nodes` | | `{"nodes": [...], "queue": [...], "offered_stages": [...], "live_s"}`; a node carries its `role`, `versions` and `behind` (stages at another version than the server's) |
| `POST /nodes/{node_id}/pause`, `.../resume` | | `{"node", "paused"}` |
| `DELETE /nodes/{node_id}` | | `{"node", "unpaired": true}`; `409` for the caller's own pairing |
| `POST /shares` | `{"bundle": "<sha256 of a zip>", "kind": "anonymous" or "protected", "password"?, "expires_in_s"?}` | `{"share_id", "url", "kind", "expires_at"}`; the server stores a salted scrypt hash, never the password; `400` for a protected share without a password of 8 to 256 characters, a password on an anonymous one, or a lifetime outside 1 second to 365 days |
| `GET /shares` | | `[{"share_id", "kind", "created_at", "expires_at", "expired", "views"}]`, newest first |
| `DELETE /shares/{share_id}` | | `{"ok": true}`; removes the bundle, its settings and its view count; the id is 32 lowercase hex characters, anything else is `404` |

A lapsed lease is collected when jobs or nodes are read or work is asked for: the task is queued
again, and fails its job after three attempts. A lapsed lease stays the agent's until another is
given the task, so a late heartbeat or result counts. A done task's result is reused by cache key
(input hashes, parameters, stage version); `recon server cache --clear [--stage S]` stops the reuse.

The server also answers these routes (from `src/recon/server/app.py`), besides the agent build
under `/install/` (RFC-0020):

| Method and path | Body | Answer |
|---|---|---|
| `GET /health` | | `{"ok": true, "name": "...", "version", "protocol"}`; no token |
| `POST /pairing/start` | `{"role"?: "studio" or "node"}` | Only from the server's own machine (`403` otherwise): `{"code": "6 digits", "expires_in_s": 300, "fingerprint": null, "scheme": "http", "role"}` |
| `POST /pair` | `{"code": "...", "client_name": "...", "replaces"?: "<old token>"}` | `{"token", "server_name", "fingerprint": null, "scheme": "http", "role", "protocol"}`; single use; a wrong code is `403`, and repeated wrong codes void the code; `replaces` ends the old pairing and keeps its pause |

The share gateway is a separate process: `GET /s/{share_id}/` serves the bundle's `index.html`
(a three.js viewer of the mesh and the About card); it reads only its own bundle directory.

### contracts/share-gateway

The share gateway is a separate process: `GET /s/{share_id}/` serves the bundle's `index.html`
(a three.js viewer of the mesh and the About card); it reads only its own bundle directory. An
expired share answers `410` with a short page. A protected share answers `401` with a password
form until `POST /s/{share_id}/` (form field `password`) succeeds with `303` and a one-hour signed
cookie scoped to `/s/{share_id}/`; five wrong passwords per share in five minutes answer `429`. The
gateway counts each served index page in `.views/` beside the bundles; settings live in `.meta/`.

### contracts/agent-stage

The agent's stage interface (contract 4).

```python
# src/recon/stages/__init__.py
StageFn = Callable[
    [dict[str, Path], dict, Path], dict[str, Path]
]  # inputs, params, workdir -> outputs


@dataclass(frozen=True)
class Stage:
    name: str
    version: str
    backends: tuple[str, ...]
    fn: StageFn


STAGES: dict[str, Stage] = {"mesh/tsdf": ..., "mesh/textured": ..., "datasheet/full": ...}
```

The build plan placed this interface in `src/recon/agent/stages.py` and typed `Stage` as the
callable; the code puts the registry in `src/recon/stages/` and `Stage` is the record above.

`STAGES` lives in `src/recon/stages/` and is imported by both the server (placement and cache
keys) and the agent (execution).

## Constraints

Non-negotiables. A change to one needs an ADR that supersedes it (RC-04 §1 holds the rationale).

| Anchor | Constraint | Source |
|---|---|---|
| §constraints/C1 | The preview first: any choice that trades preview speed against anything else favours the preview, except honesty about scale and coverage | owner, 2026-11-29 |
| §constraints/C2 | The laptop alone is a complete product; more machines make it faster and complete, never different | brief §1 |
| §constraints/C3 | Nothing leaves without a statement: every result carries its frame, scale state, coverage and provenance | RC-03 §5 |
| §constraints/C4 | The originals never leave the person's disk; only the working set travels | owner, 2026-11-27 |
| §constraints/C5 | The licensing boundary: MIT code, copyleft tools only as separate processes, restricted weights never shipped, no data in the repository | [LICENSING](../LICENSING.md) |
| §constraints/C6 | Private by default: interiors and robot captures stay on the person's machines; renting a GPU needs a human's go each time | RC-04 §1 |
| §constraints/C7 | Whatever hardware the person has: Metal, CUDA, HIP or Vulkan, or only a CPU; nothing assumes an NVIDIA box | RC-04 §1 |
| §constraints/C8 | The engine is the product and the faces are thin: UI, HTTP API, MCP and CLI hold no logic of their own | RC-04 §1 |
| §constraints/C9 | A scale statement is one of four states (`metric`, `metric-from-priors`, `scaled-by-markers`, `arbitrary`); a learned model never sets scale | RC-03 §1; RC-P8 |
| §constraints/C10 | Only the share gateway serves the open internet, read-only; it has no route to the store or the coordinator | RC-04 §3.2 |

Constraint C6 is stated but not enforced in code: `stays_home` is written to `project.json` and
no placement rule reads it yet.

## Stack

Locked choices. "Decided" names who decided and when; an ADR number replaces it when one exists.

| Anchor | Layer | Choice | Decided | Status |
|---|---|---|---|---|
| §stack/engine | Engine language | Python 3.12, one package `recon`, `uv`, `ruff`, `pytest` | RC-04 §2.1 (Step 0) | Built |
| §stack/registration | Registration | COLMAP through pycolmap 4.2; global mapping for a whole set, incremental for the preview | RC-P1 | Built in the preview |
| §stack/dense | Dense, mesh, texture, splat | PatchMatch (CUDA, HIP), Delaunay and TSDF meshing, mvs-texturing, gsplat on CUDA, Brush on the laptop | RC-04 §2.3 | TSDF mesh built; the rest planned |
| §stack/service | Engine service | FastAPI on Uvicorn; JSON over HTTP; server-sent events | RC-04 §2.4 | Built |
| §stack/ui | Web UI | SvelteKit 3, Svelte 5, Vite 8, static build; three.js | owner, 2026-12-22 | Built |
| §stack/shell | Studio shell | Electron; macOS first | owner, 2026-11-27 and 2026-12-22 | Planned |
| §stack/capture | Capture app | Swift and SwiftUI, ARKit, iOS 17 target | owner, 2026-12-22 | Built |
| §stack/stores | Stores | SQLite catalog per project (`catalog.sqlite3`), SQLite coordinator (`server.sqlite`), content-addressed blobs, Parquet for large tables | RC-04 §2.5 | Catalog, coordinator and blobs built; Parquet planned |
| §stack/protocol | Agent protocol | Own pull protocol, 60 s leases, three attempts, tasks named by cache key | RC-04 §3.3 | Built |
| §stack/security | Transport and pairing | Private certificate authority, mutual TLS, QR pairing | RC-04 §3.1 | The Studio engine: built (2026-12-23), a self-signed EC P-256 certificate pinned by its SPKI and a QR pair URL; the phone app's pinning, mutual TLS and the server's TLS planned |
| §stack/agents | Agent packaging | Container per backend (CUDA x86_64, CUDA arm64, ROCm, CPU); native on Macs | RC-04 §3.3 | Planned |
| §stack/rental | Rented pools | OpenTofu declarations in `infra/` | RC-04 §3.3 | Planned |
| §stack/mcp | Agent interface | MCP Python SDK, stdio, a client of the HTTP API | RC-04 §2.4; robotics-lab, 2026-11-24 | Planned |
| §stack/gate | The gate | `make check`: ruff, pytest, `make ui` (svelte-check and `node --test`), strict mkdocs build, `scripts/check_docs.sh` | AGENTS.md | Built |

## Map

The state board for the tech plane. When an RFC closes into an ADR, six places change together:
the new ADR file, the RFC's status, this table's RFC row, this table's ADR rows, the stack entry if
the ADR locks one, and the RFC index ([rfc/index.md](../rfc/index.md)).

### RFCs

Every RFC is Draft v0.1. RFC-0001 to RFC-0019 opened 2026-12-23 from RC-04 §12 (sixteen) and from the open items of RC-03 and RC-01 that are RFC-shaped (three); RFC-0020 opened 2026-12-24 from the first full passes on the owner's captures. "Closing gate" names the point in the
build whose evidence closes it: the **first build** is RC-04 §11, **RC-P7** is the distribution
test, **owner captures** are the first real captures after Step 0. RFC-0021 opened 2026-12-24 from the owner's question on sharing render hardware. RFC-0022 opened 2026-12-24 from the integrity audit.

| RFC | Title | Status | Closes into | Closing gate |
|---|---|---|---|---|
| [RFC-0001](../rfc/RFC-0001-preview-budget.md) | The preview's budget | Draft v0.1 | ADR (pending) | First build |
| [RFC-0002](../rfc/RFC-0002-coverage-rule-thresholds.md) | The coverage rule's thresholds | Draft v0.1 | ADR (pending) | First build, against reference scans |
| [RFC-0003](../rfc/RFC-0003-partitioning-large-registrations.md) | Partitioning large registrations | Draft v0.1 | ADR (pending) | RC-P7 |
| [RFC-0004](../rfc/RFC-0004-rented-agents.md) | Rented agents: provider and access rule | Draft v0.1 | ADR (pending) | RC-P7 |
| [RFC-0005](../rfc/RFC-0005-when-renting-pays.md) | When renting pays | Draft v0.1 | ADR (pending) | RC-P7 |
| [RFC-0006](../rfc/RFC-0006-when-an-original-travels.md) | When an original must travel | Draft v0.1 | ADR (pending) | Owner captures |
| [RFC-0007](../rfc/RFC-0007-one-project-on-two-computers.md) | One project on two computers | Draft v0.1 | ADR (pending) | Owner captures |
| [RFC-0008](../rfc/RFC-0008-texturing.md) | Texturing quality | Draft v0.1 | ADR (pending) | First build with a textured product |
| [RFC-0009](../rfc/RFC-0009-refraction-and-housing-ports.md) | Refraction through housing ports | Draft v0.1 | ADR (pending) | Underwater benchmark capture |
| [RFC-0010](../rfc/RFC-0010-the-develop-module.md) | The develop module | Draft v0.1 | ADR (pending) | Develop module build |
| [RFC-0011](../rfc/RFC-0011-point-level-of-detail.md) | The point level-of-detail format | Draft v0.1 | ADR (pending) | First scene past the scene's point budget |
| [RFC-0012](../rfc/RFC-0012-next-best-view.md) | Capture advice: next-best view | Draft v0.1 | ADR (pending) | Second capture run of the first build |
| [RFC-0013](../rfc/RFC-0013-recipe-selection.md) | Recipe selection | Draft v0.1 | ADR (pending) | Owner captures |
| [RFC-0014](../rfc/RFC-0014-benchmark-set.md) | The benchmark set | Draft v0.1 | ADR (pending) | First build's room |
| [RFC-0015](../rfc/RFC-0015-dense-path-on-macs.md) | A dense path on Macs | Draft v0.1 | ADR (pending) | First build on a Mac |
| [RFC-0016](../rfc/RFC-0016-sharing-with-live-lidar.md) | Sharing with live lidar scouting | Draft v0.1 | ADR (pending) | The live lidar vision's first prototype |
| [RFC-0017](../rfc/RFC-0017-photo-identity-in-outgoing-documents.md) | Photo identity in outgoing documents | Draft v0.1 | ADR (pending) | Owner captures |
| [RFC-0018](../rfc/RFC-0018-structured-model-format.md) | The structured model's format | Draft v0.1 | ADR (pending) | The first build that needs a structured model |
| [RFC-0019](../rfc/RFC-0019-robot-link.md) | The robot link | Draft v0.1 | ADR (pending) | Owner captures (robotics-lab's first real capture sets) |
| [RFC-0020](../rfc/RFC-0020-render-agents-anywhere.md) | Render agents anywhere | Draft v0.1 | ADR (pending) | Owner captures (the desk and the living room) |
| [RFC-0021](../rfc/RFC-0021-shared-render-capacity.md) | Shared render capacity: members, invitations, a rendering service | Draft v0.1 | ADR (pending) | Two Studios joined by invitation to one server |
| [RFC-0022](../rfc/RFC-0022-integrity-and-hostile-payloads.md) | An inventory at every hop and limits at every boundary | Draft v0.1 | ADR (pending) | A capture with corrupted transfers; a crafted archive refused |

### ADRs

| ADR | Title | Status |
|---|---|---|
| [ADR-0001](ADR-0001-preview-poses-from-the-device.md) | Preview poses come from the device where it has them | Accepted; confirmation rule superseded in part by ADR-0002 |
| [ADR-0002](ADR-0002-confirm-per-photograph-by-triangulation.md) | Confirm each photograph by triangulation at its device pose | Accepted; its 4 px limit superseded by ADR-0003 |
| [ADR-0003](ADR-0003-confirmation-limit-is-an-angle.md) | The confirmation limit is an angle, and skipped photographs are matched later | Accepted |
| [ADR-0004](ADR-0004-catalogs-and-storage-locations.md) | Catalogs, and where a Studio keeps things | Accepted; the home and several catalogs built, storage locations not |

### Decisions awaiting an ADR

Decisions made in the concept package or by the owner that no ADR records yet. Each is a direct
ADR (no RFC) once the first build confirms it:

- Python as the engine language, revisited only on a measurement (RC-04 §2.1).
- Content-addressed files as the artifact store; SQLite per project and per coordinating machine (RC-04 §2.5).
- The own pull protocol with 60 s leases (RC-04 §3.3).
- The Studio in Electron, with SvelteKit for the web UI (owner, 2026-11-27 and 2026-12-22).
- The five modules and who coordinates what (owner, 2026-12-22).
- Scale is stated, never inferred; a learned model never sets it (RC-P8, RC-01).
- Recipes and tuned settings live in a private repository (owner, 2026-11-26).

## Changelog

- **v0.1, 2026-12-23.** First version. Components from the code at the head of 2026-12-23;
  contracts 2 to 4 moved here from the build plan, as they stood on main, with the build plan's
  amendments that bear on them folded in as "Rules that hold across the contracts"; constraints
  and stack from RC-04 v0.5; the map lists the nineteen RFCs opened from RC-04 §12.
- **2026-12-24.** The engine API gains catalogs, storage and the Studio's event stream; the
  Studio's state moves from the projects folder to its home (ADR-0004, first phase).
- **2026-12-24.** The engine API gains uploads, the server link, paired phones and model export,
  and the table of who may call what; folder import reads subfolders. The server API gains token
  roles, the protocol number, stage versions at registration and lease, the lease reaper and
  retryable failures.
