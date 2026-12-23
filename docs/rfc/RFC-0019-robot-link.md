# RFC-0019: The robot link

> Status · Draft v0.1 · 2026-12-23
> TA anchor · [RC-TA §components/station](../adr/RC-TA.md) · §contracts/engine-api
> Related · [RC-01, Surfaces](../photogrammetry/concept/RC-01-vision.md) · [Robotics-lab contract](../reference/robotics-lab-contract.md) · [Gap-list interface](../reference/gap-list-interface.md)
> Closes into · ADR (pending)
> Why this is an RFC · A robot over a weak link and a person's laptop have different back-pressure and hazard needs, and the transport and the rules for unseen against unsafe have plausible alternatives that the owner and robotics-lab decide together.

## The question

How do selected photographs travel from a robot over a weak link to a station, what happens at back-pressure, and what rules separate unseen from unsafe?

The shape proposed on both sides (2026-11-27, not yet decided by the owner): a capture run is a group of capture steps in the robot's plan; the robot keeps every frame, sends selected photographs with poses during the run, and the full set follows; the station sits beside Mission Control; the gap list returns as `gaps.json`; Recce never steers the robot.

## Use cases

- A small robot enters a building after a fire and sends a reduced set over a radio link.
- A planner reads the gap list at the end of the run and plans the next one.

## Goals

- The operator sees the inside within the hour, with the unseen parts marked as unseen.
- A run's time budget is met by the preview.

## Constraints

C3, C6, C8. Recce says what is unseen; whether it is unsafe is the robot's and the operator's judgement.

## Proposed approach

Reuse the capture-set format and the engine API for the photographs; add a robot-side selection rule (a rate, or a new frame when the pose has changed enough) and a back-pressure signal from the station; take the hazard wording with robotics-lab. *(proposed)*

## Alternatives considered

- **Send everything over the link.** Rejected for a weak link; it starves the run.
- **Send nothing until the robot returns.** Safe; it loses the in-run preview, which is the point.
- **Put the station on the robot.** An option for dropped links, not the first shape.

## Trade-offs

Selection on the robot saves the link and risks dropping the one frame the preview needed.

## Open questions

- Which transport: HTTP to the station, or a robot-native message bus bridged to it?
- Who owns the hazard wording?

## Closing evidence

A real robot run (robotics-lab's first capture sets from its D435f) through the station with the proposed selection rule: the share of the preview's gaps found in-run against after the run, and the link's use.

Closing gate: owner captures (robotics-lab's first real capture sets).

## How this closes

ADRs: the transport and back-pressure rule; the hazard wording, agreed with robotics-lab.

## Links

- [Robotics-lab contract](../reference/robotics-lab-contract.md)
