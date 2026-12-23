# RFC-0018: The structured model's format

> Status · Draft v0.1 · 2026-12-23
> TA anchor · [RC-TA §components/preview-engine](../adr/RC-TA.md) · §contracts/engine-api
> Related · [RC-03 §4.2](../photogrammetry/concept/RC-03-data-catalog.md) · [Step 0 close-out, RC-P13](../reference/step0-closeout-2026-11-27.md)
> Closes into · ADR (pending)
> Why this is an RFC · RC-P13's description is one tool's starting point; the format that every tool, agent and exporter reads has alternatives (a Recce schema, an existing building or scene standard) and fixes what a measured, inferred or unknown element means.

## The question

What format describes a structured model (walls, floors, openings, terrain, buildings) in which every element is measured, inferred or unknown with a sigma?

RC-P13 wrote one tool-neutral description (`scene.json`) and drove Blender from it. It was partly proven: a room met 13 of 13 dimensions, a cave 11 of 17 and the buildings 31 of 49 at IoU 0.5 against 80% needed.

## Use cases

- An agent builds a model of a room from a reconstruction and a line of description.
- A tool other than Blender reads the same description.

## Goals

- Every element carries a source and an uncertainty.
- Nothing tagged measured lacks support in the reconstruction.

## Constraints

C3, C8 (the engine owns the format; a tool adapts to it).

## Proposed approach

Start from RC-P13's `scene.json` and make it a versioned schema with the three tags, a sigma and the supporting evidence per element; add a second consumer before the format is called settled. *(proposed)*

## Alternatives considered

- **An existing standard (a glTF extension, IFC or CityJSON).** Not evaluated; each carries conventions Recce's three tags would extend.
- **Keep RC-P13's file as it is.** Fast; it has one consumer and no schema.

## Trade-offs

A schema of our own is exact for the tags and isolated; a standard is shared and loses the tag semantics unless extended.

## Open questions

- Which of the three segments (room, cave, drone and buildings) sets the schema's shape first?

## Closing evidence

Two consumers reading one description, each checked against the same reference: the room against the Faro scan and a second tool beside Blender.

Closing gate: the first build that needs a structured model. RC-03 §4.2 says the format follows that build.

## How this closes

An ADR naming the format and its schema version.

## Links

- [RC-P13 README](https://github.com/chipi/recce/tree/main/prototypes/RC-P13-structured)
