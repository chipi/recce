# PRD-0001 Large sets

> **Status:** Draft
> Sources: [v2 plan](../wip/v2-plan-2026-12-26.md), decision of 2026-12-28 on large sets;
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

## What happens today

| Topic | Today | Where in the code |
| --- | --- | --- |
| What a pass makes | A set of photographs alone gets a dense mesh by default. It can ask for a splat. It **cannot** ask for cameras only | `_products` in `src/recon/server/app.py`: "without depth, ask for mesh_dense or splat" |
| Matching pairs | Every pair while the estimate fits 30 minutes, and never above 200,000 pairs. At 8,000 features that is up to about 330 photographs | `src/recon/sfm_pairs.py` |
| Above that | Each photograph is matched with its neighbours in capture order and with the 40 that look most like it | `src/recon/sfm_pairs.py` |
| Memory of the camera solve | It grows with the set: 1.4 GB, plus 0.01 GB a photograph, plus a part for each thread, and only 85% of the node's memory counts | `sfm_gb` in `src/recon/stages/memory.py` |
| A set no node can hold | The job is refused before it starts, with the GB needed and the largest node's GB | `too_large` in `src/recon/service/products.py` |
| Dense mesh or splat does not fit | It is left out with a sentence, when the pass still has a mesh without it | `leave_out`, same file |
| A product fails | The pass keeps what succeeded. A failed camera solve fails the job | [ADR-0022](../adr/ADR-0022-a-pass-delivers-what-succeeded.md) |
| Adding a product later | Possible for fused mesh, dense mesh and splat (`ADDABLE`). It makes a new pass | `src/recon/service/products.py` |
| Solving again | A node keeps the matching database, so a later solve can skip matching. Kept 7 days, 20 GB in all | [ADR-0025](../adr/ADR-0025-a-node-keeps-the-matching-database.md) |

The memory formula gives these figures for one thread at 3200 x 2400. They are **estimates from the
code**, not measurements at these sizes.

| Photographs | Node memory needed |
| --- | --- |
| 1,000 | about 16 GB |
| 2,000 | about 28 GB |
| 4,000 | about 52 GB |
| 10,000 | about 122 GB |

So today a person with a large set waits for the camera solve and the dense mesh in one job, or is
refused.

## The progressive way

Guided. Each step ends with something to look at and one decision.

| Step | The person sees | The person decides | Cost, where a figure exists |
| --- | --- | --- | --- |
| 1. Import | Photograph count, cameras, the estimate of memory and of which node can solve it | Start the camera solve, or take a smaller part | No figure for import at this size |
| 2. Cameras only | The camera positions and sparse points. "1,812 of 2,000 placed" (an example). Which did not join | Good enough? Change a setting and solve again, or go on | Memory: table above. Time: **not measured** for a large set |
| 3. A first product | The splat or, if the set fits, the dense mesh, with its limits in words | Add it, or stop here | Splat at this size: not measured |
| 4. More products | The same pass with one more product. The older pass stays | Which next | Dense mesh, one set of 226 photographs: 27 minutes for depth maps, 10.9 GB; texturing up to 21.8 GB. Not known for other sets |

Step 2 is new work. Cameras only is refused today.

A pass of cameras only has no mesh. Every place that expects one must say so in words: share links
are one (RFC-0028, "Readers that assume a mesh").

An added product must not repeat hours of camera work. The matching database saves the matching.
Whether placing runs again when a product is added is **not checked**.

## The full way

For a person who knows what the set needs: choose the workflow, the settings and the products, and
start once. It is what the Studio does today. It keeps the refusals above. It gains the same
estimate as step 1, before the start.

## When the Studio offers which

Both are always available. The Studio only chooses which one it suggests.

The threshold is **open**, and this document gives no number. To find it:

1. Solve the ladder's sets at growing sizes and record the time of the camera solve.
2. Ask the owner how long he accepts to wait before he sees anything.
3. The threshold is the set size where a full pass passes that wait on the person's own nodes. So it
   is a time computed per set and per node, not a fixed count of photographs.

## Not possible until regions exist

A **region** is a part of the scene that is processed alone and joined afterwards
([RFC-0003](../rfc/RFC-0003-partitioning-large-registrations.md), open).

- A dense mesh or dense points of thousands of photographs on an ordinary node. Do not promise it.
- A camera solve larger than the memory of the largest node. A second machine does not help: the
  solve runs on one node.
- Seeing the first cameras before the whole solve ends.

The progressive way does not remove these limits. It shows the cameras first, and says which
product the set is too large for.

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
| Is "cameras only" a choice for small sets too? | Yes. One rule is simpler, and it is a fast check of any set |
| Does adding a product make a new pass, as today? | Yes. It keeps one rule. Show it as "added", not as a new attempt |
| Offer a trial on a part of the set first? | Later. It shows the settings work, not that the whole set joins |
| Sets above 10,000? | Leave out. The [v2 plan](../wip/v2-plan-2026-12-26.md) lists them as a later item |

## Sharpest threat

The sharpest threat: the camera solve of a really large set may not finish on any node the owner has. Then the first step
of the easy way is the one that fails. The first measurement must come before the design is built.
