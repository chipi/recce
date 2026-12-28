# ADR-0020: A memory failure takes evidence, and another node only if it is roomier

**Status:** Accepted
**Date:** 2026-12-28
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

An independent review of [ADR-0019](ADR-0019-the-dense-mesh-fits-itself-to-the-node.md), as built,
found three faults.

- **A kill was called "out of memory" without evidence.** Exit 137 and `SIGKILL` were read as a
  memory failure, but `docker rm -f`, `docker kill` or a clean-up of a running container give the
  same. A clean-up on a node's machine had removed things under running containers that day. Under
  ADR-0019's retry rule a misread 137 keeps the task from the node, and with one capable node it
  fails the pass.
- **"Any other node may try" wastes the run.** A node of the same allowance plans with the same
  constants and fails the same way, after as long.
- **Nothing was learned from a run.** Step peaks were written only after `TextureMesh` succeeded,
  and what drives them only when something was reduced.

This record supersedes ADR-0019's rule for a node that ran out of memory. The rest of ADR-0019
stands.

## Decision

Decided 2026-12-28.

**Evidence.** A kill is a memory failure only where something says so.

- A container runs without `--rm`. After it ends, Docker is asked (`State.OOMKilled` and
  `State.ExitCode`), and the container is removed, also after an error or a cancellation.
- A program without a container, or the stage's own process, counts as killed for memory where the
  `oom_kill` count in its cgroup's `memory.events` rose while it ran.
- The agent's own stop of a stage that holds more than it may is a memory failure: it measured it.
- Any other kill is `StageKilledError`: the node's doing, retried on the same node, and not held
  against it.

**The rule.** A memory failure is a confirmed out-of-memory kill of a step, or the stage's own
refusal before it starts.

- The node it happened on is not given that task again.
- After a kill, the task goes to another node only if that node's allowance is at least 1.25 times
  the limit the killed step ran under, and more than the failed node's. While such a node is live,
  the roomiest one is preferred. 1.25 is a choice, not a measurement: it is above the 1/0.85
  planning margin and the 8% run-to-run spread seen on 2026-12-28.
- **One retry with a tighter plan** (the owner's decision, 2026-12-28). After the first kill, where
  no live node is roomier and the stage can plan tighter (`mesh/openmvs`), the task goes back to
  the same node once, and the stage fills 0.70 of the limit in place of 0.85. 0.70 is a choice, not
  a measurement.
- A second kill, on any node and under any plan, ends the task. The retry is the task's second
  chance, not an extra one.
- A refusal before start spends no attempt and does not count toward the two kills. It excludes its
  node, with no tighter retry, and every node whose allowance is below the need it states.
- With no eligible node the task fails at once and states the step, the limit it died under and the
  allowance a node needs.
- A node with an unknown allowance counts as not roomier. Where the limit is not known (a failure
  from an older node), one other node may try, then the task ends.

A refusal by a stage that had already run (`ReconstructMesh`, after the densifying) is not a kill.
It spends its attempt and excludes its node and those below its need.

**The tighter plan.** The server adds `tighter_plan` to the parameters it sends with that lease,
stores it nowhere and gives the task no cache key, so a result made with it is never reused as the
asked one. `mesh_dense_stats` records the plan, and the job's warning and the datasheet say the mesh
was made after the first attempt ran out of memory.

**What is recorded.** Every `mesh/openmvs` step that runs is recorded with its drivers (depth
pixels, dense points, faces, picture pixels), the limit, the container's peak, its seconds and how
it ended. A finished pass holds the records in `mesh_dense_stats`; a failed attempt sends them with
the failure, and the server keeps them with the attempt (`attempts.detail`, schema 12).

## Alternatives considered

- **Any other node may try** (ADR-0019). An equal node repeats the failure.
- **Learn the constants online** from the records. One set and a few runs are too little to fit
  from; the records are what a later decision needs.
- **Keep `--rm` and read the events stream.** It needs a second process watching each run.
- **Treat every unexplained kill as memory.** An outside clean-up then ends a pass.

## Consequences

- `mesh/openmvs` is version 5 and `datasheet/full` 23. `mesh_dense_stats` is made by every pass.
- The server's database is schema 12: an older server build refuses it, and the copy made before
  the upgrade is what goes back.
- A machine where the count cannot be read (a Mac, cgroup version 1) reports a kill of a program
  without a container as not known, so a real memory kill there is retried until the attempts are
  spent.
- A kill that Docker does not mark as out of memory is retried on the same node in the same way.
- A tighter-plan result holds less detail than a first result, and is made again when asked again.
