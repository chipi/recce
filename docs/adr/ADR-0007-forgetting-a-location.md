# ADR-0007: A location whose disk is gone for good is forgotten, not moved

**Status:** Accepted.
**Date:** 2026-12-25
**TA anchor:** [RC-TA §components](RC-TA.md#components)

## Context

[ADR-0006](ADR-0006-where-a-catalogs-parts-live.md) refuses to work without a location that is not
connected, and refuses to move from one. A disk that is gone for good therefore leaves a catalog
that takes no capture or import.

## Decision

The person may forget such a location, typing the catalog's name. It adds to ADR-0006 and changes
none of it.

- Only a location that is not connected, with no move open and its `<uid>` folder not there.
- Nothing is moved or deleted. The location goes back inside the projects.
- `<catalog>/forgotten.json` records what was expected there, written before anything changes.
  Photographs keep their rows, marked `missing` since that folder; reconstructions there are `lost`.
- Nothing is ever written to the forgotten disk, its marker included.
- A disk seen again is offered: a verified copy of what the catalog still expects and lacks, never
  over a file that is there, or leave it. Nothing happens by itself.

## Alternatives considered

- **Point the location at another folder by hand.** Rejected: the catalog would read an empty folder
  as one that holds its files, with no record of what is absent.
- **Delete the rows of the missing photographs.** Rejected: adding the same files again could not
  repair them, and a returned disk would hold files nothing asks for.
- **Rewrite or remove the marker when the disk returns.** Rejected: a copy of the catalog may still
  name that folder.

## Consequences

- A copy of the catalog made earlier still names the folder and reads it as a copy does.
- Depth and confidence maps come back from that disk only: a card does not hold them.
- Deleting the catalog with its files leaves a forgotten disk's files where they are.
