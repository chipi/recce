# RC-PA: Product reference

> Status · v0.1 · 2026-12-23
> Mode · Reference: read by linking into a section, never end to end
> Sources · [RC-01 Vision](../photogrammetry/concept/RC-01-vision.md) ·
> [RC-02 Project Concept](../photogrammetry/concept/RC-02-project-concept.md) ·
> [brief](../photogrammetry/concept/RC-brief.md)
> Anchors · §audiences/X · §promises/X · §principles/X

RC-PA holds what a PRD points at: who Recce serves, what it commits to delivering, and how it
decides when a decision is hard. A PRD names the audiences, promises and principles it serves and
links here instead of restating them. The concept package settled all three; this page lifts them
out of the narrative so they can be linked.

## Audiences

Five people with one need: to learn what a capture missed while the place is still in reach
(RC-01, "Five use cases"). Three more read what Recce makes.

| Anchor | Audience | What cannot be redone | Reads or uses |
|---|---|---|---|
| §audiences/diver | A diver documenting a wreck for cultural heritage | The season, the weather window, the boat | The Studio on a laptop on the boat; RAW photographs; a refractive camera model |
| §audiences/drone-crew | A drone crew surveying terrain before building | The crew on site, the permit, the light | GPS and RTK priors, control points, a survey's check points |
| §audiences/responder | A responder sending a robot into a place people should not enter | The time, and possibly the robot | A station beside the operator; the gap list as data; unseen marked as unseen |
| §audiences/enthusiast | An enthusiast modelling what they love: a car, a bike, a camera | The light, the clean car, the patience | The capture app, the preview, a share link |
| §audiences/agent-seller | An estate agent presenting a home to buyers who never visit | The empty flat, the afternoon | The capture app, a room in two runs, a walk-through share |
| §audiences/robot-planner | A robot's planner, such as robotics-lab's Mission Control | A mission's time | `gaps.json` and the capture-set format; never steers, only reads |
| §audiences/own-agent | A person's own AI agent | | The MCP tools: the engine's numbers, positions and verdicts |
| §audiences/viewer | Someone with a share link: a buyer, a friend, an archaeologist | | A browser only, no account; the "About this model" card |

The owner is the first person in every row: the first build is the owner's home with an iPhone
(brief §4).

## Promises

What Recce commits to delivering. Each promise is testable; the evidence that tests it is named.

| Anchor | Promise | Tested by |
|---|---|---|
| §promises/no-return-trip | Nobody goes back to a site for a gap Recce could have shown before they left | A room in two runs: the first run names gaps, the second closes them (RC-04 §11) |
| §promises/preview-keeps-up | The preview shows a run's gaps before the next run starts, and grows while the person shoots | The two latencies of RC-01 bet 1, measured in the first build ([RFC-0001](../rfc/RFC-0001-preview-budget.md)) |
| §promises/borrowed-power | The full pass runs on power the person did not have to buy, at a cost they saw before approving | RC-P7 and the cost estimate of RC-M4 |
| §promises/honest-datasheet | Every reconstruction that leaves Recce carries a datasheet whose statements hold against a reference | The tape-measure check on five room dimensions (RC-04 §11) |
| §promises/under-your-control | Photographs and models never leave the person's control unless they send them | Constraint C4 in [RC-TA](../adr/RC-TA.md) |

## Principles

How decisions are made when they are hard. Each is a promise to the person about how Recce behaves.

| Anchor | Principle | Where it comes from |
|---|---|---|
| §principles/preview-first | When speed and anything else conflict, the preview wins, except honesty about scale and coverage | owner, 2026-11-29 |
| §principles/say-what-is-unknown | Scale, frame, coverage and uncertainty are always stated; "size unknown" is a real answer | RC-03 §1; RC-P8 |
| §principles/laptop-alone | The laptop alone is a complete product; more machines make it faster, never different | brief §1 |
| §principles/ai-optional | AI is a layer, never a dependency; whatever it writes is checked against the engine | owner, 2026-11-27 |
| §principles/agent-equals-person | The person and the agent do the same things: one verb list for the palette, CLI, HTTP and MCP | RC-05 §1 |
| §principles/standard-terms | Standard domain terms come first; the mission words appear only beside them | brief, "Name and terminology" |
| §principles/no-cloud | There is no Recce-run service; a server is the person's own, at home or rented | RC-01, "What Recce refuses to be" |
| §principles/tuned-stays-private | Recipes and settings tuned on the owner's cameras live in a separate private repository | owner, 2026-11-26 |

## Not a product

Recce is not a cloud service, not a survey instrument, not the controller of robots or drones and
not dependent on AI (RC-01, "What Recce refuses to be"). A PRD that needs one of these is out of
scope or opens an RFC.

## Surfaces that need a PRD

A PRD argues for an experience a real user cares about. Plumbing is an RFC. These surfaces are in
the Studio today or planned; none of them has a PRD yet. The PRDs so far, such as
[PRD-0001 Large sets](PRD-0001-large-sets.md) (Draft), and the bar are in [the PRD index](index.md).

## Changelog

- **v0.1, 2026-12-23.** First version, lifted from RC-01, RC-02 and the brief.
