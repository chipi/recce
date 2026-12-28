# ADR-0019: The dense mesh fits itself to the node, and a task that ran out of memory does not return to that node

**Status:** Accepted
**Date:** 2026-12-28
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

A set of 226 photographs (working size 2421 x 1820) failed its full pass on a node allowed 24 GB.
OpenMVS ran in a container held to 23.6 GB (21.96 GiB): the allowance less the node's own use. It
was killed (`exit 137`) about 38 minutes into `mesh/openmvs`, three times with the same settings,
because the only node that could run the stage was given the task again until its attempts were
spent.

The error named `docker`, not the step. The step was misidentified twice from inference, as
`DensifyPointCloud` and then as `ReconstructMesh`, before it was measured. That is why each step
reports its own name and peak. Measured by hand on 2026-12-28 on the same photographs, image and 16
CPUs (container `memory.peak`; one set):

| Step | Time | Peak | Made |
|---|---|---|---|
| `DensifyPointCloud`, depth maps 1200 x 902 | 27 min | 10.9 GB | 20,217,631 points |
| `ReconstructMesh`, `-d 2.5` (default) | 217 s | 8.43 GB | 7,768,394 faces |
| `ReconstructMesh`, `-d 4` | 128 s | 5.02 GB | 4,221,320 faces |
| `ReconstructMesh`, `-d 6` | 81 s | 4.03 GB | 2,261,659 faces |
| `TextureMesh`, 7.8 million faces, limit 56 GB | 594 s | 21.77 GB | |
| `TextureMesh`, the same, half-size pictures (`--resolution-level 1`) | 598 s | 19.28 GB | |
| `TextureMesh`, 2.3 million faces | 134 s | 12.97 GB | |

`TextureMesh` outgrew the node: its measured peak is within 8% of the container's limit, and the
real runs went over it.

The memory estimate was one formula from a set of 89 photographs and said about 8.5 GB. Sets of 77
and 143 photographs at similar sizes fit. The container's memory was not in the peak a node reports,
since a container has a cgroup of Docker's own.

`--max-resolution` caps the depth maps' long side directly: at level 1 with a cap of 1200, the
2421 px photographs gave 1200 x 902 depth maps.

## Decision

Decided 2026-12-28.

- **Each OpenMVS step has its own named need, constants and lever** (`recon.stages.memory`), within
  0.85 of the container's limit:

  | Step | Need | Lever |
  |---|---|---|
  | `DensifyPointCloud` | 45 bytes a depth pixel of all the photographs | Smaller depth maps, to no less than 640 px, never larger than asked |
  | `ReconstructMesh` | 420 bytes a dense point at `-d 2.5`; 0.60 of that at 4, 0.48 at 6 | `-d` 4 or 6, chosen from the cloud's count |
  | `TextureMesh` | 0.5 GB, 9.4 bytes a picture pixel of all the photographs, 1,600 bytes a face | Fewer faces: the stage counts the mesh's and passes `--decimate` |

  The pixel term comes from one picture size and was not separated from the base. The faces are
  reduced to no fewer than 1,000,000. Where the pictures do not fit even with that many, the stage
  fails before OpenMVS starts; where no depth size or point distance fits, before that step. The
  failure states the need and the limit.
- **The face lever is one function.** `--decimate` is a placeholder, chosen because it needs no
  second `ReconstructMesh`; a larger `-d` there can take its place. Its own memory is not measured.
- **The pass says what was reduced**: `mesh_dense_stats`, the job's `warning` and a datasheet limit.
- **A failure names the OpenMVS step**, with the memory its container was seen to hold.
- **Each step's container peak is measured** (its cgroup's `memory.peak`, else `docker stats`
  sampled), recorded by step in `mesh_dense_stats` and the log, and counted in the peak the task
  reports; where neither reads, nothing is added.
- **A node that ran a task out of memory is not given it again.** Another node that can run it gets
  it while attempts remain; with none, the task fails at once and states the need. This holds for
  every stage. A node that would not start the task is unchanged.
- **The server leases by the largest of the steps' needs at the least the stage can make it with**:
  the pictures, the fewest faces, the smallest depth size. It leaves the task for a live node that
  holds the asked size, with 0.032 faces a depth pixel, where one exists.

## Alternatives considered

- **More attempts.** The same node with the same settings dies the same way, 38 minutes each.
- **A fixed lower size for large sets.** It takes detail from a roomy node, and a small node still
  fails at a larger set.
- **Split the scene into parts.** OpenMVS can. Not built: the parts must be meshed, joined and
  textured, and no measured set needs it yet.
- **Smaller pictures for `TextureMesh`.** Halving them saved 2.5 GB of 21.77.

## Consequences

- `mesh/openmvs` is version 4 and `datasheet/full` 22.
- A dense mesh made on a small node has less detail than one made on a large node. A stored result
  is reused by its cache key, which does not hold the node: a reduced one is served again, with its
  statement, until the stage's cache is cleared.
- A memory failure that has another cause, such as a second program on the node, ends the task where
  no other node can run it. A new pass tries again.
- A queued task's preference for a roomier node is judged with the stage's default parameters.
- The set above is leased to a node of 24 GB and its mesh is textured with fewer triangles than
  asked; a roomier live node is given it instead.
- The constants are from one set; another kind of scene or picture size can need more.
