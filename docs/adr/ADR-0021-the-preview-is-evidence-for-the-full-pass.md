# ADR-0021: One rule reads a camera's file, and the preview's outcome orders the full pass's lens types

**Status:** Accepted
**Date:** 2026-12-28
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

Cameras are placed twice, by different rules. The live preview starts every picture as a radial
pinhole, one camera each; the full pass chooses the lens type by the lens name or the maker's name,
one camera per group. On a set of 228 GoPro HERO10 photographs the preview placed 223 and the full
pass, started as a fisheye on the maker's name, placed 2
([ADR-0018](ADR-0018-a-guessed-fisheye-is-placed-again-as-a-normal-lens.md)). The retry of ADR-0018
recovers such a set after a wasted verification and placing.

A file's focal length was read in two places. The import's calibration did not apply the 4:3 frame
of [ADR-0017](ADR-0017-the-focal-test-keeps-points-of-every-photograph.md) to an iPhone's 16:9
picture, so the preview started 9% short where the full pass did not.

The camera solve was given the preview's whole snapshot: cameras, points and latencies. All of it
was in the solve's cache key, so two passes of one set could get different keys.

## Decision

Decided 2026-12-28.

- **`recon.lens` holds the lens type rule and the focal length from a file**, for the import, the
  preview and the full pass. A 35 mm equivalent is read against the maker's whole frame everywhere,
  over the 36 x 24 mm diagonal. Where the two readings differ and no measurement settles it, each
  keeps its own: the import takes the focal plane before the stated equivalent and scales the
  density to a resized file, the full pass does the reverse and refuses a resized file.
- **The preview stays a radial pinhole.** A photograph reaches it without its maker or lens name,
  so the shared rule has nothing that makes it a fisheye.
- **The preview's outcome is evidence for the full pass, never a setting.** The snapshot says the
  lens model and the median solved focal length of its largest model, as a share of the long side.
- **Under `auto`, a camera that only its maker's name makes a fisheye is tried as a normal lens
  first** where the preview, as a normal lens, placed most of its photographs: 65% of them, the
  share under which a pass is poor, and more than 5. The preview's count does not say which
  photographs it placed, so every other camera's photographs are taken to be among them. The
  fisheye stays the second candidate, on the same matches.
- **Nothing else follows from the evidence.** A lens setting, a `camera_model`, a lens name and a
  file that states what the camera is stand. The focal length starts from the file and is not held
  at the preview's.
- **A pass that places under half of what the preview placed says so** in its stats' `warning`.
- **The camera solve reads a small document**: the `working` block, the preview's poses where it
  takes them, and the evidence. The datasheet still reads the snapshot.

## Alternatives considered

- **Make the preview's model the full pass's starting model.** The preview works at 1,600 px with
  4,000 features and 20 partners, one camera per picture; a full pass that starts there inherits
  its errors, and a set may have no preview.
- **Use the preview's verified pairs as matching candidates.** Not built now; left to RFC-0028.
- **Keep two rule sets.** The iPhone correction reached one of them, and the next one would too.
- **Never guess a fisheye from the maker.** Rejected in ADR-0018: a real GoPro fisheye would start
  as a normal lens, and a set with no preview has no evidence against the guess.

## Consequences

- `sfm/colmap` is version 21 and `datasheet/full` 24 (23 is ADR-0020's).
- Stats carry `preview` (`placed`, `photos`, `model`, `focal_share`, and `order_changed`, the
  camera), a camera tried first as normal has `chosen_by` `live preview`, and the datasheet says
  why.
- A pass that fails has no stats, and so no warning of the preview's count.
- The preview's counts are those of its latest state: a preview built again may place a different
  number, which gives the solve another key.
- A photograph imported before this keeps the calibration it was stored with.
- A Studio from before this sends no small document, and its pass is taken as before.
- A real fisheye from a maker on the list, whose photographs the preview places as a radial
  pinhole, is now tried as a normal lens first. Where that places them, the result is delivered,
  bent or not, and the fisheye is not tried. No set of this kind is measured.
