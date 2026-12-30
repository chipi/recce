# ADR-0046: A program in a file runs natively, the point distance is passed, and a result names its program

**Status:** Accepted
**Date:** 2026-12-30
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

A program found in a node's tools folder was run through Docker, and a downloaded OpenMVS has no
image. `mesh/openmvs` passed no `--min-point-distance` at 2.5 px, taking that for OpenMVS's default.
The default of 2.4.0 and of Recce's image is 1.5, so the mesh was made finer than its memory was
estimated for. The figures of [ADR-0019](ADR-0019-the-dense-mesh-fits-itself-to-the-node.md) were
measured with 2.5 passed. Nothing said which build made a mesh or a splat.

ReconstructMesh's peak on 76 photographs of 3200 x 2133 (cgroup `memory.peak`, GB and million
faces; one set, one Linux x86_64 machine, 12 threads, 2026-12-30):

| Build, dense points | 1.5 px | 2.5 px | 4 px | 6 px |
|---|---|---|---|---|
| Recce's image, 14,417,826 | 8.93, 12.1 | 4.93, 6.6 | 3.29, 3.6 | 2.73, 1.9 |
| 2.4.0 release, 4,342,313 | 6.83, 5.0 | 4.99, 4.0 | 2.81, 2.2 | 1.66, 1.2 |

## Decision

- **A found file runs natively**, by its full path: the folder `RECCE_TOOLS_DIR` names
  (`<program>/<version>/` with `installed.json`), then `PATH`, then OpenMVS's image, then the data
  cache's tools folder. A native step has no network block, no dropped privileges and no read-only
  input. It gets `--max-threads` from the node's limit, and the agent's watch of the process tree is
  its memory limit and its cancel.
- **The point distance is always passed.** 1.5 is the finest, 2.5 the first step down, then 4
  and 6. ReconstructMesh needs the larger of 420 bytes a dense point and 39 bytes a depth pixel at
  2.5 px, times 1.8 at 1.5, 0.60 at 4 and 0.48 at 6.
- **The released 2.4.0's GLB is turned y up by the stage.** It writes the model's own frame, and
  Recce's image turns it, under one version number. The stage holds the GLB against the cloud.
- **A result names its program**: `tool` = `{name, version, source}` in `mesh_dense_stats` and
  `splat_stats`, then in the datasheet and `made_with.json`. The image's version is its commit
  label, where it has one. A kept step is reused only by the same build.

## Alternatives considered

- **Keep 2.5 and pass nothing.** The estimate stays wrong on every node.
- **Pass 2.5, the distance the figures were measured at.** Every mesh is coarser than before.
- **Decide the GLB's frame by version or source.** Both builds say 2.4.0, and a program on `PATH`
  may be either.
- **One need by dense points alone.** At 2.5 px a point costs 417, 342 and 1,150 bytes on three
  clouds, while a depth pixel costs 34.5, 38 and 38.

## Consequences

- `mesh/openmvs` is version 8 and `datasheet/full` 28. A dense mesh stored by version 7 stays in its
  pass and is not reused by a new one, and kept steps of 7 are not continued. A node and a server
  of different versions do not share the stage: the server is updated first.
- A node that fits 2.5 px and not 1.5 makes the mesh at 2.5 and says "from fewer points". It ran at
  1.5 before, on an estimate that did not cover it.
- The tighter plan after a kill can take 2.5 px, and then meshes again.
- The estimate of the asked faces (0.032 a depth pixel) is short at 1.5 px, where the image made
  0.094. It only chooses which node is preferred: the stage counts the faces and reduces them.
- A server without the `splat_stats` feature is not sent that output. An older reader ignores
  `tool`.
- A stored result is reused by a key that does not hold the program's version.
- A native step has a softer memory limit than a container's, looked at twice a second.
