# ADR-0033: A pass may make only cameras

**Status:** Accepted
**Date:** 2026-12-29
**TA anchor:** [RC-TA §contracts/server-api](RC-TA.md#contractsserver-api)

## Context

The first question of a person with photographs without depth is whether they joined into one model.
The camera solve answers it, and a product costs hours and memory on top. The server refused a job of
photographs without depth that asked for neither a dense mesh nor a splat.

A faster camera solve, made while no node could match the thorough way, is reused only while that
stays so ([ADR-0023](ADR-0023-a-failed-attempts-work-is-used-again.md)). A product added after such
a node came on solved the cameras again, and stood on cameras the person had not seen.

## Decision

Decided by the owner on 2026-12-29.

- **A job of photographs without depth may name an empty list of products.** It is the camera solve
  and the datasheet, and it is done when its cameras are placed. The outcome goes by the share
  placed, as for every pass. A job that names no `products` still means the dense mesh. A job with
  depth is refused an empty list, as before.
- **It is a workflow with every product off, not a mode.** A ready-made workflow, Cameras only, is
  one. Products are added from the open pass.
- **A product added stands on the pass's cameras.** The Studio sends `keep_cameras` when it adds to
  a pass whose photographs, settings and stage versions still hold, and the server then takes the
  stored camera solve however it was matched.
- A server says `cameras_only` in the `features` of `GET /health`. The Studio starts no such pass on
  one that does not, and says why.

## Alternatives considered

- **A mode or a wizard of guided steps.** A second way to do what a workflow and the add buttons do.
- **Suggest cameras only above a time threshold.** No time of a large solve is measured. The Studio
  suggests it where a wanted product fits no node and the camera solve does.
- **Run a dense mesh and throw it away.** It costs what the person asked to avoid.
- **Keep ADR-0023's rule for an added product.** The person judges cameras and then gets a product
  from others.

## Consequences

- A pass can hold no mesh. Share links and model exports refuse it in words; the phone's results, the
  view and the Passes list show what it has.
- Stored camera solves that the server has dropped (its cache cleared, or the job that made one
  deleted) are solved again when a product is added. The new pass says that the cameras differ.
- A pass made with faster matching keeps that matching when products are added. A pass from scratch
  matches again.
- A server and a Studio older than this record behave as before. No schema, protocol or stage version
  changes.
- Not run on a node.
