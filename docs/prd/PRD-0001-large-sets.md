# PRD-0001 Large sets

> **Status:** Draft
> Sources: [v2 plan](../wip/v2-plan-2026-12-26.md), decision of 2026-12-28 on large sets and of
> 2026-12-29 on its form; [ADR-0033](../adr/ADR-0033-a-pass-may-make-only-cameras.md);
> [RFC-0028](../rfc/RFC-0028-the-pass-as-a-graph-of-small-tasks.md); the code named below.
> Anchors: [PA §audiences/diver](RC-PA.md), [§audiences/drone-crew](RC-PA.md),
> [§promises/borrowed-power](RC-PA.md), [§principles/say-what-is-unknown](RC-PA.md),
> [§principles/laptop-alone](RC-PA.md)

**Why this is a PRD.** It argues for what a person with thousands of photographs sees and decides.
How the work is cut into pieces belongs to
[RFC-0028](../rfc/RFC-0028-the-pass-as-a-graph-of-small-tasks.md) and
[RFC-0003](../rfc/RFC-0003-partitioning-large-registrations.md).

## Who, and what they want to know first

A diver with two thousand pictures of a wreck. A drone crew after several flights. Their first
question is not "how good is the mesh". It is **"did my photographs join into one model, and which
did not?"** The camera solve answers it: where each photograph was taken from.

A large set here means more than a few hundred photographs.

## Cameras only

There is no new mode and no wizard. **Cameras only is a workflow with every product off, and the add
buttons on the open pass.** It holds for small sets too: it is a fast check of any set of photographs
without depth.

| Moment | The person sees | The person decides |
| --- | --- | --- |
| Before the start | What the workflow makes. Where a wanted product fits no node and the camera solve does, one sentence that says to run the cameras alone | Which workflow. Nothing changes on its own |
| The pass | The camera positions and sparse points, the share placed, and which photographs did not join | Good enough? Change a setting and solve again, or go on |
| The open pass | "+ Dense mesh" and "+ Splat" | Add one, or stop here |
| After an addition | A new pass with the same cameras and the product. The older pass stays | Which next |

- A pass of cameras only is a success when its cameras are placed. The share placed judges it, not
  the lack of a mesh.
- It has no mesh. Share links and model exports say so in words and name what to add.
- The shipped workflow **Cameras only** makes it. A copy of another workflow with its products off
  does too, and keeps that workflow's lens and housing settings.
- With depth from a phone a pass cannot be of cameras only.

## What the Studio and the server do

| Topic | Today | Where in the code |
| --- | --- | --- |
| What a pass makes | Photographs without depth get a dense mesh by default. They can ask for a splat, or for no product | `_products` in `src/recon/server/app.py` |
| Matching pairs | Every pair while the estimate fits 30 minutes, and never above 200,000 pairs. At 8,000 features that is up to about 330 photographs | `src/recon/sfm_pairs.py` |
| Above that | Each photograph is matched with its neighbours in capture order and with the 40 that look most like it | `src/recon/sfm_pairs.py` |
| Memory of the camera solve | Its largest phase. Placing the cameras grows with the set: 1.1 GB plus 0.0075 GB a photograph. Extraction and guided matching take as many threads as fit. Only 85% of the node's memory counts | `sfm_gb` in `src/recon/stages/memory.py`, [ADR-0035](../adr/ADR-0035-each-phase-of-the-camera-solve-has-its-own-threads.md) |
| A set no node can hold | The job is refused before it starts, with the GB needed and the largest node's GB | `too_large` in `src/recon/service/products.py` |
| Dense mesh or splat does not fit | It is left out with a sentence, when the pass still has a mesh without it | `leave_out`, same file |
| A product fails | The pass keeps what succeeded. A failed camera solve fails the job | [ADR-0022](../adr/ADR-0022-a-pass-delivers-what-succeeded.md) |
| Adding a product later | Fused mesh, dense mesh and splat (`ADDABLE`). It makes a new pass on the stored cameras | [ADR-0033](../adr/ADR-0033-a-pass-may-make-only-cameras.md) |
| Stored cameras the server no longer has | They are solved again, and the pass says that they differ | `_carry_previous` in `src/recon/service/fullpass.py` |
| Photographs or settings changed since the pass | The addition solves the cameras again | `why_stale` in `src/recon/service/products.py` |
| Solving again | A node keeps the matching database, so a later solve can skip matching. Kept 7 days, 20 GB in all | [ADR-0025](../adr/ADR-0025-a-node-keeps-the-matching-database.md) |

The memory formula gives these figures at 3200 x 2400. They are **estimates from the
code**, not measurements at these sizes.

| Photographs | Node memory needed |
| --- | --- |
| 1,000 | about 13 GB |
| 2,000 | about 25 GB |
| 4,000 | about 49 GB |
| 10,000 | about 119 GB |

## The live preview

The live preview places photographs as they arrive, on the person's own machine, so that a gap is
filled while the place is in reach. The shipped workflows for photographs without depth have it off.
Its success does not prove a lens: it knows no fisheye and no port
([RFC-0026](../rfc/RFC-0026-lens-port-and-the-trial.md)).

A pass of cameras only is the full camera solve on a node. Its cameras are the ones every later
product stands on. It gives no advice while the person is still shooting.

## Not possible until regions exist

A **region** is a part of the scene that is processed alone and joined afterwards
([RFC-0003](../rfc/RFC-0003-partitioning-large-registrations.md), open).

- A dense mesh or dense points of thousands of photographs on an ordinary node. Do not promise it.
- A camera solve larger than the memory of the largest node. A second machine does not help: the
  solve runs on one node.
- Seeing the first cameras before the whole solve ends.

Two further limits bind a large camera solve:

| Limit | Reached | Where |
| --- | --- | --- |
| 16 GiB for one output of a task (`max_output_bytes`) | Near 2,400 photographs by [RFC-0028](../rfc/RFC-0028-the-pass-as-a-graph-of-small-tasks.md)'s estimate, not measured: the solve's output holds the undistorted pictures | `src/recon/server/config.py` |
| 24 hours for a camera solve | At a set size nobody has measured | `sfm/colmap` in `src/recon/stages/__init__.py` |

Cameras only does not remove these limits. It shows the cameras first, and says which product the
set is too large for.

## Success

| Measure | How it is seen |
| --- | --- |
| Time from start to the camera positions on screen | Recorded per pass |
| Share of large sets that end with something to look at | Passes with cameras, against failed jobs |
| Refusals after waiting | None: a product that cannot fit is said before the start |
| The person can name the photographs that did not join | Asked of the owner on one large set |

## Measure first

One camera solve on the largest set at hand. The ladder has wrecks of 1,294 and 2,239 photographs
([v2 plan](../wip/v2-plan-2026-12-26.md)). Record:

- photographs, size of each, features asked, the lens setting;
- matching strategy and number of pairs;
- time of extraction, matching and placing, each alone;
- peak memory of each, the node's memory and threads;
- size of the matching database, of the undistorted pictures and of the model;
- placed photographs, number of separate models, reprojection error;
- time until the Studio draws the cameras, and whether it stays usable.

## Open questions

| Question | Recommendation |
| --- | --- |
| Offer a trial on a part of the set first? | Later. It shows the settings work, not that the whole set joins |
| Sets above 10,000? | Leave out. The [v2 plan](../wip/v2-plan-2026-12-26.md) lists them as a later item |

## Sharpest threat

The sharpest threat: the camera solve of a really large set may not finish on any node the owner
has. Then the pass of
cameras only is the one that fails. The first measurement comes before anything is built for sets of
that size.
