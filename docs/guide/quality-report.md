# Read the quality report

The **Report** tab of a project says what the reconstruction is, what it is fit for and what it
does not know. It opens with one picture and one sentence; the rest is folded under **The numbers**
and **All the details**. Every line comes from the reconstruction's datasheet. **Show the datasheet**, at the end of the details, lists
the raw values.

The preview writes a datasheet when a run ends; a full pass writes a fuller one.

![The quality report: size unknown, what it does not know, what it holds and the four readiness stamps](../assets/screenshots/studio-report.png)

*Screenshot data: ETH3D (Schöps et al.), CC BY-NC-SA 4.0.*

## Can I trust a length on this model?

The report opens with your model and one length drawn across it, like a tape measure. Turn the model
to see where the length runs. One sentence under it says what you can trust, and the button beside it
says what to do next.

| You read | It means |
|---|---|
| "2 cm off." | The length was also measured on site, and the model was not lined up on either of its ends. **Try another length** steps through them; the line under the sentence says how many were tested and how far off the worst one was. |
| "Lined up on N surveyed points. No surveyed spot has tested it." | Every surveyed point was used to fit the model, so none is left to test it with. **Choose test points** keeps some out. |
| "Sized by your bar ... Not tested yet." | One length gave the model its size. Mark a second one to test it. |
| "Your lengths agree within 9 mm." | Two or more lengths agree, and better than your marks can tell: mark their ends in more photographs to know it closer. |
| "3 mm off." with "Sized by the others it reads ..." | You gave two or more lengths, and each is compared with what the others make of it. An amber one does not fit: check the length you typed. |
| "Its size comes from ..." | The metres come from the phone, a printed sheet or GPS, and no length you measured has been compared with them. |
| "This model does not know its size yet." | **Tell it one length**: mark a bar in the photographs, or type the length between two points on the model. |

An amber line such as "1 surveyed spot does not fit the rest." has **Show me**. Each such spot is
ringed on the model, with your mark and the surveyed place on up to three photographs, and the worst
length with and without it. **Leave it out** sets that point aside; you can bring it back under
**The numbers**.

A tested length says nothing about places far from the surveyed points, and lengths that share a
point are not separate tests.

**The numbers** holds the tables: every tested length, the surveyed points with their roles, and the
scale bars. On the Live page, **Size** shows the same length over the model. A paired phone shows the
sentence and one length.

## What it does not know

Read this box before any number. It can say, for example:

- only part of the photographs could be placed, or they fell into pieces that do not connect;
- coverage was not computed;
- the focal length is not determined, so depths and heights can be off by tens of percent;
- surfaces without texture are missing;
- under water, refraction at the housing's port is not modelled;
- which way is up is estimated, or not determined;
- no reference or check points were given, so accuracy is not checked. The reprojection error
  the live view shows, in pixels, is how well the photographs fit the model, not how accurate the
  model is. You can [check it against surveyed points](#check-your-model-against-surveyed-points);

## Check your model against surveyed points

If the place was surveyed (with a total station or RTK, say) and you can see the points in your
photographs, they can give the model its size, up and place, and the report can say how far the model
is from them. After a full pass, open **Report**, open **The numbers** and press **Add surveyed points**. Give the points, as
a file or as pasted lines, and their unit. A second file says where each point is seen in the
photographs; without it you [mark the points yourself](#mark-the-points-in-your-photographs).

Coordinates are in a local or projected frame with height up. Latitude and longitude in degrees must
be converted first.

The points, one a line, `label,X,Y,Z`; a first line of names is allowed:

```text
P1,455012.431,434108.220,38.114
P2,455018.902,434111.645,38.902
```

Where each point is seen, if you have it, one a line, `photo,label,x,y`. `x` and `y` are pixels of the photograph
at its full size, measured from the top left corner of the top left pixel. The photograph is named
as your file was, with or without its ending:

```text
DSC02861,P1,3519.27,4519.78
DSC02862.JPG,P1,3102.50,4470.12
```

A point needs at least two photographs that the pass placed; more, from well apart, place it better.
A file is at most 1 MB. Values are separated by commas, and a number is written with plain digits
and a point for the decimals.

### Mark the points in your photographs

Until something is marked, the report says how many points wait. Press **Mark points**, or **Mark**
in a point's row. The points come in the order to mark them, each far from those before it.

1. Choose a photograph from the row of thumbnails. Those that should see the point come first.
2. Click the photograph near the point. This click marks nothing: it shows that part of the
   photograph at four times its size.
3. Click the point. The mark is pending: nothing is stored yet. Move it with the arrow keys (one
   pixel of the photograph, a quarter with **Alt**), then press **Enter** or **Save mark**. **Esc**
   discards it.
4. Mark the same point in at least two more photographs, taken from well apart. With two, a wrong mark
   along the line of sight cannot be seen.

On a surveyor's printed target (black and white in four quarters) a click near the centre is
enough: where Recce is sure of the centre, the pending mark moves onto it and says so. **Use my
click** takes your own place back, and **C** asks again at the pending mark. It looks at that
photograph alone, and it stays silent on small, blurred or steeply seen targets. Look before you
save: it can be wrong. The report counts the marks saved this way.

After the first mark, a dashed line on the other photographs shows where the point can be; after the
second, a dashed ring. Both come from your own marks and the cameras, never from the surveyed
coordinates. They are places to look, not marks: find the point in the picture and click it.

Keys: **N** and **P** go to the next and previous photograph, **Enter** zooms in on the whole
photograph (after the arrows have chosen where), **Esc** discards a pending mark and then
goes back to the whole photograph, **Delete** removes the mark of the photograph shown and **Undo**
takes back the last change. Removing a stored mark asks once. A marked
photograph opens again from the list of marks.

The panel says how far each mark is from where all of them put the point, and flags one that stands
far from the others. Where it says that one of the marks is off, look at each: it cannot tell which.
**Download the marks** gives every mark, from the file and by hand, as one observations file.

Mark before you read the figures. Once an error has been shown, a mark you add, move or remove on
a point that already had marks in two photographs is counted in the report, for control points as
for check points: moving control marks until the check figure shrinks makes the figure mean less.
Marking a point for the first time, in another sitting, is not counted. A paired phone cannot mark.
Marks that are not used, such as those of a point gone from the points file, are listed under the
table, and **Remove the unused marks** takes them away.

Showing an error is recorded in the project's folder. Where it cannot be written, for instance on a
read-only location, the report says so and shows no error.

**Control points and check points.** Some points **place** the model: they are the control points.
The others are **held back**: they are the check points, and the error at them is how far the model
is from the truth. An error at the points a model was fitted to is small by construction, so it is
not shown as accuracy. With ten points or fewer seen in two photographs, all place the model. From
eleven, about a third are held back, spread over the site. You can change each point's role, hold
none back or set a point aside; the report says what you changed. A replaced file that adds or
removes points chooses again, unless you chose.

**Read it like this.**

- The first line is the error at the check points: typical (median), largest and how many. One or
  two are each given. "At 3 of 5" means two could not be used in this pass.
- **Placed, not checked** means no point is held back, or none of the held ones could be used. The
  model is where the points put it and nothing independent says how good that is. With four control
  points or more, the report gives each one's error from a fit that left it out. A point cannot be
  judged so where the others lie nearly on a line, and the report says it.
- A point more than three times the typical error of its role is named. It is still used. Set it
  aside, or check its height and where it is marked.
- **Sized from the points, not turned or placed** means the control points lie nearly on a line.
- **The surveyed points fit only as a mirror image** means a column is in the wrong place (north
  before east) or a sign is turned. The model gets its size and is not turned or placed.
- **Not placed** means fewer than three control points could be used, or the model does not fit
  them however it is fitted. Check the unit and the coordinates, the labels, and where each point is
  seen.
- The size comes from the control points. The report says how far the printed markers, your typed
  distances, GPS or the phone differ from it. A difference over 20% comes with "check the unit of
  the points": millimetres given as metres fit as well as metres do.
- **The placement covers the dense mesh ... not the fused mesh** means the pass has two frames.
  The files named second keep their own size, and get no `placement.json`.
- Without a unit the points place the model and give it no metres.
- **Points wait to be marked** means the points were given with no file of where each is seen, and
  nothing is marked yet.
- **Of the 6 check points: 4 marked by hand, 2 from the file** says who placed the marks behind the
  figure; **both** means a point has marks of each.
- **Check points marked again after their error could be seen** and **control points marked again
  after a check error could be seen** mean that marks changed once a figure had been shown, so the
  figure is less independent.
- **Marks made with a ring from earlier marks shown** counts the marks made where the Studio drew a
  ring about the place your earlier marks gave.

**What stays in the model's frame.** Files you download keep the model's own frame, not the
survey's. An exported model of a placed pass has `placement.json` beside the files: a matrix from
the files' coordinates to the survey's, after the origin. The plan, the rough surface and the advice
keep the pass's own vertical. A paired phone and a share show the figures, and no coordinate of the
place.

**A project that already had check points** is left as it was: the points only check it, until you
press **Place the model**. **Do not place the model** turns it back.

The figure speaks for the part of the model among your check points, not for what lies far from
them.

**See it on your photographs.** Press a point in the table. Each photograph that sees it is shown
about the point, with three marks:

- **given** (yellow cross): where your second file or your own mark says the point is;
- **model** (blue circle): where the model puts it, seen through that photograph's camera;
- **survey** (pink square): where the surveyed position falls, by a fit that did not use this point.

Cross off the target and circle on it: the point was marked wrongly in that photograph. Cross and
circle on the target and the square away from it: look at the surveyed coordinates, or at the model
around that point.

**See it on the model.** **Show on the model**, or **Check points** (**Survey points** where they place
the model) in the 3D view, draws each point
coloured and shaped by its error, with a line towards where the survey has it; a control point is a
triangle. The legend says when the lines are drawn longer than they are.

**The printed scale sheet.** Where the pass used it, the report can show the photographs it is
found in, the four corners of each marker, and each length of the sheet as it comes out in the
model. This is a fresh look at the photographs, not a record of the pass.

## Placed, partial, poor, failed

A pass carries the mark of its cameras. A product that failed, such as the dense mesh, has its own
mark beside it (**1 product failed**), and what succeeded is still delivered. The report names each
missing product and why.

## A partial result, and a failed pass

A full pass from photographs alone ends in one of three ways:

| What happened | What you get |
| --- | --- |
| 95% or more of the photographs in the model, in one piece, and the focal length determined | A result marked **Photographs placed** |
| Fewer than 95%, several pieces, or a focal length that the photographs do not determine or that is taken from the camera's file | A partial result: the report's first line under **What it does not know** starts "A partial result:" |
| Fewer than 65% | A partial result marked as poor: the line starts "A poor result:" |
| No model, or a handful of photographs (under 10%, or at most 5 and under half) | The pass fails and builds nothing |

The photographs determine the focal length when the fit gets clearly worse with it held wrong, and
pins it down closely. Points that land behind a camera during that check do not count.

The lines at 95% and 65% are first guesses. They follow the bands
[Pix4D's quality report](https://support.pix4d.com/hc/en-us/articles/202558679-Quality-report-specifications)
uses for the share of calibrated images. A poor result is delivered, so that you can look at what
came out: a set in two halves, or an archive of mixed photographs, can place well under 65% and
still hold a usable model.

**Photographs placed** says that much and no more: not that the whole subject is in the model,
and not that the model is accurate.

A partial result is usable for what it covers. The photographs left out, and what only they saw,
are not in it. Add photographs that overlap both the placed and the unplaced parts, then run the
pass again.

A pass that used the phone's positions or depth is not failed by these rules.

A failed pass shows on the **Jobs** tab. Its message starts with how many photographs were placed, or with
"no model", then says which of these happened:

| The message says | In plain words | What to do |
| --- | --- | --- |
| "the photographs did not match each other" | No two photographs were found to show the same thing | Check that neighbouring photographs overlap, and that they are sharp and light enough. Open water and plain surfaces give nothing to match |
| "too few photographs matched each other" | Some pairs match, but most photographs have no partner | Add photographs between the ones you have, with more overlap |
| "the photographs match each other ... but the cameras could not be placed" | The pictures fit together, but Recce could not work out where they were taken from. Often the lens it started from is wrong | See [Troubleshooting](troubleshooting.md#the-photographs-match-but-the-cameras-are-not-placed) |

## What it holds, and what to shoot next

**What it holds** counts the photographs joined, the separate pieces, the mesh triangles and the
extent. The extent is in metres only when the size is known, otherwise in model units.

**What to shoot next** is [Before the next pass](#before-the-next-pass). In a report of a preview
it is the [gap list](first-project.md#follow-the-gap-list).

**What the pass found** explains the result: what was measured first, then findings not yet checked
on real sets (closed until you open them), then possible causes that were not measured. It asks for
no photographs: those are all under What to shoot next.

<!-- screenshot: Report of a partial pass, size unknown, with What to shoot next and What the pass found -->

**Show the datasheet** also says, for a dense mesh or a splat, which program made it: the entry's
`tool` gives its name, version and source. A node that does not report it leaves it out.

## Before the next pass

After a full pass, a cameras-only one included, Recce gives you one list of things to do before you
photograph again, the most useful first. You see the same list, with the same numbers and words:

| Where | What you see |
| --- | --- |
| Studio, **Live** tab, **Next capture** | The list, and the plan on the model |
| Report, **What to shoot next** | The list and a link to the plan |
| [Phone](phone.md#before-the-next-pass), a project's screen | The list, and a plan you can turn |
| [Your own agent](agents.md) | The list |

The Studio, the report and the phone show the first three; **Show all** opens the rest. Each item says what to do, why (what was
measured) and where, with a photograph that circles the place where Recce knows it. After the next
pass the list says what is fixed, what is still to do and what it cannot compare. Where the size of
the model is not known or not checked, it also asks you to measure one distance with a tape.

In the Studio, **Plan** (the P key) draws the list on a rough surface of your subject: numbered
places, weakly seen parts tinted amber and, for some, suggested spots to stand. It switches on by
itself after a cameras-only pass that has things to do.

<!-- screenshot: Live tab with the plan on, numbered places and the Next capture list -->

**A side never photographed.** Where your photographs clearly go round a subject and leave 75
degrees or more of the circle out, the list says that you have not photographed it from this side,
and draws an arc there. It is told from the camera positions alone. It is not said for a wall, a
room photographed from inside or a flight straight down, nor where the photographs fell into pieces
or many are missing.

**While you add photographs** for the next pass, the list stays and says how many you added since:
they are what you are taking for its items. A full pass counts them.

**Limits.**

- Nobody has followed the list at a real place and compared the two passes. Its thresholds are
  first guesses.
- A top, an underside or something hidden behind something else is not named. Look for those
  yourself.
- A pass cannot tell what you never photographed, apart from the side above.
- A pass without a rough surface, such as one made before version 0.2, marks no places of this
  kind.
- An earlier pass has no list; its page shows what that pass found.

## The size

Photographs alone do not give a size. The report states which of these applies:

| It says | Where the size comes from |
| --- | --- |
| Size unknown | Nothing. Lengths in the model are not metres |
| Size from the phone's positions | The phone's own position estimates; not checked against a reference |
| Size from the photographs' GPS | [The positions in the photographs' files](#size-from-a-drones-gps); not checked against a reference |
| Sized from markers | Printed markers found in the photographs |
| From your distance | A distance you typed between two points |
| From scale bars | Bars of known length, their two ends marked by you in the photographs |

### Size from a drone's GPS

Most drones write into each photograph where it was taken. A full pass uses those positions to
give the model a size in metres, to set which way is up, and to note where on the map it is. You do
nothing extra. The live preview does not use them: the size appears after a full pass.

The report then reads **Size from the photographs' GPS**, and says how far the GPS positions and
the model typically differ, sideways and in height, and over how long a stretch. It also says if
some photographs were left out because their position did not fit.

A drone's height reading can jump between two flights. Where that keeps the positions from fitting,
Recce uses each flight's own heights, and the report says how big the jump is. The heights above sea
level are then not known to better than that jump. Flights are told apart by a break of more than two
minutes between photographs, so the photographs must carry their capture time.

That difference is not the error of the size. A GPS error that all positions share does not show
in it, so the size's error is not known until you measure a distance. Measure something of known
length, or use [printed markers](#set-the-size-with-printed-markers). With markers, they give the
size, GPS gives up and the map position, and the report says how far the two sizes differ.

#### A drone with precise (RTK) GPS

A drone with an RTK receiver writes into each photograph how good its position is. Where the file
says the solution is fixed and good to a few centimetres, a full pass also corrects the camera
solve with it, which can straighten a model that is bent. There is nothing to switch on. The pass
keeps the correction only where cameras it did not use come out nearer their positions, and the
report says by how much: "cameras it did not use are 6 cm off, before 39 cm". That figure is about
the cameras. It is not an accuracy of the ground.

- It takes 20 photographs with a precise position.
- Every fifth one is kept out of the correction to check it. The check cannot see an error that
  changes smoothly across the whole flight in the GPS itself; surveyed points can.
- Where GPS positions are left out, the report names their files.
- A float or single solution, and a drone or phone without RTK, change nothing in the solve.
- Flying straight down from one height, how high the ground is stays uncertain: expect about 1%
  of the flying height. Some photographs at an angle settle it.

The report warns that a model may be bent where the photographs look straight down from about one
height and no precise GPS corrected or confirmed them, with a drone or without. Add some photographs
taken at an angle, use a drone with precise GPS, or measure points on the ground and [check the model against them](#check-your-model-against-surveyed-points).

GPS does not give a size when:

- fewer than 10 placed photographs have a position with a height;
- the photographs were all taken close together, such as from one spot;
- the positions do not fit where the photographs show they were taken;
- the files hold no GPS, or the photographs are frames from a video;
- the project also has photographs taken with the Recce iPhone app, which carry its own
  positions.

If you flew a nearly straight line, you get the size but not up, north or the map position.

The map position stays on your computer. Share links, a paired phone and a connected agent do not
get it, and the server is sent only where the photographs were taken relative to one another, in metres. If you export the whole
project, it goes with it, as it is also inside your original files.

Update your Recce server and your [render nodes](render-nodes.md) first. With an older server,
the report says it could not use the positions.

### Set the size with printed markers

1. Press **Print scale markers** (in the **Full pass** panel). Print the A4 sheet at 100%. It has
   two markers with their centres 150 mm apart, and a 100 mm ruler to check the print.
2. Lay the sheet flat where the photographs see it, and do not move it while you shoot.
3. Run a full pass with the **Scale and references** step on (it is on by default).

The report says how well the markers agree with each other. That is not the error of the size. A
small marker sizes a large scene less surely: an error of 1 mm on a 15 cm bar is 4 cm across a
6 m scene. Where the model is ten times the marker's length or more, the report says this with
your model's figures. Measure one long distance to check it.

When the references disagree, the markers are not used and the report says which disagree.

### Set the size from a known distance

1. Press **Measure** (M) and pick two points whose real distance you know.
2. Press **Set the size from this…**.
3. Type the distance, choose the unit, and optionally the tolerance and a note. Press **Set the
   size**.

When the model already has a size of its own, **Which scale to use** lets you keep it or use your
distance.

### Set the size with a scale bar

Any bar of known length in the scene gives the model its size: a survey staff, a painted rod, a
tape pulled tight between two nails. It needs no code and no printed mark, only two ends you can
see.

1. Put the bar in the scene and leave it there while you shoot. Two bars, well apart, check each
   other.
2. In the report, under **Scale bars**, type the bar's length and choose its unit. A name is
   optional. **Good to ±** says how far off the length may be; left empty, it is half of the last
   digit you typed, at most 1%. Press **Add bar**.
3. Press **Mark ends**. Click a photograph where you see the end, click again on the exact spot in
   the zoomed view, and press **Save mark**. Mark each end in at least two photographs that look at
   it from different directions; a third shows a wrong mark.
4. **Next end** goes to end B, then to the next bar. Press **Close**.

After one mark, a dashed line shows where in another photograph the end lies along; after two, a
ring shows where your marks put it. Both are a help to find it. Mark what you see.

The report then says what the bars give. Bars are sized by a full pass: until there is one, the
marks wait.

- From two bars, it says by how much they differ, and the table says each bar's length as the
  others size it.
- From three, a bar that does not fit the others is said to disagree. It still counts until you
  press **Set aside**. Check its length and its marks first.
- That bars agree is not an accuracy check. To know how far the model is from the truth, use
  [surveyed points](#check-your-model-against-surveyed-points).
- A model that already has a size of its own, from GPS, the phone or printed markers, keeps it and
  the bars check it. To size it by the bars, open the live view and choose **Your bars** under
  **Which scale to use**.

A paired phone reads what the report says of the bars; giving and marking them is done in the
Studio.

### What the ± of a length covers

"3.42 m ± 0.03" counts how exactly your two points could be picked and how sure the size of the model
is. If nothing else is wrong, the true length lies within it 19 times in 20. **It does not count a
bend or a stretch in the model itself**: the way to see one is a second known distance, far from the
first and in another direction. A length without a ± is in metres whose error is not known, such as
those from GPS.

## Fit for

Each stamp is a fixed rule over the datasheet, shown with what it needs. It reads **Ready**,
**Not ready** or **Not known**.

| Stamp | Needs |
| --- | --- |
| Viewing on the web | A mesh from the full pass |
| Measuring | A scale checked against a known length |
| Placing a robot in it | At least 90% of the photographs joined, in one piece, with a real size |
| Printing in 3D | A closed mesh. Recce does not check this yet, so a mesh reads **Not known** |

A size from the phone's positions or the photographs' GPS alone, or from one typed distance that nothing checks, reads
**Not known** for measuring.
