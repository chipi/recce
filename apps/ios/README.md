# Recce Capture (iOS)

The capture app of the first end-to-end slice (E2E-1). SwiftUI and ARKit, no third-party packages. It pairs
with a running Recce Studio, starts a run, takes photographs with ARKit's pose, intrinsics and LiDAR depth,
and sends each one to the Studio as it is taken. Design: `docs/photogrammetry/concept/RC-04-technical-architecture.md` section 5
and `RC-03-data-catalog.md` sections 2.2 and 2.3.

## What it does

| Screen | Does |
|---|---|
| Pair | Takes the Studio's address and 6-digit code, calls `POST /api/v1/pair`, keeps the token in the Keychain |
| Projects | Lists the Studio's projects, creates one, starts a run with `POST /projects/{id}/runs` |
| Capture | Camera view, a shutter, an auto mode (0.5 to 4 photographs per second), the tracking state and the counts of taken, sent and waiting photographs, End run |
| Settings | Image format (HEIC or JPEG), quality (HEIC at 90 by default), auto rate |

The run header declares ARKit's own convention and the app never converts a pose:
`pose_convention` is `camera_to_world`, `camera_axes: opengl`, `world_up: +y`, with `frame.name: arkit`,
`clock.epoch: unix` and, on a LiDAR device, `depth.registration: aligned`. This is what
`scripts/simulate_phone.py --as-arkit` sends; the Studio converts every pose on arrival and records the conversion.

Per photograph the app sends `POST /projects/{id}/runs/{run_id}/photos` as multipart with the fields `image`
(HEIC or JPEG, the still from `ARSession.captureHighResolutionFrame`, or the video frame where that fails),
`depth` (16-bit PNG, millimetres, 0 for no data), `confidence` (8-bit PNG, ARKit's 0, 1, 2) and `meta`
(the images.json record: `index`, `sensor`, `sha256`, `pose`, `intrinsics`, `tracking_state`, plus
`timestamp_ns`, `exposure_duration_s`, `exposure_offset` and `depth_source`). Intrinsics are ARKit's values as
given; the Studio converts the principal point.

The upload queue keeps each photograph as a folder under Application Support, so a lost connection or a
relaunch loses nothing. It sends in order and retries with a growing delay (1 s up to 30 s) while the Studio
is unreachable. A photograph the Studio rejects (a 4xx other than 401, 408 and 429) is parked as `.rejected`
and not retried. End run waits for the queue, then posts the manifest with the sha256 list of the photographs
the Studio acknowledged and the camera from the first photograph. If photographs are still waiting, End run
offers to drop them.

## Build

Needs Xcode 16 or later. The project has no generated parts: `Recce.xcodeproj` is checked in, with
`Sources/` and `Tests/` as folder references, so a new Swift file needs no project edit.

```sh
cd apps/ios
xcodebuild -project Recce.xcodeproj -scheme Recce \
  -destination 'generic/platform=iOS Simulator' CODE_SIGNING_ALLOWED=NO build
```

Unit tests (the pose, intrinsics and record conversion against `simulate_phone.py --as-arkit` values, the
depth and confidence PNG encoders, the HEIC and JPEG encoders, the request shapes):

```sh
xcrun simctl list devices available
xcodebuild -project Recce.xcodeproj -scheme Recce \
  -destination 'platform=iOS Simulator,name=iPhone 17' CODE_SIGNING_ALLOWED=NO test
```

The simulator has no camera and no ARKit world tracking: the app builds and its screens run there, but the
capture screen shows "ARKit world tracking is not available".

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

The Studio prints the pairing code (valid 300 s) and listens on port 8710 by default. The Studio's
`POST /api/v1/pairing/start` (it needs the launch token) returns a fresh code and every address the Studio
can be reached on. On the phone, enter an address such as `192.168.1.20:8710` and the code. The phone and the
Mac need the same Wi-Fi network or the phone's hotspot.

## Plain HTTP in E2E-1

E2E-1 speaks plain HTTP with a bearer token. `Config/Info.plist` sets `NSAllowsLocalNetworking`, which allows
HTTP to local network hosts only. It does not cover a Tailscale address: on 2026-12-23 pairing to
`100.92.54.65:8710` failed with "The resource could not be loaded because the App Transport Security policy
requires the use of a secure connection". ATS exceptions take domain names, not IP addresses, so the plist also
allows plain HTTP to the owner's tailnet, `tail6d0ed4.ts.net` and its subdomains (`NSExceptionDomains`). Pair
with the Studio's MagicDNS name, such as `omarchy.tail6d0ed4.ts.net:8710`; that pairing works. The tailnet
carries the traffic inside WireGuard, so the exception adds no cleartext hop, and it fits only the owner's own
tailnet: another user's Studio needs TLS.

TLS with a pinned certificate replaces both in E2E-2: the pairing answer already carries `fingerprint` and
`scheme` (both unused now), and the exceptions are removed then. No capture of an interior leaves loopback, the
owner's LAN or the owner's tailnet before then.

## Not verified yet

These need a real device and are checked on the first run:

- the resolution of the still on the iPhone 15 Pro (12 MP expected) and whether `sceneDepth` is present on the
  high-resolution frame (the app falls back to the video frame's depth and marks `depth_source: video`);
- whether `NSAllowsLocalNetworking` covers a LAN IP address or a `.local` name (a Tailscale 100.x address is refused; see above);
- the local network permission prompt, and the hotspot case;
- the principal point convention (the Studio converts and records it).
