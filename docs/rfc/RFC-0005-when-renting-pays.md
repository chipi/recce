# RFC-0005: When renting pays

> Status · Draft v0.1 · 2026-12-23
> TA anchor · [RC-TA §components/render-agent](../adr/RC-TA.md) · §constraints/C2
> Related · [RFC-0003](RFC-0003-partitioning-large-registrations.md) · [RFC-0004](RFC-0004-rented-agents.md) · RC-01 bets 3 to 5
> Closes into · ADR (pending)
> Why this is an RFC · Whether a rented GPU beats the person's own machines depends on job size, stage mix, upload time and price, and the answer is a threshold the product shows before a person approves a cost.

## The question

At what job size and stage mix does a rented GPU beat the person's own machines, after upload time and cost?

The project exists on the bet that a night of borrowed power is enough, at a price one person accepts (RC-01 bets 4 and 5). Step 0 measured dense depth at 30.8 s per view on a GB10 and 3,205 s against 1,169 s for the same scene on an X3 through HIP; no rented card has been timed.

## Use cases

- A person decides whether to approve a rental after seeing its estimated cost and time.
- The coordinator places a stage on the cheapest machine that meets the person's deadline.

## Goals

- A cost and time estimate shown before the person approves (RC-M4's estimate before, measure after).
- A recorded break-even set size.

## Constraints

C6 (a human's go each time), C2 (the laptop alone is complete).

## Proposed approach

Run RC-P7 with one rented GPU and record wall-clock, transfer time and rental cost against the fastest single machine across several set sizes. If splitting does not pay, record the size at which it would. The estimate in the product is a model fitted to those measurements.

## Alternatives considered

- **Always render at home.** Rejected as a rule: it fails the bet's reason, a set that will not assemble on the person's machines.
- **Rent for every full pass.** Rejected: it contradicts a laptop-alone product and spends the person's money by default.
- **A fixed size threshold.** Rejected before data: the break-even depends on stage mix and uplink as well as size.

## Trade-offs

A conservative estimate under-sells renting and costs the person time; an optimistic one costs money and trust.

## Open questions

- How much does the person's uplink move the break-even?
- Does the estimate need the provider's live price?

## Closing evidence

RC-P7's timing table: per-stage wall-clock, transfer time and rental cost on at least two set sizes, with the break-even set size if splitting does not pay at the smaller one.

Closing gate: RC-P7.

## How this closes

An ADR naming the estimate's inputs and the rule for proposing a rental; the cost shown in Jobs follows it.

## Links

- [RC-01, The bets](../photogrammetry/concept/RC-01-vision.md)
