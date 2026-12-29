# ADR-0026: A stored preview gives its evidence too, and a pass says when none was sent

**Status:** Accepted
**Date:** 2026-12-29
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

[ADR-0021](ADR-0021-the-preview-is-evidence-for-the-full-pass.md) sends the camera solve what the
live preview found. The lens model travels in the preview's snapshot as `lens`, which a live
session writes. After a restart of the Studio there is no live session, and the newest preview's
`preview.json` is read from disk as written. One stored before the snapshot said its lens has
registered cameras and no `lens`, and no evidence was sent, without a word.

A set of 228 photographs has such a stored preview, written a day earlier: 217 photographs in its
largest model and no `lens`. The pass tried the fisheye first and matched for about 80 minutes
before the retry of [ADR-0018](ADR-0018-a-guessed-fisheye-is-placed-again-as-a-normal-lens.md).
Adding a product takes the same path: it sends the snapshot an earlier pass kept.

The preview's `database.db` holds its cameras' models. It holds their starting focal lengths only:
the solved ones are in the models in memory.

## Decision

Decided 2026-12-29. Amends ADR-0021.

- **A snapshot without `lens` and with registered cameras takes the model from the stored
  preview's database**, read only, where its photographs' cameras are all of one model. That
  evidence has no `focal_share`, which nothing decides by.
- **No database, or one that cannot be read, is no evidence.** The Studio does not assume the
  preview's model.
- **A pass that sends no evidence says why.** The solve document has
  `preview: {"sent": false, "why": ...}`, with `why` one of `no preview`, `preview rebuilding`,
  `nothing placed in the preview` or `no model in the stored preview`. The Studio logs it, and the
  stats' `preview` repeats it.
- **The datasheet says it where it matters**: a camera kept as a fisheye by its maker's name alone,
  with no evidence sent, has a line that the preview did not confirm the lens type.

## Alternatives considered

- **Build the preview again when a pass starts.** The evidence would be whole, the focal length
  included, and a pass would wait for the preview of every photograph before it is posted.
- **Take the preview's lens model from the code.** It is right for every preview built so far and
  wrong for the first stored one that another version built differently.
- **Leave it.** A set whose first lens type is wrong then pays one verification and placing more,
  and a whole matching where the retry finds too little, and nothing says why.

## Consequences

- `sfm/colmap` is version 23 and `datasheet/full` 25.
- A set whose first lens type changes matches once more: the kept matching database's key holds the
  camera model ([ADR-0025](ADR-0025-a-node-keeps-the-matching-database.md)).
- The reason is part of the solve document, and so of the solve's cache key: two passes without
  evidence for different reasons have different keys.
- Adding a product to a pass that was sent without evidence may now send it, and then the camera
  solve runs again.
