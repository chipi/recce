# RFC-0017: Photo identity in outgoing documents

> Status · Draft v0.1 · 2026-12-23
> TA anchor · [RC-TA §contracts/engine-api](../adr/RC-TA.md) · §constraints/C4
> Related · [RC-03 §1, Identifiers](../photogrammetry/concept/RC-03-data-catalog.md) · [Gap-list interface](../reference/gap-list-interface.md)
> Closes into · ADR (pending)
> Why this is an RFC · A file name is content and can say something private; a hash is anonymous but unreadable to a person and a planner, so the identity a document carries has alternatives with real costs.

## The question

Does an outgoing document (the gap list, the datasheet, a share's About card) name a photograph by its file name with its sha256 beside it, or by an opaque id, so that no file name leaves the project?

RC-03 §1 draws the file name with the sha256 beside it, in the gap-list design's style (`DSC_6487.JPG`); telemetry carries only the hash because a home scan's "kids bedroom.heic" says something. The second option changes the gap-list design agreed with robotics-lab.

## Use cases

- A gap card tells a person to stand where `DSC_6487` was taken.
- A share's limits section refers to photographs by number.
- A planner reads `gaps.json` and matches photographs to its own log.

## Goals

- A person can find the photograph a document means.
- No private file name leaves the project in a document that travels.

## Constraints

C4, C3. The gap-list format is shared with robotics-lab and changes only together.

## Proposed approach

Keep the file name and the sha256 inside the project and its own Studio, and let a document that leaves the project (a share, a document sent to a rented agent, telemetry) carry numbers or hashes only. A document for the same person's planner keeps the name. *(proposed)*

## Alternatives considered

- **File name plus sha256 everywhere (the current draft).** Readable; leaks names.
- **An opaque `img-` id everywhere.** Leaks nothing; a person cannot find the file without Recce, and the gap-list design changes.
- **The hash alone.** Unambiguous and unreadable.

## Trade-offs

A split by audience keeps the gap card readable and the share clean; it means two identities per photograph to keep in step.

## Open questions

- Which documents count as leaving the project: a gap list for a robot on the owner's own network?

## Closing evidence

The first gap list consumed by robotics-lab's planner and the first share, each read for what a file name reveals and what the reader needs to find a photograph.

Closing gate: owner captures.

## How this closes

An ADR naming which identity each outgoing document carries; the gap-list design and RC-03 §1 follow.

## Links

- [RC-03 open item 5](../photogrammetry/concept/RC-03-data-catalog.md)
