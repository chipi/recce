# Open rows checked against the code (2026-12-31)

Working note: each row of two older lists that had no closing mark, checked against the tree on
2026-12-31. The lists are [the open items of 2026-12-24](open-items-2026-12-24.md) and
[the plan for version 2](v2-plan-2026-12-26.md). What is still to do is carried into
[open work](open-2026-12-31.md).

Verdicts: **BUILT**, **OPEN** (nothing in the code does it), **PARTLY**, **DROPPED**, **PAUSED**,
**CANNOT TELL** (the answer is on a machine, a screen or in a record this check does not reach).
"Built, not tried" is PARTLY. Nothing was run: no test, no service, no device.

Paths: `S/` is `src/recon/`, `UI/` is `apps/studio/src/`, `IOS/` is `apps/ios/Sources/`. "Notes 0.2"
is [the release notes](../releases/0.2.md). "v2 record" means a later section of the plan for
version 2 says so and the code cannot show it.

## A. The open items of 2026-12-24

| Item | Heading | Verdict | Evidence |
| --- | --- | --- | --- |
| TLS on the server and the storage layout | Order of the larger items | BUILT | `S/tlspin.py`, `S/project/layout.py` |
| Invitation as a QR code | Order of the larger items | OPEN | no QR in `UI/lib/InviteStudio.svelte` |
| Rename a server in the Studio | Order of the larger items | PARTLY | route in `S/service/servers_api.py` (`server_rename`); no caller in `UI/lib/api.ts` |
| A friend's machine across a network | Order of the larger items | PARTLY | built, no record of the trial |
| Server installed by one line: routes, and the Studio offers the line | Order of the larger items | BUILT | `S/service/install.py`, `UI/lib/setup/RenderingStep.svelte` (`serverLine`) |
| Server install on a fresh Linux machine | Order of the larger items | CANNOT TELL | tests in `tests/server/test_server_install.py`; no record of a real machine |
| The Studio starts no server or node itself | Order of the larger items | BUILT | ADR-0043, `S/local/supervisor.py` |
| First-run setup: "Ask now" pressed, seen on Linux | Order of the larger items | CANNOT TELL | button in `UI/lib/PermissionsAsk.svelte` |
| Storage in Settings: a real second disk and a network share; Discard and Confirm in a browser | Order of the larger items; Storage and settings | PARTLY | `UI/lib/StorageRows.svelte`, `MoveDialog.svelte`; no record of a trial |
| Usage and privacy: the server and nodes updated | Order of the larger items | CANNOT TELL | v2 record: builds deployed since |
| Stages outside the dense-mesh container have no sandbox | Order of the larger items | PARTLY | child process with limits (`S/stages/child.py`); no network or file sandbox |
| The desktop app | Order of the larger items | PARTLY | `apps/desktop/`; not signed, Windows not served (notes 0.2) |
| An advisor's review towards production grade | Closing review | BUILT | v2 record, "The system reviewed, and a stop" (three reviews) |
| Capture advice leads with "tilt the camera" | Scientific review | BUILT | `S/advice.py` (`_parallel`, `tilt`) |
| Wording for markers that disagree | Scientific review | BUILT | `S/project/scale.py` (`disagreement`); no "True size" in `S/` or `UI/` |
| A real tripod capture; real RAF, CR3, ORF, RW2, DJI and Insta360 files | Scientific review | PARTLY | built, no record of real files |
| The server and a workflow setting send `port`, `lens`, `guided` | Scientific review | BUILT | `S/workflows.py` (`port`, `lens`), `S/server/coordinator.py` (`SFM_JOB_PARAMS`, `guided`) |
| Courtyard accuracy varies between runs | Scientific review; Decisions of 2026-12-26 | BUILT | `S/sfm.py` (`_guard`, `_place_again`) |
| `ios-capture-ui` onto `main` | Landing | BUILT | `origin/ios-capture-ui` is an ancestor of `origin/main` |
| End the old plain-HTTP logins on the real server | Fixes found while testing | CANNOT TELL | listing and ending are built (`S/service/servers_api.py`) |
| The preview holds imported photographs with no focal length in EXIF | Fixes found while testing | OPEN | `S/service/app.py` (`record["held"] = NO_CALIBRATION`) |
| GPU build for a node of an NVIDIA ARM64 machine | Render nodes and install | OPEN | "later" in the old list; no such build found |
| One-line install on macOS | Render nodes and install | BUILT | `scripts/install-agent.sh` (`Darwin-arm64`, launchd) |
| The Studio's machine updated with `make dist` | Render nodes and install | BUILT | v2 record, "After the pause" |
| Delete an old agent checkout | Render nodes and install | CANNOT TELL | a folder on a machine |
| Windows installer | Render nodes and install | OPEN | no PowerShell script; notes 0.2: Windows not served |
| Node scoring and the switch seen on real nodes | Render nodes and install; Decisions of 2026-12-26 | CANNOT TELL | ADR-0008; built |
| Public address and a link's reach shown in the Studio | Render nodes and install | BUILT | `UI/lib/PublicAddress.svelte` |
| Closing review of the server and nodes: seen on real nodes and a fresh install | Render nodes and install | CANNOT TELL | no record found |
| Share page loads three.js from unpkg | Render nodes and install; Decisions of 2026-12-26 | BUILT | `S/share/viewer/vendor/three/` |
| Share viewer in Safari, Firefox, a phone, behind a path prefix, protected, with a real mesh | Decisions of 2026-12-26 | CANNOT TELL | no record |
| Desktop app: run, packaged, updates | Render nodes and install | PARTLY | `.github/workflows/packages.yml`, `apps/desktop/main.mjs` (`autoUpdater`); not signed |
| Desktop app on Windows | Render nodes and install | DROPPED | v2, "What 0.2 is": "Windows is 0.3" |
| Catalog dialogs and import checked in a browser | Projects and the phone | CANNOT TELL | no record |
| Move the projects out of a session's scratchpad | Projects and the phone | CANNOT TELL | a folder on a machine |
| Project picker and the Studio from the phone, on the phone | Projects and the phone; Found by the reviews of 2026-12-25 | PARTLY | built (`IOS/ProjectsScreen.swift`), no record of a phone |
| Two projects' jobs at once on real nodes | Projects and the phone | CANNOT TELL | no record |
| "New place?", sessions aligned, ARKit's world map kept | Projects and the phone | OPEN | only relocalisation inside one app run (`IOS/CaptureController.swift`) |
| Phone send: ProRAW, background send, card reader, on the owner's phone | Import flows and the phone | PARTLY | built (`IOS/AddPhotos.swift`, `BackgroundUploads.swift`), no record of a phone |
| Studio import: real card, RAW thumbnails, macOS permissions, another machine's browser | Import flows and the phone | PARTLY | built (`UI/lib/FromThisComputer.svelte`), no record |
| Camera by cable | Import flows; For version 2 | DROPPED | "set aside (owner, 2026-12-25)" |
| Phone warns on a blurred frame | Import flows and the phone | PARTLY | "Slower" warns of movement and holds frames (`IOS/CaptureHints.swift`); no frame is measured |
| Phone asks for a second height | Import flows and the phone | BUILT | `IOS/CaptureHints.swift` ("Also from higher or lower") |
| Previews of photographs just taken; model building on the phone | Import flows and the phone | OPEN | none in `IOS/CaptureScreen.swift` |
| Phone records video | Import flows and the phone | OPEN | no movie capture in `IOS/` |
| Phone "Add video" | Studio UI | BUILT | `IOS/AddPhotos.swift` (`purpose == .videos`) |
| A build on the phone and the RAW instructions | Import flows and the phone | CANNOT TELL | `docs/guide/phone.md` exists; the phone's build is not known |
| Settings shows where things live, with free space | Storage and settings | BUILT | `UI/lib/storage.ts`, `StorageRows.svelte` |
| Change a location and move it, safely | Storage and settings; Catalogs phase B | BUILT | `S/service/storage_api.py` (`locations/{kind}`, `/moves`), `S/project/moves.py` |
| A location of its own for each kind of data | Storage and settings | PARTLY | three kinds: originals, results, caches (`S/project/layout.py`); not staging, exports or the catalog |
| Phone app shows `unfinished_uploads` | Storage and settings | BUILT | `IOS/SendRoom.swift` |
| Catalogs on a real phone; after a switch | Storage and settings | PARTLY | built, no record |
| The Studio ends a run that never ends | Storage and settings | BUILT 2026-12-31 | **End run…** in the Live page's Runs panel (`UI/lib/live/Outliner.svelte`) |
| Studio service on Windows; a catalog shared by two computers; a lost disk for real | Storage and settings | CANNOT TELL | ADR-0007 built; no record |
| "Delete anyway" for a workflow while a catalog's disk is away | Storage and settings | PARTLY | `force` in `S/service/app.py` (`check_unused`); `UI/lib/api.ts` never sends it |
| Home lock on Windows | Storage and settings | BUILT | `S/service/home.py` (`msvcrt`) |
| One exclusive-choice control swept across pages; one design pass of icons | Studio UI | CANNOT TELL | `UI/lib/ui/Segmented.svelte`; a matter of looking at each page |
| Develop: Kelvin, tint, neutral picker, curve, HSL, tone sliders, sections that remember | Studio UI | BUILT | `S/develop.py`, `UI/routes/projects/[id]/develop/+page.svelte` |
| Develop: RAW at import, renditions, panel, preset store | Inputs and cameras | BUILT | `S/service/renditions.py`, `develop_api.py` |
| Develop: LUT import, light groups from EXIF, vignetting | Inputs and cameras | OPEN | a light group is one run (`S/service/renditions.py`); no LUT or vignetting code |
| Video frames from real GoPro, DJI and iPhone files | Inputs and cameras | PARTLY | `S/video.py`; no record of those files |
| Real captures from grouped, fisheye and action cameras | Inputs and cameras | PARTLY | GoPro under water ran (notes 0.2); the other makes not |
| Stereo depth cameras as input | Inputs and cameras; For version 2 | OPEN | no code |
| A real capture with a printed marker sheet; a print on a printer | Scale; Export and print | PARTLY | `S/markers.py`, `S/export.py`; no record |
| A distance typed between two picked points; a measuring tool; size on report and shares | Scale; From the reviews | BUILT | `UI/lib/live/MeasurePanel.svelte`, `S/service/measure_api.py` |
| Reference points that tie sessions together | Scale; From the reviews | OPEN | `S/project/measure.py` ties a measurement to one reconstruction |
| Presets at import | Development | BUILT | a workflow's `look` (`S/workflows.py`), presets in `S/develop.py` (other names) |
| Development panel with live samples per light group | Development | BUILT | develop page (`group.samples`) |
| Calibration from a colour chart or a picked neutral | Development | PARTLY | picked neutral (`develop_api.py`, `pick_neutral`); no chart |
| Range-based underwater colour | Development | OPEN | no code |
| Backscatter and fish masking; dome and flat ports | Development | OPEN | the port is recorded only; notes 0.2: refraction not modelled |
| Thin-part check | Export and print | BUILT | `S/export.py` (`_thinner_than`) |
| True scale 1:N in a print | Export and print | BUILT | `UI/lib/trueSize.ts` |
| Fewer triangles in the print | Export and print | OPEN | no face-count setting in `S/export.py` |
| Sketchfab upload | Export and print | OPEN | no code |
| Retrieval matching for large sets | Large sets and tests | BUILT | `S/sfm_pairs.py` (`retrieval_pairs`) |
| Partitioning for the largest sets | Large sets and tests | OPEN | RFC-0003, PRD-0001 drafts |
| Memory estimates measured on real nodes | Large sets; Found by the reviews of 2026-12-25 | PARTLY | `S/stages/memory.py`: cameras measured to 1,294; some figures "not measured", dense from one set |
| The server's lease sends the photographs' real shape | Large sets and tests | BUILT | `S/server/coordinator.py` (`image_pixels`) |
| Test sets S2 to S5, a friend's dive set | Large sets and tests | PAUSED | "The ladder of test sets (2026-12-28)" |
| The living room's pass brought into the Studio | Large sets and tests | CANNOT TELL | a project on a machine |
| Workflow editor clicked in a browser; a targeted job on real nodes | Workflows | CANNOT TELL | no record |
| An ADR for workflows; RFC-0013 brought in line | Workflows | OPEN | no workflow ADR; RFC-0013 is v0.1 of 2026-12-23 |
| A node serves several servers' Studios, wiped after each task | Shared render nodes | PARTLY | members and isolation built (RFC-0021); one node serves one server |
| Only a node with the matching stage version gets a task, on real nodes | Shared render nodes | BUILT | `UI/lib/nodeTable.ts` (`behind`); `S/server/coordinator.py` |
| Switch the running server to TLS | Shared render nodes | CANNOT TELL | a running service |
| Findings of the advisor and scientific reviewer | From the reviews of 2026-12-24 | PARTLY | the open ones are rows here |
| Library on the owner's projects, 20,000 photographs, Safari, Firefox | From the reviews | PARTLY | `UI/lib/library/`; no record |
| Cameras of a full pass in the Live view, on a real pass | From the reviews | BUILT | notes 0.2 (cameras of a pass, 3D views from them) |
| A culled photograph sent again is stored again, unflagged | From the reviews | BUILT 2026-12-31 | a capture's retry was stored again; now answered as held (`S/service/app.py`, `store_upload`). An import already left it out; the phone's "Add photographs" takes it back on purpose |
| Phone background send and ProRAW on the owner's phone | From the reviews | PARTLY | built, no record |
| Datasheet memory fix, on the nodes | From the reviews | BUILT | v2 record, later builds on all nodes |
| The desk's table top against a tape | From the reviews | OPEN | the owner; no record |
| Scale from markers: stated uncertainty, a bar held back as check | From the reviews | PARTLY | spread and dropped marker (`S/markers.py`, `scale`); no bar held back |
| RFC-0022's closing evidence | From the reviews | OPEN | RFC-0022 is Draft; no ADR |
| Hostile payloads, H8 | From the reviews | PARTLY | child process (`S/stages/child.py`), container without network; other stages keep the network |
| Stage limits seen on Linux nodes; the Studio's half | From the reviews | PARTLY | `S/stages/child.py`; `S/decode.py` worker; no record on nodes |
| A changed look redoes the camera stage | From the reviews | OPEN | `S/server/coordinator.py` (`_sfm_inputs`: "a new look makes the model again") |
| Working size and camera model as workflow settings | From the reviews | BUILT | `S/workflows.py` (`working_size`, `lens`) |
| Checkpoints inside long stages (Brush resume) | Robustness | OPEN | none in `S/stages/splat_brush.py` |
| Retry button for a failed job | Robustness | BUILT 2026-12-31 | **Try again** on the Jobs page (`POST …/jobs/{job_id}/retry`, `S/service/retry.py`) |
| OpenTelemetry, Grafana or Victoria | Robustness | OPEN | no code |
| Reports: orthomosaic, plan and side views, annotations, flythrough | Later | OPEN | no code |
| Change between surveys; reef metrics | Later | OPEN | pass comparison is within one project (ADR-0034) |
| A robot's planner | Later | OPEN | no code |
| A matcher for low texture | What the photographs alone can give; For version 2 | PAUSED | open list, "The learned matcher" |
| Blank areas filled from estimated depth | same | OPEN | no code |
| Why a photograph gave nothing, after an import before any pass | What the photographs alone can give | CANNOT TELL | `S/photo_reason.py`; the before-a-pass path not found |
| Splat in photographs-only workflows by default | What the photographs alone can give | BUILT | `S/workflows.py` (`_SPLAT`) |
| Dense point cloud: fused meshes; LAS, LAZ, E57 | What the photographs alone can give | PARTLY | cloud for the dense mesh (`S/pointcloud.py`); no LAS or E57, none found for fused |
| Phone picks a photographs-only workflow for library photographs | What the photographs alone can give | BUILT | `IOS/AddPhotos.swift` (`WorkflowFit`) |
| Live page shows the pass's numbers | What the photographs alone can give | BUILT | `UI/lib/results.ts` |
| Phone keeps frames pending on `done_short` | Intake review | BUILT | `IOS/SendCoordinator.swift` (`taken`) |
| "Reveal" for a file that could not be read | Intake review | OPEN | path only |
| Unreadable files listed in the Library | Intake review | OPEN | on the import page only (`UI/lib/SetAside.svelte`) |
| Abandoned uploads expire | Intake review; Found by the reviews of 2026-12-25 | PARTLY | said to be expired after 7 days (`S/service/storage_api.py`); a person clears them |
| A file that fails every finish is put aside | Found by the reviews of 2026-12-25 | BUILT | `/storage/staging/put-aside` |
| Preview decodes HEIC in the Studio's process | Intake review | BUILT | `S/decode.py` (`open_still` uses the worker) |
| Decoder worker on Linux and Windows | Intake review | PARTLY | CI runs the tests on Linux; Windows not run |
| MCP server: may start a pass or an export | AI pathways | PARTLY | read tools only (`S/mcp_server.py`); the rest paused |
| The Studio calls an endpoint the person names | AI pathways; For version 2 | PAUSED | open list, "The AI backlog" |
| Built-in features: acting tools, a model's wording | AI pathways | PAUSED | open list, "The AI backlog" |
| Large sets to 10,000 | For version 2 | PARTLY | planned to 2,570 (notes 0.2); PRD-0001 |
| Sets above 10,000 | For version 2 | OPEN | no code |
| A server per workflow step | For version 2 | OPEN | no code |
| Billing and a hosted service | For version 2 | DROPPED | "Set aside, in no plan" |
| Phone shows results, on a real phone | Found by the reviews of 2026-12-25 | PARTLY | `UI/routes/phone/`, `IOS/Results.swift`; no record |
| `thorough` as the default | Found by the reviews of 2026-12-25 | DROPPED | "the standard mode stays the default" |
| A location whose disk is gone can be stopped | Found by the reviews of 2026-12-25 | BUILT | `S/service/storage_api.py` (`forget`), ADR-0007 |
| A second review of the storage moves | Found by the reviews of 2026-12-25 | BUILT | old list, "Third review of storage moves" |
| Library thumbnails upright, in a browser | Found by the reviews of 2026-12-25 | CANNOT TELL | no record |
| A photograph's body kept on the phone until the finish answer | Found by the reviews of 2026-12-25 | BUILT | `IOS/SendRoom.swift` (`KeptBody`) |
| Two tests that fail under load | Found by the reviews of 2026-12-25 | CANNOT TELL | nothing was run |
| New build on the server, Studios and nodes | Found by the reviews of 2026-12-25 | BUILT | v2 record |
| Gap wording, `short` line and guidance on a real capture and phone | Found by the reviews of 2026-12-25 | PARTLY | built; the field test is open |
| The phone's standing place has a floor check | Found by the reviews of 2026-12-25 | BUILT | `IOS/GapGeometry.swift` (`StandingPlace`: floor plane and scanned) |
| Delete the empty run of 2026-12-25 | Found by the reviews of 2026-12-25 | CANNOT TELL | data on a machine |
| The phone app's `placed` is optional | Found by the reviews of 2026-12-25 | CANNOT TELL | the field named was not identified |
| A balcony edge, a straight edge; a mirror or hole counts as no floor | Found by the reviews of 2026-12-25 | PARTLY | built; the mirror limit and the real trial stay |
| "Protected" switch seen in a browser | Decisions of 2026-12-26 | PARTLY | `UI/lib/live/ProtectPanel.svelte`; no record |
| Restart of the dev server | Decisions of 2026-12-26 | BUILT | old list, "All five are done" |
| Reach notice seen in a browser | Decisions of 2026-12-26 | CANNOT TELL | built |
| Desktop signing | Decisions of 2026-12-26 | OPEN | `apps/desktop/scripts/sign.mjs` waits for the certificate |
| Phone's TLS and own certificate on real infrastructure | Decisions of 2026-12-26 | PARTLY | built, not tried |
| The app icon, "choice pending" | Decisions of 2026-12-26 | BUILT | later row: D2 chosen |
| New screens seen in a browser | Open after today's work | CANNOT TELL | no record |
| Quit question misses uploads and imports | Open after today's work | BUILT | `S/service/activity.py` |
| Development shell hung once on quit | Open after today's work | CANNOT TELL | unexplained; nothing was run |
| `check_docs.sh` needs bash 4 | Open after today's work | BUILT | old list, later row: works on bash 3.2 |
| Background upload follows a redirect | Second closing review | PARTLY | noticed after the fact (`IOS/BackgroundUploads.swift`) |
| No way back in the app for photographs with depth maps | Second closing review | OPEN | `S/service/taking.py` |
| Libraries injected into the unsigned app | Second closing review | OPEN | closes with signing |
| Installer untested under Linux's shell | Second closing review | CANNOT TELL | installer tests in `tests/server/` run in CI; which shell was not checked |
| First update of the nodes relies on a 2-second guard | Second closing review | CANNOT TELL | the nodes have been updated since |
| Pipes test failed once under load | Open finding (2026-12-26) | OPEN | not reproduced |
| Agreement check: threshold rests on three sets; not on the phone-pose path; 000147 doubtful | Courtyard fix; The agreement check | OPEN | `S/sfm.py` (`GUARD_MIN_AGREEING = 0.4`) |
| No true reference for the kitchen sets | The agreement check | PAUSED | with the ladder |
| Server deletes finished jobs after N days | Housekeeping | OPEN | `S/server/cleanup.py` deletes on request only |
| Node memory and threads from the Studio | Housekeeping; Full control of a node | OPEN | set at install (`S/agent/settings.py`) |
| Joined-server wording seen in a browser | Housekeeping | CANNOT TELL | ADR-0012 |
| Full control of a node and of a server: real nodes, a browser | Full control; The 12-hour rule | CANNOT TELL | built (`UI/lib/NodeCare.svelte`, `OnServer.svelte`) |
| Rented and temporary nodes | Ideas for the end of version 2 | OPEN | RFC-0004, RFC-0027 drafts |
| Colour from a chart | Version 2, the shape; Ideas | OPEN | no code |

## B. The plan for version 2

### The ordered list of 2026-12-28

| Item (order, #) | Heading | Verdict | Evidence |
| --- | --- | --- | --- |
| 19: newest engine work proven on Linux nodes | The ladder is paused | CANNOT TELL | RC-TA still marks twelve decisions "not yet run on a node" |
| 17: every Studio change checked in a browser | same | CANNOT TELL | no record |
| 9: outcome shown everywhere; no 80% threshold in the Studio | same | BUILT | `UI/lib/placement.ts`, `OutcomeBadge.svelte` |
| 12: a "normal lens" setting | same | BUILT | `S/workflows.py` (`lens`) |
| 12: a calibration file noticed at import | same | OPEN | no reader |
| 14: reset dialog lists diagnosis folders | same | BUILT | `UI/lib/care.ts` |
| 8: viewer loads slowly | same | BUILT | `S/service/view_copies.py`, notes 0.2 |
| 16: older reconstructions keep two mesh copies | same | CANNOT TELL | no clean-up found; what the two copies are is not written |
| 20: focal verdicts of Kitchen2 and Listening station | same | BUILT | ADR-0017 |
| 2: under-water sets through the Studio | same | BUILT | notes 0.2 (228 GoPro photographs); the reef set is with the paused ladder |
| 3: the weakly supported photograph | same | BUILT | ADR-0016 |
| 4: accuracy test limits, with a per-camera rotation limit | same | BUILT | `tests/preview/test_sfm_accuracy.py` (`rotation_max`) |
| 5: memory estimate for large sets | same | BUILT | `S/stages/memory.py`, ADR-0035 |
| 7: daylight table's fragmented mesh | same | PARTLY | crop to subject (ADR-0028); no record that the table's mesh is whole |
| 13: a stored pass records its server job | same | OPEN | no server job in `S/service/pass_record.py` |
| 15: datasheet wording for failed re-fits | same | BUILT | `S/stages/datasheet.py` (`refits_failed`), ADR-0015 |
| 21: ladder skill's run mode on a live Studio | same | PAUSED | "The ladder of test sets (2026-12-28)" |
| 6: HovoPhoto40's accuracy | same | BUILT | ADR-0041, notes 0.2 |
| A second node for full work, a plan | same | CANNOT TELL | no plan document found |
| 10, 11: the coach's two items | same | BUILT | `S/service/findings_view.py`, `S/next_pass.py`, ADR-0015 |
| 18: size from GPS on a real flight | same | OPEN | the owner |

### Stream 2

| Item | Heading | Verdict | Evidence |
| --- | --- | --- | --- |
| AI pathways: coach, agents and model pages, acting tools, model wording, graph analysis | Stream 2, 1 | PAUSED | "Parked until the ladder has moved" |
| Findings record and field notebook (RFC-0025) | Stream 2, 1 and 5 | OPEN | no notes route; findings are shown (`findings_view.py`) |
| Brush on the Linux node | Stream 2, 1 and 7 | PARTLY | the app downloads it (ADR-0044); an installed node brings its own |
| Learned matcher | Stream 2, 2 | PAUSED | open list |
| Blank areas from estimated depth | Stream 2, 3 | OPEN | no code |
| Sets above 10,000; a server per step; camera by cable | Stream 2, 4 | OPEN | rows in A (cable: set aside) |
| Finished jobs deleted after N days; node memory and threads | Stream 2, 4 | OPEN | rows in A |
| Taking LiDAR photographs in with their maps | Stream 2, 4 | OPEN | `S/service/taking.py` refuses photographs with maps |
| Version in every interface | Stream 2, 6 | PARTLY | Studio About, `recon --version`, menu bar, phone's own, node table, pass record; not the share, sign-in or pairing pages |
| A node gets OpenMVS and Brush by installing | Stream 2, 7 | PARTLY | ADR-0044 for the app; `infra/openmvs/Dockerfile`; installed nodes build or bring them |
| Splat on AMD and Intel graphics | Stream 2, 7 | OPEN | backends `mps`, `cuda` (`S/stages/__init__.py`) |
| One machine for two servers | Stream 2, 7 | OPEN | one node, one server |
| Hands-on round, signing, own certificate | Stream 2, after 7 | OPEN | the owner |
| Review of every standing document at the end of version 2 | Stream 2 | CANNOT TELL | no record found |
| Rented nodes; colour from a chart | Stream 2, ideas | OPEN | rows in A |

### Notes of 2026-12-28, the next bucket, the pause

| Item | Heading | Verdict | Evidence |
| --- | --- | --- | --- |
| Render nodes page for many nodes | Notes | BUILT | `UI/lib/PipelinePicture.svelte`, `NodeTable.svelte`, `NodeDetail.svelte` |
| Viewer opens a model at its best | Notes | BUILT | `UI/lib/sceneFit.ts` |
| Findings in the Studio without the coach | Notes | BUILT | `S/service/findings_view.py` |
| Set check at import | AI backlog 1 | PARTLY | a rule leaves strays out (`S/service/stray.py`); no vision model |
| Set-up assistant, development suggestions, trial as judge, benchmark | AI backlog 2 to 5 | PAUSED | open list, "The AI backlog" |
| Dense-mesh Dockerfile in the repository, with its label | Delivery | BUILT | `infra/openmvs/Dockerfile` |
| Server serves a slim OpenMVS image to nodes | Decisions on the drafts | OPEN | RFC-0027, step 0 |
| Which pass shows; another lens matches again | Decisions on the drafts | BUILT | `S/service/passes.py`, `S/sfm_matching.py` (`camera_model` in the key) |
| Two workflows for large sets | Decisions; Next bucket, Later | PARTLY | cameras only and additions (ADR-0033); PRD-0001 not built |
| Datasheet assembled by the server, as an RFC | What moves out of RFC-0028 | OPEN | no such RFC |
| A wrong lens type that still places | A wrong lens type | DROPPED | "The lens check is dropped (owner)" |
| Real-data and browser checks of the first cumulative build | The order after it, 1 | CANNOT TELL | the coral run is recorded; the rest is not |
| Findings checked on four sets | The order, 2 | BUILT | comment in `S/service/findings_view.py` (2026-12-29) |
| `ladder-run`'s real run | The order, 6 | PAUSED | with the ladder |
| Preview evidence derived where the stored preview lacks it | Must | BUILT | `S/service/fullpass.py` (`_stored_model`), ADR-0026 |
| Solve's record of weak photographs | Should | BUILT | `S/sfm.py` (`weak["first_round"]`) |
| Matching database not copied without room | Should | BUILT | `S/sfm_matching.py`; `tests/preview/test_sfm_matching_kept.py` |
| `/scale` refuses a phone naming an earlier pass | Should | BUILT | `S/service/measure_api.py` (`named_pass`) |
| Finding defaults and wording (lenses, mesh misses, "None mm", orientation, exposure share, guessed cause) | Should | BUILT | `S/coach/findings.py`, `thresholds.py`, `findings_view.py` |
| Unseen surface leaves the dense mesh | Should | DROPPED | "The cut of unseen surface removed (ADR-0028)" |
| Crop to the subject; viewing copy on first open | Should | BUILT | `S/workflows.py`, `S/service/view_copies.py` |
| Passes as a timeline; one picture a product | Should | BUILT | `UI/lib/live/PassesPanel.svelte`, `ProductIcon.svelte` |
| First lens type in the matching key; guided matches lost on retry | Later | OPEN | `S/sfm_matching.py`; no measurement recorded |
| Comparison of two passes; HovoPhoto40 at full size | Later | BUILT | ADR-0034; v2 record, "After the pause" |
| Workflows page with pictures and switches | Paused | BUILT | `UI/routes/workflows/+page.svelte` |
| A camera solve finishes on a Mac node | Paused, found | BUILT | `S/stages/child.py` (`MallocLargeCache`); v2 record of the solve |
| After a memory stop, the other system is named | Paused, found | BUILT | ADR-0031, `_what_it_needs` |
| The check before a pass covers the camera solve | Paused, found | DROPPED | "the statement above was wrong" |
| Crop cuts tall or long subjects | Paused, found | OPEN | ADR-0028, notes 0.2 |
| PRD-0001 and UXS-0001 for the owner to read | After the pause | OPEN | both "Draft" |
| Phone's viewer opens from the photographed side | Speed | BUILT | `UI/lib/phone/Viewer.svelte` (`openFrom`) |
| The KWAJ figure in the memory formula; the phone app beside the Studio | Speed | BUILT | `S/stages/memory.py`, ADR-0036 |
| Two tasks at once on a node | Speed | DROPPED | "built, and not taken" |

## Not covered

- Nothing was run, and no screen, device, node or server was looked at.
- Sections of the plan later than "After the pause" were read to override rows; their own open
  points have no rows here. They include rows such as "a member's photographs are read on a node
  with the network open" (H8 above).
- RC-TA's "built, not yet run on a node" marks and the RFC statuses stay as rows of open work.
