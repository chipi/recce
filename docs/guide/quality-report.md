# Read the quality report

The **Report** tab of a project says what the reconstruction is, what it is fit for and what it
does not know. Every line comes from the reconstruction's datasheet. **Show the datasheet** lists
the raw values.

The preview writes a datasheet when a run ends; a full pass writes a fuller one.

![The quality report: size unknown, what it does not know, what it holds and the four readiness stamps](../assets/screenshots/studio-report.png)

*Screenshot data: ETH3D (Schöps et al.), CC BY-NC-SA 4.0.*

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
  model is;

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

**What to shoot next** is "Before the next pass", the same numbered things the phone and the live
view show, with a link to the plan on the model. If you added photographs since the pass, it says
how many. In a report of a preview it is the [gap list](first-project.md#follow-the-gap-list).

**What the pass found** explains the result. It asks for no photographs: those are all under What to
shoot next.

## The size

Photographs alone do not give a size. The report states which of these applies:

| It says | Where the size comes from |
| --- | --- |
| Size unknown | Nothing. Lengths in the model are not metres |
| Size from the phone's positions | The phone's own position estimates; not checked against a reference |
| Size from the photographs' GPS | [The positions in the photographs' files](#size-from-a-drones-gps); not checked against a reference |
| Sized from markers | Printed markers found in the photographs |
| From your distance | A distance you typed between two points |

### Size from a drone's GPS

Most drones write into each photograph where it was taken. A full pass uses those positions to
give the model a size in metres, to set which way is up, and to note where on the map it is. You do
nothing extra. The live preview does not use them: the size appears after a full pass.

The report then reads **Size from the photographs' GPS**, and says how far the GPS positions and
the model typically differ, sideways and in height, and over how long a stretch. It also says if
some photographs were left out because their position did not fit.

That difference is not the error of the size. A GPS error that all positions share does not show
in it, so the size's error is not known until you measure a distance. Measure something of known
length, or use [printed markers](#set-the-size-with-printed-markers). With markers, they give the
size, GPS gives up and the map position, and the report says how far the two sizes differ.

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
