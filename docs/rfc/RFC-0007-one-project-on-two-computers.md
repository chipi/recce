# RFC-0007: One project on two computers

> Status · Draft v0.1 · 2026-12-23
> TA anchor · [RC-TA §components/studio-engine](../adr/RC-TA.md) · §stack/stores
> Related · [RC-03 §3](../photogrammetry/concept/RC-03-data-catalog.md) · [RC-04 §3.1](../photogrammetry/concept/RC-04-technical-architecture.md)
> Closes into · ADR (pending)
> Why this is an RFC · A project is a folder, a catalog and a server's working set; three plausible ways to keep two computers in step trade simplicity against the risk of losing a change.

## The question

How does one project stay in step on a laptop and a home machine?

A project is a folder the person can copy. The catalog is rebuildable from the files except for what only it holds (develop settings, typed dimensions, notes, history). The Recce server keeps job records, the working set by hash and results; the catalog stays in the project folder.

## Use cases

- The person captures on the laptop in the field and reviews at home on a desktop.
- A job's results come back to whichever Studio next reaches the server.

## Goals

- No change lost; a conflict is shown, not silently resolved.
- A project still copies as a folder.

## Constraints

C2, C4 (the sync moves no original except as the person copies the folder), C8.

## Proposed approach

Treat the catalog as a log of changes (`history` already records who changed what and when) and merge two catalogs by replaying each side's log over a shared base, flagging conflicting edits. Files merge by hash. *(proposed; the shape is open)*

## Alternatives considered

- **One active computer at a time; move the folder.** Simplest and loses nothing; it fails the field-then-home flow when both are in use.
- **A folder-sync tool the person already runs.** No Recce code; it risks a SQLite catalog changed on both sides.
- **The Recce server hosts the project.** Gives one source of truth; it contradicts the laptop alone being complete and puts the catalog off the person's disk.

## Trade-offs

Log merging is the only option that keeps both sides editable and the folder portable; it is also the most code.

## Open questions

- Which catalog tables are log-shaped and which hold state?

## Closing evidence

Two computers edit the same project (develop settings on one, a typed dimension on the other), then reconcile, with the result checked for loss; run with the owner's first real project.

Closing gate: owner captures.

## How this closes

An ADR naming the sync model; the catalog's schema version rises if it needs a log.

## Links

- [RC-01, The project format](../photogrammetry/concept/RC-01-vision.md)
