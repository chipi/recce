# ADR-0036: A paired phone may start and stop passes

**Status:** Accepted
**Date:** 2026-12-30
**TA anchor:** [RC-TA §contracts/engine-api](RC-TA.md#contractsengine-api)

## Context

A person at the site sends photographs from the phone and wants a first pass, a look at it, and then
the products. A paired phone could start nothing: a pass spends the render nodes' time, and a phone
is lost more easily than the Studio's computer.

## Decision

The owner asked for this on 2026-12-30 and confirms the widening before it is merged.

- **Three routes of the phone's own**, under `/projects/{id}/phone/`: `start/first-look` or
  `start/full-pass`, `add/{step}` and `stop/{job}`. The owner's routes stay closed to a phone.
- **A phone names an offer, never a pass.** The Studio works out what is offered, in what words and
  why not, and sends it with `GET /projects/{id}/phone`. The request carries the newest pass the
  phone had read and nothing else; an older reading starts nothing (`409`).
- **A switch, "Phones may start and stop passes", off until the owner turns it on.** A Studio that is
  updated does not widen what already paired phones can do.
- **A first look is the Cameras only workflow with the lens and housing settings of the project's
  workflow**, so that a product added later stands on its cameras
  ([ADR-0033](ADR-0033-a-pass-may-make-only-cameras.md)).
- **A phone's addition makes the product it names**, and again what the pass already holds. It does
  not switch on the other products of the project's workflow.
- An agent login gets none of this.

## Alternatives considered

- **Open `POST /projects/{id}/full-pass` to phones.** It takes products and "from scratch", and each
  field added to it later would reach phones unasked.
- **A request id that the Studio remembers.** It stops a repeat of one request, not a tap on a screen
  read before another pass was started, and it has to be kept.
- **On by default.** Nothing to set up, and every phone paired before gains a right it was not paired
  with.
- **A right per paired phone.** More to manage for a Studio of one person.

## Consequences

- With the switch on, whoever holds a paired phone can spend render time on the projects of the open
  catalog and stop a running pass, until the phone is removed on the Pair a phone page.
- The Studio's "+ product" entries and the phone's offers are decided in two places,
  `apps/studio/src/lib/additions.ts` and `src/recon/service/phone_passes.py`; one file of cases,
  `tests/fixtures/additions.json`, is read by the tests of both.
- An older app ignores the offers. This app with an older Studio, or with the switch off, shows no
  buttons.
