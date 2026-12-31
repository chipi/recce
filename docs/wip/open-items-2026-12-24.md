# Open items (2026-12-24)

> Not kept up since 2026-12-26. The current list is [open work, 2026-12-31](open-2026-12-31.md).

Working note: every open item from the owner's feedback and the plans of 2026-12-24 in one list, so
none is dropped. Plans with detail: [products and nodes](plan-products-and-nodes-2026-12-24.md),
[underwater flows](underwater-flows-2026-12-24.md),
[cameras, scale, print](plan-cameras-scale-print-2026-12-24.md). Status: **open**, **doing**,
**blocked** (with what it waits for), **asks** (waits for the owner's go).

## Version 1 and what waits for version 2 (owner, 2026-12-25)

Version 1 is the order below, as it stands, ending with the desktop app. Large sets (up to 10,000
photographs in one project) are the first large item of version 2 (owner, 2026-12-25): the owner
wants to talk them through first. It ships as the first version people outside try. What is
raised from here on is material for version 2 unless the owner says otherwise: it is written down
under "For version 2" and not built now.

The rule (owner, 2026-12-25): version 1 fixes what is broken and improves the capabilities that
exist; version 2 is new capabilities.

## Order of the larger items (owner, 2026-12-25)

1. TLS on the server, pinned by nodes and Studios; the storage layout. *(doing)*
2. Several servers in a Studio; invite, join, the member list; linking by a pairing code; a Studio
   talks only to a server it is linked to. *(built and tested on one Mac with two local servers;
   open: a friend's machine across a network, the invitation's QR code, renaming a server in the
   UI)*
3. The server installed by itself, as a node is: its own package, one line that sets up the
   service and prints the pin and the owner's pairing code, `recon server install`, `update` and
   `status`; the Studio offers that line for another machine. *(built
   and tested on a Mac in a temporary home; open: a real fresh Linux machine, the two
   `/install/server` routes in the Studio's route table, and the Studio offering the line)*
4. A short setup after the first start (owner, 2026-12-25): where the catalog lives; then rendering:
   join someone's server with an invitation, set up one's own (on this machine or another), or
   go on without one; then nodes: make this machine a node, add another machine, or use the
   server's; with the macOS permissions step in the same flow. Each step can be skipped and found
   again in Settings. *(built and walked through on one Mac, with a throwaway server for the join
   and pairing paths; open: the person runs the commands and install lines, the Studio starts no
   server or node itself; "Ask now" not pressed; not seen on Linux)*
5. Storage in Settings: paths, free space, moving, clearing abandoned uploads. *(built and tested
   on one Mac, the second disk faked; open: a real second disk and a network share, Discard and
   Confirm seen in a browser, `recon studio` card copies after a catalog move)*
6. What the photographs alone can give: a matcher for low texture, filling blank areas, a reason
   per photograph left out.
7. Usage records and fair shares between members; privacy on shared nodes. *(built, tested and
   seen in a throwaway Studio and server; open: update the server, then the nodes
   (`datasheet/full` 14), no run on a real node yet; stages outside the OpenMVS container have no
   sandbox)*
8. The first closing review.
9. The Studio as a desktop app (owner, 2026-12-25): an Electron shell that carries the Studio's
   service with its own Python, starts it and shows it in a window; install by double-click, the
   system's permissions asked in the app's name, a folder picker, a mark in the menu bar while a
   pass runs, a notice when it ends, updates; the first-run setup lives in it and can switch on a
   server and a node on this machine. Signed and notarised on macOS; a first pass of the whole
   Studio on Windows.

Set aside: a camera attached by cable.

## Closing review

| Item | Status |
|---|---|
| When this list is done: an advisor's review of what stands between Recce and production-grade software (the owner, 2026-12-24: Recce is past the prototype stage) | open, last |

## Scientific review of the pipeline (2026-12-26): version 1

| Finding | Status |
|---|---|
| Parallel views give a wrong focal length with nothing said (B1) | done: the datasheet's `focal` state, a limit and a weakened scale statement; open: the capture advice leads with "tilt the camera" |
| A marker scale is "True size" however much the markers disagree (B2) | done in the engine; open: the wording in the Studio, `project/scale.py` and the workflow catalogue |
| A panorama from one spot is returned as a model (B3) | done: refused, or a limit for a part of a set; open: a real tripod capture |
| RAF, CR3, ORF and RW2 lose their camera identity (M1) | done with LibRaw and the carried JPEG; open: real files of each |
| Under water nothing says refraction is unmodelled (M2) | done: the limit, and the stage's `port`; open: the server and a workflow setting send `port` |
| Photographs and pieces missing with no limit (M3) | done |
| The result depends on the node's memory (M4) | done in the stage; open: the server sets `guided` |
| A near-straight phone path rolls the model (M8) | done |
| Fisheye undistortion outgrows the memory estimate (M9) | done |
| Action video of other makes read as a normal lens (M10) | part: the stage's `lens` and a limit; open: a workflow setting sends it, and real DJI and Insta360 files |
| No test measures accuracy (M11) | done: ETH3D pipes, kicker, courtyard (centre median 0.11 to 0.15%, rotation 0.21 to 0.42 degrees, focal within 0.3%) |
| m1 to m5, m7 | done |
| The accuracy of one set varies between runs: ETH3D courtyard gave a median camera-centre error of 0.895% once (bound 0.5%), in a full test run beside a second one, against 0.146 to 0.15% in four other runs of the same code (2026-12-26). Seeds are fixed; thread order is not | open: cause not found; the test's bound is left as it is |
| m6: that OpenMVS writes the GLB y up is not tested on the real program | done: the test passes on the X3 against the real container (2026-12-26) |

## Landing

| Item | Status |
|---|---|
| The `ios-capture-ui` branch onto `main`: rebase, `make check`, push, watch CI | open |

## Fixes found while testing

| Item | Status |
|---|---|
| A photo-only model: Fit does not frame it; it was in COLMAP's frame with no up | done: turned upright and centred |
| The "none placed" overlay covers a full-pass model | done |
| The datasheet says 0 of 89 photographs registered when COLMAP registered 88 | done |
| The full pass button stayed disabled for imported photographs | done |
| One dropped connection failed a Studio job while its server job ran on | done: retries |
| A server's Studio logins could not be listed or retired, so the plain-HTTP ones outlived the switch to TLS | done: listed and ended in the Studio and by `recon server logins`; open: the old ones on the real server, after it runs this build |
| The preview holds imported photographs that have no focal length in EXIF | open |

## Render nodes and install

| Item | Status |
|---|---|
| Everything a node needs comes from the Studio, nothing from outside: built for Linux x86-64, Linux ARM64, macOS; checked on the X3 | done |
| GPU builds: NVIDIA on Linux x86-64 (pycolmap-cuda12), chosen by the installer; the DGX's GPU needs COLMAP built from source | later (owner: use what exists for now) |
| A node that reaches the server but not the Studio (the DGX): the build served through the server | done: the X3 and the DGX installed from the server |
| The one-line install on macOS | open |
| The MacBook moved onto the Studio-served build | done: the first macOS install; all three nodes on one build |
| The X3 Studio updated, with `make dist` beside it | open |
| `make ui` under Node 25 | done: the test command names its files |
| Delete the X3's old agent checkout `/work/recce-agent` (unused since the reinstall) | asks |
| Windows: PowerShell installer | open |
| Nodes scored and tasks assigned by predicted finish (owner, 2026-12-25) | built, ADR-0008, with its switch in the Studio's Settings; open: seen on the real nodes |
| First closing review of the server and nodes: 1 blocker, 10 majors, 11 minors (2026-12-26) | fixed and tested; open: the public address and a link's reach shown in the Studio, seen on the real nodes and a fresh install |
| What the closing review left over (2026-12-26): share views and password checks bounded; a late result after three lapses is taken, and the Studio follows it; uploads no job came for are removed after a day; the installer waits for a running task; "Take in" lists what it took in; old places are measured in the background; a damaged `catalogs.json` no longer stops the start | built and tested; open: not on the dev server yet (its first start removes every existing upload no job names: the owner's go), the share page still loads three.js from unpkg (import-map integrity, or the gateway serves it: the owner's choice), nothing seen in a browser |
| The Studio as a desktop app: RFC-0023 and a development shell in `apps/desktop` (2026-12-26) | part: the main process is tested without Electron (30 tests) and against the real service with a stand-in for Electron; open: never run in Electron (the shell guard refuses the program), packaging, signing, updates, Windows (the engine imports `fcntl`, `resource` and process groups in 7 files) |

## Projects and the phone

| Item | Status |
|---|---|
| Catalog dialogs (rename, tags, delete) and import checked in a browser | open |
| Move the X3 Studio's projects out of the dead session's scratchpad | asks |
| The phone's new project picker checked on the phone; the X3 Studio from the phone | open |
| Project pictures from the 3D view on the Projects cards | done |
| Two projects' jobs at once: spread over nodes, queued on one; checked on the real nodes | doing (tested on the server) |
| A session of a different place detected ("new place?"); sessions aligned; ARKit's world map kept between sessions | open |

## Import flows and the phone (owner, 2026-12-24; the milestone)

The milestone: the owner shoots RAW on the iPhone, sends the photographs from the phone app into a
project, and the whole pipeline runs with a workflow behind it.

| Item | Status |
|---|---|
| Phone app: send photographs from the phone's library (ProRAW included) into a project, with a workflow | built; open: a ProRAW original and a send in the background seen to work on the owner's phone |
| Phone app: send photographs from Files, so a card reader on the phone works (the files are never on the phone) | built; open: a card reader on the owner's phone |
| Studio import: browse to a folder on the Studio's machine: local disk, a card in a reader | built: a folder browser over the home folder, cards, disks, network mounts, `~/Recce/imports` and `--import-from`, JPEG and RAW counts, only what is new, deleted photographs stay out; open: seen with a real card, RAW thumbnails on real camera files, macOS's permission questions on the owner's Mac |
| Studio import: a camera attached by cable, found like a card | set aside (owner, 2026-12-25): no bundling of a camera tool this early; a card reader or the camera's disk mode is the way in |
| Studio import: from the browser's own computer, when the Studio runs on another machine | built: drop or choose files and folders, sent a few at a time, with cancel and retry; open: tried in a browser against a Studio on another machine |
| The capture queue goes on when the app leaves the front: it hands what is unsent to the background uploader and takes it back on return | built (12 tests with a stand-in transport); open: seen on the owner's phone, locked and with another app in front |
| Phone feedback, a few and no clutter: warn on a blurred frame; ask for a second height during the walk | open |
| Phone feedback: small previews of the photographs just taken; the model building on the phone | later |
| Phone: record video and take frames | later (the Studio takes frames from a video; the phone sends none) |
| A new build on the owner's phone; the X3 Studio updated; instructions for the RAW test | part: a signed build of e58ed75 installed on the phone; open: the build with the background uploader, the X3 Studio, the instructions |

## Storage and settings (owner, 2026-12-24)

| Item | Status |
|---|---|
| Settings shows where things live (projects, originals, caches, exports) with the free space of each disk | open |
| Change a location, and move what is there to it, safely (copy, verify, switch, then remove) | open |
| Separate locations for what differs in size and speed: originals (large, written once), renditions and other caches (large, can be made again: a fast scratch disk), reconstructions and products (large), the catalog and settings (small: a fast and backed-up disk), upload staging, exports | open: design first |
| The engine that moves a catalog or one of its locations: copy, read back, switch, then remove the old copy, with a journal that resumes or discards after a crash at any step; where a disk is mounted and whether it is local | built (`project/moves.py`, `project/mounts.py`; a crash tried at 101 steps); open: the routes that change a location and move its files, Settings, a real second disk |
| Clean up abandoned uploads in staging | built: listed, expired after 7 days, cleared by the person or deleted by their sender; open: the phone app shows `unfinished_uploads` |
| Catalogs, phase A ([ADR-0004](../adr/ADR-0004-catalogs-and-storage-locations.md), [the contract](plan-catalogs-2026-12-24.md)): the Studio home, several catalogs with one open, Settings with sizes and free space, the phone following the Studio's open catalog | done; open: seen on a real phone, and the phone app against a real Studio after a switch |
| Catalogs, phase B: a catalog's originals, results and caches on other disks, with safe moves; moving a catalog | the layout built (`project/layout.py`, `catalog.json`, [ADR-0006](../adr/ADR-0006-where-a-catalogs-parts-live.md)); open: the routes, the moves, the UI, a real second disk and a network share |
| End a run from the Studio: a run that never ends (a lost phone, an import cut off) blocks removing its catalog | open |
| First closing review of the Studio service (4 majors, 8 minors) | storage and intake items fixed with a test each; open: not seen on Windows, a catalog on two computers over a share |
| A catalog whose disk is gone for good takes no capture | built: "Stop using this folder" ([ADR-0007](../adr/ADR-0007-forgetting-a-location.md)); open: seen with a real disk |
| A file that fails at every "Finish importing" holds its import | built: set aside after two |
| Third review of storage moves (3 majors, 6 minors) | fixed with a test each; the storage model covers late files, disks pulled, swapped, read-only and full |
| A workflow that cannot be deleted while a catalog's disk is away: the Studio UI offers no "delete anyway" | open |
| A paired phone's token may still delete projects and workflows; only catalog changes need the Studio's own token | done: delete, export, import, rename, archive, full passes, shares, develop presets, workflows, the server, nodes and pairing need the Studio's own token ([review](review-2026-12-24.md), H3) |
| The home lock on Windows (no `fcntl`) | open |

## Studio UI (owner, 2026-12-24)

| Item | Status |
|---|---|
| One control for an exclusive choice (RC-IA, Controls); the develop presets use it | done; the other pages are not yet swept |
| Icons and colour before words: the Develop panel | done; the rest of the UI as one design pass | 
| Develop: white balance in Kelvin with tint and a neutral picker; tone curve; HSL; highlights, shadows, whites, blacks; collapsible sections that remember what is open | doing |
| Develop: load a preset from a Lightroom sidecar or a developed photograph | done for the basics and colour grading; curves and HSL with the engine work |
| Phone: Add video (with the Extract frames step) | open (the Studio side is built: `POST .../uploads/{id}/videos`) |

## Robustness and observability

| Item | Status |
|---|---|
| Checkpoints inside long stages (Brush resume) | open |
| Cancel a job | done: Brush stopped 16.7 s after a cancel on the real nodes; in-process stages finish their stage first |
| A Retry button for a failed job | open |
| OpenTelemetry logs and metrics from the Studio and nodes, shown in the Studio beside the nodes with small charts | open |
| Grafana or Victoria integration | later |

## Inputs and cameras

| Item | Status |
|---|---|
| Develop: the engine (recipes, group white balance and exposure, presets) | done |
| Develop: RAW at import, renditions, the panel, presets store | doing |
| Develop: the look in texturing, Lightroom XMP and LUT import, light groups from EXIF, vignetting, a clean timing | part: the look reaches the texture and the splat, Lightroom XMP import is done; the rest open |
| Video frames from GoPro and other clips, chosen by sharpness and motion | built in the Studio: folder and browser import, the Extract frames step, MP4, MOV, M4V, MKV, AVI; open: real GoPro, DJI and iPhone files, and a full pass of frames from one |
| Camera grouping from EXIF (body, lens, size); wide and fisheye lenses | done: grouped by body, lens, focal length and size, fisheye model for action cameras; open: a real capture from such a camera |
| GoPro (13 Pro and others), DJI, Insta360, Nikon, Sony, Fuji tested | blocked: the owner's sets (S5) |
| Stereo depth cameras (OAK-D Lite, RealSense D435f): a Depth camera input and workflow; poses from the photographs, scale and fused mesh from the depth; set S6 | open (plan: cameras, scale, print, section 6) |

## Scale and reference points

| Item | Status |
|---|---|
| Printed marker sheets (scale bars, reference points) detected and triangulated; scale with its uncertainty | done on synthetic photographs; a real capture with a printed sheet is open |
| A distance typed in the viewer between two picked points | open |
| Reference points tying sessions together | open |

## Development: presets, panel, calibration, underwater colour

| Item | Status |
|---|---|
| Presets at import (None, Daylight, Shallow tropical, Green lake, Deep with lights, saved) | open |
| The development panel with live samples per light group | open |
| Calibration from a colour chart or a picked neutral | open |
| Range-based underwater colour for the texture | open |
| Backscatter and fish masking; dome and flat ports (RFC-0009) | open |

## Export and print

| Item | Status |
|---|---|
| OBJ with texture, PLY, GLB, STL, 3MF with colour; the Export panel in the project view | done |
| Closed prints (shell, solid to the base, solid object), a base, a size in millimetres, split to a printer bed | done on the desk model; a print on a printer is open |
| Thin-part check; fewer triangles in the print (900,000 now); a true scale such as 1:100 once the model has metres | open |
| Sketchfab upload with the person's token, as a draft | open |

## Large sets and tests

| Item | Status |
|---|---|
| Retrieval matching for 2,000 to 20,000 photographs; partitioning (RFC-0003); the memory model past 529 photographs | open |
| Measure the memory estimates on real nodes before any coefficient changes (`stages/memory.py`; unmeasured, they rule large sets out: dense at 3200 px asks 44 GB for 500 photographs and 84 GB for 1,000, `sfm/colmap` about 122 GB for 10,000). Per stage, the peak resident memory (the OpenMVS container's too) against the count, at 100, 500, 1,000 and 2,000 photographs: `mesh/openmvs` without depth at 3200 px (level 1) and with depth at 1600 px; `sfm/colmap` mapping, bundle adjustment and undistortion, apart from extraction (the 1.4 + 0.01 a photograph); `splat/brush` at 1920 px; `mesh/textured` at 1600 and 3200 px; square photographs beside 4:3 | open |
| The server's lease for `sfm/colmap` takes the photographs to be 4:3: `memory.sfm_colmap` reads `image_pixels`, which the Studio passes and the server does not yet (`coordinator._need_gb`); a square set is refused on the node and goes to a roomier one | open |
| Test sets S2 (1,000), S3 (2,000 to 5,000 over sessions), S4 (10,000), S5 (several cameras) | blocked: the owner shoots them |
| U1: the friend's dive set and Metashape result | blocked: the friend |
| The living room's three-product pass brought into the Studio; the product switch and splat screenshot | open |

## Workflows (to discuss)

| Item | Status |
|---|---|
| Workflows: the model, seven shipped ones, a person's own with versions, the page and editor, node targets, project and import pickers | done; open: the editor's actions clicked through in a browser, a targeted job on real nodes, switching fused mesh and texture off with depth |
| An ADR for workflows; RFC-0013 (recipe selection) brought in line | open |

## Shared render nodes (owner, 2026-12-24)

| Item | Status |
|---|---|
| A node that serves several Studios: marked shared by its owner, invited by a friend's Studio, one task at a time, wiped after each task; a rented cloud machine is the same case | [RFC-0021](../rfc/RFC-0021-shared-render-capacity.md) written. Decided (owner, 2026-12-25): the open edition is built in this repository; credits, billing and a private edition are set aside. A Studio links to its own server and to others; a member may let the owner open their results. Built on the server: members, isolation between them (jobs, blobs, cache, shares, the node list), invitations (refused until the server has a certificate), removal that deletes a member's data. TLS on the server, pinned by nodes, Studios and the installer, is built and not yet switched on for the running setup (steps below). Several servers in a Studio, its invitations and member list are built. Usage, fair shares and privacy on nodes are built (item 7), not yet deployed |
| A server hands a task only to a node whose version of that stage matches | done (tested; not yet shown on real nodes) |
| Settings shows the Recce server the Studio is linked to, whether it answers and its nodes | done |

### Switching the running server to TLS

The dev server at `http://100.107.61.94:8791` (three nodes, two Studios) keeps serving plain HTTP
until someone does this: its data folder has pairings and no `tls/`. Each command runs on the
server's machine unless it says otherwise; `<dir>` is the server's data folder (`--dir` or
`RECCE_SERVER_DIR` in its launchd plist, else `~/.cache/recce/server`).

1. Let running jobs finish.
2. Run `make dist` beside each Studio that hands out install lines: an older build's agent does not
   know `--pin`.
3. Stop the nodes' services, so that none sends its token in the clear to the TLS server.
4. `recon server tls --enable --dir <dir> --host <the address it listens on>`. It ends every
   login and prints the pin and one pairing code for a Studio (30 minutes, once). Restart the
   server's service; its flags stay as they are.
5. Studios. In each, Settings, "Link another server": `https://100.107.61.94:8791`, the pairing
   code and the pin. The first takes the printed code, each further one a new code from
   `recon server pair-code --studio --port 8791 --dir <dir>`. Members are invited again from
   Members.
6. Nodes. In a Studio, Render nodes, "Get a pairing code", and run the line on each node: it
   installs the current build, pairs with `--pin`, retires the old token and starts the service.
   By hand: `recon agent pair https://100.107.61.94:8791 <code> --pin <pin>`, then
   `recon agent install --start`.
7. Render nodes shows three nodes; run one full pass.

What breaks in between: after step 4 a Studio that has not done step 5 shows the server as not
answering ("serves TLS now"), full passes and share removal fail, and a job running across the
restart is followed only once the Studio is linked again and restarted. A node that was left
running with the old build logs only "server unreachable" and sends its token on every retry until
step 6. Links to shares are the gateway's and do not change. The way back is `--no-tls` on the
server and the `http://` address, with no pin, in each Studio and node.

## From the reviews of 2026-12-24

| Item | Status |
|---|---|
| Every finding of the advisor and the scientific reviewer, with its status: [the review](review-2026-12-24.md) | doing |
| A Library in the Studio (owner, 2026-12-24): every photograph of a project in a grid, as in Lightroom; cull (reject, restore, then delete rejected to the trash; a rejected photograph is left out of every pass and recorded as omitted); act on a selection (open in Develop, set as the picture, its information, its inventory status); the same for a whole run | done: the grid, culling with undo, delete rejected to the trash and back, a run to the trash, the detail pane, the inventory on runs and jobs, Verify the originals; checked together on a throwaway Studio; open: on the owner's real projects, 20,000 photographs, Safari and Firefox |
| A full pass without phone poses brings home no cameras: on camera and RAW projects the Live view's cameras, points and gap pins sit wrongly against the model, a splat cannot open from a photograph's position, and filmstrip thumbnails lie sideways | built: the pass returns its cameras and points, the Live view draws them and maps the preview's layers onto them, a splat opens from a photograph's position, imports are stored upright; open: seen on a real pass through the nodes |
| A culled photograph sent again by a phone to a run still open is stored again, unflagged | open |
| The phone's send stopped when the app left the front (owner's phone, 2026-12-24: 10 of 155): Add photographs now prepares ahead and hands each file to the system's background uploader, keeps a record on disk and carries on after a relaunch; a mosaic shows progress | built; in the simulator uploads went on behind another app and after the app was ended, and 2,000 files posted once each; open: on the owner's phone (locked, in another app, swiped away), and the same for the live-capture queue |
| A ProRAW original was "not read" from the photo library on a real phone: the picker is now asked for the file by its exact type, then by its bytes; the message says the type and the reason | fixed in the build; open: seen to work on the phone |
| The intermittent failure of the split-print test: a cut leaves points closer than a print file's 32-bit coordinates tell apart, so a piece closed in memory was written with collapsed triangles or a flap and was not closed for a slicer; pieces are now welded, cleaned, judged and written in the file's own form | fixed: 6 open in 36 exports under load before, none in 64 after |
| The project's breadcrumb was cut off at laptop widths: the header now measures itself and gives way in a fixed order before any name is shortened | fixed: checked at 163 widths from 390 to 1920 px; a typed project name is at most 30 characters, in the Studio and on the phone (owner, 2026-12-25), so it is one line on its card; an older longer one is shortened with the whole name on hover |
| The datasheet step read a dense model with every texture merged (a 3 GB node was killed twice on the owner's kitchen): it now reads sizes from the file without building the model; a retry goes to another node; a node refuses what it cannot hold | fixed; open: on the nodes |
| The Desk capture's table top measures 2.01 m in the Studio: the owner to check with a tape, the first real check of the phone's scale | open: the owner |
| A measuring tool in the Studio's 3D view; scale from a typed distance between two clicked points, with a check when more than one is given; a print at true size 1:N; the size a person gave on the datasheet and on new shares | built; measuring tried on the Desk and Pipes meshes (a pick in under 4 ms on a million triangles); open: real touch, a physical print, the share viewer's card seen, named reference points reused across sessions |
| Scale from markers states its uncertainty; several bars with one held back as a check | open |
| An inventory and integrity check at every hop (phone to Studio, Studio to server, server to node), shown on the phone, in the Studio and in the datasheet: [the audit](review-2026-12-24.md) I2 to I12, designed in [RFC-0022](../rfc/RFC-0022-integrity-and-hostile-payloads.md) | done: built, with the Studio's inventory line on runs and jobs, a job's left-out list and Verify the originals; open: RFC-0022's closing evidence |
| Hostile payloads: [the audit](review-2026-12-24.md) H1 to H9 and its rules, designed in [RFC-0022](../rfc/RFC-0022-integrity-and-hostile-payloads.md) | doing: H1 to H7 and H9 fixed, H8 part |
| A node runs every stage in a child process with a time limit and a memory limit; a stage out of memory goes to a roomier node at once and the agent stays up | built (RFC-0022 step 6, the stages); open: seen on the Linux nodes under their caps, the Studio's half |
| A changed look redoes the camera stage: the look's undistorted images need a stage of their own | open |
| The working size and the camera model as workflow settings | open |

## Later

| Item | Status |
|---|---|
| Reports: orthomosaic, plan and side views, measurements, annotations, flythrough | later |
| Change between surveys; reef metrics | later |
| A robot's planner (advice recorded in the products and nodes plan) | later |

## What the photographs alone can give (owner, 2026-12-25)

Most people shoot with a camera or an action camera and bring the photographs in afterwards; advice
during the shoot reaches only the phone app. Kitchen2 (155 phone photographs, no depth) is the test:
139 placed, and the 16 left out show plain cabinet fronts, worktop, floor and oven glass.

| Item | Status |
|---|---|
| A matcher that holds on low texture, beside SIFT, chosen by the workflow; its licence and weights checked first | version 2 (see below); in version 1: SIFT's own settings measured and the winner kept |
| Flat blank areas filled from an estimated depth, marked on the datasheet as estimated | version 2 (see below) |
| After an import or a pass: which photographs gave nothing to hold and why, in the Library | built: one sentence each in the Library and the Live page, relaxed placements named; open: nodes updated to `sfm/colmap` 7, a look in a browser, the same after an import before any pass |
| A splat in the photographs-only workflows by default, once Kitchen2's shows what it gives | open: the pass runs (`Kitchen2 photos and splat` on the X3) |
| The dense point cloud as a product: kept, drawn on the Live page, exported as PLY | part: built for `mesh/openmvs`; open: a real OpenMVS run, the cloud of a fused (phone depth) mesh (the server forwards only its mesh), LAS, LAZ and E57 (new libraries) |
| The splat as an extra: skipped with a warning when no node can train one, added to a finished pass with "+ Splat" | built |
| The phone picks a photographs-only workflow when photographs come from the library: Kitchen2 ran as `iPhone with LiDAR` | open |
| The Live page shows the full pass's numbers once there is one: it showed the preview's 115 placed beside the pass's 139 | open |

## Intake review (2026-12-25)

| Item | Status |
|---|---|
| A half import after a quit; unreadable files called verified and deleted; no repair of a damaged original; formats passed over unsaid; a video deleted on cancel or failure; still decoders in the Studio's process; eight smaller ones | built, with tests in `tests/service/test_intake.py`; see [RC-TA](../adr/RC-TA.md#an-import-that-breaks-off) |
| The phone treats `done_short` as still running: it keeps its copy and says the frames are pending (`SendCoordinator.swift`, `frames` and `drop`) | open: an iOS change |
| A second review: rejected bytes lost beside videos; a dead decoder blaming good files; a thread per decode call; a deleted project's staging clearable; damaged or missing staged files passing; a second Studio taking over imports; a killer file resumed for ever; and the smaller ones | built, with tests in `tests/service/test_intake_review.py` and `test_intake_model.py`; see [RC-TA](../adr/RC-TA.md#an-import-that-breaks-off) |
| "Reveal" for a file that could not be read: its path is shown, no file manager is opened | open |
| The list of files that could not be read is on the import page, not yet in the Library | open |
| Abandoned uploads do not expire; they count against their sender's free space until cleared | open |
| The preview opens a HEIC original in the Studio's process | open |
| Decoder worker on Linux and Windows | open: run on macOS only |

## AI pathways (owner, 2026-12-25; after the items above)

| Item | Status |
|---|---|
| An MCP server in the Studio: a person's own agent reads projects, runs, datasheets, the not-placed and gap lists and the nodes, and may start a pass or an export, each tool with a declared caller like every route | first increment built (2026-12-27): a login of its own for an agent, `recon mcp` on stdio and ten read tools, the coach's analysis among them; acting tools with approval come next ([RFC-0024](../rfc/RFC-0024-ai-pathways.md), decided by the owner) |
| The reverse: the Studio calls an OpenAI-compatible endpoint the person names (a local model or a hosted one) for features such as advice on a weak reconstruction, a written summary of a datasheet, tags and a description for a project | open: in the same RFC; nothing leaves the machine unless the person names an endpoint |
| A first few built-in features on those two paths | chosen (RFC-0024): the read tools, the coach's analysis in plain code and its read tool, acting tools with approval, then a model's wording of one finding at a time |

## For version 2 (owner, 2026-12-25)

| Item | Status |
|---|---|
| Large sets: up to 10,000 photographs in one project. The first large item of version 2, to be discussed with the owner before any building (moved from version 1, owner, 2026-12-25). The memory estimates measured on real nodes and the test sets S2 to S5 belong to it | not started: a discussion first |
| A learned matcher (ALIKED with LightGlue through an ONNX runtime) beside SIFT: the installed pycolmap lists it and cannot run it ("requires ONNX support") | [the plan](plan-learned-matcher-2026-12-25.md): onnxruntime in the node package, COLMAP's published models; on 60 kitchen photographs it placed 57 in one model where SIFT made two of 36 and 15, at about 60 times SIFT's matching time on the CPU; not built in version 1 |
| Flat blank areas filled from an estimated depth or a fitted plane, marked as estimated | not started |
| AI pathways: an MCP server in the Studio for a person's own agent, and the Studio calling an endpoint the person names (the section above has the detail) | moved from version 1 (owner, 2026-12-25): a new capability |
| Stereo depth cameras (OAK-D Lite, RealSense D435f) as an input and a workflow | moved from version 1 (owner, 2026-12-25): a new capability |
| Sets above 10,000 photographs in one project | not started |
| A server per workflow step (cameras here, the splat on a friend's machine) | not started |
| Credits, billing and a hosted rendering service (RFC-0021 section 8, the right column) | set aside |
| A camera attached by cable | set aside |

## Found by the reviews of 2026-12-25 and still open (version 1)

| Item | Status |
|---|---|
| The phone shows a project's results: the finished model, point cloud and splat of a pass, the datasheet's summary and what was not placed, from the Studio it is paired with (owner, 2026-12-25: in version 1) | built (the app's Results, `/phone/projects/{id}`, light copies); checked in a browser and the simulator; open: a real phone (load times, gestures, memory) |
| SIFT with domain-size pooling places 138 of 149 kitchen photographs against 133, and on ETH3D kicker places one photograph 22.7 degrees wrong on as few as 2 points: a minimum of points for a photograph of the first round too, then measured again on the sets with true poses, then the memory formula | built: every photograph placed by the images alone needs 15 points and at most 1 px over the model's mean; a workflow may choose the `thorough` search; see [RC-TA](../adr/RC-TA.md#why-a-photograph-is-not-placed). Measured again, three mappings each: 135, 136 and 138 kitchen photographs against 133, and no wrong pose on kicker, courtyard or pipes |
| Whether `thorough` becomes the default for photographs-only workflows: the kitchen gain is 2, 3 and 5 photographs, and the rule asks 3 | open: the owner decides |
| A location whose disk is gone for good: an action that stops using that folder (the move is closed by "give up"; the catalog still points there) | open |
| The memory estimates for large sets, measured on real nodes (500 photographs without depth ask 44 GB for the mesh today; 10,000 ask about 122 GB for the cameras) | open: with the large-sets item |
| A second review of the storage moves as changed | open |
| The Library's thumbnails of phone captures, turned upright: seen in a browser | open (built; a shell rule refused the browser to the implementer) |
| Abandoned uploads expire; a file that fails at every "Finish importing" can be put aside | open |
| A photograph's body is kept on the phone until the finish answer, as a video's is | open |
| Two tests that fail under a loaded machine and pass alone (the Library listing in 2 s; the hungry stage's memory stop on macOS) | open: find the cause |
| The new build on the server, both Studios and the nodes; a pass on each | open |
| The phone's projects-first arrangement (owner, 2026-12-25): Projects with Recent and cards with pictures; a project with its results, Capture, Photographs, Video and what the phone holds | built; checked in the simulator against a test Studio; open: a real phone (capture and back, a send in progress, the swipe back, VoiceOver) |
| The gap list and the advice in a photographer's words: action first, the scene's terms, numbers apart, a `short` line (owner, 2026-12-25: not clear where to go) | built in the engine, the Studio and the phone app; open: seen on a real capture by the owner |
| Capture guidance after the owner's first phone run (2026-12-25): the NEXT line whole, labelled arrows, the "i" sheet, no empty runs, "This run" apart from the project, gaps shown on a floor map, in the room and on their photographs | built; checked by unit tests and, without a camera, in the simulator; open: the markers, arrows and live map on the real phone |
| The Studio sends each gap a `short` instruction of about 34 characters, and words a stored gap list again when it is read | built; open: a real phone |
| A gap's marker is its sphere, and the place to stand is worked out on the phone from the photograph that saw it | built in the engine (`outline`, `viewpoints`), tested on synthetic surfaces; open: a real capture, and the phone still works out its own standing place when `viewpoints` is empty, with no floor or drop check (`CaptureScreen.stand`) |
| A phone cannot delete a run: the empty run of 2026-12-25 19:25Z stays until it is deleted | built: a phone removes its own empty run, and a run ended empty is removed; that run has no pairing recorded, so the owner deletes it in the Studio |
| A pass at the phone's poses never read as out of date | built: `added` and `removed` against its datasheet's list; open: the phone app's `placed` is optional |
| Gap cards of an underwater, drone or camera project speak as a phone walk | built, gaps and advice, from the workflow |
| Closing review: a place to stand could be over a drop; a straight edge gave no gap; "covered" with nothing measured | built, each with a test; open: a real balcony-like capture and a real straight edge; a mirror or a hole in an observed floor still counts as no floor, so fewer places are offered |

## The owner's decisions of 2026-12-26

| Question | Decision | State |
|---|---|---|
| The shell guard and Electron | `electron` is allowed; it runs (`v45.8.2`) | the packaged app, unsigned, starts |
| Key projects | archives of the real captures on the X3's `/work` disk with one re-import proven, and a "protected" switch on a project that makes delete refuse | archives done: Kitchen-lidar, Kitchen2, Listening station, Living room and Desk in `/work/recce-archives` on the X3 with `SHA256SUMS`; Kitchen-lidar imported back, 425 of 427 files identical by checksum (the catalog database and `project.json` differ, by the new id), and that copy deleted; the switch is built, not seen in a browser |
| Restart of the dev server on the build that removes unnamed uploads | yes, without a copy first, once CI is green | waits for CI |
| The share page's three.js | the share gateway serves it from Recce's own files, the version the Studio uses; nothing comes from unpkg | built: three.js 0.188.0 vendored and served under `/s/_viewer/`, no outside origin, a textured cube drawn in Electron; open: not seen in Safari, Firefox or on a phone, behind a proxy with a path prefix, as a protected share in a browser, or with a real reconstruction's mesh |
| The courtyard accuracy test that measured 0.895% once under load | the bound stays 0.5%; the cause is found first, by repeating the test under load on the X3 | reproduced on the X3: 3 of 10 runs under load place one photograph about 23.6% of the scene's size away (`centre_max` 23.587 against 0.386); the cause is being diagnosed |
| `thorough` matching for photographs-only workflows | the standard mode stays the default | closed |
| A share on a server with no public address | allowed, with a notice beside the link that it opens only on the network or Tailscale | built: both share routes answer `reach` and `reach_words`; open: the notice is not seen in a browser |
| The desktop app's first build | Apple silicon Macs on macOS 15 or newer; Windows is a first unsigned try afterwards; Intel Macs and macOS 14 are not served | RFC-0023 is Draft v0.2 |
| A Studio already running when the desktop app starts | the app refuses to start and says so | RFC-0023 is Draft v0.2 |
| Phones in the desktop app | off until switched on in the first-run setup | RFC-0023 is Draft v0.2 |
| Quitting the desktop app during local work | the app asks: keep running in the menu bar, or stop and quit | RFC-0023 is Draft v0.2 |
| The desktop app's packager | `@electron/packager` with our own signing script, and Electron's built-in updater: approved | the packaged app, unsigned, starts, at 1.0 GB; signing is untested; the keychain holds Apple Development and Apple Distribution certificates only, and a build outside the App Store needs a Developer ID Application certificate |
| The desktop app's tests | part of `make ui` and CI's first job | built |
| Tests that behave differently here and in CI | the test setup removes TMPDIR for every test on every machine, and one check fails if engine code uses the system's temporary folder | built: TMPDIR is removed in the test setup; the check found two places, `decode.py` and `phone_copies.py`, both fixed |
| Sign-in links | on when the Studio opens its own window or runs as the desktop app; off for a Studio started as a service unless switched on | built; the desktop app starts the service with `--no-open`, links off, and signs its window in itself |
| The phone's unencrypted connections | always TLS: the allowance for plain HTTP goes, if a pinned self-signed Studio certificate passes on the phone without it | built (the plain-HTTP allowance is gone); not yet tried on the phone |
| Where a phone can reach a Studio (owner, 2026-12-26) | With the Studio's own certificate the phone reaches it on a home network or over Tailscale only; a certificate of the person's own (`--tls-cert`, `--tls-key`, `--public-name`) lifts that in version 1 (owner accepted the limits) | built and tested with a test authority only; ships in version 1 unvalidated on real infrastructure: the owner validates it end to end later (a real Let's Encrypt certificate, a real domain, the iPhone), after version 2 work, not now; not in the desktop app |
| App Review without a Studio | a built-in demo mode: capture works and results show one bundled sample project | built (version 0.1.0) |
| A switch for node scoring | a switch in the server's settings: off, a task goes to the first free node that can run it | built: the server's setting and a switch in Settings on each server the Studio owns, with tests of the server and the proxy; open: the switch is not seen in a browser, nor tried against the real nodes |
| A catalog folder found while the damaged list is repaired | a one-press Add beside it, named after its folder, and the Studio says the name may differ from before | built |
| The app icon (owner, 2026-12-26) | a simpler, better icon for the iPhone app, and the same one for the desktop app; candidates shown to the owner first | candidates shown; the owner chose the mesh direction; variations D1 to D6 shown, choice pending |

### Open after today's work

State at version 0.1.0: the quit question uses `GET /api/v1/activity`, and `scripts/check_docs.sh`
runs on bash 3.2; the hang on quit is unexplained still.

- No new Studio screen is seen in a browser.
- The desktop app's quit question misses phone uploads in flight, imports in a catalog that is not
  open, and archive imports and exports. It needs `GET /api/v1/activity`.
- The development shell hung once on quit, unexplained (1 in about 33).
- `scripts/check_docs.sh` needs bash 4 (`mapfile`) and fails on this Mac.
| Protection and what is not in the project (owner, 2026-12-26) | protection does not block clearing abandoned uploads or deleting a server job's remote copy; a project whose record is damaged keeps blocking the delete of its catalog | closed |
| The desktop app's quit question (owner, 2026-12-26) | a route `GET /api/v1/activity` reports all running work, so the question sees phone uploads, imports in other catalogs, archive imports and exports | built (version 0.1.0) |
| Phones switched on from the page (owner, 2026-12-26) | the desktop app confirms with its own dialog first | built (version 0.1.0) |
| Electron's debugging entry points (owner, 2026-12-26) | switched off in the packaged app with `@electron/fuses`: approved as a dependency | built (version 0.1.0) |
| The port for phones in the desktop app (owner, 2026-12-26) | fixed, 8710 | built (version 0.1.0) |
| `scripts/check_docs.sh` on bash 3.2 (owner, 2026-12-26) | the script works there, so `make check` can pass on a Mac | built (version 0.1.0) |
| The app icon, chosen (owner, 2026-12-26) | D2, glass facets: a light tip, four facets in graded blues, points on the corners | built (version 0.1.0) |
| The courtyard accuracy outlier, cause and fix (2026-12-26) | cause: a repeating-facade mismatch. One photograph (DSC_0298) is registered early on a few hundred verified matches with another stretch of the same facade, before its true neighbours are in the model; it lands 24.6% of the scene away, turned 90 degrees, with 254 points at 1.39 px against a limit of 1.49 px, and the mapper never re-examines it. Runs differ because image ids and multithreaded mapping are not deterministic; one thread is deterministic and four to five times slower, and can still pick the wrong placement. Fix in `sfm.py`: each placed photograph's verified matches with the other placed photographs are checked against the model's geometry; under 40% agreeing, it is taken out, worst first, and placed again with its neighbours present; if it still disagrees it is reported as not positioned reliably | built and tested: saved bad models go from 23.6% to 0.41-0.50% worst error; 10 of 10 courtyard runs good under load (one of them repaired); pipes and kicker unchanged. Open: the 40% threshold rests on three ETH3D sets; the kitchen sets, large sets and action cameras are not run; a group misplaced together is not caught; the phone-pose path does not use the check; the stage versions are not bumped yet |
| Full control of a node from the Studio (owner, 2026-12-26) | what each node holds; clear the cache, reset, and set how long results are kept and the cache's size and age | built and tested; open: nothing runs against a real node until the nodes are updated; not seen in a browser; memory and threads stay install-time |
| The 12-hour rule (owner, 2026-12-26) | configurable, 24 hours by default: per node how long a result is kept, per server how long a late one is taken | built and tested; open: as above |
| Full control of what a server holds (owner, 2026-12-26) | list and delete jobs, share links and unused uploads from the Studio; the server's owner also any member's | built and tested; open: not seen in a browser, not run on the dev server's data |

## Closing version 1 (owner, 2026-12-26)

1. This round through the gate, pushed, CI green, the dev server restarted.
2. The accuracy fix run on the owner's kitchen sets.
3. The second closing review of what was added since the first.
4. The final build deployed to the X3 Studio and the nodes.
5. The code tagged as version 1 and a release made on GitHub, before any work of version 2
   (owner, 2026-12-26).

All five are done (2026-12-26): version 1 is 0.1.0, tagged `v0.1.0` on `10e22b6` and released on
GitHub.

Moved to the time version 2 is built, on the owner's word: the owner's hands-on round (the new
phone build, a real card with RAW and action-camera files, a second disk, a friend joining a
server, the desktop app from Finder), and signing the desktop app with a Developer ID
certificate. The own-certificate option is validated end to end then as well.

## Second closing review (2026-12-26)

Four reviews: no blocker, four majors and about 26 minors, all fixed except these.

| Left open | What it means |
|---|---|
| A background upload on the phone still follows a redirect | the photograph's body can reach a plain-HTTP address; the token does not; only the holder of the pinned key can issue the redirect |
| Photographs with depth maps have no in-app way back from an old place | the take-in leaves them there, with their maps, and says why |
| A library injected through `DYLD_INSERT_LIBRARIES` still loads into the unsigned desktop app's own processes | closed by signing with the hardened runtime |
| The installer is untested under Linux's shell | open |
| The first update of today's nodes | still relies on the 2-second guard |

## Version 2, the shape of the plan (owner, 2026-12-26)

Two streams run side by side.

Stream A, large sets: a project of 10,000 photographs from action cameras and from DSLR or
mirrorless cameras runs to the end on the three nodes in use today. The work a node gets is cut
into packages so that its memory stays within what the node has. There is no such set yet: the
owner can photograph the whole apartment with the phone, and public sets are being looked for.
The first step is to measure where today's pipeline breaks.

Stream B, the easier items, in this order, moving fast: AI pathways (an MCP server and an
OpenAI-compatible endpoint), the learned matcher, blank areas from estimated depth, then the
smaller items (sets above 10,000, a server per workflow step, a camera attached by cable).

Credits, billing and a hosted edition are set aside and in no plan.

### Public sets for stream A (looked up 2026-12-26; nothing downloaded, figures as read on the sources' pages)

| Set | What | Largest scenes | Licence | Access |
|---|---|---|---|---|
| Wildflow Sweet Corals | GoPro stills of reefs, underwater, two cameras | Pemuteran P1 10,246 photographs (40 GB); 13 patches from 2,938 | CC-BY 4.0 | Hugging Face, open |
| Meta Eyeful Tower | Sony mirrorless rig, interiors | raf_emptyroom 8,030, workshop 6,300, kitchen 6,024, apartment 3,960 (apartment 20 GB at 4K, 92 GB full size) | MIT | an open S3 bucket |
| Ifremer Eiffel Tower vent | deep-sea video frames | 18,082 over four dives, 3,699 to 5,493 a dive (48 GB) | CC BY-NC-ND 4.0: ask before publishing pictures of results | direct archives |
| ScanNet++ | iPhone video and mirrorless fisheye with a laser scan | about 7,200 phone frames for a room | research only, a signed form | on request |
| USGS SQUID-5 Florida reefs | five machine-vision cameras, underwater | 94,567 to 195,839 a release | CC0 for one release | public, by survey line |

None found: a hand-held DSLR set of this size with an open licence, a whole-apartment set of phone
stills, a large action-camera set on land, a wreck or a cave with its photographs. The poses that
come with Eyeful Tower and Sweet Corals are made by photogrammetry, so they are no independent
reference for accuracy.

### Sets to show as proof of value (looked up 2026-12-26; nothing downloaded, figures as read on the sources' pages)

| Set | What | Photographs | Reference | Licence | Size |
|---|---|---|---|---|---|
| Abyssal (Zenodo 21824088) | two WWII wrecks from US National Park Service survey imagery | 1,294 and 2,239 | cleaned photogrammetry models, no independent survey | CC BY 4.0, applied by the depositors: ask the Park Service's Submerged Resources Center before marketing use | 3 GB |
| Wildflow soneva-corals | one Maldives reef plot on four dates, GoPro | 476 to 2,012 a survey | 0.5 m scale bars | CC BY 4.0 | 1.5 GB for one survey |
| USGS Lower Florida Keys restoration surveys | coral restoration sites, compact camera in a housing | 2,761 to 6,874 a site | a companion release of point clouds | CC0, as a search summary says: confirm on the page | by transect |
| Living-coral accuracy set (Zenodo 23674764) | coral pieces against in-air models and Metashape | 228 in the sample | in-air photogrammetric models | CC BY 4.0 | 1.1 GB |
| Garlo ancient well (Zenodo 24037407) | a stone well, camera and drone | 1,465 and 647 | 10 laser-scanner positions, to be registered | CC BY 4.0 | 34 GB |
| Iuvanum theatre (Zenodo 17431997) | an ancient theatre from a small drone | 169 | two laser scanners and 15 control points | CC BY 4.0 | 8.4 GB |
| Chauvet Cave excavation floor (Zenodo 24554959) | the floor of a painted cave | 2,199 | none stated | CC BY 4.0: ask the project before promotional use | 53 GB |
| HovoPhoto40 (Zenodo 16631844) | a mountain summit from 40 photographs, five dates | 40 a date | total-station points, about 4 mm | CC BY 4.0 | 0.6 GB a date |

Of the sets in use, ETH3D, SQUID and USEGEO are CC BY-NC-SA and ARKitScenes bars commercial use:
their results are for testing, not for a product page. AquaMVS, EuroSDR RPAS and the Intraleo cave
are CC BY 4.0. Not found: a cave with photographs and a laser-scan reference; more than two wreck
sets with their photographs under an open licence.

### Ideas for the end of version 2 (owner, 2026-12-26)

Rented and temporary render nodes: a node that exists for one job or one evening and then goes.
Questions to work out: whether GPU servers rented from Higgsfield (an RTX 6000 class, offered
through its MCP tools) can be registered as nodes; which kinds of rental service fit (GPU
marketplaces by the hour, cloud spot instances, serverless GPU); how such a node reaches the
server (it only needs to call out, the server must be reachable by it); what "temporary" means for
a member's files and the usage records; and two or three options that are very easy to use. Not
researched yet; nothing here is verified.

Version 2 is about trying Recce on many real sets and tuning it (owner, 2026-12-26): variety
counts, not only underwater. Being fetched to the X3's dataset folder on 2026-12-26: Sweet Corals
Pemuteran P1 and the Eyeful Tower apartment at 4K (large sets); under `showcase/`: Abyssal, the
coral accuracy sample, MANATEE (RAW), Garlo well, Iuvanum theatre, the Chauvet floor, the antler
harpoon, HovoPhoto40 (five dates), four dates of one Soneva reef plot, four OpenDroneMap drone
sets (aukerman, seneca, zoo, sheffield cross), the Jablunkov fortifications, and two Zip-NeRF
interiors (nyc, london; undistorted). Not fetched: the USGS Florida Keys surveys (by hand, by
transect), MuSHRoom (iPhone rooms with a laser scan, CC BY 4.0, 47 GB), the coral set's 18.6 GB of
models, the other five archaeological objects.

Disk on the X3 (owner, 2026-12-26): at least 200 GB stay free, so the first fetch is a subset of
about 126 GB: the two large sets and the `showcase/` sets except the Garlo well (34 GB) and the
Chauvet floor (35 GB). Waiting for the extra disk: those two, MuSHRoom (47 GB), the other five
archaeological objects (72 GB). Archives are unpacked one set at a time.

| Open finding (2026-12-26) | State |
|---|---|
| The pipes accuracy test failed once in a full gate under load: rotation 0.676 degrees against 0.6, centre median 0.405% | not reproduced in 140 runs (old and new code, the Mac and the X3; highest rotation 0.56); the agreement check took nothing out in 50 runs; most of the test's rotation figure comes from aligning on 14 camera centres that lie almost in one plane (aligned on orientations: 0.17 to 0.27 degrees); a second solution with centre median 0.378% was seen once in 100 runs. The owner's decisions: the round is pushed with this open, the limit stays, and the test keeps a failing run under `$RECCE_DATA_DIR/kept/sfm-accuracy` with what the agreement check saw |

### Housekeeping, the owner's answers (2026-12-26)

| Question | Answer |
|---|---|
| Does "Reset node" forget the pairing | no: it cleans the node and keeps it paired |
| Project names stored on the server | decided 2026-12-26, built: a name goes only to a server the Studio owns ([ADR-0012](../adr/ADR-0012-a-projects-name-goes-only-to-a-server-the-studio-owns.md)); the project's hidden id is the identity and a rename shows at once, since the Studio matches by id; open: the joined-server wording is not seen in a browser |
| The server deletes finished jobs after N days, off by default | yes, in version 2 |
| Memory and threads changed from the Studio, the node restarting its service | yes, in version 2, with the other node changes for large sets |
| Names sent only to a server the Studio owns, ids only to one it joined | decided 2026-12-26, built |

### The agreement check after the kitchen sets (2026-12-26)

| Finding | State |
|---|---|
| The first check (under 40% agreeing) cost Kitchen2 four photographs a run: 135 placed against 139, none shown wrong | fixed: a photograph goes only when its strongest partner also disagrees (under 20%); 139 of 155 in three runs, nothing removed; the courtyard case is still repaired (24.58% to 0.46%) |
| A group of photographs placed together far from the rest: Kitchen2, 2 of 10 runs before the check, 1 of 10 with the first check, about 20 photographs | a check on groups: found and placed again on both saved models (22 wrong to 1, 2 wrong to 1); no group found in any good model of Kitchen2, Kitchen-lidar or courtyard; the new code did not produce one in 3 runs, which says nothing of the rate |
| Photograph 000147 of Kitchen2 sits in a doubtful place in some runs (12 degrees off) and passes at 0.2; 0.3 would take it out, and would also take out 000089 once | open: the owner's call, one constant |
| No true reference for either kitchen: "wrong" means far from where the other runs agree | open: stream 1's ruler and the sets with a laser scan answer it |

