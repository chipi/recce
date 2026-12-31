# UXS-0001 Compare two passes in 3D

> **Status:** Draft. The first version is built.
> IA anchor: [IA §surfaces/live](RC-IA.md), the project page and its Passes list.
> **Visual fidelity:** checked against a running Studio with generated models, in both themes and in
> a narrow window. Not checked on a real project.
> **Boundary note:** this document says what is on screen. How two passes are fitted into one frame
> is behaviour, settled in [ADR-0034](../adr/ADR-0034-two-passes-share-a-frame-by-their-cameras.md).

The question the view answers: **what changed between two passes?**

## Around it

- The Passes list opens any pass read-only and shows one picture per pass.
- "Compare two passes" shows the two pictures and the recorded figures that differ. It says: "Only
  recorded figures are compared, not the models."

## The form

One large view, one camera, and a switch **A | B** that flips between the two models in place. A is
the older pass, B the newer. A small shift or a missing piece of surface jumps out when the model
changes under a still camera. The approved form (owner, 2026-12-29) is this switch first.

Later, as an option: the two side by side, with cameras that move together. It hides nothing and
still reads when the passes cannot be fitted, at half the size for each. A swipe line over one view
comes after that, if still wanted.

## Layout

```text
+-----------------------------------------------------------------+
| Compare in 3D                                                   |
| [ A | B ]  [ Dense mesh | Points ]  [Fit]               [Close] |
| A: 27 Dec, 14:02, older, shown      B: 28 Dec, 09:40, newer     |
+-----------------------------------------------------------------+
|                                                                 |
|                      model of A, or of B                        |
|                                                                 |
+-----------------------------------------------------------------+
| Lined up from the camera positions of 178 shared photographs.   |
| Figure            | A              | B                          |
| Placed            | 180 of 200     | 196 of 200                 |
+-----------------------------------------------------------------+
```

The numbers are examples. The view takes the window. A and B are told apart by letter, date and the
word "shown", never by colour alone.

**Narrow window:** the same, with the controls on two rows. What does not fit scrolls.

## The opening angle

The models open seen from where A was photographed, by the Live view's rule
([IA, the opening angle](RC-IA.md#the-opening-angle)). Without a fit, B stands in its own frame and
opens from where B was photographed. `F` returns there. A pass whose cameras do not load opens from
the usual direction.

## One frame for two passes

| Case | What the view shows |
| --- | --- |
| Fit found | A flip keeps the camera where it is. "Lined up from the camera positions of N shared photographs." |
| Some shared photographs disagree with the fit | The same, with how many are left out |
| Few shared compared with the larger pass (under half) | The same, with the count |
| No fit, and both passes at the phone's poses | "Both passes are in the phone's own frame." A flip keeps the camera where it is |
| No fit | One sentence: why, with the numbers, and which recorded figures differ. A flip still works; each model is framed by itself and keeps its own view |

A sentence for no fit reads: "These two passes cannot be lined up: their 12 shared camera positions
do not agree (error 0.42 of the camera spread, the limit is 0.2); they differ in placed and size."
The other reasons: fewer than three shared photographs, shared camera positions on a line, and a
pass that kept no camera positions.

A loose fit is itself news: one of the passes is wrong somewhere. The view does not say which.

The fit is made from cameras, not surfaces. A shift of a few millimetres between the models can be
the fit and not a change.

## What is compared

| Product | First version | Copy loaded |
| --- | --- | --- |
| Dense mesh | Yes, the default | The viewing copy: at most 40 MB and 1.5 million faces. A full mesh over 40 MB is not loaded |
| Points | Yes | The Studio's viewing copy: at most 3 million points |
| Splat | No | The full file only; two of them on a laptop are not measured |

- The same kind is shown on both sides.
- A kind neither pass has is disabled.
- Both models are loaded and one is drawn. A change of kind, and closing, release them.

## Figures under the view

The figures that differ, as in the dialog: workflow, settings, cameras, placed, the products, size,
focal length, dense points. No score and no "B is better": the person judges.

## No colour difference map

Left out. A colour by distance would mostly show the error of the fit, plus holes and noise. There
is no reference surface to say which pass is right.

## Entry, leaving, keyboard, themes

- Entry: the Passes list, "Compare two passes", tick two, **Compare**, then **Compare in 3D** in the
  dialog.
- Leaving: Close or `Escape` returns to the page and the pass that was open. Nothing is changed. A
  click or a drag that ends beside the view does not close it.
- Keyboard: `Tab` reaches every control, the arrow keys move within a switch, `A` and `B` flip, `F`
  fits the view to the model, `Escape` closes. Turning the model takes a pointer. The page under the
  view does not act on letter keys or `Escape`.
- Both themes: background, text and lines use the shared tokens.

## States

| State | On screen |
| --- | --- |
| Default | One model, the switch on A, the sentence of the fit, the figures |
| Hover | A button's background lifts; the view does not change |
| Active | The chosen side and kind are raised in their switches |
| Focus | A visible ring on the focused control |
| Disabled | A kind neither pass has |
| Loading | A line over the view: the pass, then the megabytes of its model |
| Copy being made | "The viewing copy of this pass's dense mesh is being made. It is shown here when it is ready." |
| Empty | "This pass has no dense mesh." or "This pass has no points." |
| Neither | "Neither pass has a dense mesh or points." |
| Error | The side says why and offers "Try again". The other side works |

Not lined up is not an error. It is a sentence under a view that works.

## Acceptance criteria

- [x] Two passes of one set of photographs open lined up, and a flip moves nothing but the model.
- [x] Two passes with no fit open with a sentence and a view each.
- [x] A pass that lacks the chosen kind says so, and the other is still shown.
- [x] The view changes nothing in either pass.
- [x] Every control works from the keyboard in both themes. (2026-12-31, one project, in a test
      browser: the passes are picked with Enter and Space, the two dialogs keep the focus, the A/B
      switch moves with the arrow keys, Escape closes; every focused control shows its ring.)
- [ ] Memory and load time are recorded for the largest project at hand.

Measured on generated models only: two meshes of 1.5 million faces each (30 MB a file), from a
Studio on the same machine (Apple M4 Pro, 48 GB, headless Chrome on Metal). Both are loaded within
0.8 s. While they are open the browser's page holds about 0.1 to 0.4 GB more, and its GPU process
about 0.1 GB more.
