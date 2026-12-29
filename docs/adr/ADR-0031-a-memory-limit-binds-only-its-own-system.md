# ADR-0031: A memory limit reached on one system does not bar a node of another

**Status:** Accepted
**Date:** 2026-12-29
**TA anchor:** [RC-TA §contracts/server-api](RC-TA.md#contractsserver-api)

## Context

This record amends [ADR-0020](ADR-0020-a-memory-failure-takes-evidence-and-a-roomier-node.md).

A Mac node was stopped on two camera solves at 25.0 and 25.1 GB against an allowance of 23.9 GB.
The same solves peak at 17 GB on a Linux node with the same 24 GB and the same threads. The server
refused the Linux node the task: no other node could run the step, which needed at least 29.8 GB.

A node measures a stage on a Mac by its physical footprint, which counts compressed and swapped
pages, and on Linux by its resident size. A limit reached by one measure says nothing of the other.

## Decision

After a kill, the two conditions of ADR-0020 (at least 1.25 times the limit the killed step ran
under, and more than the failed node's allowance) hold only for a node of the failed node's system
(`os` in what it says of its machine).

- A node of another system needs only the stage's own estimate, as for a first attempt. Its attempt
  counts as any other, and a second kill still ends the task.
- The server keeps the failed node's `os` with the attempt and with what it remembers of the failure.
  A record without one, and a candidate that says none, go by the allowance alone, as before.
- The node that was killed is treated as under ADR-0020.
- A refusal before start states the stage's own need, which holds on every system.
- The job's error says both needs: that of a node of the failed node's system, and the stage's own
  for one of another.

## Alternatives considered

- **One measure everywhere.** The resident size leaves out a Mac's compressed and swapped pages, so
  a stage there takes the machine down before its limit is reached. Linux has no footprint.
- **A factor between the two measures.** Two solves are too few to fit one, and it differs by stage.
- **Compare by processor or backend as well.** Nothing shows either changes the measure.

## Consequences

- A step that needs more than its allowance on both systems is now run on both before the task
  ends. Over two tasks of the same step it is at most four runs: a plain and a tighter one on each.
- No schema, protocol or stage version changes. A node has said its `os` since before this record.
- Not run on a node.
