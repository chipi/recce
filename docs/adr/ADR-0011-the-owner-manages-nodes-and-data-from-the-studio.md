# ADR-0011: The owner manages nodes and the server's data from the Studio

**Status:** Accepted.
**Date:** 2026-12-26
**TA anchor:** [RC-TA §contracts/server-api](RC-TA.md#contractsserver-api)

## Context

The owner wants to clear, reset and limit a render node, and to delete what a server holds, from
the Studio. A node only calls out to its server
([RFC-0020](../rfc/RFC-0020-render-agents-anywhere.md)), so nothing can be sent to it.

## Decision

- **A node takes a fixed set of commands:** `clear_cache`, `reset` and `set_limits`, in the answer
  to its own poll. They carry no path, and a node deletes only inside its data folder. There is no
  remote restart and no remote code execution. A node on a build without the feature is sent none
  ([housekeeping on a node](RC-TA.md#housekeeping-on-a-node)).
- **A node reports what it holds** with its regular polls.
- **Deleting from the Studio removes the server's copy,** never the project in the catalog. A
  member deletes its own data, and the server's owner can also delete a member's. Job and upload
  rows go before their files; a share is taken out of service before its row goes. A blob another
  job or member still names stays. Removals are logged
  ([what a server holds](RC-TA.md#what-a-server-holds-and-how-it-is-removed)).
- **Retention on a node and for late results is set within bounds.** A node keeps a result it could
  not hand in for 1 to 336 hours, and the server takes a late one for as long as its own setting
  says, in the same bounds. Both are 24 hours by default, up from 12. A node's cache is bounded by
  size (20 GB by default) and, optionally, by age (1 to 90 days; none by default).
- **Memory and thread limits are not changed remotely.** They are set when the node is installed,
  and a Linux node's service unit enforces them.
- **A job carries its project's id and name,** and the server stores them, so that what it holds is
  shown by name. The API tells them to the job's member alone, not to the server's owner looking at
  another member's jobs. Whoever can read the server's disk reads them. They stay until the job is
  deleted.

## Alternatives considered

- **The server calls the node.** Rejected: a node behind a router cannot be reached, and pull needs
  no inbound path (RFC-0020, [RC-04 §3.3](../photogrammetry/concept/RC-04-technical-architecture.md)).
- **A free-form command or a remote shell.** Rejected: it is remote code execution on every paired
  machine for whoever holds the owner's token.
- **Delete finished jobs after some days.** Not decided; it is the owner's to decide. Deleting by
  age exists as an action a person takes, not a timer.
- **Keep project names off the server and match by id in the Studio.** Rejected: a job whose
  project no catalog of this Studio has would have no name. The Studio uses its own name for a
  project it has, and the server's only for one it has not. The cost is names in the server's
  database.

## Consequences

- A command waits for the node's next poll. One not fetched in 7 days ends as not run.
- A node's limits and a server's late-result window are set apart. A node that keeps results longer
  than the server takes them is told so in the Studio.
- A node on an older build is managed on its own machine until it is updated.
