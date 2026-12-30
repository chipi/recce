# Workflows

A workflow says which steps a project runs and with what settings. Open **Workflows** in the top
bar.

![The Workflows page showing the iPhone with LiDAR workflow and its steps in six groups](../assets/screenshots/studio-workflows.png)

## The workflows shipped

| Workflow | For | Products of a full pass |
| --- | --- | --- |
| iPhone with LiDAR | Photographs with depth and position from the phone app | Textured mesh fused from the depth |
| Camera photographs | JPEG or HEIC stills from any camera | Dense mesh |
| Action camera | Wide-angle stills or video from an action camera | Dense mesh, splat |
| DSLR RAW | RAW from a DSLR or mirrorless camera | Dense mesh, splat |
| Underwater DSLR | RAW from a housed camera | Dense mesh, splat |
| Underwater action camera | An action camera under water | Dense mesh, splat |
| Drone | Aerial photographs | Dense mesh |
| Cameras only | Photographs without depth, to see first whether they join | None: the cameras and their sparse points |

A workflow for photographs without depth may have every product off. Its pass makes the cameras and
their points; add a dense mesh or a splat from the pass.

Shipped workflows are locked. The dense mesh and the splat need
[external programs](install.md#external-programs-for-a-full-pass) on a node.

## Chosen from your photographs

A new project that you give no workflow takes one from the first photographs that arrive:

| What arrives first | Workflow |
| --- | --- |
| A capture of the Recce phone app | iPhone with LiDAR |
| Only videos | Action camera |
| Only RAW files | DSLR RAW |
| Any other photographs, or a mixture, such as RAW and JPEG from one card | Camera photographs |

After an import, **Add photographs** says which workflow was chosen and why. The choice is made
once: photographs you add later do not change it. If you name a workflow for the first import, the
project takes that one. Nothing in the files says that they were taken under water or from a drone:
pick those workflows yourself.

The splat of **DSLR RAW** and **Action camera** is skipped, with a note on the pass, when no node
can train one.

## The six groups of steps

| Group | Steps |
| --- | --- |
| Input | Photographs, Video, Phone capture |
| Prepare | Develop RAW, Extract frames, Group by light |
| Geometry | Live preview, Cameras and matching, Scale and references |
| Products | Fused mesh, Dense mesh, Splat |
| Colour | Texture, Colour by range (not built yet) |
| Deliver | Datasheet, Share link, Print and export |

A step marked **always** cannot be switched off. Choose a step to see its settings, such as the
feature search, the housing port and lens for **Cameras and matching**, or the training size and
steps for **Splat**.

For video, a project without the **Extract frames** step still takes the video, with the default
frame settings.

## Make your own

1. Choose a workflow and press **Duplicate** (or **New**).
2. Switch steps **ON** or **OFF** and change their settings.
3. Press **Save as version N**.

Saving makes a new version. A project stays on the version it runs until you choose **Use version
N** on the project. **Export** and **Import…** move a workflow as a file.

To change the workflow of a project, use **Workflow…** in its card menu. Results already made
stay as they are until the project is run again.

## Choose where a step renders

- **Renders on** selects the [server](render-nodes.md) for the whole workflow, when more than one
  is linked.
- **Runs on**, in a step's settings, is **Any node that can** or the nodes you tick.

The page warns when a step would wait for a node, or would be skipped because no node can run it.
