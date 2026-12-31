# ADR-0045: The only computer that can do the work does it on battery

**Status:** Accepted
**Date:** 2026-12-31
**TA anchor:** [RC-TA §contracts/server-api](RC-TA.md#contractsserver-api)

Adds to [ADR-0039](ADR-0039-a-render-node-fits-the-laptop-it-is-on.md) and supersedes part of it: a
node on battery no longer always rests, and it holds off idle sleep on battery for such a task.

## Context

A node rests on battery and is given no work (ADR-0039). With the app of 0.2 the person's laptop is
often the only computer there is: a pass then does not start until somebody finds the charger. The
owner decides that such a laptop does the work on battery too, and says so briefly. The app's node
also keeps up to 40 GB of steps and matching databases on the person's own system disk.

## Decision

**The server decides**, since only it knows the other nodes. A node that rests only for its
battery, at 40% or more and with memory enough, adds `battery_if_alone` to its ask. The server
gives it a task only when no other paired node that is live, not paused and not resting can run it,
and answers `on_battery`; the node keeps that task. Under 40% the field is not sent, so a task is
not taken and handed back in turns. A running task is handed back below 40% as before.

**It stays awake for such a task**, by the same block as on mains. A heartbeat says whether the
node is on battery; where no other node could run the task, the answer says `on_battery` and the
node holds off idle sleep for the rest of it. That covers a task started on mains. A closed lid may
still put the machine to sleep.

**A task stays where it is** when another node becomes free, and nothing changes when mains returns.

**It is said** in a job's stage as `condition`, beside the `reason` that names the node, while the
job is queued or running:

| `condition` | When |
|---|---|
| `Working on battery` | The running task's node says it is on battery |
| `Waiting for power` | Every node that could run it rests, one or more on battery |
| `Waiting: this computer is short of memory` | The one node that could run it rests for memory |

**The setting is `battery_when_alone`** (`--no-battery-when-alone`), on by default: a person who
asks for a model and has one computer expects it to be made, and the 40% floor bounds what it
costs. Off, the node rests on battery as ADR-0039 says. `on_battery` still means any work at any
charge.

**What the app's node keeps fits the disk.** `resume_max_gb`, `matching_max_gb` and `keep_free_gb`
are settings of a node, by default the 20, 20 and 1 GB it had. When the app first writes its
node's settings it takes a tenth of the free disk, at most 5 GB, for each of the first two, and
leaves 5 GB free: the two then take a fifth of the free room at most, and the server's own 2 GB
reserve keeps room beside it. These are choices, not measurements. A task that does not fit beside
what is left free clears the cache, what failed tasks left and the steps and databases it cannot
use, and is refused if that is not enough. Results not yet handed in stay.

**A fetched program's version is part of its stage's.** A test holds the versions in
`tools/downloads.json` to the versions of `mesh/openmvs` and `splat/brush`.

## Alternatives considered

- **Start the app's node with `--on-battery`.** It uses the battery while another computer could do
  the work, and at any charge.
- **The node decides.** It does not know whether another node is there.
- **Move the task when another node is free, or mains returns elsewhere.** Its finished steps are
  on the node that has it.
- **Clear only the steps of tasks that are not waiting.** A node does not know which tasks wait;
  kept steps only save time.

## Consequences

- An older server ignores the new fields: a new node rests on battery there. An older node sends
  none: a new server gives it nothing on battery.
- Another node counts while it is heard from: one that went to sleep keeps the work from the
  laptop for up to 3 minutes.
- A node that is busy and not resting counts, however long its task takes.
- A task started on mains and unplugged is held awake from the next heartbeat, up to 20 s later.
- A matching database or a step folder over its smaller cap is not kept: a retry does that work
  again.
- What failed tasks leave for diagnosis (2 GB, the newest up to 8 GB) keeps its figures.
- The app's limits are not chosen again when the disk fills later; a task that needs the room
  clears them.
- Not run on a laptop on battery: power, memory and time are stand-ins in the tests.
