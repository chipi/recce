# UXS-0001 Compare two passes in 3D

> **Status:** Draft
> IA anchor: [IA §surfaces/live](RC-IA.md), the project page and its Passes list.
> **Visual fidelity:** drafted from text. Nothing here runs yet.
> **Boundary note:** this document says what is on screen. How two passes are fitted into one frame,
> and the keys and camera motion, are behaviour. They are sketched at the end and go to an RFC
> before building.

The question the view answers: **which pass is better, and where?**

## Today

- The Passes list opens any pass read-only and shows one picture per pass
  (`apps/studio/src/lib/live/PassesPanel.svelte`).
- "Compare two passes" shows the two pictures and the recorded figures that differ. It says: "Only
  recorded figures are compared, not the models."
- One viewer draws one pass at a time (`apps/studio/src/lib/scene.ts`).

## Three ways to look

| Way | Good at | Weak at | When |
| --- | --- | --- | --- |
| Side by side, cameras move together | Nothing hides anything. Still works when the passes cannot be fitted | Each half is small. The eye jumps | **First** |
| A/B switch in place | Small shifts and missing surface jump out. Full size | Needs a good fit | Second |
| Swipe line over one view | One surface, a border exactly where you look | Needs a good fit. Fights with drag to turn | Later, if still wanted |

**First: side by side.** It is the only one that stays honest when the fit is poor or impossible.

## Layout

```text
+-----------------------------------------------------------------+
| Compare   A: 27 Dec 14:02    B: 28 Dec 09:40 (newest)    Close  |
| Show: [Dense mesh] Splat  Points        [x] Cameras together    |
+--------------------------------+--------------------------------+
|                                |                                |
|          model of A            |          model of B            |
|                                |                                |
+--------------------------------+--------------------------------+
| Figure            | A              | B                          |
| Placed            | 180 of 200     | 196 of 200                 |
| Settings changed  | ...            | ...                        |
+-----------------------------------------------------------------+
| B placed into A's frame from 178 shared photographs             |
+-----------------------------------------------------------------+
```

The numbers are examples. A is the older pass, B the newer.

**Narrow window** (too narrow for two usable views): one view and an `A | B` switch above it. The
camera stays put. The table goes under the view. Only the pass shown is drawn.

## One frame for two passes

A set of photographs alone gets its own place, turn and size in each pass. The photographs that
both passes placed give the link: their camera positions are fitted by a similarity (move, turn,
scale). The code for this exists: `similarity` in `src/recon/service/pass_cameras.py`. Today it
brings the preview onto a pass.

| Case | What the view shows |
| --- | --- |
| Fit found | Cameras together is on. The line says how many photographs were used |
| Fewer than three shared, or they lie on a line | "These two passes cannot be lined up: too few shared photographs." Two views, each turned alone |
| Fit too loose (error above 0.2 of the camera spread, the code's limit) | The same, with "their camera positions do not agree" |
| Few shared compared with the larger pass | Lined up, with a warning and the count |

A loose fit is itself news: one of the passes is wrong somewhere. The view does not say which.

The fit is made from cameras, not surfaces. A shift of a few millimetres between the models can be
the fit and not a change. The view says: "Lined up from camera positions."

## What is compared

| Product | First version | Copy loaded |
| --- | --- | --- |
| Dense mesh | Yes, the default | Viewing copy: at most 40 MB and 1.5 million faces |
| Points | Yes | The Studio's viewing copy: at most 3 million points (the phone's: 500,000) |
| Splat | Yes, if the memory test below passes | The full file today. The phone's copy of at most 400,000 splats exists; the Studio does not load it |

- The same kind is shown on both sides.
- A pass without that kind shows an empty half: "This pass has no splat."
- If neither has it, the choice is disabled.
- Sparse points and cameras are the fallback when a pass has nothing else.

## Memory on a laptop

Two models are loaded, so about twice the memory of one view. Only the chosen kind is held; a
change of kind releases the old one. **Not measured:** two dense meshes or two splats on a laptop.
Measure before building the splat choice.

## Figures beside the view

Photographs placed, settings that differ, workflow, focal length verdict, size (known or not),
dense points, faces, which products were made, failed or carried. Only what a pass records. No
score and no "B is better": the person judges.

## No colour difference map

Left out. A colour by distance would mostly show the error of the fit, plus holes and noise. There
is no reference surface to say which pass is right. It can return when both passes share a measured
size and frame, and the error of the fit is shown beside it.

## Entry, leaving, keyboard, themes

- Entry: the Passes list, "Compare two passes", tick two, then **Compare in 3D** in the dialog.
- Leaving: Close or `Escape` returns to the page and the pass that was open. Nothing is changed.
- Keyboard: `Tab` reaches every control. `A` and `B` pick the view or side. `T` toggles cameras
  together. `Escape` closes.
- Both themes: background, text and lines use the shared tokens. A and B are told apart by letter
  and date, never by colour alone.

## States

| State | On screen |
| --- | --- |
| Default | Two models, cameras together, figures |
| Hover | A control lifts; the views do not change |
| Active | The chosen kind and the toggle are filled |
| Focus | A visible ring; the focused view has a border |
| Disabled | A kind neither pass has; "Cameras together" when there is no fit |
| Loading | Each half has its own "Loading" line. The first to arrive is drawn |
| Empty | "This pass has no dense mesh." |
| Error | One failed: its half says why and offers "Try again". The other works |

Not lined up is not an error. It is a sentence above two working views.

## Acceptance criteria

- [ ] Two passes of one set of photographs open lined up, and turning one turns the other.
- [ ] Two passes with no fit open with a sentence and two independent views.
- [ ] A pass that lacks the chosen kind says so, and the other is still shown.
- [ ] The view changes nothing in either pass.
- [ ] Every control works from the keyboard in both themes.
- [ ] Memory and load time are recorded for the largest project at hand.

## Behaviour, for the RFC

Where the fit is computed (Studio service or browser), how one camera drives two views, and whether
one renderer draws both halves.

## Open questions

| Question | Recommendation |
| --- | --- |
| Side by side first? | Yes |
| Which pass is A? | The older. B is the newer. No swapping in the first version |
| Splat in the first version? | Only after the memory test. Mesh and points are enough to start |
| Compare an earlier pass with any other, not only the newest? | Yes. The list already ticks any two |
| Keep the figures-only dialog? | Yes. It is quick and needs no loading |
