# RC-IA: Information architecture

> Status · v0.45 · 2027-01-01
> Mode · Reference: read by linking into a section, never end to end
> Sources · [RC-05 Design System](../photogrammetry/concept/RC-05-design-system.md) ·
> [RC-02 Project Concept](../photogrammetry/concept/RC-02-project-concept.md) · `apps/studio/src/routes/`
> Anchors · §surfaces/X · §topbar-patterns/X · §shared-tokens · §controls · §navigation · §url-structure

RC-IA holds what a UX spec points at: which surfaces exist, how a person moves between them, the
persistent frame and the tokens every surface shares. A UXS names the surface it specifies and the
tokens it inherits and links here. The Studio's routes are the source for what is built; RC-05
holds the visual language this page indexes.

## Overview

Recce has three kinds of surface: the Studio's pages (one web application, packaged on the desktop
and served by the Recce server to the web), the capture app on the phone, and a share's viewer.
The Studio's pages share one frame (RC-05 §5). The capture app follows Apple's controls and uses
Recce's meanings (RC-05 §9). The viewer is one fixed page with the model and the "About this
model" card.

## Surfaces

| Anchor | Surface | Route or place | Status |
|---|---|---|---|
| §surfaces/projects | Projects | `/` | Built |
| §surfaces/setup | [The setup after the first start](#the-setup-after-the-first-start) | Over any page; "Run the setup again" in Settings and the command palette | Built |
| §surfaces/pairing | Pair a phone | `/pairing` | Built: a QR code, or a code and address |
| §surfaces/live | Live view | `/projects/{id}` | Built |
| §surfaces/report | Report | `/projects/{id}/report` | Built, partial |
| §surfaces/jobs | Jobs | `/projects/{id}/jobs` | Built |
| §surfaces/shares | Shares | `/projects/{id}/shares` | Built: anonymous or protected, expiry, views |
| §surfaces/import | Add photographs | `/projects/{id}/import` | Built: browse the Studio's computer (cards first, then disks and the home folder) or send from the browser's own computer; only new photographs are read; a deleted one stays out until asked back; on macOS a first step asks for the system's permissions ([ADR-0005](../adr/ADR-0005-where-an-import-may-read.md)) |
| §surfaces/library | Library | `/projects/{id}/library` | Built: a project's photographs, culling, details, trash |
| §surfaces/develop | Develop | `/projects/{id}/develop` | Built: per light group |
| §surfaces/settings | Settings | `/settings` | Built: catalogs and storage, [a catalog's backup](#backup), the [linked servers](#servers), the theme and motion, paired phones, [Rented render nodes](#render-nodes), links to [About and Licences](#about-and-licences) |
| §surfaces/nodes | Render nodes | `/nodes` | Built: [the pipeline, what needs attention, a table of nodes and one node's detail](#render-nodes), [grouped by server](#servers) |
| §surfaces/workflows | Workflows | `/workflows` | Built: a workflow [renders on one server](#servers) |
| §surfaces/about | [About](#about-and-licences) | `/about`; the button in the top bar, the command palette, and on a Mac the app's Help menu | Built |
| §surfaces/licences | [Licences](#about-and-licences) | `/about/licences`; from About and Settings, the command palette, and on a Mac the app's Help menu | Built |
| §surfaces/phone-capture | [The phone app](#the-phone-app): pair, projects, a project, capture, add photographs and video, settings | `apps/ios/` | Built |
| §surfaces/phone-results | [A project's results on the phone](#a-projects-results-on-the-phone) | The app's Results, showing `/phone/projects/{id}` | Built |
| §surfaces/plan | [The plan before the next pass](#the-plan-before-the-next-pass) | The Live view's Plan switch; the app's `/phone/projects/{id}/plan` | Built ([UXS-0002](UXS-0002-the-plan-before-the-next-pass.md)) |
| §surfaces/share-viewer | A share's viewer | `/s/{share_id}/` on the gateway | Built |
| §surfaces/compare, learn, presentation, underwater | Compare (RC-M4), Learn (RC-M5), Presentation (RC-M6), Underwater (RC-M7) | Mock-ups only | Not built |
| §surfaces/station | A robot operator's station | none | Planned |

## A project's workflow

A new project's workflow is chosen by the first photographs that arrive, unless a person chose one.

| What arrives first | Workflow |
|---|---|
| A capture of the iPhone app, with depth or positions | iPhone with LiDAR |
| Only videos | Action camera |
| Only RAW files | DSLR RAW |
| Any other photographs, or a mixture | Camera photographs |

- **New project** offers **Chosen from your photographs** first and selected, then the workflows.
- Until photographs arrive, the project's card says **Workflow: Chosen from your photographs**.
- An import that chose says so once, in one line under **Add photographs**: the workflow, why, and
  where to change it (**Workflow…** in the project's menu on Projects).
- The choice is made once. Later photographs do not change it, and neither does deleting them.
- A workflow a person picks, at creation or later, stays theirs. A workflow named for the first
  import is also the project's; one named for a later import applies to that import alone.
- A capture that ends with no photograph chooses nothing.

## Library

A project's photographs in one grid (§surfaces/library).

- **Show:** one run or all of them; All, Picks or Rejected, each with its count for the chosen run
  and search; "Needs attention" (held by the preview, or a damaged file), with its count; "Not
  placed" (left out of the latest full pass's model), with its count, while there are any; a search
  by name; sorted by time taken, name or run; a thumbnail size, with or without names. A cell
  carries a badge for each of the two. A photograph whose folder was forgotten is greyed, with
  "missing: was on <path>" on it.
- **Cull:** rejecting marks a photograph and removes nothing; a full pass leaves it out, and so
  does a preview built afterwards. Restore
  takes the mark off, and Undo follows each change.
- **Details:** one photograph larger, what its file says, its run, whether each of its files
  arrived whole, and why it needs attention. Where a finding of the latest full pass names the
  photograph, the pane says so (soft, dark, blown out, a covered corner, not confirmed); what was
  not measured is marked "possible cause, not measured". A pane beside the grid; a sheet from the
  bottom below 900 px.
- **Act on a selection:** reject, restore, open in Develop, set as the project's picture, select
  the whole run.
- **Trash:** "Delete rejected" and "Delete this run" move photographs to the project's trash; each
  delete is a batch that is put back whole, or deleted for good.
- **Verify the originals:** reads every original again and names those that no longer match or are
  missing.
- A picture set here stays until "Use the 3D view as the picture" in the project's menu on
  Projects (§surfaces/projects).

| Key | Does |
|---|---|
| Arrows, Page Up, Page Down, Home, End | Move the focus; with Shift, extend the selection |
| Space | Select or unselect the focused photograph |
| Cmd+A or Ctrl+A | Select everything the filter shows |
| X | Reject |
| U | Restore |
| Enter | Details |
| D | Open in Develop |
| Esc | Clear the selection; with none, close the details |

A click selects one, Shift-click a range, Cmd-click or Ctrl-click adds or removes one, and a
double click opens the details.

## Protected projects

A project is protected from its menu on Projects (**Protect**, **Switch protection off**) or with the
**Protection** panel of its Live page; a lock marks it on Projects. While it is on, **Delete** is
disabled for the project, its runs, rejected photographs, trash batches and set-aside files, and
"Protected: switch protection off first" says why. Deleting its catalog with the files names the
protected projects and is disabled.

## The full pass's findings

What the pass's own figures say of the capture, worked out by the coach's rules with no model
(`GET /projects/{id}/findings`), the first time a page asks. Until it is ready the page says that
the pass and its photographs are being read.

The service puts each finding in a group, and the page only draws the groups. A finding shown by
default costs more when false than it gains when true, so the measured findings shown are a named
list (`SHOWN_BY_DEFAULT` in `recon.service.findings_view`): photographs not placed, photographs left
out, pieces, too few photographs, size (unknown, or not checked, from GPS included), points the
mesh misses and several lenses. A finding is added after it has been looked at on real sets; the
commit that adds it records by whom. A photograph turned on end does not make a second lens. A second lens is said from two photographs
and 1 in 25 of the set on, counted over every lens but the most used one: one stray file does not
make one. A
change of exposure between neighbours is a finding only where it is common (5% of the pairs) or very
large (3 stops). A cause guessed for one blurred photograph is not repeated here.

- **Measured** findings on the list are shown plainly, with their evidence.
- **"Not yet checked on real sets"** holds the other measured findings, closed until opened.
- A hypothesis or an estimate stands under "Possible causes (not measured)". A finding whose facts
  could not be had is not shown; the report lists what was not assessed and why, in plain words.
- **A focal-length finding of an older camera solve** (`sfm/colmap` before 19, or a pass that does
  not record its version) is left out. One line stands in its place: "This pass was made with an
  older camera solve: run it again to see whether its focal length is determined."
- **A finding explains and does not ask.** It gives no instruction to photograph: what to
  photograph is [Before the next pass](#before-the-next-pass) alone. An instruction about a pass to
  run or a distance to measure stays. The number of photographs to add is not shown, and a full
  pass's limits are shown without their advice to add photographs.
- **Live page, "Next capture":** findings stand there where [Before the next
  pass](#before-the-next-pass) has no answer: an opened earlier pass, or a block that did not load.
  At most three from the list, each with one line of evidence, and a link to the report.
- **Report, "What the pass found":** every group: the listed findings in full, then the unchecked
  ones, then the possible causes. It stands under "What to shoot next".
- **Library, details:** the findings that name the photograph, the unchecked ones closed until
  opened. A finding lists at most 50 photographs.
- A size given by hand since the pass takes back the findings that say the model has none.

## The size on the report

The Report opens with **Can I trust a length on this model?**
([ADR-0052](../adr/ADR-0052-a-models-size-is-answered-with-one-length-on-it.md)):

- **The picture:** the model, turnable, with one length drawn on it (end ticks, a thick line in
  front of the surface, a pill with the length): green where surveyed points test it and it fits within 1%, the accent
  colour for a length given, the warning colour for one that disagrees, grey and dashed with "? m"
  without a size, a ring for a spot that does not fit. Without WebGL or a model the picture is
  absent.
- **Under it:** one sentence, one line and one button (**Try another length**, **Choose test
  points**, **Test it with a second length** or **with a length**, **Tell it one length**, which
  offers a bar or a typed length). Where surveyed spots do not fit, an amber line with **Show me**:
  each spot in turn with how far off it is, up to three photograph crops with the mark (a cross) and
  where the survey puts it (a diagonal cross), the worst length with and without it, **Leave it
  out**, **Keep it** and **Close**.
- **The numbers**, folded, the choice remembered: the tested lengths (a row draws its length), the
  check points and the scale bars.
- **Below it, in view:** what is wrong, where a pass is incomplete or a finding checked on real sets
  stands; and **What next?**, the plan before the next pass.
- **All the details**, folded, the choice remembered, its line saying how many things the model does
  not know: where the size comes from, what the model does not know, what it holds, what the pass
  found and did not assess, the four stamps, the datasheet and the history.
- A phone width stacks the picture over the text with buttons full width. A paired phone has the
  sentences and **Show me**, and no button that changes the project.
- The Live page's toolbar has **Size**: the same card over the model.

## Check points on the report

The Report's **Check points** stand under **The numbers**
([ADR-0048](../adr/ADR-0048-check-points-are-given-to-a-project-and-judged-in-the-studio.md),
[ADR-0049](../adr/ADR-0049-control-points-place-a-model-when-it-is-read.md)). Where the points place
the model the heading is **Control and check points**.

- With none given: one sentence on what they are for and **Add surveyed points**. The form says that
  giving the files places the model.
- The form takes the points, as a file or pasted lines, the unit of the points (metres,
  millimetres, feet, unknown) and, optionally, the file of where each is seen. **Replace or change
  the unit** takes either alone; **Remove…** asks first and removes the hand marks too.
- **Marking by hand** ([ADR-0050](../adr/ADR-0050-points-are-marked-by-hand-and-nothing-of-the-survey-guides-it.md)),
  for the Studio's owner on the newest pass: each row says how many marks a point has, by hand and
  from the file, and has **Mark**; a table of the points stands there before there are figures;
  **Mark points** and **Download the marks** follow, then the unused marks with **Remove the unused
  marks**. A paired phone has the sentences only, and none of the section's owner controls.
- **Mark points** is a window-filling dialog. At the side: the point, its role, its marks with their
  residuals, flags and reasons for not being used, what the marks fix, **Previous point** and **Next
  point**, **Remove mark**, **Undo**, **Close**. Beside it: the photographs to offer as thumbnails in
  the service's order; the whole photograph, where a click only chooses where to zoom; and the zoomed
  crop at four times, where a click or an arrow makes a pending mark that **Save mark** or Enter
  stores and Escape discards; removing a stored mark asks once. After a click, or **C** at a pending
  mark, a printed quartered target's centre is looked for
  ([ADR-0053](../adr/ADR-0053-the-program-centres-a-mark-on-a-printed-target.md)): the pending mark
  stands where clicked at once and moves to the centre when it is found, with "Moved to the target's
  centre." and **Use my click**. Where none is found nothing is said and nothing moves, and a later
  click or arrow drops a late answer. The service's line or ring is drawn as a search aid, with
  nothing to accept. The dialog asks only the marking, photograph, region, target-centre and
  thumbnail routes, and the figures are read again after it closes.
- **Placed**, in this order: the first line (the error at the check points; "Placed, not checked"
  with the reason; "Sized from the points, not turned or placed"; "Not turned or placed: the
  surveyed points fit only as a mirror image. Check the order of the columns."; or "Not placed" with
  the reason); which products the placement covers, in a pass with two frames; what stands out, is
  set aside, was changed by hand or has new coordinates, naming the points; how
  the size compares with the markers, the person's distances, GPS or the phone; the count; a table
  by label with each point's role as a select, its photographs, its error where a fit left it out
  (or "cannot be judged: the other points lie nearly on a line"), and its pixels off; what stays in the model's frame. **Hold none back**, **Default choice** (after
  a change by hand) and **Do not place the model** follow.
- **Not placed** (a project that had check points before, or placement turned off): how many were
  given and used; the error at points left out, typical and largest, or why there is none, a model
  that does not fit the points having its own sentence; a warning where the points lie nearly on a
  line; how the model's size compares; the points that stand far from the rest; "These points only
  check the model: they do not size, move or turn it."; the table; and **Place the model** with one
  line on what it does.
- The line "No accuracy check" leaves the list where there is a figure or the points place the
  model, and the new line says which. The Live page's Photographs panel says the first line, with a
  link to here.
- An earlier pass shows its result and offers no change.
- A point in the table is a button. It opens the point's photographs, the largest offset first: for
  each, a region about the given pixel with up to three marks named in a legend (**given**, a yellow
  cross; **model**, a blue circle; **survey**, a pink square), the model's distance from given in
  pixels of the full-size photograph, the copy it is cut from, and **Whole photograph**. **Show on
  the model** opens the Live page with the layer on and the view turned to the point.
- Where the pass found the printed scale sheet, **Printed scale sheet** follows. **Show it in the
  photographs** looks again, says that it is a fresh look and not the pass's record, and lists each
  length (on the sheet, in the model) and each marker's photographs with its four corners and their
  offset.

## Scale bars on the report

The Report's **Scale bars** follow the check points under **The numbers**
([ADR-0051](../adr/ADR-0051-scale-bars-are-given-by-their-two-marked-ends.md)).

- With none given: one sentence on what a bar is for, and a form for a name (optional), the length,
  its unit and **Good to ±** (optional, 19 times in 20).
- With bars: the scale's statement and the service's notes; then a table by bar with the length, the
  usable marks of each end (of how many, where some are not used) and the length as the other bars
  size it, with the percent apart. Under each bar: why it gives nothing, or that it disagrees with
  the others, said in words and in the warning colour; **Mark ends**, **Edit**, **Set aside** or
  **Use again**, and **Remove…**, which asks once. **Add a bar** follows.
- **Mark ends** opens the marking dialog of the surveyed points, titled **Mark bar ends**, headed by
  the bar and the end ("Red, end A"); **Previous end** and **Next end** go A, B, next bar.
- An earlier pass shows its bars and offers no change. A paired phone has the scale's statement
  only.
- Where a model has its own metres, **Which scale to use** in the Live page's Size panel names what
  was given: **Your distance**, **Your bar** or **Your bars**, or **Bars and distances**.

## Check points on the model

With points given, the view's toolbar and the Layers list offer **Check points** (**Survey points**
where they place the model), on until switched off. Each usable point is a button at its
triangulated position with its label: a circle up to the median error, a square up to three times
it, a diamond with "!" beyond, a grey circle with no independent figure. Where the points place the
model a control point is a triangle and a point set aside a dashed outline. A thin line runs from
the model's position towards the survey's, lengthened by a factor the legend states when it would
not be seen. The legend gives the shapes and each step's lengths and lists the points not drawn. A
point opens its photographs. The layer is drawn only on the model of the full pass the points were
judged on, and not under the plan. On that model the view's up is the survey's, and the floor grid,
which lies across the pass's own vertical, is not drawn where the two differ.

The **Export** panel of a placed pass says that the files are in the model's own frame, with
`placement.json` beside them, and in a pass with two frames which products the placement covers.

## Live view

What the scene (§surfaces/live) shows follows what the project has.

- The **Runs** panel offers **End run…** on a capture that is still open and has had no photograph
  for a minute, never on an import's run. It asks first: the run takes no more photographs, a phone
  still capturing into it has to finish and start a new capture, and the photographs a phone holds
  for it are refused, stay on the phone marked rejected and cannot be sent into the run again. The
  service refuses to end a phone's run that is receiving: "The run was not ended: Photographs are
  still arriving for this run." A run with nothing in it goes. While a run is open the panel reads the runs again every
  15 seconds. Under a full pass's numbers an open run the pass does not hold is listed too.

- The view's control switches the pass's products: Textured, Dense (mesh), Dense points, Splat and
  Plain, apart from the Layers list's "Matched points", the sparse set. A splat or a point cloud the
  pass does not have is offered there as "+ Splat" or "+ Points": a confirmation says what runs and
  on which node, the entry shows the job's progress and leads to Jobs, and where no node can make it
  the entry is off and a note says why. It makes what it names and again what the pass holds, not
  the workflow's other products.
- A large dense mesh is drawn from its viewing copy. **Viewing copy · Full detail (461 MB)** says
  which is on screen and loads the other; choosing another product starts with its copy again. A
  mesh without a copy has no such control. For an earlier pass stored without one, the view says
  **Making a viewing copy of the dense mesh**, offers **Load full detail (461 MB)**, and loads the
  copy when it is ready; where none can be made it loads the full mesh.
- A large splat is drawn from its viewing copy too, with the same **Viewing copy · Full detail**
  control and the same words while the copy is made. The copy holds at most 1,500,000 splats, those
  that cover the most, without the higher colour terms, which the view does not draw.
- While a splat loads or its copy is made, a mesh of the pass is in view where it has one.
- A splat is looked at from a photograph, where the cameras drawn are in the splat's frame. At first
  it is one that holds much of the subject near the middle of its picture, from no farther than is
  usual, among its neighbours; it is chosen once for the splat that is loaded, so that photographs
  arriving do not move the view; once the timeline is on a photograph, it is that one.
- A pass that placed cameras and holds no product is drawn with its cameras and their points, and one
  line says so: "This pass holds 38 cameras and 40,204 points. A dense mesh or a splat can be added
  above." The cameras are drawn at a size read in the whole. The person's own choice for the camera
  layer stands.
- A project of photographs alone, without the phone's poses or depth, shows no depth surface
  layer and no "Placed by the phone" count.

### The opening angle

The view opens from the side the photographs were taken from, so that a wall is not met from behind.
Each photograph counts by the direction it looked, turned around: that holds in a room, where a
camera's position names no side. The cameras are those of the pass shown, else the preview's. Below,
"one side" means that the mean of these directions, its horizontal part, is at least 0.5 long, as for
photographs spread over up to about 217 degrees.

| Photographs | The view opens |
| --- | --- |
| One side: a wall, a facade, one wall of a room, an oblique flight from one side | From that side, 20 to 60 degrees above the horizon |
| All round: an object on a table, a room looked at all round, a circling flight | From the usual direction |
| Looking straight down: a flight over ground | From the usual direction, which is above |
| All lower than the model and looking up: a ceiling, an underside | From below |
| Fewer than three | From the usual direction |
| Up is not known | From the side the photographs name, with no rule about the horizon |

A pass that solved its cameras in a frame of its own is framed again as a whole when it arrives:
what was framed before, the preview's, is elsewhere.

The usual direction is from the front, a little to the right and above. **Fit** and F return to the
opening angle. Top, Front and Side are fixed directions. The phone's model view keeps the usual
direction.

### Measure

The Measure button over the scene, or M, opens the measuring panel under the model, and closes it.
The panel holds, in order:

- **A tray of tools**, each a small drawing and two or three words: How long, How high, How steep,
  How much surface, How much heap or hole, Cut through. One at a time; How long is chosen when the
  panel opens, so two clicks give a distance.
- **One sentence** while spots are clicked, saying what the next click is, with Back a spot
  (Backspace), Done (Enter) and Leave (Escape). What is drawn grows with each click. A click beside
  the model changes nothing and says so. How long goes on over several spots only when "Several
  spots" is chosen.
- **One card** for a result: the figure large, "±" small beside it with what it covers on request,
  one plain line, then the service's notes as they come, and a button where there is a way on
  (Pick three spots of floor, Give one real length, Click again, Try again, Show the mesh). While
  the service works it out: "Working it out" and Stop. A cut has its flat drawing beside the card,
  with width, height, a scale line and Save picture.
- **The numbers**, folded: every distance and shape with show or hide, name, what, figure and "±",
  and delete with Undo; a row flies to it; Download the table (CSV).

On the model a shape is drawn as tape and a figure that stands clear of it: a height as a drop line
to a faint disc, a slope as a triangle with an arc, an area with the counted surface tinted, a
volume as a base sheet with the counted surface above and below in two colours, what is not counted
hatched, a cut as its outline.
The one looked at is filled and labelled large; the others are thin. Only the Studio's owner has
tools; a paired phone has the list, the cards and the distances drawn, and an earlier pass takes
nothing new. Opening the measuring panel closes the Size card, and the reverse. A point is picked
on the mesh shown; on a splat, on the mesh loaded before it.

The outliner holds **Size**: what the size rests on and its uncertainty, the distances a person has
given, each removable, and, for a model that has a scale of its own, one choice between that and
the distances.

### Export

The inspector writes the model as files. For a print format one control chooses between "Fit to a
size" (the longest side) and "True size 1:N" (1 to 10,000; 1, 10, 20, 50 and 100 offered). True
size is off, with its reason, while the size is unknown. The sides the print will have, and how many
pieces the bed cuts it into, are said before the export.

## What a full pass left out

Where a full pass placed fewer photographs than it was given, the Report and the datasheet panel
say so in one line, "135 of 149 photographs placed; 14 were not", warn-coloured, error-coloured
where the pass is poor, which opens the Library on those photographs. A stage's warning stands under
the stage on the job's card, and in the notifications. A project's card on Projects, in the Studio
and on the phone, carries "Partial result" or "Poor result" after its latest pass.

The engine judges a pass otherwise: it fails a solve from the photographs alone with no model or
a handful of the photographs, and calls a pass partial under 95% placed, in more than one part or
with a focal length it cannot check, marked poor under 65%
([RC-TA](../adr/RC-TA.md#the-outcome-of-a-pass)). The datasheet of a partial pass says so first
among its limits, and a failed pass is a failed job with its reason. Neither the Studio nor the
phone app has a threshold of its own.

## A pass with a failed product

A pass delivers what succeeded ([ADR-0022](../adr/ADR-0022-a-pass-delivers-what-succeeded.md)). The
badge ("Partial result", "Poor result") stays the cameras'. A failed product has its own
warning-toned mark beside it, "1 product failed".

- **Jobs:** the job is done, with the badge and the mark, one warning line per failed product with
  its reason, what is ready ("Splat is ready.") and what the previous pass has that this one lacks.
- **Live page:** the products that exist are in the view's control. A failed one is named with its
  reason and offered as "Make the dense mesh again", "Make the splat again", "Make the mesh again"
  or "Make the textured mesh again". A pass with no product says "No surface was made" and shows its
  cameras and matched points. An addition that fails leaves the view as it was; its job says why.
- **Report:** under the headline, "Cameras solved, 226 of 228. Dense mesh failed: ... Splat is
  ready."; "What it does not know" names each missing product and why.

## A job tried again

On the Jobs page a full pass that failed or was cancelled has **Try again**: one press starts a new
pass that asks for what that one did, with the same photographs, and the card says that steps
already made are reused (none are for a pass from scratch). The button is off while a job of the
project waits or runs. It is not on a job the Studio cannot repeat: one started before it kept the
request. Other photographs or develop settings since are refused in words, which lead to
**Start a full pass**. An addition to a pass that is no longer the newest is refused: "there is a
newer pass than the one this addition was for: add it to that pass instead".

## The passes of a project

A project shows its newest full pass. The earlier ones stay and can be opened, to see what a change
of options changed.

- **The list:** the Live page's inspector has a **Passes** section, newest first: when each was made
  (its link opens it), placed of total and a partial or poor result, what became of each product, the
  workflow, the settings that differ from the defaults and the size on disk. "Newest" marks the one
  the project shows, "Open" the one being read.
- **A picture of each pass:** a row carries a small picture of its model (72 by 54, at its right),
  so that a bent model, a hole or a part of the scene shows before the pass is opened. The Studio
  captures it from the 3D view, once, a moment after the pass's model is on screen and framed: not
  while a pointer is down, not after the view was moved, not while the window is hidden. The newest
  pass's picture and the project's card come from one capture, so both show the opening angle unless
  the view was moved. **The card keeps the best there is:** a view of the preview or of a pass
  without a product does not replace a picture where a pass has one, and after such a pass the card
  shows the picture of the newest pass with a product, unless a person pinned one. A project with no
  product keeps the picture of its cameras. A pass keeps its first picture until
  a product newer than it is in the pass. A pass that was never on screen has no picture, and its
  row is as it was: no picture is rendered in the background.
- **An earlier pass, read-only:** the Live page and the report show it, and a strip across the top
  says "Showing the pass of 27 Dec, 09:00. The newest is 28 Dec, 14:30." with **Back to the newest**.
  The view, the datasheet, the findings, the size statement and the pass's numbers are that pass's;
  there is no gap list, gap pin or preview advice, and "Next capture" and the report say that
  Before the next pass is said for the newest pass. What would change or publish something is not there: adding a
  product, starting or cancelling a full pass, share, export, measuring, the workflow note and
  protection. The project's picture is not taken from it; the pass's own picture is. Jobs, Shares and the other tabs are of the
  project and leave the pass behind.
- **The previous pass:** "The previous pass has a dense mesh.", on the Live page and on a job's card,
  opens that pass.
- **Two side by side, as figures:** tick two and **Compare two passes** lists only what differs:
  workflow and settings, the cameras' outcome, placed, the products, the size's state, the focal
  length's and the number of dense points. Where both have a picture, the two stand side by side
  above the table. The figures' dialog compares no models, and no pass is deleted here.
- **Compare in 3D:** a button in that dialog opens one view over the whole window with a switch
  **A | B** (the older and the newer pass) that flips between their dense meshes or points under one
  camera, the fit's sentence and the figures that differ under it
  ([UXS-0001](UXS-0001-compare-two-passes.md)). It reads the two passes and changes nothing.

## The phone app

Two levels, projects first. A paired phone opens on **Projects**, or in the project the person was
in; a capture in progress opens first.

| Surface | What it holds |
|---|---|
| Projects | The Studio as one chip (status, its name, the open catalog; a tap shows its address and "Pair another Studio"), Settings and New project in the bar, a search by name or tag in the bar's drawer; "Recent", the projects opened on this phone, else the Studio's latest changed; "All projects", newest activity first, two cards across and one at the accessibility text sizes, archived ones under "Archived". A line for each piece of work the phone holds: a send, photographs waiting, rejected or damaged |
| A card | The project's picture, else its initial on a tinted tile; its name; its photographs; after a full pass "Photographs placed", "Partial result" or "Poor result". A Studio that states no outcome gets "89% placed", unjudged |
| New project | A name of at most 30 characters; left empty, the project is named for today |
| A project | Its picture, name, photographs, runs and last capture; **Results** (the pass's line, its mark, date and "View results", or "No full pass yet. Start one in the Studio."; while a pass waits or runs, that and its progress, and after one failed, "The last full pass failed: " and the reason; with the Studio's switch on, [the buttons that start, add and stop](#starting-a-pass-from-the-phone)); **Add to this project**: Capture, Photographs, Video; **On this phone**, only while something is held; [**Before the next pass**](#before-the-next-pass), or **Next capture** without a finished pass |

**Next capture** on a project's screen, where there is no finished full pass or the Studio is older,
is what to photograph next, for a person standing at the
place: the first two items of advice and the two worst open gaps, as the end of a run shows them,
and "Show all". Under the heading it says where this comes from, the preview (beside a full pass,
"not the full pass") and when photographs were last added. With nothing to say there is no block.

The workflow is chosen where an upload is reviewed (Add photographs, Add video).

### Mobile data

Photographs and videos, a capture's depth with them, go over Wi-Fi only, unless the person turns on
**Send photographs over mobile data** in Settings. It is off on a new and on an older install.
Everything else (the lists, the advice, starting a pass) goes over any network. A phone's hotspot
counts as mobile data. In Low Data Mode files wait whether the setting is on or off.

| Where | What shows while files wait |
|---|---|
| Projects, a project, the send's own screen, the end of a run, the capture screen | **Waiting for Wi-Fi** (or **Waiting: Low Data Mode is on**), the project, how many and how much, and **Send now over mobile data (1.2 GB)** (or **Send now despite Low Data Mode (1.2 GB)**). The size says "about" while some files are not read yet |
| The same, the first time | One sentence: why they wait, and that Settings changes it |
| The line of a send, and of a run on this phone | ends "waiting for Wi-Fi" |
| The capture screen's count | "12 for Wi-Fi" |
| The start of a capture with only mobile data | Asked once: **Send as I capture** or **Keep for Wi-Fi**. The preview is the point of capturing, and it needs the photographs as they are taken |

**Send now** holds for what waits: that send, or those runs, and no later one. Turning the setting
off takes every such permission back. While photographs of a capture wait for Wi-Fi, Video goes on
taking frames and the Live or Later choice stays as the person set it.

### Before the next pass

The phone is a field device: at the place, the person sends photographs, runs a pass, looks, and
is told what to do better ([PRD-0002](../prd/PRD-0002-the-phone-in-the-field.md)). The Studio
chooses, ranks and words; the app and the Studio draw (`GET /projects/{id}/next-pass`).

| Part | What it says |
|---|---|
| Against the pass before | "Since the pass before: +14 placed, 2 of 3 places fixed." and, where a place cannot be judged, "1 place cannot be compared" |
| Added since | "6 photographs added since this pass. A full pass will count them." |
| Things to do | Three, each with a number, what to do, why as measured, a photograph with the place circled where it is known, and "Still to do since the pass before.". "Show all" opens the rest. Places that take one sentence are one thing with several places |
| Nothing left | "Nothing more is needed for this result, as far as this pass can tell."; after a pass without a surface, "Nothing to shoot again was found. Make a full pass to look for holes." |
| Cannot tell | What this pass cannot see, always what was never photographed |
| Buttons | Capture, Photographs, and Full pass where [the Studio offers it](#starting-a-pass-from-the-phone) |

The order, most useful first: parts that do not connect; a focal length the pass could not tell;
stretches not placed, when a fifth or more of the set is missing; a side of the subject never
photographed, 90 degrees wide or more; the places of the rough surface
([ADR-0037](../adr/ADR-0037-a-pass-brings-a-rough-surface-with-its-evidence.md)) that few
photographs see, then those whose photographs were all taken from almost one direction; places
located but not on the mesh; smaller
stretches; scattered photographs; photographs that could not be read; several lenses. A handful is
no task: fewer than three scattered photographs, or under 5% of the set; a short stretch under 1% of
the set.

**A side never photographed**
([ADR-0038](../adr/ADR-0038-a-side-never-photographed-is-told-from-the-cameras.md)). Where the
photographs clearly go round a subject and leave 75 degrees or more out: "You have not photographed
it from this side. If you can get there, take 8 to 10 photographs in small steps.", why ("No
photograph was taken from about 130 degrees of the circle round it."), and the two photographs it
lies between. Where something stands there, the sentence says "Something seems to stand there" and
the task ranks below the parts, as a gap under 90 degrees does. A wall, a room seen from inside and
a flight straight down get no such task.

A part well above or below the cameras is said to be so ("It is high up, above where you
photographed from."); no sentence names left or right. A place far behind the subject is left out. A
measured finding that is not shown by default elsewhere ([the findings](#the-full-passs-findings))
is not used here. The size is a line, not a thing to do. Once a full pass stands, the live preview
says nothing in this block.

The block is answered from what the pass brought along and does not wait for the coach: what the
coach finds joins a later answer, and until then "Nothing found so far. The pass is still being
read." stands where nothing is found. A pass that kept no rough surface says so.

**One list.** Once a full pass stands, these are the only things said to photograph, with the same
numbers, words and order:

| Where | What it shows |
|---|---|
| Live page, "Next capture" | The block. The gap list, its pins, its count, "Next gap" and the preview's advice are not there |
| Report, "What to shoot next" | The block's things with "Show all", what was fixed, and a link to the plan on the model. Without a full pass, the preview's open gaps |
| Phone, a project's screen and the plan's page | The block |
| An agent's `capture_advice` | The block |
| An agent's `list_gaps` | The preview's places without instructions, and that they are not the pass's tasks |

**While photographs arrive for the next pass** the block stays, in every place, and says how many were
added: they are being taken from its things. **Numbers from: Preview** in the Studio shows the
preview's list and pins in its place; the two never stand together. With photographs added and
nothing left to do the block does not claim that nothing more is needed: no pass has looked at them.
Where no place says which part is in too few photographs, although the pass shows
that much of it is, one thing says so about the whole set.

### The plan before the next pass

The same things to do, drawn on the pass's model. Its look is
[UXS-0002](UXS-0002-the-plan-before-the-next-pass.md).

| Drawn | From | What it claims |
|---|---|---|
| The rough surface in its own colours, weak parts tinted amber | `rough.ply` and its `views` and `angle` against `few_views` and `narrow_deg` | Measured |
| A numbered region at each place, the card's number | `things[].places[].place` | Measured: a region, not a point |
| A side never photographed: an open amber arc at the height the camera was held, its number at the middle | `arc` | Measured from the cameras alone |
| The photographs as small blue dots; those that see the chosen task apart | the pass's cameras | Measured |
| Green "stand here" spots with a direction | `stand`, only where the answer has it | Suggested |
| Fixed places in green with a tick | `fixed[].places` | Measured against the pass before |

While the plan is open the view holds it alone: the rough surface takes the place of any product,
also of a better one, and cameras, coverage and measuring are off. Choosing a product, Cameras or
Coverage closes the plan. A pass without a rough surface keeps what the view draws and gets the
marks. A task about the whole set, or about photographs the pass did not place, has no mark.

**Studio.** A **Plan** switch in the view's toolbar (key `P`, and a command). It is on by itself
after a pass of cameras only that has things to do, and off otherwise. With more than three tasks,
the first three are marked until "Show all", which the panel and the view share. Pointing at a card,
or reaching it with the keyboard, lifts its mark. A click on a card or a mark flies the view to the
place from the side of the photographs that see it, and shows those photographs; a click on one
opens it.

**Phone.** The block [Before the next pass](#before-the-next-pass) shows the plan from above, from
`map`, and opens `/phone/projects/{id}/plan` full screen: the same surface, marks and spots, turned
with one finger. A card stands under it for one task (what to do, why as measured, the photograph
with the place marked, or a side's two edge photographs), with numbers to pick a task and **Next**.
The cards are there before the drawing, and a line says what is loading. A rough surface is under
3 MB, so the page stays under 5 MB. Where up is not known there is no view from above, and the block
keeps a button into the model. An older Studio serves no such page (`plan_page` is absent) and the
app shows the cards alone; an older app ignores what is new.

### Starting a pass from the phone

Only while the Studio's "Phones may start and stop passes" is on; it sits on the Pair a phone page,
above the paired phones, and is off until turned on
([ADR-0036](../adr/ADR-0036-a-paired-phone-may-start-and-stop-passes.md)). The Studio says what is
offered; the app draws it, in the Results block of a project's screen. The project's history says
which paired phone started or stopped a pass. After a lost connection the app asks what became of the
request until it knows, the screen is left, or 5 minutes have passed; then it says "Could not tell
whether it started. Look again when the Studio is back."

| When | Buttons |
|---|---|
| Photographs and no pass, or photographs added since the last | **Make a first look** (the cameras only; not with a phone's depth) and beside it **Full pass** (the project's workflow) |
| A pass waits or runs | **Stop** |
| A pass is done | Under "View results", "+ Dense mesh", "+ Splat", "+ Points" or "Make the splat again": the Studio's "+ product" entries, in their order and words |

Every button asks once, in a line: what will run and on which node, and, where the pass is out of
date, that all of it is made again. An offer that cannot be taken is greyed with the reason under
it. After a lost connection the screen says so and asks the Studio until it knows whether the pass
started; a second tap, or a screen read before another pass, starts nothing. The list of earlier
passes, settings, the choice of nodes and the crop stay in the Studio.

**Capturing.** The NEXT strip names one gap in the Studio's few words; a tap opens all of it. The
gap stands in the room as a frame with its distance, with a ring on the floor to stand in; out of
view, a double chevron at the edge points to it, labelled, and a triangle labelled "Turn here ·
not shot" points to the unphotographed. A floor map can be switched on: you, your path and the
gaps, as a corner inset or wide under the strip, north up or following you. "i" explains every
element. A gap from before the app was last started has no marker in the room; its photograph
stands for it.

**The end of a run** says "This run" over its counts and "The project so far" over the advice
(what to do first, then what was found, then why) and the gaps: a floor map with numbered dots,
and under it the chosen gap's card with the photograph it was seen in, the place outlined, and
"Show me". A capture with nothing taken has no end screen. The end of a run returns to its
project. While the Studio does not answer, the cards read earlier show greyed, the
pairing action is offered and nothing starts.

## A project's results on the phone

At a site the question is whether the pass gave what the person came for.

- **The app.** A project with a full pass has **View results** on its screen. It opens
  full screen with **Close**, the project's name and **Reload**. The screen stays awake. On low
  memory the results are unloaded and the screen says so.
- **The view.** The model fills the screen. One finger orbits, two pan and pinch, **Fit** or a
  double tap frames it. A model and its points are first seen from the side the photographs were
  taken from, as in the Studio's views; a splat from where one photograph was taken.
- **The sheet.** The switch holds what the pass has, under the Studio's names (**Mesh**, **Textured
  mesh** or **Dense mesh**, **Points**, **Splat**); a product still being made or failed stays in it
  and says so, a failed one by the step that failed. Under it: "139 of 155 photographs placed · size
  unknown" and the pass's date, "Splat from an earlier pass" for a carried product, the first
  warning (out of date, a failed or skipped extra), and **Light copy · load the full splat, 387 MB**
  for the product shown, or "load the viewing copy of the dense mesh" where that is what loads. A copy not made yet reads
  **Preparing a light copy…**; one that cannot be made says why and offers the full file. A tap opens what the model is fit for,
  in the Report's words, and **Not placed: 16**, each photograph with its one sentence.
- **A pass of cameras only** shows where the photographs were taken and the points they share, and
  says that no mesh or splat was made.
- **Without a full pass** the page says so, with the preview's count, and nothing else.

## Words that guide a capture

The gap list, the advice and every line over the camera are read by a photographer in the middle of
a shoot, often under water.

- **Action first.** A title and a short line start with a verb and say what to do: "Shoot behind
  this from two sides", not what the model lacks.
- **The scene's terms.** The reason is what the person sees wrong in the result: "What is behind
  this edge will be a hole." No word for the solver or the model: no surface that stops, no device
  position, no angle of rays, nothing held, registered or triangulated.
- **Numbers apart.** Distances, heights and lengths stand on a line of their own, small, or give way
  to the photograph they are measured from. A number belongs in an instruction only when it is the
  instruction: "Get closer: within 2 m".
- **How many and from where**, concretely: "2 more photos, one from a step to the left and one from
  a step to the right of where photo 19 was taken." A numbered photograph is "photo 19", never its
  file name.
- **The same tags everywhere.** The Studio and the phone show the tag the engine sends.
- **The capture's own terms.** An underwater project's gaps say "bottom" and "a fin kick to either
  side", a drone's "ground" and "fly"; the workflow decides.
- **Out of date.** Every full pass, one at the phone's poses too, says what has changed since:
  "Out of date: 12 photographs added since".
- **Never send a person somewhere unsafe.** A place to stand is shown only over floor the
  photographs saw, with a way there; without one the card says what to shoot and no more.
- **"Covered" is measured.** No surface says "Coverage was not measured"; an open gap says how many
  places remain.

## Servers

A Studio is linked to any number of Recce servers, one of them the default. Its role on each is
owner or member, and a surface offers only what the role may do.

| Surface | What it shows |
|---|---|
| Settings, "Recce servers" | Each server: label, role, default marker, answering or the error, address, "encrypted" with the pin or "not encrypted by Recce". Make default, Forget; for a member, "Leave…" (the label typed) and the switch "Let the owner open my results", off unless switched on. "Link a server" opens one dialog with a segmented bar: Invitation, Pairing code, Token; it says that whoever runs the server or a node can read what is processed there |
| [Render nodes](#render-nodes) | One group per server, the default first. An owner's group has the pipeline, what needs attention, the nodes and one node's detail with Pause, Unpair and the clean-up commands, the queue, "Add a node", "Invite a Studio" (name, address, then the line with Copy and its expiry; open invitations with Revoke) and "Members" (joined, last used, the switch's state, "Remove…" with the name typed, then what was deleted). A member's group shows the nodes and their own queue, with no action and no task counts |
| Workflows | "Renders on" above the flow: the default or a server, a segmented bar up to three servers and a menu beyond. A step's nodes are that server's |
| Jobs | Each job names its server's label, and each stage that has a node says why it was chosen ("Node chosen: held 18 s for x3"). No surface has a field for a server's address |

## Render nodes

`/nodes` (§surfaces/nodes) shows each server's group from the top:

| Part | What it shows |
|---|---|
| Pools | Only while "Rented render nodes" is on, and only on a server the Studio owns: one pool, "Yours", the paired nodes, "no cost", and a line that cloud accounts and GPU rental services are not built ([RFC-0027](../rfc/RFC-0027-rented-render-nodes.md)) |
| Pipeline | Capture (the phone), Preview (this Studio), then one cell per stage in order: its plain name and id, a bar of busy, free and out, and one line ("2 free · 1 busy · 1 out"). "Out" is offline, paused, resting or older than the server; with every node of a stage resting the line says so. A stage no node can run now is outlined as a gap and says why; with no free node it says "none free", and "work waits" in the warning colour only when tasks do wait for it; the queued tasks of a stage are counted under it (a member's own). The cell's title says what the stage makes, which product needs it and which nodes can take it |
| Needs attention | Under the page's heading, at the left and no wider than its words need, one list for every server: a line per node that needs something (its server named where there are several), with every reason on one line: offline, paused, marked down after its own failures, older than the server or than the Studio's build, under 10 GB of disk free, results waiting that could not be sent, left-over task folders, and the server's own warnings. A line opens the node's detail in its server's group. With nothing to say, the heading alone: "Needs attention · nothing" |
| A resting node | A reachable node that takes no new work just now shows "Resting: on battery" or "Resting: short of memory" as its state, with the paused dot, here, in a node's detail, in the setup and on Workflows ([ADR-0039](../adr/ADR-0039-a-render-node-fits-the-laptop-it-is-on.md)). It is not under "Needs attention". A waiting job names it instead of calling it offline. Memory that is the machine's default says so in the node's detail |
| Nodes | A table: node, state, doing (stage and job), a square per pipeline stage it offers with the running one marked, memory allowed, disk free, build (marked "behind"), last seen. A column header sorts and, again, reverses. Filters: a search over name and job, state, offered stage, needs attention; "3 of 3 nodes". A row takes the focus and Enter, Space or a click opens the node |
| A node's detail | A column of its own at the right from 1,100 px, from the top of the server's group (under its buttons) beside the pipeline and the table; below them under that width. **Machine**: hardware, memory, what it can run, last seen, build, cache, results waiting, disk, left-overs. **Work**: task, offered stages, task counts, measured speed, warnings, and the server's "Give tasks to the fastest node". **Care**, the owner's only: Clean up (Clear cache, Limits, Reset), Pause or Resume, Unpair. Esc or the close button closes it |

The queue and "Add a node" follow.

"Rented render nodes" is a switch in Settings, off by default, kept by the Studio. Switching it on
rents and charges nothing.

## Settings: storage

Each catalog's card in Settings has four rows: Catalog, Photographs, Results, Caches. A row has
the path, the disk's name and kind in words (`local disk`, `network`, `not connected`, `belongs to
a catalog that was at ...`), the free space as a bar with the numbers and, past 90%, `nearly full`,
the size held, and one action: **Change...**, **Confirm it is this catalog...** or none.

**Change...** opens one dialog: the folder picker (the places of "Add photographs", a new folder
when wanted), the check in a sentence or the refusal, **Move**, then the phase in words, files,
bytes, the current file and the time left, with **Cancel** until the switch. After an interruption
it offers **Resume** and, while the old place is in use, **Discard**; until
one of the two, deleting, importing and capturing in that catalog are refused with a sentence that
names the move.

When a disk the move stands on is not connected, the dialog says so. After the switch it offers
**Give up on** that disk, with the catalog's name typed, and states that nothing is deleted and what
is only there is lost unless the disk returns. Old copies on a disk seen again are listed under the
rows with **Remove...** (typed) and **Keep**. Done, it names what was kept
or damaged.

While the open catalog moves, Projects and project pages say so. The catalog's menu marks it
`moving` or `move interrupted`, with an icon.

Under the rows, **Left over** lists abandoned staging with what each is, its size and date, and
**Clear**; nothing is cleared by itself. Deleting a catalog's files lists every folder with its
size before the name is typed. An upload nothing was sent to for 7 days reads "expired, idle N days",
stands first, and **Clear expired (N, M GB)** removes those after a confirmation. Nothing is cleared
by itself; past 1 GB of them a notification says so, at most once a week.

A row whose disk is not connected offers **Stop using this folder...**. The dialog says that nothing
is moved or deleted, what can no longer be opened, per project with counts, sizes and file names, what
repairs it, and asks for the catalog's name. A forgotten disk seen again is listed under the rows as
"Files of this catalog on <path>, from before it was forgotten: N files, M GB" with **Bring them
back** and **Leave them**.

Files found in a folder a move has left, also long after, are listed with **Take in** (those the
current folder lacks) and **Leave**. Deleting a catalog with its files names what stays on a disk it
stopped using.

After a damaged list of catalogs is made again, each folder found beside it and not added has an
**Add** button. It adds the folder under the folder's name, and a line says that the name may differ
from what the catalog was called before.

Removing a catalog whose half-finished move cannot be resumed says to connect the disk, and offers
**Give up the move and remove**.

### Backup

Each catalog card whose folder is there has **Back up this catalog**, **Import a backup** and,
quietly beside them, `Last backup: 12 days ago` or `Last backup: Never`. Nothing asks for a backup.

**Back up this catalog** opens a dialog: the number of projects and photographs, a choice of
**Everything** or **Without what can be made again**, each with about how large it is, and
**Download the backup**. While the browser saves the file the dialog says how much is written;
closing it does not stop the download. At the end it says what was written and names what was
missing, damaged or left out, or that the download did not finish.

**Import a backup** takes the `.zip` and says which projects were imported, which the catalog had
already and left as they are, and which were not imported and why.

## Topbar patterns

The top bar is contextual, not a global menu of surfaces (RC-05 §5).

| Anchor | Pattern | Holds |
|---|---|---|
| §topbar-patterns/project | Inside a project | Where you are (the project), its pages as tabs, each with an icon (Live, Report, Jobs, Shares, Add photographs, Library, Develop), the state chips (scale first, then preview or full pass, frame, confirmed), the command palette, pairing a phone, notifications, About and help, the theme, the Studio token |
| §topbar-patterns/projects | On Projects, Pair a phone, Render nodes, Workflows and Settings | These five as a menu, each with an icon, the open catalog's menu beside Projects, the command palette, notifications, About and help, the theme, the Studio token |

A 401 from the engine opens the token prompt on any page.

**The project's bar gives way by measure.** The project's name and the scale chip are always
whole, at every width from 390 px. A name is as long as a person made it, so the bar is measured
(`apps/studio/src/lib/fit.ts`) and takes the first shape that holds everything whole: the other
chips leave from the end; then the palette button loses its word, the tabs theirs (each keeps its
name for assistive technology and its tooltip), and "Projects" becomes its icon; then the tabs and
chips move to a second row, and at the last the name takes a row of its own and wraps.

## The setup after the first start

A full page with a rail of steps (§surfaces/setup), shown once to a Studio that has not been used.
It stands over the address the person opened, which shows when the setup closes. "Skip all" closes
it ("Close" on a second run), every step has "Skip this step", and nothing in it is required. The
rail marks each step done, skipped or not yet by an icon with its words, and wraps above the step
on a narrow window.

| Step | What it offers |
|---|---|
| Catalog | The open catalog's folder, disk and free room. "Keep it here"; while it holds no project, "Choose another folder…", which creates a catalog there and opens it |
| Permissions | Only on a Mac with the browser on the Studio's computer: the question of §surfaces/import |
| Rendering | One segmented bar: "Join someone's server" (the invitation line), "Run your own" ("On this computer": two commands to copy; "On another machine": its address, then the install line; both end in address, pairing code and pin) and "Not now", which says what works without a server |
| Render nodes | Once a server is linked. An owner sees its nodes, live, and "This computer", "Another machine" or "Later", with the install line to copy; a member is told the nodes are the owner's |
| Phone | The pairing QR code, who has paired, and whether phones may start and stop passes |

The summary lists each step as done, skipped or not yet, with the place that changes it.

**Where the Studio computes itself** (`--local-compute`), the Rendering and Render nodes steps are
not shown while it computes or is getting ready: one line, "This computer makes your models.", stands
on the Catalog step and the summary. Where it cannot (the pair has failed, or the computer has a
render node of its own), the two steps are shown, and the line that says why stands on every step.
See [this computer](#this-computer).

## This computer

What a Studio that computes itself shows of it. Without `--local-compute` none of this appears.

| State | Line | Action |
|---|---|---|
| Starting | "This computer is getting ready to make models." | |
| Ready | "This computer makes your models." | |
| Failed | "This computer cannot make models: " and the reason | "Try again" |
| Another node installed | That a Recce render node is installed already, and where its settings are | |
| Another server linked, or the local link removed | That this computer does not compute | "This computer also computes" |

The lines stand in Settings, "Programs", and on Render nodes. A failure also shows as a quiet banner
at the bottom of other pages, which can be dismissed. This computer's own server offers no "Add a
node": adding a second computer to the app is not part of 0.2.

**A pass that needs a program.** Starting a full pass, or adding a product, that needs OpenMVS or
Brush opens one dialog, "Recce needs OpenMVS" (or "OpenMVS and Brush"): that it is a separate free
program, from its own makers' page; what it is for; version, size, licence and a link to the
release page; "Download" and "Not now". While it downloads: the size so far, "Cancel", then
"Checking", "Installing" and "Getting ready", and the pass starts by itself while the person stays
on the page. A failure shows its sentence, with "Try again" where trying again can help. "Not now"
starts nothing and leaves everything else working. A computer that cannot make splats is offered no
Brush and says so in one line.

**Settings, "Programs".** Each program: state, version, size, licence and release page, "Download",
"Cancel" or "Remove" (which asks once), and an older version still on the disk. A computer with too
little memory for a dense mesh says so beside OpenMVS, with what still works.

## About and licences

**About Recce Studio.** The version, the build, whether it is the packaged app, an installation (a
node's or a server's) or runs from source,
the system, the Python, the numbers a phone app is held to, this computer's server and node, and the
downloaded programs that are installed. "Copy details" copies them as text for a bug report; no host
name, address, folder or person is in it. Under it the terms in three lines, and links to Licences,
the user guide and the source.

**Licences.** The terms of what is installed; the table of what each kind of licence asks; every part
with its version, what it is, its licence and what carries it, grouped by kind with the one that asks
most first, and a filter by name or licence with a count; then the web pages' own parts with their
licence texts. The page says whether the list comes from the package, from an installation or from
one run from source ([licence inventory](../reference/licence-inventory.md)).

On a Mac the app's Help menu has "User guide", "About and version" and "Licences"; the system's own
About item stays.

## Signing in, sends and downloads

- **Signing in.** The key button says whether the browser is signed in and takes the token the
  Studio prints. A Studio with sign-in links on, the default when it opens the browser itself, is
  opened with the link it prints instead, or one from `recon studio --login-link`.
- **A send from this computer** goes on while the person looks at other pages. A chip at the bottom
  right says how far it is, with **Open** and **Cancel** (which asks). Closing the tab warns, and
  opening another catalog is refused until the send ends or is cancelled.
- **Downloads** (export, model export, marker sheet) are the browser's own, with its progress. An
  export says that it is being prepared, and names the files that were gone already.
- **What a model does not know** stands first: on the Report above every number, in the datasheet
  panel, and on the phone's results page. A failed pass says its own sentence.
- **Shares and servers.** Each share says who can open it; one on a local or Tailscale address says
  "Opens only on your network or Tailscale". A finished job can be deleted from its
  server, after a question. A server's owner sets the public address of share links in Settings.
- **Workflows** show **Housing port** (Flat, Dome, Not sure) where the workflow is under water.
- **Working size**, on the camera step of every workflow: Default, 1,600, 3,200, 4,800, 6,400 px or
  Full size. One line under it: a larger size finds more detail and takes more time and memory, and
  camera positions use features found at up to 3,200 px. A system workflow shows it locked; a
  person changes it on a copy. A size no node can hold is refused when the pass is started.
- **Crop to the subject**, on the dense mesh step of every workflow: Off or On, Off in every system
  workflow. One line under it: for an object, the dense mesh is cut to the volume the cameras look
  at; leave it off for a place; the cut can take the ends of a tall or long object shot from close.
  The quality report says what was cut, or that the cameras look at no one place.

## Navigation

- From Projects a person opens a project, creates one, or opens pairing or settings. On the phone a
  project is pushed over Projects, with the system's back gesture.
- Inside a project the tabs move between pages; the scene's selection and the timeline's cursor
  belong to the Live page and reset elsewhere.
- Every action on a page is a verb in the command palette (Cmd+K or Ctrl+K). The palette lists the
  view, gap, full-pass and share verbs today; the CLI and MCP verbs are planned (RC-05 §5).
- Breadcrumbs drill in without losing place.

## URL structure

| Path | Surface |
|---|---|
| `/` | Projects |
| `/pairing` | Pair a phone |
| `/settings` | Settings |
| `/about`, `/about/licences` | [About and licences](#about-and-licences) |
| `/nodes` | Render nodes |
| `/workflows` | Workflows |
| `/projects/{id}` | Live view |
| `/projects/{id}?pass=`, `/projects/{id}/report?pass=` | [An earlier pass](#the-passes-of-a-project), read-only |
| `/projects/{id}/report`, `/jobs`, `/shares`, `/import`, `/library`, `/develop` | A project's other pages |
| `/phone/projects/{id}` | A project's results for the phone app, without the Studio's bars |
| `/phone/projects/{id}/plan` | The plan before the next pass for the phone app, without the Studio's bars |

The app is a single-page build with a fallback page, because project ids are runtime data. The API
sits beside it at `/api/v1` ([RC-TA](../adr/RC-TA.md#contracts)).

## Shell regions

The persistent frame, from top to bottom (RC-05 §5): the top bar (48 px, taller where a project's
bar takes more rows); the outliner (264 px),
the scene and the inspector (300 px; 392 px wide when open); the timeline (176 px); the status bar
(28 px). Below 1,280 px the outliner and inspector open as drawers over the scene; below 760 px
they are sheets from the bottom.

## Shared tokens

The tokens every surface inherits, by name. Values live in RC-05 and in
`apps/studio/src/app.css`; a UXS never restates them.

| Group | Tokens | Defined in |
|---|---|---|
| Surfaces and text | `--bg-app`, `--bg-panel`, `--bg-raised`, `--bg-field`, `--bg-hover`, `--border`, `--border-strong`, `--text`, `--text-dim`, `--text-faint` | RC-05 §2.1 |
| Supporting | `--accent-soft`, `--on-fill`, `--on-photo`, `--bg-label`, `--scrim`, `--grid-line`, `--shadow-pop` | RC-05 §2.1 |
| Meaning | fill and ink pairs: accent, new, truth, warn, error, measured, inferred, not seen, pass, fail, undecided, AI | RC-05 §2.2 |
| Ramps | coverage and confidence ramps | RC-05 §2.3 and §2.4 |
| Type | `--fs-xs` to `--fs-2xl`, `--fs-read-md` to `--fs-read-xl`; IBM Plex Sans, Mono and Serif | RC-05 §3 |
| Space and shape | `--sp-1` to `--sp-8`, `--r-1` to `--r-3`, `--r-pill`, `--dur-fast`, `--dur`, `--ease` | RC-05 §4 |

A token that a second surface would want a different value for is per-UXS; one that no surface
would is here (the test for where a token belongs).

## Controls

Rules every surface follows for its controls (owner, 2026-12-24). The components live in
`apps/studio/src/lib/ui/`.

| Need | Control | Rule |
|---|---|---|
| One choice out of a few | A segmented bar (`Segmented.svelte`): one line, exactly one segment on | Never a row of separate buttons or chips for an exclusive choice. Up to about five short labels in the bar; further options go in the menu at the bar's end, so it stays one line |
| One choice out of many, or with long names | A menu (`select`) | The same rule: one control that shows the one chosen |
| Any number out of a set | Checkboxes, or chips that each toggle | Chips are for filters and tags, where several can be on |
| On or off | A switch with its state in words (ON, OFF), or a checkbox | Colour never carries the state alone |
| A value on a scale | A slider that fills from its zero toward the handle, stronger the further it is (`Slider.svelte`), with the number beside it | A tick marks zero; a double click returns to it |
| Controls in one row or group | One height (36 px) | A field never stands taller than the menu beside it |

Words are kept few: an icon stands before a label where it helps recognition (the colour and tone
controls of Develop, the steps of a workflow), a phase or kind of thing has its own colour, and a
hint goes in the control's title, not in a sentence beside it. Each product and each stage that
makes one has one picture, used wherever it is named, beside its words
(`apps/studio/src/lib/productIcons.ts`); it takes a state's colour only where the place shows a
state, and the fill weight where the product is made or selected.

## State persistence

| What | Where | Key |
|---|---|---|
| The Studio token | Browser `localStorage` | `recce.studio.token` |
| The send of photographs from this computer | The page's memory, outside any page | Ends with the tab, which warns first |
| Theme | Browser `localStorage` | `recce.studio.theme` |
| Reduced motion | Browser `localStorage` | `recce.studio.motion` |
| The Live view's coverage and camera layers, per project | Browser `localStorage` | `recce.studio.view.{id}` |
| What of the first setup is done or skipped | The Studio's home, `first_run.json` | |
| Rented render nodes, on or off | The Studio's home, `studio_settings.json` | `rented_nodes` |
| The phone's Studio token | The phone's Keychain | |
| The phone's open project, the projects opened on it (per Studio and catalog) and the last list read | The phone's `UserDefaults` | `openProject`, `recentProjects`, `cachedProjects` |
| The projects' pictures on the phone | The phone's Caches, `Recce/thumbnails` | |
| The Library's view: thumbnail size (`size`), names shown (`names`), the key hint (`hint`) | Browser `localStorage` | `recce.studio.library` |
| A project's content | The project folder and its catalog | RC-03 §3 |

## Entry points

- **The Studio:** the built UI served by `recon studio --ui <build folder>`, opened in a browser
  (the Electron shell is planned).
- **The phone:** the capture app, paired with a Studio by its QR code, or by address and code.
- **A share link:** `/s/{share_id}/` on the share gateway, with nothing installed.
- **An agent or a robot:** the HTTP API, `gaps.json`, and later the MCP tools; never a page.

## Surface map

```mermaid
flowchart LR
  PROJ[Projects] --> PRJ[Project: Live]
  PROJ --> PAIR[Pair a phone]
  PROJ --> SET[Settings]
  PRJ --> REP[Report]
  PRJ --> JOB[Jobs]
  PRJ --> SHR[Shares]
  PRJ --> IMP[Import]
  PRJ --> LIB[Library]
  PRJ --> DEV[Develop]
  LIB --> DEV
  SHR -. publishes .-> VIEW[Share viewer]
  PH[Phone app] -. photographs .-> PRJ
  PH --> RES[Results]
```

## Surfaces that need a UX spec

A UXS specifies one surface's static appearance: tokens, layout, component states and
accessibility. Behaviour belongs to an RFC. The first is
[UXS-0001 Compare two passes](UXS-0001-compare-two-passes.md) (Draft); then
[UXS-0002 The plan before the next pass](UXS-0002-the-plan-before-the-next-pass.md) (Draft). The mock-ups are the visual
ground truth, so a first UXS carries "Verified against prototype" only once checked against the running
Studio. The list is in [the UXS index](index.md).

## Changelog

- **v0.45, 2027-01-01.** Measuring is a panel under the model with six tools, one sentence, one
  card and one table of everything measured; the list of distances leaves the outliner.
- **v0.44, 2027-01-01.** The Report opens with the size of the model: one length drawn on it, and
  the tables folded under **The numbers** ([The size on the report](#the-size-on-the-report)).
- **v0.43, 2026-12-31.** Scale bars are given and their ends marked on the Report
  ([Scale bars on the report](#scale-bars-on-the-report)); **Which scale to use** names bars.
- **v0.42, 2026-12-31.** Control points place the model: roles, **Place the model**, their shapes in
  the view and the export panel's line ([Check points on the report](#check-points-on-the-report)).
- **v0.41, 2026-12-31.** Check points are seen on their photographs and on the model, and the
  printed scale sheet on its photographs ([Check points on the report](#check-points-on-the-report),
  [Check points on the model](#check-points-on-the-model)).
- **v0.40, 2026-12-31.** The line about check points carries the model's size; a model that does
  not fit them and points on a line are said; a node or server installation is not called the
  packaged app; the end of a receiving run and a retry of an outdated addition are refused.
- **v0.39, 2026-12-31.** Surveyed check points are given on the Report, which says the error at
  points left out of the fit ([Check points on the report](#check-points-on-the-report)).
- **v0.38, 2026-12-31.** A failed or cancelled pass is tried again from the Jobs page, and a run
  left open is ended from the Live page's Runs panel.
- **v0.37, 2026-12-31.** A typed "±" means what a shown one does; a GPS-sized model says where its
  lengths' "±" comes from; the setup offers a server and nodes where this computer cannot compute.
- **v0.36, 2026-12-30.** A new project's workflow is chosen from the first photographs that
  arrive, and a person's own choice comes first (owner).
- **v0.35, 2026-12-30.** The "±" of a length counts its two clicks and holds 19 times in 20; a line
  under the measurements says what it covers, and GPS gives none.
- **v0.34, 2026-12-30.** What to photograph is said once: with a finished pass, "Before the next
  pass" in the Studio's Live page, the report, the phone and what an agent reads; the preview's gap
  list only without a pass or when its numbers are chosen; findings explain
  and do not ask (owner).
- **v0.33, 2026-12-30.** Back up a catalog as one download, and import a backup, on each catalog
  card in Settings.
- **v0.32, 2026-12-30.** One stray photograph from another lens is not "several lenses", in the
  findings or before the next pass.
- **v0.31, 2026-12-30.** A resting render node says why it takes no work; default memory is said.
- **v0.30, 2026-12-30.** The plan before the next pass is drawn in 3D, on the Live page behind a
  Plan switch and on the phone as a picture from above that opens a page of its own (owner).
- **v0.29, 2026-12-30.** With a finished pass, the phone's project screen and the Live page say
  "Before the next pass": what to do, why, where, and what changed (owner). "+ Splat" and the other additions make only what they name and what the
  pass holds, not every product the workflow has on (owner). A project's card keeps the picture of
  its best result: a preview or a pass without a product does not take its place. The photograph a
  splat is first seen from no longer changes as photographs arrive. The project's history names the
  phone that started or stopped a pass, and the phone stops asking about a lost request after 5 minutes. An export leaves out the
  viewing copies, which the Studio makes again.
- **v0.28, 2026-12-30.** A project's screen on the phone can start a first look or a full pass, add a
  product and stop a pass, behind a switch on the Pair a phone page (ADR-0036).
- **v0.27, 2026-12-30.** The phone follows the Studio (owner). A card and a project's screen carry
  the pass's outcome, and the app's 80% line goes. The screen says a running or failed pass, sizes
  from GPS, and what to photograph next. The results page shows a cameras-only pass, opens from the
  photographed side, and names each product and step as the Studio does. The Live view frames the whole of a pass with cameras of its own when it
  arrives; a pass of cameras only is drawn with them and says what it holds; a large splat is drawn
  from a viewing copy, with the dense mesh in view while it loads; a splat is first seen from a
  photograph that sees much of the subject (owner).
- **v0.26, 2026-12-30.** The Live view and Compare in 3D open from the side the photographs were
  taken from, and Fit returns there (owner). While photographs arrive the view makes room for them
  and does not turn.
- **v0.25, 2026-12-29.** A workflow for photographs with every product off says that it makes the
  cameras and their points; a pass with none offers "+ Dense mesh" and "+ Splat"; where a mesh is
  expected, the Share and Export panels say that the pass has none. Two passes are compared in 3D: one view and an A | B switch, from the
  comparison's dialog (owner).
- **v0.24, 2026-12-29.** The line under Crop to the subject says what the cut can take.
- **v0.23, 2026-12-29.** The Live view of an earlier pass without a viewing copy of its dense mesh
  says that one is being made and offers the full mesh.
- **v0.22, 2026-12-29.** What a person can switch is a switch (a track with a knob), everywhere;
  what only states on or off, as in a workflow shipped with Recce, says it in words. A setting with
  one choice is text. Every step of a workflow has a picture, and the chosen step's settings are
  rows: name, control, why (owner).
- **v0.21, 2026-12-29.** The dense mesh step of a workflow has Crop to the subject.
- **v0.20, 2026-12-29.** Each pass's row carries a small picture of its model, and a comparison
  shows both (owner).
- **v0.19, 2026-12-29.** The camera step of a workflow has a working size.
- **v0.18, 2026-12-29.** Points the mesh misses and several lenses are shown by default; a
  photograph turned on end is the same lens; rare, small changes of exposure are no finding; no
  guessed cause stands under a blurred photograph.
- **v0.17, 2026-12-29.** One picture for each product and each stage that makes one, wherever the
  Studio names it.
- **v0.16, 2026-12-28.** The passes of a project: their list on the Live page, an earlier pass opened
  read-only under a strip, the previous pass's line as a link, and two compared by their figures.
- **v0.15, 2026-12-28.** A pass with a failed product: its mark beside the cameras' badge, what
  Jobs, the Live page and the report say of it, and making one product again.
- **v0.14, 2026-12-28.** The findings shown by default are a named list; the other measured ones
  stand under "Not yet checked on real sets"; a focal-length finding of an older camera solve is
  left out and says so; what was not assessed is in plain words.
- **v0.13, 2026-12-28.** The full pass's findings, without the coach: in the Live page's "Next
  capture" panel where there is no preview, in the report's "What to shoot next", and per
  photograph in the Library's details.
- **v0.12, 2026-12-28.** Render nodes: the pipeline as counts, what needs attention, a table with
  sorting and filters and one node's detail; the "Rented render nodes" setting.
- **v0.11, 2026-12-26.** Protected projects; **Add** beside a found catalog folder; a share link that
  opens only on the network; sign-in links on where the Studio opens the browser.
- **v0.10, 2026-12-25.** The words that guide a capture.
- **v0.9, 2026-12-25.** The phone app's two levels: Projects and a project.
- **v0.8, 2026-12-25.** A project's results on the phone.
- **v0.7, 2026-12-25.** The setup after the first start.
- **v0.6, 2026-12-25.** Several linked servers: Settings, Render nodes and the workflow editor;
  invitations and members; no server address is typed on a project's pages.
- **v0.5, 2026-12-25.** The Measure tool, its key and its two sections; export at true size; what a
  full pass left out, on the Report, the datasheet panel, the job's card, Projects and the Library;
  the project's bar is fitted by measure, with nothing cut off.
- **v0.4, 2026-12-24.** The Render nodes and Workflows pages and the menu on pages outside a
  project; QR pairing; the Live view's splat and camera-only behaviour and its stored layers.
- **v0.3, 2026-12-24.** The Library tab of a project, its keys and stored view; tabs with icons;
  the projects page is called Projects (owner).
- **v0.2, 2026-12-24.** Controls: one control for an exclusive choice, sliders that fill from
  zero, one height in a row, icons and colour before words (owner).
- **v0.1, 2026-12-23.** First version, from RC-05 and the Studio's routes.
