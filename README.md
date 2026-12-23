# Recce

An open-source reconstruction engine that turns photographs into 3D models —
camera poses, point clouds, meshes and gaussian splats — and always says what it knows and what it
does not: scale, frame, coverage and uncertainty.

It is built for three kinds of client at once: a person with a phone, a GoPro or a DSLR; robots
that hand over capture sets with known poses; and AI agents that read the engine's quality state
and decide what to capture next. Its flagship domain is underwater — large sets of high-resolution
RAW photos of wrecks and reefs — processed across all the machines its owner has, with rented GPUs
joining when a job outgrows them.

## Status

Step 0 is closed: thirteen prototypes (the technology) and seven mock-ups (the product) ran side
by side on public datasets. Nine prototypes are proven, one partly, one not proven (RC-P10), and
two did not run in Step 0: RC-P7 (distribution across machines, the project's central bet) waits
for the build, and RC-P11 (the iPhone capture app) is now built as `apps/ios/`. The numbers and
their limits are in the [Step 0 close-out](docs/reference/step0-closeout-2026-11-27.md).

The concept package RC-00 to RC-05 is written and audited ([audit, 2026-12-23](docs/reference/RC-audit-2026-12-23.md)).
The definition documents of the next phase start with the
[technical architecture reference](docs/adr/RC-TA.md) and one RFC per open question.

The first end-to-end slice, E2E-1, is in the repository: the engine package `recon` (a Studio
engine with the preview, a Recce server, a render agent, the share gateway), the Studio web UI
(`apps/studio/`) and the iPhone capture app (`apps/ios/`). Its limits are listed in the technical
architecture reference, "Components": plain HTTP with bearer tokens, no TLS, no Electron shell, no
MCP server yet.

## Read first

| Document | What it holds |
|---|---|
| [Concept package](docs/photogrammetry/concept/index.md) | RC-00 to RC-05: what Recce is, its data, its architecture, its design system |
| [Brief](docs/photogrammetry/concept/RC-brief.md) | Where the project comes from, what it is, what is settled, the prototype plan |
| [Architecture sketch](docs/photogrammetry/concept/RC-architecture-sketch.md) | The logical architecture: faces, engine, workers, the reconstruction model, configurability, distribution |
| [Use cases](docs/photogrammetry/concept/RC-use-cases.md) | The first captures walked through the architecture as a thought experiment |
| [Photogrammetry primer](docs/reference/photogrammetry-primer.md) | The theory behind every stage |
| [Tools overview](docs/reference/tools-overview.md) | Libraries, models, formats and products, with licences and platform support |
| [Product feature analysis](docs/reference/product-feature-analysis.md) | What Metashape and others offer; MVP tiers |
| [Public datasets](docs/reference/public-datasets.md) | Datasets for development, with ground truth and licences |
| [Licensing](docs/LICENSING.md) | MIT, and the rules that keep it honest |

Working notes and dated research live in [`docs/wip/`](docs/wip/index.md); they may be superseded.

## Layout

```text
docs/photogrammetry/concept/  Recce's concept package (RC-NN documents)
docs/live-lidar/concept/      live lidar scouting, a sister product (LL-NN documents)
docs/prd, docs/uxs            product and visual contracts (RC-PA, RC-IA, and the artifacts to come)
docs/rfc, docs/adr            open technical questions and settled decisions (RC-TA lives with the ADRs)
docs/reference/               standing reference: theory, tools, products, datasets, the Step 0 close-out
docs/wip/                     research notes, reviews, working notes
src/recon/                    the engine package: Studio engine, preview, Recce server, render agent, share gateway
tests/                        tests for src/recon
apps/studio/                  the Studio web UI (SvelteKit)
apps/ios/                     the iPhone capture app (SwiftUI, ARKit)
prototypes/RC-P<n>-<slug>/    Step 0 prototypes, one folder each, with a README and its result
mockups/RC-M<n>-<slug>/       Step 0 mock-ups, one folder each
scripts/                      repository tooling (check_docs.sh, simulate_phone.py)
```

`make help` lists the development targets; `make check` is the full local gate.

## Licence

[MIT](LICENSE). Optional plug-ins, model weights and datasets keep their own licences; see
[Licensing](docs/LICENSING.md).
