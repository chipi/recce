# ADR-0035: Each phase of the camera solve has its own threads and memory need

**Status:** Accepted
**Date:** 2026-12-29
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

`sfm/colmap` computed the threads that feature extraction's memory allows and ran the whole solve
on that number: matching, mapping, bundle adjustment and undistortion too. The memory kept for
mapping (1.4 GB and 0.01 GB a photograph) was also subtracted from extraction and from guided
matching, which do not run beside mapping. By those formulas a set of 1,294 photographs at
3200 x 2400 on a 24 GB node extracted and mapped on 2 of 16 threads and matched guided on one.

## Decision

Decided 2026-12-29.

- **Each phase takes its own threads.** Feature extraction and guided matching take as many as
  their own memory allows. Every other step takes the node's threads: the vocabulary and the
  retrieval of pairs, unguided matching, mapping, bundle adjustment, the lens retry and
  the focal test. Undistortion takes those that fit beside the model, at 8 bytes a pixel a thread.
- **The stage needs what its largest phase needs**, not the sum: extraction on one thread, guided
  matching on one thread where `guided` is `required`, and mapping.
- **The per-photograph part belongs to mapping.** Extraction keeps a base of 0.3 GB and guided
  matching one of 0.8 GB.
- **`sfm_stats.threads`** says the threads of extraction, matching and mapping; a solve on a kept
  matching database says mapping only.
- **`sfm/colmap` is version 25**: a node may now match guided where it could not, and places on
  more threads.

## Measured

On 2026-12-29, one Linux machine with other work on it, 31 photographs of ETH3D kicker at 3200 px,
2,000 features, an 8 GB cap, 16 node threads, one run of each:

| | Before | After |
| --- | --- | --- |
| Threads: extraction, guided matching, mapping | 2, 2, 2 | 2, 16, 16 |
| Extraction: seconds, peak GB | 76.3, 4.69 | 75.2, 4.69 |
| Matching: seconds, peak GB | 13.7, 1.12 | 6.0, 2.42 |
| Mapping: seconds, peak GB | 9.2, 0.84 | 10.2, 1.66 |
| Undistortion: seconds, peak GB | 7.7, 0.88 | 1.4, 2.00 |
| Whole solve, seconds | 116.6 | 101.4 |
| Photographs placed | 30 of 31 | 30 of 31 |

Extraction alone peaked at 8.74 GB on 4 threads and 16.63 GB on 8, against 9.04 and 17.8 GB by the
formula before its 0.85. The photographs with phone poses were extracted one call each, which leaves
all threads but one idle: 12 photographs on 4 threads took 66 s at 2.71 GB one by one and 15.9 s at
8.74 GB in one call. They are now extracted in one call, and their cameras are matched to them by
name, since the database numbers them in the order the threads finish.

## Alternatives considered

- **One thread count, the smallest.** It is what there was: the slowest phase's limit on all.
- **A thread count from mapping's memory too.** Mapping does not need one: alone, on that set of 31,
  it held 0.39 GB on 2 threads and 0.40 on 16. What grew in the table is undistortion, 0.42 and
  0.98 GB alone, by about 40 MB a thread. The allocator's settings changed neither.
- **Keep the version.** A stored result is then served although this code can match guided where
  the stored one did not.
- **Run each phase in a process of its own**, so that freed memory cannot be carried into the next.
  It is a larger change, and the measured peaks do not ask for it.

## Consequences

- The need of a large set is lower by the extraction thread and the guided pair that were added to
  it, so some nodes take sets they refused. The mapping terms were not measured
  then; they were on 2026-12-30, on ten sets of 38 to 1,294 photographs, and are lower since
  (`recon.stages.memory`).
- On a node with a few extraction threads the mapping runs on more threads than before. Two runs
  may differ, as with any threaded solve; the accuracy test bounds the result.
- A stored camera solve of version 24 is not served again. The next pass on its photographs solves
  anew, and a node that kept the matching database reuses it where it would match guided or not as
  before (ADR-0025). A product added to a version 24 pass solves its cameras again too. A node
  not yet updated is not given the stage.
- A memory failure remembered for a version 24 task is forgotten.
- Extraction and guided matching for photographs without poses beside posed ones run while the
  posed model is held, which the small base does not count.
