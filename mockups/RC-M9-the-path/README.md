# RC-M9 — The path

**Shows:** the six steps of [PRD-0003](../../docs/prd/PRD-0003-from-photographs-to-a-finished-result.md), from
photographs to a finished result, on a desktop and on a phone, for three real projects: a courtyard, a drone set
of a park and a kitchen table. A design proposal to be criticised. Nothing computes.

- Six steps always in view: Photographs, Align, Scope, Shape, Colour, Finish. Each asks its one question and has
  one blue way on and a way back.
- Every state of every step: Not yet, Running, Waiting for you, Done, To be made again, Failed.
- Align carries the advice, at most three things to do, numbered on the rough surface; the park shows the case
  where nothing more is needed. On the phone it is the fullest screen.
- Scope: a proposed box; corner handles and select and delete on the desktop, two fingers on the phone.
- Layers over one view; what is not made yet is greyed, with the step that makes it.
- Going back: a change asks first and says what is made again, what is kept, and that nothing is lost.
- A new project asks: a recipe, or step by step? The list of projects puts the waiting ones first.
- Phone, step 1: what is sent now and later, mobile data, and what is only on the card.

## Open it

```bash
open mockups/RC-M9-the-path/index.html
```

No server, no build, no network. The striped bar at the bottom is **not part of the design**: it switches the
project, the device, the theme and the state of the step on screen. A view is also a link:
`?project=park&step=2&device=phone&theme=light&state=failed&screen=report` (`screen` is `list` or `report`;
`sheet=new` or `sheet=cost` opens a question).

Desktop is drawn for a window 1280 px wide or more; the phone frame is 390 x 844.

## Pictures

The pictures are not in git. Without them the page shows labelled grey boxes. Put them in `shots/`, which git
ignores, as `<project>-<view>.png`, project `courtyard`, `park` or `table`. They are screenshots of a running
Studio on its dark background.

| View | Size | The Studio shows |
|---|---|---|
| `colour`, `colour-top` | 936 x 708 | The textured model; the same from above |
| `points`, `points-top` | 936 x 708 | The sparse points; the same from above |
| `points-cameras` | 936 x 708 | The points with the cameras |
| `cameras` | 936 x 708 | The model with the camera pictures |
| `plan` | 936 x 708 | The rough surface with the plan: amber weak parts, green places to stand |
| `strip` | 1500 x 176 | The row of photograph thumbnails |

The box, the numbered marks and the thumbnails are placed by pixel position, so a picture from another angle
needs the positions in `index.html` changed.

## What is real and what is not

| Shown | Status |
|---|---|
| Pictures | Real: the three projects in a Studio. The park has no rough surface, so its `plan` picture is the model |
| Advice, photograph counts, matched points, errors, triangles, file sizes, the park's GPS figures | Real: each project's newest full pass. The advice is shortened in places |
| Grey model of step 4 | **Stand-in**: the textured picture under a grey filter. No lit grey render exists |
| Quick shape | **Stand-in**: the same picture, blurred |
| Splat | **Stand-in**: the textured picture, softened, and labelled as such |
| Looks of step 5 | **Stand-in**: brightness and contrast filters |
| Box, handles, stray part, marks | **Drawn** over the pictures by hand; the box is not fitted by anything |
| Running times, progress, "how fine" times | **Made up**, and labelled "example time". The PRD leaves the quick shape's time to a measurement |
| Pass history | **Made up**, and labelled "example history" |
| Failure reasons, recipe names, sending sizes | **Made up**; the sizes scale the PRD's figures for one set |
| Camera, saving, links | Nothing happens |

## Choices the PRD does not make

| Choice | Alternative |
|---|---|
| The steps run across the top, each with its number and state | A rail at the side |
| A step's question and actions sit in a panel at the right of the picture | A bar under the picture |
| Step 1 replaces the model with a grid of photographs, newest first | A strip under the model, as today |
| A change that costs later work asks first, in one sheet | Change at once and offer to undo |
| While the fine shape runs, "Go on with the quick shape" leads to Colour | Colour stays closed until the fine shape is there |
| A step with a result can be left with "go on" even when it is to be made again | It must be made again first |
| Looking at another step never runs it; "go on" does | Opening a step starts it |
| Colour offers three looks: as photographed, evened out, lighter | Sliders, or the Studio's Develop controls |
| Three settings of fineness: light, normal, fine | A slider, or a triangle count |
| Closing holes: leave them, small ones, all | One switch |
| Files are GLB, OBJ and PLY points; the phone offers a link, a picture and a film | Every format on the phone too |
| The report replaces the view and panel while open | A panel beside the model |
| On the phone, Align shows the picture and the advice before the state of the step | The state first, as in the other steps |
| "Where to stand" is a layer switch in Align, beside Points and Photographs | The plan is always drawn in Align |
| "From above" is a switch beside the layers | Turning the view only |
| The offer "use this for the next ones too?" follows a change of fineness or look, not of the box or the photographs | After every change |

## Questions for the owner

1. Walking the courtyard from Align, is it clear each time what to do and how to go on?
2. On the phone in Align: are the picture, the number buttons and one card enough at the place, or should all
   things to do be listed at once?
3. Is "Nothing more is needed" (the park) the one clear sign that the step is good?
4. Scope: is the box as easy round the table as round the courtyard? Are corner handles enough, or must a face
   be draggable?
5. While the fine shape runs (the table): is "Go on with the quick shape" wanted, or does colouring a quick
   shape confuse what was made from what?
6. Is the sheet that asks before a change right, or is it in the way of someone trying settings?
7. Is it clear that the box of a recipe project stays with this place and only settings go into the recipe?
8. Step 6: is the report as its own screen found, or does it need a place in the step bar?

## Result

Open: for the owner's review.
