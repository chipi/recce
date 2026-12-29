# ADR-0032: The server's database has a write-ahead log

**Status:** Accepted
**Date:** 2026-12-29
**TA anchor:** [RC-TA §contracts/server-api](RC-TA.md#contractsserver-api)

## Context

The server saved with SQLite's default, a rollback journal: each save waits for the disk several
times, and a reader waits for the save. A node's heartbeat, sent every few seconds, is a save.

On 2026-12-29 other programs on the server's machine wrote heavily, and a synced write of 1 MB took
7 to 13 seconds. Heartbeats of a node at work timed out after 10 seconds for 17 minutes. Its task
was not lost, because the server waits for a late node (ADR-0029).

On that disk, calmer, one small save took 67 ms in the median and 2.8 s at most; with a write-ahead
log and `synchronous=normal`, 0.01 ms.

## Decision

The server's database uses a write-ahead log and `synchronous=normal`, as a project's catalog does.
A database of an older build is switched when the server starts. Where another program is reading it
at that moment, the server runs without the log and switches at a later start.

## Alternatives considered

- **Keep the journal and lengthen the node's timeout.** The server would still answer nobody while
  the disk is busy.
- **Heartbeats in memory only.** A restarted server would not know which nodes are alive, and every
  other save would still wait.
- **A write-ahead log with `synchronous=full`.** Each save still waits for the disk once.

## Consequences

- A power cut or a crash of the machine can lose the last saves, up to the last checkpoint: a job
  just posted, a node just paired, a task just finished, which is then done again. The database
  stays whole. A crash of the server alone loses nothing.
- Two files stand beside `server.sqlite` while the server runs: `server.sqlite-wal` and
  `server.sqlite-shm`. A copy made by hand needs all three; `recon server backup` takes care of it.
  Before a copy is put back, both are removed: a log left there undoes the copy without a word.
- An older build opens such a database.
- What a power cut must not bring back is saved to the disk for certain: an ended login, an unpaired
  or paused node, a removed member, a withdrawn or used invitation, a spent pairing code. Such a save
  takes all saves before it along.
- Uploaded files are not synced, now as before: after a power cut a file the database names can be
  damaged. `recon server scrub` finds it, and the next job uploads it again.
