# ADR-0043: The Studio runs a server and a render node of its own

**Status:** Accepted
**Date:** 2026-12-30
**TA anchor:** [RC-TA §contracts/local-compute](RC-TA.md#contractslocal-compute)

## Context

The app of 0.2 is one thing to install, and a person's computer makes the models by itself. A full
pass needs a Recce server and a node; alone, the Studio imports, previews and exports.

## Decision

**Three processes, one owner.** With `recon studio --local-compute` the Studio's service starts
`recon server` on loopback with TLS and `recon agent run`, and watches both. Without the flag
nothing changes. The desktop shell still has one child.

**Linked by the pairing routes there are.** The Studio reads that server's owner key, asks for a
code, and exchanges it as any Studio and node do. No route is new without a login, and no secret is
on a command line or in a log. A token the server refuses at a start is paired again.

**They live and die with the Studio.** Each child ends when the pipe from the Studio closes, so a
crash or a `SIGKILL` leaves nothing. The server waits for the node before it stops, so that a task
in hand is given back and spends no attempt. A stop goes in the same order.

**Started again, then given up.** A child that ends by itself is started again, at most three times
in five minutes. Then the Studio says why and goes on without it. "Try again" starts over.

**What a computer has is left alone.**

| Found | What happens |
|---|---|
| Another server linked | Nothing is added. The person can ask for this computer too, and the other stays the default |
| A node installed (its settings file exists) | No second node: two would each take the whole allowance. Nothing is linked |
| A server installed | Untouched: the local one has its own folder and port |
| The local link removed | Not made again unless asked |
| The home used by `recon studio` without the flag | The link is shown as "This computer (runs with the Recce app)", not reachable |

**Its own folders.** `<home>/local/` holds `server/`, `node/`, `agent.toml`, `link.json` (the
port, the link's id) and the logs; the node takes programs from `<home>/tools/`. The port is in
20000 to 29999 and kept; one that is taken moves the link, and the old address still finds it.

**The local server takes no other computer.** It listens on loopback only.

## Disk

A project of 100 photographs of 10 MB is about 1 GB in its catalog. Originals never travel: the
server gets working copies, keeps them and what the stages make, and the node caches the same.
Each of the two is of the order of 1 GB for such a project (an estimate, not measured).

| Held | Cleared by |
|---|---|
| The server's store | The person: a finished job or a project's data, deleted from the server (ADR-0011). Nothing goes by itself |
| The node's downloaded inputs | 5 GB, least recently used first, and 7 days unused |
| Kept steps and matching databases | 72 h and 168 h, 20 GB each (ADR-0023, ADR-0025), and earlier when a task needs the room |

The node's cache is only a second copy of what the server next to it holds, so it is small: room
for a few such projects. The server's store is not cleared by a rule, since a result there may be
the only one a late or failed fetch can still get.

## Alternatives considered

- **The Studio runs the stages itself.** A second full-pass path, with its own retry, resume,
  memory rules and progress; adding a computer later would be rework. Its one gain is disk.
- **Install the server and node as services.** They would run a Python inside the app bundle,
  outlive the app, and need a question and an update of their own.
- **The shell supervises three children.** It is JavaScript with no test on the engine's side, and
  a checkout could not run the same thing.
- **A secret passed to the node on the command line or in its environment.** It would be readable
  by other users or inherited by stage processes. It is in a file of mode 600.

## Consequences

- A pass runs only while the app runs; quitting asks, naming it (`local_pass`).
- The photographs' working copies and the results are held two or three times on the system disk.
- Kept steps and matching databases can reach 40 GB after failures, on a laptop too.
- A share made on the local server is a loopback address: it opens on that computer only.
- A link removed while the app runs stops the pair at the next start, not at once.
- Not on Windows yet.
