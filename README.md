# Recce

[![CI](https://github.com/chipi/recce/actions/workflows/ci.yml/badge.svg)](https://github.com/chipi/recce/actions/workflows/ci.yml)
[![Docs](https://github.com/chipi/recce/actions/workflows/docs.yml/badge.svg)](https://chipi.github.io/recce/)
[![Release](https://img.shields.io/github/v/release/chipi/recce)](https://github.com/chipi/recce/releases)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Recce turns your photographs of an object or a place into a 3D model, on your own computers. With
each model it says what it does not know, and what to photograph next. It is for people who take the
photographs: with a camera, an action camera, a drone or an iPhone, above water or below.

![A project in the Studio: the dense mesh of a courtyard, its layers on the left, the gap list on the right](docs/assets/screenshots/studio-model.png)

*The Studio's live view of a project, on the public ETH3D courtyard set (Schöps et al.,
CC BY-NC-SA 4.0).*

## What you get

- **A model:** camera positions, a point cloud, a textured mesh and, if you want it, a gaussian
  splat. Photographs are enough; an iPhone's LiDAR depth is used when it is there.
- **A list of what to shoot next**, at most three things at a time, drawn on your model.
- **A report that does not overstate:** the size, or that it is unknown; what the model is fit for;
  what was not checked.
- **Your files:** export to OBJ, GLB, PLY, STL or 3MF, share a link, back up a whole catalog as one
  file.

## Start

Recce is one app, **Recce Studio**, for a Mac with Apple silicon (macOS 15 or newer) or x86-64
Linux (Ubuntu 24.04 or newer). The app makes the models on the same computer. When a model first
needs OpenMVS or Brush, two separate free programs, the app asks and downloads them from their
makers.

**No app is published yet:** the newest release, 0.2.0, has none. Build it from the source code,
with `git`, `make`, [`uv`](https://docs.astral.sh/uv/) and Node.js 22.17 or newer:

```sh
git clone https://github.com/chipi/recce.git && cd recce
make setup
cd apps/studio && npm run build
cd ../desktop && npm ci && npm run package
```

The package is in `dist/desktop/`. [From download to your first model](docs/guide/first-model.md)
goes on from there; [install](docs/guide/install.md) also shows how to run Recce in a browser
without the app.

## Good photographs

Overlap each picture with the next by two thirds, walk around the subject and do not turn on the
spot, go round again from higher up, and keep the zoom fixed.
[Capture tips](docs/guide/capture-tips.md) say more.

## Limits

- Accuracy is not promised. Without a known length, the size of a model is not known or not checked.
- Glass, mirrors, plain walls and moving water do not reconstruct.
- A dense mesh needs a computer with memory to spare: a laptop with 8 GB cannot make one with the
  default limits.
- A splat needs a Mac with Apple silicon or an NVIDIA graphics card.
- The iPhone app is built with Xcode; it is not in the App Store.
- The desktop app is not signed.
- Windows and Intel Macs are not served (Windows is planned for 0.3).

## Documentation

The documentation is published at **<https://chipi.github.io/recce/>**.

| Document | What it holds |
| --- | --- |
| [User guide](docs/guide/index.md) | From a first model to sharing it |
| [Photogrammetry primer](docs/reference/photogrammetry-primer.md) | The theory behind every stage |
| [Technical architecture](docs/adr/RC-TA.md) | Components, contracts, constraints, the decisions (ADRs) and open questions (RFCs) |
| [Concept package](docs/photogrammetry/concept/index.md) | RC-00 to RC-05: what Recce is, its data, its architecture, its design system |
| [Run a server on its own machine](docs/reference/run-a-server.md) | A server and its nodes away from the Studio's computer |
| [Tools overview](docs/reference/tools-overview.md) | Libraries, models, formats and products, with licences and platform support |
| [Public datasets](docs/reference/public-datasets.md) | Datasets for development, with ground truth and licences |
| [Licensing](docs/LICENSING.md) | MIT, and the rules that keep it honest |
| [Licence inventory](docs/reference/licence-inventory.md) | What the app carries, each part's licence, and what that means for you |

Working notes and dated plans live in [`docs/wip/`](docs/wip/index.md); they may be superseded.

## Status

Version 0.2.0 is the newest release ([release notes](docs/releases/0.2.md)): the path from
photographs to a model with a stated quality, what to photograph before the next pass, and one
app that makes the models on its own computer. The app is built from the source code; a signed
download is not published yet.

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

To change something, read [CONTRIBUTING.md](CONTRIBUTING.md). To report a vulnerability, read
[SECURITY.md](SECURITY.md).

## Licence

[MIT](LICENSE) for the source code. The packaged desktop app is passed on under GPL-3.0-or-later,
because of one part it carries: free to use for anything, and passed on only with its source
([inventory](docs/reference/licence-inventory.md)). External tools run as separate programs and keep their own licences, as do
optional plug-ins, model weights and datasets; see [Licensing](docs/LICENSING.md). No dataset or
capture is in this repository. The screenshots show reconstructions of the
[ETH3D](https://www.eth3d.net/) courtyard set (Schöps et al., CVPR 2017), which is licensed
CC BY-NC-SA 4.0.
