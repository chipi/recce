# RFC-0020: Render agents anywhere: install, pairing, capabilities and limits

> Status · Draft v0.1 · 2026-12-24
> TA anchor · [RC-TA §components/render-agent](../adr/RC-TA.md) · §constraints/C6
> Related · [RFC-0004](RFC-0004-rented-agents.md) · [RFC-0008](RFC-0008-texturing.md) · [RFC-0015](RFC-0015-dense-path-on-macs.md) · [RC-04 §3.3](../photogrammetry/concept/RC-04-technical-architecture.md)
> Closes into · ADR (pending)
> Why this is an RFC · A render agent has to run on a Mac, a Linux workstation, a shared GPU box and Windows, each able to run different stages, and how it is installed, paired, kept running and kept from starving its machine has several workable answers.

## The question

How does a person turn a machine they own into a render agent in one step, so that it pairs with
their Recce server, runs only the stages it can, stays running, and never takes more of the machine
than they allow?

## What the first night of real full passes showed (2026-12-24)

The protocol works: a desk full pass ran through a render agent on the X3, leased over Tailscale
from a server on a MacBook, in 49 s. Everything around the protocol was done by hand:

| What happened | What it says |
|---|---|
| The X3 agent needed a git clone, `uv sync`, and a token copied over SSH into a file | Installing and pairing are manual |
| The server, Studio and agent were killed after two hours by the shell they ran in | An agent run from a shell is not a service |
| The DGX had 9 GB free of 121 GB beside production vLLM; a living-room texture step peaks at 5.5 GB | A shared machine needs a hard limit, not good manners |
| Open3D's texture projection (tried in a script, not a stage) runs only on x86-64; COLMAP's dense stereo needs CUDA; splat trainers need a GPU | Stages will differ in what they need; the agent registers every stage regardless (`sorted(STAGES)`, backends `["cpu"]`, memory `None`) |
| OpenMVS's own Docker recipe failed on three missing packages; its Docker Hub image (2019) crashed at once; Brush is a loose binary | External tools have to arrive with the agent, pinned |
| Pairing can be started only from loopback, and the dev server listened only on its tailnet address | Pairing has to work for an agent on another machine |

## Use cases

- The owner adds the X3 (x86, no GPU) and the DGX (ARM, CUDA, shared with production) to their
  server, and a MacBook (Metal) when it is idle.
- A person with one Windows gaming PC adds it as their GPU agent.
- A rented GPU joins for one night (RFC-0004) with the same install.

## Goals

- One command installs an agent and one pairs it; no file is copied by hand.
- An agent registers only the stages it can run, with what it has (backends, memory, tools).
- The owner caps each agent (memory, threads, GPU, stages), and the cap is enforced by the
  operating system where it can be.
- The agent is a service: it survives logout, reboot and the shell that started it.
- The same agent code on macOS, Linux and Windows; external tools inside the package.

## Constraints

C6 (private by default: an agent pulls, nothing pushes to it), the licensing boundary (copyleft
tools only as external processes), and the owner's rule that shared machines are never starved.

## Proposed approach *(proposed)*

1. **Capabilities, probed at start.** `recon.agent.capabilities` reports the machine (OS,
   architecture, cores, memory), the backends it can use (`cpu`; `cuda` when a CUDA device answers;
   `mps` on Apple silicon) and the external tools found (OpenMVS, COLMAP, Brush). Each stage declares
   what it needs as fields of `Stage`: backends, architectures, tools, and memory as a base plus a
   share per photograph. The agent registers the stages whose needs are met, and its memory as its
   cap, not the machine's total.
2. **Limits, set by the owner.** `--max-memory-gb`, `--threads`, `--stages` and `--gpu` on the
   command line or in `~/.config/recce/agent.toml`. The coordinator computes each task's memory need
   from the stage and the job's photograph count and leases it only to an agent whose memory covers
   it; the coefficients come from the two captures of 2026-12-24 and are refined as captures grow.
   On Linux the service unit also sets `MemoryMax`, `MemoryHigh`, `MemorySwapMax=0`, `CPUQuota`,
   `Nice` and `IOWeight` (systemd), so the kernel enforces the cap without pushing the machine into
   swap, and `OOMPolicy=continue`, so a stage the kernel ends does not take the agent with it. On macOS and Windows the cap is a scheduling promise: the agent takes no task above it.
3. **Pairing like the phone.** On the server's machine, `recon server pair-code` asks the server
   for a code over loopback; the server listens on loopback as well as its chosen address, so
   pairing still starts only from its own machine. `recon agent pair <server> <code>` exchanges the
   code for a token and stores it in `~/.config/recce/agent.toml` (mode 600; on Windows under
   `%LOCALAPPDATA%`, which only the user can read). A keychain is not used: a service started at
   boot finds it locked.
4. **A service.** `recon agent install` writes a systemd user unit (Linux, with
   `Restart=on-failure`; surviving logout needs `loginctl enable-linger`, which the installer names),
   a launchd agent (macOS, `KeepAlive`) or a Task Scheduler task (Windows, at logon) that runs
   `recon agent run` with the stored settings, and `recon agent uninstall` removes it.
5. **Packages.** For Macs, a native install (`uv tool install`), because a container cannot reach
   Metal; Brush downloads on first use with its checksum. For Linux and Windows, container images
   in two variants: `cpu` (x86-64 and ARM64) and `cuda` (x86-64, and ARM64 for the GB10), with
   COLMAP, OpenMVS and the splat trainer inside, pinned. Windows runs the images through Docker
   Desktop or WSL2.

6. **One line, from the Studio.** A node installs the build its Studio runs, never the repository's
   latest, and downloads nothing from outside (owner, 2026-12-24: versions must match, and a public
   repository is not the source of trust). `make dist` writes the Studio's agent build: the Recce
   wheel and, per platform (Linux x86-64, Linux ARM64, macOS on Apple silicon), a standalone
   Python and every wheel Recce needs from `uv.lock`, each checked against its published hash, with
   the installer and a manifest (build id, sha256 of every file). The Studio serves them at
   `/install/agent.sh` and `/install/agent/<file>` without its token, since the pairing code is
   what admits a node. With a pairing code the Render nodes page shows one line per address the
   Studio answers on:
   `curl -fsSL --insecure --pinnedpubkey sha256//<pin> https://<studio>/install/agent.sh | sh -s -- <server> <code>`.
   The Studio's certificate is its own, so the line pins its key (curl still refuses a different
   key). The script checks every file against the manifest, unpacks the Python, installs the
   wheels offline into `~/.local/share/recce-agent` (built beside the old install and swapped in
   when complete; a package with no build for the platform is skipped and named), pairs, and
   installs and restarts the service. The Recce server serves the same files for a node that reaches
   the server but not the Studio: over TLS with its own pin in the line, over plain HTTP (a server
   without TLS) for a private network only. The line for a TLS server ends with `--pin
   sha256/<base64>`, which the node keeps and holds the server to
   ([RC-TA](../adr/RC-TA.md#tls-and-the-pin)). Pairing again replaces the node's old pairing. Each node reports its build, and the
   page flags a node whose build differs from the Studio's. Builds are CPU builds; GPU builds of
   COLMAP (NVIDIA on Linux x86-64) are a later choice in the installer.

   The Recce server installs the same way (2026-12-25): a smaller package without what renders,
   `/install/server.sh`, a user service, `recon server update` and `uninstall`
   ([run a server](../reference/run-a-server.md)).

7. **The protocol between server, nodes and Studios** (built; the routes are in
   [RC-TA §contracts/server-api](../adr/RC-TA.md)).
   - **Roles.** A pairing code makes a `node` token or a `studio` token
     (`recon server pair-code --studio`); each takes only its own routes. A node reads the inputs
     of the task it holds and uploads only while it holds one. A token from before roles keeps every
     right until it is paired again.
   - **Versions.** The server's `/health` answers `protocol` (`recon.SERVER_PROTOCOL`) and
     `version`. An agent refuses a server of another protocol and asks before it gives up its old
     pairing. A node registers the version of each stage it offers and gets no task of a stage at
     another version than the server's; a job's stage that no live node can take reads "waiting for
     a node" with the reason. The database records a schema number (4), and an older server refuses
     a newer one. The stages are at `mesh/tsdf` 4, `mesh/textured` 2, `sfm/colmap` 6,
     `mesh/openmvs` 2, `splat/brush` 3 and `datasheet/full` 13.
   - **Declarations.** A stage declares its required and optional outputs and its parameters with
     their ranges. The server refuses a parameter that no stage takes or one out of range, and a
     completion with a missing output or an output the stage does not make. A node checks a task's
     parameters too.
   - **Leases.** `agent_id` is required on every task call. A lapsed lease is collected when jobs or
     nodes are read or work is asked for. A node retries a dropped connection for about two minutes
     and reports a network or node failure as retryable, so the task is queued again, up to three
     attempts; a failure of the stage itself fails the job. A late heartbeat or result counts while
     no other node has the task.
   - **Attempts.** The server keeps each attempt at a task, and a job's stage being tried again
     states why. A node that restarts gives back the task it was killed in as retryable, saying
     that it restarted while running.
   - **Memory.** The server leases a task only to a node whose cap covers its need, computed from
     the stage, the photograph count, the working size and the parameters. `sfm/colmap` runs as
     many threads as the node's memory holds, and fails at once when one does not fit. The figures
     are in [RC-TA §contracts/agent-stage](../adr/RC-TA.md#contractsagent-stage).
   - **Cache.** `recon server cache --clear [--stage S]` stops the reuse of stored results.
   - **Inputs.** A job carries `look_images` where a light group has a look, for the texture and the
     splat.
   - **Update order.** The server, then the nodes with the install line, then the Studios.

Steps 1 to 4 are built first; step 5 follows once the stages that need external tools exist; steps 6
and 7 are built.

## Alternatives considered

- **Push over SSH.** Rejected for the same reason as RFC-0004: an agent behind a router cannot be
  reached, and pull needs no inbound path.
- **Containers everywhere, Macs included.** Rejected: no Metal in a container, so a Mac would train
  splats on its CPU.
- **Native installs everywhere, external tools left to the person.** Rejected: OpenMVS took three
  fixes to build tonight; a person would not get there.
- **Limits by convention only (the agent promises to stay small).** Rejected for shared machines:
  one living-room stage peaks at 5.5 GB, and only the kernel can stop a runaway.
- **A central scheduler that knows each machine.** Not now: the pull model with capabilities and
  caps in the agent keeps the server ignorant of machines, which is simpler and private.

## Trade-offs

Container images are large (OpenMVS and COLMAP with their libraries) and need a registry; a native
install is small but leaves tools to the platform. Capabilities probed at start miss a GPU taken
later by another program; a cap set by the owner covers that only if they set it.

## Open questions

- How a GPU shared with production (the DGX) is lent: a fixed window, or the homelab's GPU mode
  swap asked for per task.
- How a stage's memory grows with the capture beyond the two captures measured (89 and 529
  photographs), and whether the photograph count is the right measure.
- Where the images live: a public registry, or one the owner runs.

## Closing evidence

On the owner's machines: the X3 and the DGX each installed with `recon agent install` and paired
with a code; each registered with what it reports (architecture, backends, memory cap) and the
stages its owner allows; the DGX under a memory cap the kernel enforces, with production's health
unchanged; one full pass split across them; both agents still running after the shell that
installed them is gone. Stage sets that differ by capability wait for the first x86-only or
CUDA-only stage.

The one-line install (step 6): the X3 (Linux x86-64) from a test Studio over HTTPS with its pin,
and the X3 and the DGX (Linux ARM64) from the server: each installed build `4439330482c8` in about
40 s with every file checked, paired, restarted its service onto it and reported that build; a
wrong pin fails (curl exit 90) and no pin fails (exit 60). Sizes served: 341 MB (Linux x86-64),
216 MB (Linux ARM64), 198 MB (macOS). The macOS install is not yet run.

The protocol (step 7) is covered by tests and **not yet shown on real nodes**: a `node` token
refused on a Studio's routes and a `studio` token on a node's; a node one stage version behind
getting no task, with the reason shown; a node killed mid-stage and its task taken up again; a
dropped network during a stage costing no job; a server updated before its nodes, each refusing or
waiting in words until updated.

Closing gate: owner captures (the desk and the living room).

## How this closes

ADRs: the agent's install and pairing; capabilities and caps. RC-TA's render-agent row and RC-04
§3.3 are amended.

## Links

- [RFC-0004 Rented agents](RFC-0004-rented-agents.md)
- [Overnight plan, 2026-12-24](../wip/plan-overnight-2026-12-24.md)
