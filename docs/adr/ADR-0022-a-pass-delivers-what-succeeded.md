# ADR-0022: A pass delivers what succeeded

**Status:** Accepted
**Date:** 2026-12-28
**TA anchor:** [RC-TA §contracts/server-api](RC-TA.md#contractsserver-api)

## Context

A full pass of photographs without depth solved its cameras and made a gaussian splat, then its
dense mesh failed. The pass failed as a whole and stored nothing.

A stage's failure was survived only where the Studio listed the stage as an extra, which it did
only beside another mesh, and the server refused to treat every dense product as an extra without a
fused one. A failed required task failed the job and cancelled its running siblings, and the Studio
stored nothing of a failed job.

## Decision

Decided 2026-12-28.

**What fails a job.** The server goes by the stage, not by a list the client sends. A job fails only
when nothing could be delivered: at the datasheet; at the camera model of photographs alone; and at
the fusion of a depth job that asks for nothing from the photographs, which then has no cameras and
no product. Every other stage fails alone: nothing running is cancelled, what needs its output is
recorded as not run, and the job goes on to its datasheet.

**Extras.** `params.extras` stays, for a Studio from before this: it names the stages that are
skipped at once when no registered node has their memory, and no longer decides what a failure
does.

**What a pass says.** The outcome (`complete`, `partial`, `poor`) stays what the cameras made it.
Beside it the Studio stores one entry per product in the datasheet's `product_states`: `made`,
`failed`, `carried`, `skipped` or `not asked`.

**Adding to a pass.** An added product that is not made leaves the pass as it was: no new pass is
stored, and the job fails with the reason.

**The previous pass.** A new pass is stored and shown as asked, also when it lacks a product the one
shown before had; the entry and the pass's limits say that the previous pass has it.

## Alternatives considered

- **Keep the dense mesh required.** A splat and solved cameras are results, and an hours-long solve
  is lost with them.
- **Let the client list the tolerated stages.** The rule then lives in two places, the server
  second-guesses the list, and a client that omits a stage loses the pass.
- **Deliver nothing and resume later.** The finished stages are cached, but the person sees nothing
  until the failing one works, which for a set too large for the nodes is never.
- **Say a failed product in the outcome.** The outcome is judged from the cameras, and every reader
  of it would change meaning.
- **Keep the older pass shown when the new one lacks a product.** Open to the owner; it needs a way
  to open the newer pass.

## Consequences

- A job ends `done` with failed stages. An older Studio stores such a pass when it has a mesh or a
  splat, and calls it failed ("finished without a model and a datasheet") when it has neither.
- A newer Studio with an older server fails as before wherever the older server fails the job.
- A dense product that lapses fail three times no longer fails the job. Its late result is taken
  only until the datasheet is begun, not for the whole late-result window.
- A fusion or a texture that the job went on without takes no late result.
- A rerun whose products fail becomes the pass shown, though the one before had more.
- A stage that no registered node has the memory for, and that is no extra, is still waited for as
  `blocked`. One that no registered node may take because of a remembered memory failure
  ([ADR-0023](ADR-0023-a-failed-attempts-work-is-used-again.md)) is not waited for: it fails, and
  the pass goes on without it where it can.
- No schema, protocol or stage version changes.
