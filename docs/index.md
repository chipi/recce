# Recce

An open-source reconstruction engine that turns photographs into 3D models (camera poses, point clouds, meshes and gaussian splats) and says what it knows and what it does not: scale, frame, coverage and uncertainty.

Version 0.2.0 is the newest release ([release notes](releases/0.2.md)): the complete path
from photographs to a model with a stated quality, on one's own machines, and what to photograph
before the next pass. The [user guide](guide/index.md) is the place to start for using it. The
other sections are the project's own documents: what Recce is, the decisions behind it and the
working notes.

![A project in the Studio: the dense mesh of a courtyard, its layers and its gap list](assets/screenshots/studio-model.png)

*The Studio's live view of a project, on the public ETH3D courtyard set (Schöps et al.,
CC BY-NC-SA 4.0).*

| Section | What it holds |
|---|---|
| [User guide](guide/index.md) | Using Recce: install, a first project, the quality report, workflows, render nodes, the phone, the desktop app |
| [Photogrammetry: Recce](photogrammetry/concept/index.md) | The concept package RC-00 to RC-05, the brief, the architecture sketch and the first use cases |
| [Product and visual reference](prd/index.md) | RC-PA: audiences, promises, principles; the PRDs ([uxs](uxs/index.md) holds RC-IA and the UX specs) |
| [Technical reference and decisions](adr/RC-TA.md) | RC-TA: components, contracts, constraints, stack and the state board; the ADRs; the [RFCs](rfc/index.md) |
| [Live lidar scouting](live-lidar/concept/index.md) | A sister product: the vision draft for a vehicle that scouts ahead with a live lidar map |
| [Reference](reference/index.md) | Theory, tools, product analysis, datasets, the Step 0 close-out and the audit |
| [Licensing](LICENSING.md) | MIT, and the rules that keep it honest |
| [Working notes](wip/index.md) | Dated research and reviews; they may be superseded |

## Document names

The two-letter prefix `RC` marks every Recce document; `LL` marks the live lidar sister product.
Numbers follow the artifact:

| Name | What it is | Where |
|---|---|---|
| `RC-00` to `RC-05` | The concept package, narrative, in reading order | `photogrammetry/concept/` |
| `RC-brief`, `RC-architecture-sketch`, `RC-use-cases` | Working documents that sit beside the package | `photogrammetry/concept/` |
| `RC-PA`, `RC-IA`, `RC-TA` | The three reference documents: product (audiences, promises, principles), visual contract (surfaces, navigation, tokens), technical (components, contracts, constraints, stack, state board) | `prd/`, `uxs/`, `adr/` |
| `PRD-NNNN`, `UXS-NNNN` | One product question or one user-facing surface | `prd/`, `uxs/` |
| `RFC-NNNN` | One open technical question; four digits | `rfc/` |
| `ADR-NNNN` | One settled decision; four digits, append-only | `adr/` |
| `RC-P<n>`, `RC-M<n>` | Step 0 prototypes and mock-ups | `prototypes/`, `mockups/` |

Source: [chipi/recce](https://github.com/chipi/recce).
