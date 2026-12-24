# Open items (2026-12-24)

Working note: every open item from the owner's feedback and the plans of 2026-12-24 in one list, so
none is dropped. Plans with detail: [products and nodes](plan-products-and-nodes-2026-12-24.md),
[underwater flows](underwater-flows-2026-12-24.md),
[cameras, scale, print](plan-cameras-scale-print-2026-12-24.md). Status: **open**, **doing**,
**blocked** (with what it waits for), **asks** (waits for the owner's go).

## Landing

| Item | Status |
|---|---|
| The `ios-capture-ui` branch onto `main`: rebase, `make check`, push, watch CI | open |

## Fixes found while testing

| Item | Status |
|---|---|
| A photo-only model: Fit does not frame it (arbitrary frame and scale) | open |
| The "none placed" overlay covers a full-pass model | open |
| The datasheet says 0 of 89 photographs registered when COLMAP registered 88 | open |
| The preview holds imported photographs that have no focal length in EXIF | open |

## Render nodes and install

| Item | Status |
|---|---|
| Everything a node needs comes from the Studio, nothing from outside (Python, uv, wheels per platform): size per platform measured, then decided | doing |
| A node that reaches the server but not the Studio (the DGX): the build served through the server, or a tailnet grant | open |
| The one-line install on macOS | open |
| The DGX and the MacBook moved onto the Studio-served build | open |
| The X3 Studio updated, with `make dist` beside it | open |
| `make ui` fails under nvm's Node 25 (`node --test tests/`); passes under Node 26 as in CI. Changing the test command is a gate change | asks |
| Delete the X3's old agent checkout `/work/recce-agent` (unused since the reinstall) | asks |
| Windows: PowerShell installer | open |

## Projects and the phone

| Item | Status |
|---|---|
| Catalog dialogs (rename, tags, delete) and import checked in a browser | open |
| Move the X3 Studio's projects out of the dead session's scratchpad | asks |
| The phone's new project picker checked on the phone; the X3 Studio from the phone | open |
| A session of a different place detected ("new place?"); sessions aligned; ARKit's world map kept between sessions | open |

## Robustness and observability

| Item | Status |
|---|---|
| Checkpoints inside long stages (Brush resume) | open |
| A Retry button for a failed job | open |
| OpenTelemetry logs and metrics from the Studio and nodes, shown in the Studio beside the nodes with small charts | open |
| Grafana or Victoria integration | later |

## Inputs and cameras

| Item | Status |
|---|---|
| RAW develop stage (rawpy): set-wide settings, neutral copy for matching, graded copy for texture | doing (ETH3D RAW downloading) |
| Video frames from GoPro and other clips, chosen by sharpness and motion | open |
| Camera grouping from EXIF (body, lens, size); wide and fisheye lenses | open |
| GoPro (13 Pro and others), DJI, Insta360, Nikon, Sony, Fuji tested | blocked: the owner's sets (S5) |

## Scale and reference points

| Item | Status |
|---|---|
| Printed marker sheets (scale bars, reference points) detected and triangulated; scale with its uncertainty | open |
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
| OBJ with texture, PLY, STL, 3MF with colour | open |
| Watertight closing, a base, a size in millimetres, thin-part check, split to a printer bed | open |
| Sketchfab upload with the person's token, as a draft | open |

## Large sets and tests

| Item | Status |
|---|---|
| Retrieval matching for 2,000 to 20,000 photographs; partitioning (RFC-0003); the memory model past 529 photographs | open |
| Test sets S2 (1,000), S3 (2,000 to 5,000 over sessions), S4 (10,000), S5 (several cameras) | blocked: the owner shoots them |
| U1: the friend's dive set and Metashape result | blocked: the friend |
| The living room's three-product pass brought into the Studio; the product switch and splat screenshot | open |

## Later

| Item | Status |
|---|---|
| Reports: orthomosaic, plan and side views, measurements, annotations, flythrough | later |
| Change between surveys; reef metrics | later |
| A robot's planner (advice recorded in the products and nodes plan) | later |
