# Recce

[![CI](https://github.com/chipi/recce/actions/workflows/ci.yml/badge.svg)](https://github.com/chipi/recce/actions/workflows/ci.yml)
[![Docs](https://github.com/chipi/recce/actions/workflows/docs.yml/badge.svg)](https://chipi.github.io/recce/)
[![Release](https://img.shields.io/github/v/release/chipi/recce)](https://github.com/chipi/recce/releases)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Recce turns photographs into 3D models on your own machines: camera positions, a point cloud, a
mesh and a gaussian splat. With every model it says what it knows and what it does not: its size,
its frame, what the photographs cover, and where to photograph next.

![A project in the Studio: the dense mesh of a courtyard, its layers on the left, the gap list on the right](docs/assets/screenshots/studio-model.png)

*The Studio's live view of a project, on the public ETH3D courtyard set (Schöps et al.,
CC BY-NC-SA 4.0).*

## What it does

- **From photographs to a model.** Photographs from a camera, an action camera, a drone or a
  phone go in; camera positions, a dense mesh, a dense point cloud and a gaussian splat come out.
  Photographs alone are enough. Depth from an iPhone's LiDAR is used when it is there.
- **A quality report with every model.** The report states the model's size or says that the
  size is unknown, lists what the model is fit for (viewing, measuring, placing a robot,
  printing) with the rule behind each stamp, and names what the pass did not determine.
- **A gap list.** Places seen from one side only or in too few photographs are marked in the
  model, each with what to photograph and the nearest photograph that shows it.
- **Workflows.** A workflow is the list of steps a project runs, from input to delivery. Eight
  ship with Recce (iPhone with LiDAR, camera photographs, action camera, DSLR RAW, two for
  underwater, drone, cameras only); a copy of one can be changed step by step.
- **Your machines as render nodes.** A Recce server hands each task to the node that finishes
  it first and shows the reason. A node is installed with one line from the Studio, on a Mac or
  on Linux, with or without a GPU.
- **Capture with an iPhone.** The capture app sends each photograph to the Studio as it is
  taken, and the Studio builds a preview while you walk.
- **Share and export.** A share link opens the model in a browser; an export writes files for
  other tools and for printing.

| | |
|---|---|
| ![The quality report: size unknown, what the model does not know, and what it is fit for](docs/assets/screenshots/studio-report.png) | ![A workflow: six groups of steps from input to delivery](docs/assets/screenshots/studio-workflows.png) |
| The quality report | A workflow |
| ![Render nodes: which node runs each stage, and each node's machine, memory and speed](docs/assets/screenshots/studio-nodes.png) | ![A project's full passes with their stages](docs/assets/screenshots/studio-jobs.png) |
| Render nodes | A project's full passes |

## The parts

```mermaid
flowchart LR
  phone[iPhone capture app] -- photographs, HTTPS --> studio
  card[Camera, card, folder] -- import --> studio
  studio[Studio: web app and service] -- full pass --> server[Recce server]
  server -- tasks --> n1[Render node]
  server -- tasks --> n2[Render node]
  studio -- share link --> viewer[A browser anywhere]
```

| Part | What it is | Where |
|---|---|---|
| Studio | The web app and its service: catalogs, projects, import, the live preview, results, the quality report | `src/recon/service`, `apps/studio` |
| Recce server | Takes a full pass, splits it into tasks, keeps the results | `src/recon/server` |
| Render node | Pulls tasks from a server and runs them | `src/recon/agent` |
| iPhone capture app | Captures with ARKit and uploads to a Studio | `apps/ios` |
| Desktop app | The Studio in an Electron shell with a server and a node of its own, for Apple silicon Macs and Linux | `apps/desktop` |

One computer can be all of them: the Studio, a server and a node run side by side on a laptop.

## Quick start

Recce runs from a checkout, on a Mac with Apple silicon or on x86-64 Linux. It needs `git`, `make`,
Python 3.12 or newer with [`uv`](https://docs.astral.sh/uv/), and Node.js 22.17 or newer for the
Studio's pages.

```sh
git clone https://github.com/chipi/recce.git && cd recce
make setup                              # the Python environment and the Studio's packages
(cd apps/studio && npm run build)       # the Studio's pages
uv run recon studio --ui apps/studio/build
```

The Studio opens in the browser, signed in. Make a project, add photographs, and the preview
starts. A full pass (the dense mesh, the splat, the quality report) runs on a Recce server with
at least one render node; the Studio's setup and its "Render nodes" page install both.

The [user guide](https://chipi.github.io/recce/guide/) walks through each step: installing, a
first project, reading the quality report, workflows, render nodes, the phone, the desktop app,
sharing and storage.

## Status

Version 0.1.0 is version 1: the complete path from photographs to a model with a stated quality.
Its known limits:

- The dense mesh needs OpenMVS and the splat needs Brush on a render node; Recce does not
  install them yet ([install](docs/guide/install.md)).
- The desktop app is not signed or notarised yet.
- The iPhone app is built from source with Xcode; it is not in the App Store.
- macOS on Apple silicon and Linux are served. Windows and Intel Macs are not.
- Moving a catalog's storage between disks is tested in the suite only, not yet on a real second
  disk.

Version 0.2 is in work and not released. The plan for it is among the
[working notes](docs/wip/index.md).

## Documentation

The documentation is published at **<https://chipi.github.io/recce/>**.

| Document | What it holds |
|---|---|
| [User guide](docs/guide/index.md) | Using Recce: install, a first project, the quality report, workflows, render nodes, the phone |
| [Photogrammetry primer](docs/reference/photogrammetry-primer.md) | The theory behind every stage |
| [Technical architecture](docs/adr/RC-TA.md) | Components, contracts, constraints, and the decisions (ADRs) and open questions (RFCs) |
| [Concept package](docs/photogrammetry/concept/index.md) | RC-00 to RC-05: what Recce is, its data, its architecture, its design system |
| [Run a server on its own machine](docs/reference/run-a-server.md) | A server and its nodes away from the Studio's computer |
| [Tools overview](docs/reference/tools-overview.md) | Libraries, models, formats and products, with licences and platform support |
| [Public datasets](docs/reference/public-datasets.md) | Datasets for development, with ground truth and licences |
| [Licensing](docs/LICENSING.md) | MIT, and the rules that keep it honest |

Working notes and dated plans live in [`docs/wip/`](docs/wip/index.md); they may be superseded.

## Development

```text
src/recon/        the engine package: Studio service, preview, Recce server, render agent, share gateway
tests/            tests for src/recon
apps/studio/      the Studio web UI (SvelteKit)
apps/desktop/     the Studio's Electron shell and its packaging
apps/ios/         the iPhone capture app (SwiftUI, ARKit)
docs/             the documentation site: user guide, concept, decisions, reference, working notes
prototypes/       Step 0 prototypes, one folder each, with a README and its result
mockups/          Step 0 mock-ups, one folder each
scripts/          repository tooling
```

`make help` lists the targets. CI runs everything (lint, every test, the Studio and desktop app
tests, the docs build and the docs checks) on a pull request, and `main` takes nothing
that did not pass; `make check` does the same on one machine. [AGENTS.md](AGENTS.md) holds the rules for a change.

## Licence

[MIT](LICENSE). External tools run as separate programs and keep their own licences, as do
optional plug-ins, model weights and datasets; see [Licensing](docs/LICENSING.md). No dataset or
capture is in this repository. The screenshots show reconstructions of the
[ETH3D](https://www.eth3d.net/) courtyard set (Schöps et al., CVPR 2017), which is licensed
CC BY-NC-SA 4.0.
