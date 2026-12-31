# UXS-0002 The plan before the next pass

> **Status:** Draft. The first version is built.
> IA anchor: [IA §surfaces/plan](RC-IA.md#the-plan-before-the-next-pass), in the Live view and on the
> phone.
> **Visual fidelity:** checked against a running Studio with generated passes over two rough surfaces
> of real sets, with made-up evidence: the Studio in both themes, the phone's page in a narrow window
> and the app's block in a simulator test. Not checked on a real project or on a phone.
> **Boundary note:** this document says what is on screen. Which places are named, and when one is
> fixed, is behaviour: [ADR-0037](../adr/ADR-0037-a-pass-brings-a-rough-surface-with-its-evidence.md)
> and [ADR-0038](../adr/ADR-0038-a-side-never-photographed-is-told-from-the-cameras.md).

The question the plan answers: **where do I go next, and why?**

## Tokens

| Token | Dark | Light | Used for |
|---|---|---|---|
| `--plan-weak` | `#ffb000` | `#f0a000` | Measured: the tint, regions, the arc, open marks. Amber, never the error red |
| `--plan-stand` | `#5ee0a0` | `#0f9d5a` | Suggested spots and their arrows; fixed places and their marks |
| `--plan-photo` | `#7cc4ff` | `#1f7ad6` | The photographs |
| `--plan-seen` | `#ffffff` | `#161a21` | The photographs that see the chosen task |
| `--plan-ink` | `#171002` | the same | Numbers on a mark |

The app draws the same meanings with its own `warn`, `truth` and `accent`.

## Layout

```text
Studio                                      Phone page
+--------------------------+-------------+  +----------------------+
|        [Plan] [Fit] ...  | Next capture|  |                      |
|                          | (1) Do ...  |  |   surface, marks     |
|    surface, marks        | (2) Do ...  |  |          [Whole plan]|
|                          | (3) Do ...  |  +----------------------+
| [photographs that see 1] | Show all    |  | legend               |
| legend                   |             |  | (1) (2) (3) Show all |
+--------------------------+-------------+  | card of one task     |
                                            | [        Next       ]|
                                            +----------------------+
```

## The parts

| Part | Form |
|---|---|
| Surface | Unlit, its own colours, both sides; a weak part is mixed 42% towards amber, so that the picture stays readable |
| Region | A dashed circle as large as the place, faintly filled, facing the viewer |
| Mark | A disc with the card's number, one size on screen (26 px; 38 px on the phone); marks that would cover one another are moved apart, with a line to where they belong |
| Arc | A band at the height the camera was held, open where the photographs are |
| Spot | A dot of one size with a short arrow towards the subject |
| Card (Studio) | The number as a disc, what to do in bold, why, where; the chosen one has an amber edge |
| Fixed | The mark green with a tick; in the panel a line "Fixed: ..." |

**Legend.** It names only what is drawn: "Your photographs", "Those that see this task", "Measured:
few photographs see it, or from one direction" (without a rough surface, "Measured: needs more"),
"Suggested: stand here", "Fixed since the pass before".

**The app's picture from above.** Across the block, 4:3, the pass's points in their colours, regions,
the arc, photographs, spots, and numbers of 30 pt. North of the frame is up; it names no compass
direction. A legend under it, on one line where it fits.

## States

| State | On screen |
|---|---|
| Default | The plan open or closed by its own rule; three marks, their cards, the legend |
| Hover | A card gets an amber edge; its mark grows and lifts |
| Active | The chosen card has an amber bar; the photographs that see it stand under the view |
| Focus | A visible ring on the focused mark, card or button; a focused mark lifts as on hover |
| Disabled | No Plan switch where there is nothing to draw; measuring is off while the plan is open |
| Loading | The cards, and a line: "Loading the surface · 1.2 of 2.7 MB" (the Studio: "Loading the plan's surface") |
| Empty | The pass's sentence where nothing is left to do; no marks beside what was fixed |
| Error | The cards stand, with the marks where they are and a sentence that the model did not load |

| Without | On screen |
|---|---|
| A rough surface | The marks over what the view draws; on the phone's page over the points |
| A known up | No spots, no arc and no view from above |
| A Studio that serves the page | The app shows the cards alone |

## Acceptance criteria

- [x] A mark carries the number of its card, in the Studio, on the phone's page and in the app's picture.
- [x] Measured and suggested are told apart by colour and by the legend's words.
- [x] With more than three tasks, three are marked until "Show all".
- [x] The cards are readable while the surface loads.
- [x] The phone's page stays under 5 MB with a surface of 120,000 triangles.
- [x] Every control works from the keyboard in both themes. (2026-12-31, one project, in a test
      browser: P switches the plan, Tab reaches all 86 controls of the page, each shows its ring,
      Enter on a card moves the view.)
- [ ] Read outdoors on a phone, on a real project.

Measured on generated passes, from a Studio on the same machine: the phone's page loads 3.7 MB with a
surface of 2.7 MB (61,000 vertices, 120,000 triangles) and 1.7 MB with one of 0.6 MB, without
compression; the surface is drawn about 1.1 s and 0.3 s after the page is asked for. Throttled in the
browser to 250 KB/s with 200 ms of latency, the larger one shows its cards after 4.6 s and is drawn
after 19 s.

## Accessibility

- Every mark and card is a button, reached with the keyboard, named with its number and what it asks.
- A number joins a card and its mark; colour is never the only sign: fixed has a tick, suggested is a
  dot with an arrow and named in the legend.
- The flight to a place is immediate where the system asks for less motion.
- On the phone's page the numbers under the model are 44 px targets and "Next" is 56; a mark on the
  model is 38 px, and its number is also one of the 44 px ones.
