# ADR-0025: A node keeps a camera solve's matching database under a step key of its own

**Status:** Accepted
**Date:** 2026-12-28
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

`sfm/colmap` extracts features, matches the photographs, places the cameras and judges the result
in one task, and the database goes with the task's folder.

- Matching is most of the time. On the set of 228 photographs under water the matching took 80
  minutes of a pass of 100 on 16 cores
  ([ADR-0018](ADR-0018-a-guessed-fisheye-is-placed-again-as-a-normal-lens.md)). One set, one node.
- Placing and judging change often. Such a change raises the stage's version, so the next pass on
  the same photographs matches again, although matching did not change.
- Features and matches do not depend on placing. They do depend on the lens start: it is set at
  extraction, and pairs are verified under it.

[RFC-0028](../rfc/RFC-0028-the-pass-as-a-graph-of-small-tasks.md) splits the pass into small tasks;
keeping the database on the node is its first step.

## Decision

Decided 2026-12-28.

**A node keeps the matching database of an owner's camera solve**, when the solve succeeds and when
it fails after matching, and a later solve on that node with the same step key copies it and skips
extraction and matching.

**The step key** is a hash of what the database's content depends on:

- each photograph's content hash, in capture order, which is the order the solve names them in;
- the cameras as extraction is given them: the grouping of photographs, each group's camera model
  and starting parameters, and whether the focal length is said to be unsure (`port` `unknown`).
  The lens setting, `camera_model`, `port`, the files' focal lengths and the live preview's
  evidence count only through these;
- `features`, the feature search (`sift`) and the size photographs are reduced to;
- whether extraction and whether matching run on a graphics card;
- how pairs are chosen, every pair or order and retrieval. `match_minutes` counts only through
  this: the choice follows from the set's size, not from a clock;
- the pycolmap and Pillow versions;
- `MATCH_CODE_VERSION`, raised by hand when extraction or matching code changes. A test fails when
  that code changes and the number does not.

It is not the task's cache key and does not hold the stage's version. Whether matching was guided
is decided from the keypoints and the node's memory, so it is kept beside the database, and a solve
that would decide otherwise matches again.

**What is kept** is the database as matching leaves it, before placing, with what was reported of
the matching. The second lens type of
[ADR-0018](ADR-0018-a-guessed-fisheye-is-placed-again-as-a-normal-lens.md) is tried on a copy, so
it never reaches the kept one; the working images and each lens's knowns are made again each time.

**Housekeeping** is [ADR-0023](ADR-0023-a-failed-attempts-work-is-used-again.md)'s: the database
lies in `resume/<step key>/`, is counted in what the node says it holds, goes on `reset` and when
the disk is wanted for a task (one made of the task's own photographs stays). It has caps of its
own: 7 days since it was made or last used (`MATCHING_KEPT_H`), because changes to placing come
over days, and 20 GB for all of them (`MATCHING_MAX_BYTES`), room for a few large sets. Both are
choices; a database's size on a real set is not measured. A member's task keeps and takes nothing.
A pass from scratch takes only its own task's database and removes another's for that key.

`sfm_stats.matching.database` says `reused` or `made`. The time saved is not stated.

## Alternatives considered

- **Split matching into a server task of its own** (RFC-0028, step 6). Any node could then place,
  and the server would hold the database. It needs a new stage, protocol and schema changes and a
  transfer of a large file over a home uplink. It remains the later step.
- **Key by the task's cache key.** The cache key holds the stage's version, which is what changes
  when placing or judging does, so the database would be missed exactly when it is wanted.
- **Keep it on the server.** Any node could use it; it costs the upload and the server's disk on
  every solve, for a file that saves only time.
- **Key by the settings that reach matching** (`lens`, `port`, `camera_model`, the preview's
  counts). Settings that give the same cameras would then match again.

## Consequences

- A change to placing or judging costs a later solve on the same node no matching, only placing.
- Only the node that matched benefits. A pass given to another node matches again, and the server
  does not prefer the node that holds a database.
- The solve from the phone's poses keeps nothing: its pairs and cameras follow the poses, and it
  matches neighbours only.
- A node holds up to 20 GB more, outside its cache's cap, and a task holds a second copy of its
  database on disk while it runs.
- A change to matching code that the guard test does not list, made without raising
  `MATCH_CODE_VERSION`, leaves old databases in use for up to 7 days after their last use.
- `sfm/colmap`'s version does not change: a reused database is the one a fresh solve would make, up
  to what two fresh solves differ by. On a synthetic set of 12 photographs two fresh solves and a
  reused one gave identical cameras; no real set is measured.
