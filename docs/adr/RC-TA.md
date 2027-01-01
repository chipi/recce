# RC-TA: Technical architecture reference

> Status · v0.1 · 2026-12-25
> Mode · Reference: read by linking into a section, never end to end
> Sources · [RC-04 Technical Architecture](../photogrammetry/concept/RC-04-technical-architecture.md) v0.5 ·
> [RC-03 Data Catalog](../photogrammetry/concept/RC-03-data-catalog.md) · the code in `src/recon`, `apps/studio` and
> `apps/ios` at the head of 2026-12-23; the integrity and protocol parts at commit e7b185b (2026-12-24);
> the Library, a pass's cameras, the print form and the phone's sending at commit 4202e9a (2026-12-24);
> measurements, scale, true-size export and what a pass left out after commit 5ca6bde (2026-12-25);
> leases, retries and waiting reasons at commit cc33d8f (2026-12-25);
> adding photographs, from the change that follows commit 2fa9e2b (2026-12-25)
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
| §components/capture-app | Capture app | Takes photographs with ARKit's pose, intrinsics and depth; sends each to a Studio as it is taken; sends photographs taken elsewhere from the photo library or Files | `apps/ios/` | Built. Pairs by the Studio's QR code, pinning its certificate, or by a typed address and code; [what it sends in the background](#the-phones-sending) |
| §components/studio-engine | Studio engine | The person's workbench service: projects, runs, photographs, the preview, the gap list, import from a folder, full passes and shares as a client; keeps the catalogs, one open; serves the built UI | `src/recon/service/`, `src/recon/project/`, `recon studio` | Built (contract 2) |
| §components/preview-engine | Preview engine | Places each photograph, confirms it by triangulation at its device pose, grows the TSDF surface, computes coverage and the gap list | `src/recon/preview/`, `model/`, `gaps/`, `quality/`, `surface.py` | Built (ADR-0001: the device pose places; ADR-0002: its own tracks confirm or flag it; ADR-0003: within 1 degree, and skipped photographs are matched later) |
| §components/studio-ui | Studio UI | The pages of RC-05: projects, pairing, live scene, report, jobs, shares, import, settings | `apps/studio/` | Built (SvelteKit). Its Electron shell, `apps/desktop/`, packages an app for Mac (signed ad hoc) and for Linux; signing and notarisation have not run ([RFC-0023](../rfc/RFC-0023-studio-desktop-app.md)). In it, phones are switched on from the tray or app menu or the pairing page's button, the page's bridge (`window.recceDesktop`) has only `phones`, and the packaged app starts with no command-line switch |
| §components/server | Recce server | Accepts full-pass jobs, splits them into tasks, leases tasks to agents, keeps blobs by hash, accepts shares; knows its owner and members and keeps each one's jobs, blobs, cached results and shares apart | `src/recon/server/`, `recon server` | Partial: the coordinator, the blob store and the share endpoint are built (contract 3); placement uses stage and its version, backend, memory, the job's node targets, the task's earlier attempts, members' file rules and [each node's measured speed](#which-node-runs-a-task), not cost; the web module is not built |
| §components/local-compute | Local compute | The server and node a Studio runs for itself on the same computer: started, linked, watched and stopped with it ([contract](#contractslocal-compute)) | `src/recon/local/`, `recon studio --local-compute` | Built, and shown by the UI; the desktop app passes the flag |
| §components/share-gateway | Share gateway | Serves published bundles to anyone with the link, read-only | `src/recon/share/`, `recon share` | Partial: anonymous and password-protected shares, expiry and view counts are built; per-recipient invites are planned |
| §components/render-agent | Render agent | Pulls a leased task, fetches inputs by hash, runs one stage, returns outputs by hash | `src/recon/agent/`, `src/recon/stages/`, `recon agent` | Built (contract 4); the six stages of [contracts/agent-stage](#contractsagent-stage) on cpu, cuda, mps and rocm backends |
| §components/station | Station | The Studio in a mode for a robot's operator | none | Planned |
| §components/mcp-server | MCP server | `recon mcp`, on stdio, for a person's own agent: a client of the Studio's HTTP API with an [agent login](#agent-logins), holding no logic of its own | `src/recon/mcp_server.py` | Partial: the read tools of [RFC-0024](../rfc/RFC-0024-ai-pathways.md) are built; no acting tool |
| §components/programs | Programs | The list of programs a build may fetch for a person, and fetching, checking and unpacking them ([contract](#contractsprograms)) | `src/recon/tools/` | Built: the list, the installer, the Studio's routes and pages over them, and a node that looks in the tools folder; the desktop app does not pass `--local-compute` yet |

Components RC-04 names that no code holds yet: the recipe loader, the
agent container files (`agents/`) and the rented-pool declarations (`infra/`).

**Deployments** (RC-04 §3.1). The laptop alone runs the Studio engine, a Recce server and an
agent as three processes; with `--local-compute` the Studio starts and links the other two
([ADR-0043](ADR-0043-the-studio-runs-its-own-server-and-node.md)). A server at home and a rented
server run the same program.

## Contracts

Every contract below is live: the code answers it. Three Recce processes expose HTTP:

| Anchor | Process | Base | Authentication |
|---|---|---|---|
| §contracts/engine-api | Studio engine | `/api/v1` | Bearer token from pairing, the launch token, or an [agent login](#agent-logins)'s |
| §contracts/server-api | Recce server | `/server/v1` | Bearer token per client, from its own pairing or invitation |
| §contracts/share-gateway | Share gateway | `/s/{share_id}/` | None: the link is the capability |

The Studio engine and the Recce server serve TLS with a certificate each makes, pinned by its
[public key](#tls-and-the-pin); mutual TLS is planned (RC-04 §3.1). Contract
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
  without, unless the workflow's camera step says another working size; never upscaled) and are optional for the TSDF; `mesh/textured` paints the mesh with them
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
- **The files route** serves only `recce/reconstructions/*/products/` and refuses any other path,
  and to a paired phone only the newest finished full pass's.
- **Intrinsics.** The engine converts the principal point to COLMAP's convention (pixel centre at
  0.5, 0.5) on ingest and records it under `conversions`.

### contracts/engine-api

The Studio engine's HTTP API (contract 2). Copied from the build plan as it stood on 2026-12-23. The import and share
rows are the likeliest to go stale: check them against `src/recon/service/app.py` and amend this
page when they differ.

Base `http://127.0.0.1:<port>/api/v1` for the Studio UI; a phone uses `https://<address>:<port>/api/v1`
and pins the certificate's public key ([which addresses work](#which-addresses-a-phone-can-reach-a-studio-at);
`recon studio --no-tls` keeps plain HTTP, which the phone refuses). Every request
except `GET /health`, `POST /pair` and `POST /login` carries `Authorization: Bearer <token>`. JSON
unless stated; a [download](#downloads) carries a ticket in its address instead.

| Method and path | Body | Answer |
|---|---|---|
| `GET /health` | | `{"ok": true, "version": "...", "api": 1, "min_app_api": 1}`: `api` goes up when an answer a phone reads changes shape; `min_app_api` is the oldest app this Studio serves. A phone's routes take an optional `X-Recce-App-Api` header and answer `426` to one below it. `POST /pair` answers the same two fields |
| `POST /login` | `{"code": "..."}` | Only where the Studio serves [sign-in links](#signing-a-browser-in): `{"token": "..."}`, the Studio's token, for the one-time code of a sign-in link; `403` for a code that is used, expired or unknown, and from another computer unless the Studio was started for the network |
| `POST /downloads` | `{"path": "/projects/{id}/export?results=true"}` | `{"url": "/api/v1/...&ticket=..."}`: the address with a [ticket](#downloads); `422` for what is not downloaded this way |
| `GET /projects/{id}/model-export/{key}` | | The file `model-export?prepare=true` made, once |
| `GET /projects/{id}/export/{key}` | | The zip `export?prepare=true` made, once |
| `DELETE /projects/{id}/jobs/{job_id}/server` | | `{"freed_bytes"}`: a finished job deleted from its server, the project keeping the job and its results; `409` while it runs or when nothing of it is there; `502` when the server does not delete it; `on_server` in the job list says whether it is still there |
| `GET`, `PUT /servers/{server_id}/public-url` | `{"url": "https://..." or null}` | The address the server's share links start with, asked of the server with the owner's login; each share in `GET /projects/{id}/shares` carries `reach` and `reach_words` |
| `GET /activity` | | `{"items": [{"kind", "label", "project": {"id", "name"} or null, "catalog": {"id", "name"} or null}]}`: the work a quit would cut, in every catalog; the Studio's own token only. `kind` is `import`, `upload_intake`, `upload_arriving` (a request being answered, or an upload touched in the last 120 s), `export`, `share` (being published), `capture_open` (an open run that had a photograph in the last 60 s; held in memory, so lost at a restart), `archive_import`, `backup`, `take_in`, `move`, `check`, `program_download` (a program being downloaded, checked or unpacked), `full_pass_send` (a pass its server does not have yet) or `local_pass` (a pass the local server holds while its node runs; it also has `progress`, 0 to 1) |
| `POST /pairing/start` | | `{"code": "6 digits", "expires_in_s": 300, "addresses": ["https://host:port", ...], "usable_addresses": [those an iPhone can use], "scheme": "https" or "http", "fingerprint": "sha256/<base64 SPKI>" or null, "studio_name", "pair_url": "recce://pair?v=1&code=...&name=...&fp=...&addr=...&addr=...", "catalog": {"id", "name"}}`; addresses leave out bridge interfaces and come [in the order the phone tries them](#which-addresses-a-phone-can-reach-a-studio-at); the Studio UI shows it |
| `GET /pairing/qr` | | `image/svg+xml`: the QR of `pair_url` for the live pairing code (starts one when none is live; never extends a code) |
| `GET /pairing/addresses` | | `{"addresses": [{"host", "url", "kind", "works", "reason"}], "recommended": {the same, "why"} or null, "blockers": [{"id": "loopback", "tls_off" or "no_network", "text"}], "warnings": []}`: [which addresses a phone can use](#which-addresses-a-phone-can-reach-a-studio-at), loopback left out; starts no pairing code |
| `POST /pair` | `{"code": "...", "client_name": "iPhone"}` | `{"token": "...", "studio_name": "...", "scheme": "...", "fingerprint": "sha256/..." or null, "catalog": {"id", "name"}}`; single use |
| `GET /catalogs` | | `{"open": id, "catalogs": [catalog]}`; a catalog is `{"id", "name", "path", "exists", "open", "projects", "bytes", "disk": {"free_bytes", "total_bytes"}, "move": Move or null}`, `move` the catalog's [running or unfinished move](#moving-a-catalog-and-its-locations); `projects`, `bytes` and `disk` are null when its folder is missing, and `bytes` is null while its first count runs longer than 2 s (ask again); `damaged` (`{"kept", "message"}`) is there while the copy of a [damaged `catalogs.json`](#what-a-studio-cannot-read) is |
| `GET`, `PUT /studio-settings` | `{"rented_nodes"?: bool, "phones_run_passes"?: bool}`; a setting not sent stays | What is set for the Studio as a whole, kept in `studio_settings.json` in its home; a file that is missing or cannot be read leaves each off. `PUT` takes the Studio's own token only; `422` for anything but booleans and for a body that names none |
| `POST /catalogs` | `{"name", "path"?, "existing"?}` | As `GET /catalogs`, the new one last; the path defaults to a folder named from the name beside the first catalog's; an existing catalog folder is taken in; `409` for a path that is, holds or is inside another catalog, is in or holds the Studio's home, or is not empty and not a catalog; `422` for a relative path or a name not of 1 to 200 characters. With `existing: true` only a folder that holds projects is taken in, and nothing is made: `409` for one that is gone or holds none. The Studio's **Add** beside a folder found during the [repair of a damaged list](#what-a-studio-cannot-read) sends it, with the folder's name as the catalog's |
| `POST /catalogs/{id}/open` | | As `GET /catalogs`; `409` with the reason while a full pass, an import or an archive import runs in the open catalog, when a move of either catalog runs, or when the folder is missing |
| `PATCH /catalogs/{id}` | `{"name"?, "to"?: Target, "check"?}` | As `GET /catalogs`; `to` [moves the catalog](#moving-a-catalog-and-its-locations): `200` with the check, or `202` with the Move |
| `DELETE /catalogs/{id}?delete_files=&confirm=` | | As `GET /catalogs`; takes it off the list; `delete_files=true` with `confirm` as its exact name also deletes its projects, trash, exports and uploads, and the folder when nothing else is left in it; with `delete_files`, its `<location>/<uid>` folders go too, and the answer adds `deleted` (`[{"path", "bytes"}]`) and `left_behind` (`[{"path", "why"}]`: not connected, used by another copy, a marker that names another path, or holding a catalog); `409` for the open one, a catalog with an unfinished move, a wrong `confirm` or a run still open in it; with `delete_files`, also for an unfinished import or upload, a folder that holds the home, or a [protected project](#protected-projects) |
| `DELETE /catalogs/{id}?give_up_move=true` | | For a catalog whose folder is gone and whose move renamed some files and did not finish: without it, `409` asking for the disk; with it the catalog leaves the list and the move waits for it |
| `GET /storage?catalog=` | | `{"home": {"path", "bytes", "disk"}, "catalog": {"id", "name", "path", "bytes", "disk", "parts", "locations", "staging"}, "move"}` for the open catalog or the one named; `locations` has `catalog`, `originals`, `results` and `caches`, each `{"path", "default", "state": "ok", "missing", "copy", "moved" or "read_only", "local": true, false or null, "disk_name", "disk", "bytes", "owner"?}`; `staging` is `{"bytes", "items": [{"id", "kind", "name", "bytes", "at", "expired"?, "idle_days"?}]}`, an `upload` idle for over 7 days (`limits.UPLOAD_EXPIRY_S`) being `expired` and listed first; `forgotten` is `[{"id", "kind", "path", "at", "files", "bytes", "differs", "differ"}]`, the forgotten locations that are connected again and hold files the catalog lacks, empty to any token but the Studio's own; `kind` `pending` being an upload whose [import is not finished](#an-import-that-breaks-off), and is empty to any token but the Studio's own, since it names uploads; `bytes` and `parts` are null while they are counted or when the folder is missing; `forgotten_state` is `measuring` while the forgotten disks are first looked into and `unreachable` after 15 s without an answer, `forgotten` then being empty, and is left out otherwise |
| `PUT /catalogs/{id}/locations/{kind}` | `{"to": Target or null, "check"?}` | Moves `originals`, `results` or `caches`, null back inside the projects. `check`: `200 {"mode": "rename" or "copy", "bytes", "files", "free_bytes", "refused", "note"}`. Else `202` with the Move; `422` for a target that will not do, `409` while something runs, `507` without room |
| `POST /catalogs/{id}/locations/{kind}/adopt` | `{"confirm": "<the old path>"}` | The location; rewrites the marker of a folder in state `moved`; `409` otherwise |
| `POST /catalogs/{id}/locations/{kind}/forget` | `{"confirm": "<catalog name>"}` or `{"check": true}` | [Forgets a location](#a-location-whose-disk-is-gone-for-good): `{"kind", "path", "files", "bytes", "photographs", "reconstructions", "projects": [{"id", "name", "trashed", "files", "bytes", "photographs", "names": [at most 100], "reconstructions"}]}`, with `check` what it would answer and nothing done; `409` unless the location is not connected and its folder not there, with a move open, while a thread works in the catalog, or for another name; the Studio's own token only |
| `POST /catalogs/{id}/forgotten/{entry}/bring-back` | | `{"copied", "bytes", "differs": [path], "failed": [path]}`; `404` when its disk is not there, `507` without room, `409` while a move or another copy runs; the Studio's own token only |
| `POST /catalogs/{id}/forgotten/{entry}/leave` | | `{"left"}`: it is no longer offered; the Studio's own token only |
| `GET /catalogs/{id}/delete-preview` | | `{"folders": [{"path", "bytes", "state"}], "left_behind": [{"path", "why"}], "protected"?: [name]}`: what a delete with files removes and leaves; `protected` names the catalog's [protected projects](#protected-projects) and is left out when there are none |
| `GET /moves/{id}` | | The Move: `{"id", "catalog", "kind", "source", "target", "mode", "phase", "running", "rolled_back", "bytes_done", "bytes_total", "files_done", "files_total", "current", "seconds_left", "error", "message", "damaged", "kept"}` |
| `POST /moves/{id}/cancel`, `/resume`, `/discard` | | The Move; `cancel` is `409` once the switch has begun or when it does not run, `resume` answers `202`, `discard` is `409` once the new place is in use |
| `POST /moves/{id}/abandon` | `{"confirm": "<catalog name>", "disk": "<a path in `missing`>"}` | The Move in phase `abandoned`, with `abandoned`: what was not removed and what is only on the missing disk; `409` before the switch, with no disk missing, or for another name; deletes nothing |
| `GET /catalogs/{id}/old-copies` | | `{"items": [{"move", "kind", "disk", "cause", "removable", "files", "bytes", "paths", "takeable"?}], "measuring"?, "unreachable"?: [{"move", "kind", "disk"}]}`: what closed moves left that can be seen now; answers within 2 s, `measuring` naming the moves whose places are still walked and `unreachable` those whose places fail or give no answer for 15 s (ask again) |
| `POST /moves/{id}/old-copies/remove`, `/keep` | `{"confirm": "<catalog name>"}` for `remove`; `{"cause"?}` for `keep`, the line to stop listing, else all of the move's | `{"removed", "bytes", "kept"}`; removes a file only while it and its new copy hash as recorded; `keep` stops the listing |
| `POST /moves/{id}/old-copies/take-in` | | `{"taken", "stayed", "why"?: [{"path", "why"}]}`, `why` giving [the reason a file stayed](#moving-a-catalog-and-its-locations) where there is one: of the files in the move's old places, those the current place lacks are copied there, read back and removed from the old one, and are [listed by the catalog](#moving-a-catalog-and-its-locations) at once; a database, its log or a project record is taken only with a whole project the catalog does not hold; a second call takes nothing; `409` while a move or another copy runs |
| `POST /catalogs/{id}/leftover` | `{"path", "confirm": "<file name>"}` | `{"removed"}`; only a `.recce-part` file inside the catalog, its locations or an open move's source; else `422` |
| `POST /storage/staging/clear?catalog=` | `{"ids"}` | `{"removed", "bytes"}`; only items the listing still holds, and never one of `kind: "pending"` |
| `POST /storage/staging/put-aside?catalog=` | `{"id"}` | `{"put_aside"}`: ends a `pending` item's import and [keeps its files](#an-import-that-breaks-off); `409` when its project was deleted; the Studio's own token only |
| `POST /storage/staging/finish?catalog=` | `{"id"}` | `{"finishing"}`: takes up the import of a `pending` item from its staged copies; `404` when there is none, `503` while another import runs in the project; the Studio's own token only |
| `GET /events` | | Server-sent events of the Studio: `catalog_opened {id, name}` |
| `GET /projects` | | `[{"id", "name", "created_at", "photo_count", "rejected", "latest_photo": {"run_id", "photo_id"} or null, "thumbnail", "picture_pinned", "protected", "outcome", "workflow": {"id", "version", "name", "latest_version"}, ...}]`; `outcome` is the latest full pass's `{"state": "complete or partial", "poor", "reasons"}`, null without one, from its datasheet (judged from the registration for a pass stored before outcomes); `name` and `latest_version` are null when the workflow no longer exists, and `workflow` is null until [the first photographs choose it](#the-first-workflow) |
| `GET /projects/{id}` | | The row above with `runs` (`run_id`, `kind`, `device`, `started_at`, `ended_at`, `photos`, `rejected`, on an open run `receiving` (a photograph arrived in the last 60 s; held in memory, so false after a restart), and `captured` with the first and last capture time or `undated` when its photographs hold none), oldest first, `history` (`at`, `who`, `what`), newest first, [`preview_stale`](#the-library), and `strays` where there are any: `{"left_out", "suggested"}`, each `[{"run_id", "photo_id", "name", "width", "height", "rest": [w, h]}]` ([stray pictures](#the-library)) |
| `POST /projects` | `{"name", "workflow"?: {"id"}}` | `{"id"}`; creates the project folder (RC-03 §3) in the open catalog's folder; without a `workflow` the project has none yet (`null` here and in its rows, and `"workflow": null` in `recce/project.json`) until its [first photographs choose it](#the-first-workflow); an unknown one is `422`; a name is 1 to 30 characters (`limits.PROJECT_NAME_CHARS`), on create and on rename, and an older longer name is kept as it is |
| `POST /projects/{id}/runs` | `{"kind": "capture_set", "device": "..."}` | `{"run_id", "catalog": {"id", "name"}}` |
| `POST /projects/{id}/runs/{run_id}/photos` | multipart: `image` (HEIC, JPEG or PNG), `depth` (optional 16-bit PNG), `confidence` (optional 8-bit PNG), `meta` (JSON: one `images.json` record of RC-03 §2.2 with the version-2 fields of §2.3) | `202 {"photo_id", "sha256", "status", "files"}`; the preview runs after the answer ([transfers](#transfers-and-their-answers)) |
| `POST /projects/{id}/runs/{run_id}/end` | `{"manifest": {..., "items"?}, "cameras": {...}}` | `{"ok": true}`, with `inventory` when the manifest carries `items` or the run has ended; `409` while something is missing ([transfers](#transfers-and-their-answers)). A run ended with no photograph, no `sha256` and no `items` listed is removed: `{"ok": true, "removed": true, "inventory"}`, and the same `removed` to a repeat of the call. `409` "Photographs are still arriving for this run." when the Studio's own token ends a paired phone's run that had a photograph in the last 60 seconds |
| `GET /projects/{id}/events` | | Server-sent events, below |
| `POST /projects/{id}/import` | `{"root", "rel"?}` or `{"folder": "/path"}`, and optionally `"workflow": {"id"}`, `"include_deleted": true` | `{"run_id", "found", "runs": [{"run_id", "found", "captured": {"from", "to"} or "undated": true}], "already", "deleted", "unreadable", "not_imported_files": [{"name", "reason"}], "not_imported", "unreadable_folders", "message"?}`, and with nothing to add `{"found": 0, "runs": [], "already", "deleted", "unreadable", ..}` with no `run_id` and no run made: which files are new is settled before any run is. The folder is a [place](#where-the-studio-looks) (`root`, `rel`) or a `folder` that lies inside one. The engine reads JPEG, PNG, HEIC and camera RAW from it and every folder under it, with [videos](#videos) (MP4, MOV, M4V, MKV, AVI), on its own computer (hidden and system folders and the Studio's own are passed over, links to files and folders are not followed), at most 50,000 new files (past that nothing is read; a folder of more than 200,000 photographs and videos is `422`); a file with a photograph's or a video's suffix that is not taken (TIFF, WebP and other formats the Studio does not read, a hidden file, a link) is named in `not_supported` (`[{"name", "why"}]`, at most 100) and counted in `not_supported_count`, both absent when there is none; a file that is a [damaged or missing original](#what-an-import-remembers) is written back and counted in `repaired`, absent when none; `unreadable` counts the files that are no photograph it can store, judged by their headers, and `not_imported_files` names at most 100 of them (beside new files they are also recorded on the first run); `not_imported` counts the new ones over the limit (`message` says so) and `unreadable_folders` the folders it could not open. `found` counts the files of the runs made. `already` counts those the project holds and `deleted` those a person [deleted from it](#what-an-import-remembers), which `include_deleted` brings back. It splits the photographs into runs by EXIF capture time (a gap over 30 minutes starts a run; undated ones form the last run; a RAW file with no EXIF to read is dated by the file), and ends each run. `run_id` is the first run. Each video makes a run of its own, listed in `runs` as `{"run_id", "found": 0, "video": name}`; `already` and `deleted` count videos too. `503` with `Retry-After` while another import runs; `422` for a folder outside every place, the home folder or above it, one that holds no photograph or video or cannot be read, both or neither of `root` and `folder`, or an unknown workflow; a chosen workflow is recorded in each run's header; on a project without a workflow yet it becomes the project's, and without one the files [choose it](#the-first-workflow), which the answer says as `workflow_chosen`: `{"id", "name", "why"}` |
| `POST /projects/{id}/import/cancel` | | `{"cancelling"}`: whether an import was running; no more video is read and no more of its frames are stored, what is stored stays; photographs of the same import still come in; the Studio's own token only |
| `GET /import/places` | | `{"local", "ask", "places": [{"root", "rel", "label", "kind": "card", "volume", "home" or "folder", "state"?: "unreadable", "camera"?, "photographs"?, "raw"?, "videos"?}]}`, cards first; `local` says the browser is on the Studio's computer; `photographs` counts every photograph file, `raw` those among them that are RAW, and only a card carries them and `camera`; on a Mac it opens nothing under Pictures, Desktop or Downloads, and while `ask` is true ([permissions](#where-the-studio-looks)) it opens no mounted volume: each is listed by name, without `camera` or counts. A mount or named folder that has not answered in 2 s has `state: "unreadable"` |
| `GET /import/browse?root=&rel=` | | `{"root", "rel", "path", "parent" (null at the root), "state": "ok", "waiting_permission" or "unreadable", "here": {"photographs", "raw", "videos"}, "under": {"photographs", "raw", "videos", "complete"}, "folders": [{"name", "rel", "photographs", "raw", "videos", "complete"}], "samples": [name], "videos": [{"name", "duration_s"?}], "truncated"}`; `photographs` counts no video; `not_supported`, in `here`, `under` and `folders`, counts what a folder import names as not taken, and is absent when there is none; a folder's first 20,000 entries are listed, and `truncated` says there are more; `videos` lists at most 50 of this folder's, with the duration an MP4 or QuickTime header states, nothing decoded; at most 500 folders and 6 samples; counting stops after 40,000 entries or 2 s and answers `complete: false`; `waiting_permission` when the listing has not returned in 5 s; `404` for anything that is not a place |
| `GET /import/thumbnail?root=&rel=` | | A JPEG with a long side of 192 px of a photograph in a place, a RAW file's from the preview it carries; held in memory, nothing written; `404` for anything else |
| `GET /import/permissions` | | `{"ask"}`: true on a Mac, to a browser on the Studio's computer, until the next row is answered |
| `POST /import/permissions` | `{"skip"?: true}` | `{"places": [{"label", "state": "allowed", "refused" or "not_answered"}]}`: opens Pictures, Desktop, Downloads and each mounted volume in turn, so that macOS asks, waiting at most 30 s for each; records in [`first_run.json`](#the-setup-after-the-first-start) that the question is answered, and with `skip` on a Mac that it was put off |
| `GET /setup` | | `{"needed", "role": "owner", "member" or null, "steps": [{"id": "catalog", "permissions", "rendering", "nodes" or "phone", "state": "todo", "done", "skipped" or "not_applicable", "detail"}]}` ([the setup](#the-setup-after-the-first-start)) |
| `POST /setup/{step}` | `{"state": "done" or "skipped"}` | As `GET /setup`; records the step; the step `all` closes the setup, and with `skipped` marks every step without a record; `404` for another step |
| `POST /setup/reset` | | As `GET /setup`; forgets the record and offers the setup until it is closed again |
| `GET /setup/server-line?host=` | | `{"lines", "built", "local"}`: `lines`, the [server's install line](#a-server-on-its-own-machine) per address of this Studio with `--host` set to `host`, empty without `host` or without a server build (`built` false); `local`, the two commands that install a server on this computer and print its Studio pairing code; `422` for a `host` that is not an address |
| `POST /projects/{id}/uploads` | `{"device"?, "count"?, "items"?: [{"index", "name", "bytes"}], "workflow"?: {"id"}}` | `{"run_id"}`, the upload's id; `count` is how many files the sender intends; with `items`, `count` is their number; `429` with `Retry-After` while the token has 4 uploads in progress |
| `POST /projects/{id}/uploads/{upload_id}/files` | multipart: `file`, and optionally `index` (the file's place in the batch) and `sha256` | `{"photo_id", "sha256", "bytes", "status"}`, `photo_id` being the file's name; two files with one name are both kept, and a file sent again under its `index` (without one, its name and content) counts once; `status` is `verified`, `unverified` or `duplicate`; `413` over 200 MiB; `422` for a file that is not a photograph, past 50,000 files, or with `hash_mismatch` or `size_mismatch`; `507` when the disk is full, or too full for everything the token has staged, the latter with `unfinished_bytes` and `unfinished_uploads` (`[{"upload_id", "project_id", "bytes", "at"}]`, this token's other uploads that hold files, which it may delete), which `detail` sums up as "3 unfinished uploads from this phone hold 4.1 GB"; `404` for any token but the upload's and the Studio's own; `409` once a finish of the upload has begun |
| `POST /projects/{id}/uploads/{upload_id}/videos` | multipart, as `files` | As `files`, for a [video](#videos): `413` over 8 GiB, `422` for a name that is not a video's |
| `POST /projects/{id}/uploads/{upload_id}/finish?partial=&only_new=` | | `{"run_id", "photos", "runs", "missing", "refused": [name], "items": [{"index", "name", "status", "reason"?}]}`, asked again for 24 hours and answered the same; the files are imported as a folder's are, a video into a run of its own. Before the answer, each staged file is opened by its header: one that cannot be read as what its suffix says, or is over a limit, is `rejected` with the reason and never `verified`, and its bytes are kept, as received, in `runs/<run>/unreadable/` (under the upload's id when no run is made), listed in the inventory and never removed by the Studio; `unreadable` and `not_imported_files` name them. A file sent without a `sha256` is `unverified`, here and in the inventory. The staged files and their folder are flushed to the drive, and the [import's record](#an-import-that-breaks-off) written, before the answer; `repaired` counts the [originals written back](#what-an-import-remembers), absent when none. `404` for any token but the upload's and the Studio's own. `409` while fewer files than `count` have arrived or been refused, unless `partial=true`: `detail` is `{"message", "declared", "received", "missing", "missing_indices"}` (the last only when every file carried an `index`, at most 100); `422` when the upload holds no photograph; `503` with `Retry-After` while another import runs in the project; with `only_new=true`, which the browser sends and the phone does not, files the project holds and files a person deleted from it are left out, the answer adds `already`, `already_indices`, `deleted`, `deleted_indices`, `unreadable` and `not_imported_files`, and with nothing to add `run_id` is null and `runs` empty; a project without a workflow [takes one](#the-first-workflow) as for a folder, and the answer says `workflow_chosen` |
| `DELETE /projects/{id}/uploads/{upload_id}` | | `{"ok": true}`; the staged files are removed; only the token that started the upload may, anyone else is answered `404`; also after a restart, while no import is recorded for it (`.uploads/.senders/<id>` holds the token's hash) |
| `GET /projects/{id}/preview` | | `snapshot()` with `seq`, and `held`: `[{"photo_id", "run_id", "reason"}]`, the photographs stored but never sent to the preview (an import without a focal length: `no_camera_calibration`), read from the catalog |
| `GET /projects/{id}/gaps` | | `gaps.json` with `seq`; each gap says [what to do](#what-the-gap-list-and-the-advice-say) |
| `GET /projects/{id}/advice` | `?kind=phone\|drone\|diver\|camera`, else the workflow's mode, else guessed | `{"kind", "summary", "items", "photos"}`: [what to do differently](#what-the-gap-list-and-the-advice-say) in the next capture, computed at the request |
| `GET /projects/{id}/next-pass` | `?map=true` | phones may read; what to do before the next pass ([RC-IA](../uxs/RC-IA.md#before-the-next-pass)), from the newest finished full pass, the one before it that was given other photographs, the pass's rough surface ([ADR-0037](ADR-0037-a-pass-brings-a-rough-surface-with-its-evidence.md)) and the coach's analysis of both passes; nothing is computed on a node and no new record is stored. It does not wait for the coach. `{"state": "none"}` without a pass; else `{"state": "ready", "reconstruction", "title", "change", "added", "headline", "things", "fixed", "top", "note", "cannot_tell", "rough"}`, with `"more": {"state": "computing", "retry_after_s"}` while the coach still reads, every sentence worded by the service (`recon.next_pass`), no name and no path of this machine. `rough` is `{"url", "few_views", "narrow_deg"}`, the address of `rough.ply` among the pass's files and the limits of a weak part, or null. A thing is `{"id", "number", "state": "new" or "open", "source": "pass", "do", "why", "where", "picture": {"run_id", "photo_id", "turn", "mark": {"x", "y"} or null} or null, "place": {"centre", "radius"} or null, "seen_by": [{"run_id", "photo_id"}], "stand": [{"position", "toward", "suggested": true}], "gap_id": null, "places": [{"place", "picture", "seen_by", "stand"}]}`; places that take one sentence are one thing, whose own `place` and `picture` are the first's. At most one thing is the side never photographed ([ADR-0038](ADR-0038-a-side-never-photographed-is-told-from-the-cameras.md)): it has `"kind": "side"`, `"arc": {"centre", "radius", "from_deg", "to_deg", "mid"}` (degrees counterclockwise from +x seen from above; `from_deg` in [0, 360), `to_deg` and `mid` above it and possibly past 360), `"between"`, the two photographs at the edges with their `number` in the order of capture, `stand` spots along the arc, and no `place`. `fixed` holds `{"id", "number", "do", "why", "state": "fixed"}`. A place is in the pass's frame. `why` is measured; `do` and `stand` are suggested. `seen_by` goes by each camera's position and lens, not by what stands in between. `map=true` adds `frame` and `map`: `{"cameras": [[x, y]], "points": [[x, y, r, g, b]]}`, at most 3,000 points, null where up is not known; also `plan_page: true`, this Studio serves the plan's page, and `cameras`: `[{"run_id", "photo_id", "position": [x, y, z]}]`. Each entry of `fixed` also has `places`: `[{"place": {"centre", "radius"}}]` in this pass's frame, empty where the two frames are not fitted or the task had no place. `503` when the project's files are not there |
| `GET /projects/{id}/datasheet` | | `datasheet.json` of the latest reconstruction, its `scale` as [in force](#measurements-and-scale); a paired phone gets no `frame.georeference` and no `previous` in `product_states`; a full pass's carries `outcome`, also where it was stored before outcomes, and, not for a paired phone, `job` where its `made_with.json` has one. A product with a lighter copy for viewing has `view_file` and `view_path`, a mesh or a splat among them also `bytes`, the full file's size; while a [missing one](#the-point-cloud-and-the-extras) is being made, `view_making` and `bytes`, not for a paired phone. Without depth the `mesh` product is the dense mesh under a second name and says so with `same_as: "mesh_dense"`: one file, loaded once |
| `GET /projects/{id}/findings` | | the Studio's own token; `{"reconstruction", "state", "measured", "unchecked", "possible", "not_computed", "rerun"}`: the coach's findings of the latest full pass, with no model; `measured` holds the measured findings shown by default (a named list), `unchecked` the other measured ones, none with a cause guessed for one photograph in its evidence, `possible` what is not measured; `not_computed` says in plain words what was not assessed; a focal-length finding of a pass made with `sfm/colmap` before 19, or with no record, is left out and `rerun` says so, else it is null; the analysis and its kept copy are those of the coach's route below; while it runs the answer is `state: "computing"` with `retry_after_s`; 404 without a finished full pass |
| `GET /projects/{id}/model-export?formats=&product=&size_mm=&fill=&wall_mm=&base=&bed_mm=&scale_ratio=` | | A zip of the latest full pass's model in the asked formats (`obj`, `ply`, `glb`, `stl`, `3mf`, and `points` for the [dense point cloud](#the-point-cloud-and-the-extras), `404` where the pass has none) with `report.json`, repeated in the `X-Recce-Export` header; with `prepare=true` it answers `{"report", "download"}` instead, the file kept for one fetch; `scale_ratio` (1 to 10,000) prints at [true size 1:N](#print-export); `409` without a finished full pass, and for `scale_ratio` while the size is unknown or for a product [not built in that frame](#print-export); `422` for options out of range (`size_mm` 10 to 2,000, `wall_mm` 0.2 to 20, a `bed_mm` side 10 to 10,000), for a print under 10 mm or a wall over a quarter of it, and when only print formats are asked and no print file is made (it is not watertight, or would be more than 200 pieces) |
| `GET /server` | | The default [linked server](#the-linked-servers): `{"server": null}`, or `{"server", "reachable", "name"?, "version"?, "warning"?, "error"?}`; `warning` says the server speaks an older or newer protocol than the Studio, the token is a render node's, or the server refuses it |
| `POST /server` | `{"server", "token", "pin"?}` | Links the server, or replaces the link at that host and port, and makes it the default; as `GET /server`; `422` for an address that is no `http(s)` URL or holds a user or query, for a pin with an address that is not `https://`, or one that is not `sha256/<base64>`; `409` where this Studio is a member there |
| `DELETE /server` | | `{"server": null}`; forgets the default link |
| `GET /servers` | | `{"servers": [{"id", "label", "server", "role": "owner" or "member", "default", "encrypted", "pin", "member_id", "joined_at", "reachable", "error", "name", "version", "features", "warning", "member_name"?, "allows_owner_access"?}]}`, asked of every server at once; no answer of any route holds a token; the Studio's own token only, as every `/servers` route |
| `POST /servers` | `{"server", "token", "pin"?, "label"?}` | The link, by the server's token |
| `POST /servers/pair` | `{"server", "code", "pin"?, "label"?}` | The link, by a Studio pairing code; an `https://` address needs the pin, loopback included: `recon server pair-code` prints it beside the code; `422` for a refused code or a render node's |
| `POST /servers/join` | `{"line"}` | The link as a member, by `recce-invite:v1:<address>:<code>:<pin>`; `422` for a line without a pin, `409` where the server is linked already (the code is not spent), `502` for a certificate that is not the pinned one |
| `PUT /servers/default` | `{"id"}` | `{"default"}` |
| `PATCH /servers/{id}` | `{"label"}` | The link |
| `DELETE /servers/{id}?leave=&confirm=` | | `{"removed", "deleted"}`; forgets the link; with `leave=true` (a member, `confirm` the link's label) first leaves the server, which deletes the member's data there, and `deleted` carries its counts; the link stays when the server does not answer |
| `GET /servers/{id}/addresses` | | `{"addresses"}` for an invitation: the server's own address unless it is loopback, and this machine's other addresses when the server runs on it; the owner's link only (`409`) |
| `GET`, `POST /servers/{id}/invitations`, `DELETE .../{invitation_id}` | `{"name", "address"}` | The server's [member routes](#members-and-isolation) passed through, its refusals in its own words; the owner's link only |
| `GET /servers/{id}/members`, `DELETE .../{member_id}?confirm=<name>` | | The same |
| `PATCH /servers/{id}/members/{member_id}`, `GET`, `PUT /servers/{id}/queue` | `{"weight"?, "max_running_jobs"?}`, `{"window_hours", "owner_hours"}` | A member's [limits and the queue settings](#usage-and-the-queue) passed through; the owner's link only |
| `GET`, `PUT /servers/{id}/scores` | `{"on": true or false}` | The server's [node scoring](#which-node-runs-a-task) switch, passed through; the owner's link only. Settings shows it on each server the Studio owns |
| `GET`, `PUT /servers/{id}/late-results` | `{"hours": 1 to 336}` | The server's [late-result window](#housekeeping-on-a-node), passed through; the owner's link only |
| `GET /servers/{id}/holdings?member_id=` | | [What the server holds](#what-a-server-holds-and-how-it-is-removed), each job with `project` `{"state": "here", "gone" or "unknown", "id", "name"}` as this Studio knows it; `409` from a server without the route |
| `POST /servers/{id}/holdings/delete` | As the server's | The same, passed through; `everything` needs `confirm` to be the server's name (`409`). The projects then stop saying the server has what was deleted; the catalog is not otherwise changed |
| `GET /projects/{id}/holdings` | | `{"servers": [{"server_id", "label", "jobs", "shares", "bytes", "error"}]}`: what linked servers hold of the project |
| `POST /projects/{id}/holdings/delete` | `{"shares"?: bool, "dry_run"?: bool}` | Deletes the project's jobs, and with `shares` its share links, on every linked server: `{"jobs", "shares", "freed_bytes", "cancelled"}` |
| `GET /servers/{id}/usage?from=&to=&by=` | | The server's [usage](#usage-and-the-queue) passed through: everyone's for the owner's link, the member's own for a member's |
| `GET`, `PATCH /servers/{id}/me` | `{"allows_owner_access"}` | The same; a member's link only |
| `GET /about` | | `{"version", "build", "packaged", "installed", "python", "system", "release", "kernel", "machine", "licence": {"package", "source"}, "api", "min_app_api", "this_computer": {"state", "reason"}, "programs": [{"name", "title", "version"}]}`: what a bug report needs, with no host name, address, folder or person; `release` is the macOS product version, a Linux distribution's `ID` and `VERSION_ID`, or the Windows version's numbers, and `kernel` the leading numbers of the kernel release only (empty on Windows), since a kernel build can carry the machine's name; `build` is null for a checkout, `packaged` true for the desktop app only, `installed` for a node's or server's installation, `licence.package` as the build's list says, null where it names none and for a run from source, `programs` the downloaded ones that are installed; the Studio's own token only |
| `GET /licences` | | `{"from": "package", "installation" or "environment", "package", "source", "families": [{"name", "licences", "asks", "parts"}], "components": [{"name", "version", "kind", "licence", "family", "permissive", "in"}]}`: [every part the Studio carries](../reference/licence-inventory.md), the desktop app's, a node's or a server's from the file its build wrote, a run from source's read from its environment once, with `package` null; the Studio's own token only |
| `GET /this-computer` | | [This computer's state](#contractslocal-compute), without asking any server; the Studio's own token only |
| `GET /programs` | | [The programs](#contractsprograms) as this computer has them; the Studio's own token, from this computer, with `--local-compute` (`409` without it, `403` from another computer) |
| `POST /programs/{name}/download`, `DELETE /programs/{name}/download` | | Start the download, one at a time for each program, or stop it; the same list; the same refusals; `409` with the line when this computer cannot use the program |
| `DELETE /programs/{name}` | | Every version and unfinished download of it; `409` while it is downloaded, while a pass runs on this computer, or while its server cannot be asked whether one does |
| `POST /this-computer/retry`, `POST /this-computer/enable` | | Try the local server and node again; add them where another server is linked or the link was removed. The state; the Studio's own token only; `409` without `--local-compute` |
| `GET /nodes` | | `{"servers": [{"id", "label", "role", "default", "reachable", "error", "nodes", "queue", "offered_stages"}], "studio_build", "this_computer": [the local pair's state](#contractslocal-compute)}`, asked of every server at once with a short limit each; phones may read; a Studio that computes adds `programs`: per stage `{"program", "state": "installed", "download", "unsuitable" or "unavailable", "why"}` of this computer |
| `POST /nodes/{node_id}/pause` or `resume`, `DELETE /nodes/{node_id}`, `POST /nodes/pair-code`, each `?server=<id>` | | On that server, else the default; the owner's link only (`409`) |
| `POST /nodes/{node_id}/commands?server=<id>` | `{"kind", "params"?, "stop_task"?}` | A [command to the node](#housekeeping-on-a-node), the owner's link only; `422` for limits out of bounds |
| `GET /pairings` | | `{"pairings": [{"id", "client_name", "paired_at", "last_used_at"}]}`, the paired phones; times are epoch seconds, null where not recorded |
| `DELETE /pairings/{id}` | | `{"removed": id}`; the phone's token stops working and its event streams close; `404` for an unknown one |
| `GET /projects/{id}/runs/{run_id}/inventory?items=` | | The run's [inventory](#the-inventory); a phone sees the `unreadable/` rows of its own uploads only |
| `GET /projects/{id}/set-aside` | | `{"items": [{"id", "name", "bytes", "reason", "at", "path"}], "count", "bytes"}`, the [files that could not be read](#files-that-could-not-be-read); the Studio's own token only |
| `POST /projects/{id}/set-aside/{item}/retry` | | The import's answer; `422` with the reason while it still cannot be read; the Studio's own token only |
| `DELETE /projects/{id}/set-aside/{item}` | | `{"ok": true}`; the file is deleted; the Studio's own token only |
| `GET /projects/{id}/jobs/{job_id}/inventory?items=` | | The job's [inventory](#the-inventory); `404` for an unknown job |
| `POST /projects/{id}/verify` | | [Checks every stored file](#the-inventory); `409` while the project is being checked |
| `GET /projects/{id}/runs-on` | `?add=splat` for an addition | `{"options": [{"key", "name", "state", "says"}], "chosen", "said"}`: the computers a pass may name on the workflow's server, none where there is one; `says` is what that computer cannot make of the pass and who does; `said` that the remembered one is gone |
| `POST /projects/{id}/jobs/{job_id}/automatic` | | `{"job_id"}`: the running pass [stops waiting for its computer](#a-job-that-names-a-node); `409` when it names none or runs on no server; `502` when the server does not answer |
| `POST /projects/{id}/full-pass` | `{"products"?, "add"?: ["splat"], "from_scratch"?, "node"?: "auto" or a key}` | `{"job_id", "redo"?}`; `from_scratch` computes every stage again and [takes no earlier result](#contractsserver-api), `422` with `add`, `409` for a server without the `from_scratch` feature; photographs without depth with no product on are a pass of [cameras only](ADR-0033-a-pass-may-make-only-cameras.md) (`products: []`), `409` for a server without the `cameras_only` feature; `add` (`fused`, `dense`, `splat`) [adds products](#the-point-cloud-and-the-extras) to the last pass, `422` for another step, `409` when no node can make one, and when [no linked node can hold](#the-point-cloud-and-the-extras) a stage the pass cannot do without; the pass goes to the [workflow's server](#the-linked-servers); `422` for a body that names a server, `502` when that server does not answer, `409` when none is linked; the project's workflow at its version gives the node targets and settings, and the products when the body names none; the job and the datasheet record its id and version; `409` when the workflow cannot be used; on this computer's own server, `409` [`programs_needed`](#contractsprograms) before anything is sent; the Studio's own token only |
| `GET /projects/{id}/passes` | | the Studio's own token; every finished full pass, newest first, `[{"id", "made_at", "shown", "workflow": {"id", "version", "name"}, "settings", "outcome", "placed", "total", "products", "bytes", "scale", "focal", "points", "picture", "picture_stale"}]`: `shown` marks the newest; `workflow` is the job's and null where no job records it; `settings` holds those of `made_with.json` that differ from the workflow catalogue's defaults, null for a pass that keeps none; `products` as `product_states`, and for a pass without them only what it made, as `made`; `bytes` counts the pass's folder, so a carried file counts in each pass that links it; `scale`, `focal` and `points` are the datasheet's own, null where it says nothing; `picture` is when [the pass's picture](#which-pass-a-route-reads) was taken, null without one, and `picture_stale` says that a product in the pass is newer than it (a viewing copy made later is not one) ([which pass a route reads](#which-pass-a-route-reads)) |
| `PUT /projects/{id}/passes/{reconstruction}/picture` | a JPEG of at most 2 MiB | `{"picture"}`, the time of the picture the pass now has: a pass keeps its first one, and the body replaces it only when a product in the pass is newer; `404` for anything but a finished full pass of the project; `422` for what is not such a JPEG; the Studio's own token only |
| `GET /projects/{id}/passes/{reconstruction}/picture` | | the JPEG, with an `ETag` of the file's time and `Cache-Control: private, no-cache` (`304` on a matching `If-None-Match`); `404` without one, or for anything but a finished full pass of the project; the Studio's own token only |
| `GET /projects/{id}/passes/alignment?a={reconstruction}&b={reconstruction}` | | how pass `b` lies in pass `a`'s frame, by the camera centres of the photographs both placed, matched by run and photograph: `{"a", "b", "fit", "why", "shared", "placed": {"a", "b"}, "error_share", "error_limit", "same_frame", "up"}`; `fit` is `{scale, rotation, translation, rms, matched}` with `a = scale * rotation * b + translation`, or null with `why` `no_cameras`, `few_shared`, `on_a_line` or `disagree`; two passes at the phone's poses that cannot be fitted share its frame (`same_frame`); `up` is in `a`'s frame, or null; reads only; `404` for anything but two finished full passes of the project; the Studio's own token only ([ADR-0034](ADR-0034-two-passes-share-a-frame-by-their-cameras.md)) |
| `GET /projects/{id}/full-pass/cameras` | | `{"reconstruction", "frame", "own_frame", "cameras", "points", "from_preview", "photographs"}` of the latest full pass, in its frame: each camera `position` and camera-to-world `rotation` (OpenCV axes), size, `fx fy cx cy`, `model` and `upright`; `points` as `[x, y, z, r, g, b]` or null; `from_preview` the similarity `{scale, rotation, translation, rms, matched}` from the preview's frame, or null; `photographs` the project's photographs against the pass, `{made_at, stored, sent, placed, added, removed, runs: [{run_id, sent, placed}], unplaced: [{run_id, photo_id, name, why?, best_inliers?, said?}], relaxed: [{run_id, photo_id}]}` ([what is said of a photograph](#why-a-photograph-is-not-placed); `added` and `removed` count since the pass; any of them makes it out of date), or null when the pass does not list what went in or brought no cameras; `404` without a full pass; phones may read |
| `GET /projects/{id}/phone` | | The latest full pass in short, for [a phone's results page](#a-phones-results-page): `{"name", "pass": {"reconstruction", "made_at"}, "running", "latest_job"?: {"state", "progress"?, "error"?}, "products": [{"id": "mesh, points or splat", "state": "ready, running or failed", "bytes", "full_bytes", "path", "kind"?, "viewing"?, "carried"?, "step"?, "error"?}], "photographs", "line", "viewpoint", "up", "warnings", "outcome"}`; `latest_job` is there while the newest full pass asked for is `queued` or `running` (with `progress`, 0 to 1) or `failed` (with `error`), with or without a finished pass; a ready product has `kind` (the datasheet's), `viewing` where `path` is the viewing copy and `carried` where it comes from an earlier pass, and a failed one `step` (`fused`, `textured`, `dense` or `splat`); a client takes an absent field as not said; `line` is the pass in words from its datasheet where `photographs` is null (a pass at the phone's poses: photographs used, where the positions came from, the mesh's sides in metres or "size unknown"); `bytes` is the light copy's size, null until it is made; without a full pass `pass` is null and `preview` is the preview's registration or null; phones may read; `photographs` of a pass at the device's poses, which brings no cameras home, has `sent`, `added` and `removed` and no `placed`, in all or per run, and `line` is then given too |
| `GET /projects/{id}/phone/{product}` | | The light copy of `mesh`, `points` or `splat`, or `202` `{"state": "making"}` while it is made (the page asks again), with `X-Recce-Bytes` and `X-Recce-Full-Bytes`; `404` without that product; `422` when the copy cannot be made; phones may read |
| `POST /projects/{id}/phone/start/{first-look or full-pass}`, `POST /projects/{id}/phone/add/{fused, dense or splat}` | `{"seen": job or null}` and nothing else (`422`) | As `full-pass` answers: `{"job_id", "redo"?}`. [A phone's offers](#what-a-phone-may-start) only; `403` with the switch off; `404` for another name; `409` when `seen` is not the newest full pass, a job runs, it is not offered now, or with the offer's own reason |
| `POST /projects/{id}/phone/stop/{job_id}` | | `{"job_id", "state"}`, as `cancel` answers; `403` with the switch off; `404` for a job of another project or another kind |
| `GET /projects/{id}/jobs` | | `[{"job_id", "kind", "state", "progress", "created_at", "server", "server_label", "error", "stages", "warnings"}]`, newest first; a finished full pass also has `outcome` (as in `GET /projects`, null when its reconstruction cannot be read), and, where a product of it failed, was carried or skipped, or the pass before had one it lacks, `product_states` (as in the [datasheet](#the-point-cloud-and-the-extras)) and `registration` (`photos`, `registered`); a failed or cancelled full pass that [can be asked again](#a-job-tried-again) has `retry`: `{"from_scratch"}`; `server_label` is null when no linked server is at that address; `warnings` is what the finished job says is short of its purpose, and a stage that fell short carries its `warning` |
| `GET /projects/{id}/jobs/{job_id}` | | `{"state": "queued, running, done, failed or cancelled", "progress": 0..1, "stages": [{"stage", "state", "attempts", "reason"?, "warning"?}], "warnings": [..], "result": {...}}` |
| `POST /projects/{id}/jobs/{job_id}/cancel` | | `{"job_id", "state"}`; cancels the job on the Recce server first and answers `502` when the server does not cancel it; a finished job is left alone and its state reported |
| `POST /projects/{id}/jobs/{job_id}/retry` | | `{"job_id", "redo"?}`: a [new pass that asks for what this one did](#a-job-tried-again), answered and refused as `full-pass` is; `404` for an unknown job; `409` for a job that is not a failed or cancelled full pass, for one from before the request was kept, when the photographs or develop settings changed, when an addition's pass is no longer the newest finished one, and when the workflow's version is gone; the Studio's own token only |
| `POST /projects/{id}/shares` | `{"kind": "anonymous" or "protected", "password"?, "expires_in_s"?}` | `{"url", "share_id", "reach", "reach_words"}`, [who can open the link](#who-can-open-a-share-link); `password` (8 to 256 characters) is required for `protected` and refused for `anonymous`, `expires_in_s` is 1 second to 365 days, anything else is `422`; `502` when the server cannot enforce the lifetime (the share is taken down); to the [share's server](#the-linked-servers); `422` for a body that names a server; the Studio's own token only |
| `GET /projects/{id}/shares` | | `[{"share_id", "url", "kind", "created_at", "reconstruction", "revoked_at", "server", "expires_at", "expired", "views", "reach", "reach_words"}]`, newest first, the last two saying [who can open the link](#who-can-open-a-share-link); `expires_at` is null for a link that never ends, `views` is the gateway's count read through the server the share lives on and null when that server is not linked or does not say |
| `DELETE /projects/{id}/shares/{share_id}` | | `{"ok": true, "revoked_at"}`; removes the share on the Recce server it lives on first; `409` when that server is not linked, `502` when the server does not remove it; only its own "no such share" counts as gone |
| `GET /projects/{id}/files/{path}` | | A file under a reconstruction's `products/`, any reconstruction's for the Studio's own token. A paired phone reads the newest finished full pass's only: an earlier, running or failed pass's, and a preview's, answer `403` as an earlier pass does on the datasheet; `404` for what is no product file |
| `GET /projects/{id}/measurements` | | [`{"measurements", "current"}`](#measurements-and-scale); phones may read |
| `POST /projects/{id}/measurements` | `{"reconstruction", "a", "b", "name"?, "pixel"?, "detail"?}` | `201` with the measurement; `404` for an unknown reconstruction; `409` past 2,000; `422` for points that are not three finite coordinates or are one point; the Studio's own token only |
| `PATCH /projects/{id}/measurements/{mid}` | `{"name"?, "visible"?}` | The measurement; `404` for an unknown one; `422` for an empty name; the Studio's own token only |
| `DELETE /projects/{id}/measurements/{mid}` | | `{"deleted"}`; `404` for an unknown one; the Studio's own token only |
| `GET /projects/{id}/scale?reconstruction=` | | The [scale in force](#measurements-and-scale); phones may read, and are answered `403` when they name a reconstruction; a name is that of a finished full pass of the project, else `404` |
| `PUT /projects/{id}/scale` | `{"reconstruction", "trust": "model" or "reference"}` | As `GET`; the Studio's own token only |
| `PUT /projects/{id}/scale-reference` | `{"reconstruction", "a", "b", "distance_m" or "distance" and "unit" (`mm`, `cm`, `m`, `in`, `ft`), "sigma"? (one standard deviation, in that unit or in metres), "note"?, "pixel"?, "detail"?}` | `{"id", "scale"}`; the same two points again replace what was typed; `409` past 100; `422` for a distance that is none; the Studio's own token only |
| `GET /projects/{id}/scale-references` | | `{"references": [..]}`, each with its `factor` and `uncertainty`; phones may read |
| `DELETE /projects/{id}/scale-references/{rid}` | | Removes a distance; `404` for an unknown one; the Studio's own token only |
| `PUT /projects/{id}/check-points` | `{"points"?, "observations"?, "unit"}`: the text of the files `label,X,Y,Z` and `photo,label,x,y`, at most 1 MB each; the observations may be empty or never given ([ADR-0050](ADR-0050-points-are-marked-by-hand-and-nothing-of-the-survey-guides-it.md)); files given to a project that had none place the model; `unit` is `m`, `mm`, `ft` or `unknown`; a file not sent stays as it was | what the `GET` answers; `422` with a sentence naming the file and the line, and nothing changed; the Studio's own token only ([ADR-0048](ADR-0048-check-points-are-given-to-a-project-and-judged-in-the-studio.md)) |
| `GET /projects/{id}/check-points?reconstruction={id}` | | `{"given", "reconstruction", "result", "limit", "roles", "placement", "lengths"}` for the newest full pass or the named one: how many points were given and used and why not, the error at each point from a fit that left it out (`result.error` is `{median, max, points}`, null under four usable points), `result.size` (`compared` with `percent`, `no-size`, `unit-unknown`, `no-fit`, each with `words`), `result.misfit` (`{rms, share, words}` where the model does not fit the points, else null), `result.near_line` (the warning, or null), `roles` (label to `control`, `check` or `aside`), `placement` ([ADR-0049](ADR-0049-control-points-place-a-model-when-it-is-read.md): `{state` (`off`, `placed`, `size-only`, `not-placed`)`, why, checked, controls, checks` (each `{given, used}`)`, aside, up, fit, origin, chosen, moved, changed, covers?, line, notes}`; `fit` and `origin` are null for a phone), with `result.error` over the check points where there are any, and each row's `role` and `far` where the points place the model, `pixels` for each point, and `limit`, the line the datasheet carries; `given` null where no files are; phones may read, the newest pass only. An error is recorded as served before it goes; where `marks.json` cannot be written or read the answer carries none and says why. A caller other than the Studio's owner gets no position or photograph name that comes from a hand mark ([ADR-0050](ADR-0050-points-are-marked-by-hand-and-nothing-of-the-survey-guides-it.md)); `lengths` (left out where no points are given) is null, `{withheld}` where the errors cannot be recorded, or `{count, worst, rows: [{from, to, model, survey, difference, a, b}], without: {label: {count, worst}}}` of the pairs of check points of a placed pass, the longest 100 and the worst listed; a phone gets the first row, `a` and `b` null where an end is a hand mark, and no `without` ([ADR-0052](ADR-0052-a-models-size-is-answered-with-one-length-on-it.md)) |
| `PUT /projects/{id}/check-points/roles` | `{"placed": bool, "roles"?: {label: role} or null}`: a `roles` left out keeps them, null restores the default choice | what the `GET` answers; `404` with no points; `422` for an unknown label or role; the Studio's own token only ([ADR-0049](ADR-0049-control-points-place-a-model-when-it-is-read.md)) |
| `DELETE /projects/{id}/check-points` | | Removes the files and the hand marks; `404` where there are none; the Studio's own token only |
| `GET /projects/{id}/check-points/marks?reconstruction=` | | `{"reconstruction", "points": [{label, role, hand, file, usable}]` in the order to mark them`, "unused": [{label, run_id, photo_id, why}], "error"}`; `404` with no points; the Studio's own token only ([ADR-0050](ADR-0050-points-are-marked-by-hand-and-nothing-of-the-survey-guides-it.md)) |
| `GET /projects/{id}/check-points/marks/point?label=&reconstruction=` | | `{"label", "reconstruction", "marks": [{run_id, photo_id, name, x, y, by, residual_px, flagged, unused, shown, after_figure, centred}], "quality": {photographs, angle_deg, spread_units, spread_m, why, warning}, "photographs": [{run_id, photo_id, name, width, height, guide}], "error"}`; `guide` is null, `{kind: "line", points}` or `{kind: "ring", centre, radius}` in full-size pixels; no surveyed position or error; `404` for an unknown point; the Studio's own token only |
| `PUT /projects/{id}/check-points/marks?reconstruction=` | `{"label", "run_id", "photo_id", "x", "y", "centred"?}` | The point's view; `404` for an unknown point or photograph, `422` outside the frame or not finite or past 2,000 marks, `409` where `marks.json` cannot be read; the Studio's own token only |
| `DELETE /projects/{id}/check-points/marks?label=&run_id=&photo_id=&reconstruction=` | | The point's view, or the overview for a label gone from the points file; `404` where there is no such hand mark; the Studio's own token only |
| `GET /projects/{id}/check-points/observations.csv` | | File and hand marks merged, by source name; `X-Recce-Marks-Left-Out` counts hand marks that are unused or whose name two photographs share; the Studio's own token only |
| `GET /projects/{id}/known-lengths?reconstruction=` | | `{"reconstruction", "lengths": [{kind: "bar" or "length", name, said, given_m, model_m, others_m, disagrees, a, b}]}`: each bar or typed length that takes part, with what the size in force (`model_m`) and the other lengths (`others_m`) make of it, those that disagree first; `a` and `b` are its ends in the model; empty where surveyed points size the model; the Studio's own token only ([ADR-0052](ADR-0052-a-models-size-is-answered-with-one-length-on-it.md)) |
| `GET /projects/{id}/shapes` | | `{"shapes": [...], "current"}`, each `{id, reconstruction, frame` (`dense` or `fused` for a pass with two frames, else null)`, kind, name, visible, created_at, current, on, shape, source, state` (`done`, `working`, `refused`, `failed`)`, reason: {code, text} or null, figures: [{figure, title, value, unit, plus_minus, range}], notes: [{code, text}], covers, size_from}`; a paired phone gets `id, kind, name, visible, created_at, current, state, reason, figures, notes, covers, size_from` only and starts no computation ([ADR-0054](ADR-0054-shapes-are-kept-in-model-units-and-sized-when-read.md)) |
| `POST /projects/{id}/shapes` | `{"reconstruction", "on": "mesh_dense", "mesh_textured", "mesh", "points", "splat" or "rough", "kind": "path", "height", "angle", "area", "volume" or "section", "name"?, "shape"}`: `shape` holds spots `{at, pixel?, detail?}` by role: `spots`; `point` with `plane` or `below` (`floor`?); `plane` with `other` or `floor`?; `corners` (`floor`? for an area); `ends` with `between`? | `201` and the shape; `422` or `409` with `{code, text}` where there is nothing to give, and nothing stored; the Studio's own token only ([ADR-0054](ADR-0054-shapes-are-kept-in-model-units-and-sized-when-read.md)) |
| `PATCH /projects/{id}/shapes/{sid}` | `{"name"?, "visible"?}` | The shape; the Studio's own token only ([ADR-0054](ADR-0054-shapes-are-kept-in-model-units-and-sized-when-read.md)) |
| `DELETE /projects/{id}/shapes/{sid}` | | `{"deleted"}`, ending its computation; the Studio's own token only ([ADR-0054](ADR-0054-shapes-are-kept-in-model-units-and-sized-when-read.md)) |
| `POST /projects/{id}/shapes/{sid}/cancel` | | The shape, its computation ended; the Studio's own token only ([ADR-0054](ADR-0054-shapes-are-kept-in-model-units-and-sized-when-read.md)) |
| `POST /projects/{id}/shapes/{sid}/retry` | | The shape, worked out again; `409` on an earlier pass; the Studio's own token only ([ADR-0054](ADR-0054-shapes-are-kept-in-model-units-and-sized-when-read.md)) |
| `GET /projects/{id}/shapes/{sid}/outline` | | `{"id", "kind", "state", "polylines": [{points, closed}] or null, "surface": {origin, u, v, normal, base, band, cell, nx, ny, empty: [[row, column, count]], counted: [[row, column, [heights]]]} or null, "capped"}` (what an area or a volume counted, at most 128 cells a side); the Studio's own token only ([ADR-0054](ADR-0054-shapes-are-kept-in-model-units-and-sized-when-read.md)) |
| `GET /projects/{id}/measurements.csv` | | Every distance and shape: `name, kind, value, unit, plus_minus, range_low, range_high, size_rests_on, notes`, text guarded against formulas; also `measurements.csv` in the owner's model export; the Studio's own token only ([ADR-0054](ADR-0054-shapes-are-kept-in-model-units-and-sized-when-read.md)) |
| `GET /projects/{id}/bars?reconstruction=` | | `{"reconstruction", "bars": [{id, name, length, unit, sigma, aside, ends: {a: {marks, usable}, b}, sized: {length_units, factor, uncertainty} or null, why, others: {length, unit, apart_percent} or null, disagrees}], "state", "error"}`; `state` is the scale answer's `bars`; the Studio's own token only ([ADR-0051](ADR-0051-scale-bars-are-given-by-their-two-marked-ends.md)) |
| `POST /projects/{id}/bars` | `{"name"?, "length", "unit", "sigma"?}`: `length` as typed, `unit` `mm`, `cm`, `m`, `in` or `ft` | `201` and the list; `422` for a length that is none or a 51st bar; `409` where `bars.json` cannot be read; the Studio's own token only |
| `PATCH /projects/{id}/bars/{bar_id}` | any of `name`, `length`, `unit`, `sigma` (null: by its last digit), `aside` | The list; `404`, `409`, `422` as above; the Studio's own token only |
| `DELETE /projects/{id}/bars/{bar_id}` | | The list; `404` for an unknown bar; the Studio's own token only |
| `GET /projects/{id}/bars/{bar_id}/ends/{a or b}?reconstruction=` | | The shape of the point's view above, with `bar` and `end`; `by` is `hand`, `shown` null and `after_figure` false; `404` for an unknown bar or end; the Studio's own token only |
| `PUT /projects/{id}/bars/{bar_id}/ends/{end}?reconstruction=` | `{"run_id", "photo_id", "x", "y", "centred"?}` | The end's view; `404` for an unknown bar, end or photograph, `422` outside the frame, not finite or past 2,000 marks; the Studio's own token only |
| `DELETE /projects/{id}/bars/{bar_id}/ends/{end}?run_id=&photo_id=&reconstruction=` | | The end's view; `404` where there is no such mark; the Studio's own token only |
| `GET /projects/{id}/check-points/photographs?point={label}&reconstruction={id}` | | `{"label", "reconstruction", "photographs"}`: for each placed photograph that sees the point, `run_id`, `photo_id`, `name`, `width`, `height`, `given`, `model` and `survey` as pixels of the full size (`model` null behind the camera or far outside the picture, `survey` null without a fit that left the point out), `offset_px`, `in_front`, `inside`; `404` for an unknown point or none given; phones may read, the newest pass only ([ADR-0048](ADR-0048-check-points-are-given-to-a-project-and-judged-in-the-studio.md)) |
| `GET /projects/{id}/marker-sheet?reconstruction={id}` | | A fresh look for the printed scale sheet in the photographs of a pass that found it, at most 40 of them: `{"state", "why", "looked_in", "could_look_in", "unreadable", "sized_by_markers", "markers", "lengths"}`, each marker with its corners in each photograph and their reprojection offset in full-size pixels; `state` `none` where the pass found no sheet; `404` without a full pass; nothing of the pass is changed; the Studio's own token only |
| `GET /projects/{id}/photos?run=&flag=&status=&q=&sort=&offset=&limit=` | | [The photograph list](#the-library): `{"total", "counts", "filtered", "unplaced", "runs", "photos"}`; phones may read |
| `GET /projects/{id}/photos/{run_id}/{photo_id}/region?x=&y=&w=&h=&size=&reconstruction=` | | A JPEG of a region given in pixels of the full-size photograph, cut from the picture the newest (or named) full pass was made from: the stored photograph, or its developed working copy. Never enlarged, long side at most `size` (16 to 2048, the default); `X-Recce-Copy` (`photograph` or `developed`) and `X-Recce-Copy-Px` (full-size pixels per pixel of that file); `422` for a region under 16 px or not inside the photograph; `404` where there is no such picture; phones may read, the newest pass only |
| `GET /projects/{id}/photos/{run_id}/{photo_id}/target-centre?x=&y=&reconstruction=` | | `{"found": {"x", "y"} or null}`: the centre of a quartered target near a pixel of the full-size photograph, from the picture `region` cuts and from nothing else ([ADR-0053](ADR-0053-the-program-centres-a-mark-on-a-printed-target.md)); `422` outside the photograph or not finite; `404` where there is no such picture; the Studio's own token only |
| `GET /projects/{id}/photos/{run_id}/{photo_id}` | | The list's row with `info` (the file's facts), `inventory` (its items) and `preview` (`{"state", "reason"}` or null); `404` for an unknown photograph; phones may read |
| `GET /projects/{id}/thumbs/{run_id}/{photo_id}?size=` | | A JPEG with a long side of 192 px (the default) or 512 px; `422` for another size; phones may read |
| `PATCH /projects/{id}/photos` | `{"photos": [{"run_id", "photo_id"}]}` or `{"select": {"run"?, "flag"?, "status"?, "q"?}}`, and `"flag": "rejected"` or null | `{"changed", "counts"}`; `422` unless exactly one of `photos` and `select` is given, for an unknown key in `select`, and past 50,000 photographs; `404` for an unknown photograph, and then nothing changes; the Studio's own token only |
| `POST /projects/{id}/photos/include` | `{"photos": [{"run_id", "photo_id"}]}` | `{"changed"}`: the [stray mark](#the-library) taken off those that had it; `404` for an unknown photograph, and then nothing changes; the Studio's own token only |
| `POST /projects/{id}/photos/delete-rejected` | `{"run"?}` | `{"deleted", "bytes", "trash": ".trash/photos/<batch>" or null}`; `404` for an unknown run; `409` while an import or a full pass runs; the Studio's own token only |
| `DELETE /projects/{id}/runs/{run_id}` | | The Studio's own token: the whole run to the trash, answered as the row above; `409` while the run is open, or an import or a full pass runs. A run with nothing in it (no photograph, none in the trash, no record of a file that did not arrive, no import waiting for it) is removed with no trash batch, open or not. A paired phone may remove only such a run that its own pairing started; `409` with the reason otherwise |
| `GET /projects/{id}/trash` | | `{"batches": [{"id", "at", "photos", "bytes"}]}`, newest first; the Studio's own token only |
| `POST /projects/{id}/trash/{batch}/restore` | | `{"restored", "skipped"}`; `404` for an unknown batch; the Studio's own token only |
| `DELETE /projects/{id}/trash/{batch}` | | `{"removed", "bytes"}`: the batch is removed for good; the Studio's own token only |
| `PUT /projects/{id}/thumbnail?pinned=&of=` | a JPEG of at most 2 MiB | `{"thumbnail", "picture_pinned"}`; `pinned=true` keeps a picture a person chose, and a later unpinned `PUT` answers `409`; `of=preview` says the view shows no product, and answers `409` where the project has a picture and a pass of it has a product; the Studio's own token only |
| `DELETE /projects/{id}/thumbnail` | | `{"thumbnail": null, "picture_pinned": false}`: takes the picture and its pin off; the Studio's own token only |
| `PATCH /projects/{id}` | `{"name"?, "tags"?, "archived"?, "workflow"?: {"id", "version"?}, "protected"?}` | The project's row; a `version` left out is the latest; an unknown workflow or version is `422`; `protected` is the [protection switch](#protected-projects); the Studio's own token only |
| `GET /workflows` | | `{"catalogue": {"phases", "steps"}, "workflows": [{"id", "name", "system", "version", "description", "used_by": {"<version>": [{"id", "name"}]}, "used_elsewhere": n}]}`; `used_by` is the open catalog's projects, `used_elsewhere` counts those of other catalogs |
| `GET /workflows/{id}?version=` | | `{"id", "name", "system", "version", "versions", "description", "based_on", "server", "steps"}`; every step of the catalogue with `on`, `settings` and `nodes`; a number setting carries its range in the catalogue |
| `POST /workflows` | `{"name", "from"?: {"id", "version"?}}` | The new workflow, a duplicate when `from` is given |
| `PUT /workflows/{id}` | `{"name"?, "description"?, "steps", "server"?}` | The workflow as a new version, or the same one when nothing changes; `server` is a [linked server's](#the-linked-servers) id or null for the default, and left out stays; `403` for a system workflow, `422` for steps that do not fit the catalogue or an id no server has |
| `DELETE /workflows/{id}` | | `{"deleted"}`; `403` for a system workflow, `409` naming the projects of any catalog that use it, or a catalog whose folder is missing (`?force=true` passes over the missing ones) |
| `GET /workflows/{id}/export` | | The workflow as a JSON attachment, without its server: ids are this Studio's own, and an import leaves it null |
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

#### A job tried again

As a full pass starts, its record keeps what was asked (products, additions, from scratch, the
workflow and version whose settings were resolved, the shipped workflow it was recorded as) and one
hash of the photographs that go in and their develop recipes. Trying it again starts a new job from
that record with the capture description the first one sent, so the server finds the stages it
already ran; a pass from scratch computes them again. The server is the workflow's, or the Studio's
default, as for any new pass. An addition goes onto the newest finished pass, and is tried again only while that is still the pass it was asked for.

#### What the gap list and the advice say

Each gap of `GET /gaps` and `gaps_updated` carries its words in `text` (`src/recon/gaps/words.py`).
The reader is a person holding a camera, and the words follow
[the guidance rule](../uxs/RC-IA.md#words-that-guide-a-capture).

| Field | Holds |
|---|---|
| `text.label` | The tag, one or two words: "Hidden side" (`not_seen`), "Shiny spot" (`no_depth`), "Few photos" (`few_photos`), "Slanted view" (`grazing`), "Too far" (`far`), "One side" (`thin_angle`), "Not used" (`photo_not_joined`), "Misplaced" (`pose_disagreement`) |
| `text.short` | An instruction of at most 34 characters, for a strip over the camera |
| `text.title` | What to do |
| `text.instruction` | How many photographs and from where; it names the nearest photograph when that one is within 2 m |
| `text.why` | What goes wrong in the result otherwise |
| `text.where` | The measured facts as one line: length, height above the floor, distance from a photograph, or the photographs of a stretch. Where the instruction names that photograph, the line says "from there". Absent where nothing is measured |
| `place` | The same facts as numbers, on gaps of a depth surface: `{"length_m"?, "height_m"?, "from"?: {"photo_id", "run_id", "distance_m"}}` |

An item of `GET /advice` is `{"id", "priority", "short", "title", "do", "why", "evidence"}`, worded
for the capture's kind. `title`, `instruction`, `why` and `where` are the fields earlier readers
know; `label`, `short` and `place` are additions, and a reader does without them.

**The mode.** A gap speaks as a phone walk, a drone flight, a diver or a handheld camera
(`src/recon/gaps/mode.py`): the workflow of the latest run, else the project's; `uw-*` is a diver,
`drone` a drone, `camera`, `action` and `dslr` a camera, anything else a phone, and a person's own
workflow takes the mode of the one it was copied from. A diver's ground is the bottom and a way to
both sides a fin kick; a drone's is the ground.

**Where it is** (`src/recon/gaps/geometry.py`), in the frame of `region.centre`:

| Field | Holds |
|---|---|
| `outline` | `[[x, y, z], ..]`, at most 64 points: an edge gap's open edge as a polyline (the longest chain of its points); for a patch of surface or of sparse points, which is only a set of samples, their convex outline on the fitted plane, a closed ring without its first point repeated. Absent where the gap has no surface location (`pose_disagreement`, `photo_not_joined`, too few photographs in all) and on closed lists written before |
| `viewpoints` | Up to two of `{"position", "look_at", "distance_m"}`, on gaps of a depth surface: places a person is sent to, offered only where known safe, else the list is empty. 0.8 to 1.6 m from the gap before the height is set, past an open edge first; air a depth map saw through, or within 0.3 m of a photograph; no surface in the line to the gap. **Phone and camera:** floor (surface facing up) under the place and 0.25 m to every side, reached from a photograph's position that stood on floor by a straight walk over floor seen, no step over 0.3 m in 0.1 m, nothing at body height; the position is at the gap's height between 0.5 and 1.6 m above that floor, else 1.4 m; 0.25 m clear of the surface. **Diver and drone:** no floor; 0.5 m clear of every surface |

**Edges.** Edge points within 0.075 m of one another are one stretch, measured and cut into pieces
along the line (`gaps-3`). An edge gap keeps its id only while at least a fifth of its own edge is
still open: a covered edge closes though another now runs close by.

**What the advice calls done.** `summary` says the capture is covered only when a surface was
measured (the snapshot has one) and no gap is open. Without a surface it says coverage was not
measured, and how many photographs the preview placed. With open gaps of any kind it counts the places and
names the largest kinds; closed gaps do not count. When the latest full pass's `datasheet.json` has
`focal.state` `"undetermined"` (the photographs all look the same way), the first item, `tilt`, asks
for a round with the camera tilted. With nothing to count beside a full pass, `summary` says only that the preview has
no open place: what is left is that pass's to say.

The advice is computed at each request. A gap list is stored in the reconstruction's `gaps.json`
with its words. A stored gap without `text.short` is worded again when it is read
(`src/recon/gaps/reword.py`), from its kind, its evidence and its old `where` line; the file is left
as it is, and a gap whose kind or numbers cannot be read keeps its stored text. The old line names a
photograph and no run: `place.from.run_id` is set when the list has one run, or the gap's own views
are of one run and include that photograph, and is absent otherwise.

#### Which addresses a phone can reach a Studio at

The iPhone app connects over HTTPS only and trusts the Studio's own self-signed certificate by the
pin it got at pairing. iOS lets an app do that only where App Transport Security is relaxed
(`apps/ios/Config/Info.plist`: `NSAllowsLocalNetworking`, and exceptions for `ts.net`,
`100.64.0.0/10` and `fd7a:115c:a1e0::/48`), so with the Studio's own certificate a phone reaches it on a home network or over Tailscale only.
`src/recon/service/phone_address.py` sorts every address the same way.

| Address | Class | Phone |
|---|---|---|
| `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, IPv4 link-local | home network | works, on the same network |
| IPv6 `fc00::/7` and `fe80::/10` | home network | under the local-network rule; not tried on an iPhone |
| A `.local` name, or a name without a dot | local name | works, on the same network |
| The public name of a certificate of the person's own | public name | works if the iPhone trusts the issuer, as it does a public authority |
| `100.64.0.0/10`, a `*.ts.net` name | Tailscale | works, with Tailscale on the phone |
| `fd7a:115c:a1e0::/48` | Tailscale | has its own exception; not tried on an iPhone |
| Any other DNS name (`studio.lan`, `.home.arpa`, an own or a Headscale domain) | other name | refused |
| A public IP address | public address | refused |
| `127.0.0.0/8`, `::1`, `0.0.0.0`, `localhost` | loopback | never offered |

Plain `http://` is refused by the app itself at every address, so a Studio started with `--no-tls`
takes no phone. A Studio listening on loopback only takes none either.

The Studio offers the addresses it has: its MagicDNS name, its interfaces' IPv4 addresses, its
tailnet addresses and, where it listens on every address and its host name ends in `.local`, that
name. The pair code and the pairing answer list them in the order the phone tries them: Tailscale
name, home network, `.local` name, public name (below), bare Tailscale address, IPv6 addresses, then
those it cannot use. An IPv6 address is marked "not tried on an iPhone yet", is never recommended and
is not listed under a pair code; the Studio's HTTPS listener is IPv4 only, so it offers none of its
own. The public name follows the home network so that a phone at home is not kept waiting for it,
and the recommendation names it for use away. A Tailscale name fails its lookup at once on a phone without Tailscale, so it may lead; a bare
Tailscale address would be waited for, so it follows the home network. The first usable one is the
recommended address. The pages list only usable addresses under a pair code (`usable_addresses`).

**A certificate of the person's own.** `recon studio --tls-cert <fullchain.pem> --tls-key
<privkey.pem> --public-name <host[:port]>` serves that certificate on the network listener, so a
phone reaches the Studio by that name from wherever the person's network lets it. The app pins the
key, not the certificate: a renewal with the same key keeps every phone paired, and a new key, or
moving to or from the Studio's own certificate, means pairing again. The key is ECDSA P-256. At
start the Studio refuses, with one sentence and exit status 2: a file it cannot read, another kind
of key, a certificate that does not belong to the key, does not cover the name or has expired. It
warns when others can read the key file, and, at start and in `GET /pairing/addresses`, within 21
days of expiry. A renewed file is read at the next connection. A certificate that changes while it is being read is
not taken: the Studio checks by a handshake in memory that what it loaded is the certificate it
checked. One that fails a check or has
another key is not taken, and the certificate loaded before stays. Whether the iPhone trusts the
issuer cannot be checked from the Studio, so the page says who issued it and does not claim it; a
self-signed one is marked as not working under the public name.

`--network-port <n>` puts the HTTPS listener on its own port, which the pair code carries; the
loopback listener keeps `--port`.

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
pose whose model is in a frame of its own and is not drawn; and, with a model, `lens` (`model`, and
`focal_share`, the median solved focal length over the long side, of the largest model).

`GET /events` is the Studio's own stream and carries `catalog_opened {id, name}`.

The phone talks to this API (pair, read the open catalog, start a run, send photos, end the run) and
shows one page of the web UI, [its results page](#a-phones-results-page).

#### What a phone may start

A paired phone may start a pass, add a product and stop a pass while the Studio's setting
`phones_run_passes` is on; it is off until the owner turns it on, on the Pair a phone page
([ADR-0036](ADR-0036-a-paired-phone-may-start-and-stop-passes.md)). `GET /projects/{id}/phone` then
carries `offers`; without the setting, and from an older Studio, it does not.

| Field | Holds |
|---|---|
| `seen` | The newest full pass asked for, or null; sent back with a request |
| `stop` | The full pass queued or running, or null |
| `starts` | `{"id", "label", "confirm", "reason"}`: `first-look` (not with depth) and `full-pass`, while there is no finished pass or photographs were added since it, and no job runs |
| `additions` | The same, and `failed`, for each product the latest pass does not have: what the Studio's "+ product" entries offer, in their order and words (`tests/fixtures/additions.json`). `confirm` says it when the pass is out of date and all of it is made again |

A `reason` says why an offer cannot be taken: no server linked, no node, or a set too large for
every node. A first look runs the Cameras only workflow with the lens, housing and working size of
the project's workflow. An addition makes the product named and again what the pass holds, not the
workflow's other products. The switch is read once a start or an addition has its turn, and the
project's history says which paired phone started or stopped a pass, by its name (`who` `phone`,
`client` the pairing).

#### A phone's results page

`/phone/projects/{id}` is a page of the Studio's web UI with none of its bars: the 3D view (the
Studio's own scene) over a sheet with the product switch, the pass in one line, the readiness stamps
and the photographs not placed. It reads the pass's cameras (`GET /full-pass/cameras`) to open the
view from the side they were taken from, and draws them with their points where the pass has no
product to show. The phone app opens it in a web view that pins the Studio's key as
its requests do, puts the phone's token in the page's storage before any script runs (in a web view
that keeps nothing), and goes nowhere but `/phone/` and the API of the paired Studio. A Studio
without `--ui` has no such page.

The page loads light copies (`src/recon/service/phone_copies.py`), each made once per
reconstruction, when the full pass comes home (the pass does not wait, and a failure does not fail
it) or else at first request, in a limited child and kept under `recce/renditions/phone/<reconstruction>/`, so they
move with the caches and stay out of an export (a changed develop recipe clears them too, and they are
made again); the copies of an earlier pass are deleted when one is made
for a later pass. The products themselves are not touched.

At most two such children run at once, and one whose copy nobody has asked about for 15 s is
stopped. A copy that could not be made is not tried again for the same file while the Studio runs:
the route answers `422` with the reason, and the page offers the full file. The child writes outside
the catalog, in `phone-staging/` of the Studio's home (`$RECCE_DATA_DIR/phone-staging` when none is
named); a phone's request puts the file in, with its size beside it, and a file of
another size is made again. The page marks what it shows as a light copy: clustering can close
holes and remove thin walls. What the model is fit for comes from the datasheet, never from a copy.

| Product | The light copy |
|---|---|
| `mesh` (textured, else the fused, else the dense mesh) | A GLB of at most about 15 MB: at most 350,000 faces by clustering on a grid (one position per cell, one texture coordinate per cell and chart, so no seam opens), positions quantised (`KHR_mesh_quantization`), textures JPEG of at most 2048 px |
| `points` | At most 500,000 points, every n-th, without normals |
| `splat` | At most 400,000 gaussians, those with the largest opacity times size; the view-dependent colour, which the viewer does not draw, is left out |

The original is loaded only when the person asks, with its size said; for a dense mesh that has
a [viewing copy](#the-point-cloud-and-the-extras), as for a thinned cloud, the original offered
here is that copy.

#### Signing a browser in

The Studio's token is kept in its home, in `token` (mode 0600), across starts; `--token` or
`RECCE_STUDIO_TOKEN` gives one instead, and `--new-token` rotates the kept one. With sign-in links
off, the Studio prints the token at start and the person pastes it. With them on, it says where the
token is kept, or that it was given at the start, and never prints it.

Sign-in links add a route that needs no token (`LOGIN_ROUTE` in `auth.py`). They are on by default
when the Studio serves its pages (`--ui`) and opens them in this computer's browser: with `--open`,
or without it when started in a terminal on a desktop. They are off by default otherwise, for a
service and with `--no-open`. `--login-links` turns them on and `--no-login-links` off. The desktop
app starts the service with `--no-open`, so they are off there.

A sign-in link is `http://<address>/#code=<code>`: the code is in the fragment, which no server or
log receives, works once, lasts 5 minutes and is exchanged at `POST /login`; the page removes it
from the address and the history first. The Studio prints a link at start when it serves its pages
and either opens them or writes to a terminal (a service's log gets none), and `recon studio
--login-link` makes another for a Studio already running with links on, a service too: it writes the
code's hash into the home the Studio reads.

#### Downloads

A browser saves an export or a marker sheet itself, so that the page never holds the file. It asks
for a ticket (`POST /downloads`) and fetches the address without a token. A ticket works once, for
60 s, for exactly that path and query, and carries no more than the token that asked for it. Each
export request writes a file of its own under the catalog's `.exports`, removed when the answer
ends; what a killed Studio left is removed before the next export.

A project's export leaves out the viewing copies of the [dense mesh and the
splat](#the-point-cloud-and-the-extras) (`mesh_dense_view.glb`, `splat_view.ply`): an imported
project makes them again when the Studio first asks for the pass. It copies the catalog first and lists the files after it, so a photograph that
arrives meanwhile makes no row without its file, and a capture is never made to wait. A file that
goes while the export runs fails it (`409`). A file that was gone already does not: the archive
records each in `recce/missing.json` with the row's size and hash, the answer counts them
(`X-Recce-Missing`; with `prepare=true`, `{"missing", "files": [the first 5], "download"}`), and an
import marks those rows missing in the inventory, never present. An import refuses an archive in
which a photograph, depth or confidence file is missing without being recorded so, or is not what
was recorded (`422`). An entry of `recce/missing.json` with `found_sha256` is a damaged file that a
[backup](#backups-of-a-catalog) took as it was: it is accepted only with that hash, and marked
`mismatch`. An import passes over `__MACOSX/` and `.DS_Store`.

#### The record of a pass

[ADR-0042](ADR-0042-a-pass-records-everything-that-was-chosen.md). `made_with.json` beside each
pass holds, under `format: 1`, everything that was chosen for it; the ADR lists its keys.
`service/pass_record.py` writes it: `begin` when the job starts (the workflow and every step as
resolved, the runs and their develop recipes), `finish` when the pass is stored (the photographs
sent and left out, the job's parameters, every stage's version and parameters, the working size,
the scale, what was carried). A distance given or removed rewrites its `scale`.
`stages["mesh/openmvs"].params.min_point_distance` is the distance the node built the mesh with,
`from` `node`, the finest one included; a node that does not say it leaves no such key.
While control points place the pass, `scale.points` holds `{roles, chosen, files` (the hashes of the two files, and of the hand marks where there are any)`,
unit, state, similarity, origin, figures}` ([ADR-0049](ADR-0049-control-points-place-a-model-when-it-is-read.md)):
written when a pass finishes and when the roles or the files change, and removed with them; after a
change the shown pass's is written before the answer and the others' after it. It holds `covers` too
in a pass with two frames. While a project has scale bars, `scale.bars` holds `{sha256` (of the bars
file), `chosen` (each bar's id, name, length, unit, sigma and aside), `used, factor, uncertainty}`
([ADR-0051](ADR-0051-scale-bars-are-given-by-their-two-marked-ends.md)): written when a pass finishes and after each change of a bar. An export without
results and a lean backup hold the records and no result. No route serves it whole; it is a file of
the project. The server's `made_by`, which a node copies into the datasheet's provenance, has
beside `stages` a `versions` object: per stage, `stage_version`, `recce` and `build`.

A release leaves a project, a server database and a node's settings under
`tests/fixtures/releases/<release>/`, made once by `scripts/make_release_fixture.py`;
`tests/test_release_fixtures.py` opens every one with today's code.

#### Backups of a catalog

[ADR-0040](ADR-0040-a-catalog-is-backed-up-as-one-streamed-zip.md). The Studio's own token only.

| Route | Answer |
|---|---|
| `GET /catalogs/{id}/backup` | `{"last", "running", "ended"}`. `last` is the newest download that reached its end, or null: `{"at", "lean", "bytes", "projects", "photographs", "missing", "damaged", "left_out", "named": [at most 200], "more"}`, kept in `backups.json` of the Studio's home. `running` is `{"sent", "total"}` or null, `total` an estimate. `ended` is `{"times", "whole"}` since the Studio started, or null |
| `GET /catalogs/{id}/backup/contents` | `{"projects", "photographs", "everything": {"bytes"}, "lean": {"bytes"}}`; `409` while the catalog moves or when the folder of its photographs or results is not there |
| `GET /catalogs/{id}/backup/file?what=everything or lean` | The zip, streamed, with no length; fetched with a [ticket](#downloads). `409` as above, and while another download of the catalog runs |
| `POST /catalogs/{id}/backup/import` | The body is the zip. `{"projects": [{"folder", "name", "state": "imported", "already_there" or "refused", "detail"}], "settings": n}`; `422` for what is not a whole backup, `507` without room for the file |

**The archive.** A folder a project, laid out as a project's export; `Studio settings/workflows/`
and `Studio settings/develop-presets/`; `READ ME.txt`, whose first line `Recce catalog backup`
is how the import knows a backup. Each project's database is a copy made through SQLite's backup,
with its share rows removed, a run's pairing and a phone's name cleared, unfinished jobs `failed`,
open runs ended and the reconstructions that are not in the archive `lost`. An import brings back
a workflow or preset whose id this Studio lacks, and imports each project by the project import.

**Who may call what.** There are three kinds of token: the Studio's own (the launch token), a
paired phone's and an [agent login](#agent-logins)'s. `ROUTES` in `src/recon/service/auth.py` is the single table of callers: `public`
(no token), `phone` (either token) or `owner` (the Studio's own only). A route that the table does
not list is the owner's, and a test walks the application's routes against it. `401` is a token
that is unknown or removed; `403` is a phone at an owner's route. Paths below leave out `/api/v1`
where they start with `/projects` or a name under it.

| Routes | Anyone | A paired phone too | The Studio's own token only |
|---|---|---|---|
| Health and pairing | `GET /health`, `POST /pair` (with sign-in links on, `POST /login`) | `POST /downloads` | `POST /pairing/start`, `GET /pairing/qr`, `GET /pairing/addresses`, `GET /pairings`, `DELETE /pairings/{id}` |
| The Studio's running work | | | `GET /activity` |
| Web UI, API description, node installer | `GET /{path}`, `/openapi.json`, `/docs`, `/docs/oauth2-redirect`, `/redoc`, `/install/agent.sh`, `/install/agent/{name}`, `/install/server.sh`, `/install/server/{name}` | | |
| Projects | | Read the list and one project; `POST /projects` | Rename, tag, archive, delete; set or remove the picture; export; import an archive |
| Library | | The photograph list, one photograph, thumbnails | Reject and restore; include a stray; delete rejected; delete a run; list, restore and purge the trash |
| Capture | | Start a run, send photographs, end it; the run's inventory | |
| Uploads and folder import | | Start an upload, send its files, finish it, cancel it | `POST /projects/{id}/import`, `GET /import/places`, `GET /import/browse`, `GET /import/thumbnail`, `GET` and `POST /import/permissions` |
| Setup after the first start | | | `GET /setup`, `POST /setup/{step}`, `POST /setup/reset`, `GET /setup/server-line` |
| Views of a project | | Preview, gaps, advice, datasheet, a full pass's cameras, a phone's results page and its light copies, the project's picture, the newest full pass's product files, model export, events; `GET /events` | |
| Jobs and shares | | Read jobs, one job, its inventory; read shares; with `phones_run_passes` on, [start a first look or a full pass, add a product, stop a pass](#what-a-phone-may-start) | Full pass, cancel, `verify`; publish and remove a share |
| Develop | | Read groups, presets and a photograph's information; white balance, neutral pick, preview | Change or reset a group; save, import, delete presets |
| Workflows | | Read, read one, export | Create, save, import, delete |
| Catalogs and storage | | `GET /catalogs`, `GET /storage` | Create, open, rename, remove, move a catalog; move or confirm a location; the delete preview; every `/moves` route; back up a catalog and import a backup; clear or finish staging |
| Server, nodes, notifications, markers | | `GET /server`, `/nodes`, `/notifications`, `/markers/sheet.pdf` | Every `/servers` route; link or forget the default server; node pair code, pause, resume, unpair; mark notifications read; `POST /this-computer/{retry,enable}` |
| About and licences | | | `GET /about`, `GET /licences` |
| Agents | | | `GET`, `POST /agent-logins`, `DELETE /agent-logins/{id}`; every `/agent-view` route (and an agent login, below) |

#### Agent logins

[RFC-0024](../rfc/RFC-0024-ai-pathways.md) section D. A person makes one for their own agent, with a name and the scope `read` or `act` (read and act),
through `POST /agent-logins` or `recon studio --agent-login NAME --scope read`; the token is shown
once. `AGENT_ROUTES` in `service/auth.py` is the single table of what such a token may call and
with which scope. A route that is not in it answers an agent `403`, whatever `ROUTES` says of it,
and a test walks the application's routes with an agent token. It lists the `/agent-view` reads
and no acting route. A handler admits an agent only when it is written to: the gate marks the
request, and `Auth.valid` never takes an agent's token. Paths on this machine are left out of what
an agent is answered, as for a phone. At most 32 logins; removing one ends it at the next request.

| Route | Body | Answer |
|---|---|---|
| `GET /agent-logins` | | `{"logins": [{"id", "name", "scope", "made_at", "last_used_at"}]}`; times are epoch seconds; `last_used_at` is written at most once a minute |
| `POST /agent-logins` | `{"name", "scope": "read" or "act"}` | `{"login", "token"}`; `422` for an empty or too long name (60), another scope, or a 33rd login |
| `DELETE /agent-logins/{id}` | | `{"removed": id}`; `404` for an unknown one |
| `GET /agent-view/projects?cursor=&limit=` | | `{"projects", "total", "cursor", "next_cursor"}`; pages of 50, at most 100 |
| `GET /agent-view/projects/{id}` | | `{"about", "project", "runs" (the last 20), "runs_total", "latest_full_pass", "latest_preview", "running_job", "jobs" (the last 10), "jobs_total"}`; not the log |
| `GET /agent-view/projects/{id}/quality` | | `{"about", "report", "scale_statement", "statements", "statements_total"}`: the datasheet without its provenance (server and nodes), inputs, per-photograph records, `frame.georeference` and every `gps` block (`scale.gps` and `sfm.gps` included) |
| `GET /agent-view/projects/{id}/gaps?kind=&cursor=&limit=` | | `{"about", "frame", "viewpoints_are", "gaps", "total", "cursor", "next_cursor"}`, the preview's list; pages of 20, at most 50; a gap's photographs are cut to 20 |
| `GET /agent-view/projects/{id}/advice` | | with a finished full pass, `{"about", "before_the_next_pass": {"state_of_analysis", "title", "change", "added", "headline", "note", "cannot_tell", "things": [{"number", "state", "do", "why", "where", "places", "photograph"}], "fixed"}}`, the block of `next-pass`; without one, `{"about", "advice"}`, the preview's |
| `GET /agent-view/projects/{id}/photos?status=&run=&cursor=&limit=` | | `{"about", "placement_known", "not_placed", "photographs", "total", "cursor", "next_cursor"}`; `status` is `unplaced`, `held` or `attention`; pages of 50, at most 100 |
| `GET /agent-view/projects/{id}/photos/{run_id}/{photo_id}` | | `{"about", "photograph"}`: the row, camera and exposure, the preview's state, what the inventory says of its files; no picture |
| `GET /agent-view/projects/{id}/jobs/{job_id}` | | `{"about", "job"}`: state, stages, why it waits, warnings, photographs left out (first 100), the error |
| `GET /agent-view/nodes` | | `{"servers": [{"label", "default", "reachable", "error", "offered_stages", "nodes", "queue"}]}`; no address |
| `GET /agent-view/projects/{id}/coach?reconstruction=` | | `{"about", "state_of_analysis", "plan", "findings", "not_assessed", "thresholds"}`: the coach's analysis of the latest full reconstruction or the named one; computed off the request, one at a time, in a child process of the Studio at low priority (nice 10, not on Windows) that may take 70% of the machine's memory and run 30 minutes, and written when done beside the reconstruction, cached by coach version, reconstruction, datasheet and the project's photographs (held back while a move of the catalog runs, dropped when one started since); an analysis that fails or is stopped is logged once (the findings routes answer 500, `next-pass` answers without it) and is not tried again for the same key while the Studio runs; while it runs the answer is `state_of_analysis: "computing"` with `retry_after_s` |

In every `/agent-view` answer a string that may hold words from a file, a person or another
machine is `{"untrusted_text": "..."}`, cut to 200 characters (500 for sentences, 255 for a
photograph's id) with `"truncated": true`, without control characters. `about` names the project
and the reconstruction and gives `scale`: `{"state", "metres_per_model_unit", "uncertainty_rel",
"uncertainty_rel_is", "lengths"}`; `uncertainty_rel` is one standard deviation, which
`uncertainty_rel_is` says in words, and a "±" the Studio shows is twice it. A project's log names a login that reads it, once a day per login and project (the
project list is not noted).

**The gate.** `src/recon/service/gate.py` stands in front of every route and acts before a body is
read: it finds the route that answers, checks the token against `ROUTES` and caps the body. An
address under `/api/` that no route answers needs a token too. A declared `Content-Length` over the
cap is refused at once, and a body that runs past the cap while it streams is refused there. A
refusal from the gate closes the connection.

| Status | When |
|---|---|
| `401` | No token, or an unknown one, at a route that is not public; answered before the body |
| `403` | A paired phone at an owner's route |
| `413` | The body is over the route's cap: a photograph, a staged file or a preset import, 200 MiB plus 16 MiB for the rest of the form; a staged video, 8 GiB plus 16 MiB, and no more than the free space less the reserve; a project archive, the free space less the reserve; the end of a run, 33 MB (its ledger); any other body, 8 MiB |
| `429` | Too many open uploads (`Retry-After: 60`); too many wrong pairing codes (no `Retry-After`) |
| `507` | The disk is full, or too full for a staged upload |

**Limits.** `src/recon/limits.py` declares them in one place (MiB and GiB are binary).

| Limit | Value |
|---|---|
| One photograph or RAW file | 200 MiB |
| A request body that is not a file | 8 MiB |
| Around a photograph in its form (depth, confidence, meta, envelope) | 16 MiB |
| Pixels in one image, read from its header before decoding | 250 megapixels |
| Pixels in one depth or confidence map | 16 megapixels, and no more than its photograph has (1,048,576 for a smaller one) |
| Photographs in one run or one upload | 50,000 |
| One video | 8 GiB, 2 hours, and the pixels of one image in a frame |
| Frames taken from one video | 5,000 at most; the workflow says how many (1,500) |
| Reading one video | 2 hours and 4 GB of memory, in a process of its own |
| Files in a project archive | 500,000 |
| A project archive's size unpacked, over packed | 200 to 1 (above 1 MiB unpacked) |
| A preset file, or the XMP packet inside a photograph | 2 MiB |
| Uploads in progress per token | 4; one untouched for an hour stops counting |
| Disk space that nothing arriving may take | 2 GiB |

**Names and paths.** `recon.safe.safe_name` is the way a name from a request, a manifest, an archive
or a peer becomes part of a path. A name holds letters, digits and combining marks of any script,
dot, dash, underscore, space and parentheses; it is at most 128 characters and 255 bytes, does not
start with a dot or a dash, and is not a name Windows reserves. Anything else is refused, not
rewritten. `recon.safe.resolve_within` opens a stored path only when it lies inside its root after
links are resolved. A stored record that points outside its project is a missing file: it is logged
and never opened. Client JSON is copied into a record by an allow-list of keys
(`service/client_json.py`), and non-finite or absurd numbers are refused.

**A project archive** is validated whole before it is installed (`project/archive.py`), and a
refused one leaves nothing. Its members have safe paths with no links or special files and make one
project folder; its size fits the free space less the reserve and the ratio above; its catalog holds
only the tables and indexes a Studio makes (no triggers, views or virtual tables); every id, folder
and file name in the catalog and the JSON files is checked.

#### Transfers and their answers

[RFC-0022](../rfc/RFC-0022-integrity-and-hostile-payloads.md) proposes the model; this is what the
code does.

- **A photograph.** `meta` may declare `sha256` and `bytes` for the image, and `depth_sha256`,
  `depth_bytes`, `confidence_sha256` and `confidence_bytes` for the maps. The answer's `files` is
  `[{"role": "image"|"depth"|"confidence", "bytes", "sha256", "status"}]`, with `status`
  `verified` (the hash matched a declaration), `unverified` (none declared) or `duplicate`. The
  top-level `status` of a photograph stored by this request is as weak as its weakest file:
  `verified` when every file is, else `unverified`; one already held is `duplicate`. A wrong hash or size stores nothing and answers `422` with
  `detail` `{"code": "hash_mismatch"|"size_mismatch", "role", "expected", "got", "message"}`; a
  declaration that is not a hash or a size is `422 invalid_declaration` with a `message`. A
  photograph already held with other maps, or none, is `409` `{"code": "map_conflict", "role",
  "message"}`. A refused photograph is recorded in the run's inventory. Bytes the person has
  deleted from the run are answered `duplicate`, with the deleted photograph's `photo_id`, and are
  not stored again, so that a sender's retry brings nothing back.
- **The end of a run.** `manifest.items` is the sender's ledger: `[{"id", "role", "sha256",
  "bytes"?, "status"?: "dropped"|"rejected", "reason"?}]`; only an item with a `status` may leave
  out `sha256`. While an item is missing or damaged, the run stays open and the answer is `409`
  `{"code": "incomplete", "message", "missing", "mismatch", "unexpected"}`, the lists holding
  `{"id", "role"}`. Otherwise the answer is `{"ok": true, "inventory": {"declared", "received",
  "verified", "items": [{"id", "role", "status", "reason"?}]}}`, where `received` and `verified`
  both count the items held. An ended run answers the same again. Without `items`, the manifest's
  `sha256` list is compared as before.
- **A staged upload.** A file whose `sha256` or declared size does not match has not arrived: it is
  discarded and sent again. The finish answers per item (`verified`, `unverified`, `duplicate`,
  `rejected`, `mismatch`, `missing`) and is kept on disk for 24 hours, so a lost answer is asked
  for again, after a restart of the Studio too.
- **A folder import** reads each copy back and compares it with the source's hash.

#### Where the Studio looks

A place is a root's id and a path under it (`service/browse.py`). The roots are the home folder,
each mounted card, disk and network share (the folders under `/Volumes`, `/media/<user>`,
`/run/media/<user>`, `/media`, `/mnt` and, on Linux, `/run/user/<uid>/gvfs`), `~/Recce/imports`, and
each folder of `--import-from` or `RECCE_IMPORT_FROM`. Nothing outside them is listed, counted, shown
or imported (the owner, 2026-12-25). Passed over inside them: links, mount points that are links,
hidden entries, system folders and photo libraries, `~/Library`, the Studio's home and the catalog
folders. A root that lies inside a catalog, as `~/Recce/imports` does, is browsed.

Mounts and named folders are looked at on their own threads, so one that does not answer delays no
other: it is listed as unreadable, and an import from it is refused (`422`).

#### The first workflow

A project made without a workflow has `"workflow": null` in `recce/project.json`. A record without
the key is a project from before workflows, and reads as `iphone`; an older Recce reads the null the
same way. `recon.workflows.choose_first` writes the choice, once, as the first photographs arrive:
at an import or an upload's finish before its runs are made, and at a run's first photograph once
it is stored: a photograph that is refused chooses nothing. A workflow the import names is written as it is. Without one, `recon.workflows.suggest`
decides: depth or a pose convention gives `iphone`, only videos `action`, only RAW files `dslr`, and
anything else `camera`. A project that holds photographs and still has the null got them from an
older Recce: it is written as `iphone` when it is opened.

#### Videos

A video given to an import, from a folder or the browser, becomes photographs
(`service/videos.py`, `recon/video.py`). The video is the original: it is copied into
`runs/<run>/video/` of the run that first reads it, read back, listed in the inventory with role
`video` and its sha256, checked by `verify`, and carried by exports and the trash with that run.

**The workflow's `frames` step** says how frames are chosen: `frames_per_second` (default 2, 0.2 to
10) and `max_frames` (default 1,500, 10 to 5,000). The `action` and `uw-action` workflows have the
`video` and `frames` steps on. A video given to a project whose workflow has `frames` off is taken
with the defaults, and the run says so.

**Which frames.** Time is cut into windows of `1 / frames_per_second` seconds, wider where the
video would otherwise give more than `max_frames`. About five frames of each window are measured
and the sharpest (the variance of the Laplacian) is kept, unless it differs from the last one kept
by less than 2 of 255 on a 64 by 36 grey thumbnail: the camera stood still. Each is stored as a
JPEG (quality 95) named `<video>_f<frame index>.jpg`, turned as the container says, with the
capture time (the video's creation time plus the frame's offset), the make and model where the
container gives them, and `LensModel` `video <first 8 of the sha256>`. That tag makes the frames of
one video one camera to `sfm/colmap`, which estimates its focal length; they have none of their
own, so the live preview holds them and a full pass places them. A GoPro's file is known by the
firmware and telemetry it writes and gets the fisheye model, as its photographs do. A frame's
inventory row carries the video's sha256 in `source_sha256` and the frame's index in
`source_frame`.

**Reading it** is the work of a short-lived process with the limits above (`stages/child.py`). The
file must start as its suffix says, and FFmpeg's `protocol_whitelist` there is `file`: a decoder
that guesses from the content follows a playlist to other files and addresses. A file that is no
video, or is over a limit, is `refused`; a sender's is kept in the run's `unreadable` folder. A
reading that fails for any other reason (a crash, time, memory, a full disk) is `failed`, and one a
person stops is `cancelled`: neither is remembered, a folder's video is read by the next import, and
a sender's stays staged for "Finish importing". A video that ends before the length its container
states is `done_short`, with the reason "the video ends early at mm:ss of mm:ss". Deleting the run
that keeps a video moves the video to another run whose frames came from it. The run's `import.video` in `GET /projects/{id}` says `{"name", "state": "waiting",
"copying", "reading", "storing", "done", "done_short", "cancelled", "refused" or "failed", "looked", "kept",
"of"?, "settings", "defaults", "reason"?}`.

**Again.** A video whose frames are all stored is not read again; one of whose frames a person
deleted, or whose run was deleted, is left out as deleted until `include_deleted`, which stores
only what is missing.

#### What an import remembers

A folder import records each file it reads by its name, size, modification time and edge hash: the
SHA-256 of its size, its first and last 64 KiB and 64 KiB at each quarter, read once per file
(320 KiB). The row says which edge hash made it (`edge_version` 2). A remembered file whose row an
earlier one made is read in full once; a deletion's earlier edge hash still tells another file apart
without reading it. A later import passes over a file without reading
it in full only when all four are those of a photograph the project still holds; two cameras' files
of one name, size and time differ in the edge hash and are both taken. A row without an edge hash
matches nothing until the file is read in full once. A file that may be a photograph held or
deleted, by its size and edge hash, is read in full before any run is made. A photograph a person
deletes is kept
by its hash, size and edge hash, and an import leaves it out until `include_deleted` asks for it; storing those bytes
again, by any route, forgets the deletion. A capture's photograph sent again to the run it was
deleted from is [not stored](#transfers-and-their-answers).

**Repair.** A file added again, from a folder or by upload, whose hash is that of an original or
video the inventory has as `missing` or `mismatch`, is written back in its place, read back, and
given back the standing it had (`verified`, or `unverified` when no sender vouched for it), with
`repaired from <name>`; it makes no new photograph.

#### An import that breaks off

An upload's import is on disk before its sender hears that the files are held:
`<project>/recce/imports/<upload id>.json` names each staged file with the sha256 and size received,
its sender's standing and the attempts to read it, the runs the files go into (their ids chosen
before they exist), the workflow, what stays out and the finish's answer (`service/pending.py`). The
answer's receipt is written from it, so a finish repeated after a stop gets the same answer.

**Where a file is** is read from the disk and the catalog, not from what the import said: `stored`,
set `aside`, `dropped` (deleted by a person), `staged`, `changed` (staged, not what was received) or
`missing`. The staging and the record go only when every file is stored, set aside or dropped. A
`changed` file is `mismatch` and a `missing` one is `missing` in the inventory and the run's counts,
and the record stays (`failed` or `incomplete`).

**A file that fails at two imports** of its record is set aside with its reason, and the import ends
without it. A full or read-only disk, a disk that is away and a database that is busy are not
counted.

**At start**, before the first request, when a catalog is opened, when a move of it ends and then
every 30 s while something waits, a record left `importing` is finished from its staged copies, one
after another for each project. A catalog a move is not over in is left alone. The name of the
staged file being read is noted; a file the Studio stopped on twice is set aside as "reading it
stopped the Studio twice", and a record taken up four times with nothing to show is left `failed`.
Any other open run of an import, a folder's among them, is ended: with `broken_off`, "the import
broke off: import it again from <folder>", unless its counts were already written.

**One Studio at a time** imports into a catalog: it holds a lock on `.uploads/studio.lock` there
for as long as it runs (`flock`, on Windows `msvcrt.locking`; the system releases it when the
process ends). Another Studio's imports, uploads and project deletion there answer `503`, and it
takes up nothing.

**Waiting imports** are listed in Settings, never offered for clearing, also those of a deleted
project. "Finish importing" takes one up; "Put aside" keeps every file not stored with those that
could not be read and ends it. A project with an import running or waiting is not deleted (`409`).

#### Files that could not be read

A staged file that is not taken is kept as received in `runs/<run>/unreadable/` (under the upload's
id when it made no run), an originals folder, and listed in the project's table `set_aside` with its
name, sha256, size, reason and sender. `POST .../verify` checks them and answers `set_aside`
(`[{"name", "state": "missing" or "mismatch"}]`) when one is gone or changed. They count against
their sender's room for uploads. The import page shows their number and size; "Try again" imports a
copy and removes the set-aside one when it is stored, "Delete" removes it.

#### Decoding

What the Studio reads of a file it has not stored (header, size, capture time, intrinsics, camera
name, a browsed folder's picture) and every RAW and HEIC decode, accepted or not (develop, renditions,
thumbnails, orientation), runs in a worker process (`recon/decode.py`): `stages/child.py`'s `run`,
with its watcher, kept alive between calls and spoken to over a loopback socket in JSON and raw
bytes. One call answers everything an import asks of a file. At most three workers, one of them kept
for imports, closed after a minute idle. A call has 60 s (a develop 300 s) and the worker 6 GB. A
worker that dies is replaced and the call made once more; a file that crashes two, or hangs one, is
unreadable with the reason. A worker that cannot start says nothing of the file: the import counts it
`failed` and keeps it, a finish answers `503`. JPEG and PNG full decodes (thumbnails, previews, the
measure of an imported group) run in the Studio, behind the pixel limit. A PNG with no `eXIf` chunk
is not asked for EXIF, which would decode it whole.

A worker's folder, and the file that HEIC bytes held in memory are written to for it, lie in the
scratch folder the process names: the Studio's `decode/` in its home, the server's own root. With
none named, or one that cannot be made, they lie in `$RECCE_DATA_DIR/decode`.

**Durability.** An original, its depth and confidence maps, their folders and the catalog row that
names them are flushed to disk before the answer.

#### The inventory

Each project's catalog holds the table `inventory(scope, scope_id, item_id, role, bytes, sha256,
source_sha256, source_frame, status, reason, at)` (`project/inventory.py`). The scope is `run`, `import`, `job` or
`cull` (the files of photographs the person deleted, `dropped` with `deleted by the person`);
`source_sha256` links a working or look copy to its original, and a video's frame to its video. Captures, run ends, uploads, imports,
full passes and deletes write it.

| Status | Means |
|---|---|
| `verified` | Held, and its bytes hash to what was declared |
| `duplicate` | The receiver already holds these bytes |
| `unverified` | Held, or sent, with nothing that confirms its hash |
| `missing` | Declared and not there |
| `mismatch` | The bytes do not hash to the declaration or to the catalog's record |
| `rejected` | Received and refused, with a `reason` |
| `dropped` | The sender chose not to send it, with a `reason` |
| `omitted` | Held, and left out of a job, with a `reason` |

The inventory routes answer `{"scope", "scope_id", "declared", "received", "verified", "rejected",
"omitted", "missing", "mismatch", "dropped", "unverified", "items": [{"id", "role", "bytes",
"sha256", "status", "at", "source_sha256"?, "reason"?}]}`; `items=false` leaves out the list, and
`verified` counts duplicates too. A job's items are keyed `<role>/<run>/<photo>` (`image`, `depth`,
`confidence`, `look`), an omitted photograph `<run>/<photo>` and a product by its output's name.

**Verify.** `POST /projects/{id}/verify` hashes every stored original, depth map and confidence map
and answers `{"checked", "ok", "mismatch": [{"run", "id", "role", "expected", "got"}], "missing":
[{"run", "id", "role"}], "unhashed"}`; `unhashed` counts maps stored before maps were hashed. It
records the verdict in each run's inventory and publishes `verify_progress {checked, total}` on the
project's event stream. The answer streams: blank space, which JSON allows, is sent while the files
are read, and a check that fails still answers `200` with `{"detail"}`. `recon verify <project's
folder or id> [--catalog DIR]` does the same from a shell and prints the result; it exits `0` when
all is well, `1` when a file is wrong or gone and `2` when there is no such project.

A staged file that the upload answers `verified` arrived intact and is flushed in the staging
folder; it is not yet imported into the project.

#### Protected projects

A project's protection switch keeps one action from losing its data. It is off at first,
`PATCH /projects/{id}` sets it with the Studio's own token, and it is kept in the project's
`recce/project.json`, so that an export and its import carry it. While it is on, these answer `409`
`Protected: switch protection off first`:

- deleting the project;
- deleting a run that holds anything (an empty run is still removed);
- deleting rejected photographs;
- emptying a trash batch for good;
- deleting a set-aside file for good.

Deleting a catalog with its files is refused too (`409`): the answer names the protected projects,
and `delete-preview` lists them in `protected`. A project folder there with a catalog database and
no readable record refuses it as well, and the answer names the folder. Taking the catalog off the list, files kept, is not refused.

#### Who can open a share link

Both share routes answer `reach` (`computer`, `network` or `public`) and `reach_words`. Publishing
takes the server's `reach` and, without one, judges the link's address; the list judges the address.
For `network` the Studio's words are "Opens only on your network or Tailscale".

#### The Library

`project/library.py` and `service/library_api.py`: every photograph of a project, the person's flag
on it, and the project's trash.

**The list.** `run`, `flag` (`rejected` or `none`), `status` (an inventory status of the
photograph's image, `held`, `attention`, or `unplaced`) and `q` (part of the name, case-folded)
filter it.
`sort` is `taken` (the default; undated ones last), `name`, `run` or `why` (those not placed by their
[cause](#why-a-photograph-is-not-placed), the fewest matches first, the rest after them); `limit` is 1 to 1,000 (200 by
default). `total` counts what the filters match. `counts` is `{"all", "rejected", "held",
"damaged"}` over the whole project; `filtered` is `{"all", "rejected", "picks", "attention"}` for
the chosen `run` and `q`, the numbers beside the filters. `unplaced` is how many of the chosen `run`
and `q` the latest finished full pass did not place, or null when nothing says. `runs` is `[{"run_id", "label", "photos",
"rejected", "started_at"}]`. A row of `photos` is:

| Field | Is |
| --- | --- |
| `run_id`, `photo_id`, `name` | Which photograph, and the sender's name for it |
| `taken`, `width`, `height`, `raw`, `bytes`, `has_depth` | Facts of the file; `taken` is null where unknown |
| `flag` | `rejected` or null |
| `placed` | Whether the latest finished full pass placed it; null for one it was not given |
| `held` | Why the preview holds it, or null |
| `left_out` | `no_camera_data`, there only while the stray mark keeps it out of full passes |
| `status` | The image's inventory status, or null |
| `attention` | Why a person looks at it: a damaged, missing or refused file, then `left out: no camera data and not the size of the others`, then a held photograph; or null |
| `thumb`, `thumb_large` | The addresses of the two thumbnails |
| `turn` | Clockwise degrees the thumbnail is turned to stand up: a phone capture's, from its pose; else 0 |

The capture time and size of a photograph stored before the catalog held them are read from its file
on a thread of their own, started by the first list.

**Stray pictures** (`service/stray.py`): a map or an overview lying among the photographs would be
placed as one more camera. A photograph is a stray when it is no video frame, its file states no
focal length, make or model, its pixel size differs, in either orientation, from every photograph
that does, and such pictures number at most one for every ten with camera data (a first guess,
`ONE_FOR_EVERY`). An import, and a move's take-in, mark those among the photographs they bring,
judged against all the project's: the record's `left_out` is `no_camera_data`. A full pass leaves a
marked photograph out, recorded as a rejected one is, with the reason `no camera data and not the
size of the others`, and the datasheet's `limits` say how many. "Include" sets `left_out` to
`included`. A photograph the project held before is never marked: `strays.suggested` names it. The
catalog's schema does not change; a Studio older than this takes a marked photograph into its
passes.

**Rejecting** marks a photograph and moves nothing. A full pass leaves a rejected photograph out:
it is recorded in the job's inventory and `inputs.omitted` as `omitted` with the reason `rejected by
the person`, counts in the job's `result.omitted`, and does not count towards
[`OMITTED_SHARE`](#the-full-pass). A pass over a project with every photograph rejected fails. A
preview session built after the flag leaves it out too. A session already built does not change:
`GET /projects/{id}` answers `preview_stale: true` when it holds a rejected or deleted photograph, or
was built without one that is restored since.

**The trash.** A delete moves files into one batch, `<project>/.trash/photos/<id>/`: `batch.json`
(the state, what was moved, and every catalog row taken) and the files under `<run>/`, their
thumbnails and renditions included. `batch.json` is written before the first file moves and says
what is under way (`deleting`, `restoring`, `done`); a move that was cut off is finished when the
project is next opened. A restored photograph comes back still rejected. One whose bytes the project
holds again stays in the trash and counts as `skipped`; one whose number another photograph holds
returns under a new number. A run's end reconciliation answers `dropped` for a deleted file, so a
sender is not asked for it again.

**The catalog's schema** is 5, recorded as `project` in `recce/project.json`; an older catalog gains
what it lacks when it is opened. 2 adds the inventory, 3 `flag`, `name`, `taken` and `bytes` to the
table `photos`, 4 the measurements and scale, and 5 the tables `imported_files(name, size, mtime_ns,
sha256, edge_sha256)` and `deleted_photos(sha256, name, bytes, edge_sha256, deleted_at)`.

#### The full pass

A phone's photograph (it has a pose, a tracking state or a depth map) stays in the sensor's pixels,
which its intrinsics and depth are in. Any other stands upright, turned as its EXIF orientation says,
in its thumbnail (the mirrored orientations included) and in its working copy, which also carries
what the file says of the camera. A phone's thumbnail is its stored pixels: a Library row's `turn`
(0, 90, 180, 270, clockwise) is computed from its pose by the rule the Studio applies to live
cameras (`service/turn.py`; `tests/fixtures/upright_turn.json` holds both to one answer). The
preview says of such a camera `upright`, and `turn` when its pixels are the stored, unturned ones.
The Studio UI turns only a phone capture's pixels.

`service/fullpass.py`, before and after the job:

The photographs are checked, prepared and uploaded several at a time (`recon.side_by_side`): half
the cores, one for each 8 GB of memory, four at most. What the job declares is in the order of the
photographs, whichever is ready first. The first error in that order ends the pass, and nothing
more starts. At most two photographs are developed at once, as import work of the decode pool, so
that one of its three workers is never held by a pass's developing. An import stays one file after
another: its duplicate check and its record for a restart follow that order.

1. Every stored file is checked against its hash before anything is sent. A changed one stops the
   pass, naming the files, and the job's inventory lists them.
2. A photograph whose working copy cannot be made, or whose original is gone, is **omitted**: it is
   recorded with its reason, said in the project's history and a notification before the job is
   posted, and counted in the job's `result.omitted`. More than one omitted **and** more than 2 %
   (`OMITTED_SHARE`) of the photographs stops the pass. A missing depth or confidence map is
   recorded as `missing` in the job's inventory; the photograph still goes.
3. The job declares `inputs.items` (`{"key", "role", "bytes", "sha256", "source_sha256"?}`) and
   `inputs.omitted` (`{"id", "reason"}`). A blob that the server holds at another size is sent
   again. At the end, the server's own list of the job's inputs confirms each item.
4. Every product is downloaded and, where the datasheet lists a hash for its kind, checked against
   it before a reconstruction is made.

The datasheet's `inputs` block names what the model is made from: `photos` (`run_id`, `photo_id`,
`sha256`, `working_sha256`, `recipe`, and `look_sha256` where there is a look) and `omitted`
(`stages/datasheet.py`). It is absent when the Studio sends no list.

**Following a job.** The Studio follows a job while the server says it is queued or running; no
elapsed time ends it, as the server holds each stage to a time limit of its own. A server that gives
no answer (no connection, or `5xx`) is asked again; after 10 minutes of silence (`SILENT_S`) the
job's `error` reads "not followed: the server does not answer", its state stays `running`, and it is
asked every 30 s until it answers, when the note goes. A restarted Studio follows the job the same
way. When the Studio gives a job up for another reason (a refusal from the server, a server no
longer linked, a product it cannot store) it cancels the job on the server.

**One frame for a capture with depth.** The fused mesh is in the phone's frame, so `sfm/colmap`
solves in it too, however few of the photographs carry a pose: the posed ones are placed at their
poses, and the others are registered into that model with the posed cameras held fixed (their
intrinsics and poses are COLMAP's to find). `sfm_stats` gives `without_poses`, how many came without
one, and `without_poses_placed`, how many of those are in the model; the datasheet's `limits` say
both. With depth and fewer than 3 posed photographs the stage fails and says so: no second frame is
made. Without depth the dense mesh is the mesh, and the photographs are solved at the poses when at
least half carry one, else on their own, with a scale of their own unless printed markers or the GPS in
their files give one.

**GPS in the photographs' files** ([ADR-0013](ADR-0013-gps-in-photographs-gives-size-up-and-place.md)).
The Studio reads a position at intake into the photograph's record (`gps`: `latitude`,
`longitude`, `source` `device`, and `altitude_m`, `dop`, `h_error_m` where the file has them). A
phone's upload does not; a full pass reads the stored file of a photograph whose record has none.
Where no photograph the person kept has depth or a pose, a full pass sends the `positions`
document, `{"photos": [{"run_id", "photo_id", "east", "north", "up", "h_error_m"?, "dop"?,
"std_m"?}]}`:
metres from the mean of the positions that have an altitude. The origin stays in the Studio's job
record. `sfm/colmap` fits the camera centres onto the metres and applies the similarity to the
model (`recon.gps`). Where that fails and the capture times show several flights, each flight gets a
height of its own ([ADR-0055](ADR-0055-one-gps-height-per-flight.md)); the node reads the times and
the camera from its working copies, not from the document. To a server without the `positions` feature nothing is sent, and the Studio
adds that to the datasheet's `limits`.

**Precise positions** ([ADR-0061](ADR-0061-precise-gps-enters-the-camera-solve.md)). The record's
`gps` keeps `accuracy` (`rtk_flag`, `std_m` east, north, up, DJI's `position`), null where the file
says nothing; a record from before has its file read when a pass asks. Where it says precise, the
document's entry has `std_m`, and `sfm/colmap` adjusts the cameras to it, kept only where cameras
held back come nearer their positions. To a server without the `precise_positions` feature the
Studio says in `limits` that the solve could not use them.

**What the datasheet states.** Every product entry carries `scale`, `unit` (`m` or `model units`)
and `frame` (`the device's` or `the model's own`), from the frame that product was built in: the
fused mesh and its texture from the phone's, the dense mesh and the splat from `sfm/colmap`'s. The
top-level `scale` and `mesh` describe the mesh the statistics are of. `registration.registered` is
the pass's own count: the camera model's where the pass solved one, else the photographs the Studio
sent with a pose (`inputs.posed` in the snapshot), never only the preview's.

**The cameras a pass brings home.** `sfm/colmap` emits `sfm_cameras`: the model's cameras and at
most 20,000 of its points as `[x, y, z, r, g, b]`, all in the frame the dense products are made in.
Each camera has `position` (its centre) and `rotation`, the 3x3 camera-to-world matrix with OpenCV
camera axes (x right, y down, z forward), the convention of the preview's cameras
(`sfm.model_cameras`). The Studio checks the file, keeps it as the reconstruction's `cameras.json`
and serves it at `GET /projects/{id}/full-pass/cameras`. Through the emitted cameras the sparse
points reproject at a median of 0.082 px on a synthetic set and 0.261 px on ETH3D `pipes` (98.9%
under 2 px; commit fd42eb4).

`own_frame` is true when the pass solved its own cameras from photographs alone. `from_preview` then
is the similarity fitted on the camera centres both hold (least median of squares, refit on the
inliers), or null when fewer than three span a plane or the fit's RMS exceeds 20% of the cameras'
spread. A pass at the phone's poses is in the preview's frame, and `from_preview` is the identity. On
the 14 `pipes` RAW files the fit has scale 2.288 from 10 shared cameras and an RMS of 4.6% of the
cameras' spread.

**The rough surface** ([ADR-0037](ADR-0037-a-pass-brings-a-rough-surface-with-its-evidence.md)).
Where a solve has at least 500 points seen by two cameras and three cameras, `sfm/colmap` also emits
`rough_ply`, made by `recon.rough` in a process of its own: points with a reprojection error up to 2
px, outliers and the farthest 2% removed, normals towards the cameras that see each, Poisson at
depth 7 to 9, cut back where the fourth nearest point is farther than 12 times the points' spacing
(1.2% to 3% of their size), at most 120,000 triangles. A binary PLY: per vertex `x y z`, `red green
blue`, `views` (cameras that see the eight points around it, at most 255), `angle` (the widest angle
between their rays, degrees) and `photo` (one of them, an index into `cameras.json`). The datasheet
names it in `rough` (`file`, `sha256`, `vertices`, `triangles`); the Studio keeps it as
`products/rough.ply`, which is no product. A failure to make it leaves the pass without it.

Measured on 2026-12-30 on a 32-thread x86 machine under a load of 20 to 40, reading the model
included: 3 to 6 s, at most 0.44 GB and 1.6 to 2.6 MB for 38 to 143 photographs (35,000 to 58,000
points); 37 s, 1.0 GB and 2.7 MB for 1,294 photographs (707,000 points). The places take under 0.4
s, and `next-pass` answers in under 0.5 s before the coach, which took 30 to 80 s on the same sets.

The places of a surface (`recon.rough.places`, computed by the Studio on request and kept, for the 16 surfaces asked about last, by the file and its time, the cameras and the limits) are balls, at most
0.6 of the usual camera distance in radius, of the subject (within 3 usual distances of a camera)
where at most 4 photographs see a part or their rays are within 10 degrees, weak over at least half
of the ball; a part of few photographs is at least 1.5% of the subject's area, one seen from one
direction at least 3%; at most 5, the most need first. The angle is held against the distance: what
is twice the usual distance away is weak under 5 degrees.

**What a pass left out.** The photographs a pass was given are the datasheet's `inputs.photos`; the
ones it placed are those in its `cameras.json` (`project/placement.py`). A pass without cameras
says nothing, and `placed` is null. `GET /projects` gives each project `placed_share`, the latest
pass's `registration.share`, or null.

##### Why a photograph is not placed

`sfm/colmap` measures every photograph it is given, placed or not, on a grey copy 640 px long, and
puts `measures` into `sfm_stats`, by `<run>/<id>`: `keypoints` (from the COLMAP database; absent
for a photograph that was not extracted), `sharpness` (`recon.video.sharpness`), `textured_share`
(the share of pixels that step by more than 3 grey levels from one pixel to the next),
`clipped_dark` (at or under 16) and `clipped_bright` (at or over 250). The datasheet's `sfm` block
carries them with `unplaced`.

`recon.photo_reason.reason`, a pure function, makes one sentence of them for a photograph that is
not placed. The first of these that holds wins:

| Cause | Holds when | Sentence |
|---|---|---|
| `dark`, `bright` | over half the pixels are clipped | "Too dark", "Blown out" |
| `plain` | `textured_share` under 0.6 of the set's median and under 0.2, or under 0.02 | "Looks plain: little texture to match on" |
| `blurred` | `sharpness` under 0.35 of the set's median | "Looks blurred" |
| `few_matches` | the stage's `why` is `too few matches` | "Too few matches with the others (best: N)" |
| `separate` | the stage's `why` is `separate piece` | "Belongs to a separate piece that did not join" |
| `other` | any other `why` | the `why`: "No features", "Not positioned", "Not positioned reliably" |

The Studio answers `said`, `why` and `best_inliers` on the unplaced rows of the photograph list, of
one photograph and of `full-pass/cameras`. A datasheet without `measures` gives the sentence of its
`why`; one without `unplaced` gives none.

**The guard.** A photograph placed by the images alone, in either registration round, holds up on
its own in the final model: at least 15 triangulated points that it observes, and a mean
reprojection error of its own at most 1.0 px over the model's mean. One that does not is taken out
(`deregister_frame`), with `why` `not positioned reliably`, its `points` and its `own_error_px`; the
rule is applied again until every photograph that stays holds, since one that goes takes points
with it. No bundle adjustment follows: what goes rests on too little to have shaped the rest. A
photograph with a phone pose is placed by the device and confirmed by triangulation
([ADR-0002](ADR-0002-confirm-per-photograph-by-triangulation.md)), so the guard never takes it out.
`sfm_stats.guarded` and the datasheet's `registration.guarded` count what was left out, and a
sentence in `limits` says so.

The two limits come from measurements (2026-12-25). On ETH3D kicker a photograph placed 3.4 and
22.7 degrees wrong rests on 13 and 2 points. On kicker, courtyard, pipes and 149 kitchen
photographs, three mappings each with the standard and the thorough search, no photograph placed by
the two rounds has under 16 points or an error more than 0.72 px over its model's mean, so the
guard takes none of them out. The kitchen set has no true poses.

**The feature search.** The camera step of a workflow has `sift`: `standard` (the default in every
system workflow) or `thorough`, which describes each feature over several sizes (COLMAP's
domain-size pooling). COLMAP's GPU SIFT does not do that, so `thorough` extracts on the processor
on every node; on a node with a graphics card `sfm_stats` says `sift_on_cpu` and the datasheet says
it in `limits`. The job carries `sift` only when it is not `standard`. `sfm_stats.sift` and the
datasheet's `registration.sift` record it.

**The working size.** The camera step of a workflow has `working_size`: nothing (the default in
every system workflow: 3200 px from photographs alone, 1600 px with depth), `1600`, `3200`, `4800`,
`6400` or `full`. `full` becomes a number when a pass starts: the largest long side of the
photographs that go in, held to 640 to 8192 px, and 8192 where none is recorded. The setting is the
Studio's own: it reduces the copies to it and puts it in `working.long_side` of the snapshot and of
the solve's document, so the job takes no parameter and no stage or protocol changes. The estimate
of whether a node holds the pass uses it, `made_with.json` records the number, and the datasheet has
it in `provenance.working`. Feature extraction stays at most 3200 px (`SIFT_MAX_SIDE`): a larger
size reaches undistortion, the dense mesh and the texture, not the features of the camera solve.

**Relaxed placements.** The second registration round keeps a model whose mean reprojection error is
at most 0.15 px over the first's. Each photograph that joins in it also holds up on its own: at
least 15 triangulated points (the inliers the round asks of a pose), and a mean error of its own at
most 1.0 px over the first model's mean. One that does not is taken out, with `why`
`not positioned reliably`; then the guard applies as to every other. `sfm_stats.relaxed` and the datasheet's `registration.relaxed` list
those that stay (`<run>/<id>`), a sentence in `limits` counts them, the photograph rows carry
`relaxed: true`, and `full-pass/cameras` lists them in `photographs.relaxed`.

**Weak placements**
([ADR-0016](ADR-0016-a-photograph-that-joins-on-few-points-is-placed-again.md), amended by
[ADR-0024](ADR-0024-a-weak-photograph-is-judged-in-every-round.md) and
[ADR-0030](ADR-0030-few-points-is-also-few-beside-the-other-photographs.md)). Points triangulated
with a photograph agree with its pose by construction, so a photograph in the model on under 100
triangulated points, or under a tenth of the median of the model's photographs, is checked against the points that stand without it: those its verified matches
reach that two other photographs see, in the model it joined or in the one that holds it, whichever
has more (a first-round photograph has only the second). At least half of them, or 15, lie within
12 px of where its pose sees them. It is also placed 20 times, each from three quarters of those
points with a seed of its own. A placement agrees when it turns at most 5 degrees from the model's
pose and its centre is at most 5% of the cameras' extent away. Too few points fitting, under half
agreeing, or under five points to place from, the photograph is taken out with `why`
`not positioned reliably`. The second round's photographs are judged as they join; the others after
the rerun of the agreement check, unless more than half of the model's photographs are weak.
`sfm_stats.weak` says what happened: `under_points` (the limit in the finished model),
`photographs` (the weak ones in the model), `first_round` and `second_round` (`judged` with the
round's `under_points`, or `why` not), `refused` (`photo`, `points`, and
`fitting` of `seen` standing points) and, where the first round was not judged, `not_confirmed`,
which the datasheet counts in `limits`. The
registration of photographs without phone poses does not run this test.

When a job ends, the Studio keeps its `warnings` on the job's record and in the project's history,
and adds a `job_warning` notification for a finished one. They come from another machine: only
text, printable, at most 20 of at most 500 characters.

#### The point cloud and the extras

A pass is for the mesh, and the point cloud comes with it. A splat, and a dense mesh beside the
phone's fused one, are extras (`service/products.py`).

**The dense point cloud.** `mesh/openmvs` returns the cloud OpenMVS builds the mesh from as
`points_ply`: binary little endian, positions, normals and colours where OpenMVS has them
(`recon/pointcloud.py`), z up and in the model's units, as `splat.ply`; `mesh_dense.glb` is the same
frame turned y up. `mesh/tsdf` returns none: the server forwards only its mesh. The Studio keeps the
cloud as `products/points.ply` and adds to the datasheet it stores a product of kind `points` and a
block `points` (`count`, `bytes`, `colours`, `normals`, `unit` and `frame` as the dense mesh's, and
`view_count` when thinned); `datasheet/full` is given no cloud. Above 3,000,000 points it also makes
`products/points_view.ply`, every n-th point without normals, which the browser draws (the
product's `view_file`, served as `view_path`). The `points` format of the model export writes the
full file y up, like the other PLY, in the [archive's one unit](#print-export).

**The dense mesh's viewing copy.** A dense mesh above 40 MB or 1,500,000 triangles gets
`products/mesh_dense_view.glb`, which the browser draws (the product's `view_file`, served as
`view_path`, with `bytes`, the full file's size). It is at most about 40 MB and 1,500,000 triangles:
clustered on a grid as a [phone's light copy](#a-phones-results-page) is, positions quantised,
textures JPEG of at most 4096 px, colour per vertex kept where the mesh has no texture. Holes can
close and thin walls go; a mesh of many small texture charts ends well under the triangle limit,
and a point picked on the copy is on its simplified surface. The Studio makes it as it stores the
pass, after what the last pass had is carried over, in a limited child (6 GB, 600 s); the pass waits
for it, and a failure leaves the pass without a copy. The `mesh` product that is the same file says
the same `view_file`. A pass stored without a copy gets one when the Studio itself (not a phone or an agent login) reads
its datasheet: it is made in the background, one at a time in the Studio, outside the catalog, and
put in by a later read. None runs while any project's pass is being stored: one under way is stopped
and made again at a later read. A copy the disk did not take is put in once it does. Until then the
served product says `view_making`; after that `view_file` and `view_path`. The stored datasheet is
not rewritten, so shares, exports, the phone's results page and carry-over read what they did. A
copy that cannot be made is not tried again while the Studio runs, and the view loads the full
file. No export, share or measurement of the files reads the copy.

**The splat's viewing copy.** A splat whose file is above 84 MB (1,500,000 splats of 14 numbers)
gets `products/splat_view.ply`: at most 1,500,000 splats, those with the largest opacity times mean
size, each with position, base colour, opacity, scales and rotation. The higher colour terms are left
out; the Studio's viewer draws none of them. It is made as the missing copy of a dense mesh is: when
the Studio itself reads the datasheet, one copy at a time, outside the catalog, stopped while a pass
is stored, and named in the served datasheet alone (`view_making`, then `view_file` and
`view_path`, with `bytes`). The pass does not wait for it and `splat.ply` is not changed; the stored
datasheet, the phone's light copy and the full file a phone is offered read the splat itself. Of a
splat of 4,600,000 splats and 1,093 MB the copy takes 2 s to make on a laptop, and the view draws it
2.6 s after its bytes arrive (generated data).

**Extras are not waited for.** As it posts the job, the Studio reads `GET /nodes`. A splat, or a
dense mesh where a fused mesh remains, is left out of the job, with its settings and targets, when
no live node (of the named ones, where the workflow names them) offers its stage at the server's
version, or none that does holds what the stage needs for this set (`Stage.memory_gb` of the
photograph count, working long side, the largest photograph's pixels and the job's settings); and
when only extras need `sfm/colmap` and no node holds it. The job's `warnings` and the datasheet's
`limits` say so, for example "No splat: no render node here has the 16.5 GB it needs". Without
depth the dense mesh is the mesh and is waited for. A server that does not answer `GET /nodes` gets
the job as asked, as does a body that names `products`.

**A pass nothing can hold is not started.** Before a job is made, a stage the pass cannot do
without that no linked node with that stage holds, live or not, is refused with `409`: "The mesh
needs about 44 GB for 500 photographs; the largest node here has 24 GB". Where the refused stage is a
product of photographs without depth and a node holds the camera solve, a second sentence says to run
the cameras alone with the workflow Cameras only. This covers the camera
solve ("The camera solve needs about ...") at what one extraction thread takes; a node that holds it
only on few threads is not warned about.

**A job that waits for no one.** A stage the server marks `blocked` is said on the Jobs page and the
Live page's pass panel as "Waiting: ..." with what it needs and what the nodes allow. A limit the
server answers with (`409`, `429`, `507`) reaches the job's `error` in the server's own words.

**A product that fails.** [Which stage's failure fails a job](#extras) is the server's rule. For a
server that lists `extras` in `GET /health`, the Studio still names the splat beside a mesh, and the
dense mesh beside a fused one, so that they are not waited for and an older server survives their
failure. A job that ends `done` with a failed stage is stored with what there is, and with its
cameras and datasheet alone where no product was made. The datasheet the Studio keeps gains
`failed` (`step` of `fused`, `textured`, `dense` or `splat`, and `error`, the stage's own words,
which name the step and the memory where the stage gives them; they are not separate fields),
the job's `warnings` and the `limits` say what failed, and the Live page offers to make it again
through `add`.

**What became of each product.** For a job that names its stages the datasheet also gains
`product_states`: one entry for each of `fused`, `textured`, `dense` and `splat` with `step` and
`state`: `made`, `failed`, `carried` (linked from the pass added to; with `error` where this job
failed to make it), `skipped` (the Studio left it out before asking) or `not asked`. An entry whose
product the pass shown before had and this one lacks has `previous`, that pass's reconstruction id,
and the `limits` say so; the Studio opens that pass ([which pass a route reads](#which-pass-a-route-reads)). The
[outcome](#the-outcome-of-a-pass) is of the cameras alone and does not change with the products.

#### Which pass a route reads

A project shows its newest finished full pass; earlier ones stay on disk and can be read. `GET
/projects/{id}/datasheet`, `/full-pass/cameras` and `/findings` take `?reconstruction=<id>`, and
`/scale` takes it too. One function of the Studio's service
(`recon.service.passes.folder_of`) resolves it for all four: without a name the newest, with
one that pass, and `404` "no such full pass of this project" for anything that is not a finished
full pass in the project's own catalog with its folder there. The name only selects a catalog row;
no path is made from it. A named pass is never answered with the preview's datasheet. A paired phone
is answered `403` when it names a pass on the datasheet, the cameras or the scale: what the phone, a share, an
export and the project's card follow is the newest, and their routes take no name (the card's
[picture](#which-pass-a-route-reads) is the exception). In
`full-pass/cameras` of a named pass `photographs` holds the project's photographs as they are now
against that pass.

**A pass's picture** is the Studio UI's capture of its model, kept as `picture.jpg` in the pass's
folder, beside `datasheet.json`. It is not a product: the datasheet, shares, model exports, the
phone's copies and `GET /projects/{id}/files/` read `products/` or names listed there, so none of
them carries it. It counts in the pass's `bytes`, and a project's backup archive holds it with the
rest of the folder.

**The card's picture** (`GET /projects/{id}/thumbnail`, and `thumbnail` in the project's row) is the
project's `thumbnail.jpg`. When the newest finished full pass holds no product and an earlier one
with a product has a picture, it is that pass's picture instead, unless a person pinned one; nothing
is written.

**Adding to a pass.** `add` runs the project's workflow for one job with its product steps
switched off (the fused mesh and its texture stay as the workflow has them when the photographs have
depth), then with the named steps and those the last pass holds switched on: the workflow's other
products are not made.
Where the last pass's photographs, settings and stage versions still hold, the job says
`keep_cameras` and stands on that pass's camera solve. A pass of
[cameras only](ADR-0033-a-pass-may-make-only-cameras.md) is added to in the same way.
What the last pass holds is asked for again where a listed node can make it. Where the server's
nodes are listed and none can, or the server lists no nodes (then there may be none, and the person
asked for one product), it is linked over from the last pass, when both solved the same cameras; when
they differ, the datasheet says the old products are not kept, and the earlier pass still holds them.
A pass that is made again has nothing to link over: there a server that lists no nodes is asked for
all the last pass holds. **An added product that is not made** (it failed, or was left out) leaves the
pass as it was: nothing is stored and the Studio's job fails with "The splat was not made: ... The
pass is as it was." A pass that is not an addition carries nothing over. The job is sent the last pass's snapshot (`snapshot.json` beside its
datasheet), so that stages already done are cache hits: adding a splat to a pass with a dense mesh
runs `splat/brush` and `datasheet/full` alone. A pass is made again, and the answer says
`"redo": true`, when photographs were added, deleted or rejected since it, or what feeds its cache
keys changed (`made_with.json` beside its datasheet: each run's develop recipes, the fusion
confidence, working size and camera model, and the versions of `mesh/tsdf` and `sfm/colmap`). An
extra of the old pass that the new one cannot make is named in the job's `warnings` with the reason.
What a job was started with is kept in `recce/jobs/<job>.json`, so that a restarted Studio stores it
the same way. `made_with.json` also has `job` (`studio_job`, `server_job`, `server` with the link's
`id`; not its label, which for an unnamed link is an address), by which a stored pass is matched to the server's usage rows; `recon ruler`
reads `server_job` when no job is named. A pass stored before it was kept has none.

#### Measurements and scale

`project/measure.py`, `project/scale.py` and `service/measure_api.py`. Points are in the frame of
the reconstruction they were picked on, so each row names it; a preview at the phone's poses is
named `preview`. A measurement is `{"id", "reconstruction", "frame", "a", "b", "name", "visible",
"created_at", "pixel", "detail", "current", "length_units", "length_m", "uncertainty_m"}`, the last
two null while the size is unknown. `uncertainty_m` is one standard deviation, from the two picks and
the size in force; the model's own shape is not in it. It is null where the size's error is not known:
the phone's tracking, and GPS, whose figure is how far positions and model disagree. What a person
reads after "±" is two of them (`scale.SHOWN_SIGMAS`, `measure.ts`). The same holds for what a
person types after "±": the page halves it, and the API's `sigma` and the stored `sigma_m` are one
standard deviation.

The **scale in force** of a reconstruction is `{"reconstruction", "state", "factor" (metres per
model unit, or null), "uncertainty" (a fraction), "references", "bars", "agreement", "disagreement",
"trust", "model_state", "gps", "checked", "statement", "current", "earlier"}`. A model already in metres
keeps its own scale and the distances check it, unless the person trusts them; a model without a
size takes theirs, with the state `from-reference`. A model sized by the files' GPS is one already
in metres: `factor` 1, state `metric-from-priors`, `gps` true, and `uncertainty` the datasheet's
`scale.gps.uncertainty_rel`.

**Scale bars** ([ADR-0051](ADR-0051-scale-bars-are-given-by-their-two-marked-ends.md)) stand with the typed distances, one estimate a bar, and the
state is `from-bars` wherever a bar is part of the size in force. `bars` is null where the project
has none, else `{given, used, aside, spread, agree, disagreeing, notes}`: counts, bars' names and
sentences, which a phone may read. A pass whose fused surface is not in the cameras' frame takes no
size from bars.

**Control points come first** ([ADR-0049](ADR-0049-control-points-place-a-model-when-it-is-read.md)).
Where surveyed points place a full pass and their unit is known, the state is `from-points`,
`factor` is theirs, `uncertainty` is the error at the check points over the points' spread (null
where none checks), `trust` is null and the `statement` says how far the model's own scale and the
person's distances are from it. `Scales.pass_scale` is the pass's own scale without them, which is
what the points' size is compared with. An exported model of a placed pass holds `placement.json`,
except for a phone's request. In a pass whose fused surface is not in the cameras' frame the points
give no size, and only an export of a dense product, not at true size, holds `placement.json`.

Where the Studio serves a datasheet, `scale` is the file's block with `source` (`points`, `bars`,
`reference` or `model`), `factor`, `uncertainty` and `model` (the file's own block); a distance given replaces the
`statement`, and for `from-reference` and `from-points` the `state`. The file is the engine's and is not changed. A
share's card states the size as it stands when it is published, "from a distance its author gave";
a share published before stays as it was.

#### Print export

**One archive, one unit.** Without `scale_ratio` the plain files (`obj`, `ply`, `glb`, `points`) are
in the model's units; with it, all of them are in millimetres at 1:N, so that they overlay.
`report.json`'s `units` says which. `stl` and `3mf` are prints, in millimetres always. At true size a
product that was not built in the frame the size is known in (its datasheet entry reads `model
units` beside a mesh in `m`) is refused with `409`.

A print (`stl`, `3mf`) is judged and written in the form the file holds (`export.as_written`):
points are welded on a grid of `WELD_MM` (0.0001 mm) and rounded to 32-bit coordinates, triangles
that collapse go, and two triangles on the same three points cancel. A cut leaves points closer than
a print file tells apart; written as they are, a piece closed in memory is open for a slicer.
`report.json`'s `print.watertight` speaks of the pieces in this form, and no print file is written
when one is open.

At true size 1:N the print is the model's own size times `factor * 1000 / N` millimetres a unit
(`PrintSpec.mm_per_unit`), and `size_mm` is not read. `report.json`'s `print` then gives
`scale_ratio` and `true_size_mm`, the model's sides; `size_mm` includes what a shell wall adds.

**A missing catalog folder.** When the open catalog's folder is missing, `GET /projects`
is empty and every write and single-project route answers `503`.

**Where a project's files are** ([ADR-0006](ADR-0006-where-a-catalogs-parts-live.md)).
Stored strings, API addresses and the databases name a file by its path
in the project: the logical path. `recon.project.layout` turns it into a file.

| Kind | Logical paths |
|---|---|
| originals | `runs/<run>/{images,depth,confidence,video,unreadable}/**` |
| results | `recce/reconstructions/**`, the point cloud's view copy included |
| caches | `recce/{renditions,thumbs}/**`; the catalog's `.uploads/` (not `finished/`) and `.exports/` |
| catalog | everything else: databases, run records, ledgers, `develop.json`, `thumbnail.jpg`, the receipts in `.uploads/finished/` |

`<catalog>/catalog.json` is `{"uid", "locations": {"originals", "results", "caches"}}`, each an
absolute folder or null for inside the projects. A location holds
`<location>/<uid>/<project id>/<logical path>`, the catalog's shared folders at
`<location>/<uid>/.uploads` and `.exports`, and the marker `<location>/<uid>/.recce-location.json`
(`{"uid", "catalog"}`, the catalog's last path). A photograph in the trash stays in its kind's
location, under `.trash/photos/<batch>/`.

A location without its marker is not connected: nothing is read or written there, and what needs
it answers `503` with a sentence, for example `the photographs' disk is not connected: <path>`.
Lists and project pages still answer. A photograph delete, restore or purge and the repair of a
cut-off one wait for the disk; a thumbnail is made in memory while the caches cannot be written.
A marker that names another path than the catalog's makes the location read-only: a copy of the
catalog while the named folder still holds the same `uid`, else a catalog that was at that path and
waits for the person's confirmation (`layout.adopt`). Opening a catalog
never rewrites a marker; `layout.adopt` and a confirmed move do.

##### A location whose disk is gone for good

`project/forgotten.py`, [ADR-0007](ADR-0007-forgetting-a-location.md). `<catalog>/forgotten.json`
holds `{"entries": [{"id", "kind", "path", "uid", "at", "settled"?: "back" or "left", "projects":
[{"id", "name", "trashed", "files": [{"rel", "bytes", "sha256", "name"?}], "lost": [{"id", "kind",
"status"}]}]}]}`. It is written first, then the catalog's rows, then `catalog.json`; cut short, the
location is still not connected and forgetting it again completes it. `sha256` is null where none is
on record.

- **Photographs:** the files of photographs and videos, those set aside and those in trash batches.
  Their inventory rows are `missing` with the reason `was on <path>`, which `verify` keeps and
  answers as `was_on`; the Library's row has `missing_from` and `attention` "missing: was on
  <path>"; a full pass is `409` naming how many are missing and are not rejected. A file of the same
  hash imported again [repairs](#what-an-import-remembers) an image or a video, not a depth map.
- **Results:** reconstructions are `lost`; `GET /projects/{id}` lists them as `lost`
  (`[{"id", "kind", "created_at", "was_on"}]`) and none counts as the latest.
- **Caches:** the staged copies of unfinished imports; everything else is made again. Uploads that
  never finished and old exports are not recorded.
- **Deleting the catalog with its files** lists each forgotten disk's folder under `left_behind` and
  deletes nothing in it, also where another kind is still kept there.
- A photograph restored from the trash is checked at once: a file that is not there reads missing.
- **A disk seen again** is one whose `<path>/<uid>` marker reads. "Bring them back" copies what the
  catalog still expects and lacks, checking each file against its recorded hash and reading the copy
  back; a different file in the way is listed and left. No move goes into that folder until its
  files are brought back or left, and no old copies on it are offered for removal.

##### What a Studio cannot read

- **A project** whose record or catalog is missing, damaged (its header at every open, SQLite's
  `quick_check` once per process, on a connection that writes nothing) or made by a newer Recce is
  listed to the Studio's own token with `damaged: {"reason", "path"}`; a phone's list leaves it out.
  Its routes answer `409`, a phone's sends `503`. Every other project works, its staging is not
  offered for clearing, and nothing is written into it: a move carries it as it is. A database that
  fails while the Studio runs answers the same, never `500`.
- **The home.** `tokens.json`, `servers.json` and `catalogs.json` that cannot be read are kept as
  `*.damaged-*` and the Studio starts without them; other files stay and are passed over. A notice
  says each. The list of catalogs is made anew with the projects folder alone, as "Default".
  Folders beside it that hold projects (the system's private folders of a user's home are not
  looked into) are named in `damaged.found` and not added: one of them may be what a move left
  or a copy made by hand. A catalog added after that, and "Default", take the id the move
  journals give its folder or its uid, so that its moves stay its own. `GET /catalogs` and the
  log name the kept copy, which is never removed or written over. A newer `catalogs.json` or `catalog.json`
  (`version`) is refused and left as it is, and so is a `catalogs.json` the system does not let the
  Studio read.
- **Writes** of records go through one helper: a temporary file, `fsync`, rename, folder `fsync`.
- **One Studio writes a catalog.** A lock is one running Studio's alone: a second one, of the same
  home or not, gets `503`. Uploads and imports hold `.uploads/studio.lock` until it ends; capture
  holds `.uploads/finished/capture.lock` while it has a run open there.
- **A capture** that does not fit, or would leave less than `limits.FREE_RESERVE_BYTES`, is `507`
  with `unfinished_bytes` and `unfinished_uploads`.
- **A phone ends** a run its own pairing made, or one with no maker on record; else `409`.
- **Pairing:** five wrong codes from one address within 600 s lock that address for 60 s and end no
  code; 100 from all addresses within 600 s stop everyone until they age.
- **No path of this machine reaches a phone:** in every JSON answer and event to a paired token a
  path is cut to its last part (`service/redact.py`).
- **HEIC and TIFF are parsed by the decode worker only;** the Studio's process opens JPEG and PNG.

##### Moving a catalog and its locations

`recon.service.moving` runs `recon.project.moves` for the Studio. A Target is
`{"root", "rel", "new_folder"}`: a place browsed as for an import, never a typed path. A disk
outside the [places](#where-the-studio-looks) is named with `--import-from`.

- **Refused:** a target that is, holds or is inside the catalog, one of its locations, the Studio's
  home, another catalog or its location; a folder that is not empty (a location may hold this
  catalog's own `<uid>`); a network mount for the catalog or the results (`layout.local_required`);
  a source that is not connected, a copy's or unconfirmed. A disk of unknown kind passes with a
  note.
- **Busy (`409`, naming what runs):** a full pass, an import or video, an archive import or export,
  a check of the stored files, a run that has not ended, an upload touched within the hour, another
  move.
- **Still:** every `/projects` route of the catalog answers `503 {"detail", "move"}`; the Studio
  waits for the requests in it, drains and closes its previews, forgets its idle uploads and
  checkpoints every database before the files are listed. A catalog's event stream is refused but
  not waited for.
- **What moves:** for a location, the kind's logical paths of every project, the trashed ones
  included; for caches also `.uploads` (not `finished/`) and `.exports`. A catalog takes its
  projects, `.trash`, `.uploads`, `.exports`, `.studio`, `catalog.json` and `imports`; anything else
  stays and is listed.
- **The switch:** a location is written to `catalog.json` with its marker. A moved catalog rewrites
  the markers and its path in `catalogs.json`, which records `moved_from`, so that a start command
  naming the old folder does not add it again.
- **Interrupted:** journals are in `<home>/moves/`. At start, before any catalog opens, a move
  caught between its renames is finished or put back. Any other waits for Resume or Discard, the
  catalog readable meanwhile at the old or the new place.
- **Until it is resumed or discarded**, what would take files from under it is refused: deleting a
  project or a run, deleting rejected photographs, restoring or purging the trash, an import
  (`409`); a new run or upload (`503`, which the phone tries again).
- **Switched** means the pointer names the new place, and nothing else: from then on Discard is
  `409` and nothing there is overwritten. Old files are removed only when every location's marker
  also reads back; the markers are written again while they do not. With the catalog's folder away a
  location's pointer cannot be read, and the move is neither switched nor discarded. A renamed move
  is not switched to until everything is in the new place. Discard removes a copy only while it is
  byte for byte what was written, and keeps the copies of a source that has since been removed.
- **A disk that is away is never read as empty.** A half-renamed move whose entries are in neither
  place stays open. Discard before the switch needs only what the old place needs (both ends for
  renames): copies on a target that is gone are recorded and listed when it is seen again.
- **What a move says it would accept** is `actions` in the Move: `cancel`, `resume`, `discard`,
  `abandon`. An offered action is accepted; one not offered is `409`.
- **What a closed move left** is listed under the catalog until the person acts: old copies of an
  abandoned move and copies a discarded one left on a disk (removable), and files left where they
  were because they differ or cannot be accounted for (kept only).
- A catalog whose folder is gone may be taken off the list with a move unfinished; nothing is
  touched, and nothing of that move is offered as spare. One that renamed some files and did not
  finish is given up only when asked (`give_up_move`): it stays open and is the catalog's again
  when the folder is added, known by the catalog's uid or folder.
- **Without the catalog's `catalog.json`** nothing is spare, and a move reports the catalog's folder
  as the one thing missing.
- **A disk pulled while a move runs** is not made again as a folder, and the move switches only
  while each end is on the disk it started on. A cancel renames nothing back onto another disk.
- A moved catalog's location markers are all written or none.
- **Old places are looked at again** each time the list is asked for, and at start: a file written
  into one after the move was over is listed as left behind (`takeable` counts those a
  [take-in](#contracts) would move), until the old place is in use again. A start that finds new
  ones adds one notice. "Keep" and "Leave" hide the file as it is; another written at that path
  later is listed. Each move's places are walked on a thread of their own, as the sizes are
  counted, so that a large or sleeping disk holds no answer up.
- **What is taken in is listed.** A photograph in a run's `images` folder that no row names gets
  its row in that run, under its own number when that is free; one the project already holds
  whole only leaves the old place, and one of a run still being captured stays. A project folder
  of a moved catalog's old place that the catalog does not hold is taken whole: its database
  copied through SQLite, its files to where the catalog keeps their kind, under a free folder name,
  and nothing of it removed until every file reads back and the database's copy opens. With a
  file of it that the person kept, it stays where it is, and a linked folder is not followed out
  of the old place. A run made this way is ended once, from all its photographs, also when the
  take-in fails; what was taken in by then stays, the rest stays in the old place. Any other file
  is moved as it is, with these exceptions, which stay in the old place and are named in the
  answer's `why`: a photograph that changed while it was read, one whose decoder timed out or
  crashed, a file that could not be read, a photograph that has depth or confidence maps (with
  them), and a map in a run's folder that no photograph names. A take-in from a moved catalog's old folder holds that folder's two locks,
  and is `409` while another Studio holds one.
- A closed move's lists follow the catalog through every later move of it.
- A move's request answers `409` for a database that cannot be written.
- **What was made in the old place since the move began** is taken across inside the same journal,
  in phase `removing`: the move is not `done` before it is. A file the new place has differently
  stays in the old one and is named in `kept`.
- **A disk gone for good.** A switched move with a folder, disk or marker missing (`missing` in the
  Move) can be abandoned by the person: it closes as `abandoned`, the catalog is released and
  nothing is deleted. The journal keeps the manifest, so that old copies are listed when their disk
  is seen again; none goes by itself. Before the switch, Discard is the way out.
- **A part file.** One the move wrote goes with its source's Resume or Discard. One no move wrote
  stops the move, which names it (`leftover`); the person removes it by typing its name. A part
  file a move left on a disk that was away is listed with the old copies, and removed while the file
  it was copying is there.
- **Late files** are counted into `files_total` and `bytes_total` when listed (`late_files`), and
  are renamed, not copied, where the move itself renamed.
- A folder that cannot be read refuses the move, naming it.
- **Durability of the pointers.** The journal, `catalog.json`, each marker and `catalogs.json` are
  written to a temporary file, synced, renamed, and their folder synced, before an old file is
  removed. On macOS each is also flushed to its drive (`F_FULLFSYNC`); on Linux the rule is
  `fsync` of the file and of its parent folder.

**The open catalog** ([ADR-0004](ADR-0004-catalogs-and-storage-locations.md)). Every project route
answers for the open catalog. Four routes also answer for a catalog left behind, so that work in
progress finishes where it started: the photographs and the end of a run that was open at the
switch, and the files and the finish of an upload started before it. A restart of the Studio ends
this.

**Where a Studio keeps things.** The Studio's home (`--home`, `$RECCE_STUDIO_HOME`, default
`~/.local/share/recce/studio`) holds `tls/`, `tokens.json`, `agent-logins/` (a file of mode 600
for each [agent login](#agent-logins), named by its token's SHA-256, and one for its use),
`servers.json` (with
`server.json`, its copy of the default link), `workflows/`,
`develop-presets/`, `notices.jsonl`, `studio_settings.json`, `marker-sheets`, `catalogs.json`, `decode/` (the
[decoder's](#decoding) scratch) and `phone-staging/` (the [light copies](#a-phones-results-page)
while they are made). A catalog's folder holds
its projects, `.trash`, `.exports` and `.uploads`; a multipart body spools to `.uploads/tmp` on
that disk, not to the system's temporary folder. Engine code (`src/recon`) writes no temporary file
of its own there either: it names the folder of each, and `tests/test_system_temp.py` fails a use of
the system's. One Studio process serves a home, held by a
lock. The first start of a home takes the projects
folder (`--projects-dir`, else `$RECCE_PROJECTS_DIR`, default `~/Recce`) as the catalog "Default"
and copies the files listed above from its `.studio/`, leaving the old ones. Later,
`--projects-dir` adds the catalog in that folder when new; the Studio opens the one last open. A
missing catalog folder is never made again.

#### The phone's sending

**Add photographs** (`apps/ios/`) sends one staged upload per file through the system's background
`URLSession`, with the same certificate pin as every other request. It keeps a record of the send on
disk and prepares request bodies ahead: as many as fit in 2 GB or a fifth of the free space,
whichever is less, and at most 500; a body larger than that goes alone.

| With Recce closed | What happens |
| --- | --- |
| Bodies already handed to the system | Keep going behind another app, suspended or ended by the system; a woken app records the answers, prepares more and can finish the upload |
| Files not yet prepared | Wait until Recce is opened |
| Recce swiped away | The system's tasks are cancelled; the next launch hands them over again |
| After the app was ended | Files from Files are prepared again from their bookmarks; library photographs not yet prepared are listed to be chosen again, and the upload finishes partially |

The sending screen shows a count in a ring, the rate and time left, and a mosaic with a tile per
photograph, lit when the Studio has it and red when it is refused, damaged or unreadable. The live
capture queue sends only while the app is open. Not yet shown on a real phone.
[apps/ios/README](https://github.com/chipi/recce/blob/main/apps/ios/README.md) holds the detail.

#### The linked servers

A Studio talks only to a server it is linked to. `servers.json` in its home (mode 600) holds
`{"version": 1, "default", "servers": [{"id", "label", "server", "token", "pin", "role",
"member_id"?, "joined_at"}]}`, one entry per host and port. The `server.json` of a Studio from
before the list becomes its first entry on first read, and stays written as a copy of the default
so that such a Studio still starts. A link's `role` is what the server says at `members/me`.

| Goes to | Rule |
|---|---|
| A full pass | The server the project's workflow names at its version, else the default. A named one that is gone gives the default and a warning on the job. The job records the address |
| Following, resuming, cancelling a job, its products | The linked server at the recorded address; an `http://` record matches the `https://` link on the same host and port, never the other way round. A job whose server is not linked fails and is not followed, one in flight included |
| A new share | The default server; the server of the last finished pass when that is an owner link, or when both it and the default are member links |
| Listing and revoking a share | The server the share records |

No request body names a server or a token.

### contracts/server-api

The Recce server's API (contract 3). Copied from the build plan as it stood on 2026-12-23. The share rows
are the likeliest to go stale: check them against `src/recon/server/app.py` and amend this page
when they differ.

Base `http://<host>:<port>/server/v1`, bearer token per client (the Studio's and each agent's).
A node and an owner's Studio get theirs from a pairing code as in contract 2, a member's Studio
from an [invitation](#members-and-isolation). A server that serves [TLS](#tls-and-the-pin) is
`https://`.

#### The setup after the first start

The Studio offers a setup once: where projects live, the macOS permissions, which server renders,
its render nodes and a phone. Its pages are the only caller of the `/setup` routes, with the
Studio's own token. The setup links, pairs and creates through the routes every other page uses
(`/catalogs`, `/servers/join`, `/servers/pair`, `/nodes/pair-code`, `/pairing`,
`/import/permissions`); `/setup` holds only what was chosen.

`needed` is false for a Studio that has been used: a catalog with projects (or one whose folder
cannot be read), more than one catalog, a linked server, a paired phone or an answered permissions
question. A Studio with none of these is noted as started at the first `GET /setup`, so that what
is done during the setup does not end it, and `needed` stays true until the step `all` is recorded.

A step's `state` comes from what the Studio holds, merged with the record: `catalog` is done with a
project or a second catalog; `permissions` is not applicable off a Mac or to a browser on another
computer, and skipped while the question stands as put off; `rendering` is done with a linked
server; `nodes` applies to a server's owner, is done while a node of it is not offline, and is not
applicable otherwise; `phone` is done with a paired phone.

`first_run.json` in the Studio's home: `{"asked_at"?, "put_off"?, "setup"?: {"started_at"?,
"closed_at"?, "steps"?: {"<id>": {"state", "at"}}}}`, written whole, one writer at a time.

The Studio starts no server itself. `recon server install` run from the Studio would write a
service that runs the Studio's own Python environment, and would rewrite a server service that
exists; the person runs the two commands of `local`.

#### TLS and the pin

`recon server` keeps a key and certificate in `<server data folder>/tls/` (EC P-256, the key mode
600; SANs for `localhost`, `127.0.0.1`, `::1`, the hostname and the addresses it finds it listens
on), serves HTTPS on its port and prints the pin at start. The code is the Studio's
(`recon.tlspin`). Which way a server starts:

| Data folder | Serves |
|---|---|
| New, or nobody paired with it | TLS |
| Has a `tls/` folder | TLS |
| Has pairings and no `tls/` folder | Plain HTTP, with a warning at start; `recon server tls --enable` (with `--dir` when it is not the default) makes the certificate and the next start serves TLS |
| Any, started with `--no-tls` | Plain HTTP; invitations are refused |

**What is pinned** is the SHA-256 of the certificate's public key (`sha256/<base64>`), not the
certificate. A certificate reissued on the same key (near its 397 days, or for a new address set)
is accepted and nothing pairs again; a new key is refused. A client checks the key inside the TLS
handshake, so nothing of a request leaves before it matches. It checks neither the name nor the
dates of a pinned certificate. `recon server pair-code` prints the pin with the code.

| Who | Where the pin is kept | Without a pin |
|---|---|---|
| Render node | `pin` in `agent.toml`, from `recon agent pair ... --pin`; each pairing sets or clears it | `https://` needs a certificate a public authority signed |
| Studio | `pin` of the link in `servers.json`; used for every request to that server, and for a job or share that recorded its `http://` address | The same |
| Installer | `curl --insecure --pinnedpubkey sha256//<base64>` for the script and every file, only ever together | A server without TLS gives a plain `http://` line |

A client with an `http://` address asks the server for its health, without a token, before every
request that carries a token or a body. An address that answers as TLS gets "serves TLS now" and
nothing more: the process remembers it, whichever client asks, until the link is made anew. An
unencrypted link so costs one more request each time. A server that turns to TLS between that
question and the request after it still receives that one in the clear.

**Turning TLS on ends every login.** The data folder records the scheme the server last served
(`meta`). A start, or `recon server tls --enable`, that changes it from `http` to `https` deletes
every token (each may have travelled in the clear), members' too, and prints one pairing code for
the owner's Studio that outlives a restart (30 minutes, once). A server that stays on `https` keeps
its logins. After `tls --enable` the record stays `http` until the restart, so what pairs with the
still-plain server ends then too. A folder with no record counts as `https` when it has a
certificate, else `http`. Starting with `--no-tls` records `http`: the next start with TLS ends every
login.

**The server's own routes** (`/pairing/start`, `/local/logins`) need a loopback peer, a `Host` of
`127.0.0.1`, `localhost` or `[::1]`, and no `Origin` header: a web page open on that machine and
rebound to 127.0.0.1 names its own host, and a browser says where its page is from.

**A forwarder on the server's machine makes remote callers look local** (`ssh -L`, `tailscale
serve` in TCP mode), and a local caller of `POST /pairing/start` is the owner. A request with a
`Forwarded`, `X-Forwarded-For` or `X-Real-IP` header is refused there, which a TCP forwarder adds
none of: the pairing route must not be reachable through one.

**Roles.** A pairing code carries a role, `node` (the default) or `studio`
(`recon server pair-code --studio`), and the token has it. Jobs, nodes and shares take a `studio`
token; registering, leasing and reporting on tasks take a `node` token; the other role gets `403`.
A `node` token reads only the inputs of the tasks it holds and uploads only while it holds one, and
acts only on its own agents. A token from before roles is given one at the server's next start, once and for all: `node` when it
has registered an agent, else `studio` of the owner. No token passes both a Studio's routes and a
node's. Another member's task is leased only to a `node` token.

**Versions.** `recon.SERVER_PROTOCOL` (2) is the protocol between server, Studios and agents, in
`GET /health` and the answer to `POST /pair`. An agent refuses a server of another protocol, and the
Studio's `GET /servers` warns. Update in this order: the server, then the nodes (with the install
line), then the Studios. The database records a schema number (13), and an older server refuses a
database written by a newer one. `features` of `GET /health` lists what a server of this protocol
has beyond it: `members`, `logins`, `usage`, `extras`, `scores`, `housekeeping`, `holdings`,
`from_scratch`, `positions`, `precise_positions`, `splat_stats`, `job_node`.

| Method and path | Body | Answer |
|---|---|---|
| `PUT /blobs/{sha256}` | raw bytes | `201`; `400` for bytes whose hash differs; `413` over the [cap](#server-limits-and-checks); `403` for a node that holds no task, or when the task was taken away during the upload; `507` on a full disk or at a member's stored limit. From a Studio the upload [grants](#members-and-isolation) the blob to its member. A second upload by a holder replaces a stored copy that no longer hashes to its name; any other upload replaces the copy without reading it |
| `HEAD /blobs/{sha256}` | | `200` when the caller's member holds a grant on the blob or it is an input of a task this token holds, else `404`, so a Studio uploads what it does not hold; a node asking for what is not an input of its task gets `403` |
| `GET /blobs/{sha256}` | | raw bytes, by the rule of `HEAD`; the owner's Studio also reads the blobs of a member who [allows it](#members-and-isolation) |
| `POST /jobs` | `{"kind": "full_pass", "inputs": {"intrinsics", "poses", "preview": "<sha256 of snapshot JSON>", "solve"?: "<sha256 of the camera solve's document>", "depth": [...], "confidence": [...], "working_images": [...], "look_images": [...], "positions"?: "<sha256 of positions JSON>", "items"?: [...], "omitted"?: [...]}, "recipe": "e2e-1", "params": {"products"?, "extras"?: ["<stage>"], "targets"?: {"<stage>": ["<node name>"]}, "workflow"?: {"id", "version"}, "from_scratch"?, "keep_cameras"?, <stage parameters>}}` | `{"job_id", "warnings"?}`; `products: []` with no depth is the camera solve and the datasheet alone, `400` with depth; `keep_cameras` takes the stored camera solve however it was matched; a server that takes both lists `cameras_only` in `features` ([ADR-0033](ADR-0033-a-pass-may-make-only-cameras.md)); a targeted stage waits for its nodes. `422` for a parameter no stage takes or out of range, for two inputs under one key, for `items` that disagree with the lists or the blobs held, and for an unsafe name; `413` over the photograph count; `400` for another malformed request, or for a blob that the member holds no grant on (`blobs not uploaded`, the same words for one the server does not have); `409` when the job needs `sfm/colmap` or a dense stage that no live node offers at the server's version and does not aim it at named nodes, and when every name a stage is aimed at is no paired node's; [`extras`](#extras) marks the stages no pass waits for; `429` and `507` at a [member's limits](#what-a-member-may-take), `507` on a full disk |
| `GET /jobs` | | `[{"job_id", "member_id", "member", "state", "stages": [{"stage", "state"}], "counts", "created_at"}]`, newest first; a member sees their own, the owner's Studio everyone's |
| `GET /jobs/{job_id}?items=` | | `{"state", "progress", "stages": [{"stage", "state", "attempts", "reason"?, "warning"?, "error"?, "blocked"?, "assigned_because"?, "condition"?}], "blocked"?, "blocked_reason"?, "warnings"?, "outputs": {"mesh": "<sha256>", "datasheet": "<sha256>"}, "error"?, "inventory"?: {"inputs": {"declared", "verified", "items"?}, "omitted", "tasks": [{"stage", "inputs", "outputs": [{"name", "bytes", "sha256"}]}]}}`; `items=true` lists the inputs; a task being tried again states why in `reason` (`attempt 3; before: node-a stopped answering, twice`); a finished stage that fell short says so in its `warning`, repeated in `warnings`; stages in recipe order; a queued stage no live node can take has the state `waiting for a node` and the `reason` (none paired offers it, offline or paused, another version, aimed elsewhere, memory or backend). Another member's job is `404`; the owner's Studio gets the fields of `GET /jobs` for it, and the whole job when the member allows it |
| `POST /jobs/{job_id}/cancel` | | own job, or any for the owner's Studio; another member's is `404`. `{"job_id", "state"}`; an unfinished job becomes `cancelled`, its queued and leased tasks are cancelled, and the holder of a leased one gets `409` on its next call; a finished job is left alone; `404` for an unknown job |
| `POST /agents/register` | `{"name", "backends": ["cpu", "cuda", ...], "memory_gb", "stages": ["mesh/tsdf", ...], "versions": {"<stage>": "<version>"}, "machine"?}`; `machine.drops_members_files` says the agent [deletes members' files](#members-files-on-nodes) | `{"agent_id"}` |
| `POST /tasks/lease` | `{"agent_id"}` (required); `"resting"`?, `"battery_if_alone"`? from [a node that rests](#a-node-that-rests) | `200 {"task_id", "stage", "inputs", "params", "lease_s": 60, "cache_key", "version", "need_gb", "sized_outputs", "keep"}`, with `"on_battery": true` for a node given it on battery (`cache_key` is null on [the tighter retry](#where-a-task-goes-again)) or `204`; [the queue rule](#usage-and-the-queue) picks among members; a node whose memory cap is below the task's need gets another task or none, and a paused node none; a task goes only to an agent that offers its stage, at the server's version, and has one of its backends, and a task of a targeted stage only to a listed name; [some nodes are passed over](#where-a-task-goes-again), and a node may be told to [leave a task to a faster one](#which-node-runs-a-task); `404` for an unknown agent, `403` for another pairing's |
| `POST /tasks/{task_id}/heartbeat` | `{"agent_id", "on_battery"?}` | `{"lease_s": 60}`, with `"on_battery": true` when the node is on battery and the only one that can do the task; `409` when the lease is lost; [how a node sends it](#leases-and-heartbeats) |
| `POST /tasks/{task_id}/complete` | `{"agent_id", "outputs": {"<name>": {"sha256", "bytes"}}, "peak_rss_bytes"?}` | `{"ok": true}`; the same result sent again is accepted; `409` for a lease not held (a cancelled task among them), before anything about its blobs; `400` for an output the node neither sent while it held the task nor was given as its input; `422` for a missing required output, a name the stage does not make, or a size that is not the blob's; `400` for a blob not uploaded. A plain hash in place of the object is taken with a `warnings` entry |
| `POST /tasks/{task_id}/fail` | `{"agent_id", "error", "retryable"?, "not_this_node"?, "peak_rss_bytes"?, "memory"?: {"step", "limit_bytes", "oom_confirmed", "refused_before_start", "need_gb"}, "steps"?: [...]}` | `{"ok": true}`; a `retryable` failure (the network, the node) queues the task again while attempts remain, any other fails the stage, and the job with it only [where nothing could be delivered without it](#extras); `not_this_node` (the node does not start the task) queues it again whatever `retryable` says and spends no attempt; a `StageMemoryError` goes by [the rule for memory](#where-a-task-goes-again), with `memory` for its facts (a field or the object not sent is not known) and `steps` for [the stage's record of its steps](#the-dense-meshs-memory), both kept with the attempt (`attempts.detail`, schema 12); `409` when the lease is lost |
| `GET /nodes` | | `{"nodes": [...], "queue": [{"job_id", "stage", "waiting_s", "need_gb", "can_run": ["<node name>"], "reason"?}], "offered_stages": [...], "live_s": 180}`; a node carries its `role`, `versions` and `behind` (stages at another version than the server's); `reason` is there when `can_run` is empty and [a reason applies](#why-a-task-waits). A member who is not the owner gets their own jobs in `queue`, a `task` of `null` on a node busy with another's, and no `done` or `failed` counts. The owner's Studio also gets a node's `speed` (`{"rating", "stages": [{"stage", "seconds_per_photo", "long_side", "runs", "words"}]}`) and `marked_down` (`{"until", "why", "words"}`) when they apply |
| `POST /nodes/{node_id}/pause`, `.../resume` | | `{"node", "paused"}`; the owner's Studio only (`403`) |
| `POST /nodes/{node_id}/commands` | `{"kind": "clear_cache", "reset" or "set_limits", "params"?, "stop_task"?}` | `{"id", "kind", "cancelled_job"}`; the owner's Studio only; `409` for a node whose build takes no commands, a full queue, an unknown kind or limits out of bounds |
| `DELETE /nodes/{node_id}` | | `{"node", "unpaired": true}`; `409` for the caller's own pairing; the owner's Studio only |
| `POST /shares` | `{"bundle": "<sha256 of a zip>", "kind": "anonymous" or "protected", "password"?, "expires_in_s"?}` | `{"share_id", "url", "kind", "expires_at"}`; the server stores a salted scrypt hash, never the password; the share is the caller's member's; `400` for a bundle the member holds no grant on; `400` for a protected share without a password of 8 to 256 characters, a password on an anonymous one, or a lifetime outside 1 second to 365 days |
| `GET /shares` | | `[{"share_id", "member_id", "kind", "created_at", "expires_at", "expired", "views"}]`, newest first: the member's own, and for the owner's Studio also those of members who allow it |
| `DELETE /shares/{share_id}` | | `{"ok": true}`; removes the bundle, its settings and its view count; the id is 32 lowercase hex characters, anything else is `404`, as is a share the caller does not see in `GET /shares` |

##### Leases and heartbeats

A lease lasts 60 s and the node beats every 20 s
([ADR-0029](ADR-0029-a-late-beat-does-not-cost-a-node-its-task.md)). The heartbeat has a thread and
an HTTP client of its own; a request gives up after 10 s, and a failed one is tried again after 1 s
while the lease has time. Another thread measures the disk and runs the owner's commands, and a
heartbeat carries the last finished measurement. A heartbeat that fails, takes more than 5 s or
starts that much late is logged with how long.

A lapsed task is queued again and, for a tenth of what the attempt had run beyond 10 minutes, at
most 5 minutes, given to no other node; `GET /jobs/{job_id}` says in `reason` that it waits for its
holder. A heartbeat takes it back as the same attempt, which records the silence
(`x3 stopped answering for 72 s, then went on`). The wait ends early when the holder gives the task
back or is unpaired; the holder itself, asking for work, is not kept from it by this rule. A camera
solve that is waited for is not made without guided matching meanwhile.

##### A node that rests

A node on battery, or short of memory, sends `"resting"` (at most 64 characters) with its ask for
work ([ADR-0039](ADR-0039-a-render-node-fits-the-laptop-it-is-on.md)). It stays live and takes the
owner's commands. With `"battery_if_alone": true`
([ADR-0045](ADR-0045-the-only-computer-works-on-battery.md): only the battery holds it, at 40% or
more, and `battery_when_alone` is on) it is given a task that no other paired node which is live,
not paused and not resting can run, and the answer says `on_battery`. Otherwise it is answered
`204`.

A node that would be given nothing is left no task, in placing or for its larger memory;
`can_run` leaves it out and `reason` names it (`waiting: laptop is resting (on battery)`). `GET
/nodes` keeps its state `idle` and adds `resting`, or `on_battery: true` for a node that takes a
stage nobody else offers on battery. A job's stage says what a person can do in `condition`:
`Working on battery`, `Waiting for power` or `Waiting: this computer is short of memory` (the last
only where one node can run the stage). The Studio stores it with the job's stages, and the agent
view's job answers carry it.

The next ask without the field, or a new registration, ends it. A node sends `resting` only to a
server whose health lists that feature, and does not ask at all while it rests at one that does
not; a server with the rule lists `battery_if_alone`, and an older one ignores the field. A node
below 40% charge hands its running task back as a stopped service does.

A heartbeat answered `409` ends the task on the node. So do ten in a row answered `403` or `404`
(`BEATS_REFUSED_END_TASK`): the server no longer has the task or the node.

A lapsed lease is collected when jobs or nodes are read or work is asked for: the task is queued
again, or fails with `lease lapsed 3 times` at the third attempt, and its job with it where
[the stage's failure does](#extras). A lapsed lease stays the
agent's until another is given the task, so a late heartbeat or result counts, and takes the lapse
out of the history. A task that a lapse failed stays open to its holders for the server's late-result
window from that lapse (24 hours unless [its owner sets another](#housekeeping-on-a-node)): a heartbeat, a claim or a result from one of them
takes the task back, the job runs again and the stages the failure cancelled are queued. A cancel
of such a job, while it is open, makes it `cancelled`; a cancel of any other failed job or of a done
one changes nothing. A cancelled or deleted job takes no late result, and a camera model or a dense product
the job [went on without](#extras) takes one only until the datasheet is begun; a fusion or a
texture it went on without takes none. The Studio follows this: a full pass that lapsed leases alone failed
sends no cancel, and for as long as that window (the failed job's `late_result_h`) from when the Studio saw it fail, the Studio asks that job's
server about it every 30 seconds, at its start and on a catalog switch; when the server's job is
queued, running or done again, the Studio follows the same job and brings its results home. It
starts no second job, and leaves the pass failed when the server's job is deleted or the server is
no longer linked. A cancel or a delete by the person, and the start of a later pass in the project,
send the server a cancel for the lapsed job, so it is never brought back; where the server does not
answer, the cancel is sent at the next look and the job is not followed meanwhile. A done task's result is reused by cache key
(input hashes, parameters, stage version); `recon server cache --clear [--stage S]` stops the reuse
and forgets [remembered memory failures](#where-a-task-goes-again).
A stored result whose blobs are gone or of another size is not reused, and a result is reused only
for the member whose job made it. A job with `params.from_scratch: true` takes no stored result at any
stage, and its datasheet says so in `provenance.made_by.from_scratch`; its results are stored under
the usual keys, so a later job takes the latest, and a product added to that pass keeps its cameras.

#### A server on its own machine

`make dist` writes `dist/server/` beside the node build: the same wheel and Python per platform, only
the wheels a server imports (`SERVER_ROOTS` in `scripts/dist_platforms.py`: nothing that renders),
`server.sh` and a `manifest.json` that also names the database schema. A Studio and a server serve it
at `/install/server.sh` and `/install/server/<file>`, without a token. A Studio registers these two
routes only when its route table (`service/auth.py`) declares them. The install line is
`service.install.server_install_line`: `curl [--insecure --pinnedpubkey sha256//<pin>]
https://<source>/install/server.sh | sh -s -- --host <address>`. How to use it:
[run a server](../reference/run-a-server.md).

| Command | Does |
|---|---|
| `recon server install [--host] [--port] [--dir] [--start]` | Writes `recce-server.service` (systemd user unit) or `net.recce.server` (launchd agent): restart on failure, log to `server.log` in the data folder, no memory cap; `~/.config/recce/server.toml` keeps host, port and folder. Refuses a unit it did not write, a data folder another service runs on, a port in use and a database newer than the build |
| `recon server status` | Service, address, TLS and pin, schema, members, the owner's Studio logins, nodes, jobs, blob and free space |
| `recon server logins [revoke <login_id>] [--dir] [--port]` | [Lists and ends logins](#logins) |
| `recon server update --from <source> [--pin] [--insecure]` | Over plain HTTP only with `--insecure`, said before anything is fetched; a pin with an `http://` source is refused. Checks every file against the source's manifest, builds beside the program, swaps, restarts; refuses a lower schema than the database's |
| `recon server uninstall` | Removes the service and the program, never the data folder |

A server whose database has an older schema than its build copies it to
`server.sqlite.before-schema<N>-<date>` (SQLite's online backup, mode 600) before opening it.
`install/server.sh` and `install/agent.sh` refuse a pin with an `http://` source; `--pin` holds
whichever side of `--from` it is given. A server started by hand makes its data folder mode 700, and
narrows a wider one, saying so.

`pair-code`, `tls`, `cache`, `scrub` and `logins` take the installed data folder when `--dir` is not given.

#### Members and isolation

A server has one owner and any number of members (RFC-0021 sections 1 and 2). The owner's Studios
are those paired with `recon server pair-code --studio`; a member's Studio joins by invitation.
A member holds its own token, jobs, cached results, shares and **grants**: a grant names a blob the
member may read. A grant is given by uploading the bytes (which proves holding them), by sending a
document inline with a job, and to a job's member for every output of its tasks, run or reused.
Stored blobs are shared by content, so two members with the same file have one copy and two grants.

A member's switch `allows_owner_access`, off by default, lets the owner's Studio read that member's
blobs, jobs and shares, and take its shares down. Without it the owner sees of a member's job only
who, when, its state, its stages and its counts. A node reads what it is given to work on, and
whoever runs a node or the server can read what is on the machine.

| Method and path | Who | Body or query | Answer |
|---|---|---|---|
| `POST /invitations` | owner's Studio | `{"name", "address"}`, or `{"member_id", "address"}` for a new login of that member (a lost machine): redeeming it ends the member's logins and keeps its data, `404` for the owner and an unknown member. `address`: the `https` address the friend's Studio is to use, not a loopback one | `{"line": "recce-invite:v1:<address>:<code>:<pin>", "expires_at"}`, the line read from its ends since the address holds colons; `<pin>` is `sha256/<base64>` of the certificate's public key; `409` when the server has no certificate (it serves [plain HTTP](#tls-and-the-pin)); `422` for an unusable address |
| `GET /invitations` | owner's Studio | | `[{"id", "name", "created_at", "expires_at", "used_at", "expired"}]`; the code is kept only as a hash |
| `DELETE /invitations/{id}` | owner's Studio | | `{"ok": true}`; `404` |
| `POST /invitations/redeem` | anyone | `{"code", "name"?}` | `{"token", "member_id", "server_name"}`; a code works once, for 24 hours; an unknown, used or expired one is `403` in the same words, `429` after 20 wrong ones in a minute; a valid code is never refused for that |
| `GET /members` | owner's Studio | | `[{"member_id", "name", "role", "created_at", "last_used", "removed_at", "allows_owner_access", "logins", "weight", "max_running_jobs", "max_stored_gb", "max_open_jobs", "limits": {"max_stored_gb", "max_open_jobs"}, "stored_bytes", "open_jobs", "usage_month", "deleted"?}]`; `last_used` is noted at most once a minute; `usage_month` is the member's [totals](#usage-and-the-queue) since the first of the month (UTC) |
| `PATCH /members/{id}` | owner's Studio | `{"weight"?, "max_running_jobs"?, "max_stored_gb"?, "max_open_jobs"?}`: a weight from 0.1 to 100 (default 1), a cap from 1 to 1000, `null` for none; for [the last two](#what-a-member-may-take) `null` is the server's default | The entry; `404`. The owner is `owner` |
| `GET`, `PUT /settings/limits` | owner's Studio | `{"max_stored_gb", "max_open_jobs"}`: what holds a member with no value of its own | The defaults |
| `GET /members/me`, `PATCH /members/me` | any Studio | `{"allows_owner_access"}` | the member's own entry |
| `POST /members/me/leave?confirm=<name>` | any Studio | | As `DELETE`; `409` for the owner |
| `DELETE /members/{id}?confirm=<name>` | owner's Studio | | `{"removed": true, "jobs", "shares", "blobs", "bytes"}`; `409` without the member's name in `confirm`, and for the owner; `404` |

A server invites only while it serves [TLS](#tls-and-the-pin): the invitation's pin is that key's.

**Removal deletes, and cannot be undone.** The member's tokens stop at once, its unfinished jobs are
cancelled, its shares come down, and its jobs, cached results, grants and invitations are deleted.
Every blob that no other grant names, and that no other member's running task has uploaded, is
deleted from disk, with what a node uploaded for the member's tasks. The task rows stay, emptied,
so that a node still at one is answered `409`; an upload that arrives too late is deleted. What
remains of the member is its name, when it was removed, and the counts. A node's own cache of
downloaded inputs is not reached.

**A job that never comes.** A grant on a blob that no job or task names ends once the blob is 24
hours old (`UNNAMED_GRANT_GRACE_S`) and the member has sent or asked about none of its unnamed blobs
for 6 hours (`UPLOAD_ACTIVE_S`), so an upload that goes on for days keeps its first files; the blob
is deleted when no other name holds it. An upload, a `HEAD` that finds the blob and a job request
that names it make it young again. A blob that is gone answers `HEAD` with `404`, and the Studio
sends it again with the next pass. The collection runs
at start, after a job is deleted and, at most hourly, after a job is created. After the wall clock
jumps forward, a blob's age for this rule counts from no earlier than the jump.

**Upgrading.** A database from before members gives all it holds to the owner: jobs, tasks, Studio
tokens (the two Studios that shared a server are both the owner's), shares, and, once, every blob
on disk. Tokens with no role keep none.

A node's own cache is the node's part: see [privacy on nodes](#members-files-on-nodes).

#### What a member may take

| Limit | A member, unless the owner sets another | The owner |
|---|---|---|
| Stored bytes (GB of 2^30): the blobs it holds grants on and its unpacked shares | 100 GB | None unless set |
| Unfinished jobs (queued or running) | 20 | None unless set |

An upload, a share or a job over the stored limit is `507`, a job over the job limit `429`, each with
a sentence. A task's outputs count toward the member and are never refused for it. While an upload
arrives, what it announced (or, where it announced nothing, what has arrived) is held for its member:
uploads side by side share the room, and the one that does not fit is refused (at its start where it
announced its size). The same bytes sent twice at once are held once, and an upload that ends or breaks gives up
its hold. The holds are in memory, not in the database.

**The disk reserve.** Nothing that arrives (an upload, a node's output, a share, a job) takes the
server's disk below `limits.FREE_RESERVE_BYTES` (2 GiB): `507`. A full disk stops the database for
everyone.

#### Extras

**Which failure fails a job** ([ADR-0022](ADR-0022-a-pass-delivers-what-succeeded.md)). A stage ends
failed when its attempts are spent or its failure is not retried. The job fails with it, and every
other task of it, queued or leased, is cancelled (a holder's next call is `409`), only for
`datasheet/full`, for `sfm/colmap` in a job without depth, and for `mesh/tsdf` in a job with no
`sfm/colmap`. Any other stage is `failed` with its `error`, the job's `warnings` say so, nothing is
cancelled, and the job goes on to its datasheet and ends `done`. A stage that lacks what it works
from is `failed` with `not run: there is no fused mesh` or `not run: there is no camera model`.

`params.extras` lists stages of the job that no pass waits for: `mesh/openmvs`, `splat/brush`
(`422` for another name). `sfm/colmap` counts as one when every dense stage of the job is an extra
and the job has a fusion. It decides what is skipped for want of memory, not what a failure does.
A job's only product is never an extra, and the answer says so in `warnings`. A server that takes the
parameter lists `extras` in the `features` of `GET /health`; an older one answers it `422`.

**No node has the memory.** When every registered node, live or not, that could be given a stage has
less memory than it needs, an extra is skipped at once. Another stage stays queued, and
`GET /jobs/{job_id}` says `"blocked": true` with `blocked_reason`, on the job and on the stage,
unless a [remembered memory failure](#where-a-task-goes-again) is why: such a stage fails.

#### Usage and the queue

**Usage** (RFC-0021 section 5). The server keeps one row per finished attempt at a task in the
`usage` table (schema 7): member, job, task, stage, node, start, end, wall seconds, outcome
(`done`, `failed`, `cancelled`, `memory` for a stage stopped for memory, `lapsed` for a lapsed
lease or a node that restarted), input bytes (the task's distinct inputs), output bytes and the
stage's peak resident memory when the node sends it (`peak_rss_bytes` of `complete` and `fail`;
an older node sends none, an older server ignores it). A task the node refused to start is no
attempt and has no row. A lapsed attempt ends when its lease did, and a heartbeat that takes the
lapse back takes the row with it. A result reused from the cache uses nothing. The peak is that of
the stage's child process and what it starts; the OpenMVS container is outside it.

Removing a member turns its rows into sums by month, stage and outcome, under its name: attempts,
jobs (each counted once, with its first stage) and seconds. No job, task, node or byte count stays
in them. The emptied task rows keep their job ids.

| Method and path | Who | Body or query | Answer |
|---|---|---|---|
| `GET /usage` | any Studio | `from`, `to` (a date or a date and time, UTC unless it says; rows that started in [`from`, `to`)), `by`: one or more of `member`, `month`, `stage`, `node`, comma-separated (default `member`) | `{"from", "to", "by", "totals", "rows"}`; a row is `{"member_id", "member", "month"?, "stage"?, "node"?}` with `attempts`, `jobs`, `wall_s`, `input_bytes`, `output_bytes`, `peak_bytes` and `outcomes`, `totals` the same without the names. Rows are always per member. The owner's Studio gets everyone's, a member its own only, in the same shape |
| `GET`, `PUT /settings/queue` | owner's Studio | `{"window_hours": 1 to 720, "owner_hours": {"from": "HH:MM", "to": "HH:MM"} or null}` | The settings; 24 hours and none by default; `422` for hours that start and end at once |
| `GET`, `PUT /settings/scores` | owner's Studio | `{"on": true or false}` | Whether tasks are placed [by the nodes' speed](#which-node-runs-a-task); on by default, and off whatever is stored when the server is started with `--no-scores` |
| `GET`, `PUT /settings/late-results` | owner's Studio | `{"hours": 1 to 336}` | How long after a lapse [a late result is taken](#housekeeping-on-a-node); 24 by default; `422` outside the bounds |
| `GET /holdings?member_id=` | a Studio | | [What the server holds](#what-a-server-holds-and-how-it-is-removed) |
| `POST /holdings/delete` | a Studio | `{"member_id"?, "jobs"?, "shares"?, "older_than_days"?, "uploads"?, "everything"?, "confirm"?, "dry_run"?}` | `{"jobs", "shares", "uploads", "cancelled", "freed_bytes"}` |

**The queue** (RFC-0021 section 3). Which tasks a node can be given is decided first: the stage at
the server's version, a backend, the job's targets, the node's memory and
[where a task goes again](#where-a-task-goes-again). Of those, two rules hold tasks back: in the
owner's hours (the server's local time; a range may pass midnight) only the owner's tasks are
leased, and a member at its cap of running jobs gets no task of a further job. A running task is
never stopped by either. Then each member's oldest remaining task is compared, and the node takes
that of the member whose wall time in the window, divided by its weight, is the least; equal shares
go to the oldest task. A running attempt counts with the time it has had so far. With tasks of one
member only, the order is oldest first.

A member's `GET /jobs/{job_id}` and `GET /nodes` say where it stands with a count and no more.
A queued stage's `reason` is one of those below, and a queue entry of `GET /nodes` carries the
count as `standing`, or the holding reason as `reason` with an empty `can_run`.

| `reason` | When |
|---|---|
| `waiting: the owner's hours until <HH:MM>` | A member's task in the owner's hours |
| `waiting: your limit of <n> running jobs` (`the member's limit`, as the owner reads it) | The member's cap is reached and the task's job is not one of those running |
| `<n> tasks of other members ahead on <node>` | The node, of those that can take it, where the fewest tasks of others come first: one running there, and those the rule above would pick before it were each to last its stage's average |

#### Members' files on nodes

The lease answer carries `keep`: true for the owner's tasks, false for a member's. With false the
agent deletes what it fetched for the task once the result is in or given up, unless a task of the
owner's used the same blob (the agent marks those in `kept/` beside its cache). The task folder,
with what the stage wrote there, goes at the end of every task; of an owner's failed solve, its
[diagnosis part](#a-solve-that-fails) is first moved to `diagnosis/`. A member's is never kept. What
is to be deleted is listed in
`drop/` before the first fetch, so an agent killed in a task deletes it at its next start. The
first start of an agent with this rule empties the cache once, since a member's files may be in it.
An agent says it has the rule with `machine.drops_members_files` at registration; while a server
has members, `GET /nodes` gives the owner a `warning`
on a node without it (`"this node keeps members' files, so it takes no member's work: update it"`).
Such a node is given no member's task.

The datasheet's `provenance.made_by` is `{"server": {"name", "pin"}, "stages": [{"stage",
"node"}]}`: the server's name, the first 12 characters of its pin after `sha256/` (null without
TLS), and the node that made each stage. The coordinator adds it to the parameters in the lease
answer, so it is no part of the cache key.

#### Logins

Every token has a `login_id` (random, no part of the token or its hash), `created_at`, `last_used`
(noted at most once a minute), its client name, its role and its member. Schema 6 adds `login_id`
and `last_used`; the logins of an older database get an id and no last use. A login is a Studio's
when its role is `studio`, or when it is from before roles and has registered no agent; else a
node's.

| Method and path | Who | Body | Answer |
|---|---|---|---|
| `GET /logins` | owner's Studio | | `[{"login_id", "client_name", "role", "member_id", "created_at", "last_used", "current"}]`: the owner's Studios and the nodes; `current` marks the caller's own. A member's are not listed: `logins` of `GET /members` counts them |
| `DELETE /logins/{login_id}` | owner's Studio | | `{"removed": true}`, and the token answers `401` from then on; `409` for the caller's own, for the owner's last Studio login and for a node's (unpair the node); `404` for an unknown id and for a member's (remove the member) |
| `POST /logins/replace` | any Studio | `{"replaces": "<old token>"}` | `{"removed": true}`: ends another Studio login of the caller's member, proved by its token; `409` for any other token, with nothing removed |
| `GET /local/logins`, `DELETE /local/logins/{login_id}` | the server's own machine | | The same list as `{"folder", "logins", "members": [{"member_id", "name", "logins"}]}` with no `current`, and the same removal |

`POST /pair` takes `replaces` too. Five wrong codes from one address (an IPv6 /64) get that address
`429` until a new code; a hundred from all end the code. A wrong guess by someone else costs the
rightful user nothing, and a guesser has at most 100 tries in a million per code. Requests are
checked one at a time, so a code is spent once. A caller without a token has 30 s for its whole
body (`408`), and 16 such bodies are read at once (`503`); another caller's body may pause 60 s.

 A Studio's code replaces only a Studio login of the owner, and
answers any other token with `409` without spending the code. A node's code replaces the node's
earlier login, and never a Studio's, the owner's or a member's; the node's agents go with it to the
new token, so what the node was given stays its own. The old token is the only proof of that. An agent sends its old token only
when it was not pinned or pins the same key. A Studio linking an address it is linked to already sends its
old token in either way, unless the new link is plain where the old was encrypted, or pins another
key than the old one.

`recon server logins` asks the running server over loopback, and takes its answer only when it
serves the data folder the command means; with no such server it works on the database itself.

#### Server limits and checks

A `422` for a request the server or the Studio cannot read says where and what (`type`, `loc`,
`msg`) and never repeats the value sent.

Every route declares its caller with `caller(...)` (`server/access.py`): `public`, `owner` (the
server's own machine), `paired` (any token), `studio`, `admin` (a Studio of the server's owner) or
`node`. `Guard` checks the token and the
body's size before anything is parsed, and refuses a route that declares nothing (`403`).

| What | Cap (`server/config.py`) |
|---|---|
| A JSON body | 8 MiB |
| A job | 96 MiB |
| A blob that is an image | 200 MiB |
| Another blob from a `studio` token | 512 MiB |
| A blob from a node, or from a token from before roles | 16 GiB |
| A share's bundle | 200 MiB |
| Photographs listed by a job | 50,000 |

`recon server scrub` names the stored blobs that no longer hash to their name and exits `1` when it
finds any; with `--delete` it removes them, and the next job that needs one uploads it again.

**Attempts and restarts.** The server keeps each attempt at a task: node name, start, end and how
it ended.

| Ending | When |
|---|---|
| `done` | The result is in |
| `stopped answering` | The lease lapsed, and the node did not [go on with the task](#leases-and-heartbeats) |
| `restarted while running; if this repeats the node is short of memory for this stage` | A restarted node gave back the task it left, as retryable |
| `failed: <error>` | Any other failure the node reported |
| `refused it: <error>` | `not_this_node`; not counted as an attempt |

A `failed` or `refused it` ending is cut to 200 characters. `GET /jobs/{job_id}` returns a stage's
`attempts` (the number counted) and, for a queued or running task with an earlier ending other than
`done`, its history in `reason` (`attempt 3; before: node-a stopped answering, twice`), after the
[waiting reason](#why-a-task-waits) when there is one.

#### Where a task goes again

Nodes are told apart here by name. A node has died in a task when its attempt ended
`stopped answering` or `restarted while running`.

| After | The node is not given the task |
|---|---|
| It refused it | Until it registers again |
| It died in it once, and another node can take it | For 60 s (`RETRY_GRACE_S`) from that death |
| It died in it twice or more, and another node can take it | While such a node exists |
| It died in it, and no other node can take it | No wait: it may have it at once |
| It ran out of memory there (`StageMemoryError`) | Never again, but for the one tighter retry below |

A memory failure is a confirmed out-of-memory kill of a step, or the stage's own refusal before it
starts ([ADR-0020](ADR-0020-a-memory-failure-takes-evidence-and-a-roomier-node.md), which supersedes ADR-0019's retry rule). The node it happened on is not
given that task again.

- After a kill, the task goes to another node of the same system (`machine.os`) only if that node's
  allowance is at least 1.25 times the limit the killed step ran under, and more than the failed
  node's. While such a node is live, the roomiest one is preferred. 1.25 is a choice, not a
  measurement.
- A node of another system needs only the stage's own estimate: a Mac measures a stage by its
  physical footprint and Linux by its resident size
  ([ADR-0031](ADR-0031-a-memory-limit-binds-only-its-own-system.md)). A failure kept without a
  system, and a node that says none, go by the rule above.
- After the first kill, where no live node is roomier and the stage can plan tighter
  (`mesh/openmvs`), the task goes back to the same node once. The lease carries `tighter_plan`,
  which is not stored, and the task has no cache key, so the result is never reused as the asked
  one. The stage fills 0.70 of the limit in place of 0.85 (a choice, not a measurement).
- A second kill, on any node and under any plan, ends the task.
- A refusal before start spends no attempt and does not count toward the two. It excludes its node
  and every node whose allowance is below the need it states.
- A refusal by a stage that had already run spends its attempt and excludes the same nodes.
- A node with an unknown allowance is not roomier. Where the limit is not known (a failure from an
  older node), one other node may try, then the task ends.

A memory failure is also remembered by member and cache key for 14 days, in the server's `meta` table, without
the refusals before start ([ADR-0023](ADR-0023-a-failed-attempts-work-is-used-again.md)). A later
task with that key goes by the rules above: the node is not given it unchanged, a roomier live node
is preferred, the tighter plan is used where the stage plans tighter, and the earlier kills do not
count toward the two. A node's entries are cleared when it registers with a larger allowance.

Where no registered node may take such a task because of what is remembered, it fails, and its
error states the node, the memory it had, the date, and that a node with more memory or a pass from
scratch is the way forward; [what fails a job](#extras) is as for any failed stage. A registered node
that could take it and is off is still waited for. A job with `params.from_scratch` ignores what is
remembered, and `recon server cache --clear [--stage S]` forgets it.

With no eligible node the task fails at once and its error states the step, the limit it died under
and the allowance a node needs. Where an eligible node goes away before it takes the task, the task
goes by these rules as if that node were not there, or waits and says so.

A stage that can reduce its own size (`mesh/openmvs`) is leased by the least it can be made with. A
node that would reduce it is not given it while another, live and able to take it, has the memory
for the asked size. The asked size is the node's (`memory.dense_sizes`, which the node's run and the
server's estimate both call): from photographs alone OpenMVS is capped at the working long side,
beside depth at its own 2,560 px, so the two differ above a working size of 5,120 px. The least size
is the same under either cap, so the Studio's check before a pass does not turn on it.

Another node can take a task when it has died in it fewer than twice, is not paused, was seen
within 180 s, offers the stage at the server's version with one of its backends, is targeted if the
job targets the stage, has the memory, and has not refused the task since it registered. Being busy
does not rule it out. A death counts toward the three attempts, so a task whose third attempt ends
in one fails its job.

#### Which node runs a task

ADR-0008. Of the nodes the rules above allow, a node that asks is given the oldest task of the
member whose turn it is, unless another node would finish that task clearly sooner; then the asker
gets the next task it is the right node for, or `204`.

| Part | Rule |
|---|---|
| Rate | Per machine (`machine.host`, else the node's name) and stage: the median over its last 8 `done` rows of `usage`, after a fixed overhead per stage; per photograph, and for `sfm/colmap` per photograph times the long side squared. Without a row of its own, the other machines' rates scaled by cores and CUDA; without any row for the stage, no comparison |
| Finish | When the node is free (now; for a busy one, what is left of its predicted run; unpredicted, or more than 30 s past it, when its lease ends) plus its predicted run |
| Clearly sooner | Earlier by more than 15% and more than 60 s |
| Waited for | A node that is not paused, takes the task by every rule for an asker, and either holds a live lease or asked within 10 s; free within what is left of the hold |
| Hold | 30 s at most from the first time any node was told to leave the task (`tasks.held_since`), cleared at the lease |
| Marked down | Within the last hour the machine had a node fault and no `done` since: `lapsed`, `memory`, or `failed` with `FileNotFoundError`, `ModuleNotFoundError`, `ImportError`, `MemoryError` or a full disk. Predicted times are multiplied by 2, falling to 1 over the hour |
| Memory | While a task waits that only the asker can run, a smaller one is left to a node free within the hold |

`assigned_because` of a stage in `GET /jobs/{job_id}` is what the latest attempt recorded:
`fastest free node for this step`, `only node that can run it`, `held 18 s for x3`,
`x3 did not take it within 30 s`, `first to ask: no history yet`, `first to ask: scoring is off`,
or `free now; no other node would finish it clearly sooner`. A task kept to a named node says
`chosen for this pass`.

#### A job that names a node

[ADR-0059](ADR-0059-a-pass-may-name-its-render-node.md). `params.node` of `POST /jobs` is a node's
`key` from `GET /nodes`: its `machine.node_id`, else its host name, else its name. A server with
this lists `job_node` in `features`.

| Part | Rule |
|---|---|
| Refused (`409`) | No node has the key; for a member, none of its pairings has the role `node` and drops members' files |
| Own stages | Decided when the job is made: offered at the server's version, a backend, within `targets`, memory for the asked parameters. Their tasks carry `tasks.named` and only that node is given them |
| Other stages | Placed as without a name; the stage's `note` says `<name> cannot make this step, so another computer does` |
| Waiting | A stage `waiting for a node` with `waiting for <name>: ...` (removed, paused, offline, resting, busy, cannot as it is now, refused), and `waits_for_node`; the job has `node: {"name", "waiting"}` while it is queued or running |
| Matching | Guided where the named node could do it, off or not; it is not lowered while the node is waited for |
| Let go | While an attempt is left: after a memory failure that bars the node while another could take the task, and after a stage failure that is not the input's, the task's name is cleared and its `note` says why |
| A node that first says its own id | What unfinished jobs named by its host name goes to the id: `tasks.named` of queued and leased tasks and the job's node. The Studio finds a remembered host name the same way |
| `POST /jobs/{job_id}/automatic` | Clears the name of every unfinished task and of the job; `409` for a job that names none |

#### When a node or the server fails

| Event | What happens |
|---|---|
| A stage fails | The server classes the error (`server/faults.py`): an input's fails the job at once; the node's (disk, missing tool, container daemon, GPU driver) or an unknown one gets one other node, and the job fails when that fails too. A lone node's own fault says that no other node can run the step |
| Failures in 3 jobs, none finishing between | The machine is marked down |
| A node's disk is too full for a task | It refuses before fetching; the refusal is forgotten after 10 minutes. A `TransferError` sends the retry elsewhere first |
| The server has no room for a task's results | The task is not leased, and says why |
| A result the server will not take yet | The node keeps it under `results/` for its `keep_results_h` (24 hours unless set otherwise), over restarts, and offers it again. `POST /tasks/{task_id}/claim` `{"agent_id"}` takes the task back: `200`, `409` while another node holds it, `410` when nobody wants it. No attempt is counted |
| The server restarts, or its clock jumps | Every lease starts again at its full length |
| A node is stopped | It hands its task back: no attempt, no mark |
| A stage finds its tool gone (`ToolMissingError`) | The node hands the task back as one it would not start (no attempt), probes its tools and registers what it can still run. It also probes every 10 minutes while idle |
| A node is updated while it has work | The installer writes `agent.drain` beside `agent.toml`, which has the agent take no more work, and waits, at most 6 hours, while `recon agent busy` exits `3`: a task runs, a lease request is unanswered (`recce-leasing-<pid>`, written before the request and before the marker is read again) or a result under `results/` is not sent yet. `--now` installs at once: a running task starts over, and a kept result is offered after the new pairing. The marker is removed however the installer ends, and the agent removes one older than 6 hours. An agent from before the marker goes on taking work, so with a queue the installer gets in only between two tasks; one from before the lease flag is given 2 seconds to make its task's folder |

A stored result is found by its cache key and served only when every blob of it is there. A lesser
one is served only while no live node can do better
([ADR-0023](ADR-0023-a-failed-attempts-work-is-used-again.md)): a dense mesh whose statistics say it
was reduced, while no live node has the memory for the asked size and more than the node that
reduced it; an unguided camera solve that the server chose, while no reachable node can match guided.
The task's note says when one is reused. A guided solve is served whatever the server's choice. A
result made from a reduced input is itself marked reduced; no stage makes one from the dense mesh
today. A result's `produced_by` holds the node, its build, the stage's version, its memory allowance
and, for `sfm/colmap`, the matching.

A node keeps one row in `agents`, however often it registers. `owner.key` in the data folder
(mode 600) is sent as `X-Recce-Owner` for a pairing code of either role and for `/local/logins`;
being on the server's machine is not enough. A Studio on that machine, run by the same user, reads
it from the server's data folder.

The server decides `guided` of an `sfm/colmap` task that names none: `required` when a paired
node that may run it, has the memory guided matching needs and is reachable (not paused, heard
from within 180 s), else `off`, and the stage of `GET /jobs/{job_id}` then carries a `note`. While
the task is queued, one that no reachable node has been able to take for 5 minutes
(`--guided-wait-s`) becomes `off`, with its need and cache key. A stored guided solve is taken
before the choice is applied, and an unguided one too for a job with `keep_cameras`
([ADR-0033](ADR-0033-a-pass-may-make-only-cameras.md)); the choice is part of the cache key. A job's `params` may name `port`,
`lens` and `guided`; a named `guided` is never changed, and the waiting reason names the nodes. `POST /pair/reserve` `{"code"}` keeps a node's code until an
hour after it was made. `DELETE /jobs/{job_id}` (the job's member or the server's owner) answers
`{"job_id", "freed_bytes"}`. A lease answer carries `input_sizes`, `resume_key` (the task's cache key without the tighter plan,
under which a node keeps finished steps) and, for a pass from scratch, `from_scratch`. `recon server backup` copies the
database, keys and certificate. `server.log` is rotated at 10 MB and holds no token, code, share id
or path.

#### Housekeeping on a node

A node says what it holds in its ordinary polls: `holds` on `POST /tasks/lease` and on a heartbeat,
`{"cache_bytes", "cache_cap_bytes", "cache_entries", "results", "results_bytes",
"results_oldest_s", "leftover_tasks", "disk_free_bytes", "running", "limits": {"keep_results_h",
"cache_max_gb", "cache_max_days", "memory_gb", "threads"}, "diagnosis", "diagnosis_bytes",
"resume", "resume_bytes"}`, measured at most every 5 minutes and after a command; the last four count
the folders kept of failed solves and of [finished steps](#steps-kept-for-a-retry), and are null from
a node that does not say (the last two count the kept matching databases too). The server keeps the latest and `GET /nodes` gives it to the owner's Studio with
`age_s`, `takes_commands`, `commands` and, where the node keeps results longer than the server takes
them, `keep_note`. A member sees none of these.

A command is one of `clear_cache`, `reset` and `set_limits`. It carries no path. It waits in the
database until the node's next poll: a lease request is then answered `200 {"commands": [{"id",
"kind", "params"}]}` instead of a task, paused node or not; a heartbeat answer carries only
`clear_cache`. The node says `outcomes` `[{"id", "ok", "freed_bytes"?, "reason"?}]` in a later
poll. At most 5 commands wait per node; the last 5 outcomes are kept; one not fetched in 7 days is
ended as not run. Only a build that registers `machine.housekeeping` is sent any.

- `clear_cache` removes every cached input no running task holds.
- `reset` also removes task folders no agent is in, what [failed solves](#a-solve-that-fails)
  left in `diagnosis/`, the steps and matching databases kept in `resume/`, and results the server will never take. A
  result it can still take is offered first and kept when it cannot be handed in. It waits for the
  running task, unless sent with `stop_task`, which cancels that task's job first.
- `set_limits` writes `keep_results_h` (1 to 336), `cache_max_gb` (0 to the room on the node's
  disk) and `cache_max_days` (0 for none, else 1 to 90) to the node's `agent.toml`, checked by the
  server and again by the node. Memory and threads stay install-time settings: the service file
  caps them too.

A node deletes only inside its data folder, never follows a symbolic link, and refuses a command
when its `blobs/`, `results/` or `kept/` leads outside that folder. A `diagnosis/` that leads
outside it is left alone, and `reset` then reports a failure.

#### What a server holds and how it is removed

`GET /holdings` answers from the database: `{"member_id", "jobs": [{"job_id", "state",
"created_at", "ended_at", "input_bytes", "output_bytes", "only_bytes", "photos", "project"}], "shares":
[{"handle", "share_id"?, "bytes", "kind", "views", "reach", "created_at", "expires_at"}],
"uploads": {"count", "bytes", "oldest_s"}, "bytes", "disk_free_bytes", "deletions", "members"?}`.
`project` is the label the Studio sent with the job (`POST /jobs` `project` `{"id", "name"?}`), and
only its own member is told it. A Studio sends the name only to a server that answers its
`GET /members/me` with the role `owner`, and an empty one to any other; an empty name is not stored
([ADR-0012](ADR-0012-a-projects-name-goes-only-to-a-server-the-studio-owns.md)). The server's owner also gets `members` (totals) and may name one
with `member_id`: its jobs without `project`, its shares by `handle` alone unless the member lets
the owner open results, since a share's id is its link.

`POST /holdings/delete` ends the named jobs (running ones cancelled first), jobs finished more than
`older_than_days` ago, share links, and with `uploads` what was sent and no job names; `everything`
(with `confirm: "everything"`) is all of the member's. `dry_run` only counts. A blob goes when no
remaining job of the member names it, and its file when no grant and no job of anyone does. Rows
are committed before files are removed, so a stop in between leaves at worst a file the collector
takes. A job request whose input was removed meanwhile is refused (`409`). A node still at a
deleted job is told it is gone, and its result is not taken. The last 200 removals are kept (who,
whose, what, how many, bytes); a member sees those of its own data.

#### A stage runs in a child process

An agent runs a stage's function in a child process of its own (`recon.stages.child`,
RFC-0022 section 8), in a process group of its own, without the agent's token in its environment.
The agent watches it and reports what ended it:

| The child | The agent reports |
|---|---|
| Holds more resident memory than the node has for it | `StageMemoryError: the stage used X GB and may use Y GB here: it was stopped`, with `retryable` and `not_this_node` |
| Is killed by the system (`SIGKILL`), and its cgroup counted an `oom_kill` | `StageMemoryError: the system killed the stage (SIGKILL): it ran out of memory`, the same way |
| Has a container Docker says was killed for memory (`State.OOMKilled`), or a program killed (-9 or 137) with an `oom_kill` counted | `StageMemoryError: the system killed <program> (exit N): it ran out of memory`, the same way |
| Is killed, or has a program or container killed, with no such evidence | `StageKilledError: ...` (`killed from outside`, or `the cause is not known`), `retryable` only: [the same node may try again](ADR-0020-a-memory-failure-takes-evidence-and-a-roomier-node.md) |
| Raises `StageMemoryError` or `MemoryError` (`sfm/colmap` when one extraction thread does not fit) | The same way |
| Runs past the stage's time limit | `StageTimeoutError: the stage ran past its limit of N s and was stopped`; not retried |
| Raises | `<Type>: <message>` as the stage raised it |
| Ends by another signal, or without a result that reads | `the stage process crashed with SIG...`, or `...ended with code N and no usable result: ...` |

Memory is the resident memory of the child and everything it started, summed, read every 0.5 s
from `/proc` on Linux and from `ps` on macOS. The limit is the node's memory less what the agent
itself holds; on Linux it is 0.85 of the node's memory less the agent's, which is under the
service's `MemoryHigh`, and the stage is allowed no more than what ends below it when 0.85 of it is
filled. The OpenMVS container is outside this sum and keeps Docker's own cap, which
is always set: what the agent allows the stage (the owner's cap), and never more than the machine's
memory less 2 GB or a tenth of it, less the stage's own peak. The
container's memory is looked at while it runs (its cgroup's `memory.peak`, else `docker stats`) and
added to the `peak_rss_bytes` the node reports; where neither reads, nothing is added. A container
runs without `--rm`: when it ends it is asked why, then removed, also after an error or a
cancellation. A step of OpenMVS that fails or is killed is named in the error. The
time limits are 6 hours for a stage, 12 for `mesh/openmvs` and `splat/brush`, 24 for `sfm/colmap`.
A stop (a lost lease, a cancelled job) or a time limit asks a child with programs running to stop
and kills it and what it started after 20 s; a memory stop kills at once. The agent removes the
containers a killed child had started, and an agent that starts again removes those of the task it
died in. A child whose agent is gone ends itself. The systemd unit
sets `OOMPolicy=continue` and the child raises its own `oom_score_adj`, so out of memory the kernel
takes the stage and the agent stays up to report it.

This bounds what a stage can use. It is no sandbox: the child runs as the agent's user.
`mesh/tsdf`, `mesh/textured`, `sfm/colmap`, `datasheet/full` run in that child process alone, and
so do `splat/brush` (the Brush program beside it) and `mesh/openmvs` where OpenMVS is installed on
the node itself: a member's photographs that broke one of their decoders would act as the agent's
user, with the network. Only `mesh/openmvs` from the container image is confined: no network, no
capabilities, no new privileges, and the model mounted read-only but for its own `mvs/` folder. On
Windows there is no memory limit and a stop ends the child alone.

#### Why a task waits

A queued stage that no live, unpaused node can take has the state `waiting for a node` and one of
these as its `reason`, the first that applies. The queue of `GET /nodes` carries the same text.

| `reason` | When |
|---|---|
| `waiting: no paired node offers <stage>` | No paired node registers the stage |
| `waiting: every node with <stage> is offline or paused (<names>)` | None of those is both live and unpaused |
| `waiting: no node has <stage> at version <v>; <name> has version <w>` or `<name> sends no version (an older agent)`, per node | All of those are at another version |
| `waiting: the job aims <stage> at other nodes than <names>` | The job's targets leave none |
| `waiting: <stage> needs a backend that <names> lacks` | No backend in common |
| `waiting: no node has <n> GB for <stage>; <name> has <m>`, per node | Memory, for `datasheet/full`, whose need is fixed |
| `waiting: <stage> needs <n> GB for <p> photographs at <s> px; <name> allows <m> GB`, per node; without `at <s> px` when the size is unknown | Memory, for every other stage |
| `waiting: <name> refused <stage>: <why>`, per node | Every node with room has refused the task |
| `waiting: the nodes here must be updated before they take members' work` | A member's task, and every node that could run it keeps members' files |

A node passed over because it died in the task adds no waiting reason: the stage stays `queued` and
its history says what happened.

The server also answers these routes (from `src/recon/server/app.py`), besides the agent build
under `/install/` (RFC-0020):

| Method and path | Body | Answer |
|---|---|---|
| `GET /health` | | `{"ok": true, "name": "...", "version", "protocol", "features", "scheme": "https" or "http", "fingerprint": "sha256/<base64>" or null}`; no token |
| `POST /pairing/start` | `{"role"?: "studio" or "node"}` | Only from the server's own machine, and not [through a proxy](#tls-and-the-pin) (`403` otherwise): `{"code": "6 digits", "expires_in_s": 300, "fingerprint", "scheme", "role"}` |
| `POST /pair` | `{"code": "...", "client_name": "...", "replaces"?: "<old token>"}` | `{"token", "server_name", "fingerprint", "scheme", "role", "protocol"}`; single use; a wrong code is `403`, and wrong codes [are counted](#logins); `replaces` ends the old pairing and keeps its pause |

The share gateway is a separate process: `GET /s/{share_id}/` serves the gateway's own viewer
page (a three.js viewer of the mesh and the About card); it reads only its own bundle directory.

### contracts/share-gateway

The server mounts the share gateway at `/s/` on its own port and certificate (ADR-0009);
`recon share` runs it apart. `GET /s/{share_id}/` serves the gateway's own viewer
page (a three.js viewer of the mesh and the About card); it reads only its own bundle directory. An
expired share answers `410` with a short page. A protected share answers `401` with a password
form until `POST /s/{share_id}/` (form field `password`) succeeds with `303` and a one-hour signed
cookie scoped to `/s/{share_id}/`; five wrong passwords per share in five minutes answer `429`. The
gateway counts each served index page in `.views/` beside the bundles; settings live in `.meta/`.
The password form's body is read up to 4 KiB (`413` beyond), and no page may be framed.

The viewer page loads nothing from another origin. Its script, its style and three.js (the copy
that `scripts/vendor_three.py` takes from the Studio's installed version) are the gateway's own
files, served under `/s/_viewer/<digest>/` without a password; the digest is of their content, so
they are cached as immutable. The page's policy allows the gateway's files and one inline import
map, named by hash. `connect-src` includes `blob:`, through which three.js reads a texture held
inside a GLB. `GET /s/{share_id}` answers `308` to the address with the slash, keeping the query;
an unknown or expired share answers `404` or `410` as it does with the slash.

A link starts with the address set by `--public-url` or `PUT /settings/public-url`, else with the
address the server was asked at; `POST /shares` answers `409` when neither is an address, and adds
`reach` (`computer`, `network`, `public`) and `reach_words`.

The gateway holds what a stranger can make it do, in memory, so a restart starts afresh:

- An address counts 10 opens of a share in an hour; later ones are served and not counted. An IPv6
  address counts by its /64, and an IPv4-mapped one as that IPv4 address. The table holds 10,000 pairs of share and address, and while it is full
  a new pair is served and not counted. Behind a reverse proxy that does not pass the client's
  address on, all viewers are one address. `X-Forwarded-For` is believed from this machine only;
  a proxy on another host or container is named with `--forwarded-allow-ips` on `recon share` or
  `recon server` (uvicorn's option: addresses or networks, comma-separated). `*` believes anyone,
  and lets every client choose the address it is counted by.
- Two passwords are checked at once. A third answers `429` with `Retry-After` and is not a wrong
  password.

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
    archs: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()
    memory_base_gb: float = 0.5
    memory_per_photo_gb: float = 0.0
    memory: Callable[[int, int, Mapping], float] | None = None  # photos, long side, params
    outputs: tuple[str, ...] = ()  # all of these
    optional: tuple[str, ...] = ()  # any of these, nothing else
    params: Mapping[str, Param] = field(default_factory=dict)  # type and range
    keeps: str = ""  # the folder, in the task's, of steps a retry need not run again
```

The build plan placed this interface in `src/recon/agent/stages.py` and typed `Stage` as the
callable; the code puts the registry in `src/recon/stages/` and `Stage` is the record above.
`STAGES` is imported by both the server (placement, cache keys, checks of parameters and outputs)
and the agent (execution).

| Stage | Version | Backends | Tool | Outputs (optional in brackets) | Parameters a job may set |
|---|---|---|---|---|---|
| `mesh/tsdf` | 4 | cpu, cuda, mps, rocm | Open3D | `mesh_ply`, `mesh_glb` | `poses` (`prior`, `preview`), `min_confidence` 0 to 2, `voxel_length` 0.004 to 1, `sdf_trunc` 0.004 to 1 (at most 50 voxels), `depth_trunc` 0.1 to 50, `min_weight` 0 to 1000 |
| `mesh/textured` | 2 | cpu, cuda, mps, rocm | Open3D | `texture_stats`, (`mesh_textured_glb`) | `poses`, `min_confidence`, `target_faces` 0 to 5,000,000, `image_scale` 0.05 to 1 |
| `sfm/colmap` | 29 | cpu, cuda, mps | pycolmap | `sfm_tar`, `sfm_stats`, `sfm_cameras`, (`rough_ply`) | `poses`, `features` 100 to 50,000, `camera_model` (COLMAP's names), `match_minutes` 1 to 720, `sift` (`standard`, `thorough`), `port` (`flat`, `dome`, `unknown`), `lens` (`auto`, `normal`, `fisheye`; `wide` means `fisheye`); `guided` (`required`, `off`) is the server's. It also takes the input `positions` |
| `mesh/openmvs` | 8 | cpu, cuda | OpenMVS | `mesh_dense_glb`, (`points_ply`, `mesh_dense_stats`) | `resolution_level` 0 to 6, `max_resolution` 64 to 16,384, `crop_to_subject` (`off`, `on`); `tighter_plan` is the server's |
| `splat/brush` | 3 | mps, cuda | Brush | `splat_ply`, (`splat_stats`) | `splat_resolution` 640 to 4096, `splat_steps` 1000 to 100,000 |
| `datasheet/full` | 30 | cpu, cuda, mps, rocm | | `datasheet` | None: `job_id`, `counts`, `fusion`, `workflow`, `dense_params` and `made_by` are written by the coordinator |

`splat_resolution` defaults to 1920 px, never above the photographs' long side, and `splat_steps` to
15,000; `resolution_level` defaults to 1 (densify at half size).

**What the datasheet states of a model from photographs**
([ADR-0010](ADR-0010-refuse-or-say-what-photographs-do-not-determine.md), its focal-length rule
as [ADR-0014](ADR-0014-the-focal-length-test-leaves-out-points-behind-a-camera.md) and
[ADR-0015](ADR-0015-a-collapsed-refit-is-not-a-measurement.md) have it):

- `outcome`: `state` (`partial` or `complete`), `poor` and `reasons`
  ([the outcome of a pass](#the-outcome-of-a-pass)).
- `sfm.cameras`: each camera's `model`, `params`, `width` and `height` as solved, and `centre`: what
  became of its principal point
  ([ADR-0041](ADR-0041-the-principal-point-is-found-where-the-photographs-tell-it.md)). `refined`
  says whether it was found from the photographs, or left in the middle for `why` (`behind a
  housing's port`, `fisheye`, `focal length not determined`, `few photographs`, `not told`, `moved
  too far`, `the adjustment failed`). `std` and `shift`, where it was tried, are its standard
  deviation and how far it moved, both shares of the photograph's long side. A pass at version 25
  or older holds every centre in the middle and states neither the size nor `centre`. A camera
  mapped as `SIMPLE_RADIAL` also has `lens_upgrade`
  ([ADR-0057](ADR-0057-a-camera-is-not-held-to-one-radial-term-it-does-not-have.md)): `upgraded` (its `model` then reads
  `OPENCV`), `why` where not (the reasons of `centre`, `centre` followed by one of them, `few
  photographs of this camera`, `not told`, `distortion folds`, `error did not fall`) and `std`.
- `focal`: `state` (`determined`, `from-prior`, `undetermined`), `pixels` and `prior_pixels` of the
  camera with most photographs, `relative_uncertainty` (null where the covariance is singular),
  `error_rise` (null where no re-fit is sound, and the state is then not `determined`),
  `refits_failed` (how many of the two held values give no sound rise: 0, 1 or 2),
  `points_left_out` (points with an error longer than the picture's long side, as behind a camera,
  which the test's comparisons leave out; a re-fit that loses more than 5% of the points is not
  used or counted), `parallel_views`, and `port` under
  water. Under an underwater workflow with no
  `port`, `from-prior` reads `undetermined`: the file's focal length is the in-air one. With
  `refits_failed` 2 the limit and the `outcome` reason say that the test could not be completed.
- `scale.statement`: from markers, "Sized from N printed markers, assuming the sheet was printed at
  100% and lies flat; they agree within X%". Where the mesh is ten times the marker length or more
  (the bar, or a marker's side) it adds how large 1 mm of error on the sheet is across the model
  and asks for a long distance to be measured. With an undetermined focal length it adds that lengths
  along the surface may hold and heights and depths do not. `scale.markers` may carry `dropped`.
  Markers that do not agree leave the state `arbitrary`, with `sfm.marker_check` and a limit that
  names them.
- `limits` say: photographs not in the model and pieces that do not connect; photographs taken from
  one spot; an undetermined or file-given focal length; refraction under water; what straightening a
  wide lens cost; a fisheye model chosen by the camera maker's name, which may be wrong; video's
  rolling shutter and a video that names no camera; that up is estimated
  from how the camera was held (no figure: `sfm.upright.confidence` is a label of the method, not
  a probability, and no surface shows it); a near-straight phone path; guided matching left out;
  and, unless markers gave the size, that no accuracy was checked (the preview's datasheet says it
  too).
- With usable GPS ([ADR-0013](ADR-0013-gps-in-photographs-gives-size-up-and-place.md)):
  `scale.state` `metric-from-priors`, a statement that names the GPS in the photographs' files,
  how far the positions and the model typically differ (`residual_m`) over `extent_m`, and that
  the size's error is not known until a distance is measured (`uncertainty_rel` is in no text), and `scale.gps` (repeated as `sfm.gps`): `usable`, `placed`, `with_gps`,
  `used`, `left_out`, `extent_m`, `residual_m` (`horizontal` and `vertical`, each `median` and
  `max`), `uncertainty_rel`, `up_applied`, `statement`, `offset_m` where up is applied, and
  `over_markers` where printed markers gave the size (the state stays `scaled-by-markers`). The
  Studio writes `frame.georeference` (`datum` `WGS84`, `axes` `east-north-up`, `origin` with
  `latitude`, `longitude` and `altitude_m`, `note`) from `offset_m` and the origin it kept. A
  nearly straight flight has a size and no georeference. Unusable GPS leaves the model as it was:
  `scale.gps` has `usable` false, and its `statement` is in `limits`. Where one height a flight
  was used ([ADR-0055](ADR-0055-one-gps-height-per-flight.md)), `scale.gps` also has `flights`
  (`count`, `offsets_m` from the first judged flight, `jump_m`, `sideways_m`, `not_judged` and,
  within it, `untimed`), the statement says the jump, and so does the georeference's `note`. Over
  1 m apart sideways it says that too
  ([ADR-0058](ADR-0058-a-flights-own-is-its-height-and-a-small-drift-sideways.md)).
- With precise positions ([ADR-0061](ADR-0061-precise-gps-enters-the-camera-solve.md)),
  `sfm_stats.positions`: `precise`, `placed`, `applied`, `statement` (in `limits`); where a trial
  was made `focal_held` (true for a `from-prior` focal length), `checked`, `before_m`, `after_m`; `why` where not applied; `used` and
  `left_out` where applied; `height_m` where applied or agreeing, straight down from one height, in
  a model in metres. `scale.gps` then has `precise` true and, after a correction, `checked`, with
  `residual_m` and `uncertainty_rel` measured at those held-back positions. The Studio adds a limit
  naming the files in `positions.left_out`. `sfm_stats.bend_risk` is true for a flight straight down from one height with no
  precise GPS in its solve, and `limits` says it may be bent.
- `mesh` is absent from a pass that made no mesh. `provenance` carries `matching` and `versions`.

A set with no baseline fails the stage with a sentence for the person. A phone's path that is near
straight (sideways spread under 5% of its length) takes the model's turn from the cameras'
orientations; `sfm_stats.frame_from` says which.

**Under water.** `port` says the camera was in a housing. The file's in-air focal length starts at
1.33 times for `flat`, unchanged for `dome`, and 1.15 times for `unknown`, which COLMAP is told is
no prior for a lens that is not a fisheye. A fisheye model keeps its prior behind any port:
COLMAP marks every pair of a fisheye without a focal length degenerate. An unsure focal length is
not among those the focal test may hold. Refraction itself is not modelled (RFC-0009).

**Which camera model.** A job's `camera_model` decides where one is named. Else a lens whose name
says fisheye is one, and a GoPro, a DJI Osmo Action or an Insta360 is taken for one by its maker's
name, a guess the stats and the datasheet state. A short focal length does not make a lens a
fisheye. The param `lens` overrules both rules: `normal` makes no camera of the set a fisheye,
`fisheye` makes every one a fisheye (`wide`, from stored jobs and older Studios, means the same).
Under `auto` with no `camera_model`, photographs whose files say nothing start with the lens model
and focal length of a known camera of their pixel size, as a camera of their own, with `chosen_by`
`same size as a known camera` and `same_size_as`; the borrowed focal length is not given to COLMAP
as a prior
([ADR-0057](ADR-0057-a-camera-is-not-held-to-one-radial-term-it-does-not-have.md)).

**Placing again with the other type** ([ADR-0018](ADR-0018-a-guessed-fisheye-is-placed-again-as-a-normal-lens.md)).
Under `auto`, where placing gives no model or a handful, or the largest model holds under 65% of the
photographs ([ADR-0056](ADR-0056-a-poor-pass-tries-the-other-lens-type.md)), the lens type that was
guessed is tried as the other, at most once a pass. Cameras that are fisheyes by their maker's name alone become normal
lenses. Else cameras whose file states neither a focal length nor a 35 mm equivalent, and whose
lens name decided nothing, become fisheyes. A camera with a stated focal length stays normal. The
matches already made are verified again and the cameras are placed again, on a copy of the database
that takes its place where this is kept: a type that places over one that does not, else the more
photographs in the largest model, within 2% of the photographs the smaller mean reprojection error,
else the first. Features and descriptors are not matched a second time, and
the second verification is not guided. The stats then carry `lens` (`tried` in the order tried,
`solved_as`, `first_chosen_by`: `camera maker`, `live preview`, or null for a file that says
nothing; where the
first placed a poor pass, also `first_placed` and `placed`, or `kept_first` true with `solved_as` the
first type, `first_placed` and `second_placed`), each changed
camera of a kept second has `chosen_by` `second try`, and the datasheet says so. Where both fail, the error says both
were tried, and `diagnosis.json` holds the counts of both (`candidates`); the kept database is the
first's.

**Placing twice** ([ADR-0060](ADR-0060-the-cameras-are-placed-twice-and-a-third-time-where-the-two-differ.md)).
From photographs alone the cameras are placed twice from one database, each another way; where the
two agree the first stands, as it does where the second placed another piece of the set (`pieces`),
else a third is placed and the share of verified matches within 1 px of
the cameras' epipolar lines chooses. A first placing of over an hour is not repeated. The stats carry
`placing`: `tries` (1 to 3), `state` (`agreed`, `pieces`, `close`, `chosen`, `unconfirmed`, `once`), `kept` (1 to 3),
`apart` (for each pair compared, `between`, `photographs`, `largest_share` of the extent and
`degrees`), `moved` (the photographs apart within what two placings may differ by), `placed` and
`explained` where it went to three, and `seconds` with `once`. The datasheet has a sentence for
`chosen`, `unconfirmed` and `once`.

**What the preview found** ([ADR-0021](ADR-0021-the-preview-is-evidence-for-the-full-pass.md)).
`sfm/colmap` reads as its input `preview` a small document, the job's `solve`: `working`, the
preview's posed `cameras` where the solve takes them (`poses` `preview` on a capture with depth),
and `evidence`: `placed` (the photographs of the preview's largest model), `photos` (those it was
given), `placed_photos` (`<run>/<id>` of those in any of its models of more than 5), `model` and `focal_share` (the median solved focal length over the long side). A stored
`preview.json` that says no `lens` has its `model` read from the preview's `database.db`, and no
`focal_share` ([ADR-0026](ADR-0026-a-pass-says-when-no-preview-evidence-went.md)). No preview, one
still being rebuilt, one that placed nothing or one whose model cannot be read gives no evidence;
the document then has `preview`, `{"sent": false, "why": ...}`, which the stats repeat and the
datasheet cites for a fisheye kept on its maker's name alone. Under `auto`, cameras that are
fisheyes by their maker's name alone are tried as normal lenses first, each camera where at least
65% and more than 5 of its photographs are in `placed_photos`
([ADR-0056](ADR-0056-a-poor-pass-tries-the-other-lens-type.md)); from a document without it,
all of them together where `placed`, less the photographs of every other camera, is at least 65% of
theirs and more than 5; `chosen_by` is then
`live preview`, and the fisheye is the second candidate. The evidence changes nothing else, and no
focal length is held at it. The stats carry `preview` (the evidence, with `in_pieces`, the
number of `placed_photos`, in their place, and `order_changed` naming the camera), and `warning` says so when the pass places under half of `placed`. The job's `preview`,
the whole snapshot, goes to the fusion, the texture and the datasheet. A job with no `solve` gives
the solve the snapshot.

**What a file says of its camera** (`recon.lens`). The lens type rule and the focal length from a
file are shared by the import's calibration, the preview and the full pass. A 35 mm equivalent is
read over the 36 x 24 mm diagonal against the maker's whole frame (4:3 for Apple). The import takes
a focal plane resolution before the equivalent, and scales it to a resized file; the full pass takes
the equivalent first, and refuses a resized file's focal plane. The preview starts every picture as
`SIMPLE_RADIAL`.

**Which photographs share a camera** (a set without poses). Those of one make, model, lens, focal
length and picture size, and of one body where the files give its serial number. A working copy
carries the body as a short hash of the serial number, never the number, to the server and the
nodes. The hash is a grouping key and not anonymity: trying serial numbers finds the one behind it.
The hash is not in the datasheet, a share or the agent view. Where one make and model has two or
more bodies, each camera in the stats' `cameras` says which, as `"body": "1 of 2"`. Where only one
body is named, the files without a number are its too; where several are, such files form a camera
of their own. Without a serial number in any file (video frames, files that keep it only in maker
notes) two cameras of one model share one lens: the source folder does not reach the node.

**Which photographs are matched** (`recon.sfm_pairs`, a set without poses). Every pair while the
estimate, at 8 threads on every node, (0.15 thread-seconds a pair at 8,000 features, each added thread worth half) fits
`match_minutes` (30), and never above 200,000 pairs. Beyond that, each photograph with its
neighbours in capture order and with the 40 most similar by a vocabulary tree built from the set's
own SIFT descriptors: nothing is shipped or fetched. Matching is guided (a second search along each
pair's geometry) on as many threads as its memory allows (the other steps keep the node's), 17 bytes times the two photographs'
keypoint counts a thread; a node that cannot hold one matches unguided, says so in `sfm_stats` and in
the datasheet's `limits`. With the param `guided` `required` the task's need covers one guided
thread and a node that cannot hold it gives the task back. Capture time comes from the working copies,
which carry EXIF's `DateTimeOriginal`. After mapping, a second round continues the largest model
with [relaxed registration](#why-a-photograph-is-not-placed). `sfm_stats` lists the pieces (`models`), the photographs outside the
largest with why (`unplaced`), what each photograph shows (`measures`) and the pass's
[`outcome`](#the-outcome-of-a-pass). Each of its `cameras` carries `chosen_by`, what chose the
camera model: `camera maker`, `lens name`, `lens setting`, `camera model setting`, `second try`,
or null. A job
may set `match_minutes`.

#### The outcome of a pass

`recon.pass_outcome` judges a pass by what its stats already hold: the share of its photographs in
the model it delivers, how many models they fell into, and the focal state.

| State | When | What follows |
|---|---|---|
| `failed` | A solve from the photographs alone with no model, or with a handful of them (under 10% placed, or at most 5 and under half) | The stage raises; the job fails and nothing downstream is built. No `outcome` is recorded |
| `partial` | Under 95% placed, or the photographs fell into more than one model, or the focal state is `undetermined` or `from-prior` | The pass goes on and builds its products, with a `warning` |
| `complete` | 95% or more, in one model, with a `determined` focal length or none stated | The pass goes on |

A `partial` pass under 65% placed is `poor: true`, for a Studio to mark without reading prose. The
bands are first guesses, taken from those of
[Pix4D's quality report](https://support.pix4d.com/hc/en-us/articles/202558679-Quality-report-specifications)
for the share of calibrated images (above 95%, 65% to 95%, under 65%), which flags and still
delivers. A share under 65% does not fail a pass: a failure hides a result a person can inspect; a
set that falls into two halves would fail; an archive of mixed photographs is expected far under
65%; and every doubtful photograph the engine rightly refuses would push a pass toward failure.

A solve at the phone's poses (a capture with depth, or one where at least half the photographs
carry them) is never `failed` by the handful rule. `partial` and `complete` are recorded as
`outcome` (`{"state", "poor", "reasons"}`) in `sfm_stats` and at the top of the datasheet, which
judges from `registration` where the pass has no `outcome` of the solve. The datasheet of a
partial pass leads `limits` with "A partial result: ...", that of a poor one with "A poor
result: ...", and `registration` carries `share` and `pieces` where the solve lists its models.

#### A solve that fails

A solve from the photographs alone that fails says which of three cases it is
(`recon.sfm_diagnosis`): no pair of photographs verified; too few did, so that under half the
photographs have a partner; or the photographs match each other and the cameras could not be
placed. In the last case the sentence names the starting lens as the likely cause when most
verified pairs fit only without the lens data. What to set differently follows: Camera model where
the setting is set, since Lens then does nothing; Lens `auto` where Lens is explicit and the
photographs are of different cameras, since `auto` decides per camera; else the other lens type.
The sentence opens "no model", or "only N of M
photographs were placed" (a handful). As many counts follow as leave the sentence, the counts and
the node's note within the 500 characters the Studio shows; the node's log has all of them.

For the owner's own tasks the node keeps `diagnosis/<task_id>/` in its data folder: the matching
database, `diagnosis.json` (the counts) and, where some photographs were placed, `cameras.json`.
The error says where it is. It is kept 72 hours. The folders take up to 2 GB in all, the oldest
going first; the newest is kept with its database past that, up to 8 GB, and the node's log says
so. A database over 8 GB is not kept. The node removes what is over these limits when it starts
and when it measures itself, and removes all of it on `reset` and before it refuses a task for
lack of disk. `clear_cache` leaves it.

**Memory.** A task goes only to a node whose cap covers the stage's need (GB are 10^9 bytes); a
node that registers no cap is given any. The server computes the need with `Stage.memory_gb` from the
job's photograph count, its working long side and the task's parameters, by the formulas of
`stages/memory.py` or a base plus a share per photograph, and sends it in the lease answer as
`need_gb`. The agent checks it again before it starts (`_check_memory`): a need above its own cap
raises `NotThisNodeError`, which it reports as `retryable` and `not_this_node`.

| Stage | Need in GB |
|---|---|
| `mesh/tsdf` | 1.0 + 0.004 per photograph |
| `datasheet/full` | 0.5 |
| `mesh/textured` | 1.0 + 0.01 per photograph, scaled by area above 1600 px |
| `sfm/colmap` | The largest of its phases, each / 0.85: extraction on one thread, 0.3 + pixels x 320 / 10^9; mapping, 1.1 + 0.0075 per photograph (measured 2026-12-30 on 38 to 1,294 photographs); with `guided` `required`, matching on one thread, 0.8 + the largest pair's scores ([ADR-0035](ADR-0035-each-phase-of-the-camera-solve-has-its-own-threads.md)) |
| `mesh/openmvs` | The largest of 4.0 and the steps' needs, / 0.85; [below](#the-dense-meshs-memory) |
| `splat/brush` | 4.0 + 0.02 per photograph, scaled by the trained area above 1280 px |

##### The dense mesh's memory

Each OpenMVS step has its own need ([ADR-0019](ADR-0019-the-dense-mesh-fits-itself-to-the-node.md)).
The figures are from a set of 226 photographs on 2026-12-28; `ReconstructMesh`'s also from one of 76
on 2026-12-30 ([ADR-0046](ADR-0046-native-programs-are-run-as-they-are-and-named.md)).

| Step | Need | What the stage gives up to fit |
|---|---|---|
| `DensifyPointCloud` | 45 bytes a depth pixel of all the photographs | Depth maps' size (`--max-resolution`), to no less than 640 px |
| `ReconstructMesh` | The larger of 420 bytes a dense point and 39 bytes a depth pixel, at `--min-point-distance` 2.5 px; 1.8 times that at 1.5, 0.60 at 4, 0.48 at 6. Before the cloud exists, 0.083 points a depth pixel | The point distance, always passed: 1.5 px, else 2.5, 4 or 6 |
| `CutMesh`, the stage's own, with `crop_to_subject` `on` | 0.2 GB and 350 bytes a face | Nothing |
| `TextureMesh` | 0.5 GB, 9.4 bytes a picture pixel of all the photographs, 1,600 bytes a face; before the mesh exists, 0.032 faces a depth pixel | The faces (`--decimate`, a placeholder), to no fewer than 1,000,000 |

The server leases by the largest of these at 640 px, 6 px and 1,000,000 faces, and prefers a node
that holds the asked size. What was given up is in `mesh_dense_stats`, the job's `warning` and a
datasheet limit. Each step fills 0.85 of the container's limit, and 0.70 on the retry after a kill.

`mesh_dense_stats` also holds `point_distance`, the `--min-point-distance` passed, whether or not it
is the finest (`datasheet/full` states it under `provenance.working.mesh_dense`;
`min_point_distance` is there only when it is coarser than the finest, and counts as a reduced
mesh), `plan` (`usable_share`, `after_out_of_memory`) and `steps`: for every
step that ran, `step`, `drivers` (photographs, picture pixels, depth pixels, dense points and point
distance, or faces, as known when it started), `limit_bytes`, `peak_bytes` (null where not
measured), `seconds` and `ended` (`ok`, `failed`, `oom`, `killed`). A failed attempt sends the same
records with its failure ([ADR-0020](ADR-0020-a-memory-failure-takes-evidence-and-a-roomier-node.md)).

`mesh_dense_stats` and `splat_stats` also hold `tool`: `name`, `version` (null where nothing says
it) and `source` (`tools`, `path`, `image`). `datasheet/full` states it on the product and under
`provenance.programs`, and `made_with.json` as `programs`.

**What a release is told to leave off.** For an OpenMVS whose version is 2.4.0, from any source
that says it, `TextureMesh` is given `--global-seam-leveling 0` and `--local-seam-leveling 0`: with
its defaults it paints black patches (on one set of 30 photographs, measured 2026-12-31, the share
of the used texture that is pure black: 0.47 with the defaults, 0.47 with local off, 0.26 with
global off, 0.002 with both off; Recce's image gives 0.001 with its defaults). Any other version and
the image keep their defaults. `mesh_dense_stats.switched_off` holds `options` and `why`, and the
datasheet's `tool` gains `switched_off`, one sentence. For every build, where more than a tenth of
a sample of the used texture pixels is pure black (OpenMVS's empty colour, 16744231, is not used),
`mesh_dense_stats.warning` says that the texture has black patches.

##### Where a stage's programs come from

[ADR-0046](ADR-0046-native-programs-are-run-as-they-are-and-named.md). `recon.agent.capabilities`
takes the folder `RECCE_TOOLS_DIR` names (`<program>/<version>/`, with `installed.json`: `program`,
`version`, `platform`, `sha256`, `files`), then `PATH`, then OpenMVS's image, then
`$RECCE_DATA_DIR/tools`. Without the variable the folder is not looked at. A file runs natively, with
`--max-threads` from the node's thread limit; the agent's watch of the process tree is its memory
limit and ends it when the task is cancelled. `mesh/openmvs` turns a GLB written in the model's own
frame y up, by holding it against the dense cloud; with no cloud nothing is turned,
`mesh_dense_stats` holds `up_checked: false` and the datasheet says so in `limits`. An install in the
tools folder counts only as `recon.tools` counts it (`bin_dir_in`): the listed version, platform and
archive, and every recorded file at its size.

##### The dense mesh's cut

[ADR-0027](ADR-0027-the-dense-mesh-holds-what-the-cameras-saw.md),
[ADR-0028](ADR-0028-the-dense-mesh-is-cut-only-to-the-subject.md). With `crop_to_subject` `on`, the
step `CutMesh` (`recon/stages/mesh_cut.py`) between `ReconstructMesh` and `TextureMesh` takes out
every face outside the sphere the cameras look at, where they look at one place. `TextureMesh` is
given what stays; the point cloud is not cut. `mesh_dense_stats.cut` holds `crop` (`centre`,
`radius`, `radius_factor`, `area_share`, `triangle_share`, `triangles`, or `no_subject`), and
`datasheet/full` puts a line in `limits` for it. With the setting off the step does not run and
there is no `cut`. Statistics of `mesh/openmvs` 6 may also hold what no camera saw, which nothing
reads.

##### Steps kept for a retry

[ADR-0023](ADR-0023-a-failed-attempts-work-is-used-again.md). `mesh/openmvs` keeps
`undistorted/mvs`. After each finished step it writes `recce-done-<n>-<program>.json` there: the
arguments, without the model's path, and the files the step made with their sizes. A step is skipped
when the mark has the same arguments and the same build of OpenMVS (its installed version, the
image's id, or the program file's size and time) and the files are unchanged; from the first step that runs, all
later ones run. Each step record says `reused`.

After a failure, a kill or a stop, a node moves the folder to `resume/<resume_key>/` with the input
hashes, stage, version and task, without depth maps and logs; also what an agent that died in the
task left. A later attempt takes it when inputs, stage and version match; a pass from scratch only
what its own task did. It is removed when the task succeeds, after 72 hours, above `resume_max_gb`
(20 GB unless set) in all (oldest first), on `reset`, and when the disk is wanted for a task. A member's task keeps and takes
nothing. It only saves time: no cache hit depends on it.

##### The matching database kept for a later solve

[ADR-0025](ADR-0025-a-node-keeps-the-matching-database.md). For an owner's `sfm/colmap` task from
photographs alone, a node keeps the matching database as matching leaves it, in `resume/<step key>/`,
whether the solve then succeeds or fails. The step key is a hash of the photographs' content in
capture order, the cameras and starting parameters given at extraction, the feature settings, the
use of a graphics card, the way pairs are chosen, the pycolmap and Pillow versions and
`MATCH_CODE_VERSION`; not the cache key, and not the stage's version. A later solve on the node
with that key, which would match guided or not as the kept one did, copies the database and skips
extraction and matching; placing, the second lens type and judging run as ever.
`sfm_stats.matching.database` says `reused` or `made`. A database goes 7 days after it was made or
last used, above `matching_max_gb` (20 GB unless set) for all of them (oldest first; its own caps, apart from the steps'), on
`reset`, and when the disk is wanted for a task made of other photographs. A pass from scratch
takes only its own task's. No other node sees it, and the solve from the phone's poses keeps none.
A database over that, or one whose copy would leave less free than its own size and 1 GB, is
not copied: `sfm_stats.matching` then has `database_kept` false and `database_not_kept`.

`sfm/colmap` reduces a photograph to at most 3200 px and extracts on as many threads as fit the
node's cap (never more than the machine has). Guided matching takes as many as its keypoints allow,
and every other step the node's threads; `sfm_stats.threads` says each phase's
([ADR-0035](ADR-0035-each-phase-of-the-camera-solve-has-its-own-threads.md)). When the need does not
fit, it fails at once and states the size that would, where a smaller size can help. The measured
figures behind extraction (2026-12-24, pycolmap 4.2.1, 6 synthetic photographs, 1, 2 and 4 threads)
are 0.66, 1.24 and 2.37 GB at 1600x1200 and 2.52, 4.81 and 9.27 GB at 3200x2400, about 298 B per
source pixel per thread. The `thorough` feature search needs no more (2026-12-25, 8 photographs of
ETH3D kicker: about 260 B against 295 for the standard one), so the formula serves both. The mapping
terms (1.4 and 0.01) are not measured, and the other stages' coefficients are rough and measured at
one size each.

**The agent.** A node checks a task's parameters against the declarations, the shape of every hash
before it names a file, and that input names and outputs stay in the task's folder. It keeps
downloaded blobs up to `--cache-max-gb` (20 by default), dropping the least recently used and never
the current task's. What failed solves left in [`diagnosis/`](#a-solve-that-fails) has its own
2 GB, outside `--cache-max-gb`, and is not in the counts a node reports. The
[steps kept for a retry](#steps-kept-for-a-retry) and the
[kept matching databases](#the-matching-database-kept-for-a-later-solve) are outside it too. When it starts to work it removes the task folders and half downloads that an
earlier run of its own left (a folder that names no process only after 7 days), and reports the
task in such a folder. The OpenMVS container runs with `--network none`, `--cap-drop ALL`,
`--security-opt no-new-privileges`, as the agent's user, with the model read-only and one working
folder writable, under the owner's memory and thread limits; OpenMVS installed on the node runs
without a container.

### contracts/programs

[ADR-0044](ADR-0044-two-programs-are-fetched-from-their-makers.md). `recon.tools`, for the app on a
person's own computer. The Studio's routes (`service/programs_api.py`) call it; the node of that
computer finds what it installed in the folder `RECCE_TOOLS_DIR` names.

| What | Holds |
|---|---|
| `recon/tools/downloads.json` | `{"schema": 1, "programs": {name: {"title", "version", "licence", "page", "platforms": {platform: {"url", "size", "sha256", "format": "zip" or "tar.xz", "executables", "bin", "unpacked_size"}}}}}`. Platforms are named as `scripts/dist_platforms.py` names them, and `windows-x86_64` |
| `<home>/tools/<name>/<version>/installed.json` | Written last: `{"schema": 1, "program", "version", "platform", "sha256": of the archive, "files": {path: size}}` |
| `state(home)` | Per listed program: whether there is a download for this computer, whether this build's version is installed, the bytes of an unfinished download, other versions on the disk |
| `install(name, home, progress, cancel)` | The folder of the programs. `progress(phase, done, total)` with `downloading`, `checking`, `installing`; `cancel` is a `threading.Event` |
| `bin_dir(name, home)`, `remove(name, home)` | The folder, or none; every version and unfinished download Recce put there |

A redirect is followed only over https, with no port or login in the address, to the listed host
itself or its asset host, five at most. Each failure is a `ProgramError` whose text is one sentence
for a person. One process at a time
installs or removes a program.

**Over it, the Studio.** Only one that computes (`--local-compute`) downloads, and only when asked
from its own computer with its own token. A download runs in a thread of the service, whether or
not a page watches. The event stream `GET /events` carries `program`:
`{"name", "state": "running", "done", "cancelled" or "failed", "phase": "downloading", "checking",
"installing" or "starting", "done", "total", "error"?}`. After the install the phase is `starting`
until the node of this computer offers the stage, is busy, or 60 s pass. `GET /programs` answers
`{"programs": [{"name", "title", "purpose", "version", "licence", "page", "size", "state", "note",
"warning", "unpacked_size", "installed", "partial", "older": [{"version", "size"}], "download":
{"phase", "done", "total"} or null, "error": {"sentence", "retry"} or null}]}`.

**A pass that needs one.** A full pass to this computer's own server whose products need a stage
the node does not offer is refused with `409` before anything is sent. When a download would give
the stage, the person at this computer gets `{"detail": {"code": "programs_needed", "message",
"programs": [{"name", "title", "purpose", "version", "licence", "page", "size"}]}}`; the page asks,
downloads and sends the same pass again, and drops it when the person leaves the page or cancels. A
phone, or another computer, gets one sentence that says to open Recce on the computer. Memory is
checked first, so nothing is downloaded for a model this computer cannot hold. A pass to another
server never asks. So that such a stage is not refused as impossible, the checks before a pass and
a phone's offers count it as this computer's.

### contracts/local-compute

[ADR-0043](ADR-0043-the-studio-runs-its-own-server-and-node.md). `recon.local`, started by
`recon studio --local-compute`.

| What | Holds |
|---|---|
| `<home>/local/link.json` | `{"port", "server_id": the Studio's link, "earlier": [addresses it had], "wanted": asked for by the person}` |
| `<home>/local/server/`, `node/`, `agent.toml` | The server's data folder, the node's cache, the node's settings (mode 600) |
| `<home>/local/server/server.log`, `node.log`, `*.lock` | What the two say; each holds its lock while it runs |
| The node's environment | `RECCE_AGENT_CONFIG`, `RECCE_TOOLS_DIR=<home>/tools` |
| `this_computer` | `{"state": "off", "starting", "ready", "failed" or "other_node", "reason": null, "not_requested", "other_server", "removed" or "unsupported", "detail": one sentence or null, "server_id"}` |
| `local.programs_changed()` | A program was installed or removed: the node is drained and started again once idle |

A child that ends by itself is started again three times within five minutes, and a server that does
not answer within 90 s of its start is stopped and started again three times; the fourth of either
makes the state `failed` with a sentence, which "Try again" starts over.

A full pass on the local link is refused (`409`, with the sentence) when the pair has failed or no
Studio runs it. Stop order: the node, which hands its task back (15 s), then the server (8 s).

A stop of the Studio takes at most the sum of the limits in `recon/service/stopping.py`: open
requests 3 s, the program downloads 5 s together, the supervisor's thread 10 s, node 15 s, server
8 s, the coach 30 s, imports 10 s, the previews 5 s together. Once the previews are shut, a request
that needs one is answered `503` with `Retry-After` until the Studio is started again.
The desktop shell kills it after 100 s (`apps/desktop/lib/limits.mjs`), and a Studio whose shell was
killed ends itself 10 s after its worst case; a test holds them in order. Every Python the app
starts, stages included, runs isolated as the Studio's does (`recon.supervised.interpreter`).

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
| §stack/shell | Studio shell | Electron; macOS first | owner, 2026-11-27 and 2026-12-22 | Built in `apps/desktop/`; the packaged app is signed ad hoc, and as a `.dmg`, `.deb` and `.tar.gz`; signing and notarisation have not run (RFC-0023) |
| §stack/capture | Capture app | Swift and SwiftUI, ARKit, iOS 17 target | owner, 2026-12-22 | Built |
| §stack/stores | Stores | SQLite catalog per project (`catalog.sqlite3`), SQLite coordinator (`server.sqlite`), content-addressed blobs, Parquet for large tables | RC-04 §2.5 | Catalog, coordinator and blobs built; Parquet planned |
| §stack/protocol | Agent protocol | Own pull protocol, 60 s leases (a lapsed long task is kept for its holder, ADR-0029), three attempts, tasks named by cache key | RC-04 §3.3 | Built |
| §stack/security | Transport and pairing | Private certificate authority, mutual TLS, QR pairing | RC-04 §3.1 | The Studio engine: built (2026-12-23), a self-signed EC P-256 certificate pinned by its SPKI and a QR pair URL; the phone app pins it. The server (2026-12-25): the same, pinned by nodes, Studios and the installer. Mutual TLS planned |
| §stack/agents | Agent packaging | Container per backend (CUDA x86_64, CUDA arm64, ROCm, CPU); native on Macs | RC-04 §3.3 | Planned |
| §stack/rental | Rented pools | OpenTofu declarations in `infra/`; adapters per provider proposed in [RFC-0027](../rfc/RFC-0027-rented-render-nodes.md) | RC-04 §3.3 | Planned |
| §stack/mcp | Agent interface | MCP Python SDK, stdio, a client of the HTTP API | RC-04 §2.4; robotics-lab, 2026-11-24 | Partial (2026-12-27): `recon mcp` with the read tools and agent logins; no acting tool |
| §stack/gate | The gate | `make check`: ruff, every pytest file in groups side by side (`scripts/test_groups.py`; their temporary files in memory on Linux, since the suite otherwise waits on the disk; CI runs the eight groups on four machines), `make ui` (svelte-check, and `node --test` for the Studio UI and the desktop app), strict mkdocs build, `scripts/check_docs.sh`. Every test runs without `TMPDIR`, `TEMP` and `TMP` (`tests/conftest.py`), and `tests/test_system_temp.py` fails engine code that uses the system's temporary folder | AGENTS.md | Built |

## Map

The state board for the tech plane. When an RFC closes into an ADR, six places change together:
the new ADR file, the RFC's status, this table's RFC row, this table's ADR rows, the stack entry if
the ADR locks one, and the RFC index ([rfc/index.md](../rfc/index.md)).

### RFCs

Each row gives its RFC's version. RFC-0001 to RFC-0019 opened 2026-12-23 from RC-04 §12 (sixteen) and from the open items of RC-03 and RC-01 that are RFC-shaped (three); RFC-0020 opened 2026-12-24 from the first full passes on the owner's captures. "Closing gate" names the point in the
build whose evidence closes it: the **first build** is RC-04 §11, **RC-P7** is the distribution
test, **owner captures** are the first real captures after Step 0. RFC-0021 opened 2026-12-24 from the owner's question on sharing render hardware. RFC-0022 opened 2026-12-24 from the integrity audit. RFC-0023 opened 2026-12-26 from the owner's decision to ship the Studio as a desktop app. RFC-0024 opened 2026-12-27 from the owner's request for AI pathways. RFC-0025 opened 2026-12-27 from the owner's asks for a project-level findings record and a field notebook on the phone. RFC-0029 opened 2027-01-01 from PRD-0004, piece 7.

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
| [RFC-0021](../rfc/RFC-0021-shared-render-capacity.md) | Shared render capacity: members, invitations, a rendering service | Draft v0.4 | ADR (pending) | Two Studios joined by invitation to one server |
| [RFC-0022](../rfc/RFC-0022-integrity-and-hostile-payloads.md) | An inventory at every hop and limits at every boundary | Draft v0.1 | ADR (pending) | A capture with corrupted transfers; a crafted archive refused |
| [RFC-0023](../rfc/RFC-0023-studio-desktop-app.md) | The Studio as a desktop app | Draft v0.4 | ADR (pending) | A signed, notarised build installed on a Mac without the repository |
| [RFC-0024](../rfc/RFC-0024-ai-pathways.md) | AI pathways | Draft v0.4 | ADR (pending) | A recorded session of a real agent on a real project |
| [RFC-0025](../rfc/RFC-0025-findings-record-and-field-notebook.md) | The project's findings record, and the field notebook | Draft v0.2 | ADR (pending) | Owner captures |
| [RFC-0026](../rfc/RFC-0026-lens-port-and-the-trial.md) | The lens, the port and a trial on a part of the set | Draft v0.2 | ADR (pending) | Both underwater sets and two sets in air through a full pass |
| [RFC-0027](../rfc/RFC-0027-rented-render-nodes.md) | Rented render nodes: pools, budgets and how a machine is started | Draft v0.2 | ADR (pending) | One node rented, used for a real pass and verifiably deleted on each adapter shape; an orphan found by the sweep; a budget enforced |
| [RFC-0028](../rfc/RFC-0028-the-pass-as-a-graph-of-small-tasks.md) | The pass as a graph of small tasks | Draft v0.2 | ADR (pending) | A mesh retried on another node without densifying, a focal-test change without matching and a colour change without a solve, on real sets through the Studio |
| [RFC-0029](../rfc/RFC-0029-points-and-gps-inside-the-solve.md) | Surveyed points, scale bars and GPS inside the camera solve | Draft v0.2 | ADR (pending) | A bend measured on surveyed sets, then each design against the similarity at points held back |

### ADRs

| ADR | Title | Status |
|---|---|---|
| [ADR-0001](ADR-0001-preview-poses-from-the-device.md) | Preview poses come from the device where it has them | Accepted; confirmation rule superseded in part by ADR-0002 |
| [ADR-0002](ADR-0002-confirm-per-photograph-by-triangulation.md) | Confirm each photograph by triangulation at its device pose | Accepted; its 4 px limit superseded by ADR-0003 |
| [ADR-0003](ADR-0003-confirmation-limit-is-an-angle.md) | The confirmation limit is an angle, and skipped photographs are matched later | Accepted |
| [ADR-0004](ADR-0004-catalogs-and-storage-locations.md) | Catalogs, and where a Studio keeps things | Accepted; the home, several catalogs and the layout of storage locations built; no route changes a location and nothing moves |
| [ADR-0005](ADR-0005-where-an-import-may-read.md) | Where an import may read, and what it brings in again | Accepted |
| [ADR-0006](ADR-0006-where-a-catalogs-parts-live.md) | Where a catalog's parts live on other disks | Accepted; built |
| [ADR-0007](ADR-0007-forgetting-a-location.md) | A location whose disk is gone for good is forgotten, not moved | Accepted; built |
| [ADR-0008](ADR-0008-tasks-go-to-the-node-that-finishes-first.md) | A task goes to the node that would finish it first | Accepted; built; changed in part by ADR-0059 |
| [ADR-0009](ADR-0009-the-server-serves-its-shares.md) | The server serves its share links itself, and keeps everything until deleted | Accepted; built |
| [ADR-0010](ADR-0010-refuse-or-say-what-photographs-do-not-determine.md) | What photographs do not determine is refused or said | Accepted; built in the engine; its focal-length rule superseded by ADR-0014 |
| [ADR-0011](ADR-0011-the-owner-manages-nodes-and-data-from-the-studio.md) | The owner manages nodes and the server's data from the Studio | Accepted; built; its sending of names superseded by ADR-0012 |
| [ADR-0012](ADR-0012-a-projects-name-goes-only-to-a-server-the-studio-owns.md) | A project's name is sent only to a server the Studio owns | Accepted; built |
| [ADR-0013](ADR-0013-gps-in-photographs-gives-size-up-and-place.md) | GPS in the photographs' files gives a model its size, up and place | Accepted; built |
| [ADR-0014](ADR-0014-the-focal-length-test-leaves-out-points-behind-a-camera.md) | The focal-length test leaves out points behind a camera | Accepted; built; its retry of a singular covariance and its use of every re-fit superseded by ADR-0015 |
| [ADR-0015](ADR-0015-a-collapsed-refit-is-not-a-measurement.md) | A collapsed re-fit is not a measurement | Accepted; built |
| [ADR-0016](ADR-0016-a-photograph-that-joins-on-few-points-is-placed-again.md) | A photograph that joins on few points is placed again | Accepted; built |
| [ADR-0017](ADR-0017-the-focal-test-keeps-points-of-every-photograph.md) | The focal test keeps points of every photograph; a cropped picture's focal length is read against the whole frame | Accepted; built |
| [ADR-0018](ADR-0018-a-guessed-fisheye-is-placed-again-as-a-normal-lens.md) | A lens setting wins; a guessed lens type that does not place is tried as the other | Accepted; built |
| [ADR-0019](ADR-0019-the-dense-mesh-fits-itself-to-the-node.md) | The dense mesh fits itself to the node; a task that ran out of memory does not return to that node | Accepted; built, not yet run on a node; its retry rule superseded by ADR-0020 |
| [ADR-0020](ADR-0020-a-memory-failure-takes-evidence-and-a-roomier-node.md) | A memory failure takes evidence, and another node only if it is roomier | Accepted; built, not yet run on a node; amended by ADR-0031 |
| [ADR-0021](ADR-0021-the-preview-is-evidence-for-the-full-pass.md) | One rule reads a camera's file; the preview's outcome orders the full pass's lens types | Accepted; built |
| [ADR-0022](ADR-0022-a-pass-delivers-what-succeeded.md) | A pass delivers what succeeded; its minimum is the camera solve and the datasheet | Accepted; built, not yet run on a node |
| [ADR-0023](ADR-0023-a-failed-attempts-work-is-used-again.md) | A retry resumes, a memory failure is remembered, and a lesser result does not stand in for good | Accepted; built, not yet run on a node |
| [ADR-0024](ADR-0024-a-weak-photograph-is-judged-in-every-round.md) | A weak photograph is judged in every round, and by the points its pose explains | Accepted; built; amends ADR-0016 |
| [ADR-0025](ADR-0025-a-node-keeps-the-matching-database.md) | A node keeps a camera solve's matching database under a step key of its own | Accepted; built, not yet run on a node |
| [ADR-0026](ADR-0026-a-pass-says-when-no-preview-evidence-went.md) | A stored preview gives its evidence too, and a pass says when none was sent | Accepted; built, not yet run on a node; amends ADR-0021 |
| [ADR-0027](ADR-0027-the-dense-mesh-holds-what-the-cameras-saw.md) | The dense mesh holds what the cameras saw, and on request only what they looked at | Accepted; built, not yet run on a node; its cut of unseen surface superseded by ADR-0028 |
| [ADR-0028](ADR-0028-the-dense-mesh-is-cut-only-to-the-subject.md) | The dense mesh is cut only to the subject, on request | Accepted; built, not yet run on a node; supersedes ADR-0027 in part |
| [ADR-0029](ADR-0029-a-late-beat-does-not-cost-a-node-its-task.md) | A late heartbeat does not cost a node its task | Accepted; built, not yet run on a node |
| [ADR-0030](ADR-0030-few-points-is-also-few-beside-the-other-photographs.md) | Few points is also few beside the other photographs | Accepted; built, not yet run on a node; amends ADR-0024 |
| [ADR-0031](ADR-0031-a-memory-limit-binds-only-its-own-system.md) | A memory limit reached on one system does not bar a node of another | Accepted; built, not yet run on a node; amends ADR-0020 |
| [ADR-0032](ADR-0032-the-servers-database-has-a-write-ahead-log.md) | The server's database has a write-ahead log | Accepted; runs on the server |
| [ADR-0033](ADR-0033-a-pass-may-make-only-cameras.md) | A pass may make only cameras | Accepted; built, not yet run on a node; amends ADR-0023 |
| [ADR-0034](ADR-0034-two-passes-share-a-frame-by-their-cameras.md) | Two passes are brought into one frame by their cameras, in the Studio's service | Accepted; built, not yet run on a real project |
| [ADR-0035](ADR-0035-each-phase-of-the-camera-solve-has-its-own-threads.md) | Each phase of the camera solve has its own threads and memory need | Accepted; built, run on ETH3D sets outside a node |
| [ADR-0036](ADR-0036-a-paired-phone-may-start-and-stop-passes.md) | A paired phone may start and stop passes | Accepted; built, not yet tried from a phone |
| [ADR-0037](ADR-0037-a-pass-brings-a-rough-surface-with-its-evidence.md) | A pass brings a rough surface with its evidence | Accepted; built, drawn in the Studio's Plan view |
| [ADR-0038](ADR-0038-a-side-never-photographed-is-told-from-the-cameras.md) | A side never photographed is told from the cameras | Accepted; built, tried on stored solves, not at a place |
| [ADR-0039](ADR-0039-a-render-node-fits-the-laptop-it-is-on.md) | A render node fits the laptop it is on | Accepted; built, not yet run on a laptop |
| [ADR-0040](ADR-0040-a-catalog-is-backed-up-as-one-streamed-zip.md) | A catalog is backed up as one streamed zip | Accepted; built, unpacked on macOS only |
| [ADR-0041](ADR-0041-the-principal-point-is-found-where-the-photographs-tell-it.md) | The principal point is found where the photographs tell it | Accepted; built, run on ETH3D sets and a surveyed set outside a node |
| [ADR-0042](ADR-0042-a-pass-records-everything-that-was-chosen.md) | A pass records everything that was chosen | Accepted; built |
| [ADR-0043](ADR-0043-the-studio-runs-its-own-server-and-node.md) | The Studio runs a server and a render node of its own | Accepted; built, the app runs with it: CI makes a full pass in the packaged app on a Mac and on Linux |
| [ADR-0044](ADR-0044-two-programs-are-fetched-from-their-makers.md) | OpenMVS and Brush are fetched from their makers | Accepted; built, the Studio's download routes use it; OpenMVS fetched in one run on a Mac, Brush not tried by a person |
| [ADR-0045](ADR-0045-the-only-computer-works-on-battery.md) | The only computer that can do the work does it on battery | Accepted; built, not yet run on a laptop on battery |
| [ADR-0046](ADR-0046-native-programs-are-run-as-they-are-and-named.md) | A program in a file runs natively, the point distance is passed, and a result names its program | Accepted; built, 2.4.0 run natively on Linux x86_64 only; amends ADR-0019 |
| [ADR-0047](ADR-0047-the-app-is-passed-on-under-the-gpl.md) | The desktop app is passed on under GPL-3.0-or-later, and the source stays MIT | Accepted; CI builds the packages with it, none published |
| [ADR-0048](ADR-0048-check-points-are-given-to-a-project-and-judged-in-the-studio.md) | Check points are given to a project and judged in the Studio | Accepted; built, run on one surveyed set outside the Studio, not tried by a person in a browser; "check points only" superseded by ADR-0049 |
| [ADR-0049](ADR-0049-control-points-place-a-model-when-it-is-read.md) | Control points place a model when it is read | Accepted; built, run on one surveyed set outside the Studio, not tried by a person; roles superseded in part by ADR-0050 |
| [ADR-0050](ADR-0050-points-are-marked-by-hand-and-nothing-of-the-survey-guides-it.md) | Points are marked by hand, and nothing of the survey guides the hand | Accepted; the server and the Studio's panel are built; run on made scenes only |
| [ADR-0051](ADR-0051-scale-bars-are-given-by-their-two-marked-ends.md) | Scale bars are given by their two marked ends | Accepted; built; run on made scenes only |
| [ADR-0052](ADR-0052-a-models-size-is-answered-with-one-length-on-it.md) | A model's size is answered with one length drawn on it | Accepted; built; seen on made scenes only |
| [ADR-0053](ADR-0053-the-program-centres-a-mark-on-a-printed-target.md) | The program centres a mark on a printed target, from the photograph alone | Accepted; built; measured on drawn pictures only in this build |
| [ADR-0054](ADR-0054-shapes-are-kept-in-model-units-and-sized-when-read.md) | Measured shapes are kept in model units and sized when read | Accepted; the store, the service and the Studio's Live page are built; run on made meshes only |
| [ADR-0055](ADR-0055-one-gps-height-per-flight.md) | Photographs of several flights get one GPS height each | Accepted; built; tried on synthetic flights only in this build |
| [ADR-0056](ADR-0056-a-poor-pass-tries-the-other-lens-type.md) | A poor pass tries the other lens type, and every piece of the preview counts | Accepted; built; supersedes in part ADR-0018 and ADR-0021 |
| [ADR-0057](ADR-0057-a-camera-is-not-held-to-one-radial-term-it-does-not-have.md) | A camera is not held to one radial term for want of its files' data | Accepted; built; made models only; supersedes in part ADR-0041 |
| [ADR-0058](ADR-0058-a-flights-own-is-its-height-and-a-small-drift-sideways.md) | A flight's own is its height and a small drift sideways | Accepted; built; synthetic flights only; supersedes in part ADR-0055 |
| [ADR-0059](ADR-0059-a-pass-may-name-its-render-node.md) | A pass may name its render node | Accepted; built; tried with stand-in nodes only |
| [ADR-0060](ADR-0060-the-cameras-are-placed-twice-and-a-third-time-where-the-two-differ.md) | The cameras are placed twice, and a third time where the two differ | Accepted; built; made models and scenes only |
| [ADR-0061](ADR-0061-precise-gps-enters-the-camera-solve.md) | Precise GPS enters the camera solve | Accepted; built; made flights only; supersedes in part ADR-0013 (RTK not read) |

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

- **2026-12-30.** The desktop app starts its Studio with `--local-compute`; its packages for Mac and
  Linux are built by one command ([RFC-0023](../rfc/RFC-0023-studio-desktop-app.md)), and the stop
  limits are in [contracts/local-compute](#contractslocal-compute).
- **2026-12-30.** A new project has no workflow until
  [its first photographs choose it](#the-first-workflow).
- **2026-12-30.** `recon studio --local-compute` runs a server and a node on the same computer and
  links them: [contracts/local-compute](#contractslocal-compute), the activity kind `local_pass`
  ([ADR-0043](ADR-0043-the-studio-runs-its-own-server-and-node.md)).
- **2026-12-30.** The camera solve from photographs alone finds each camera's principal point where
  the photographs tell it; `sfm.cameras` gains `width`, `height` and `centre` (ADR-0041,
  `sfm/colmap` 26).
- **2026-12-30.** A build lists the OpenMVS and Brush a person may fetch, and `recon.tools` installs
  them: [contracts/programs](#contractsprograms),
  [ADR-0044](ADR-0044-two-programs-are-fetched-from-their-makers.md). Nothing calls it yet.
- **2026-12-30.** The Studio that computes has routes over `recon.tools`, a full pass that needs a
  program is refused with `programs_needed`, and the pages show what this computer can make:
  [contracts/programs](#contractsprograms), [contracts/engine-api](#contractsengine-api), the
  activity kind `program_download`.
- **2026-12-30.** `made_with.json` is [the record of a pass](#the-record-of-a-pass): everything that
  was chosen, under `format: 1`. It goes with an export without results and with a lean backup, and
  the server's `made_by` says each stage's version (ADR-0042). The iPhone app sends photographs and
  videos over Wi-Fi only, unless told otherwise.
- **2026-12-30.** A catalog is backed up as one streamed zip and brought back project by project:
  four [routes](#backups-of-a-catalog) of the Studio's own token, the activity kind `backup`, and
  `found_sha256` in an export's `recce/missing.json`
  ([ADR-0040](ADR-0040-a-catalog-is-backed-up-as-one-streamed-zip.md)).
- **2026-12-30.** A render node with no limits set gives by what its machine is, takes no new work
  on battery or short of memory and says so (`resting`, the `resting` feature), hands a task back
  below 40% charge and holds off idle sleep while it works (ADR-0039; `agents.resting`, no stage
  version changes).
- **2026-12-31.** A node resting only for its battery takes what no other node can do
  (`battery_if_alone`, `on_battery`, a stage's `condition`; `agents.last_resort`,
  `tasks.on_battery`), and what a node keeps and leaves free on its disk is its own setting
  (ADR-0045; no stage version changes).
- **2026-12-30.** What to photograph is said once: the agent view's `advice` answers with the
  block of `next-pass` once a full pass stands, its `gaps` carry no instruction and say `not_tasks`
  while no photograph is newer than that pass, and its `coach` and the Studio's `findings` leave out
  what asks for photographs; a full pass's limits are served and shared without their advice to add
  photographs ([RC-IA](../uxs/RC-IA.md#before-the-next-pass)).
- **2026-12-30.** `next-pass` gives a fixed task's places, and with `map=true` the photographs'
  positions in 3D and `plan_page`, for the plan drawn before the next pass
  ([RC-IA](../uxs/RC-IA.md#the-plan-before-the-next-pass)).
- **2026-12-30.** `next-pass` may hold a thing of `kind` `side`, a side of the subject never
  photographed, told from the cameras
  ([ADR-0038](ADR-0038-a-side-never-photographed-is-told-from-the-cameras.md)).
- **2026-12-30.** The engine API gains `GET /projects/{id}/next-pass`, which a paired phone may
  read ([PRD-0002](../prd/PRD-0002-the-phone-in-the-field.md)).
- **2026-12-30.** A camera solve brings a rough surface with its evidence, the optional output
  `rough_ply`, under the same stage version; the datasheet names it in `rough`; `next-pass` answers
  from it without waiting for the coach and no longer reads the live preview
  ([ADR-0037](ADR-0037-a-pass-brings-a-rough-surface-with-its-evidence.md)). Coach 0.7 counts
  photographs that lost their camera's name, at the same size and focal length, as the named lens.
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
- **2026-12-25.** The server API after the release review: limits per member and a disk reserve,
  extras and `blocked`, tokens from before roles given one at start, `tls --enable` ends every
  login, checks on the loopback routes and on pairing, schema 8.
- **2026-12-25.** Tasks are placed by the nodes' measured speed (ADR-0008): `assigned_because`,
  `speed` and `marked_down`, `/settings/scores`, `--no-scores`, the `scores` feature, schema 9.
- **2026-12-26.** After the first closing review of the server and nodes: failures classed by
  whose they are, results kept and claimed, shares served by the server (ADR-0009), job
  deletion, one row a node, schema 10.
- **2026-12-25.** A catalog's originals, results and caches may each lie in another folder: the
  layout, `catalog.json`, the marker and the `503` for a disk that is not connected (ADR-0006).
- **2026-12-25.** The engine API gains a phone's results page: `GET /projects/{id}/phone` and
  `/phone/{product}`, with light copies kept with the caches.
- **2026-12-25.** A location whose disk is gone can be forgotten (ADR-0007); unfinished uploads
  expire in words and a refusal names them; a file that fails twice no longer holds its import.
- **2026-12-25.** The server API gains members, invitations and per-member isolation (RFC-0021
  sections 1 and 2), removal that deletes a member's data, and schema 5.
- **2026-12-24.** RFC-0022's build, as far as it goes: the Studio's gate, route table, limits, names
  and archive checks, the transfer answers, the inventory and `verify`; declared stage outputs and
  parameters, the server's caps and `scrub`, schema 4, attempts and the restart report, memory-fitted
  camera stage, and the agent's cache cap and cleanup.
- **2026-12-24.** Sets without poses: exhaustive matching within a time budget, retrieval beyond it,
  capture order, a second registration round, and a pass that says which photographs it did not
  place (`sfm/colmap` 6, `datasheet/full` 12).
- **2026-12-24.** The Library: the photograph list, the person's flag, the trash and its routes,
  who may call them, the inventory scope `cull`, thumbnails in two sizes, the pinned project picture,
  catalog schema 3; a capture's status is as weak as its weakest file. A full pass's cameras and
  their frame; the form a print is judged and written in; the phone's background sending.
- **2026-12-25.** Measurements, scale references and the scale in force, on the datasheet the Studio
  serves and on a new share; prints at true size 1:N; a job's warnings on the Studio's record; the
  photographs a full pass did not place (`status=unplaced`, `placed`, `placed_share`).
- **2026-12-25.** The server API gains `need_gb` in the lease answer, `not_this_node` on a failure,
  the rule for where a task goes again after a node dies in it or refuses it, and the list of
  waiting reasons; `datasheet/full` is 13.
- **2026-12-25.** "Add photographs": the places of the Studio's computer replace `GET /import/sources`,
  with browsing, thumbnails and the Mac's first-run questions; folder import is confined to them,
  takes only what is new and leaves out what was deleted; an upload can do the same and can be
  cancelled; catalog schema 5.
- **2026-12-25.** The dense point cloud is a product (`mesh/openmvs` 3, `points_ply`); extras no
  node can make are left out of a pass; `add` on the full pass route adds products to a pass.
- **2026-12-25.** The server serves TLS and its clients pin its key: the pin in pairing and
  install lines, `server.json` and `agent.toml`, and the refusal of a forwarded pairing request.
- **2026-12-25.** A server installs on a machine of its own: the server package, `/install/server.sh`,
  `recon server install`, `status`, `update` and `uninstall`, and a copy of the database before a
  schema upgrade.
- **2026-12-25.** The Studio keeps several servers (`servers.json`, the `/servers` routes), a
  workflow names one, `GET /nodes` answers per server, and no full pass or share takes a server
  address.
- **2026-12-25.** No token is sent in the clear to a server that has turned to TLS, and no `422`
  of the Studio or the server repeats what was sent.
- **2026-12-25.** Why a photograph is not placed: per-photograph `measures`, one sentence each,
  `sort=why`; relaxed placements guarded one by one and named (`sfm/colmap` 7).
- **2026-12-25.** Usage records and fair shares between members (schema 7, `/usage`,
  `/settings/queue`, `PATCH /members/{id}`), and members' files leave a node after their task
  (`keep`); `datasheet/full` is 14 and names the server and nodes.
- **2026-12-25.** Every photograph placed by the images alone is guarded, and the camera step has a
  `thorough` feature search (`sfm/colmap` 9, `datasheet/full` 16).
- **2026-12-26.** The agreement check takes out less and finds a group (`sfm/colmap` 12). A
  photograph goes only when under 40% of its verified matches agree with the model and under 20%
  of those with its strongest partner do: on a glossy kitchen of 155 photographs the first rule
  alone cost four photographs a run that nothing showed wrong (135 placed against 139), and now
  none (139 in three runs). A group placed together in the wrong place is found by joining
  photographs through pairs with 30 or more matches of which half agree: a group of two or more
  outside the largest, with under 40% agreeing with it, is taken out and placed again, and
  reported `not positioned reliably` if it still disagrees. Such a group arose in 2 of 10 runs
  with the code before the check and 1 of 10 with the first check, about 20 photographs many
  scene sizes away; on the two saved models it leaves one photograph in doubt. Capture order and
  file names are not used. The check keeps the rays of at most 1,000 photographs. Not shown: a
  wrong group larger than the right part; two rooms joined mainly by false matches; any set with
  a true reference other than ETH3D.
- **2026-12-26.** A placed photograph must agree with its neighbours (`sfm/colmap` 11): its
  verified matches with the other placed photographs are checked against the model's epipolar
  geometry, within 4 px; under 40% agreeing, it is taken out, worst first, and placed again from
  the model, and one that still disagrees is `not positioned reliably`. The cause was a
  photograph of ETH3D courtyard registered on a repeating facade before its true neighbours, 24.6%
  of the scene away, in 3 of 10 runs under load. The path that starts from the phone's poses does
  not use the check.
- **2026-12-26.** What photographs do not determine is refused or said (ADR-0010): the datasheet's
  `focal`, marker scale that must agree, no model from one spot (`sfm/colmap` 10,
  `datasheet/full` 17).
- **2026-12-27.** A full pass can be computed from scratch (`from_scratch` on the Studio's route
  and in the job's `params`, the server feature of the same name,
  `provenance.made_by.from_scratch`).
- **2026-12-25.** The gap list and the advice speak to the person capturing: `text.label`,
  `text.short`, `place` on a gap and `short` on an advice item.
- **2026-12-25.** A gap carries `outline` and `viewpoints` and speaks as its capture's mode; a
  paired phone may remove its own empty run, and a run ended empty is removed; a pass at the
  device's poses says when it is out of date.
- **2026-12-26.** A straight open edge is a gap (`gaps-3`); a place to stand is offered only over
  floor seen (diver and drone: clear air); the advice calls nothing covered that was not measured,
  takes the workflow's mode and leads with tilting when the focal length is undetermined.
- **2026-12-26.** A project can be protected, and `delete-preview` names the protected ones;
  `POST /catalogs` takes `existing`; both share routes answer `reach` and `reach_words`; sign-in links
  are on by default where the Studio opens the browser; the decoder's scratch and the phone's light
  copies leave the system's temporary folder.
- **2026-12-26.** The share page is served whole by the gateway: three.js vendored from the
  Studio's version under `/s/_viewer/`, a policy with no outside origin, textures inside a GLB
  allowed, and a `308` from a share address without its slash. The Studio gains
  `/servers/{id}/scores`, the node-scoring switch in Settings.
- **2026-12-26.** Which addresses a phone can reach a Studio at is said: `GET /pairing/addresses`,
  the "Which address the phone uses" section of the pairing page, and a pair code that lists a
  Tailscale address before the home network's and the unusable ones last.
- **2026-12-26.** The Studio takes a certificate of the person's own (`--tls-cert`, `--tls-key`,
  `--public-name`) and a port of its own for phones (`--network-port`). The pair code's order puts
  a bare Tailscale address after the home network's, and offers the host's `.local` name.
- **2026-12-26.** After the second closing review of the server and nodes: an update waits for a
  result not yet sent and for an unanswered lease request, a node that pairs again keeps what it was
  given, a job that lost its datasheet's base is not reopened, a clock jump withdraws no upload, and
  `recon share` and `recon server` take `--forwarded-allow-ips`.
- **2026-12-26.** After the second closing review of the Studio, the phone and the desktop app: a
  take-in says why a file stayed and leaves depth maps with their photograph; a certificate that
  changes while it is read is not taken; `GET /activity` counts a share being published and a capture
  that is open; a project folder with a database and no record refuses the catalog's delete; the
  phone follows a redirect only to the same scheme, host and port and has an exception for
  Tailscale's IPv6 range; the desktop app switches phones from its menus and starts with no switch.
- **2026-12-26.** Housekeeping on a node (commands in the poll's answer, what it holds, limits set
  from the Studio), the late-result window a server setting with 24 hours the default on both sides,
  and what a server holds listed and removed from the Studio. Features `housekeeping` and
  `holdings`, schema 11; the protocol stays 2.
- **2026-12-26.** The owner manages nodes and the server's data from the Studio (ADR-0011).
- **2026-12-26.** A project's name is sent only to a server the Studio owns (ADR-0012); the
  holdings list carries each job's photograph count.
- **2026-12-27.** `recon mcp`, the read tools and agent logins (RFC-0024): the `/agent-logins` and
  `/agent-view` routes, the agent route table, and `mcp` among the package's dependencies.
- **2026-12-27.** GPS in the photographs' files gives a model of photographs its size, up and
  place (ADR-0013): the `positions` job document and server feature, `scale.gps` and
  `frame.georeference` (`sfm/colmap` 13, `datasheet/full` 18).
- **2026-12-27.** Stray pictures: the photograph record's `left_out`, `POST
  /projects/{id}/photos/include` and `strays` in `GET /projects/{id}`.
- **2026-12-27.** A pass has an outcome (`failed`, `partial`, `complete`, and `poor`); a failed solve says
  which way it failed and the node keeps what diagnoses it; a fisheye keeps its focal-length prior
  and a short focal length no longer makes one (`sfm/colmap` 15, `datasheet/full` 19).
- **2026-12-28.** The focal-length test leaves out points behind a camera (ADR-0014,
  `focal.points_left_out`), and two bodies of one make and model get a lens each where the files
  give a serial number (`sfm/colmap` 16).
- **2026-12-28.** A collapsed re-fit is not a measurement, and a singular covariance is computed
  again without weakly tied photographs and with a stray camera's lens held (ADR-0015,
  `focal.refits_failed`, `sfm/colmap` 17).
- **2026-12-28.** A photograph that joins the second registration round on few points is placed
  again from the points that stand without it, and is left out where that does not confirm its pose
  (ADR-0016, `sfm/colmap` 18).
- **2026-12-28.** The focal-length test's sample keeps 30 points of every photograph, and an
  iPhone's cropped picture reads its file's focal length against the 4:3 frame (ADR-0017,
  `sfm/colmap` 19).
- **2026-12-28.** The lens setting is `auto`, `normal` or `fisheye`, and under `auto` a guessed
  lens type that does not place is tried as the other on the matches already made (ADR-0018, `lens`
  in the stats, `sfm/colmap` 20, `datasheet/full` 20).
- **2026-12-28.** The datasheet words a focal-length test whose two re-fits both gave no sound
  result (`refits_failed` 2) as not completed, not as photographs that do not hold the focal
  length (ADR-0015, `datasheet/full` 21). A stored pass's `made_with.json` carries `job`: the
  Studio's and the server's job ids and the server's id (not its label: an unnamed link's label is its address).
- **2026-12-28.** `mesh/openmvs` gives each OpenMVS step its own memory need, fits the depth
  size and point distance to the node, names the step that failed and records each step's peak; a task that ran out of memory is not given to
  that node again (ADR-0019, `mesh/openmvs` 4, `datasheet/full` 22).
- **2026-12-28.** A memory failure takes evidence (Docker's verdict, the cgroup's count); another
  node tries only if roomier, the same node once with a tighter plan; every OpenMVS step is recorded
  (ADR-0020, `mesh/openmvs` 5, `datasheet/full` 23, schema 12; the protocol stays 2).
- **2026-12-28.** The preview, the import and the full pass read a camera's file by one rule, the
  camera solve takes a small `solve` document in place of the preview's snapshot, and what the
  preview placed decides which lens type a maker-guessed camera is tried as first (ADR-0021,
  `sfm/colmap` 21, `datasheet/full` 24).
- **2026-12-28.** A pass delivers what succeeded: the server fails a job only where nothing could be
  delivered, the Studio stores the pass with `product_states`, and an addition that is not made
  leaves the pass as it was (ADR-0022; no schema, protocol or stage version changes).
- **2026-12-28.** `GET`, `PUT /studio-settings` and `studio_settings.json`: the Studio's own
  settings, today "Rented render nodes", off by default.
- **2026-12-28.** A retry resumes from the finished `mesh/openmvs` steps a node keeps; a memory
  failure is remembered by member and cache key; a reduced mesh or an unguided solve is reused only while no
  live node can do better; a node probes its tools again (ADR-0023; schema 12 and protocol 2 stay).
- **2026-12-28.** A project's passes: `GET /projects/{id}/passes`, and `?reconstruction=` on the
  datasheet, the pass's cameras and the findings, to read an earlier pass (no schema, protocol or
  stage version changes).
- **2026-12-29.** A pass keeps a picture of its model: `PUT` and `GET
  /projects/{id}/passes/{reconstruction}/picture`, and `picture` and `picture_stale` in the list of
  passes (no schema, protocol or stage version changes).
- **2026-12-28.** A photograph on few points is judged in every round of the camera solve, and stays
  only where its pose explains half of the points that stand without it, or 15 (ADR-0024,
  `sfm/colmap` 22).
- **2026-12-28.** A node keeps a camera solve's matching database under a step key of its own, and a
  later solve there starts from it (ADR-0025; no schema, protocol or stage version changes).
- **2026-12-29.** `GET /projects/{id}/scale?reconstruction=` refuses a paired phone and takes only a
  finished full pass of the project; the Studio's findings repeat no guessed cause (coach 0.5; no
  schema, protocol or stage version changes).
- **2026-12-29.** A stored preview that says no lens gives its model from its database, a pass says
  why it sent no evidence, the stats say what the weak-photograph rule did, and a matching database
  is not copied where the disk has no room (ADR-0026, `sfm/colmap` 23, `datasheet/full` 25).
- **2026-12-29.** The camera step of a workflow has a working size; the Studio applies it to the
  copies it sends (no schema, protocol or stage version changes).
- **2026-12-29.** `GET /projects/{id}/files/{path}` gives a paired phone the newest finished full
  pass's product files only, and a phone's datasheet names no earlier pass in `product_states` (no
  schema, protocol or stage version changes).
- **2026-12-29.** `mesh/openmvs` leaves out the surface no camera sees and, where the workflow asks,
  what lies outside the volume the cameras look at; the datasheet says both (ADR-0027,
  `mesh/openmvs` 6, the workflow setting `crop_to_subject`).
- **2026-12-29.** The server estimates the asked size of a dense mesh from photographs alone with
  the node's cap; a camera the files do not name counts once when turned on end (coach 0.6); the
  datasheet's line on a lens type taken from the maker's name does not presume a preview
  (`datasheet/full` 26); a locked preview database is waited on for 1 s and said to be locked (no
  schema or protocol changes).
- **2026-12-29.** A pass stored without a viewing copy of its dense mesh gets one when the Studio
  asks for it; the served datasheet names it or says `view_making`, and the stored one is not
  rewritten (no schema, protocol or stage version changes).
- **2026-12-29.** `mesh/openmvs` no longer takes out the surface no camera sees; its own step runs
  only where the workflow asks for the crop, and needs no Open3D (ADR-0028, `mesh/openmvs` 7).
- **2026-12-29.** A node's heartbeat has a thread and a client of its own, and the server keeps a
  lapsed long task for its holder for up to 5 minutes (ADR-0029; no schema, protocol or stage
  version changes).
- **2026-12-29.** The server's database has a write-ahead log and waits for the disk at checkpoints
  only (ADR-0032); an idle connection is kept for 75 s.
- **2026-12-29.** A memory limit reached on one system does not bar a node of another (ADR-0031,
  amending ADR-0020); a node ends a task the server answers with `401`, `403` or `404` for ten heartbeats
  in a row and two leases; storing a pass stops a viewing copy that is being made, which is made again later (no
  schema, protocol or stage version changes).
- **2026-12-29.** A photograph is weak, and judged, on under 100 triangulated points or under a
  tenth of the median of the model's photographs; `sfm_stats.weak` says each judged round's limit
  (ADR-0030, `sfm/colmap` 24).
- **2026-12-29.** The check before a pass names the camera solve "The camera solve"; what it
  covers is unchanged.
- **2026-12-29.** A pass may make only cameras (ADR-0033): a job without depth may name no
  product; `keep_cameras` holds the cameras of a pass that is added to; the `cameras_only` feature;
  the shipped workflow Cameras only (no schema, protocol or stage version changes).
- **2026-12-29.** `GET /projects/{id}/passes/alignment` says how one pass lies in another's frame,
  for the Studio's comparison in 3D (ADR-0034; no schema, protocol or stage version changes).
- **2026-12-29.** Each phase of the camera solve has its own threads, and the stage needs what its
  largest phase needs; `sfm_stats.threads` (ADR-0035, `sfm/colmap` 25).
- **2026-12-30.** A failed camera solve's advice names Camera model where one is set, and Lens
  `auto` for different cameras under an explicit Lens (no schema, protocol or stage version
  changes).
- **2026-12-30.** A full pass hashes, prepares and uploads several photographs at once, up to four
  by cores and memory; the inputs, their order and their bytes are as before (no schema, protocol
  or stage version changes).
- **2026-12-30.** `GET /projects/{id}/phone` gains `latest_job`, and `kind`, `viewing`, `carried`
  and `step` on a product; a failed dense mesh is named as such. The phone app reads the advice and
  the gaps on a project's screen. No route changes its caller.
- **2026-12-30.** A splat above 84 MB gets a viewing copy when the Studio asks for its pass, served
  as the dense mesh's is (no schema, protocol or stage version changes).
- **2026-12-30.** A paired phone may start, add to and stop a pass, off until the owner turns it on
  (ADR-0036): three `POST /projects/{id}/phone/...` routes, `offers` on `GET /projects/{id}/phone`,
  and `phones_run_passes` in the Studio's settings, whose `PUT` now takes either setting alone.
- **2026-12-30.** `add` on the full pass route makes the named product and what the pass holds, not
  the workflow's other products, from the Studio as from a phone.
- **2026-12-30.** The card's picture keeps the best there is: `of=preview` on the thumbnail route,
  and the picture of the newest pass with a product after a pass without one.
- **2026-12-30.** The project's history names the paired phone that started or stopped a pass.
- **2026-12-30.** A project's export leaves out the viewing copies of the dense mesh and the splat.
- **2026-12-30.** Several lenses are a finding only where the photographs of all but the most used
  one are two or more and 1 in 25 of the set (coach 0.8; no schema, protocol or stage version
  changes).
- **2026-12-30.** Texts no longer show precision or agreement as accuracy: the GPS size states how
  far positions and model differ, the estimate of up carries no percentage, the markers' size says
  what a small marker does to a large scene, reprojection errors carry their picture size, a pass
  with no caveat reads "Photographs placed", and the ruler's surveyed points are check points
  (`datasheet/full` 27; stored values, API fields and the ruler's version are unchanged).
- **2026-12-30.** A program found in a file runs natively, from the folder `RECCE_TOOLS_DIR` names
  first; `ReconstructMesh` is always given its point distance; results name their program
  (ADR-0046; `mesh/openmvs` 8, `datasheet/full` 28, the output `splat_stats` and its feature).
- **2026-12-31.** `GET /about` and `GET /licences`, the Studio's own token only; the list of parts and
  its command are `recon.licences` (no schema, protocol or stage version changes).
- **2026-12-31.** `POST /projects/{id}/jobs/{job_id}/retry`, `retry` in the job list and `receiving`
  on an open run (no schema, protocol or stage version changes; the phone reads none of them).
- **2026-12-31.** `PUT`, `GET` and `DELETE /projects/{id}/check-points`: surveyed check points are a
  project's, and the error at them is computed in the Studio's service (ADR-0048; no schema,
  protocol or stage version changes). The served datasheet's "No accuracy check" line says what the
  check points say where they are given.
- **2026-12-31.** `installed` in `GET /about` and `installation` as a `from` of `GET /licences`;
  `words`, `misfit`, `near_line` and `pixels` in the check points' answer; two new `409`s, of the
  end of a receiving run and of a retried addition; the ruler is version 0.6 (no schema, protocol
  or stage version changes; the phone's contract is unchanged).
- **2026-12-31.** `GET /projects/{id}/check-points/photographs`, `GET
  /projects/{id}/photos/{run_id}/{photo_id}/region` and `GET /projects/{id}/marker-sheet`, to see
  check points and the scale sheet on photographs; the check points' rows carry `at` and
  `survey_at` (ADR-0048; no schema, protocol or stage version changes).
- **2026-12-31.** `PUT /projects/{id}/check-points/roles`, `roles` and `placement` in the check
  points' answer, the size state `from-points`, `scale.points` in a pass's record and
  `placement.json` in a model export (ADR-0049; the ruler is version 0.7; no schema, protocol or
  stage version changes; the phone reads one new value of the size's state).
- **2026-12-31.** `GET`, `PUT` and `DELETE /projects/{id}/check-points/marks`, `GET
  .../marks/point` and `GET .../check-points/observations.csv`; `references/check_points/marks.json`;
  the observations file may be empty; every label has a role (ADR-0050; no schema, protocol or
  stage version changes; the phone's contract is unchanged).
- **2026-12-31.** `GET`, `POST`, `PATCH` and `DELETE /projects/{id}/bars` and `GET`, `PUT` and
  `DELETE .../bars/{bar_id}/ends/{end}`; `references/bars/bars.json`; `bars` in the scale answer,
  the size state `from-bars` and `scale.bars` in a pass's record (ADR-0051; no schema, protocol or
  stage version changes; the phone reads one new value of the size's state).
- **2027-01-01.** `lengths` in the check points' answer and `GET /projects/{id}/known-lengths`
  (ADR-0052; no schema, protocol or stage version changes; the phone's contract is unchanged).
- **2027-01-01.** `GET /projects/{id}/photos/{run_id}/{photo_id}/target-centre`, and `centred` in
  the marks of surveyed points and bar ends, their routes and their two files (ADR-0053; the files
  stay format 1, and a Studio without it refuses a file that holds the key).
- **2027-01-01.** `GET`, `POST`, `PATCH` and `DELETE /projects/{id}/shapes`, with `cancel`,
  `retry` and `outline`, and `GET /projects/{id}/measurements.csv`; the `shapes` table; project
  schema 6 while a project holds a shape; `measurements.csv` in a model export (ADR-0054; no stage
  version or server protocol changes; the phone's contract is unchanged).
- **2027-01-01.** Where one GPS fit fails, photographs of several flights get one height each
  ([ADR-0055](ADR-0055-one-gps-height-per-flight.md); `scale.gps.flights`), and the corners of the
  printed markers are read in the cameras' pixels, half a pixel from before (`sfm/colmap` 27,
  `datasheet/full` 29).
- **2027-01-01.** The preview's evidence counts every piece and is read per camera, and a guessed
  lens type that gives a poor pass is tried as the other, the better kept
  ([ADR-0056](ADR-0056-a-poor-pass-tries-the-other-lens-type.md); `placed_photos` in the solve's
  document; `sfm/colmap` 27, `datasheet/full` 29).
- **2027-01-01.** Photographs that say nothing start as a known camera of their size, and a camera
  mapped with one radial term is given `OPENCV` where the photographs tell it
  ([ADR-0057](ADR-0057-a-camera-is-not-held-to-one-radial-term-it-does-not-have.md); `sfm.cameras` gains
  `same_size_as` and `lens_upgrade`; `sfm/colmap` 27).
- **2027-01-01.** A GPS result by flights says a drift sideways over 1 m and counts photographs
  with no time apart (ADR-0058; `scale.gps.flights.untimed`; no stage version change).
- **2027-01-01.** A pass may name its render node
  ([ADR-0059](ADR-0059-a-pass-may-name-its-render-node.md)): `params.node`, the `job_node` feature,
  `POST /jobs/{job_id}/automatic`, `key` and `nameable` of `GET /nodes`, `node` of a job and
  `waits_for_node` of its stages, the Studio's `runs-on` and `automatic` routes, `node` of
  `full-pass`, `runs_on` in a project's record; server database schema 13; no protocol or stage
  version change; the phone's contract is unchanged.
- **2027-01-01.** A camera solve from photographs alone places its cameras twice, and a third time
  where the two differ
  ([ADR-0060](ADR-0060-the-cameras-are-placed-twice-and-a-third-time-where-the-two-differ.md);
  `sfm.placing`; `sfm/colmap` 28, `datasheet/full` 30).
- **2027-01-01.** Precise GPS (RTK) enters the camera solve, and a flight straight down without it
  is warned of ([ADR-0061](ADR-0061-precise-gps-enters-the-camera-solve.md); the positions
  document's `std_m`, the `precise_positions` feature, `sfm_stats.positions` and `bend_risk`,
  `gps.precise` in the record; `sfm/colmap` 29, `datasheet/full` 31).
