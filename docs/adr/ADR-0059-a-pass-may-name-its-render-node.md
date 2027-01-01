# ADR-0059: A pass may name its render node

**Status:** Accepted.
**Date:** 2027-01-01
**TA anchor:** [RC-TA §contracts/server-api](RC-TA.md#a-job-that-names-a-node)

## Context

The server gives each task to a node ([ADR-0008](ADR-0008-tasks-go-to-the-node-that-finishes-first.md)).
The owner decided on 2027-01-01 that which machine does a job is the user's matter.

## Decision

Where a person confirms a pass, **Runs on** is **Automatic** or one render node. This changes
ADR-0008 for a job that names a node: its tasks are not scored between nodes.

- **One node, per job.** No per-stage choice and no priority. Fair shares, memory, members' file
  rules and workflow targets hold as before; the name only narrows who may take a task.
- **Keyed on what stays.** The node's own id (`machine.node_id`), which a re-pairing and an update
  keep; an older node has its host name, else its name, and what names it so moves to its id when
  it first says one. The pairing id changes, so it is not used. A node reports its own identity,
  so it could claim another's: the same trust as its name today.
- **Decided when the job is made.** The stages the node can run are its own. A stage it cannot run
  (not offered, another version, no backend, too little memory) goes as Automatic does, and the
  stage says so. The Studio says this before the person confirms.
- **Waiting.** A paused, resting, offline, removed or busy node is waited for. The job says what
  for, and offers **Continue on Automatic**, for busy too: a person may not want to wait for a
  long job.
- **Found out later.** A task that ran out of memory there with no room to try again, or whose stage
  failed in a way that may be the machine's, goes to another node where one can take it, and says so.
- **Remembered** as a setting of the project, and used by every way a pass starts unless the
  request says otherwise, a retry too. A node that is no longer there is said once, and the pass
  runs on Automatic.
- **Members** may name only a node that takes their work.
- **Older server.** The Studio asks for the `job_node` feature: an explicit choice is refused in
  words, a remembered one runs on Automatic and says so.

## Alternatives considered

- **A workflow's per-stage node names (`targets`).** They exist, wait silently for a node that is
  away, and are an expert's setting by step. Kept as they are.
- **Fall back to Automatic when the node is away.** Rejected: it does what the person did not ask.
- **Refuse a node that cannot run every stage.** Rejected: one missing tool would rule a node out
  for the nine tenths it can do.
- **Key on the node's name.** Rejected: names repeat and change.

## Consequences

- A named node that is slower or smaller is still used; a dense mesh there may be reduced where
  another node has the room for the full size.
- A node whose settings are deleted gets a new id and counts as another node.
- A stage taken from an earlier pass's stored result runs nowhere.
- The database is at schema 13 (`tasks.named`). To go back: stop the server, copy
  `server.sqlite.before-schema13-<date>` over `server.sqlite`, remove `server.sqlite-wal` and
  `server.sqlite-shm`, then install the older build. What was done since that copy is not in it.
