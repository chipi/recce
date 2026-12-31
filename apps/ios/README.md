# Recce Capture (iOS)

The capture app of the first end-to-end slice (E2E-1). SwiftUI and ARKit, no third-party packages. It pairs
with a running Recce Studio, starts a run, takes photographs with ARKit's pose, intrinsics and LiDAR depth,
and sends each one to the Studio as it is taken. Design: `docs/photogrammetry/concept/RC-04-technical-architecture.md` section 5
and `RC-03-data-catalog.md` sections 2.2 and 2.3.

## What it does

The screens follow the RC-M8 mock-up (`mockups/RC-M8-capture/`), agreed by the owner on 2026-12-23.

| Screen | Does |
|---|---|
| Splash | The RC-M8 iceberg (SceneKit), revealed from the peak down, then the wordmark and the paired Studio; a tap skips it |
| Pair | A Studio's QR code (opened by the Camera app) or its address and 6-digit code; the token and the pin go to the Keychain. On a phone that is not paired, **Try without a Studio** (below) |
| Projects | The paired app's home: the Studio chip, Recent, every project as a card with its picture, search, New project (no name: named for today), and a line for work the phone holds |
| Project | The picture, the counts, Results (with the pass's outcome, and a pass that runs or failed; where the Studio allows it, start a first look or a full pass, add a product, stop), Capture · Photographs · Video, what the phone holds of this project, and Before the next pass (Next capture without a finished pass) |
| Add photographs | Sends photographs taken elsewhere into the project: from the photo library, or from Files (a card reader or a drive plugged into the phone) |
| Add video | Sends one or more videos the same way; the Studio takes the frames |
| Capture | Pro-camera style: a data strip (tracking, distance, ISO, shutter, white balance), a focus box (green at a usable distance with tracking, yellow too near or far, red when lost) with the distance, the way to the next frame and the last frame's tally under it, a level, the coverage veil, an edge arrow toward the unseen part of the room, one bar (the share done and the counts; for the first seconds the shades with their words), Video and Photo, the running time inside the stop button, a red border while recording, End (it waits for the queue), and "i" for what each element means. The rate and End controls grow with the text size and move under the shutter when they no longer fit beside it; the top bar and the counts stay compact |
| Capture the gaps | The same view guiding to one gap at a time: a disc at the gap in the room, an edge chevron off screen, closed when the Studio drops it |
| End of run | This run: what reached the Studio, how it placed the photographs, why it held the rest. The project so far: its advice and the open gaps, on a floor map with the chosen gap's card, its photograph outlined and "Show me" |
| Settings | Image format (HEIC or JPEG), quality (HEIC at 90 by default), the Record rate, Send photographs over mobile data (off), and at the bottom the app's version |
| Results | A project's finished full pass, from its screen: the Studio's page for a phone, full screen |

**Over Wi-Fi only** (`Sources/MobileData.swift`). Every upload of a photograph or a video, in front and behind
it, carries the system's own limits: `allowsCellularAccess`, `allowsExpensiveNetworkAccess` (a hotspot) and
`allowsConstrainedNetworkAccess` (Low Data Mode), all false unless the person turned the setting on (then only
Low Data Mode holds) or tapped **Send now** for that batch. A task with the system keeps the limits it was made
with, so a change of the setting, and a launch that finds tasks made under another rule, cancels them and hands
the files over again from the bodies kept. `NWPathMonitor` is read for the words only.

**Projects first** (`Sources/ProjectsScreen.swift`, `Sources/ProjectScreen.swift`, and what they say in
`Sources/Projects.swift`). Opening a project chooses it for capture and uploads. The app keeps the open project
and returns to it after a relaunch; a capture in progress comes first. Recent is the projects opened on this
phone, per Studio and catalog. A card's picture is `GET /projects/{id}/thumbnail`, kept in memory and in Caches
until the project or the picture changes. A project's header also reads `GET /projects/{id}`, and its Results
`GET /projects/{id}/phone` and `/scale`; the screen reads them again every ten seconds while a pass runs. Next
capture reads `/advice`, `/gaps` and, where there are gaps, `/preview`; it shows two of each and "Show all". A
field an older Studio does not send is taken as not said: no outcome shows the share placed without a warning,
no `latest_job` says only that a pass is running, and no `gps` says the size is from the phone's positions.
While the Studio does not answer, the list read last is shown greyed
and nothing starts.

**Before the next pass** (`Sources/NextPass.swift`). With a finished full pass, `GET /projects/{id}/next-pass`
takes the place of Next capture: three things to do, "Show all", what changed since the pass before, then
Capture, Photographs and, where the Studio offers it, Full pass. The Studio chooses, ranks and words; the app
draws, stands each photograph upright and circles the place. While the Studio reads the pass the app asks
again. A Studio without the route keeps Next capture. Where the Studio serves the plan's page (`plan_page`), the block
also shows the plan from above, drawn by the app from `map`, and opens `/phone/projects/{id}/plan` full screen;
where up is unknown there is only the button. `NEXT_RENDER_DIR` with a `blocks.json` in it makes
`NextPassTests` draw the blocks into that folder.

**Starting, adding and stopping** (`Sources/Passes.swift`). The buttons are the `offers` of
`GET /projects/{id}/phone`, drawn as sent; an older Studio, or one whose switch is off, sends none. Each asks
for a confirmation, then posts to `/projects/{id}/phone/start/...`, `add/...` or `stop/...`. After a lost
connection the request is sent again for 30 seconds, which is safe because the Studio starts nothing from a
reading that is out of date; after that the project is only read until the answer is known.

**Try without a Studio** (`Sources/Demo/`) is for App Review and for anyone who installs the app first. The
screens read a Studio through `StudioBrowsing`; in the demo `DemoStudio` answers it from the app and there is no
`StudioClient`, so no request is made. A banner on every screen says "Demo · nothing is sent", with **Pair a
Studio**. Projects shows one sample; its Results are a native SceneKit view of a small model with a made-up
summary, not the Studio's page. Capture works as usual, and `DemoQueue` removes each photograph as soon as it is
written: nothing is kept, queued or sent later. Adding photographs or video and making a project are off.
Settings changed in the demo are put back when it ends, and the phone's own photographs and sends are not
shown in it. The demo ends when the app is closed. `Tools/make_demo_sample.py` writes the sample (`sample-model.json`,
`sample-results.json`) from formulas: no photograph or dataset is in it. `-demo` opens it in a Debug build.

**A run is made at the first photograph** (`AppState.openRun`, `RunOpening`). A capture that ends with nothing
taken leaves no run at the Studio and shows no report: it returns to where it was opened from. End waits while
the run is being made. A run made and left empty (the first photograph could not be stored) is removed with
`DELETE .../runs/{id}`; an older Studio refuses, and it is ended as any run.

**Guidance to a gap** reads one state (`GapGuide`), so the NEXT strip, the marker in the room and the floor map
change together.

- Where the Studio sends a gap's `outline` (in the world `region.centre` is in), the marker, the outline on the
  photograph and the maps follow that boundary: a line for an edge, a filled loop for a region. Where it sends
  `viewpoints`, the floor ring stands under the first one the room's mesh does not hide.
- **Where to stand is never guessed for a new Studio.** A gap that carries `viewpoints`, even empty, gets a
  standing place only from that list; with none there is no ring and no path, and "in position" is the gap seen
  from 0.5 to 3 m within 30 degrees. A gap without the key (an older Studio) gets one only on floor ARKit has
  detected under the spot and scanned (`StandingPlace`). The "i" sheet and the first capture say to look where
  you walk. The path to the ring is drawn only when every point of the straight line from under the phone, one
  each 0.25 m, is on a plane ARKit classifies as floor with no step over 0.3 m; otherwise there is no path, and
  it is never routed around anything (`FloorPath`).
- The marker (`Sources/GapMarkers.swift`) is SceneKit objects in the AR view: the boundary, or corner brackets
  of the gap's sphere, with a leader to a label (the Studio's `short`, else its title, and the distance), a ring
  on the floor toward the photograph that saw the gap, which fills as the phone gets there, and chevrons to it.
  Each is drawn a second time without the depth test, faintly, so the room's mesh fades it and does not hide it.
  Reduce Motion stops the breathing and the easing.
- A gap gets a marker and a place on the live map only when every run that saw it was begun since the app
  started: ARKit starts a new world at each launch, and the Studio puts each run at its own device poses. The
  app saves no ARWorldMap, so an earlier launch is not relocalised. Its picture and its card stay.
- The floor map (`Sources/LiveMap.swift`) is off until its button is pressed: a corner inset, or wide under the
  NEXT strip, between the strip and the aim box; north up or following the heading; redrawn ten times a second.

**Video and Photo.** Video, the default, keeps frames from ARKit's video stream (1920 × 1440 on an iPhone 15
Pro, silent, with the same pose and depth): one each time the phone has moved 15 cm or turned 10 degrees since
the last, while tracking is normal, at most at the rate chosen (0.5, 1 or 2 a second), and only while five or
fewer wait to be sent, so the capture never outruns the upload. Photo takes one high-resolution still per tap
(2016 × 1512 on the iPhone 15 Pro, with the system's shutter sound).

**Two hints** take the NEXT line under the top bar, in this order before the next gap. "Slower" shows for 1.5 s
when the camera turns faster than 45 degrees a second or moves faster than 0.6 m a second, and Video takes nothing
while it shows. "Also from higher or lower" shows once a run, after the 30th photograph, when the camera heights
span less than 0.3 m. The thresholds are estimates (`Sources/CaptureHints.swift`).

**Add photographs** sends original files, one upload per file, with the system's background uploader:
`POST /projects/{id}/uploads` with the number of files, one `.../uploads/{run_id}/files` per file (with `index`,
its place in the batch, from 1, and after the file its `sha256`, taken while the body is written), then
`.../finish`. Files from Files are also declared at the start (`items`: index, name, bytes); library photographs
are not, because their size is unknown until each is opened.

**The workflow** of an upload follows what is picked: `dslr` when every file is RAW (ProRAW, DNG, camera RAW),
otherwise `camera`, and `action` for videos. It shows as one line with a menu of the Studio's workflows, where
`iphone` is marked as for capture in the app; the app never preselects it. The upload start carries it as
`workflow: {id}`, and a project made for the upload is created with it. A Studio without that workflow leaves
the upload on the project's own. The override applies to the import: a full pass follows the project's
workflow.

**Add video** (`Sources/Videos.swift`) takes MP4, MOV and M4V from the library or Files, each up to 8 GiB, and
sends each with `.../uploads/{run_id}/videos` through the same background uploader and send record, its body
written from the file in pieces and uploaded from disk. A library video is copied into the app's scratch folder
only when the phone has room for its body and 300 MB more; the library's and the card's originals are never
deleted. The sending screen shows one tile per video with its length and the bytes sent.

The body is the phone's copy of the video. It is kept, apart from the send (`send/videos/`, listed in
`send/videos.json`), until the Studio has answered with the phone's own SHA-256 and every run that takes its
frames says `done` or `done_short`. The line reads "2 videos sent · the Studio is taking frames" until then, and
"2 videos · 312 frames kept" after; a video that breaks off reads "1 video · 212 frames kept · the video ends
early at 0:41 of 1:10". A run that is `cancelled` or `failed` leaves the video at the Studio, which can take its
frames again; the phone says "The Studio has the video; its frames were not taken", with the reason, and sends
nothing by itself. A lost upload (404), a stopped send, a video the Studio rejects or a failed run keeps the copy; Cancel
removes the copies of videos not yet sent. Settings, "On this phone", counts the copies the Studio has not
confirmed and deletes them on request. The app asks for them again when it comes to the front.

The app deletes no original. It reads a library item without Photos permission, so it cannot delete one, and it
opens a file in Files or on a card for reading only. What it removes is its own: the scratch copy of a library
item once the body is written, and the body, a photograph's when the file's answer settles it and a video's
under the rule above.

**A photograph's body stays until the finish confirms it.** A file's own 200 is not the word to delete on: the
body is kept until the upload's finish is answered, so a file the Studio then lacks (409, `missing_indices`)
goes again from it, after a relaunch too. Settings, "On this phone", counts them. A phone that runs short of
room lets them go, those it can read again first (`Sources/SendRoom.swift`). A send that finishes partial
closes the upload, and what the Studio lacks by then is reported, not sent again.

**A full Studio** (507 naming this phone's unfinished uploads) holds the send: the screen lists them with
"Clear them", which removes them (`DELETE .../uploads/{id}`) and goes on. Nothing is removed without the tap.

**What goes on in the background, and what does not.** The background uploader sends only bodies that are
already on disk, and writing one needs the app running. So the app prepares ahead: as many bodies as fit in 2 GB
or a fifth of the free space, whichever is less, and at most 500; one goes alone when it is larger than that.
Each is handed to the uploader at once (`Sources/SendCoordinator.swift`, `Sources/BackgroundUploads.swift`).

- With the app suspended, or ended by the system, the bodies handed over keep going. The system starts or wakes
  the app to deliver their answers, and in the time it gives the app prepares more and can finish the upload.
- The rest waits until Recce is opened. A send finishes with the app closed only when everything was prepared.
- Swiping Recce away cancels the system's tasks. The next launch hands them over again.
- After the app was ended, files from Files are prepared again from their bookmarks. Library photographs not yet
  prepared cannot be read again (that needs Photos permission, which the app does not ask for): they are listed
  as to be chosen again, and the upload finishes partially.
- iOS may delay a task created while the app is behind the front.

**The send record** (`Sources/SendRecord.swift`) is in `Application Support/Recce/send/`: `record.json` (project,
upload, each file's state, size, hash, and for library photographs the identifier and the content types the
picker offered), `bookmarks.json`, `bodies/` and `thumbs/`. It is written as the send goes, so a relaunch
carries on from it, and the sheet, Projects and the project show it. One send at a time. A send that has ended is
forgotten once its result has been seen (its record stays as `last.json` until the next one), and after seven
days at the latest. A send of videos stays on those screens while the Studio takes their frames; a new send
replaces it, and the video copies stay.

**The sending screen** (`Sources/Mosaic.swift`) is a count in a ring, the rate and the time left from the last
20 answers (after five), and one tile per photograph: dim until prepared, then its thumbnail faintly, lit when
the Studio has it, red when it was refused, damaged or unreadable. Above 300 photographs it shows 300 around
the ones going now. The ring closes into a check mark only when all of it arrived.

**RAW.** From the library the app asks for the RAW representation first, so a ProRAW photograph goes as its DNG.
Where the picker offered a RAW type and what it gave is not RAW, the rendition is sent and the result says which,
and why the RAW original could not be read.

- A lost connection, or a busy or unavailable Studio, is tried three more times, after 10, 60 and 300 seconds.
  The finish is tried three more times at once; if it still does not reach the Studio it is asked for again each
  time Recce is opened.
- A file the Studio answers 422 `hash_mismatch` or `size_mismatch` to is sent three more times, then counted as
  "damaged in transit".
- A file over 200 MB (413) or one the Studio refuses is left out, and the rest go.
- A file the Studio finds it cannot read when it finishes the upload is `rejected` in the answer's `items`. The
  result says so with the Studio's reason and that the Studio keeps it.
- A file that arrives while the upload is being finished (409) is not a refused file: nothing more is sent, and
  the finish's answer says what the Studio holds.
- An upload belongs to the token that opened it. A phone paired again mid-send ends the send, says why, and the
  person sends again.
- A lost connection, a full disk (507), an unavailable Studio (503) or a lost pairing (401) stops the send.
- Cancel calls off the system's tasks and finishes with what arrived.
- When a file did not go, for any of these reasons or because the phone cannot read it, the app finishes with
  `?partial=true`.
- When the app holds an acknowledgement for every file and the finish answers 409 with `missing_indices`, it sends
  those files once more, then finishes, partially if some are still missing.
- A 404 on any upload call stops the send and claims nothing: the person sends again.

The result is a headline and one line, and claims no more than the Studio confirmed. Where the finish answers
`items`, they are the account of what was not sent. The headline counts what the
Studio imported (what it received, until the import is counted); the line says what was not sent, grouped by
reason, and what the Studio did not store (already in the project, unreadable, failed). The counts come from the
import's runs (`GET /projects/{id}`), read once a second for a minute after the finish (a Studio that does not answer, as while it restarts, is waited for and uses up none of that), and again each time the app comes to the front until they are counted
(`Sources/UploadReport.swift`). The screen stays on only while the app is preparing files in front.

**The coverage veil** draws ARKit's LiDAR mesh (`sceneReconstruction = .mesh`) over the camera: shaded where no
photograph has seen it, lighter after one, clear after two. Each photograph stamps the 12 cm cells it saw,
under the Studio's limits (0.3 to 3 m, in the frame, facing within 75 degrees); a photograph the Studio holds
takes its stamps back (`Sources/CoverageVeil.swift`).

**The Studio's side** arrives on the project's event stream (`GET /projects/{id}/events`, `Sources/LiveRun.swift`):
`photo_placed`, `photo_confirmed` and `photo_held` set each photograph's status, `gaps_updated` the open gaps. A
gap's centre is in the Studio's world, ARKit's turned z up, so the app turns it back: (x, y, z) becomes
(x, z, -y).

**The catalog follows the Studio** (`Sources/Catalogs.swift`, ADR-0004). The app reads `GET /catalogs` when it
pairs, comes to the front and before it lists projects, and follows `GET /events` for `catalog_opened`. The open
catalog's name is in the Studio chip on Projects; the phone never switches catalogs. A
chosen project that the new catalog does not list is cleared. While a capture runs or an upload is being opened,
the reload waits. A Studio without `/catalogs` shows no catalog.

**A run is held only when the Studio answers 404** to one of its photographs or its end
(`Sources/UploadQueue.swift`). Until then it is sent, whichever catalog is open: the Studio accepts the runs that
were open when it switched. A held run keeps everything on the phone, and each is tried once more when the open
catalog changes, after pairing again, at launch and when the app comes to the front. The capture screen, the
end-of-run screen and "On this phone" say that it waits. The catalog a run records, from the answer to its start,
only words that: "waits for the Studio to open (name)".

**One ARKit world per app session.** The capture session pauses between runs and is never reset, so "Capture
the gaps" draws the Studio's gaps where they are in the room. A relaunch starts a new world: gaps from an
earlier launch are listed but cannot be placed correctly (saving ARKit's world map is later work).

The run header declares ARKit's own convention and the app never converts a pose:
`pose_convention` is `camera_to_world`, `camera_axes: opengl`, `world_up: +y`, with `frame.name: arkit`,
`clock.epoch: unix` and, on a LiDAR device, `depth.registration: aligned`. This is what
`scripts/simulate_phone.py --as-arkit` sends; the Studio converts every pose on arrival and records the conversion.

Per photograph the app sends `POST /projects/{id}/runs/{run_id}/photos` as multipart with the fields `image`
(HEIC or JPEG, the still from `ARSession.captureHighResolutionFrame`, or the video frame where that fails),
`depth` (16-bit PNG, millimetres, 0 for no data), `confidence` (8-bit PNG, ARKit's 0, 1, 2) and `meta`
(the images.json record: `index`, `sensor`, `sha256`, `pose`, `intrinsics`, `tracking_state`, plus
`timestamp_ns`, `exposure_duration_s`, `exposure_offset` and `depth_source`, and the sizes and hashes taken when
the files were written: `bytes`, `depth_sha256`, `depth_bytes`, `confidence_sha256`, `confidence_bytes`).
Intrinsics are ARKit's values as given; the Studio converts the principal point.

**Storage and upload.** Every photograph is written to the phone first, as a folder under Application
Support (`Recce/queue/<run>/<index>/`), with the run's record beside it (`run.json`: project, acknowledged
sha256 list, first intrinsics, ended, the ledger and the Studio's inventory). The queue sends the photographs
one at a time, oldest run first, and retries with a growing delay (1 s up to 30 s) while the Studio is
unreachable; nothing is lost to a dropped connection or a relaunch (`Sources/UploadQueue.swift`).

**The ledger** (`Sources/Ledger.swift`, RFC-0022) lists every file the app made: the photograph's id
(`000001.heic`), its role (`image`, `depth`, `confidence`), bytes and SHA-256, and why any of it is not being
sent. A photograph's folder is deleted once the Studio's answer lists every file sent as `verified` or
`duplicate` with the phone's own hash. An answer that lists no files is not arrival: the phone keeps its copy.

**What does not go.** A photograph the Studio rejects (a 4xx other than 401, 404, 408 and 429) is parked as
`.rejected`. One that arrives damaged (422 `hash_mismatch`, or an answer that does not match) is sent three
more times and then parked as `.damaged`. A run that holds either keeps its folder, however the run closed.
Only the person removes them, with "Delete rejected photographs" or "Delete damaged photographs" in Settings.

**The end of a run.** End waits only for a photograph still being written ("Saving the last photograph"): the run is marked ended on the phone, and the queue ends it at the
Studio once its last photograph is there, then deletes the run's folder unless it holds parked photographs.
The end sends the ledger as `manifest.items`, beside the `sha256` list an older Studio compares; a damaged or
lost file is declared `dropped`, a refused one `rejected`. A 409 `incomplete` leaves the run open: what the
phone still has is sent again and the run ended again, at most three times; what is on neither side is
declared once as `not on the phone`. Another refusal of the end, other than 404, is not asked again. A run
begun by a build without the ledger sends no `items`.

**The end-of-run line.** When the Studio answers with an inventory, the title of the end-of-run screen counts
photographs: "12 captured · 12 confirmed", followed by any rejected (with the first reason), damaged, still on
the phone, or on neither the phone nor the Studio. Without an inventory it says what reached the Studio, and
how many were damaged in transit (`Sources/StartEnd.swift`).

**Settings, "On this phone"** lists every run still on the phone with what it has left to send, its rejected
and damaged photographs and its size. A run's unsent photographs can be dropped there.

Upload **Live** (the default) makes Video wait while more than five frames wait, so the Studio's feedback
keeps up; past 15 it switches to **Later** by itself and says so. Later keeps frames whatever the connection.
Video stops keeping frames below 300 MB free and the bar warns below 1 GB. The capture queue sends while the app
is in front and hands what is unsent to the system's background uploader when the app leaves the front; it takes
it back when the app returns. Add photographs uses the background uploader throughout.

**Results** (`Sources/Results.swift`) is a web view on the paired Studio's `/phone/projects/<id>`, shown
for a project with a full pass (`has_full_pass`); the Studio has to serve its web UI (`--ui`).

- The certificate: the web view's challenge goes through the same check as the app's requests
  (`Pin.answer` in `Sources/Pinning.swift`), and never takes a first key: only the pinned one.
- The token is not in the address. A script that runs before the page's own puts it in the page's storage,
  for the Studio's origin only, and the page sends it as `Authorization` like the Studio's other pages. The
  web view's data store is not persistent, so nothing stays on the phone between openings. A custom URL
  scheme that adds the header natively was not used: it changes the page's origin and every address in it.
- Navigation stays on the paired Studio's `/phone/` pages and API.

## Build

Needs Xcode 16 or later. The project has no generated parts: `Recce.xcodeproj` is checked in, with
`Sources/` and `Tests/` as folder references, so a new Swift file needs no project edit.

```sh
cd apps/ios
xcodebuild -project Recce.xcodeproj -scheme Recce \
  -destination 'generic/platform=iOS Simulator' CODE_SIGNING_ALLOWED=NO build
```

**The version.** Settings ends with `Recce <version> (<build>)`, from `MARKETING_VERSION` and
`CURRENT_PROJECT_VERSION`. A build that names its source shows it after that, such as
`Recce 0.2 (2) · v0.2.0`. The source is the build setting `RECCE_SOURCE`, empty in the project, so a build from
Xcode shows none. To build from a tag, check the tag out and give the command what Git calls the checkout:

```sh
git checkout <tag>
cd apps/ios
xcodebuild -project Recce.xcodeproj -scheme Recce \
  -destination 'generic/platform=iOS Simulator' CODE_SIGNING_ALLOWED=NO \
  RECCE_SOURCE="$(git describe --tags --always --dirty)" build
```

A commit after the tag reads as `v0.2.0-3-gdf30455`, and uncommitted changes add `-dirty`. A build for a phone
takes the same `RECCE_SOURCE=` argument beside its signing settings. The tags up to `v0.2.0` have neither the
setting nor the line.

Unit tests (the pose, intrinsics and record conversion against `simulate_phone.py --as-arkit` values, the
depth and confidence PNG encoders, the HEIC and JPEG encoders, the request shapes):

```sh
xcrun simctl list devices available
xcodebuild -project Recce.xcodeproj -scheme Recce \
  -destination 'platform=iOS Simulator,name=iPhone 17' CODE_SIGNING_ALLOWED=NO test
```

`CODE_SIGNING_ALLOWED=NO` is enough to build and test, but an unsigned app has no Keychain access
(`errSecMissingEntitlement`, -34018, in the log), so it forgets its pairing at every launch. To run the app in
the simulator, sign it to run locally:

```sh
xcodebuild -project Recce.xcodeproj -scheme Recce -destination 'platform=iOS Simulator,name=iPhone 17' \
  CODE_SIGN_IDENTITY=- CODE_SIGN_STYLE=Manual DEVELOPMENT_TEAM= build
```

**Debug-only launch arguments**, for the simulator: `-pairURL '<recce://pair?…>'` pairs without the system's
prompt; `-holdSplash` keeps the splash; `-captureIn <project id>` (or `new`) skips the splash and starts a
run; `-addPhotographs` opens that sheet; `-showProjects` shows Projects, `-openProject <id>` one project,
`-search <text>` the search, `-newProject` that sheet and `-showResults` the first results; `-sendFolder <dir>` sends that folder's
files to the chosen project; `-replay <dir> -autoRecord` feeds a recorded run (RC-M8's `export_capture.py` output: `events.jsonl` and
`thumbs/`) through the app's own queue, with each pose turned back into ARKit's convention and the intrinsics
scaled to the thumbnail (`Sources/ReplayFeeder.swift`); `-endRun` ends the restored run once its queue is empty.
On the capture screen `-legend` opens the "i" sheet, `-openNext` the NEXT line's whole text and `-endCapture`
ends the capture after six seconds, and `-endBottom` opens its report at the end. `GAP_RENDER_DIR` (as `TEST_RUNNER_GAP_RENDER_DIR` for `xcodebuild test`)
makes a test draw the gap markers off screen into that folder.

The simulator has no camera and no ARKit world tracking: the app builds and its screens run there, but the
capture screen shows "ARKit world tracking is not available".

## Releasing

A release has one version, `X.Y.Z`, and these places state it:

| Place | States |
|---|---|
| `pyproject.toml`, and `recon`'s entry in `uv.lock` (`uv lock`) | `X.Y.Z` |
| `apps/studio/package.json`, `apps/desktop/package.json` | `X.Y.Z` |
| `MARKETING_VERSION`, in every configuration of `Recce.xcodeproj` | `X.Y` |
| `tests/test_smoke.py` | `X.Y.Z` |

`Config/Info.plist` states none: it takes `$(MARKETING_VERSION)` and `$(CURRENT_PROJECT_VERSION)`, the build
number. `tests/test_versions.py`, which CI runs, holds these together and refuses a release fixture
(`tests/fixtures/releases/`) newer than the version. The tag is `vX.Y.Z`, and the iPhone app is built from it
with `RECCE_SOURCE` (above).

## Run on a device

1. Open `Recce.xcodeproj` in Xcode, select the `Recce` target, and under Signing and Capabilities choose your
   team. Change the bundle identifier (`io.github.chipi.recce.capture`) to one your team owns.
2. Connect an iPhone (iOS 17 or later; a Pro model has LiDAR and sends depth) and run. Allow the camera and
   local network prompts on first launch.
3. TestFlight distribution comes later.

## Pair with a Studio

Start the Studio so the phone can reach it, and turn pairing on:

```sh
recon studio --host 0.0.0.0 --pair
```

The Studio prints the pairing code (valid 300 s) and its certificate pin, and listens on port 8710 by default:
HTTPS with a self-signed certificate on the addresses it gives out, and plain HTTP on 127.0.0.1 for its own
browser. The app does not pair with `recon studio --no-tls`, which keeps plain HTTP on `--host`. The Studio's pairing page shows a QR code; the
same URL is in the `pair_url` field of `POST /api/v1/pairing/start` (it needs the launch token).

### The pair URL

```
recce://pair?v=1&code=<code>&name=<studio name>&fp=sha256/<base64 SPKI>&addr=<host:port>&addr=<host:port>
```

Every value is percent-encoded (the pin's `/`, `+` and `=` too). `addr` repeats, in the order to try: a
Tailscale MagicDNS name, then home-network addresses, then the Studio's `.local` name, then the public name of a
Studio with a certificate of its own, then a bare Tailscale address, then what the app cannot use; there are
no Docker or other bridge addresses. `fp` is absent when the Studio serves plain HTTP; the app refuses such a code. An app
that sees an unknown `v` refuses the code.

### The pin

`fp` is `sha256/` plus the base64 (standard alphabet, with padding) of the SHA-256 of the server certificate's
SubjectPublicKeyInfo, DER-encoded: the same form as HTTP Public Key Pinning, and `openssl x509 -pubkey -noout |
openssl pkey -pubin -outform der | openssl dgst -sha256 -binary | base64` produces it. The key is EC P-256 and
outlives any certificate, so the Studio can reissue its certificate (a new address, a renewal) without the
phone pairing again. Pinning replaces chain and host-name checks: accept the server trust in the
`URLSessionDelegate` only when the pin of the leaf's public key matches `fp`, and refuse otherwise. Store the
pin with the token. `POST /api/v1/pair` answers `scheme` and `fingerprint` too, which must equal what the QR said.

Without the camera, enter an address such as `192.168.1.20:8710` and the code; the phone then has no pin and
the app shows the pin the Studio's pairing page prints for a person to compare. The phone and the Mac need the
same Wi-Fi network, the phone's hotspot or the same tailnet.

## What the phone guards

- **Another Studio.** Pairing while paired asks first and names both Studios and what waits; a pairing without
  encryption is refused. Each run records the Studio it was made for; after a new pairing it is held ("made for …") until the
  person chooses "Send here" in Settings. The queue sends nothing while a pin is not yet compared.
- **The only copies.** A folder that holds photographs is never removed for a missing or unreadable record: it
  is set aside and listed under "On this phone". Rejected, damaged, held and set-aside photographs can be saved
  to Photos or Files; each delete says the count and that there is no other copy.
- **Camera, room, heat, storage.** A refused camera shows a screen with Open Settings. The tracking dot is green
  only while frames arrive. After an interruption ARKit looks for the room for 15 s, then a new run starts; a
  relaunch during a capture starts a new run too. A hot phone takes fewer Video frames, a too hot one pauses.
  Capture is held upright and keeps the screen on.
- **Release metadata.** `Sources/PrivacyInfo.xcprivacy` declares no tracking and no collected data, and the
  required reasons CA92.1 (own preferences), E174.1 (free space checked before writing) and 35F9.1 (time
  elapsed since a frame). `ITSAppUsesNonExemptEncryption` is false: system TLS and SHA-256 hashing only.

## App and Studio versions

Every request carries `X-Recce-App-Api: 1`. The app reads `api` and `min_app_api` from `/health` and the pairing
answer. A `min_app_api` above 1, or a 426 from any route, shows "update the app"; an `api` below 1 shows "update
the Studio". While either shows, nothing is sent and nothing is deleted. A Studio that sends neither number
blocks nothing (`Sources/ApiVersion.swift`). The Results page's own requests do not carry the header.

## HTTPS and the pin

The app speaks only HTTPS to a Studio, and pins the Studio's key (above) in a `URLSessionDelegate`
(`Sources/Pinning.swift`):

- **A pair URL** (the QR code, opened by the Camera app through the `recce` URL scheme) sets the pin before the
  first request and tries each `addr` in order. A key that does not match fails the handshake, so no request,
  and no code, leaves the phone; the app says "The Studio's key does not match its pairing code". The pin
  `POST /pair` answers must equal the URL's. A code without `fp` is refused.
- **A typed address and code** use HTTPS; an address beginning `http://` is refused. This trusts the first key
  the Studio presents (trust on first use): the app keeps it only if the pairing answer's `fingerprint` names
  it, then asks the person to compare the pin with the Studio's pairing page. A QR pairing pins from the start.
- The pin is kept in the Keychain beside the token.
- **A changed key** ends the request: the app says the key does not match, sends nothing more and offers
  **Pair again**.
- **A phone paired without encryption by an earlier build** lets that pairing go at its first launch
  (`Sources/PlainPairing.swift`): the background uploader's tasks are called off and the send record is
  forgotten; captured photographs are kept, marked as that Studio's, and offered as "made for …" after the next
  pairing. The pairing screen says how many wait and opens Settings, to save them or delete them. Tasks the
  system already holds can go on until the app is next launched.

**App Transport Security** (`Config/Info.plist`) has no blanket allowance. It is relaxed only for:

| Key | Covers |
|---|---|
| `NSAllowsLocalNetworking` | Private and link-local IP addresses, IPv6 unique local addresses, `.local` and unqualified names |
| `ts.net` with its subdomains, `NSExceptionAllowsInsecureHTTPLoads` | Tailscale MagicDNS names |
| `fd7a:115c:a1e0::/48`, `NSExceptionAllowsInsecureHTTPLoads` | Tailscale's IPv6 addresses (not verified, below) |
| `100.64.0.0/10`, `NSExceptionAllowsInsecureHTTPLoads` | Tailscale's IPv4 addresses, which local networking does not cover |

There, and only there, the delegate's pin check decides on the self-signed certificate. ATS also lets plain HTTP
through to those addresses, whatever the key is called, so the refusal of `http://` is the app's own
(`StudioClient.apiBase`, `PairLink`, `ResultsSite`).

The justification App Review asks for:

> The app connects only over HTTPS, to a server the user runs on their home network or tailnet. That server
> uses a self-signed certificate whose public key is pinned at pairing. The ts.net, 100.64.0.0/10 and
> fd7a:115c:a1e0::/48 exceptions let the app evaluate that certificate; the app itself refuses http.

**Redirects** are followed only within the same scheme, host and port (`Redirect`, `Sources/Pinning.swift`).
The system does not ask a **background** session: it follows a redirect itself, and a 307 or 308 to `http://`
on a local or tailnet address repeats the photograph in clear. In the simulator the body arrived and the
`Authorization` header did not. What protects the upload is the pin: only the holder of the Studio's private
key can answer with a redirect, and a Studio sends none. The app refuses the answer of a redirected task, so
no photograph is deleted on its word.

**A Studio reached by another DNS name** (`studio.lan`, `studio.home.arpa`, a router's or your own domain, a
Headscale domain) or by a public IP address cannot be paired: ATS refuses its certificate.

Checked on 2026-12-26 in the iOS 27.2 simulator against a server with a certificate made by
`recon.tlspin`: the pinned connection and a pinned background upload answered for 127.0.0.1, a LAN address,
a `.local` name, a `ts.net` name and a 100.x address. Without the `ts.net` and 100.64.0.0/10 exceptions the
last two failed (-1200, -9802). Without the delegate every one failed (-1202). Tailscale's IPv6 range is not
verified: Apple documents IPv6 ranges as `NSExceptionDomains` keys from iOS 17, but the simulator's host cannot
reach its own tailnet IPv6 address, so no connection to one was made. A phone is not checked yet.

## Not verified yet

These need a real device and are checked on the first run:

- the camera refusal and its return from Settings, interruption and relocalisation, the plane detection the
  older-Studio standing place relies on, portrait lock on rotation, heat, Save to Photos and the share sheet;

- whether `sceneDepth` is present on the high-resolution still (the app falls back to the video frame's depth
  and marks `depth_source: video`); the still is 2016 × 1512 on the iPhone 15 Pro (first run, 2026-12-23), not
  12 MP;
- the ATS settings on a phone: a pinned Studio over Wi-Fi, the hotspot and the tailnet, and a background upload;
- the demo's capture on a phone;
- the QR code scanned with the Camera app on the phone (the simulator test opened the link with `simctl openurl`);
- the local network permission prompt, and the hotspot case;
- the principal point convention (the Studio converts and records it);
- Add photographs: that the photo library hands over the DNG of a ProRAW photograph, reading from a card reader
  through Files, the send with the phone locked, the finish after the system woke the app, the haptic, and that
  the picker with `photoLibrary: .shared()` asks for no permission;
- Add video: what the library hands over and how long the copy takes, a multi-GB video sent with the phone
  locked, its length and picture on the tile, a card reader's videos through Files, and the frames count from a
  real Studio;
- the two hints' thresholds;
- the gap markers on the LiDAR mesh (place, occlusion, size, the floor ring, haptics), the arrows at the edge,
  the floor map while walking, and what they cost in frame rate;
- Results on a device: the three products' load time and frame rate, the touch gestures, memory with a large
  splat at full quality, and the pinned certificate over Wi-Fi or the tailnet (checked in the simulator only).
