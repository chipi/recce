# RC-00 — Introduction

**Version:** 0.2 · Draft
**Date:** 2026-12-22

---

## What this package is

The concept package says what Recce is, why it has the shape it has, and what the build starts
from. Recce is an open-source photogrammetry engine and studio that shows, while the place is
still in reach, what a capture has covered and what it is missing, then finishes the
reconstruction on whatever power the person can reach, their own or rented, and hands it over with a datasheet that states its limits.

The package was written after Step 0, in which eleven of the thirteen planned prototypes tested the
technology on public datasets and seven mock-ups worked out the product with the owner. Every
measured number it cites comes from one of them; a number marked proposed is a starting value,
not a measurement.

## How to read it

| If you want | Read |
|---|---|
| The idea, in a few pages | [RC-02 Project Concept](RC-02-project-concept.md) |
| What Recce is for and how it feels to use | [RC-01 Vision](RC-01-vision.md) |
| To write code that reads or writes Recce's data | [RC-03 Data Catalog](RC-03-data-catalog.md) |
| To build the engine, the Studio, the capture app or a worker | [RC-04 Technical Architecture](RC-04-technical-architecture.md) |
| To build a screen | [RC-05 Design System](RC-05-design-system.md), with the mock-ups as reference |
| The owner's decisions and where the project came from | [Brief](RC-brief.md), §0 and §4 |
| The evidence behind a number | The [Step 0 close-out](../../wip/step0-closeout-2026-11-27.md) and the prototype's README |

Read in order, the package goes from why (RC-01, RC-02) to what (RC-03) to how (RC-04, RC-05).

## The documents

| Document | Status | Says |
|---|---|---|
| RC-00 Introduction | This page | How to read the package |
| RC-01 Vision | v0.12 | Every capture is a one-time chance; the preview first; five use cases; the bets |
| RC-02 Project Concept | v0.1 | The whole project on a few pages |
| RC-03 Data Catalog | v0.1 | Conventions, the capture set, the project on disk, the reconstruction model, the datasheet, the gap list, quality numbers |
| RC-04 Technical Architecture | v0.1 | The stack, where things run, the preview pipeline, the capture app, libraries, the first build |
| RC-05 Design System | v0.1 | Principles, tokens, type, the 3D scene's grammar, components |

Three working documents sit beside them: the [brief](RC-brief.md) (the record of the owner's
decisions and the prototype plan), the [architecture sketch](RC-architecture-sketch.md) (how the
architecture's shape was reached; RC-04 holds where the two differ) and the
[use cases](RC-use-cases.md).

## Words

Recce uses the standard terms of photogrammetry first: capture set, capture run,
reconstruction, quality report, gap list. Its own mission words appear only beside them: a
*sortie* is a capture run, the *debrief* is the quality report, the *brief for the next sortie*
is the gap list. Scale is always one of four states (RC-03 §1), and "size unknown" is a real
answer.

## The prototypes and mock-ups

| Prototypes (RC-P1 to RC-P13) | Mock-ups (RC-M1 to RC-M7) |
|---|---|
| The eleven that ran live in `prototypes/RC-P<n>-<slug>/`, each with a README stating its "proven when" criterion and its result, and most with what it did not cover; RC-P7 and RC-P11 have no folder yet | Live in `mockups/RC-M<n>-<slug>/`, each with the owner's verdict per concept |
| Nine proven, one partly, one not proven, two in the build (RC-P7 distribution, RC-P11 the capture app) | Seven built, every concept kept; RC-M8 (the phone's capture view) follows the capture app |

Where the package and a prototype's README disagree about a measurement, the README holds and the
package is corrected.

## How this package was made

The owner set the direction in conversation; an AI coding agent working for the owner wrote the prototypes,
the mock-ups and these documents; an advisor model reviewed each document as it was finished, and
the owner decided what the reviews raised. Decisions are dated and attributed in the brief.

## What is not in this package

- **The live lidar scout**, a sister product with its own vision
  ([LL-01](../../live-lidar/concept/LL-01-vision.md)).
- **Formal specifications** (PRDs, RFCs, ADRs, UX specs). They come with the build, in
  `docs/prd`, `docs/rfc`, `docs/adr` and `docs/uxs`.
- **Data.** No dataset or capture is in the repository; they live in a local cache
  (`RECCE_DATA_DIR`).
- **Tuned recipes and per-device settings**, which go to a separate private repository, not yet created.
