# RFC-0001: The preview's budget

> Status · Draft v0.1 · 2026-12-23
> TA anchor · [RC-TA §components/preview-engine](../adr/RC-TA.md) · §constraints/C1
> Related · [RC-04 §4.4](../photogrammetry/concept/RC-04-technical-architecture.md) · RC-01 bet 1 · [ADR-0001](../adr/ADR-0001-preview-poses-from-the-device.md)
> Closes into · ADR (pending)
> Why this is an RFC · Two plausible budgets (a fixed per-photograph time, or a time per run) trade the person's patience against the engine's accuracy, and no measurement yet says which the laptop can meet.

## The question

How long may a photograph take from landing to its place in the preview, and how long may a run take from its last photograph to its gap list, on the laptop, for a project of a given size?

RC-04 proposes 5 seconds per photograph and 2 minutes from a run's end to its gap list, for up to 500 photographs. The numbers are a working budget. RC-P1's full-size timings on the M4 Pro (SIFT about 0.7 s per 6048 px image, matching about 15 ms per pair, incremental mapping about 1 s per image) suggest 1 to 3 s per photograph at 1,600 px with k = 20: an estimate. Step 0 timed only whole sets of 14 to 38 photographs.

## Use cases

- An enthusiast walks round an object with the phone and watches the model draw itself.
- An estate agent shoots a room in two runs and needs the gaps before leaving the flat.
- A robot's run arrives all at once and the operator needs the gap list before the next run is planned.

## Goals

- A budget the owner signs, stated as two latencies and a project size.
- A budget the first build can fail: each number is measurable on the laptop.

## Constraints

C1 (the preview first) and C2 (the laptop alone is a complete product), in [RC-TA](../adr/RC-TA.md#constraints). The latency numbers say beside them that VGA frames understate the cost of decoding 12 MP HEICs (build plan, amendment 10).

## Proposed approach

Measure first, then set the budget. *(proposed)*

1. Replay a 12 MP HEIC stream through the Studio engine on the M4 Pro: an object of tens of photographs and a room of several hundred, as two runs.
2. Record the two latencies per photograph and per run, with their median and p95.
3. Measure the four threats RC-04 §4.4 names: the database cache reload, the periodic global adjustment, retrieval re-indexing, and the full pass's memory (28 GB for 38 full-size images on the M4 Pro).
4. Set the budget at the measured p95 plus headroom, with the project size it holds for. The owner sets the final numbers.

## Alternatives considered

- **Keep 5 s and 2 minutes without measuring.** Rejected: the numbers come from an estimate and a guess, and an unmeasured budget is not a test.
- **A budget per hardware tier** (laptop with and without a GPU). Not rejected, deferred: the first measurement is on the owner's M4 Pro, and a tier needs a second machine's numbers.
- **A throughput budget** (photographs per minute) instead of latency. Rejected as the primary measure: the promise is that gaps appear before the next run starts, which is a latency.

## Trade-offs

A tight budget pushes the preview to fewer features per image and a smaller working size, which lowers what the preview registers. A loose budget lets the preview fall behind a fast walk. The budget decides which of the two the product accepts.

## Open questions

- Does the budget hold with ADR-0001's split (placing in milliseconds, matching about a second) when more than three photographs wait to be matched?
- Does a 500-photograph project stay inside it, or does the budget name a smaller size?

## Closing evidence

The two latencies, the four threats' costs and the project size they hold for, measured on real 12 MP HEIC streams on the M4 Pro: one object and one room. E2E-1 already measures and shows the two latencies on a replayed scan; the evidence the RFC needs is the same measurement on the capture app's stills.

Closing gate: the first build (RC-04 §11, items 2 and 3).

## How this closes

One ADR, "The preview's budget", with the two latencies, the project size and the measured basis. RC-TA §map and the RFC index change in the same commit.

## Links

- [RC-04 §4.4](../photogrammetry/concept/RC-04-technical-architecture.md)
- [RC-01 bets](../photogrammetry/concept/RC-01-vision.md)
