# RFC-0027: Rented render nodes: pools, budgets and how a machine is started

> Status · Draft v0.2 · 2026-12-28 · revised after an independent review
> TA anchor · [RC-TA §components/render-agent](../adr/RC-TA.md) · §stack/rental · §constraints/C6
> Related · [RFC-0004](RFC-0004-rented-agents.md) · [RFC-0005](RFC-0005-when-renting-pays.md) · [RFC-0020](RFC-0020-render-agents-anywhere.md) · [RFC-0021](RFC-0021-shared-render-capacity.md) · [RFC-0028](RFC-0028-the-pass-as-a-graph-of-small-tasks.md) · [ADR-0020](../adr/ADR-0020-a-memory-failure-takes-evidence-and-a-roomier-node.md) · [run a server](../reference/run-a-server.md) · [GPU rental spec](../reference/gpu-rental-p7.md) · [v2 plan](../wip/v2-plan-2026-12-26.md#notes-from-the-owner-on-2026-12-28-recorded-as-backlog)
> Closes into · ADR (pending)
> Why this is an RFC · It decides where keys are kept, how money is spent and what data leaves the house; it adds a dependency and an external program; and it changes what a node is, from a machine the person keeps to one that is thrown away.

## The question

Today a render node is a machine the person has, paired by hand with one line. How do nodes on
rented machines work?

- Cloud accounts (AWS, Azure, Google and others), with the person's own credentials and
  infrastructure-as-code recipes.
- GPU machines rented by the hour from rental services, Higgsfield among them.
- What is the easiest and most standard way to reach the providers, does a wrapper library exist,
  and what is the least code that gets one node up, installed, connected and used?

**The key property: a node only connects out over HTTPS. It needs no inbound port**
([RC-04 §3.3](../photogrammetry/concept/RC-04-technical-architecture.md)). So provisioning is:
start a stock Linux machine with one boot line. No SSH, no firewall rule on the node.

The other side of that property: the rented machine must reach the home side. It takes its build and
its work from the Recce server. A server behind a home router is not reachable from a cloud without a
route (section C).

### What this takes over from earlier RFCs

| Earlier text | This RFC |
|---|---|
| [RFC-0004](RFC-0004-rented-agents.md): OpenTofu is chosen; which provider comes first | Keeps OpenTofu for breadth; proposes one direct adapter as the first proof, before it |
| RFC-0004: the pairing key is single use and expires with the job | Proposes how (section C) and how the login ends (section D) |
| RFC-0004: how a rented agent reaches a server at home | Stays in RFC-0004. This RFC depends on the answer |
| [RFC-0005](RFC-0005-when-renting-pays.md): when renting pays | Unchanged. Section E records the cost that RFC-0005 needs |
| §constraints/C6: renting a GPU needs a human's go each time | Kept. A queue that starts machines by itself changes C6 (open question) |

## What exists (2026-12-28)

The code is described as of this date.

| What | Where | Today |
|---|---|---|
| Pairing | Render nodes page, `recon agent pair` | By hand: one line with a one-time code |
| Installer | `scripts/install-agent.sh`. The server serves it and the agent build at `/install/agent.sh` and `/install/agent/` where it holds a build (`add_routes` in `service/install.py`, called in `server/app.py`); a Studio serves the same routes. That a server installed by the server installer holds a build is not verified | Linux x86-64 and ARM64, macOS on Apple silicon. Fetches a standalone Python and every wheel, checked by hash, then pairs and installs a service |
| Node download | [Run a server](../reference/run-a-server.md) | 219 to 365 MB |
| Needs | the same page | Linux with glibc 2.34 or newer, `curl`, `tar`; no root |
| Service | `recon agent install` | A systemd user unit, or launchd on a Mac |
| Pairing code | `server/config.py`, `server/members.py` | One code in force at a time (plus one stored by `recon server pair-code`), single use, 300 s (`pairing_ttl_s`); the installer reserves it, which keeps it up to one hour from when it was made (`RESERVED_S`) |
| A node's login | [RC-TA](../adr/RC-TA.md), contract 3 | A token that lasts until the node is unpaired |
| Node limits | [RFC-0020](RFC-0020-render-agents-anywhere.md) | Memory, threads, GPU, stages, cache size and age; drain before an update |
| A lost node | `_reap` in `server/coordinator.py` | Its 60 s lease lapses and the task is offered again. The lapse spends one of 3 attempts (`max_attempts`), and the last one fails the task |
| Tool probe | `probe` in `agent/capabilities.py`, `agent/__main__.py` | Once, when the agent starts. Checking again is being built (ADR-0023) |
| Placement | `lease` in the coordinator | Blind to price. A job can name its nodes (`targets`, by node name) |
| Node history and "marked down" | `machine_of` in `server/scores.py` | Keyed by an id the node keeps in its settings, else its host name or its node name |
| Dense mesh tool | `mesh/openmvs` | OpenMVS (AGPL) as an external process: programs on `PATH`, or a Docker image on the node |
| `stays_home` | `project.json` | Written; no placement rule reads it (§constraints/C6) |
| Render nodes page for owned nodes | Studio | Built: the pipeline picture, the attention list, the table with sorting and filtering, one node's detail ([RC-IA](../uxs/RC-IA.md)) |
| The setting "Rented render nodes" | `service/studio_settings.py` | Built, off by default. On, the page shows one pool, the paired nodes; no cloud account or rental service is built |

A node needs: Linux x86-64 or ARM64, memory and disk for its stages, optionally an NVIDIA GPU, and
Docker (or the programs on `PATH`) for the dense mesh.

**The tool's recipe is in the repository; a machine has no place to get the image.**

- `infra/openmvs/Dockerfile`, built by `scripts/build-openmvs-image.sh`, pins the source commit.
- The image is 30.6 GB as built, because it keeps the build tree (measured on a node, 2026-12-28).
- The build takes about 35 minutes on 24 cores.

A machine that is thrown away after each use can neither wait for that build nor copy the image from
one particular machine. Section H gives the routes.

## Evidence

**Nothing was rented, no create call was made, no snippet was run and no time was measured.** What
follows is reading of provider pages and specifications on 2026-12-28.

- **(s)**: from a search-result summary of the cited page. The page was not read in full. Check it
  before relying on it.
- **nv**: not verified.

### GPU rental services

| Service | Rents | Boot script | API and tools | Billing | Docker inside | Budget or deadline | From search summaries or nv |
|---|---|---|---|---|---|---|---|
| RunPod | container pod | container start command | REST v2, Python, `runpodctl`, Terraform | per second | no | `stopAt`; prepaid, stops at $0 | `stopAt` detail (s); CLI nv |
| Vast.ai | container on third-party hosts; VM in beta | `onstart` (4048 characters) | REST, `vastai` | per second; disk bills until destroyed | no in containers (s); yes in the VM beta | prepaid; scoped keys (s) | state and delete calls (s) |
| Lambda | VM | cloud-init `user_data` | REST | one-minute steps | yes, preinstalled (s) | none found; no cost endpoint | boot "several minutes" (s) |
| DigitalOcean GPU Droplets | VM | `user_data` | REST, `pydo`, `doctl`, Terraform | per second, 60 s minimum | installable (VM) | billing APIs; no cap found | get and delete paths nv |
| Hyperstack | VM | cloud-init `user_data` | REST | nv | yes | prepaid, removes after a grace period (s) | SDKs alpha |
| Crusoe | VM | `startup_script` | REST (signed requests), CLI, Terraform | per second | installable, nv | budget alerts only | stopped disk billing (s) |
| Scaleway | VM | cloud-init | REST, `scw`, Terraform | per minute (s) | GPU image has Docker (s) | billing alerts | price endpoint nv |
| OVHcloud | VM | `userData` | REST, `python-ovh`, Terraform | per second (s) | installable, nv | nv | authentication nv |
| Verda | VM | startup script | REST, Python, CLI, Terraform | 10-minute steps, prepaid (s) | nv | prepaid (s) | billing (s) |
| Nebius | VM | cloud-init | CLI, Terraform | per second (s) | nv | nv | (s) |
| Modal | sandbox or function | SDK runs any command | Python, JS, Go SDK | per second | not with a GPU | workspace budget, spend limit, `timeout` | preemption (s) |
| Paperspace (legacy) | VM | `startupScriptId` | REST, `pspace` | nv | nv | auto-shutdown (s) | (s) |
| Hetzner GPU | dedicated server | installimage, nv | ordering webservice | hour, rounded up, plus setup fee (s) | yes | none found | (s) |
| CoreWeave | Kubernetes node pools | pod spec | Kubernetes API | nv | n/a | quotas (s) | (s) |
| FluidStack | VM | `userData` (s) | REST (s) | nv | nv | nv | all (s); docs behind a login |
| Shadeform (broker over many clouds) | VM | template start-up script (s) | REST | nv | nv | `auto_delete` by date or spend (s) | (s) |
| TensorDock | closed: the site says it is now Lightning AI | | | | | | |
| Higgsfield | GPU box | none documented | MCP with a browser login | per second, no minimum | nv | idle auto-pause, price ceiling | see below |

Sources:
[RunPod spec](https://api.runpod.io/v2/openapi.json) ·
[RunPod overview](https://docs.runpod.io/pods/overview) ·
[RunPod pricing](https://docs.runpod.io/pods/pricing) ·
[RunPod lifecycle](https://docs.runpod.io/pods/pod-lifecycle) (s) ·
[Vast create](https://docs.vast.ai/api-reference/instances/create-instance) ·
[Vast billing](https://docs.vast.ai/guides/reference/billing) ·
[Vast VMs](https://docs.vast.ai/linux-virtual-machines) ·
[Lambda spec](https://cloud.lambda.ai/api/v1/openapi.json) ·
[Lambda billing](https://docs.lambda.com/public-cloud/billing/) ·
[DigitalOcean create](https://docs.digitalocean.com/products/droplets/how-to/gpu/create/) ·
[DigitalOcean pricing](https://docs.digitalocean.com/products/droplets/details/pricing/) ·
[Hyperstack create](https://docs.hyperstack.cloud/docs/api-reference/create-vms) ·
[Hyperstack billing](https://docs.hyperstack.cloud/docs/billing/states-and-billing) ·
[Crusoe API](https://docs.crusoe.ai/api/) ·
[Scaleway API](https://www.scaleway.com/en/developers/api/instance/v1/instances) (s) ·
[OVH spec](https://eu.api.ovh.com/1.0/cloud.json) ·
[Verda](https://docs.verda.com/welcome-to-verda/pricing-and-billing/) (s) ·
[Nebius](https://docs.nebius.com/compute/virtual-machines/create) (s) ·
[Modal sandbox](https://modal.com/docs/reference/modal.Sandbox) ·
[Paperspace](https://docs.digitalocean.com/reference/paperspace/api-reference/machine/) (s) ·
[Hetzner billing](https://docs.hetzner.com/general/billing-and-account-management/billing-at-hetzner/billing-system-hetzner/) (s) ·
[CoreWeave quotas](https://docs.coreweave.com/products/cks/clusters/quotas) (s) ·
[FluidStack](https://docs.atlas.fluidstack.io/api/infrastructure/) (s) ·
[Shadeform](https://docs.shadeform.ai/guides/templates) (s) ·
[TensorDock](https://www.tensordock.com/lightning) ·
[Higgsfield GPU](https://higgsfield.ai/blog/higgsfield-gpu-harness)

Prices read on 2026-11-24 for some of these are in the
[GPU rental spec](../reference/gpu-rental-p7.md). They were not read again.

### Higgsfield, from its connector on the owner's account (2026-12-28, nothing rented)

| Point | What the connector says |
|---|---|
| What is rented | A "GPU box" (kind `compute`), up to 8 GPUs |
| Controls at rent | A price ceiling; `auto_pause_minutes`, 5 to 1440, default 10 |
| Billing | Credits, by the second, no minimum |
| Credits per GPU-hour | L40S 71 · RTX PRO 6000 98 · H100 120 · H200 134 · B200 176 · B300 197 |
| Typical start, one GPU | 9 to 30 s; 117 s for the RTX PRO 6000 |
| Commands | One bash command per call, ended after at most 90 s |
| Disk | `/workspace` persists across the account's boxes; everything else is lost at stop |
| Programmatic access for rentals | The connector only. No REST API, SDK or Terraform provider found. A [third-party report](https://github.com/vertical-cloud-lab/byu-vcl/issues/439) says the same |
| Terms | The provider can cap GPU hours, and the account holder answers for an agent's actions (s) ([terms](https://higgsfield.ai/terms-of-use-agreement)) |

**Not known:** the money value of a credit, whether Docker runs on a box, and whether a box can
reach a server on a private network. Root access is not known either.

### Wrapper layers

Recce is MIT. Apache, MIT and BSD code may be imported. MPL, GPL and BUSL tools run only as external
programs (the stricter reading of [LICENSING](../LICENSING.md), which names copyleft).

| Layer | Licence | Use by Recce | Form | Reaches | Autostop, budget | Weight and fit |
|---|---|---|---|---|---|---|
| [SkyPilot](https://github.com/skypilot-org/skypilot/tree/v0.15.0/sky/clouds) 0.15.0 | Apache-2.0 | may import | library, CLI, local API server | AWS, GCP, Azure, DigitalOcean, Oracle, RunPod, Lambda, Vast, Paperspace and more; no Hetzner, OVH, Scaleway | autostop and autodown; hourly price limit; no total budget found | 42 core dependencies; reaches machines over SSH |
| [dstack](https://dstack.ai/docs/concepts/backends/) 0.22.14 | MPL-2.0 | external only | server and CLI | AWS, GCP, Azure, DigitalOcean, Oracle, RunPod, Lambda, Vast and more; no Hetzner, OVH, Scaleway | idle and maximum duration, price limit; no total budget found | needs `dstack server`, Git, OpenSSH |
| [Apache Libcloud](https://libcloud.readthedocs.io/en/stable/compute/supported_providers.html) 3.9.1 | Apache-2.0 | may import | library | EC2, Azure, GCE, DigitalOcean, OVH, Scaleway; no Hetzner, Oracle or GPU rentals | none | one dependency; keyword names differ by driver |
| [Pulumi Automation API](https://www.pulumi.com/docs/iac/concepts/automation-api/) 3.283.0 | Apache-2.0 | may import | library that drives the Pulumi CLI | through providers, not each checked | none | gRPC, protobuf, OpenTelemetry, the CLI and plugins |
| [OpenTofu](https://opentofu.org/docs/internals/machine-readable-ui/) 1.13.13 | MPL-2.0 | external only | program, JSON output | the Terraform providers (registry coverage not checked per provider) | none | a binary, provider downloads, a state file |
| Terraform 1.17.3 | [BUSL-1.1](https://www.hashicorp.com/en/bsl) | external only | program | official and partner providers | none | the same |
| Ansible core 2.22.1 | GPL-3.0 | external only | program | collections, not each checked | none | a Python environment and cloud libraries |
| [Ray cluster launcher](https://docs.ray.io/en/latest/cluster/vms/references/ray-cluster-configuration.html) 2.61.0 | Apache-2.0 | may import | library, `ray up` | AWS, Azure, GCP | idle timeout for workers | builds a Ray cluster with a head node |
| [Crossplane](https://docs.crossplane.io/latest/whats-crossplane/), [Karpenter](https://karpenter.sh/docs/), [cluster-autoscaler](https://github.com/kubernetes/autoscaler/blob/master/cluster-autoscaler/README.md) | Apache-2.0 (the last not re-checked) | n/a | Kubernetes controllers | varies | scale idle nodes down | need Kubernetes |
| [Nomad Autoscaler](https://developer.hashicorp.com/nomad/tools/autoscaling/plugins/target) | Nomad is BUSL-1.1 | external only | a Nomad cluster | cloud scale groups | group-dependent | needs Nomad servers |

### How a machine is given its boot line

| Provider | Field | Limit | Notes |
|---|---|---|---|
| AWS | `UserData` | 16 KB | first boot ([docs](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/user-data.html)) |
| Azure | `--custom-data` | 64 KB | cloud-init; a script error does not fail provisioning ([docs](https://learn.microsoft.com/en-us/azure/virtual-machines/custom-data)) |
| Google Cloud | metadata `startup-script` | 256 KB | runs on **every** boot ([docs](https://docs.cloud.google.com/compute/docs/instances/startup-scripts/linux)) |
| Hetzner | `user_data` | 32 KiB | ([spec](https://docs.hetzner.cloud/cloud.spec.json)) |
| DigitalOcean | `user_data` | 64 KiB | first boot ([docs](https://docs.digitalocean.com/products/droplets/how-to/provide-user-data/)) |
| Oracle | `user_data` metadata | 32,000 bytes with other metadata | ([docs](https://docs.oracle.com/en-us/iaas/Content/Compute/Tasks/launchinginstance.htm)) |
| Scaleway | user-data key `cloud-init`, a separate call | not found | ([docs](https://www.scaleway.com/en/docs/instances/how-to/use-cloud-init/)) |
| OVH | cloud-init on its images | not found | ([docs](https://docs.ovhcloud.com/en/guides/public-cloud/compute/getting-started)) |
| Lambda | `user_data` | 1 MB | a real VM, with `tags` ([spec](https://cloud.lambda.ai/api/v1/openapi.json)) |
| RunPod | `image`, `args` or `cmd`, `env` | | a container ([spec](https://api.runpod.io/v2/openapi.json)) |
| Vast.ai | `image`, `onstart`, `env` | 4048 characters | a container ([docs](https://docs.vast.ai/api-reference/instances/create-instance)) |
| Paperspace | `startupScriptId`, script uploaded first | | (s) |

Stock GPU images exist on AWS (an SSM parameter gives the current
[base GPU image](https://docs.aws.amazon.com/dlami/latest/devguide/aws-deep-learning-base-gpu-ami-ubuntu-24-04.html)
with driver and Docker), [Google Cloud](https://docs.cloud.google.com/deep-learning-vm/docs/images),
[Azure](https://learn.microsoft.com/en-us/azure/virtual-machines/azure-hpc-vm-images) (large sizes
only; other sizes need a
[driver extension](https://learn.microsoft.com/en-us/azure/virtual-machines/extensions/hpccompute-gpu-linux))
and [DigitalOcean](https://docs.digitalocean.com/products/droplets/getting-started/recommended-gpu-setup/).
The NVIDIA container toolkit, needed for a GPU inside Docker, is nv on every image but Azure's.

### What stops the bill

| Mechanism | Set when the machine is made | Limit |
|---|---|---|
| AWS: shutdown means terminate | `InstanceInitiatedShutdownBehavior="terminate"` (the default is stop) | the machine must run `shutdown` ([docs](https://docs.aws.amazon.com/boto3/latest/reference/services/ec2/client/run_instances.html)) |
| AWS budgets | no: account level | data 8 to 12 hours apart ([docs](https://docs.aws.amazon.com/cost-management/latest/userguide/budgets-managing-costs.html)) |
| Google Cloud: maximum run duration | `--max-run-duration` with termination action `DELETE` | the strongest native guard found ([docs](https://docs.cloud.google.com/compute/docs/instances/limit-vm-runtime)) |
| Google Cloud budgets | no: account level | delayed alerts; [spend caps](https://docs.cloud.google.com/billing/docs/how-to/budgets-spend-caps) do not cover Compute Engine |
| Azure auto-shutdown | no: a second call | a clock time, not a duration ([docs](https://learn.microsoft.com/en-us/azure/virtual-machines/auto-shutdown-vm)); whether it deallocates is nv |
| Azure: shutdown inside the machine | | **still billed** (s) ([states](https://learn.microsoft.com/en-us/azure/virtual-machines/states-billing)) |
| Azure: delete | | the OS disk and a public IP survive unless their delete options are set ([docs](https://learn.microsoft.com/en-us/azure/virtual-machines/delete)) |
| Hetzner | none found | powered-off servers bill until deleted ([FAQ](https://docs.hetzner.com/cloud/billing/faq/)) |
| RunPod `stopAt` | yes | stops, does not delete; a volume still bills |
| Higgsfield auto-pause and price ceiling | yes | idle pause, not a total budget |
| Modal `timeout` | yes | a sandbox ends, at most 24 h |
| Shadeform `auto_delete` | template | by date or spend (s) |
| Paperspace auto-shutdown | yes | in hours (s) |

Tags to find machines again: AWS, Azure, Google Cloud, Hetzner, Lambda and RunPod have them; Vast.ai
has one label string.

### Findings that shape the design

1. **Powering off often does not stop billing.** DigitalOcean, Hetzner and Hyperstack bill a stopped
   machine; Verda, OVH and Scaleway too (s). The controller **deletes**, and then **verifies**.
2. **Few services enforce a deadline themselves.** Elsewhere Recce is the only timer, and after a
   restart it needs a sweep that lists machines and deletes orphans.
3. **Container services cannot run Docker inside** (RunPod, Vast.ai containers, Modal with a GPU).
   The dense-mesh tool is built into the node image there, or those nodes skip that stage.
4. **No layer covers every provider.**
5. **The two GPU-job layers (SkyPilot, dstack) manage machines over SSH and bring a server
   process.** Both work against "the node only connects out".
6. **No wrapper layer found offers a total money budget.** Some services have a prepaid balance or an
   account budget, and Shadeform reports a delete at a spend limit (s). None of these is a budget
   that holds across providers.

## Proposed design *(proposed)*

### A. A pool

A **pool** is where nodes come from.

| Field | Choices |
|---|---|
| Source | **Owned** (paired by hand) · **cloud account** · **rental service** |
| Machine type | The provider's type and region; an owned pool has none |
| Nodes | 0 to N |
| Start | By hand; by the queue later (section E and open questions) |
| Idle stop | Minutes with no task, then delete |
| Lifetime | The longest a machine lives, idle or not |
| Budget | Money per month or per job, in the provider's currency or credits |
| May receive | Public sets only · this project · everything (section G) |

Today's nodes form the owned pool. Nothing changes for them.

### B. Four levels of provisioning, least code first

**Level 0: the pasted line. No new code.** The person starts a machine anywhere, and runs the
install line on it. Recce sees an owned node: it knows no price and deletes nothing. Pasting the
line into a provider's startup-script box is the aim; it needs section H first and is not tried.

**Level 1: cloud adapters. The first proof is Hetzner Cloud**, decided by the owner (2026-12-28),
who already has a Hetzner API token.

| | Hetzner Cloud, the first proof |
|---|---|
| New dependency | None: `httpx` is a dependency already |
| Calls | `POST /servers` with `user_data` and a label · `GET /servers?label_selector=...` · `DELETE /servers/{id}` ([spec](https://docs.hetzner.cloud/cloud.spec.json)) |
| Guard of its own | **None found.** A powered-off server [is billed until it is deleted](https://docs.hetzner.com/cloud/billing/faq/) |
| GPU | **No verified GPU path found** on Hetzner Cloud |
| Not checked | Server type and image names; Docker on the stock image; price and billing step |

- The first proof exercises exactly the hard part: Recce deletes, verifies, and sweeps by label.
  Nothing else ends the bill.
- The first proof is a **CPU node**: camera solving and the dense mesh. The boot installs Docker or
  the dense-mesh programs.
- GPU work is proven later, on AWS or on a GPU rental VM service.

**The second cloud adapter is AWS with `boto3`.** The owner approves `boto3` (Apache-2.0) as a
dependency (2026-12-28). It proves the provider's own guard: two lines (a shutdown timer and
terminate-on-shutdown) end the machine although Recce is gone.

| AWS | |
|---|---|
| Credentials | The person's existing profile |
| GPU image | Driver and Docker, behind one parameter |
| Code | About 100 lines (an estimate) |
| Friction | GPU quota starts at zero and needs a request (nv); network and disk settings; a price table of our own |

When the recipe route (level 2) covers a provider, either its adapter or its template stays, not
both.

**Level 2: breadth through the person's own recipe, run as an external program.**

- OpenTofu (MPL-2.0), never imported. Terraform is under BUSL; Recce does not ship it.
  [RC-04 §3.3](../photogrammetry/concept/RC-04-technical-architecture.md) names OpenTofu already.
- One small template per VM provider (tens of lines): AWS, Azure, Google Cloud, Hetzner,
  DigitalOcean, OVH, Scaleway, Oracle. Adding a provider is a template and a key field.
- One state directory per node. Delete is `destroy`.
- A sweep by tag with the provider's own list call checks for lost state.
- A person's own Ansible play or script fits the same four operations: **create, list by tag,
  delete, hourly price**.
- Recce is not a cloud console. Networks, images and accounts stay in the recipe and in the
  provider's tools.

**Level 3: rental services by adapter.**

| Shape | Operations | Services |
|---|---|---|
| Rental VM | List types, create with a boot script, read state, delete | Lambda first; then Hyperstack, DigitalOcean, Verda, Nebius, Crusoe, Scaleway, OVH |
| Container | Image and command, read state, delete | RunPod, Vast.ai. Needs a published node image (section H) |
| Higgsfield | Special case | A person or their agent rents the box through the connector and starts the install in the background (commands end after 90 s). It is **not a server-driven pool** until it has an API |

Lambda is the first target of the rental-VM shape: a plain REST call with `user_data`, no new
dependency and Docker preinstalled (s). It has **no server-side deadline** and no cost endpoint, so
it comes after the sweep and the budget.

### C. The boot line and the pairing code

**The server is the one source of the install.** The machine fetches the script, the build and the
tool image from the server it then works for.

```sh
#!/bin/sh
shutdown -h +240    # a dead-man limit; ends the bill only where the provider makes it (AWS)
curl -fsSL --insecure --pinnedpubkey 'sha256//<server pin>' https://<server>:<port>/install/agent.sh \
  | sh -s -- <server> <pairing code> --pin sha256/<server pin> --name <node name>
```

This is a sketch. It is not run, and section H lists what the installer lacks for it.

- **The code is one-time and short-lived**, and lasts long enough for a slow GPU boot. Today's
  300 s, and the hour a reservation gives, are measured against that at the hand run.
- **One code per machine.** Starting several machines needs several codes in force at once; the
  server holds one today.
- **User data is readable on the machine and kept by the provider. No cloud credential goes into
  it.** The code pairs a node and nothing else.
- **A rented node is named by Recce** (`--name`: the pool and a number), since `targets` names nodes.
  Its history and "marked down" are keyed by an id each new machine makes afresh, so a new machine
  starts with neither. Whether the machines of a pool share one identity is open.
- **"It worked" is the node pairing.** No pairing within the pool's start timeout: delete the machine.
- **The route.** The machine reaches the server over the person's VPN, a tunnel to a relay, or an
  opened port, as RFC-0004 lists. A VPN join adds a second short-lived key to the boot line. Which
  route works inside a container or a Higgsfield box is nv.

### D. Stopping is deleting, and it is verified

1. Drain: the node takes no more work.
2. Wait for its task, up to a limit, and **until the server has the result** (the agent keeps a
   finished result and sends it again until the server takes it). After the limit, the task goes
   back to the queue.
3. Delete through the provider.
4. Read until the provider no longer lists it. Only then is it **gone**.
5. Unpair the node, which ends its login.

| Provider | Delete means | Guard set at create |
|---|---|---|
| AWS | terminate | terminate-on-shutdown and a dead-man `shutdown` |
| Google Cloud | delete | maximum run duration with `DELETE` |
| Azure | delete VM, OS disk, network card and public IP | none that ends billing from inside |
| Hetzner | delete the server | none |
| RunPod | delete the pod and any volume | `stopAt`, pushed forward while the node works |
| Vast.ai | destroy the instance | prepaid balance |
| Lambda | terminate (there is no stop) | none |
| Higgsfield | stop the rental | auto-pause and price ceiling |

- **Sweep by tag** at Studio start and on a timer. The tag names Recce, the Studio and the pool, so
  one Studio does not take another's machine for an orphan.
- **An orphan is shown, never silently kept**, with its price and a delete button.
- The provider's own guard is set wherever one exists.

**A rented node never holds the only copy.** Its inputs come from the server, and it is drained
until the server has its results. A work folder kept for a resume (ADR-0023) is lost with the
machine, by design: the next attempt starts from the server's copies.

### Interruption is not the task's failure

A spot or preemptible machine can be taken away. Today the lapsed lease spends one of 3 attempts, so
three interruptions fail a pass, and
[ADR-0020](../adr/ADR-0020-a-memory-failure-takes-evidence-and-a-roomier-node.md) retries an
unexplained kill on the same node, which a deleted machine cannot do.

*Recommended:* **a provider's interruption is not the task's failure and spends no attempt.** The
controller learns it from the provider and tells the server; a lapse alone does not show it. Whether
interruptions count toward a higher limit of their own is open.

**The controller is the Studio**, since the credentials are on its machine (section F). A closed or
sleeping Studio is no timer: no idle stop, no budget, no sweep. The Studio says so before it quits
with rented machines running. Where a provider has no guard, only the Studio can end the bill.

### E. Budgets

- Per pool. **Hourly price times elapsed time**, from "asked for" to "verified gone", rounded up to
  the provider's billing step. It is **labelled an estimate**: disks, addresses and traffic are not
  in it.
- Before a machine starts, the budget has room for it for a minimum time.
- At the cap nothing new starts, and running machines are drained, then deleted. The drain has its
  own time limit, since it spends past the cap.
- **Recce never raises a cap.**
- **The cost of a pass is recorded** on the job and in the datasheet: which pool, the price, the
  seconds its tasks ran. The pool's total also holds boot and idle time.
- **Start by hand first.** C6 asks for a person's go each time. Start by the queue, within a cap,
  needs the owner to restate C6.

### F. Keys

| Source | Where the key is |
|---|---|
| Cloud account with a local login (AWS, Azure, Google Cloud) | The person's existing local credentials: profiles, CLI logins. Recce copies nothing |
| Hetzner Cloud (a project API token) | The system keychain of the Studio's machine (open question) |
| Rental service | The system keychain of the Studio's machine |

- No key or token on a Recce server, in a project or in an archive.
- Recce uses no keychain today. Adding it covers macOS first; a Linux Studio without a keychain is
  open.
- A key that can create and delete machines is narrowed to that where the provider allows it.

### G. What may leave the house

Each pool states what it may receive:

| Value | Takes |
|---|---|
| **Public sets only** (default) | Sets the person marked public |
| **This project** | One named project |
| **Everything** | Any project that is not private |

- **A private project is never sent to a pool that is not allowed it.** The server enforces this when
  it offers a task, not only the Studio when it asks. Today no placement rule reads `stays_home`,
  and every project is written with it
  ([RFC-0024](RFC-0024-ai-pathways.md), section H), so what makes a project private is designed with
  this rule.
- Recce has no mark for a public set. It is new.
- A rented node takes only its owner's jobs, not members' ([RFC-0021](RFC-0021-shared-render-capacity.md)).
- **Marketplace hosts are third parties** (Vast.ai): the photographs go to a stranger's machine. The
  pool says so in words.
- **"May receive" is judged for each task**, its intermediates included
  ([RFC-0028](RFC-0028-the-pass-as-a-graph-of-small-tasks.md)): a matching database, a dense scene
  and undistorted pictures are as private as the photographs they come from.
- **A rented node's cache is wiped at stop.** Deleting the machine and its disks does this. On
  Higgsfield the cache and the node's token stay out of `/workspace`, which survives a stop.

### H. A disposable node

| Needed | State |
|---|---|
| The OpenMVS Dockerfile and its build step in the repository | There. The image carries `org.recce.tool` and `org.recce.openmvs.commit`; a clean-up's own label is added with `--label` |
| Where a machine gets the image | Not there: the routes below |
| A node container image for container services, with the dense-mesh tool built in (the stage runs programs on `PATH`) | Not built |
| The installer under a boot script: as root, with no login session | **Open check.** By reading the code: it uses `$HOME`; it starts a systemd *user* service, and a `systemctl` that fails is not reported, so the script can end with "Done" and no agent running |
| The installer in a container with no systemd | **Open check.** By reading the code, its last step calls `systemctl` and fails where there is none. `recon agent run` runs the agent without a service |
| The node build uses a rented GPU (CUDA libraries in the build) | Not checked |
| Spot interruption | Section D |

**Where the image comes from** *(recommended, awaiting the owner's decision)*:

| Route | What it is | Verdict |
|---|---|---|
| A slim image served by the server | A second build stage keeps the programs and their libraries only (size not measured). The server serves it to the nodes paired with it, and the node installer loads it. Local and rented nodes take the same route | **Recommended** |
| Build from the recipe on each machine | No new code on the server. About 35 minutes on 24 cores of paid time for each new machine | Fallback |
| A public registry | The fastest pull | Not chosen: the project would distribute an AGPL program ([LICENSING](../LICENSING.md)) |

Whether serving the image to a member's node counts as distributing it is not verified.

**Programs on `PATH`** (a container service) carry no label, so no result can say which build made
it. It is the same open question as in
[RFC-0028](RFC-0028-the-pass-as-a-graph-of-small-tasks.md), section E.

### I. The setting that turns rented nodes on

One setting in the Studio enables cloud accounts and rental services. **It is off by default.** The
switch and the row of pools exist; what follows is what they gain.

It holds what they need: which accounts and services, their credentials or profiles (section F), a
recipe folder, and the route a rented machine takes home (section C).

| On the Render nodes page | Off | On |
|---|---|---|
| Owned nodes: pipeline, attention list, table, detail | Shown | Shown |
| The pools row | Hidden | Shown |
| "From your cloud account" and "a GPU rented by the hour" under adding nodes | Hidden | Shown |
| The cost and "stops in" columns | Hidden | Shown |
| "Rented from" in a node's detail | Hidden | Shown |
| Anything about pools, cost or budgets | None | Shown |

**Turning it off is never silent about running machines.** The Studio lists each running rented
machine with its cost so far and offers to delete them all. The setting goes off once they are
verified gone. If the person keeps them, the setting stays on, so no machine bills out of sight.

### J. What this adds to the Render nodes page

The page for owned nodes is being redesigned now (2026-12-28) and is not part of this RFC. With the
setting on (section I), this RFC adds:

- the pools row, each pool with its budget, idle stop and what it may receive;
- two ways to add nodes: your cloud account, a GPU rented by the hour;
- the cost and "stops in" columns;
- "rented from" in a node's detail, with stop and extend;
- in the attention list: a budget near its cap, an orphan, a machine that did not pair;
- in the pipeline picture: machines that are starting.

It follows the mock-up the owner saw (2026-12-28; it is not in the repository). The
[v2 plan](../wip/v2-plan-2026-12-26.md#the-render-nodes-page-at-ten-or-twenty-nodes) holds the ask.
A UX spec comes later.

### Not built now

- A cloud console: networks, images, accounts.
- Kubernetes pools.
- A Recce server started on a rented machine.
- Automatic choice of the cheapest provider.
- A server-driven Higgsfield pool.
- Object storage near the provider (RFC-0004 holds it until upload proves to be the bottleneck).

## Order of building *(proposed)*

| Step | Holds | Proves |
|---|---|---|
| 0 | A **level 0 run on a hand-made machine**, before any adapter code: the boot line, pasted | What a fresh machine lacks |
| 1 | The image route; the installer under a boot script | A fresh machine becomes a working node with nothing copied by hand |
| 2 | The first proof on **Hetzner Cloud**, a CPU node, started by hand, on a public set: start, install, pair, camera solving and the dense mesh, delete, verify gone, sweep by label, show cost | The whole loop with no provider guard, the route home, the time from start to paired, and a page that shows nothing rented while the setting is off |
| 3 | The idle stop, the timer for the lifetime, the budget, "may receive", the interruption rule | Money and data stay within what the person set, over a restart |
| 4 | The second cloud adapter, AWS with `boto3`, on a GPU machine | The provider's own guard (terminate on shutdown), and GPU work |
| 5 | The rental-VM adapter, Lambda first | The interface holds for a GPU rental service |
| 6 | The container adapter with the node image | It holds for a service with no VM and no Docker |
| 7 | The recipe route with OpenTofu | A new provider is a template, not code |
| 8 | The rest of section J | A person does all of it without a terminal |

No private project goes to a rented node before step 3.

The proof names its node with `targets`, because placement is blind to price and would not choose
it, or keep work off it, on its own.

### Conditions before the Hetzner proof runs

- [ ] The level 0 run on a hand-made machine is done.
- [ ] The network key is one-use, ephemeral, tagged and expires within the hour.
- [ ] A test from the rented machine shows that it reaches the server's port and nothing else on the
  owner's network. The access rule behind it is a change to shared state and needs the owner's go.
- [ ] The image route is decided.
- [ ] The set is a public one.
- [ ] A written procedure lists and deletes machines by label by hand, for when the Studio dies.
- [ ] The time from start to paired is recorded, and set against the pairing code's 300 s.

## Alternatives considered

| Alternative | What it gives | Why it is not the proposal |
|---|---|---|
| SkyPilot | The closest to "every GPU cloud", spot recovery, autostop | 42 core dependencies and a local API server; reaches nodes over SSH, so the node takes inbound connections; no Hetzner, OVH or Scaleway; idle is judged by its own job queue and SSH sessions, so Recce's agent is invisible to it or never idle. Its autostop runs on the node, which then needs cloud rights (an inference, nv). It may return as an optional external program if spot failover across many clouds becomes the goal |
| dstack | Fleets, retry, idle and maximum duration, price limit | The same shape as SkyPilot, a server to run, and MPL-2.0 |
| Apache Libcloud | One small library, one dependency | No Hetzner, Oracle or GPU rentals; per-driver keywords remain; no cost or autostop |
| Pulumi Automation API | Infrastructure as code from Python | Still needs the Pulumi CLI and plugins; heavy dependencies |
| Kubernetes autoscalers (Karpenter, cluster-autoscaler, Crossplane), Ray, Nomad | Mature scaling | Each needs a cluster or a head node; none has a plain "one machine with this script" call |
| Shadeform as one API over many clouds | One adapter for many providers, delete by date or spend (s) | A third party sits between the person and the machine and holds the account; read from search summaries only |
| Level 0 only: Recce never starts machines | No keys, no money, no dependency | The owner asks how cloud and rented nodes work; a person then stops each machine by hand, and a forgotten one bills. It stays as level 0 |

## Trade-offs

- Recce owns per-provider templates, image names, sizes, regions and price tables. OpenTofu removes
  API code, not provider knowledge.
- A provider plugin that lags lacks a new machine type; a pinned old one breaks when the API changes.
  Third-party plugins (Lambda, Vast.ai) rest on one maintainer each.
- OpenTofu adds a binary, downloads at first use, and state that, if lost, orphans machines.
- A budget kept by Recce is an estimate and stops with the Studio.
- A new machine downloads 219 to 365 MB of node build, the tool image and its inputs each time, and
  the home uplink carries them where the server is at home. All cost paid minutes.
- A dead-man timer ends a long job along with a forgotten machine.

## Open questions

| Question | How it is answered |
|---|---|
| Do machines start by the queue, or only by hand? (C6) | The owner decides; leaning: by hand first |
| Is the default "may receive" public sets only? | The owner decides; leaning: yes |
| How is a set marked public? | A field on the project; design at step 3 |
| Where is the Hetzner token kept? | Proposal: the system keychain of the Studio's machine; never in a project, an archive or a Recce server. The owner confirms |
| Is there an AWS account with GPU quota? | The owner says; quota is requested before step 4 |
| Is a short paid trial on a Higgsfield box wanted, to answer Docker, the route home and the price of a credit? | The owner decides; the trial records all three |
| Who holds the delete credential when the Studio is closed? Some rented machines cannot end their own bill | The owner decides: accept the gap, keep the Studio open, or a narrow delete key on the server, which changes section F |
| Which route from a rented machine to the server, for people in general? The server is on a private network today; the Studio need not be reached, since the server is the source of the install | Open. Four routes: the machine joins the person's private network with a one-time key; the server gets a public address; a tunnel service gives it a public name; the server itself runs in the cloud. The first proof uses the first (the owner's decision below). Recce does not require or promote one private-network product, so the general answer is thought through when the proof is done |
| How long does a pairing code of a rented node live? | Measured start-to-installer times at steps 0 and 2 |
| Where does a machine get the dense-mesh image? | The owner decides; recommended: a slim image served by the server (section H) |
| Do provider interruptions count toward a higher limit of attempts? | The owner decides; designed with the interruption rule |
| Do the machines of a pool share one identity for history and "marked down"? | Design at step 3 |
| What is the build identity of programs on `PATH`? | With RFC-0028 |
| Does the sweep delete an orphan by itself once it is past the pool's lifetime? | The owner decides; leaning: show it, delete on a press |

## Closing evidence

1. One node rented, used for a real pass and **verifiably deleted**, on each adapter shape (cloud
   account, rental VM, container). Hetzner Cloud comes first; GPU work is shown on AWS or a rental
   VM service.
2. The time from "start" to "paired" on each.
3. An orphan injected, and found by the sweep after a Studio restart.
4. A budget reached and enforced: nothing new starts, the machines are drained and deleted.
5. The recorded cost of a pass against the provider's own bill.
6. A private project offered to a pool not allowed it, and refused by the server.
7. With the setting off, nothing about rented nodes on the page; turned off with a machine running,
   the person is told and offered the delete.

Closing gate: items 1 to 5 on real machines. RC-P7 may share the rental.

## How this closes

ADRs: pools, the setting and what each pool may receive; provisioning (levels, the adapter shapes,
OpenTofu); stopping, budgets and keys. RFC-0004 keeps the route from a rented machine home.

## Changelog

- **v0.2, 2026-12-28.** Revised after an independent review: the tracked tool recipe and the three
  routes for the image; the server as the one source of the install; the interruption rule; no only
  copy on a rented node; naming, placement and "may receive" for each task; a level 0 run first and
  conditions for the Hetzner proof.
- **v0.1, 2026-12-28.** First version.

## Decided by the owner

| Question (2026-12-28) | Decision |
|---|---|
| The direction of the Render nodes mock-up | "Looks good". The detail panel needed better spacing and the table needed sorting and filtering; both are done in the second draft |
| The first proof on a cloud account | Hetzner Cloud; the owner has an API token |
| `boto3` as a dependency | Approved, for AWS as the second cloud adapter |
| The Render nodes page for owned nodes | Redesigned now, outside this RFC |
| The route home for the first proof | The rented machine joins the owner's Tailscale network with a one-time, short-lived key limited to the server's port. For the proof only: people are not to need Tailscale, and the route for everyone is decided later |
| How rented nodes appear | Behind a setting that enables cloud accounts and rental services; until it is on, the page shows owned nodes only (section I) |
| Start by the queue, or only by hand | |
| The default for "may receive" | |
| A paid trial on a Higgsfield box | |
| The delete credential when the Studio is closed | |
