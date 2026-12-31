# AGENTS.md: Recce

Canonical, tool-agnostic instructions for any coding agent working in this repository. `CLAUDE.md` points here. This file layers on top of the owner's global agent rules, which live outside the repository and are loaded by the agent's own tooling; it never contradicts them.

## What this project is

An open-source reconstruction engine that turns photographs into 3D models (camera poses, point clouds, meshes, gaussian splats) and reports what it knows and what it does not: scale, frame, coverage and uncertainty. Read [README.md](README.md) and [docs/photogrammetry/concept/RC-brief.md](docs/photogrammetry/concept/RC-brief.md) first. The project is Recce. Step 0 (prototypes for the technology, mock-ups for the product) is closed, the concept package is audited (2026-12-23), and the first end-to-end slice is built. Domain terms come first; see "Terminology" in the brief.

## Repository layout

| Path | Holds |
|---|---|
| `docs/photogrammetry/concept/` | Recce's concept package RC-00..RC-05, narrative docs |
| `docs/live-lidar/concept/` | Live lidar scouting, a sister product (LL-NN), separated on the owner's decision (2026-11-29) |
| `docs/prd/`, `docs/uxs/` | The product and UX planes: RC-PA and RC-IA, and the PRDs and UX specs to come |
| `docs/rfc/`, `docs/adr/` | The tech plane: RFCs (open questions) and ADRs (settled decisions); RC-TA, the technical reference, sits with the ADRs |
| `docs/reference/` | Standing reference: primer, tools, datasets, product analysis, the Step 0 close-out, the RC audit |
| `docs/wip/` | Dated research, reviews and drafts; may be superseded |
| `docs/LICENSING.md` | The licensing boundary rules |
| `src/recon/` | The engine package (`recon`): preview, Studio service, Recce server, render agent, the Studio's own server and node (`local`), stages, share gateway, the ruler, the coach, the MCP server; `recon studio|server|agent|share|verify|ruler|coach|mcp` |
| `tests/` | Tests for `src/recon` |
| `prototypes/RC-P<n>-<slug>/` | Step 0 prototypes and later ones, one folder each |
| `mockups/RC-M<n>-<slug>/` | Step 0 UX mock-ups, one folder each ([plan](docs/wip/visual-ideas.md)) |
| `scripts/` | Repo tooling, such as `check_docs.sh`, `simulate_phone.py`, which replays a dataset as the phone, and `build-openmvs-image.sh`, which builds the image a node runs its dense mesh from |
| `apps/studio/` | The Studio web UI (SvelteKit), served by `recon studio --ui` |
| `apps/desktop/` | The Studio's Electron shell and its packaging ([README](apps/desktop/README.md)) |
| `apps/ios/` | The iPhone capture app (SwiftUI, ARKit), built on a Mac with Xcode |
| `infra/` | `openmvs/Dockerfile`, the recipe of the dense-mesh tool's image (`scripts/build-openmvs-image.sh`) |

## Doc system

- The concept package RC-00..RC-05 is narrative prose in `docs/photogrammetry/concept/`.
- Formal artifacts live in `docs/prd`, `docs/rfc`, `docs/adr`, `docs/uxs`, with reference docs `RC-PA` (in `docs/prd`), `RC-IA` (in `docs/uxs`) and `RC-TA` (in `docs/adr`). PRDs are `PRD-NNNN`, UX specs `UXS-NNNN`, RFCs `RFC-NNNN` and ADRs `ADR-NNNN`, four digits each.
- A change to a reference document, an RFC's status or an ADR updates RC-TA's map, the RFC index and the dependent documents in the same commit.
- Each PRD has a "Why this is a PRD" sentence.
- Each RFC has "Why this is an RFC", "Alternatives considered" and "Closing evidence".
- ADRs are append-only and short; a changed decision is a new ADR that supersedes the old one. Each has a Status (Accepted or Superseded) and "Alternatives considered".
- Each UXS has a "Visual fidelity" field and a "Boundary note".
- When code and a doc disagree, one is wrong; find which and fix it.

## Voice rules

Present tense, declarative, specific. Do not write "the user shall", "in order to", "it is worth noting" or "at this point in time". No emoji. `scripts/check_docs.sh` checks the banned phrases.

Terminology: standard domain terms first (capture set, reconstruction, quality report, gap list). The mission words *sortie* and *debrief* appear only beside the standard term, never instead of it; no other military vocabulary. The rule is in the brief, "Name and terminology".

## Commit convention

Every commit that changes a doc has a "Cross-doc check:" section in its body, listing the dependent docs checked.

## Branching

**`main` changes only through a pull request with green tests** (owner, 2026-12-29). GitHub refuses
anything else, the owner's own pushes included. Nothing waits on review: the project has one
contributor.

**Full runs are CI's; a laptop runs what the change needs** (owner, 2026-12-29).

1. Work on the branch `next`. While working, run the tests that cover the change, `make lint`, and
   `make ui` or `make docs` where those are touched. That is seconds to a few minutes. A push to a
   branch without a pull request runs nothing.
2. When a batch is done, bring `next` onto `origin/main`, push it, and open one pull request from
   `next` to `main`: one a batch, not one a fix. CI runs everything on it. Watch it until it settles.
3. Green: merge it with a merge commit, and start the next batch from the new `origin/main`. Red:
   fix it and push to `next` again (`--force-with-lease` is fine there).
4. Deploy only what is on `main`.

`make check` still runs everything on one machine. It is for the rare case that needs it: CI is
down, a fault that shows only on macOS, or a change to the check itself. Tests that need a dataset,
a GPU or OpenMVS are skipped in CI: run those by name, on a machine that has what they need, when
the change touches them (`tests/preview/test_sfm_accuracy.py` for camera solving: agreement with reference cameras after a
fit, a guard against getting worse and no measure of accuracy;
`tests/test_openmvs_real.py` for the dense mesh).

## Licensing boundary

Summary of [docs/LICENSING.md](docs/LICENSING.md); the file is authoritative.

- The repository is MIT.
- Copyleft tools (GPL, AGPL) run only as external processes, never imported or vendored.
- Restricted model weights are never shipped; they are optional plug-ins the user downloads.
- No dataset or capture is ever committed.

## Data rules

Datasets and captures live in a local cache outside git. The path comes from the environment variable `RECCE_DATA_DIR`, default `~/.cache/recce`. `.gitignore` blocks the common data and RAW extensions, and `make docs-check` fails if git tracks any.

## Python rules

- Tooling: `uv`, src layout, package `recon`. The CLI will be `recon`.
- Lint and format with `ruff`; test with `pytest`.
- Engine code (`src/recon`) requires tests.
- Engine code never uses the system's temporary folder: each temporary file names its folder. `tests/test_system_temp.py` fails a use. The test setup removes `TMPDIR`, `TEMP` and `TMP` for every test (`tests/conftest.py`), so that a Mac and CI's Linux take the same path.
- Prototypes may be scrappier, but each has a README with its "proven when" criterion and its result.
- Dependencies are added deliberately and only with the owner's approval.

## Make targets

| Target | Does |
|---|---|
| `make help` | Lists targets (default) |
| `make setup` | `uv sync --all-groups`, and `npm ci` for the Studio UI |
| `make lint` | `ruff check` and `ruff format --check` |
| `make format` | Applies ruff formatting and safe fixes |
| `make test` | `pytest`, every test, one after another |
| `make test-groups` | Every test, in groups side by side (`scripts/test_groups.py`), their temporary files in memory on Linux; what `make check` runs. `tests/times.json` holds the seconds each file took; `--record` renews it |
| `make test-fast`, `make test-deep` | Two halves: all but the long sweeps of storage moves and intake recovery, and those sweeps (the `deep` marker, set in `tests/conftest.py`) |
| `make ui` | The Studio UI: `svelte-check`, then `node --test` on `apps/studio/tests`; and the desktop app's `node --test` on `apps/desktop/tests` |
| `make docs` | `mkdocs build --strict` into `site/` |
| `make docs-serve` | Live-reload docs at `http://127.0.0.1:8000` |
| `make docs-check` | `scripts/check_docs.sh`: links, voice, per-artifact rules, private-guide leak, tracked data |
| `make check` | lint + test-groups + ui + docs + docs-check; ends with `CHECK: PASS` or `CHECK: FAIL` |
| `make dist` | The render-agent build a Studio serves: the wheel, and per platform a Python and every wheel, into `dist/agent/` |
| `make apps` | Fetches the desktop apps GitHub last built into `dist/apps/` (git-ignored): the Mac `.dmg`, the Linux `.deb` and `.tar.gz` |
| `make clean` | Removes caches and build output, `dist/apps/` included |

CI (`.github/workflows/ci.yml`) runs every step of `make check` on a pull request: `ci` (lint, UI, docs), and `tests`, four jobs with two of the eight groups each. See "Branching" for when to run what. A new doc must appear in the `nav` of `mkdocs.yml`; the site name lives only in `mkdocs.yml`.

## Secrets

Never commit secrets: `.env` files, keys, tokens. Only `.env.example` with placeholders is tracked.
