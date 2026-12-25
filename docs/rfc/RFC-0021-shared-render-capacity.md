# RFC-0021: Shared render capacity: a server several Studios use, shared nodes, and a rendering service

> Status · Draft v0.4 · 2026-12-25
> TA anchor · [RC-TA §components/render-agent](../adr/RC-TA.md) · §components/server
> Related · [RFC-0004](RFC-0004-rented-agents.md) · [RFC-0020](RFC-0020-render-agents-anywhere.md) · [ADR-0004](../adr/ADR-0004-catalogs-and-storage-locations.md) · [LICENSING](../LICENSING.md)
> Closes into · ADR (pending)
> Why this is an RFC · The hardware that renders is the scarce part of photogrammetry. Sharing it has three workable shapes (one server for several Studios, one node for several servers, a hosted service), each with a different answer to who sees whose photographs, who waits for whom, and what stays in the open repository. The choice sets the server's data model and the invitation flow, so it is made before either is built.

## The question

How do several people use the same render hardware, each from their own Studio, so that a group of
friends can share one strong machine and one operator can offer rendering to many, without one
person's photographs or results reaching another?

## What exists (2026-12-24)

Nodes do not belong to a Studio. A node pairs with a Recce server and pulls tasks from it; a Studio
links to a server with the server's token. Two Studios (a MacBook's and the X3's) link to one
server today and see the same three nodes; the server's queue is the lock.

| What works | What is missing |
|---|---|
| Several Studios on one server, one queue | Every Studio holds the same server token: nothing tells them apart |
| A node takes one task at a time, with memory and thread caps | Any Studio can list, cancel and download any job |
| Stage versions are part of the cache key | A node with an older version of a stage is still handed the task |
| A node connects outward only | A node pairs with exactly one server |
| The Studio's link is shown in Settings and on Render nodes | Joining a server means copying its address and token by hand |

## Use cases

1. **A household or a team.** Two Studios, one server, the same nodes. Works today; everyone trusts
   everyone.
2. **Friends.** One person has a workstation with a GPU. Three friends use it from their own
   Studios. Nobody wants the others to browse their projects.
3. **No hardware at all.** A person installs the Studio (or only pairs a phone with a hosted one),
   accepts an invitation, and renders on someone else's machines. Nothing else is installed.
4. **A rendering service.** An operator rents machines, runs a server with many nodes, and invites
   customers. Each customer's use is measured.
5. **A lent node.** A person keeps their own server and lends one node to a friend's server for a
   weekend.

## Goals

- One invitation, pasted once, links a Studio to a server. No token is typed.
- A Studio sees and controls only its own jobs, products and shares.
- The server's owner sees who uses how much, and can remove a member at once.
- A task goes only to a node that has the stage at the version the job asks for.
- The same server code serves two friends and two hundred customers; what differs is policy.

## Constraints

- Nodes stay outbound-only ([RFC-0020](RFC-0020-render-agents-anywhere.md)): a node behind a home
  router serves a friend without any port opened.
- A node runs only code it installed from its server. A task carries photographs and settings,
  never a program.
- The repository is MIT. A rule that only one party may run a service cannot live in the code;
  it lives in what is published and in what is operated.

## Proposed approach *(proposed)*

### 1. Members: a server knows who is asking

A server has an **owner** and **members**. Each member is a Studio with its own token, issued by
an invitation, in place of today's one shared token.

- A job, its inputs, products, cache entries and shares belong to the member that created them.
  Every server route filters by the caller's member; another member's job id answers 404.
- The owner's token is the admin token: it lists members and nodes, sees usage, pauses nodes, and
  cancels any job. It does not download another member's products unless that member allows it
  (a setting the member sees, off by default).
- The stage cache is per member. Sharing it would let one member learn that another has already
  processed the same photographs.

### 2. Invitations: how a Studio joins

The owner's Studio, on Render nodes, makes an invitation for a named person: `Invite a Studio`.
The result is one line of text and a QR code:

```text
recce-invite:v1:<server address>:<one-time code>:<server certificate pin>
```

The friend pastes it into Settings → Recce server → `Join with an invitation`. The Studio
exchanges the code for its member token over the pinned connection and stores it in the Studio
home. The code works once and expires after a day. The owner's Studio lists members with their
last use and a `Remove` action, which revokes the token, cancels that member's queued and running
jobs, takes its shares down and deletes every stored result no other member also holds; the owner
types the member's name to confirm.

A server with members must be reachable by them: on a shared private network, or published over
HTTPS. The invitation carries the address the owner chose, and the Studio says plainly when it
cannot reach it.

### 3. Queueing among members

One queue, with fair shares: when several members have tasks waiting for the same node, the node
takes from the member that has used the least in the current window. The owner may set a member's
weight, a cap on concurrent jobs, and hours when the nodes are theirs alone. A Studio's job page
shows its place: "2 tasks of other members ahead on this node".

### 4. Compatible versions

A node reports each stage with its version ([RFC-0020](RFC-0020-render-agents-anywhere.md)
capabilities). A server leases a task only to a node whose version of that stage equals the job's.
A Studio linked to a server on an incompatible protocol version is told so at link time, with what
to update. This is needed without sharing as well: on 2026-12-24 a node on old code ran a newer
job's stage without complaint.

### 5. Accounting

The server records, per member and per task: stage, node, wall time, peak memory, input and output
bytes. The owner sees totals per member and per month; a member sees their own. This is the whole
basis for "fair use" among friends and for billing in a service; the server takes no payments.

### 6. Privacy on shared hardware

- A node deletes a task's inputs and outputs when the task ends, unless the task belongs to the
  node's own owner. Cached stages for members live on the server, not on nodes.
- Stages for another member run in a container with no network and a read-only view of the inputs.
- The datasheet records which server and node made each product.
- The limit, said in the UI when a Studio joins: the server's operator and a node's owner can read
  what is processed on their machines. Sharing hardware is sharing trust; encryption at rest on
  the server does not change that.

### 7. A node lent to another server (use case 5)

A node may pair with more than one server and ask each in turn, taking one task at a time; its
owner sets the order (own server first) and may withdraw it. Each server sees it as busy or idle.
This is the smaller need: an invitation to the owner's server (§2) gives the friend the same
hardware with less machinery. It is built after §1 to §5, if still wanted.

### 8. What is open and what a service adds

*Decided by the owner (2026-12-25): the left column is built, in this repository. Credits, billing
and a private edition are set aside; nothing of the right column and no hook for it is built now.
The text below stays as the record of how a service would attach later.*

| In the open repository (MIT) | What a hosted service adds, kept by its operator |
|---|---|
| Members, invitations, per-member isolation, fair queueing, version checks, usage records | Sign-up without a personal invitation, identity and accounts |
| Shared nodes and lent nodes | Payments, plans, quotas tied to payment |
| The node installer served by a server | Starting and stopping rented machines with demand ([RFC-0004](RFC-0004-rented-agents.md)) |
| One owner per server | Many organisations on one deployment, an operator console, abuse handling, support |

The recommendation: keep the left column open. Friends sharing a machine is the feature that makes
people adopt the Studio, and a service runs the same server, so the service is tested by every
open user. The right column is a separate, private project that imports nothing into this
repository and talks to the server through documented hooks (an admission check before a job is
accepted, and the usage records). The service's advantage is the operated fleet, the price and the
convenience, not a hidden protocol.

**Credits.** The commercial edition is a second deployment of the same server with one more part
beside it, not a fork. The open server calls two hooks: `admit(member, job)` before a job is
accepted, and `record(member, task, usage)` when a task ends. With no hook configured, every job
is admitted (friends). The service's private part implements both against a credit ledger: a
member buys or is granted credits, `admit` refuses a job the balance cannot cover (the Studio shows
the estimate and the balance before the full pass starts), and `record` debits what the task
used. The estimate comes from the open usage records of similar jobs. The open repository holds
the hooks, the estimate and the "not enough credits" answer in the Studio; it holds no prices, no
ledger and no payment code.

MIT cannot stop someone else from building the right column themselves. If that must be prevented,
the choices are a different licence for the server (a source-available one that forbids offering
it as a service, at the cost of no longer being open source for that component), or moving the
whole multi-member server into the private project and leaving the open server single-owner. Both
are the owner's decision ([LICENSING](../LICENSING.md) changes with either).

## Alternatives considered

- **Keep one shared token.** Works for a household. Rejected for friends and impossible for a
  service: any member reads and cancels everything.
- **A node that serves several servers as the main mechanism.** Each person keeps their own server
  and data never passes through a third party's server, only its node. Rejected as the first step:
  every friend must then run and expose a server, which is the installation burden this RFC
  removes; kept as §7.
- **Peer-to-peer between Studios, no server.** Rejected: nodes pull from a server by design, and a
  Studio on a laptop is not always on.
- **End-to-end encryption so the operator cannot read photographs.** Rejected: the node must read
  the pixels to reconstruct. Confidential-computing hardware could change this later; it is not
  available on the machines people own.
- **Accounts and payments in the open server.** Rejected: it couples the engine to one business
  and to payment providers; hooks keep them apart.

## Trade-offs

- Per-member caches cost storage and repeat work when two members process the same public dataset.
- Deleting a member's files from a node after each task means the node cannot resume a failed
  stage from local scratch; the server's cache covers finished stages only.
- An invitation ties a Studio to an address; a server that moves needs new invitations or a stable
  name.
- Publishing a server on the internet is a real operational duty (TLS, updates, abuse) that a
  tailnet avoids. The docs say so, and the default stays the private network.

## Open questions

1. *Answered (2026-12-25):* the left column of §8 is open and is what is built; the right column
   waits.
2. Does a member approve the owner's access to their products once, or never (the owner can read
   the disk anyway, so the setting is about the UI, not security)? *Answered (2026-12-25): a
   member has a switch, off by default, that lets the owner open that member's products; without
   it the owner's token has no route to them.*
3. Does a Studio link to more than one server at a time (its own and a friend's), choosing per
   workflow step, or exactly one? *Answered (2026-12-25): its own
   and others. A Studio keeps a list of servers, each joined by an invitation or set up as its own,
   and a workflow step that renders names the server and the nodes it targets.*
4. Where do large inputs go for a far-away server: through the server as today, or straight to
   object storage with signed addresses? *First build: through the server.*
5. Is fair-share by task time enough, or does a GPU hour weigh more than a CPU hour from the
   start? *First build: task time.*
6. A phone-only user (use case 3 without a computer) needs a hosted Studio. Is that in scope here
   or its own RFC? *Its own RFC.*

### Decided for the build (owner, 2026-12-25)

- **One server per workflow.** A workflow names one server and all its render steps run there; a
  step still names its nodes. A server per step (cameras here, the splat on a friend's machine)
  waits: it needs a pass split into several jobs and results moved between servers.
- **The owner's own Studios stay owners.** Two Studios that share the server's first token are both
  the owner; only an invited Studio is a member.
- **TLS before invitations.** A server invites only when it runs with a certificate, and the
  invitation's last field is that certificate's pin. The server's TLS listener, the pin in the
  node's and the Studio's clients, and the installer over the pinned connection come before step 2.
- **Removing a member stops everything and deletes its data:** its tokens, its queued and running
  jobs, its shares, and every stored result no other member also holds. The owner types the
  member's name to confirm. A count of what was deleted stays.

### Order of work

1. Members and tokens on the server (§1): a member table, a token per member, every job, blob
   reference, cache entry and share owned by a member, routes filtered by the caller. *Built
   (2026-12-25) with the invitation and member routes; a server invites once it has a certificate
   (1a).*
1a. TLS on the server, pinned by nodes and Studios. *Built (2026-12-25):
    [RC-TA](../adr/RC-TA.md#tls-and-the-pin).*
2. Invitations (§2): made by the owner, redeemed once by a Studio; members listed and removed.
   *Built (2026-12-25). The QR code of §2 is not: the invitation is the line.*
3. The Studio: `Invite a Studio` and the member list on Render nodes; `Join with an invitation` in
   Settings; the member's switch for the owner's access. *Built (2026-12-25).*
3a. Several servers in one Studio: the list in Settings, Render nodes grouped by server, and one
   server for each workflow, whose nodes its render steps name. *Built (2026-12-25):
   [RC-TA](../adr/RC-TA.md#the-linked-servers).*
4. Usage records (§5) and fair shares (§3). *Built (2026-12-25):
   [RC-TA](../adr/RC-TA.md#usage-and-the-queue). The place in line is a count of other members'
   tasks on the node where the turn comes first, estimated from average stage times.*
5. Privacy on nodes (§6). *Built (2026-12-25):
   [RC-TA](../adr/RC-TA.md#members-files-on-nodes). Only the OpenMVS container has no network and
   a read-only view of the inputs; every other stage runs as the node's own user in a limited child
   process. A node from before this keeps members' files and is still given their tasks.*
6. A lent node (§7), if still wanted.

## Closing evidence

- Two Studios, each joined by invitation to one server with two nodes: each runs a full pass at the
  same time; neither can list, cancel or download the other's job (the routes answer 404), shown by
  tests against a running server and by the two Studios' job pages.
- Removing a member cancels its queued tasks and its token stops working within one request.
- A node with an older stage version is not leased a newer job's task; the job page says why it
  waits.
- The usage record of those two full passes matches the nodes' own logs within a second per task.
- A node's scratch folder is empty after another member's task ends.
- A person with no hardware goes from a fresh Studio install to a finished full pass with one
  pasted invitation, timed.

## How this closes

An ADR records the member model, the invitation format, the queueing rule and the open/private
boundary. [RC-TA](../adr/RC-TA.md) gains the server's member routes; [LICENSING](../LICENSING.md)
changes only if the owner chooses a different licence for the server.

## Links

- [RFC-0004](RFC-0004-rented-agents.md): rented machines as nodes.
- [RFC-0020](RFC-0020-render-agents-anywhere.md): installing and pairing a node, capabilities,
  limits.
- [Open items](../wip/open-items-2026-12-24.md), "Shared render nodes".
