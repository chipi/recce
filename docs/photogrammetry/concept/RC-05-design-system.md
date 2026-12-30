# RC-05 — Design System

**Version:** 0.3 · Draft
**Date:** 2026-12-23
**Audit:** [2026-12-23](../../reference/RC-audit-2026-12-23.md); not marked v1.0: it waits on screenshots of the built Studio and a check of its 20 *(proposed)* items against it.
**Inputs:** [RC-01 Vision](RC-01-vision.md) v0.13 · [visual ideas, a dated working note](../../wip/visual-ideas.md) ·
the mock-ups RC-M1 to RC-M7, their CSS and their owner verdicts (2026-11-24 to 2026-11-27) ·
[RC-03 Data Catalog](RC-03-data-catalog.md) · [RC-04 Technical Architecture](RC-04-technical-architecture.md) ·
the advisor's review of v0.1 (2026-12-22)

---

## Purpose

This document fixes how Recce looks and behaves on every surface: the Studio, the web, the
capture app, a robot's station and shared presentations. It takes what the owner kept from the
seven mock-ups and makes it a system: principles, tokens, type, the frame, the 3D scene's grammar,
the components, the states, accessibility and words.

RC-M1 is the reference: it is the only mock-up with a second, polishing pass, and its tokens are
the base the others copied. RC-M2 to RC-M7 drift from it in a few values (section 2.5); where they
do, RC-M1 holds unless this document says otherwise. Each mock-up stays the reference
implementation of its components until they are built. *(proposed)* marks what no mock-up showed.

## 1. Principles

1. **Quality is drawn on the model, not beside it.** Coverage, confidence and gaps are light,
   shadow and texture on the surface (RC-M2), not a number in a panel.
2. **Every claim opens its evidence.** A sentence or a number in a report has a handle that
   selects its photographs or points and flies the camera there; a claim without one is flagged
   (RC-M3).
3. **Analysis is an overlay, never a replacement.** Each overlay has one toggle and leaves the
   scene underneath.
4. **Honest colour.** Equal steps in the data are equal steps in lightness; every overlay has a
   legend that says what its colour means (RC-M2).
5. **Frame and scale are always on screen** (RC-03 §1).
6. **The person and the agent do the same things.** One verb list powers the command palette, the
   CLI, the HTTP routes and the MCP tools.
7. **AI is a layer, never a dependency** *(owner, 2026-11-27)*. Every view works with no AI; what
   AI adds is marked and checked against the engine's numbers.
8. **Motion is optional.** Every animation has a still equivalent.

## 2. Colour

Dark is the default; light is a full theme, not an inversion. Tokens are CSS custom properties on
`:root`, with the light values under `:root[data-theme="light"]`, as every mock-up does.

### 2.1 Surfaces and text (RC-M1)

| Token | Dark | Light | Use |
|---|---|---|---|
| `--bg-app` | `#0b0d10` | `#eef0f3` | Window background |
| `--bg-panel` | `#111419` | `#f8f9fb` | Panels: outliner, inspector, timeline, bars |
| `--bg-raised` | `#161a21` | `#ffffff` | Cards, popovers |
| `--bg-field` | `#1b2029` | `#eceff3` | Inputs |
| `--bg-hover` | `#212734` | `#e3e7ed` | Hover and selected rows |
| `--border` | `#212733` | `#dde1e7` | Hairlines |
| `--border-strong` | `#2c3442` | `#c9cfd8` | Separators that must read |
| `--text` | `#e6e9ef` | `#161a21` | Body text |
| `--text-dim` | `#9aa3b2` | `#4f5868` | Secondary text |
| `--text-faint` | `#8a93a3` | `#5d6677` | Labels, units |

Supporting tokens (RC-M1): `--accent-soft` (`rgba(124,196,255,.14)` dark, `rgba(31,122,214,.12)`
light) for selection fills; `--on-fill` `#1a1206` for text on a coloured fill; `--on-photo` `#fff`
for text on a photograph; `--bg-label` (`rgba(12,15,20,.86)`, `rgba(255,255,255,.92)`) behind
labels in the scene; `--scrim` (`rgba(5,7,10,.55)`, `rgba(20,24,32,.35)`) behind dialogs;
`--grid-line` (`rgba(255,255,255,.04)`, `rgba(0,0,0,.06)`); `--shadow-pop` (`0 20px 60px
rgba(0,0,0,.5)`, `0 20px 60px rgba(20,24,32,.2)`) for popovers only.

### 2.2 Meaning: fill and ink

Each meaning has one hue. The **fill** paints the scene, swatches, borders and chips; the **ink**
is the same hue dark enough for text, and any text in a meaning colour uses the ink. In the dark
theme fill and ink are the same value.

| Meaning | Fill dark | Fill light | Ink light | Means | Source |
|---|---|---|---|---|---|
| Accent | `#7cc4ff` | `#1f7ad6` | `#175fb0` | Selection, focus, the person's own cameras | RC-M1 |
| New | `#ffb36b` | `#d9711c` | `#9a4a00` | What just changed: a camera joining now, a shot to take (a ghost camera) | RC-M1 |
| Truth | `#5ee0a0` | `#18a865` | `#0a7142` | A reference: ground truth, a measured check, where a camera really was | RC-M1 |
| Warn | `#ffcf5c` | `#8a5a00` | `#7a5000` | A caution that is not an error | RC-M1 |
| Error | `#ff7a7a` | `#d23b3b` | `#b42323` | Something failed | RC-M1 |
| Measured | `#7cc4ff` | `#1f7ad6` | `#175fb0` | A part of the model the photographs measured (as accent) | RC-M2 |
| Inferred | `#ffcf5c` | `#9a6a00` | `#7a5000` *(proposed)* | A part the engine inferred, not measured | RC-M2 |
| Not seen | `#ff7a7a` | `#d23b3b` | `#b42323` *(proposed)* | A part no photograph saw | RC-M2 (`--unknown`) |
| Pass | `#5ee0a0` | `#137a49` | `#0a7142` (the truth ink) | A readiness stamp that passes | RC-M3 |
| Fail | `#ff7a7a` | `#c23030` | `#b42323` (the error ink) | A readiness stamp that fails | RC-M3 |
| Undecided | `#ffcf5c` | `#8a5a00` | `#8a5a00` | A readiness stamp that cannot be decided | RC-M3 (`--unknown`) |
| AI | `#c9a2ff` | `#7a3fc4` | `#7a3fc4` | Text or marks written by AI | RC-M1, RC-M3 |

Two mock-ups use the name `--unknown` for different things: RC-M2's red for a part nobody saw, and
RC-M3's yellow for a verdict that cannot be decided. This system renames them `--not-seen` and
`--undecided` *(proposed)*.

Colour is never the only signal of "safe": Recce says what is unseen; whether it is safe is the
robot's and the operator's judgement (RC-01).

### 2.3 Ramps (RC-M2)

Ramps colour continuous values (support, error against a reference, range). They are not tokens:
they are built in OKLCH at run time so lightness rises linearly with the value.

| Ramp | Formula (`t` from 0 to 1) | For |
|---|---|---|
| Uniform | L = 0.28 + 0.66 t, C = 0.15, h = 300 − 230 t (violet to orange to pale yellow) | The default |
| Colour-blind safe | L = 0.30 + 0.62 t, C = 0.12, h = 255 − 160 t (blue to yellow, no red-green axis) | Deuteranopia and protanopia |
| Lightness only | L = 0.22 + 0.74 t, C = 0 | A check that the data reads without hue |

RC-M2 offers the three in a picker in its confidence and truth modes; RC-M4 uses the colour-blind
safe ramp alone. The product offers the picker wherever a ramp is drawn *(proposed)*. Each ramp has
a legend with its numbers and the rule that made them (RC-03 §5.2, `coverage.rule`).

RC-M1's coverage ramp is four fixed steps (`--cov-0` to `--cov-3`); it is replaced by the uniform
ramp so coverage reads the same in every view *(proposed)*.

### 2.4 Coverage and confidence on the surface (RC-M2)

RC-M2 draws three different overlays. They stay separate:

| Overlay | How it is drawn |
|---|---|
| **Light and shadow** | The surface in its photographs' colour, multiplied by `0.10 + 0.90 × support^0.8` and the shading. No ramp: well-seen parts are lit, unseen parts sink into shadow |
| **Confidence** | The support value on the chosen ramp; below the rule's threshold (0.55 in RC-M2's mock-up rule) the colour is hatched away on a 7 px diagonal, sparser the lower the support |
| **Structure** | The structured model's parts (RC-P13) as translucent fills in their meaning colour: measured, inferred, not seen (walls at 32% opacity, floor cells 22%, cells not seen 55%) |

In legends and swatches a hatched state is drawn as 45° lines, 2 px on and 3 px off, in the state's
fill colour.

### 2.5 Drift between the mock-ups

RC-M4, RC-M6 and RC-M7 were built after RC-M1's polishing pass and copied some values differently:
light accent `#1f6fc4`, light truth `#137a49`, light error `#c23030`, dark scene background
`#07090c` (RC-M6), light scene background `#dfe2e7` (RC-M6) and `#e9ecf0` (RC-M7). RC-M1's values
hold. The 3D scene's background is `--view-bg`, `#0d1015` dark and `#f2f3f5` light (RC-M2, RC-M3,
RC-M4, RC-M7); RC-M1 has a glow token instead, `--view-glow` (`#141a24` dark).

Three mock-ups reuse the new colour's orange for other meanings: RC-M4's recipe B, RC-M6's camera
path, RC-M7's pins. In the product the orange means "just changed" only; what those three use
instead is open (section 12). RC-M7's water is teal `#4fd1d9` (RC-M5 has `#4fd1c5` for the same
idea); the water colour is `#4fd1d9` *(proposed)*.

## 3. Type

| Role | Face | Sizes |
|---|---|---|
| Interface | IBM Plex Sans 400, 500, 600 | `--fs-xs` 11 px, `--fs-sm` 12, `--fs-md` 13 (body), `--fs-lg` 14, `--fs-xl` 16, `--fs-2xl` 20; nothing below 11 px (RC-M1) |
| Numbers, ids, values | IBM Plex Mono 400, 500 | As the interface; slashed zero; tabular figures |
| Reports | IBM Plex Serif 400, 500 | RC-M3's report body is 14 px at line height 1.6 and its heading 20 px, on the interface scale |
| Reading (Learn) | IBM Plex Serif 400, 500, italic | `--fs-read-md` 15 px, `--fs-read-lg` 18, `--fs-read-xl` 24 (RC-M5 redefined the interface tokens to these values; they become their own tokens) *(proposed)* |

- The interface is dense, as an editing tool is; reading pages are not.
- Values sit right of their label, in mono, with their unit in `--text-faint`; rows align on the
  text baseline (RC-M1).
- RC-M6's audience view sets no sizes of its own yet.
- The mock-ups load the fonts from Google Fonts. The Studio works offline, so it ships them, from
  the `@fontsource/ibm-plex-sans`, `-mono` and `-serif` packages (IBM Plex is under the SIL Open
  Font License 1.1; owner, 2026-12-23).
- **Icons** are Phosphor (MIT), at the light weight, which sits with Plex at 14 to 16 px; the fill
  weight marks a selected or active state (owner, 2026-12-23, after comparing it with Lucide).

## 4. Space, shape, motion (RC-M1)

| Token | Values |
|---|---|
| Spacing | `--sp-1` 4 px, `--sp-2` 8, `--sp-3` 12, `--sp-4` 16, `--sp-5` 20, `--sp-6` 24, `--sp-8` 32; every bordered or filled element with text has at least 8 px of horizontal inset |
| Radius | `--r-1` 4 px, `--r-2` 6, `--r-3` 8, `--r-pill` 999 |
| Duration | `--dur-fast` 120 ms (hover, press), `--dur` 180 ms (opacity, strips) |
| Easing | `--ease` cubic-bezier(.2, 0, 0, 1) |
| Elevation | `--shadow-pop` for popovers only; panels are flat and separated by hairlines |
| Focus | A 2 px outline in `--accent-ink`, offset 1 px, on every focusable element |

Under `prefers-reduced-motion: reduce`, or the Studio's own Reduce motion setting, transitions are
instant and the scene's idle drift stops; a replay steps instead of animating.

## 5. The frame (RC-M1)

```text
┌──────────────────────────────────────────────────────────────────────────┐ 48 px
│ Top bar: where you are · state chips (registered, reprojection, scale) ⌘K │
├────────────┬──────────────────────────────────────────────┬──────────────┤
│ Outliner   │ The 3D scene                                 │ Inspector    │
│ 264 px     │ cameras, points, mesh, splat, overlays       │ 300 px       │
│            │                                              │ (392 wide)   │
├────────────┴──────────────────────────────────────────────┴──────────────┤ 176 px
│ Timeline: one cursor drives every panel                                   │
├──────────────────────────────────────────────────────────────────────────┤ 28 px
│ Status bar                                                                │
└──────────────────────────────────────────────────────────────────────────┘
```

- **The top bar** shows where the person is and the state chips. RC-M1's breadcrumbs are dataset,
  strategy and stage; in the product they are project, run, reconstruction, stage *(proposed)*.
  The scale chip is always there (section 7.7).
- **The timeline.** One cursor drives the scene, the photo strip, the match graph and the plots.
  RC-M1 shows three orderings: registration order, photo order, weakest first, with marks on the
  biggest additions. Capture time, optimiser step and "the engine's belief at step k" are ideas,
  not shown (visual ideas 9, 11).
- **Drill in with breadcrumbs**, without losing place.
- **The command palette** (Cmd+K or Ctrl+K) lists the same verbs as the CLI and MCP, including
  "replay the biggest addition".
- **Narrow windows.** RC-M1 clips below about 1,400 px wide. Below that the inspector becomes a
  drawer, and on a phone-width web view the scene fills the screen with the outliner and inspector
  as sheets *(proposed)*.
- **What the Studio builds (2026-12-23).** The frame as drawn above. Below 1,280 px the outliner
  and the inspector open as drawers over the scene; below 760 px they are sheets from the bottom
  and the timeline keeps only its strip. The timeline orders photographs as they arrived; moving
  or playing its cursor draws the walk up to that photograph. The palette lists the view, gap,
  full-pass and share verbs; the CLI and MCP verbs are not in it yet. On a project's pages the
  breadcrumbs are the project alone, followed by its pages as tabs (Live, Report, Jobs, Shares,
  Import); the run and whether the scene shows the preview or the full pass are chips, so a long
  project name is not cut short.

## 6. The 3D scene

| Rule | Detail |
|---|---|
| Axes | Right-handed, z up, as the engine (RC-03 §1); the grid lies in z = 0 |
| Units | Metres on the grid and in measurements when the scale is metric; "model units" otherwise, never a fake metre |
| A camera is its photo | The photograph hangs where it was taken as a crisp image plane with no outline; a dot marks the camera centre; four hairline rays (about 15% opacity) run from the photo's corners and fade towards the centre; no pyramid edges *(owner, 2026-11-24)*. The selected camera and a camera joining now get stronger rays and a thin accent edge |
| Solid-fill cameras | A setting draws each photo as a solid fill for large sets or slow devices; dot and rays stay *(owner, 2026-11-27; not built, its saving not measured)* |
| A camera not yet taken | A ghost camera: a dotted outline with faint rays, in the new colour |
| A camera posed with no points | A warn chip in the top bar (RC-M1); a ghost at its expected pose when a prior gives one *(proposed, from visual idea 17)* |
| Threads | Thin lines from a photo to the points it sees; few threads read as fragile (visual idea 2) |
| Points | Coloured by the photographs; an overlay recolours them |
| Splat and mesh | In one scene; the splat where it holds and the mesh where it does not (RC-M6) |
| Picking | Every element picks; the inspector shows it; its evidence is one click away |
| Labels | On `--bg-label`, never below 11 px |

**Frame rate.** RC-P6 measured a 1,000,000-gaussian splat with a mesh in three.js and Spark: the
M4 Pro at 60.0 fps (browser not named), 59.9 (Chrome) and 58.8 (Safari) on a 60 Hz display, judged by the
owner to meet 60; the iPhone 15 Pro at 50.0 fps with 1,024 px texture atlases; the X3 at 59.9 in
headless Chromium, which says nothing about a display. The cost of photo-textured cameras on top is
not measured. The build's requirement is 60 fps on the M4 Pro and 30 fps on the iPhone for a
scene of that size with cameras drawn as photos *(proposed)*.

## 7. Components

Each comes from a mock-up the owner kept; the mock-up is the reference until it is built.

### 7.1 The preview build-up (RC-M1)

Each camera snaps into place as it registers and the points it adds fill in; a camera joining now
is drawn in the new colour for a moment, then settles to the accent. RC-M1 replays a finished
reconstruction; in the product the same drawing runs live as photographs arrive (RC-04 §4.1,
*proposed*) and replays afterwards on the timeline.

### 7.2 Light and shadow, confidence, structure (RC-M2)

The three overlays of section 2.4, one toggle each, with a reference drawn beside the estimate in
the truth colour where one exists. RC-M2's chart **"Does the model know where it is wrong?"** (error
against a reference, binned by support) sits beside the confidence overlay when a reference exists.

### 7.3 The coverage ring (RC-M1, RC-M2)

A ring of sectors around a picked point or gap, filled where photographs saw it from that side,
with a plain sentence under it. RC-M1's cards use 36 sectors of 10°; RC-M2 and the gap-list design
(`ring`, RC-03 §5.4) use 12 of 30°. The product uses 12 of 30°, the data interface's value, and
RC-M1's ring changes to it *(proposed)*. The same glyph on the web, the phone and a robot
operator's screen.

### 7.4 The gap card and the site map (RC-M1)

A card reads as a field shot card: a large number, the gap's kind and priority, then labelled rows:

| Row | Holds |
|---|---|
| Stand | The nearest photograph already taken, as a thumbnail, and directions from it |
| Shoot | What to take: how many photographs, at what spacing |
| Why | The reason, in a sentence |
| Gain | What closing it improves |
| Seen | The coverage ring with a sentence |
| Actions | Show in 3D, Plan it, Send to phone (RC-M1); Dismiss *(proposed, from the gap list's `dismissed` status)* |

The site map repeats the card's number at the gap and at the spot to stand, and draws the walking
order between gaps. The gap list is the cards in priority order for the chosen purpose, and the same
data as JSON for a robot. A planned gap is ticked on the map (RC-M1); how a closed gap shows after
the next run is in no mock-up *(proposed: it stays in the list, struck through, with the run that
closed it)*.

### 7.5 The quality report (RC-M3)

The datasheet's readable side (RC-03 §5.2). The engine writes it from rules, without AI.

- **Evidence handles.** A number backed by a fact is underlined and opens its photographs or points;
  a number with no backing fact gets a wavy underline in the error colour; on demand the report
  lists each claimed value beside the value the engine replays.
- **Readiness stamps** end the report: web viewing, measurement, robot localisation, print, each
  pass, fail or undecided against its stated requirement (RC-M3). Game asset is a purpose in the gap
  list (RC-03 §3.1) and gets a stamp too *(proposed)*.
- **Agent-placed annotations** (visual idea 18): labels and ghost cameras an agent places through
  MCP, marked as AI, which the person moves or deletes.
- **What the Studio builds (2026-12-23).** The Report page sets the datasheet in Plex Serif: the
  scale statement, what the reconstruction holds, its limits and the open gaps as what to shoot
  next, with the datasheet itself one click away. Four readiness stamps sit beside it, each a rule
  over the datasheet with its requirement written on the stamp: web viewing passes on a full-pass
  mesh; measurement passes only on a scale checked against a reference, and sizes from the phone
  alone are "not known"; placing a robot needs 90% of the photographs joined in one piece with a
  real size; print is "not known" while Recce does not check that a mesh is closed. Evidence
  handles and agent annotations are not built.

### 7.6 The coach (RC-M1, RC-M2, RC-M5, RC-M7)

AI is optional; when the person connects their own model, the coach appears beside a view
*(owner, 2026-11-27, kept on every mock-up that had it)*:

- **Why** the result is as it is.
- **A plan** made only of actions from the engine's own menu, each tagged "engine" (Recce can do it
  now, with an Apply button) or "next capture" (the person must go back).
- **How you will know it worked**: the number that should change.
- **What the facts cannot say.**
- Every number it writes is checked against the fact it cites; an unsupported one is flagged as in
  the report. Without AI, a rule writes the plan from the same facts, and the view is complete.
- **Bring your own AI** (RC-M3): a settings panel where the person connects their own model; Recce
  has none of its own.

### 7.7 Chips and badges

| Chip | Shows |
|---|---|
| Scale | The datasheet's `scale.statement` (RC-03 §5.2), short form, for all four states: "True size (exact)", "Size from the phone's positions, ±2%" or "Size from the photographs' GPS, ±1%", "True size from a scale bar, ±0.3%", "Size unknown" *(proposed wording)* |
| Frame | The frame's name and, when placed, its residual |
| Source | `truth`, `belief`, `device` beside any prior pose |
| Registration | Registered of offered photographs; reprojection mean |
| AI | "Written by AI" on any text or mark AI produced |

### 7.8 Compare (RC-M4)

A split wipe between two reconstructions, two recipes or two corrections on the same view; the
recipe graph with swap in place and the node that differs highlighted; what changed, written by a
rule or by AI; cost estimated before a run and measured after, in time and energy.

### 7.9 Presentation (RC-M6)

A path through the photographs where each stop dissolves into its photo with the lens matched, how
close each moment is to a photograph, lighting presets with the splat's limits stated, and an
"About this model" card from the datasheet on every shared link.

### 7.10 Underwater (RC-M7)

A wipe between the water's colour and each correction with the charts scored per side, the range of
every pixel, the backscatter fit, and the refraction shown as a lens of water that can be switched
off.

### 7.11 Learn (RC-M5)

Mini-labs beside a term (triangulation, overlap, sharpness, rolling shutter, refraction at a flat
port), one or two controls each, every readout naming its formula, and a tutor when AI is
connected. Learn is a feature inside the product (brief §4): a term in any view opens its lab.

## 8. States the mock-ups did not show *(proposed)*

| State | Shows |
|---|---|
| Project library | The person's projects as cards (name, place, last capture, a thumbnail of the latest reconstruction); new project; open from a folder |
| Import | A source (folder, plugged-in camera, card, phone), the photographs found grouped by run, duplicates left out with a count, then the preview starts |
| Empty project | What to do first: import, or pair the phone |
| Preview running | The build-up live (7.1), a count of photographs waiting, registered and held, and the latest gap list |
| Full pass on the server | The job's stages and render agents, its cost so far, and that the laptop may close; results arrive when the Studio next reaches the server |
| Closing during a job | The Studio asks whether to keep the job running on the Recce server |
| Share | Choose what to publish (mesh, splat, camera path, the About card, photographs only if added), anonymous or protected (password or invite), an expiry; the link to copy; a list of live shares with their view counts and a revoke button |
| Offline | What works alone (everything but sending a job home or renting), stated in the status bar |
| Error | What failed, in words, the stage and the photograph if any, and the next action; never only a code |
| Loading a large scene | Cameras and the sparse model first, then mesh and splat as they stream |

**What the Studio builds (2026-12-23).** Every page uses the same frame, panel sections, banners
and empty states.

- **Library:** cards carry the latest photograph.
- **Import:** reads a folder on the Studio's computer, skipping photographs the project already
  holds, and splits it into runs by capture time (EXIF `DateTimeOriginal`, with sub-seconds; a
  gap over 30 minutes starts a run; photographs without a date follow as a run of their own). The
  page offers the camera cards (`DCIM` folders) and removable volumes the engine finds under the
  OS mount points, beside the typed folder, and shows each run made with its photographs,
  the duplicates left out and the unreadable files, as the engine counts them. A phone over USB
  is not built. Each photograph's camera calibration is guessed from its EXIF focal length
  (square pixels, centred, no distortion), and the images place it, without a pose, at a size the
  page calls unknown; one whose EXIF gives no focal length is held, and the live view's "Not
  placed" list shows it again after a reload.
- **Empty project:** offers pairing and import.
- **Full pass:** the Jobs page lists every job with the server's stages, its error in words and a
  new pass; render agents and cost are not shown.
- **Share:** makes a link (anyone with it, or behind a password; never, 1, 7 or 30 days), lists the
  live and removed links with their kind, expiry and view count, copies one and removes one after a
  second click; choosing what to publish and invites are not built.
- **Errors:** read as banners with the next action.
- **Settings:** holds the theme, reduced motion, the Studio token and the Recce server address.

## 9. The capture app *(proposed)*

The capture app follows Apple's Human Interface Guidelines for its controls and uses this system's
meanings, not its layout or fonts (it uses the system font).

| Screen | Holds |
|---|---|
| Pairing | The Studio's QR code, opened by the Camera app, or its address and six-digit code |
| Projects, Project | The paired app's two levels: cards with the pass's outcome in the Studio's words; a project's results, the ways to add to it, what the phone holds and what to photograph next ([RC-IA](../../uxs/RC-IA.md#the-phone-app)) |
| Capture | The camera full screen, with the coverage veil, the frame tally, the way to the next frame and the guide to the open gaps; photographs queued while the connection is lost; ARKit's tracking state |
| End of run | What reached the Studio and how it placed the photographs; the advice and the open gaps |
| Results | The Studio's page for a phone, full screen |

A warning or a failure carries its words and a symbol, never its colour alone.

Tracking state in words, from ARKit: normal ("Tracking"); limited, by its reason: excessive motion
("Move more slowly"), insufficient features ("Point at more detail"), initializing ("Starting"),
relocalizing ("Finding its place"); not available ("Not tracking").

## 10. Accessibility

- **Contrast.** RC-M1's polishing pass computed WCAG contrast (4.5:1 for text) for its text tokens
  on every panel surface in both themes: lowest 4.66:1. That holds only because text in a meaning
  colour uses the ink (section 2.2); the light fills are between 2.5:1 and 4.7:1 and never carry
  text. The inks marked *(proposed)* and RC-M2 to RC-M7's added tokens are not checked yet, and no
  colour in the 3D scene is.
- **No meaning by colour alone:** hatching, words on every state, a lightness-only ramp.
- **Keyboard:** every action reachable; the command palette covers all verbs; the focus ring of
  section 4.
- **Motion:** every animation has a still equivalent.
- **Legends:** every overlay has one.

## 11. Words

- Standard terms first: capture set, capture run, reconstruction, quality report, gap list. The
  mission words (*sortie*, *debrief*, *brief for the next sortie*) appear only beside them, as
  RC-01 and the brief's terminology rule say.
- Scale is said in a sentence a person reads, and "Size unknown." when there is none.
- Numbers carry their unit and, where it exists, their uncertainty.
- A gap is described by what to do ("Stand where DSC_6487 was taken, orbit left about 40
  degrees"), then why.
- No word implies safety the engine cannot know.

## 12. Open, for the owner

1. **A second accent for "the other one"**: recipe B in a comparison, a camera path, a pin. The
   mock-ups used the new colour's orange, which already means "just changed". A visual decision
   for the first UX spec that needs it.
2. **The coverage rule's thresholds**, which set where light, shadow and hatching fall (RC-03,
   open 2; [RFC-0002](../../rfc/RFC-0002-coverage-rule-thresholds.md)).
3. **The phone's coverage ring and live registration** (RC-M8), after the first capture app.
4. **Screenshots.** This document describes surfaces with tokens and mock-up references and holds
   no images; the built Studio's pages are not yet captured.

**Decided since v0.1:** the UI framework, SvelteKit with Svelte 5 (owner, 2026-12-22); bundling the
IBM Plex fonts (owner, 2026-12-23; section 3); icons, Phosphor light with fill for a selected
state (owner, 2026-12-23; section 3).
