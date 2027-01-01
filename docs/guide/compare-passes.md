# Passes: list, open and compare

Every full pass of a project stays. The project shows the newest one. Open an earlier one, or
compare two, to see what more photographs or another setting changed.

## The list of passes

Open a project's **Live** tab. The **Passes** panel on the right lists the passes, newest first.
Each row shows:

- when the pass was made, and how many photographs it placed out of how many;
- **Partial result** or **Poor result** where the cameras earned that mark;
- the products the pass was asked for: made, failed, or not made in this pass;
- what changed against the pass before it: workflow, settings, placed photographs and so on;
- the size on disk, and a small picture of the model once the Studio has drawn it.

<!-- screenshot: Live tab, Passes panel with three passes, one of them cameras only -->

A pass that you add a product to is listed as a pass of its own.

## Open an earlier pass

Press a row. The view and the report then show that pass, under a line that names its date and the
newest pass's date. **Back to the newest** returns.

An earlier pass is read-only. You cannot measure on it, add a product, share or export it, and
**Before the next pass** is said for the newest pass alone. The Library, Jobs and Shares tabs
belong to the project as a whole.

## Compare two passes

1. In the **Passes** panel, press **Compare two passes**.
2. Pick two rows, then press **Compare**. **What differs** lists only the figures that differ:
   workflow and settings, the cameras' outcome, placed photographs, products, size, focal length
   and dense points.
3. Press **Compare in 3D** to see the two models in one view. The switch **A | B** (or the A and B
   keys) flips between the older pass and the newer one, under the same viewpoint. Choose **Dense
   mesh** or **Points**; a pass without the chosen one says so.

<!-- screenshot: Compare in 3D, pass A shown, with the fit sentence and the table of differences -->

The Studio lines the two passes up from the camera positions of the photographs they share. Where
it cannot, it says why, for example that they share fewer than three placed photographs. Only the
recorded figures are compared: the comparison does not tell you which model is nearer the truth.
To check a model, measure a distance you know ([measuring](quality-report.md#the-size)).

## Cameras only first, products afterwards

To find out whether your photographs join before you wait for a mesh, give the project the
**Cameras only** workflow (**Workflow…** in the project card's menu) and start a full pass. It
places the cameras and their sparse points and stops. It is for photographs without depth.

When the result looks right, add a product from that pass: in the live view press **+ Dense mesh**
or **+ Splat**, read what will run and on which node, and confirm. With two or more nodes, **Runs
on** there lets you [pick the computer](render-nodes.md#pick-the-computer-yourself). The product
stands on the cameras you saw.

If the pass is out of date by then, for example because you added or removed photographs, changed
the workflow's settings or updated Recce, all of it is made again, cameras included.
