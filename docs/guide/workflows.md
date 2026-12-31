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
their points; [add a dense mesh or a splat from the pass](compare-passes.md#cameras-only-first-products-afterwards).

**Which one for an object photographed with a camera?** Start with **Cameras only** to see that the
photographs join, then add the dense mesh.

Shipped workflows are locked. The dense mesh and the splat need
[external programs](install.md#external-programs-for-a-full-pass), which the desktop app downloads
when you first need them.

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

## Settings worth knowing

Shipped workflows are locked: duplicate one to change a setting.

**Lens** (**Cameras and matching**): **Auto**, **Normal** or **Fisheye**. It shows in **Action
camera**, **Underwater action camera** and their copies. **Auto** reads the files, and where a lens
type that Recce only guessed places almost nothing, tries the other. **Normal** is for straightened
pictures, such as a "Linear" mode. Your choice is used as it is.

**Working size** (**Cameras and matching**): the longest side, in pixels, of the photographs the
pass works on. **Default** is 3,200 px for photographs alone and 1,600 px for photographs with
depth. The other choices run from 1,600 to 6,400 px, and **Full size**. A larger size finds more
detail and takes more time and memory. Camera positions use features found at up to 3,200 px.

**Crop to the subject** (**Dense mesh**, off by default): the dense mesh is cut to the volume the
cameras look at. Switch it on for an object and leave it off for a place. The cut can take the ends
of a tall or long object shot from close.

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
feature search for **Cameras and matching**, or the training size and steps for **Splat**.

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
