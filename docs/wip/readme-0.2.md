# README for 0.2 (proposal)

Status: proposal of 2026-12-30. `README.md` is not replaced: its install part waits for the easy
start. Below the rule is the proposed text. On the move to the repository's root, the links change
from `../` to `docs/`, and the badges at the top of today's README stay as they are. **IN WORK**
marks what is not merged: each such line is rewritten or removed before the text is published.

---

## Recce

Recce turns your photographs of an object or a place into a 3D model, on your own computers. With
each model it says what it does not know, and what to photograph next. It is for people who take the
photographs: with a camera, an action camera, a drone or an iPhone, above water or below. Nothing is
sent to a cloud service.

![A project in the Studio: the dense mesh of a courtyard and its layers](../assets/screenshots/studio-model.png)

*The public ETH3D courtyard set (Schöps et al., CC BY-NC-SA 4.0).*

## What you get

- **A model:** camera positions, a point cloud, a textured mesh and, if you want it, a gaussian
  splat. Photographs are enough; an iPhone's LiDAR depth is used when it is there.
- **A list of what to shoot next**, at most three things at a time, drawn on your model.
- **A report that does not overstate:** the size, or that it is unknown; what the model is fit for;
  what was not checked.
- **Your files:** export to OBJ, GLB, PLY, STL or 3MF, share a link, back up the lot as one file.

## Start

**IN WORK:** one download for Mac and Linux, with Windows as a preview. Until it is merged, Recce
runs from its source code.

You need a Mac with Apple silicon or an x86-64 Linux computer, `git`, `make`,
[`uv`](https://docs.astral.sh/uv/) and Node.js 22.17 or newer. A dense mesh also needs a Recce server,
a render node and [OpenMVS](../guide/install.md#external-programs-for-a-full-pass), which you install
yourself. The [install guide](../guide/install.md) has the steps.

## Good photographs

Overlap each picture with the next by two thirds, walk around the subject and do not turn on the
spot, go round again from higher up, and keep the zoom fixed.
[Capture tips](../guide/capture-tips.md) say more.

## Limits

- Accuracy is not promised. Without a known length, the size of a model is not known or not checked.
- Glass, mirrors, plain walls and moving water do not reconstruct.
- A dense mesh needs a computer with memory to spare: a laptop with 8 GB cannot make one with the
  default limits.
- The iPhone app is built with Xcode; it is not in the App Store.
- The desktop app is not signed.
- Windows and Intel Macs are not served (Windows: **IN WORK**).

## Documentation

- [User guide](../guide/index.md): from install to sharing a model.
- [How photogrammetry works](../reference/photogrammetry-primer.md).
- [The design and its decisions](../adr/RC-TA.md), for those who change Recce.

## Licence

[MIT](../LICENSING.md). The tools Recce runs as separate programs keep their own licences. No
photograph set is in the repository; the screenshots show the ETH3D courtyard set, CC BY-NC-SA 4.0.
To work on the code, read
[AGENTS.md](https://github.com/chipi/recce/blob/main/AGENTS.md).

---

## What moves out of the README

The parts diagram, the table of source folders, the list of targets and the long document table are
for people who change Recce. They go to a `CONTRIBUTING.md`, which the repository does not have yet.

## Notes

- "Nothing is sent to a cloud service" holds for the Studio, the server, the nodes and the phone app.
  A hosted model behind your own agent is the exception, and
  [Connect your own agent](../guide/agents.md#what-leaves-your-machine) says so. A node on somebody
  else's machine lets them read what it processes. The README says both or neither; this is for the
  owner to decide.
- The screenshots date from 0.1.0. They are taken again before this text goes out
  ([list](guide-plan-0.2.md#screenshots)).
