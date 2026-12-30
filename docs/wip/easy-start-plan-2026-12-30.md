# Easy start (0.2, point 4): plan

> Draft of 2026-12-30, from reading the code; nothing in it was run unless it says so. The decisions are in the [version 2 plan](v2-plan-2026-12-26.md).
>
> Owner, 2026-12-30, after this was written: **Windows is 0.3**, so section 6, pieces W1, W2 and W10 and
> every Windows row wait for it; a second computer in the app is not in 0.2; the Mac and Linux packages
> use `hdiutil` and `dpkg-deb`; CI jobs on Mac and Linux run before a release or by hand.

## Recommendation

1. **Keep three processes (Studio, server, node) and let the Studio's service supervise the other two**, linked on loopback. Electron still has one child. The supervisor is Python, so pytest and CI can test it on all three systems.
2. **Link them through the existing pairing routes**, using the local server's owner key. No new unauthenticated route.
3. **Downloads live in the Python service, driven by one list in the wheel**, `src/recon/tools/downloads.json`.
4. **Fix before any download works:** a program in the tools folder is run through Docker today, not natively (`src/recon/stages/mesh_openmvs.py:461-464`, `:398`).
5. **Linux: a `.deb`** (plus a `.tar.gz`). **Windows: a per-user installer, marked preview.**

Two premises to correct:
- **CutMesh is not only in Recce's image.** It is Recce's own Python (`mesh_cut.py:52-76`, numpy and trimesh), run in the stage process (`mesh_openmvs.py:231-239`, `own=own`). The native path runs it unchanged.
- **"Other nodes get everything from their Studio" covers only Recce today.** I found no OpenMVS or Brush in the node install scripts (search of `scripts`).

## 1. What a Studio computes alone today

- **Alone:** import, develop, export, measure; the preview (pycolmap in the Studio process, `preview/session.py:28`, `:586-640`, with its surface from depth maps, `surface.py`); the coach, as a stage child (`service/agent_view.py:405`).
- **Not alone:** the full pass (cameras, textured or dense mesh, splat). It needs a linked server (`service/app.py:4204-4209`, "no Recce server linked"), and the work is leased by a node.

| | (a) three processes | (b) Studio runs the stages |
|---|---|---|
| Code | Supervisor, linking | A second full-pass path: products, cache, retry and resume (ADR-0023), memory failures (ADR-0020), progress |
| Disk | Photographs and results also in the server store and node cache | Less |
| Add a computer later | The server is already there | Rework |
| Checkout behaviour | Same | Diverges |

**Choose (a).** (b) is cheaper only on disk.

**What (a) does:**

| Topic | Behaviour and change |
|---|---|
| Start | The Studio starts the server, waits for health over its pinned certificate, links, then starts the node. Each child runs under a parent-pipe watcher like `apps/desktop/python/supervised.py`, moved into `recon` so Python can use it |
| Quit | A pass held by the local server is now cut, but activity reports only `full_pass_send` (`service/activity.py:256`). Add kind `local_pass`. Stop order: node (hands its task back), then server. Raise `STOP_MS` (`main.mjs:19`, 30 s), since a stage gets 20 s (`child.py:31`) |
| Crash of a child | Restart, at most 3 in 5 min, as the shell does for the Studio (`service.mjs:163`) |
| Crash of the app | Pipes close and the children stop. Whether the pass resumes without spending an attempt is **not verified**; needs a test |
| Sleep | Server and node sleep together; the server renews leases after a clock jump (`coordinator.py:2101`). Keep-awake: section 4 |
| Updates | All three come from one bundle, so no skew. An older app meeting a newer `server.sqlite` is refused (`SchemaError`); the Studio must still open and say so |
| Data | `<studio home>/local/{server,node,agent.toml,link.json}` and `<studio home>/tools/`. Never the defaults `~/.cache/recce/server` (`server/config.py:16-18`) or `~/.config/recce/agent.toml`. "Where projects go" stays the catalog step of the setup |
| Server already linked | It stays the default. Local compute is not added as default; offer "This computer also computes" in Settings |
| Node already installed here (`agent.toml` exists) | Do not start a second node; say so. Two would each size themselves to the whole allowance |
| Server already installed here | No conflict: own folder and a free port, not 8711. `service/nodes.py:51-61` reads the installed server's owner key; it must take the folder as an argument |
| Phones | Unchanged: they reach the Studio only. The local server stays on loopback |

## 2. Linking without a pairing step

1. The server keeps its default loopback bind and TLS (`server/__main__.py:529-548`), with `--dir <home>/local/server`.
2. The Studio reads `owner.key` in that folder and calls `POST /server/v1/pairing/start` (roles `studio` and `node`), then `POST /pair` (`server/app.py:850-912`). This is what `recon server pair-code` does.
3. It stores the Studio link as usual (`servers.add`), the node token in `local/agent.toml` (0600), and the link's id in `local/link.json`. No change to the link format.
4. On a 401 it pairs again with `replaces`.

Pairing guards nothing less elsewhere: `pairing/start` still needs loopback and the owner secret (`server/app.py:839-848`, `server/access.py:38-41`). On Windows 0600 means nothing; privacy rests on the user-profile ACL (accept and document).

## 3. The two downloads

### The list (one source)

`src/recon/tools/downloads.json`, package data (`pyproject.toml:66` packages `src/recon`):

```json
{"schema": 1,
 "programs": {"openmvs": {
   "version": "2.4.0", "licence": "AGPL-3.0", "page": "<release page>",
   "platforms": {"macos-arm64": {
     "url": "...", "size": 68347008, "sha256": "...", "format": "zip",
     "executables": ["<paths inside the archive>"], "bin": "<folder inside>",
     "unpacked_size": 0}}}}}
```

Platform keys equal `dist_platforms.PLATFORMS` (`scripts/dist_platforms.py:51-62`) plus `windows-x86_64`.

| Program / platform | Size (bytes) | sha256 |
|---|---|---|
| OpenMVS macos-arm64 | 68347008 | 3d4c616c97031b1ab6e2eecb0ddd5614fb99513c0782a32c9350602faf38799b |
| OpenMVS linux-x86_64 | 165398013 | 7104ae1ddd6ca38fbca9e0e4a70b20af59e21e0b497eb7181c864fbf38ca8d00 |
| OpenMVS windows-x86_64 | 22363227 | 0c31660c15c9ebc4c106873cf67564d9570d404aef7a6403451da1b6178b2167 |
| Brush `brush-app-aarch64-apple-darwin.tar.xz` | 41447012 | 65b2631398c839be3c1d4d7160fe2326389dec87830aac0710985e6690a1048c |
| Brush `brush-app-x86_64-unknown-linux-gnu.tar.xz` | 44242224 | 4f0f9a8785d1951c62df26aae247c02c5bba32b00f40b06df4e1c9b867399e20 |
| Brush `brush-app-x86_64-pc-windows-msvc.zip` | 158791348 | b68e3e9cf052d51bf3ee30776fa5a364de7f2ba13b58443128ff797bb7bcfcd6 |

Sizes and Brush hashes are as the GitHub release API states them ; no archive was downloaded. The implementer confirms every row from the file.

**Readers:** the service (offer, install), the node (which folder), the stage (version for the report), tests, the release check.

**Relation to `dist_platforms.py`:** that one is build time (what goes into the bundle, checked against `SHA256SUMS` and `uv.lock`, `:128-161`); this one is run time on the person's computer. Share only the platform names, with a test that the keys agree. Do not merge.

### Versions, updates, rollback

- Installed at `<home>/tools/<program>/<version>/`, with `installed.json` (program, version, platform, archive sha256, files) written last. That file is how Recce knows the version; it never asks the program.
- A new list names another version: nothing is fetched until a model needs it and the person clicks. The old one is not used in the meantime, since it was not tested with this build. Preview and everything else work.
- Keep the newest previous version and remove older ones after a successful install. A rolled-back app finds its own version, or offers the download again.
- The report: today I found no tool version in the datasheet. Add `tool: {name, version, source}` to `mesh_dense_stats`; `source` is download, path, or image (label `org.recce.openmvs.commit`, `infra/openmvs/Dockerfile:26`). The splat stage has no statistics output; add an optional `splat_stats`, sent only to a server that lists the feature (`Stage.output_problems` rejects unknown names).
- **Reuse ignores the tool version.** The cache key is stage, stage version, inputs, params (`stages/__init__.py:141-149`), and step marks compare arguments only (`mesh_openmvs.py:323-339`). Put the version in the step mark, and require a stage-version bump when the list changes a version (a test holds the two together).

### Where offered

- At the first model that needs it: the full-pass start answers `409 {"code": "programs_needed", "programs": [...]}`, the page shows the download dialog, then starts the same pass by itself.
- Also in Settings, "Programs" (state, version, size, remove).
- Only for the local server link, only when the service runs under the app (`--local-compute`), owner token, loopback caller. A browser on a source checkout and every other node never download.
- A phone capture with depth needs nothing: its default is `mesh_textured` (`fullpass.py:721-730`, Open3D, bundled). Photographs only need OpenMVS.
- Splat is offered only where the node has a backend: `mps` or `cuda` (`stages/__init__.py:306`). `cuda` means `nvidia-smi` (`capabilities.py:350-361`), so AMD and Intel GPUs on Linux and Windows get no splat.

### Handling

| Case | Rule |
|---|---|
| Source | `https` only, from the listed address; redirects followed only to GitHub's asset host |
| Space | Check free space for archive plus unpacked size before starting |
| Interruption | `.part` file, resume with `Range`; full-file hash at the end |
| Wrong size or hash | Delete, say so, unpack nothing |
| No network | "Could not reach GitHub. Try again"; nothing else affected |
| Paths | Reject absolute paths, `..`, and links that leave the folder. `tarfile` with `filter="data"`; check zip entries by hand |
| Execute bit | Set it on the listed executables (Python's zip extraction drops it) |
| Quarantine | Python downloads are not normally marked. Still check `com.apple.quarantine` after unpacking and clear it on the verified files. Behaviour under the signed, hardened app is **not verified** |
| Atomicity | Unpack to `<version>.tmp`, rename, write `installed.json`; then restart the idle node (it otherwise re-probes only every 600 s, `runner.py:77`) |

### Running natively (`mesh_openmvs.py`)

- `_runner` (`:459-486`) checks only `PATH`; a tools-folder hit falls to `docker run`. Change: resolve through `tool_path`; a file means native, and `_stepper` (`:398`) uses its folder instead of bare names.
- Order for the app's node: the listed download first, then PATH, then the image. Today PATH wins (`capabilities.py:54-65`), and only the packaged Mac app restricts PATH (`service.mjs:60`).
- `TOOLS` hard-codes the Mac Brush folder and has no `.exe` (`capabilities.py:28-32`).
- **Memory limit:** the container gives a hard cap (`:468-471`). Natively, `_limit_bytes` (`:79-84`) still plans, and enforcement is the agent watching the whole process tree every 0.5 s (`child.py:277-285`, limit from `runner.py:919-925`), plus the macOS critical-pressure stop (`child.py:296-303`). So Mac and Linux keep a limit, a softer one. Windows has none (section 6).
- **Threads:** the container gets `--cpus` (`:472-473`). Natively pass `--max-threads` from `RECCE_THREADS`.
- **Isolation lost:** no network block, no dropped privileges, no read-only input (`:476-483`). Record it in the ADR.
- `InterfaceCOLMAP` prefers `.bin` over `.txt`; the native branch already replaces `sparse/` with the text model (`:500-502`). Keep that.

### Compatibility with the listed versions

Every option the two stages pass exists in the listed versions (read from source at those tags, not run).

| Program | Passed by Recce | In the listed version |
|---|---|---|
| InterfaceCOLMAP | `-i -o --image-folder` (`:514-516`) | yes |
| DensifyPointCloud | input, `--resolution-level --max-resolution -w` (`:148-150`) | yes |
| ReconstructMesh | input, `--min-point-distance` (only when not 2.5), `-w` (`:171-173`) | yes, **default is 1.5** |
| TextureMesh | input, `-m -o --export-type glb --decimate -w` (`:185`, `:528-531`) | yes |
| Brush 0.3.0 | path, `--total-steps --max-resolution --export-every --export-path --export-name` (`splat_brush.py:37-45`) | yes |

`--sub-scene-*`, `--adaptive-sigma`, `--canonical-rescale` and `--max-edge-scale` are not passed.

- **The point distance.** Recce omits `--min-point-distance` at 2.5 (`:171`, `memory.py:83`), taking that for OpenMVS's default. Both 2.4.0 and Recce's image say 1.5 (`--help`, 2026-12-30), so the mesh step runs finer than its memory estimate assumes, on every node today. Always pass it, and measure the need at the distance that is passed.
- **The filter of the depth maps.** `--postprocess-dmaps` is 0 by default in 2.4.0 and 4 in Recce's image. Measured against a laser scan, it does not explain why 2.4.0 is less accurate; leave each version its own.
- File formats: 2.4.0 writes GLB with the texture as a separate file; `:537-539` loads and re-exports it embedded. Output names match what Recce reads. Brush only warns when an export fails; `splat_brush.py:48` already checks the file.
- The memory coefficients were not measured on these builds.

### Release check

`scripts/check_downloads.py`, per program and system: address answers; size and sha256 match; unpack with the app's own installer; run Recce's stage on a small generated set; check outputs.

| Part | CI can run | By hand |
|---|---|---|
| Address, size, hash (all six) | yes, one Linux job, about 500 MB | |
| OpenMVS stage | Linux x64, macOS arm64, Windows x64 hosted runners (CPU) | |
| Brush stage | no GPU on Linux or Windows hosted runners; macOS runner Metal support **not verified** | on real hardware, recorded in the release notes |

Run on the release tag or by hand, not on every pull request.

**A vanished or replaced file:** old builds cannot install it (the hash refuses a replacement); installed copies keep working. The app says "The maker no longer offers this file. Update Recce." There is no mirror, by the owner's rule. Scheduled address checks would give early warning.

## 4. Battery

Today: a node rests on battery and 60 s after (`conditions.py:46-51`); the server gives it nothing (`coordinator.py:2212-2213`) and says "X is resting (on battery)" (`:1041-1047`); a running task is handed back below 40% (`conditions.py:61-72`); sleep is blocked only on mains (ADR-0039).

**Smallest rule change (server decides, since only it knows the other nodes):**
- The app's node is marked "last resort". Its lease request adds `battery_if_alone: true` when resting only for battery and at 40% or more.
- If no other paired node that is live, not paused and not resting can run the task, the server leases it, answering `on_battery: true`. The node then does not hand it back (`runner.py:773-775`).
- Keep the 40% floor. Because the field is not sent below it, there is no lease-and-hand-back loop.
- Block idle sleep while such a task runs on battery; without this a Mac sleeps mid-pass.
- The pass shows "Working on battery"; below 40%: "Waiting for power".

Rejected: starting the app's node with `--on-battery` always, which also uses battery when another computer could do the work.

"Short of memory" rest stays (`conditions.py:52-59`); the pass must name it.

## 5. Linux packaging

**`.deb`**, built with `dpkg-deb` from the `@electron/packager` output; no new npm or Python package. It installs by double-click on Ubuntu and Debian, adds the menu entry, declares system libraries (CI installs `libegl1 libgl1 libgomp1`, `ci.yml:30`) and can set up Chromium's sandbox in its install script. A `.tar.gz` serves other distributions, unsupported.
- AppImage rejected: needs the execute bit set by hand, often an extra FUSE library, and Electron's sandbox fails under it on recent Ubuntu. These are from my knowledge, **not verified here**.
- OpenMVS 2.4.0's Linux programs need glibc 2.38 and Brush's 2.35, so state Ubuntu 24.04 or newer. On an older one Recce says so and offers no download.
- Closing the window quits on Linux (`main.mjs:406`); the quit question covers running work.

**Mac, so only a certificate remains:** the `.dmg` (with `hdiutil`), a CI build of the app, and a release-set update feed are not built (RFC-0023:328, :365).

## 6. Windows

| Where | Problem | Smallest change |
|---|---|---|
| `project/moves.py:13` | `import fcntl`; the Studio cannot start | `try/except: fcntl = None` (`getattr` at `:109`, `:140` then works) |
| `project/store.py:164-177` | `fsync` on a read-only file handle fails on Windows (my knowledge; CI proves) | Open files for writing there; skip folders |
| `share/access.py:48-52` | Opens a folder to fsync it, unguarded | Return on Windows |
| `stages/child.py:151-154` | Kills only the child; OpenMVS or Brush live on | Job Object via `ctypes`, kill on close |
| `child.py:167` | Never asks to stop, since the process list is empty (`:51-79`) | On Windows always send `stop` first |
| `child.py:51-79`, `:286-288` | **No memory limit at all** | Job memory limit and usage; map its failure to `StageMemoryError` |
| `apps/desktop/python/supervised.py:15-16` | `raise_signal(SIGTERM)` may not wake a blocked server loop (**not verified**) | Test; fall back to the server's own shutdown call |
| `service.mjs:11` | Packaged Python path is `engine/bin/python3` | `engine\python.exe` on win32 |
| `service.mjs:13`, `:53-63` | Windows default encoding is not UTF-8; `-I` ignores `PYTHON*` variables | Add `-X utf8`, and `PYTHONUTF8=1` for stage children |
| `capabilities.py:28-32` | No `.exe`, Mac Brush folder | Per-platform paths from the list |
| `conditions.py:87-99` | No sleep block | `SetThreadExecutionState` |
| `importing.py:369-375`, folder browser | Only `/media`, `/mnt`, `/Volumes`: no SD card or D: drive, and probably none for "where projects go" | Add drive letters as places |
| `server/__main__.py:97-108` | `chmod` cannot take effect; a message at every start | Skip on Windows |
| `server/service.py`, `agent/settings.py:193` | No service file | None: the app supervises |
| `scripts/dist_platforms.py:51-62` | No Windows platform | Add triple and `win_amd64` tags |
| `scripts/package.mjs:22`, `:79`, `:124` | Mac only | Separate Windows and Linux scripts |

Already fine: home lock (`home.py:87-100`), pending-file lock (`pending.py:396`), power and memory readings (`capabilities.py:78-98`, `:239-253`), `fcntl` in `network.py:50` (Linux only), `resource` (`mesh_openmvs.py:60-63`), `getuid` in `mesh_openmvs.py:465` (guarded).

This table comes from reading and targeted searches, not from running on Windows. File replacement while open, long paths and reserved names can surface only in CI.

**CI on a Windows x64 runner can prove:** wheels install and import; Studio, server and node start and link; a preview on a generated set; a full pass with the makers' OpenMVS; cancel leaves no process; a stage over its limit is stopped; the installer builds, installs silently and starts. **It cannot prove:** splat, battery, sleep, the tray, SmartScreen, cards.

**Virtual machine on Apple silicon:** it runs Windows on ARM. Open3D and pycolmap have only `win_amd64` wheels (`uv.lock:1768`, `:2123`). Windows 11 on ARM emulates x64 programs, so the x64 build may run; whether these libraries do (vector instructions) is **unverified**, and I have no evidence either way. Expect no splat there, and speed that says nothing about real hardware. A pass in the VM does not prove x64. "Preview" is the right label.

## 7. What the person sees

| Step | Screen | Failure |
|---|---|---|
| Install | Drag to Applications / double-click `.deb` / run installer | Unsigned: macOS refuses a downloaded unsigned app; Windows shows SmartScreen. Document until signing |
| First open | "Set up Recce": Where projects go; on a Mac, Permissions; Phone (optional). The Rendering and Nodes steps become one line: "This computer makes your models" | A Studio already runs: today's window. Local server or node fails: the Studio opens, a banner says "This computer cannot make models: <reason>. Try again" |
| Add photographs | Import, preview, gaps | As today |
| "Make the model" (photographs only, first time) | "Recce needs OpenMVS, a separate free program (AGPL-3.0) from its makers' page on GitHub. Version 2.4.0, N MB. Download / Not now" | Not now: back to the project, everything else works |
| Downloading | Progress, size, Cancel; then "Checking", "Installing", and the pass starts by itself | No network, disk full, interrupted (resumes), wrong checksum, file gone: one sentence each with Try again |
| Splat | Same dialog for Brush when a splat is asked | No suitable GPU: "This computer cannot make splats", no download offered |
| Running | Stage, percentage, menu-bar mark, "Working on battery" | "Waiting for power" below 40%; "Waiting: this computer is short of memory" |
| Too small | "This computer does not have enough memory for this model (needs about X GB)" | ADR-0039: an 8 GB laptop on defaults cannot make a dense mesh |
| Quit while running | "A full pass of X is running. Keep running / Stop and quit (it continues from finished steps next time)" | |
| Done | Notice, then the model | A stage fails: what was made is delivered (ADR-0022), with the reason |

## Contracts to freeze first (piece W0)

1. `downloads.json` schema above, and `installed.json`.
2. `recon.tools`: `state(home)`, `install(name, home, progress, cancel)`, `bin_dir(name, home)`.
3. Environment for the app's node: `RECCE_TOOLS_DIR`, `RECCE_AGENT_CONFIG`; tools resolve from the list first.
4. Folder layout under `<home>/local/` and `<home>/tools/`.
5. `recon studio --local-compute` (what the shell passes).
6. Routes: `GET /programs`, `POST /programs/{name}/download`, `DELETE /programs/{name}/download`, progress on the event stream; `409 programs_needed`.
7. Lease fields `battery_if_alone` and `on_battery`; a `battery_if_alone` server feature.
8. Activity kind `local_pass`.

## Work pieces

Each lane of concurrent implementers needs its own worktree; one pull request for the batch.

| # | Work | Files | Proven by | After |
|---|---|---|---|---|
| W0 | List, schema, loader, names | `src/recon/tools/{__init__.py,downloads.json}` | Schema test; platform keys agree with `dist_platforms` | |
| W1 | Studio and server import and write on Windows | `project/moves.py`, `project/store.py`, `share/access.py`, `server/__main__.py` | Unit tests with `fcntl` absent; Windows CI | |
| W2 | Windows process control and memory limit | `stages/child.py`, new `stages/winjob.py` | Grandchild dies on cancel; over-limit stage stopped | |
| W3 | Downloader and installer | `tools/install.py` | Local HTTP server: resume, bad hash, path escape, links, execute bit, full disk | W0 |
| W4 | Tool resolution, native OpenMVS, explicit distance, versions, reuse | `agent/capabilities.py`, `stages/mesh_openmvs.py`, `splat_brush.py`, `stages/__init__.py`, `datasheet.py`, `server/coordinator.py` feature list | Tools-folder program runs without Docker; command lines; `tests/test_openmvs_real.py` against 2.4.0 | W0 |
| W5 | Battery rule and sleep block (all three systems) | `agent/conditions.py`, `runner.py`, `server/app.py`, `server/coordinator.py`, `agent/settings.py` | Two nodes: the other wins; alone: leased; below floor: not; older peers | W4 (same `coordinator.py`) |
| W6 | Supervisor and linking | new `src/recon/local/`, `cli`, `service/__main__.py`, `service/nodes.py`, `service/activity.py`, `service/app.py` | Start, link, restart, quit, existing link, existing node; full synthetic pass | W0 |
| W7 | Program routes and `programs_needed` | new `service/programs_api.py`, `service/app.py` | Refused without `--local-compute`, without owner token, from the network | W3, W6 |
| W8 | UI: dialog, Settings, setup steps, battery and failure texts | `apps/studio/` | `make ui` | W7 contract |
| W9 | Shell: flag, quit text, stop time, win32 paths | `apps/desktop/{main.mjs,lib/,python/,tests/}` | Desktop `node --test` | W6 contract |
| W10 | Windows places | `service/importing.py`, `browse.py` | Drive letters listed with a stand-in | |
| W11 | Packages: `.deb`, `.dmg`, Windows installer | `scripts/dist_platforms.py`, `apps/desktop/scripts/` | Build on each system; installed app starts and links | W6, W9 |
| W12 | Release check and CI jobs (**needs the owner's go: it changes the gate**) | `scripts/check_downloads.py`, `.github/workflows/` | Its own run | W3, W4, W11 |
| W13 | Documents | below | `make docs`, `make docs-check` | with each piece |

**Side by side:** W1, W2, W3, W10 and W4 touch separate files and can start together after W0 (W10 and W1 need nothing). W6 can run with them. Then W5, W8, W9 together; W7 after W6 (both edit `service/app.py`); W11, W12 last.

**Do first:** a short spike that runs the whole flow from a checkout on Linux or Mac with the downloaded OpenMVS (W4 and W6), and W1 plus a Windows runner early, since Windows is the largest unknown.

## Documents and ADRs

- **ADR-0043:** the app runs Studio, server and node; supervision, linking, folders, existing installs.
- **ADR-0044:** the download exception, the list in each build, no lookup of "latest", no mirror, native programs without container isolation.
- **ADR-0045:** battery for the only computer (adds to and partly supersedes ADR-0039).
- `docs/LICENSING.md`: rule 1 (lines 33-36) says "installed by the user"; add the app's click-to-fetch from the maker; add Brush, and keep Recce ships neither. Whether fetching an AGPL program this way carries any duty is **not reviewed by anyone**.
- `docs/rfc/RFC-0023-studio-desktop-app.md`: line 53 (old download rule), 226-233 (server and node copied out and installed: replaced), 261-264 (tools are the user's installs), 259 (platforms), 101-105 and the activity table, 370-387 (Windows order).
- `docs/adr/RC-TA.md`: components (supervisor, tools), engine-api, server-api, agent-stage, ADR map.
- `docs/guide/{desktop-app,install,render-nodes,troubleshooting}.md`, `AGENTS.md` layout, the v2 plan, `mkdocs.yml`.

## Risks

1. **Quality:** by the owner's table the app's default mesh is clearly worse than the image's. The report must name the version.
2. **Disk:** photographs and results also sit in the local server's store and the node's cache, on the system disk even when projects are on another. ADR-0009 keeps server data until deleted. I did not verify what the Studio can clear; decide a cleanup before release.
3. **Memory:** half of a laptop's memory (ADR-0039) rules out dense meshes on 8 GB, with no second node to turn to.
4. **Windows** is untried end to end, including OpenMVS 2.4.0 there (its zip is far smaller, so it may need a runtime that is absent) and Brush's archive layout.
5. **Bundle size** about 1 GB (RFC-0023:247); the licence audit of the bundled libraries is not done (`:265-268`) and binaries are now to be distributed.
6. **Home shared with `recon studio`:** a checkout run sees the local link with no server behind it. Label it "This computer (runs with the Recce app)".
7. **Upload cost:** the local path still copies every photograph over loopback.

## Questions for the owner

1. **Is "add another computer" part of 0.2?** The app carries no node install kit (RFC-0023:269-270), and the local server is loopback only. *Recommendation: no. Ship phone plus this computer; other computers keep the current route until after 0.2.*
2. **Approve the packaging tools:** `dpkg-deb` and `hdiutil` (system tools), and Inno Setup for the Windows installer (a new build tool; a zip needs none but is not "install one app"). *Recommendation: approve all three.*
3. **Approve CI jobs on Windows and macOS runners, on release tags and by hand only?** Without them Windows ships untested. *Recommendation: yes.*

## Not verified

- Nothing was run: no build, test, download or stage.
- Archive contents and inner folder names for all six downloads; runtime dependencies of the Windows ones.
- Windows behaviour in section 6 marked as such; emulation on ARM; Linux packaging claims; quarantine under a signed app; resume after a crash of the whole app.
- `service/app.py`, `coordinator.py`, `runner.py`, `browse.py` and `moving.py` were not read whole; the Windows search may have missed cases.
