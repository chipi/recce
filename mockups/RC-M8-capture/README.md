# RC-M8 — Capture (the phone)

**Shows:** the iPhone capture app's four screens over one real run, replayed at the pace the Studio
sent its events.

- **Splash** (about 4.6 s, a tap skips it): a low-poly iceberg after the owner's reference images
  (2026-12-23): a peaked tip above the waterline, widest at the water, and below it a fluted mass, a little
  wider than the tip, tapering to one deep point, about three times the tip's height. Flat-shaded faces lit from
  above, ice-white over the water and a cold blue under it, darker with depth: crags above from noise, long
  vertical flutes below. No lines, no points, no scan ring: the berg fades in from the peak down.
  Then the wordmark and the paired Studio's name. The berg is procedural, not a capture. Under Reduce motion it
  shows the finished frame.
- **Start:** capture comes first. The paired Studio and the project are two rows above the button;
  a tap opens the Studios on this phone (scan a Studio's QR code, or enter an address and code)
  or the projects. Recent runs below.
- **Capture** (after the advisor's review, 2026-12-23): the guidance is drawn on the camera view, not in a
  small 3D panel. The phone knows at once what it has photographed; the Studio's gap list follows seconds later,
  so the phone guides and the Studio confirms.
  - **The coverage veil:** the room's surface is shaded where no photograph has seen it (55 %), lighter where
    one has (30 %), and clear where two or more have, under the ruleset's limits (0.3 to 3 m, facing within
    75°). What a new photograph covers flashes orange, then clears. A photograph the Studio holds takes its
    cover back.
  - **The reticle:** a ring at the centre with the depth at the centre, and "too far" over 3 m, "too close"
    under 0.5 m.
  - A 64 px coverage ring, the counts in one row, the worst open gap as one line under the tracking state.
  - Two modes, as in the iPhone camera. **Record**: one tap starts photographs at a set rate and a timer, a
    second tap stops. **Photo**: one photograph per tap; the strip of photographs shows in Photo mode only.

  The **i** button opens the debug panel: everything known about the newest photograph, or one tapped in the
  strip (pose, intrinsics, depth, placement, the camera and light fields, ARKit's state, the queue).
- **Capture the gaps** (from the end of run): the camera view with one gap at a time. The gap is a disc of
  its real size where it is in the room, pulsing orange, with its distance; dashed with "behind something"
  when the surface lies between the phone and it. Off screen, a chevron at the edge points to it with the
  distance. When the Studio's gap list drops it, the disc turns green, "Closed", and the next gap comes up.
  The card above the shutter holds the Studio's title and instruction and Skip.
- **End of run:** the counts that reached the Studio, how the Studio placed them, why it held the
  rest, and the open gaps in the Studio's own words, with "Capture the gaps".

Ideas 13 and 17 of the [catalogue](../../docs/wip/visual-ideas.md). The look follows RC-05 §9:
Apple's controls and system font, Recce's dark surfaces and meaning colours. The shapes follow
the Close Listening player's mock-ups (large rounded cards, pill buttons, letter-spaced mono
labels), at the owner's request (2026-12-23).

## Data

One run replayed from the X3 Studio: `scripts/simulate_phone.py --scene 42444858 --rate 2` into
project `prj-jxc9bv`, run `run-xxu3ba`, 107 photographs. The scene is from ARKitScenes, for
development use only. Nothing from it is committed: `export_capture.py` writes `data/`, which git
ignores. The engine was on main before the matching fix, so the replay shows today's behaviour,
including confirmations that are withdrawn later.

| Shown | Status |
|---|---|
| Photographs, poses, intrinsics, depth at the centre | Real: the run's events |
| Placed, confirmed, held and the reasons | Real: `photo_placed`, `photo_confirmed`, `photo_held` at their arrival times |
| Mini view: points and cameras | Real: `points_added`, `points_reset` and the camera poses |
| Next shot and the gaps at the end | Real: the Studio's text for the open gaps in the latest `gaps_updated` |
| The veil | **Derived** in the page: the final surface (`surface.glb`) with each placed camera's view counted per vertex; the phone counts on its own LiDAR mesh as it grows. Shown from the newest placed photograph's pose, field of view from `fy`, principal point taken as the centre |
| Gap disc, chevron, "behind something" | **Derived**: the gap's centre and radius projected with the same pose; the blocked test is a ray against the final surface |
| Gaps closing in "Capture the gaps" | **Real**: the replay's own `gaps_updated` drops them. The mock-up picks the gaps the replay later closes, in that order, so the closing shows; the phone takes the worst open gap |
| Record rate | **Illustrative**: the replay keeps its recorded 2 a second whatever the rate button says |
| Coverage ring | **Derived** in the page: the side of the scene each camera stood on, 12 sectors of 30° around the points' centre |
| Camera view | **Stand-in**: the newest photograph's thumbnail (640 × 480) instead of the live feed |
| Tracking state, exposure, ISO, white balance, light, EXIF, mapping, depth confidence | **Not in the replay**: ARKit gives them on the phone; the debug panel names each and leaves it empty |
| The second Studio, recent runs | **Stand-in**, to show the lists |

## Run

```bash
cd mockups/RC-M8-capture
# record a run: pair a client first (POST /api/v1/pair) and keep its answer outside git
python3 export_capture.py <studio_address> <project_id> ~/.cache/recce/rc-m8-pair.json
python3 -m http.server 8798 --bind 127.0.0.1
```

Open <http://127.0.0.1:8798/>. three.js loads from jsDelivr. A view is a link: `?view=splash|start|capture|end`,
`t=30` (seconds into the run), `debug=1`, `hold=1` (the splash stays).

## Open

- The record button is iOS red, a platform control, not RC-05's error colour.
- The rate in Record is a timer; a trigger on movement and a sharp frame replaces it in the app.

## Result

Open: for the owner's review.
