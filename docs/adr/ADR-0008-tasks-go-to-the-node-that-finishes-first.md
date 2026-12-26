# ADR-0008: A task goes to the node that would finish it first

**Status:** Accepted.
**Date:** 2026-12-25
**TA anchor:** [RC-TA §contracts/server-api](RC-TA.md#which-node-runs-a-task)

## Context

Nodes pull work, and the first eligible node to ask gets the task. On 2026-12-25 a 448-photograph
`sfm/colmap` task went to a slow, loaded laptop because the fast node was busy for another 18
seconds; it ran 91.6 minutes there, lapsed, and ran again on the fast node in 26.6 minutes. The
owner asked for nodes to be scored and tasks placed by the score.

## Decision

Nodes still pull. A node that asks is told to leave a task to another when that one would finish it
clearly sooner.

- **Rate.** Per machine (its host name) and stage: the median of its last 8 finished runs, as
  seconds a unit after a fixed overhead. The unit is a photograph; for `sfm/colmap`, a photograph
  times the long side squared. A machine with no run of a stage is scaled from the others by its
  cores and, where the stage can use it, CUDA. With no run anywhere, the first to ask gets it.
- **Clearly sooner.** The other node's finish (when it is free plus its run) is earlier than the
  asker's by more than 15% and more than 60 s.
- **Bounded hold.** Only a node free within what is left of 30 s is waited for, and a task is held
  at most 30 s from the first time. An idle node not heard from for 10 s is not waited for. An
  idle node is not held for a second task that would have to wait behind the first.
- **Health.** A node whose attempt lapsed, ran out of memory or lacked a file or module has its
  predicted times doubled, the penalty falling to nothing over an hour. A later finished run
  clears it. No node is excluded.
- **Memory.** While a task waits that only one node can hold, that node leaves a smaller task to a
  node that is free in time.
- **Order.** Fair shares still decide whose task is next. A task a node is told to leave is passed
  over for that node only.
- Each attempt records why its node was given it. The setting is on by default;
  `recon server --no-scores` or `PUT /settings/scores` returns to first-asker.

## Alternatives considered

- **The server pushes tasks to the best node.** Rejected: nothing reaches into a node (RFC-0020).
- **Wait for the fastest node however long it takes.** Rejected: predictions are rough and a node
  can stop asking; an idle node would wait on a guess.
- **A declared score per node, from cores and GPU.** Rejected as the rule: it does not see load or
  the tool build. It is only the prior for a stage a machine has not run.
- **A mean or a weighted mean of past runs.** Rejected: one run on a loaded machine moves it far; a
  median of a few does not.
- **A margin of 20%.** Rejected: the case that led here is 18 to 21% by the rates measured
  around it.

## Consequences

- An asking node may get nothing for up to 30 s while a task waits.
- A node far slower than another still takes a large task when the fast one is busy beyond the
  hold: a pull model does not reserve work.
- The hold bounds one task's wait, not the end of a whole queue: a choice that is right when made
  can leave a later arrival worse off. In 200 simulated fleets the mean time to finish all work
  fell by 9%, and 43 of them ended more than 30 s later than with first-asker.
- The database is at schema 9: attempts and usage name the machine, usage the task's size.
