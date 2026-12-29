# ADR-0029: A late heartbeat does not cost a node its task

**Status:** Accepted.
**Date:** 2026-12-29
**TA anchor:** [RC-TA §contracts/server-api](RC-TA.md#contractsserver-api)

## Context

A lease lasts 60 s and a node sends a heartbeat every 20 s. A node had solved cameras for 83
minutes when the server recorded its attempt as `stopped answering` and gave the task to another
node 4 s later. 3 s after that the first node logged that its lease was lost, stopped, and
discarded its result. The node was alive the whole time, under a load of 30 to 40 on 32 cores, and
logged no failed heartbeat. The other node cannot finish such a solve, so the pass was lost.

**What stalled is not known.** Reading the code gives two candidates, neither confirmed:

- The heartbeat thread measured the node's disk folder before it sent, under a lock. It also ran
  the owner's commands.
- The heartbeat shared one HTTP client, its connection pool and its timeouts (120 s to read), with
  polls and uploads, so one stalled request could outlast the lease with no line logged.

An answer other than `200` or `409` was not logged either, and a node's next try was 20 s later.

## Decision

**The node's heartbeat depends on nothing slow.**

- Its thread only says "alive", on an HTTP client of its own. A request gives up after a sixth of
  the lease (10 s), and a failed one is tried again after a sixtieth of it (1 s) while the lease
  has time.
- A second thread measures the disk and runs the owner's commands. A heartbeat carries the last
  finished measurement.
- A heartbeat that fails, takes more than 5 s (`SLOW_BEAT_S`) or starts that much late is logged
  with how long.

**The server keeps a lapsed task for its holder for a while.**

- For a tenth of what the attempt had run beyond 10 minutes, at most 5 minutes, counted from when
  the lapse is collected, no other node is given the task. An attempt of up to 10 minutes moves on
  at once, as before; from 60 minutes on the wait is 5 minutes. These are choices, not
  measurements.
- A heartbeat in that time takes the task back. It is the same attempt: none is spent, and the
  attempt records how long the node was silent ("x3 stopped answering for 72 s, then went on").
- The wait ends early when the holder gives the task back or is unpaired. The holder itself, asking
  for work, is not kept from it by this rule.
- Once another node has the task, nothing changes: the first node's next call is `409`.

No table, route or message changes, so a node and a server of different builds work together.

## Alternatives considered

- **A longer lease.** It delays every dead node's task by as much, short ones included, and a
  stall longer than the new lease still loses hours of work.
- **Take the task back from the second node** when the first beats again and the second has run
  much less. It covers a silence of any length, but two nodes then work at one task, the server has
  to judge which work to drop, and the second node's attempt and results need rules of their own.
  It remains open should silences longer than the wait be seen.
- **Let both finish and take the first result.** Two nodes hold one lease, and the server stores a
  result from a node it took the task from.
- **Only mend the node.** A starved or suspended machine can miss beats whatever its code does, and
  a node of an older build stays as it is.

## Consequences

- A node that dies in a long task leaves it idle for up to 5 minutes more than before. The job says
  what it waits for.
- A silence longer than the lease and the wait together still loses the attempt.
- A wait already running is not extended by time the server is down: it ends by the clock, and only
  the leases still held start again after a restart. The run time that sets a wait's length does
  count that time.
- A node of an older build gains the server's wait and keeps its old heartbeat.
- A request's timeout bounds each step of it, not its sum, so a server that trickles its answer can
  still hold a heartbeat for longer.
- The node opens one more connection to the server while a task runs.
- A node gives its task up when the server has answered 401, 403 or 404 at least ten times in a row
  and for two leases. Any other answer, or none, starts the count again.
- Not run on a node: the stall that caused this has not been reproduced.
