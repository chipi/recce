# User guide

Recce turns photographs of a place or an object into a 3D model: camera positions, point clouds,
meshes and gaussian splats. It also says what it does not know: the size of the model, the places
the photographs do not cover, and the photographs it could not use. You work in the Studio, a web
app that runs on your own computer and holds your projects. The heavy processing, the full pass,
runs on render nodes, which are machines you (or someone who invites you) provide. An iPhone app
captures photographs with depth and position and sends them to the Studio as you shoot.

## The parts

| Part | What it does | Do you need it? |
| --- | --- | --- |
| Studio | Holds projects, imports photographs, shows the live preview and the results | Yes |
| Recce server | Takes full-pass jobs, hands their tasks to render nodes, keeps results and share links | For a full pass or a share link |
| Render node | Runs the processing stages of a full pass | For a full pass; at least one |
| iPhone app | Captures and sends photographs, shows results on the phone | Only to capture with an iPhone |
| Desktop app | Runs the Studio in a window of its own on a Mac or Linux, with a server and a node of its own | No; a browser shows the Studio too |

One computer can be Studio, server and node at once.

```mermaid
flowchart LR
  phone[iPhone app] -->|photographs| studio[Studio]
  camera[Camera, card or folder] -->|import| studio
  studio -->|full-pass job| server[Recce server]
  server <-->|tasks and results| node[Render nodes]
  studio -->|share link| server
```

Nodes connect out to the server; nothing reaches into a node. Phones talk to the Studio only,
never to the server or a node.

## Where to start

1. From download to your first model: this page is to come. Until it is written, follow
   [install and first start](install.md), then, before your first full pass,
   [render nodes and the server](render-nodes.md).
2. [Capture tips](capture-tips.md), before you shoot.
3. [Your first project](first-project.md).
4. [Read the quality report](quality-report.md), with what to shoot next.
5. [List, open and compare passes](compare-passes.md).

Then, as you need them:

- [The iPhone app](phone.md)
- [Share and export](share-and-export.md)
- [Back up a catalog](backup.md)
- [Storage, protection and archives](storage.md)
- [Workflows](workflows.md)
- [More computers: render nodes and the server](render-nodes.md)
- [The desktop app](desktop-app.md)
- [Connect your own agent](agents.md)
- [Troubleshooting](troubleshooting.md)

## Words this guide uses

| Word | Meaning |
| --- | --- |
| Capture set | The photographs of one place, with whatever was recorded about them |
| Reconstruction | A model built from a capture set |
| Run | One capture session or import inside a project |
| Full pass | The complete processing of all photographs, on render nodes |
| Quality report | What a reconstruction is, what it is fit for and what it does not know |
| Gap list | The places the live preview's photographs do not cover well, with what to shoot |
| Before the next pass | What to do before you photograph again, told from a finished full pass |
