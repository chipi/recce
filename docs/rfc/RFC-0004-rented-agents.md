# RFC-0004: Rented agents: provider and access rule

> Status · Draft v0.1 · 2026-12-23
> TA anchor · [RC-TA §components/render-agent](../adr/RC-TA.md) · §stack/rental · §constraints/C6
> Related · [RC-04 §3.3](../photogrammetry/concept/RC-04-technical-architecture.md) · [GPU rental spec](../reference/gpu-rental-p7.md) · [RFC-0005](RFC-0005-when-renting-pays.md)
> Closes into · ADR (pending)
> See also · [RFC-0027](RFC-0027-rented-render-nodes.md) (2026-12-28) takes over how a rented machine is started, stopped and paid for; this RFC keeps the provider comparison of its date and the question of how a rented agent reaches a server at home.
> Why this is an RFC · Providers differ in price, reach and what they allow, and how a rented agent reaches a server at home is a security decision with four plausible routes.

## The question

Which provider comes first, how does a rented agent reach a Recce server behind a home router, and which key opens the pairing?

The decision to use OpenTofu is made. The GPU rental spec was written for a push over SSH; the pull protocol replaces it, so the access rule changes. A rented agent pairs with a key that expires with its job and is destroyed with its disk afterwards; starting a pool needs a human's go.

## Use cases

- A person with no machine at home rents a server and GPU agents for a night.
- The owner's server on the X3 takes rented agents through the owner's VPN.

## Goals

- One rented GPU runs RC-P7's dense slice.
- No working set outlives the rental; no standing credential survives the job.

## Constraints

C6 (private by default; a human's go each time), C10 (only the gateway faces the internet), C4.

## Proposed approach

Start with the GPU rental spec's two recommended options and the owner's VPN. *(proposed)* An agent pulls over HTTPS, so it needs only to reach its server: through the person's VPN, an outbound tunnel to a relay, or one opened port, chosen per deployment. The pairing key is single use and expires with the job. The provider is chosen when RC-P7 runs.

## Alternatives considered

- **Terraform instead of OpenTofu.** Rejected: OpenTofu's open licence.
- **Push over SSH** (the rental spec's original access). Rejected: an agent behind a router cannot be reached; pull needs no inbound path.
- **Staging data in object storage near the provider.** Not rejected; held until RC-P7 shows the uplink is the bottleneck (RC-04 §2.5).
- **One open port on the home router.** Allowed per deployment, not the default.

## Trade-offs

A VPN route is simple for the owner and asks a stranger to run one; a relay adds a hop and a service to trust.

## Open questions

- Which provider lets an agent join a VPN from a container without a TUN device (the rental spec's userspace-networking note)?
- What does the pairing key's expiry do to a job that outlives it?

## Closing evidence

One rented GPU, provisioned from an OpenTofu declaration, pairs with a server using an expiring key, runs a slice of RC-P7, and is destroyed with its disk; the provider, the route and the key's lifetime are recorded.

Closing gate: RC-P7.

## How this closes

ADRs: the access rule; the first provider. RC-04 §3.3's note on the rental spec is retired.

## Links

- [GPU rental spec](../reference/gpu-rental-p7.md)
