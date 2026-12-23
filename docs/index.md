# Recce

An open-source reconstruction engine that turns photographs into 3D models (camera poses, point clouds, meshes and gaussian splats) and says what it knows and what it does not: scale, frame, coverage and uncertainty.

Step 0 is closed: thirteen prototypes tested the technology and seven mock-ups worked out the product. Nine prototypes are proven, one partly, one not proven, and two did not run (RC-P7, the central bet, waits for the build; RC-P11, the iPhone capture app, is now built). The concept package is written and audited, and the first end-to-end slice, with the Studio engine, a Recce server, a render agent, the Studio web UI and the capture app, is in the repository. Evidence: [Step 0 close-out](reference/step0-closeout-2026-11-27.md). Audit: [RC audit, 2026-12-23](reference/RC-audit-2026-12-23.md).

| Section | What it holds |
|---|---|
| [Photogrammetry: Recce](photogrammetry/concept/index.md) | The concept package RC-00 to RC-05, the brief, the architecture sketch and the first use cases |
| [Product and visual reference](prd/index.md) | RC-PA: audiences, promises, principles; the PRDs to come ([uxs](uxs/index.md) holds RC-IA and the UX specs to come) |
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
| `PRD-NNNN`, `UXS-NNNN` | One per user-facing surface; none written yet | `prd/`, `uxs/` |
| `RFC-NNNN` | One open technical question; four digits | `rfc/` |
| `ADR-NNNN` | One settled decision; four digits, append-only | `adr/` |
| `RC-P<n>`, `RC-M<n>` | Step 0 prototypes and mock-ups | `prototypes/`, `mockups/` |

Source: [chipi/recce](https://github.com/chipi/recce).
