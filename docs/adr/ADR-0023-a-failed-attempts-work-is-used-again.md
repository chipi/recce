# ADR-0023: A retry resumes, a memory failure is remembered, and a lesser result does not stand in for good

**Status:** Accepted
**Date:** 2026-12-28
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

An [independent review](../wip/review-pipeline-and-nodes-2026-12-28.md) of the render nodes found
that what one attempt did or learned was lost, and that a lesser result stood in for the asked one.

- `mesh/openmvs` runs four programs in one task, and the task's folder went with the task. On the
  226-photograph set `DensifyPointCloud` takes 27 minutes, `ReconstructMesh` 4 and `TextureMesh` 10
  (measured 2026-12-28, one set). A retry after a kill in the last step
  ([ADR-0020](ADR-0020-a-memory-failure-takes-evidence-and-a-roomier-node.md)) redid all of them.
- A memory failure was kept with the task. A new pass on the same inputs went to the same node and
  died the same way.
- A dense mesh reduced to fit a node ([ADR-0019](ADR-0019-the-dense-mesh-fits-itself-to-the-node.md))
  was served from the cache after a roomier node had joined. So was an unguided camera solve after a
  node that can match guided had joined, or the same pass was made twice because a node was off.
- A node probed its tools once. A Docker clean-up removed the OpenMVS image under a running node,
  which went on offering the stage, and three passes failed.

## Decision

Decided 2026-12-28.

**A retry resumes.**

- A stage may name a folder of steps to keep (`mesh/openmvs`: `undistorted/mvs`). After a failure,
  a kill or a stop, the node moves it to `resume/<cache key>/`, for the owner's tasks only, with the
  hashes of the inputs, the stage and its version.
- Each finished step leaves a mark: its arguments and the files it made with their sizes. A step is
  skipped when its mark holds the same arguments and its files are as they were. From the first
  step that runs, all later ones run, and what a killed step left is removed first. Depth maps and
  logs are not kept.
- The lease carries `resume_key`, the key without the tighter plan, so the tighter retry finds the
  work; the result of that retry still has no cache key.
- A pass from scratch takes only what its own task had done; the lease says `from_scratch`.
- A kept folder lives 72 hours (`RESUME_KEPT_H`) and all of them up to 20 GB (`RESUME_MAX_BYTES`);
  both are choices, not measurements. It goes when the task succeeds, on `reset`, and when the disk
  is wanted for another task.
- It only saves time. A cache hit needs the stored result's blobs, never a node's kept work.

**A memory failure is remembered** by member and cache key for 14 days (`STARVED_KEPT_S`): the node, the step,
the limit, and whether the plan was the tighter one. Refusals before start are not kept: they cost
seconds. A new task with that key goes by ADR-0020's rule: that node is not given it unchanged, a
roomier node is preferred, and the tighter plan is used where the stage plans tighter. The earlier
kills do not count toward the two that end a task. A node's entries are cleared when it registers
with a larger allowance. 14 days is a choice: the image, a driver or the machine's other load
changes without the stage's version changing. The entries are rows of the server's `meta` table, so
the database keeps schema 12.

**A remembered failure does not leave a task waiting** (ADR-0022's rule for a failed stage then
applies). A queued task that no registered node may take because of one fails and states the node,
memory, date and way forward; a node that could take it and is off is still waited for. A pass from
scratch ignores what is remembered; `recon server cache --clear [--stage S]` forgets it.

**A lesser result is reused only while no live node can do better.**

- A dense mesh whose statistics say it was reduced is reused only when no live node has the memory
  for the asked size and more than the node that reduced it. The second condition stops a set from
  being made again on every pass where the estimate is short. The task's note says when a reduced
  mesh is reused and why.
- An unguided camera solve that the server chose is a reduced result under the same rule. The
  server takes a stored guided solve first, whatever its choice, and a stored unguided one only
  while no reachable node can match guided. A result records the matching it was made with
  (`produced_by.matching`) and the device (`sfm_stats.device`). The cache key's formula is
  unchanged, so stored results keep their keys.
- A result made from a reduced input is itself reduced, and is marked so. No stage makes one from
  the dense mesh today; the datasheet states the reduction and has the statistics in its key.

**A node looks again.** A stage that finds its tool gone raises `ToolMissingError`. The node hands
the task back as one it would not start, which spends no attempt, probes, and registers what it can
still run. It also probes every 10 minutes while idle (`PROBE_EVERY_S`). Where the probe still
finds the tool, it does not register again, so it is not given the task again.

## Alternatives considered

- **Split the stage into two tasks** (RFC-0028). The dense cloud then becomes a stored result that
  any node can start from. It needs a graph of tasks, transfers of large intermediates and versions
  of their own; it remains the later step.
- **Keep nothing and rely on a roomier node.** Most setups have one node that can run the stage.
- **Put the reduced mark into the cache key.** The key is made before the node plans, and does not
  know what will be reduced.
- **Take `guided` out of the key's formula.** It changes every stored camera solve's key, and then
  needs the stored mode to tell the two apart.

## Consequences

- A retry after a kill in `TextureMesh` costs about 10 minutes on the measured set, not 41.
- A node holds up to 20 GB more, outside its cache's cap. The server is told (`holds.resume`,
  `holds.resume_bytes`); the Studio does not show it.
- A node that fails for a passing cause is kept from that key for 14 days, unless it registers with
  more memory. Where a node ran out under both plans and is the only one, the new task fails at
  once; a pass from scratch tries it again.
- A kept step made by an OpenMVS image that was rebuilt in the meantime is still used.
- The mesh of a pass may be made again, at full cost, when a roomier node joins.
- `mesh/openmvs` stays version 5: a reused step ran the same command on the same inputs, so the
  outputs are those a whole run makes.
