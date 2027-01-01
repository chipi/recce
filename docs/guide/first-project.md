# Your first project

A project holds the photographs of one place, every run of them, and what Recce made from them.
You need a [running Studio](install.md). The desktop app makes the models by itself; a Studio run
from the source code also needs a [server and a node](render-nodes.md) for a full pass.

## Create the project

1. On **Projects**, under **New project**, type the name of the place (at most 30 characters).
2. Leave **Workflow** on **Chosen from your photographs**. The first photographs that arrive
   choose it ([how](workflows.md#chosen-from-your-photographs)). Pick a workflow instead when you
   know better, such as **Underwater DSLR** or **Drone**.
3. Press **Create project**.

You can change the workflow at any time from the project card's menu, **Workflow…**.

## Add photographs

With an iPhone, see [the iPhone app](phone.md): photographs arrive as you take them. With
photographs you already have, open **Add photographs**.

![The Add photographs page: the two sources, the folder browser, the accepted formats and the runs already in the project](../assets/screenshots/studio-import.png)

*Screenshot data: ETH3D (Schöps et al.), CC BY-NC-SA 4.0.*

Choose where the photographs are:

| Source | Use it when |
| --- | --- |
| **On the Studio's computer** | The files are on the computer the Studio runs on, on a disk or on a card in its reader. Open a folder, then add it with every folder under it |
| **On this computer** | Your browser runs on another computer. Drop files or folders, or use **Choose files** and **Choose a folder** |

The browser of the Studio's computer starts from your home folder, cards, disks and
`~/Recce/imports`. Name more folders with `--import-from` when you start the Studio.

What is accepted:

- JPEG, PNG, HEIC and RAW, up to 50,000 at a time.
- Videos (MP4, MOV, M4V, MKV, AVI), up to 8 GB and 2 hours each. Sharp frames become photographs.
- A photograph or video the project already holds is skipped. One you deleted from it stays out;
  **Bring them back** adds it again.
- A phone connected over USB is not read. Pair it instead.

A gap of half an hour between shots starts a new run.

A map, a logo or an overview picture often lies among the photographs. A picture with no camera
data and not the size of the others, where such pictures are few, is left out of full passes: the
page lists it, and **Include** brings it back. A picture the project already held is only pointed
out; reject it in the **Library** to leave it out.

## The live preview

Open the **Live** tab. Photographs from the phone are placed as they arrive. Imported photographs
are placed from the images and the focal length in their EXIF data. One without a focal length,
such as a video frame, is not placed in the live view; a full pass works out its camera from the
pictures. With no phone position and no scale reference, the model's size is unknown.

## Start a full pass

For a first try with photographs without depth, the **Cameras only** workflow shows whether they
join before you wait for a mesh ([how](compare-passes.md#cameras-only-first-products-afterwards)).

1. In the right panel, or on the **Jobs** tab, press **Start a full pass**.
2. Check the server it is sent to and the products listed. **No online node runs …** beside a
   product means no node can make it now.
3. Press **Start**. In the desktop app, the first pass that needs
   [OpenMVS or Brush](install.md#external-programs-for-a-full-pass) asks to download it.

The **Jobs** tab shows each stage, why it waits or failed, and **Cancel the job**. A cancelled
pass keeps its finished stages for the next one. The preview keeps working meanwhile.
**Try again** on a failed or cancelled job starts a new pass with the same settings and
photographs; steps already made are reused. If the photographs changed since, start a full pass.
An addition to a pass that is no longer the newest is not tried again: add it to the newer pass.

A capture that was never ended (the phone's app was closed, or the phone is gone) stays open. In
the live view's **Runs** panel, **End run…** ends it. The run takes no more photographs: those a
phone still holds for it are refused, stay on the phone marked rejected, and cannot be sent into
this run again. The Studio does not end a phone's run whose photographs arrived in the last
minute. It cannot see photographs a phone holds while it is offline.

![The Jobs page with two finished full passes and their stages](../assets/screenshots/studio-jobs.png)

*Screenshot data: ETH3D (Schöps et al.), CC BY-NC-SA 4.0.*

## Look at the result

<!-- screenshot: Live tab after a full pass, dense mesh, Passes panel and Next capture showing Before the next pass (replaces studio-model.png) -->

![A project's live view with the dense mesh, the layer list, the gap list and the photograph strip](../assets/screenshots/studio-model.png)

*Screenshot data: ETH3D (Schöps et al.), CC BY-NC-SA 4.0.*

The buttons above the model:

| Button | Shows |
| --- | --- |
| **Dense**, **Dense points**, **Plain**, **Splat** | The products of the pass; which appear depends on what was made. A button with **+** adds that product to a finished pass |
| **Measure** (M) | The [measuring tools](#measure-on-the-model), under the model |
| **Cameras** (C) | Each photograph as a camera with its picture |
| **Coverage** (V) | What was seen and what is missing, with gap pins |
| **Fit** (F), **Top**, **Front**, **Side** | The viewpoint |

Each full pass stays. See [list, open and compare passes](compare-passes.md).

**Floor grid** in the layer list draws the ground where the phone's depth gives it. It is off for a
model made from photographs alone, and over a splat or a point cloud, until you switch it on.

## Measure on the model

Press **Measure** (M). Six tools open under the model. Pick one, and do what the sentence says:
it asks for one thing at a time. What you click is drawn on the model, and the answer stands under
it: the figure, one line, and what limits it.

Measuring works where there is a mesh. **Backspace** takes the last spot back, **Escape** leaves
the tool, **Enter** finishes; the same are buttons. A click beside the model does nothing and says
so.

### How long

Click two spots. The tape between them shows the length. For the way round something, choose
**Several spots**, click along it and press **Done**.

### How high

Click the floor, then the top. Where Recce does not know well enough what is level on your model,
it says so: press **Pick three spots of floor** and click three spots of open floor, well apart.

### How steep

Click three spots on the slope, not in a row. The slope is drawn as a triangle with its angle from
level. It may ask for three spots of floor, as above.

### How much surface

Click round the edge, then click the first spot again. What is counted is coloured, and parts
with nothing counted are hatched. Only the surface you clicked on is counted: a roof or a rock
above it is left out, and Recce says so.

### How much heap or hole

Click round the edge of a heap or a hole, on the ground beside it, then click the first spot
again. Recce lays a base through your edge: what stands above it is one colour, what goes below it
another. Only the surface you clicked on is counted. Where the model has holes, the answer lies
between two figures: each hole is filled level with the surface round it, so a deeper pit or a
higher peak inside a hole is not covered. A wide hole, or a surface that lies over itself, gives no
figure.

### Cut through

Click two spots. The cut runs through both, **across the whole model**, not only between them. It
is drawn on the model and, beside the answer, seen square on with its width, height and a scale
line. **Save picture** keeps that drawing.

### How sure

A "±" stands beside a figure where Recce can tell one; **What does ± cover?** says what is in it.
It never says how close the model is to the real thing. Where the model has no size, figures are in
the model's own units: **Give one real length**, and every figure follows. Read
[what the ± of a length covers](quality-report.md#what-the-of-a-length-covers).

### The numbers

**The numbers**, under the answer, lists every length and shape: show or hide it, name it, delete
it (**Undo** stays for a few seconds), or click its row to look at it. **Download the table** saves
them as a CSV file.

An earlier pass is looked at and not measured on. A paired phone reads the figures; it measures
nothing, and shapes are not drawn there.

## Follow the gap list

While you photograph, the advice is the preview's. After a full pass it is
[**Before the next pass**](quality-report.md#before-the-next-pass), in the same place, and the gap
list steps aside. Set **Numbers from** to **Preview** to see the preview's list again.

The **Gap list** says what to shoot, why and where, worst first. **Show in 3D** points at the
place and **G** goes to the next gap. **Next capture** above it gives general changes for your
kind of capture: **Phone**, **Drone**, **Diver** or **Camera**.

A project whose photographs the preview never placed has no live preview: the timeline then shows
the full pass's photographs, and **Next capture** shows Before the next pass.

Shoot what is asked, add the photographs to the same project, and run another full pass.

## Sort out photographs

The **Library** tab shows every photograph of the project in a grid. You can reject and restore
photographs, delete the rejected ones to the trash, and **Verify the originals**. A rejected
photograph is left out of every later pass. The **Develop** tab adjusts the colour of RAW and
other originals.

Next: [read the quality report](quality-report.md).
