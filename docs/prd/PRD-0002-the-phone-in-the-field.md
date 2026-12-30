# PRD-0002 The phone in the field

> **Status:** Draft
> Sources: the owner's decision of 2026-12-30; [ADR-0022](../adr/ADR-0022-a-pass-delivers-what-succeeded.md),
> [ADR-0033](../adr/ADR-0033-a-pass-may-make-only-cameras.md),
> [ADR-0034](../adr/ADR-0034-two-passes-share-a-frame-by-their-cameras.md),
> [ADR-0036](../adr/ADR-0036-a-paired-phone-may-start-and-stop-passes.md); the code named below.
> Anchors: [PA §audiences/enthusiast](RC-PA.md), [§audiences/diver](RC-PA.md),
> [§promises/no-return-trip](RC-PA.md), [§principles/say-what-is-unknown](RC-PA.md)

**Why this is a PRD.** It argues for what a person does with a phone at the place they photograph.
The routes and the figures behind it are in [RC-TA](../adr/RC-TA.md#contractsengine-api).

## The idea

The phone is a field device. The person is at the place, with a phone, a camera or a GoPro. They
send photographs, start a first look or a pass, look at the result there, and the phone tells them
**what to do better before the next pass**. Once they have left, a gap costs a return trip.

Most sets are camera or GoPro photographs with no live preview. The loop works for them.

## The loop

| Step | On the phone |
| --- | --- |
| Send | Capture, Photographs or Video |
| Run | Make a first look, or Full pass |
| Look | View results |
| Improve | **Before the next pass** |
| Again | Capture or Photographs, then Full pass, from the same block |

## What is built

[Before the next pass](../uxs/RC-IA.md#before-the-next-pass), from what a finished pass holds: at
most three things to do, why, a photograph with the place circled, what changed since the pass
before, and a plain sentence when nothing is left. The Studio says the same things in the same
words.

The places come from a rough, coloured surface that every camera solve of photographs brings along,
with how many photographs see each part and from how wide an angle
([ADR-0037](../adr/ADR-0037-a-pass-brings-a-rough-surface-with-its-evidence.md)). It is there
after a first look as after a full pass.

- Where the photographs go round a subject and leave a side out, it says so and offers to fill it
  ([ADR-0038](../adr/ADR-0038-a-side-never-photographed-is-told-from-the-cameras.md)).
- It never says more than was measured. Where only the reason is known, it says no place.
- "Fixed" is said of a place only when new photographs look at it and the new pass no longer names
  it. Otherwise it "cannot be compared".
- The things to do are drawn in 3D, in the Studio and on the phone
  ([the plan](../uxs/RC-IA.md#the-plan-before-the-next-pass)): the rough surface with its weak
  parts tinted, a numbered region at each place, spots a step to either side (suggested), and the
  photographs; on the phone's block also as a picture from above.

**It is one thing.** Once a pass stands, the report, the Studio's Live page and what an agent reads
show these same things, and nothing else asks for photographs: not the live preview's gap list, not
a finding, not a line of the report. The preview's list is the advice while photographs are newer
than the pass, in the view that watches them arrive
([RC-IA](../uxs/RC-IA.md#before-the-next-pass)). The advice is worth as much as the model (owner,
2026-12-30).

## What is left out

| Left out | Why |
| --- | --- |
| The plan drawn on a map, on the phone and in the Studio's view | The drawing is not agreed |
| Words for a direction ("the left end") | Nothing measures which end is left for the person |
| Parts never photographed, other than a side of a subject walked round | The surface stands only where the solve has points. A side is told from the cameras; a top, an underside or what was hidden behind something is not |
| Places after a pass that kept no rough surface | An earlier pass, or too few points; the block says so |
| Blurred or dark photographs that were placed, holes as a share | Those findings are not yet checked on real sets |
| Whether a place is hidden from a photograph | The pictures are chosen by position and lens alone |
| Notes, scores, settings | One block |

## Success

| Measure | How it is seen |
| --- | --- |
| The person can do each thing without the Studio | Asked of the owner at a place |
| A thing done is called fixed by the next pass | Two passes of one set, shot by the owner |
| Nothing is said that the person finds to be wrong | The owner reads the block against the model |

## Sharpest threat

The sharpest threat: a confident instruction about a place that does not need it (background, sky,
a part out of reach). The person walks, shoots, waits for a pass, and learns to ignore the block.
The places come from limits that are first guesses ([the findings](../uxs/RC-IA.md#the-full-passs-findings)),
and no one has followed the block at a real place yet.
