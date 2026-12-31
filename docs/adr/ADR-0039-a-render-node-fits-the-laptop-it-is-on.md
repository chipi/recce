# ADR-0039: A render node fits the laptop it is on

**Status:** Accepted; the rest on battery and the sleep block are partly superseded by [ADR-0045](ADR-0045-the-only-computer-works-on-battery.md)
**Date:** 2026-12-30
**TA anchor:** [RC-TA §contracts/server-api](RC-TA.md#contractsserver-api)

## Context

A node is often somebody's laptop, and its owner sets nothing. It took the whole memory and every
core, ran at a Mac's normal priority, took work on battery and could fall asleep in a solve of
hours. The owner asks for a node that works on any laptop in any condition.

## Decision

**Defaults, only where the owner set nothing.** A value in `agent.toml`, on the command line or in
`RECCE_THREADS` wins. Nothing is written back to `agent.toml`.

| Machine | Memory | Threads |
|---|---|---|
| With a battery | half | half its cores |
| Without one, or not known | all but the larger of 2 GB and 10% (never under half) | all |

The log and the machine report (`machine.defaults`) say which limits are defaults.

**The person's programs come first.** On Linux the unit keeps `Nice=15`. The launchd agent has
`Nice` 10 and stays `ProcessType` `Standard`, since `Background` starves a solve; the stage's
processes inherit it. On Windows the stage starts below normal priority.

**A node rests** and takes no new work:

- on battery and for a minute after it, unless `on_battery = true` (`--on-battery`);
- on a machine with a battery, while the memory free is under 15% of the machine's, at most 4 GB, until it is back over 25%, at
  most 6 GB. Free is `MemAvailable` on Linux, `kern.memorystatus_level` on macOS and the available
  physical memory on Windows.

**A running task on battery** goes on down to 40% charge. Below that it is handed back as a stopped
service hands it back: no attempt is spent and another node may take it. The dense mesh's finished
steps are kept on the node that made them (ADR-0023); another node starts the stage over.

**No sleep from idleness** while a task runs on mains power: `caffeinate -i -w <agent>` on macOS,
`systemd-inhibit --what=idle` on Linux where it is there. The screen may still go dark. Nothing is
held on battery.

**It is said.** A resting node goes on asking and sends `"resting"` with the reason. The server
gives it no task, counts it live and names it in a waiting job's `reason`. Commands reach it.

**A closed lid** may still put the machine to sleep. The task and the node's clock stop, the server's do not, so the lease lapses after 60 s. The server waits up to 5 minutes for the holder
(ADR-0029) and then gives the task to whoever asks. A node that wakes and beats first goes on as
the same attempt; one that wakes later is answered `409` and stops.

## What the defaults leave a laptop

The memory a node with a battery gives, and the largest set of photographs of 4000 px long side
whose stated need fits it, from `recon.stages.memory` on 2026-12-30. Sizes are what a laptop is
sold with (16 GB is 17.2 × 10^9 bytes); Linux and Windows report a little less.

| Laptop | Gives | Camera solve | Guided matching | Textured mesh | Dense mesh, reduced (full size) | Splat (GPU) |
|---|---|---|---|---|---|---|
| 8 GB | 4.3 GB | 225 | no | 52 | **none** | 6 |
| 16 GB | 8.6 GB | 591 | **no** | 121 | 53 (25) | 102 |
| 24 GB | 12.9 GB | 956 | yes | 190 | 81 (39) | 197 |
| 32 GB | 17.2 GB | 1,322 | yes | 259 | 111 (53) | 293 |
| 48 GB | 25.8 GB | 2,053 | yes | 396 | 175 (80) | 484 |
| 64 GB | 34.4 GB | 2,784 | yes | 534 | 240 (107) | 675 |

Surface from depth and the datasheet fit every row. Cores (4 to 16) change the time, not what
runs. Photographs of 6000 px roughly halve the textured and dense columns.

**An 8 GB laptop on defaults cannot make a dense mesh at all** (it needs at least 4.7 GB), cannot
match guided (8.9 GB, nor can a 16 GB one), and is of no use for a splat. Its owner can raise the
limit (`--max-memory-gb`) or pair a second node.

The dense mesh's coefficients come from one set of photographs, and the splat's and the textured
mesh's are not measured at other sizes: the table is an estimate, not a run. On Linux a stage is
stopped at 85% of the allowance less the agent's own memory, so a set at the edge of a row may not
finish there.

## Alternatives considered

- **Write the defaults into `agent.toml`.** A default could not be told from the owner's choice.
- **Pause the running stage on battery** instead of handing it back. It holds the memory and the
  lease for as long as the charger is away.
- **`ProcessType` `Background` on macOS.** It starved a solve.
- **A state `resting` beside idle and busy.** An older Studio has no word for it. The node stays
  `idle` and carries `resting`.
- **Block sleep, not idleness.** It would refuse the person's own "Suspend".

## Consequences

- **Older builds work.** An older node sends nothing about resting. An older server does not list
  the `resting` feature: a new node does not ask it while it rests, shows there as offline after 3
  minutes, and looks at its health once a minute.
- A node with set limits keeps them, but rests too. A laptop with one of the two limits set gets
  the default for the other. A node without limits gives less after its update.
- The plist's `Nice` reaches a Mac node when the install line is run again. Containers (OpenMVS
  through Docker) are not lowered in priority.
- Without a battery there is no rest for memory: a model server holds its for good.
- An agent run with `--server` and `--token` alone has neither defaults nor rest.
- Not run on a laptop: unplugging, a closed lid, sleep holding and resting are tested with stand-ins.
