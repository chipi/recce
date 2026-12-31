# The user guide for 0.2: a review and a plan

Status: review of 2026-12-30, of `next` at `e9967cae`. The reader imagined has never seen Recce, has
a Mac, 60 photographs of one object and an iPhone. It is read from the pages and the code; nothing
was installed or run. No page is rewritten yet.

## Where the reader gets stuck

1. **No page takes them from download to a model.** The path crosses
   [install](../guide/install.md), [first project](../guide/first-project.md),
   [render nodes](../guide/render-nodes.md) and back to install for OpenMVS. It needs, in order:
   build the Studio, `make dist` (said only at `render-nodes.md:20` and in troubleshooting), install
   a server, link it, add a node, build or fetch OpenMVS. The index puts render nodes fifth, after
   the first project and its report (`guide/index.md:34-40`).
2. **The mesh needs a compiler or Docker.** Recce ships no OpenMVS. Before this review the guide did
   not mention `scripts/build-openmvs-image.sh`; it does now. Whether that image builds on a Mac
   with Apple silicon is not verified here.
3. **A laptop node waits, and the pages they read do not say so.** A node on a machine with a
   battery takes half the memory and cores and no work on battery
   (`src/recon/agent/capabilities.py:320`, ADR-0039). An 8 GB Mac makes no dense mesh. Only
   `render-nodes.md` says it; first project and troubleshooting are silent.
4. **Much of what they see is not in the guide.** "Compare" appears on no page, though the Studio has
   **Compare two passes** (`apps/studio/src/lib/live/PassesPanel.svelte:112`). The list of passes, the
   plan drawn in 3D and a first look from the phone are missing or one line.
5. **The screenshots are older than the Studio.** All date from 2026-12-26, before the passes list,
   Before the next pass, the new Render nodes page and the new Workflows page.

## Corrected in place with this review

| Page | Was | Now |
| --- | --- | --- |
| install | "A Mac or a Linux computer" | Apple silicon on macOS 14 or newer, or x86-64 Linux: `uv.lock` has no pycolmap build for Intel Macs or ARM64 Linux |
| install | Node.js, no version | 22.17 or newer, which `@sveltejs/kit` in `apps/studio/package-lock.json` asks for |
| install | OpenMVS from its source | Also the repository's image script |
| first project | "Choose a Workflow" | The list starts at iPhone with LiDAR (`apps/studio/src/lib/workflows.ts:11-13`) |
| agents | `recon studio --agent-login` | `uv run recon ...`: in a checkout `recon` is not on the path |

## Page by page

| Page | Wrong or out of date today | Missing | Repeated | What 0.2 changes |
| --- | --- | --- | --- | --- |
| index | "Where to start" order (above) | Backup in "then"; what the reader needs before starting | The parts, also in render nodes and the README | The parts become one app; the table and diagram shrink |
| install | Names version 0.1.0; the page on `main` describes `main` | How long each step takes, disk space, how to stop and start again, how to update | External programs, also in render nodes and troubleshooting | Rewritten around the download; the source install moves to a page for developers |
| first project | Nothing found beyond the workflow default | `make dist`, the server and node as numbered steps; how long a pass takes; Cameras only as the first try; the passes list and compare | Follow the gap list, also in the report page and capture tips | Server and node steps go away |
| quality report | "What it does not know" ends its list with a semicolon (`quality-report.md:25`) | What the pass found, with a screenshot; what a finding looks like | What to shoot next, also in first project | The record of a pass (**IN WORK**); the lens centre changes no page text until merged |
| workflows | Nothing found | Which to pick for "60 photographs of an object"; adding a product to a pass; keeping the cameras; crop to subject, the lens setting, working size | The external programs note | OpenMVS and Brush arrive by a click (**IN WORK**) |
| render nodes | Says nodes and servers do not run on Windows, which 0.2 is to change (**IN WORK**) | What to do on the same Mac, start to end; how to see that the node works | Updating a node, also in troubleshooting | Needed only for a second machine |
| phone | See below | See below | Before the next pass | Wi-Fi only originals (**IN WORK**) |
| desktop app | "such as" list leaves out a backup being downloaded (`src/recon/service/activity.py:239-240`): not wrong, incomplete | Where external tools come from: the packaged app sees the system's `PATH` only (`apps/desktop/lib/service.mjs:51-60`) | Phones | Becomes the main way in; rewritten (**IN WORK**) |
| share and export | Nothing found | What a recipient sees, with a screenshot | Print markers, also in the report page | None recorded |
| storage | Nothing found | Where a project's files are on disk; disk space a pass takes | Backup and archive, also on the backup page | None recorded |
| backup | Nothing found | How large a backup is; that originals are in both choices (ADR-0040) | | Part of 0.2 and already there |
| capture tips | Nothing found | A walk-through for one small object: how many rounds, what distance; a turning table does not work (the background must not stay still while the object turns) | Gap list | The lens centre may bear on capture advice; not decided |
| agents | The curl lines assume the default port and need `STUDIO_HOME` replaced: said, but easy to miss | How to tell that it works | | None recorded |
| troubleshooting | | "Resting: on battery", "short of memory", a pass that waits; `make setup` and `npm run build` failures | Messages also explained in the report page | The easy start's own messages (**IN WORK**) |

### The phone page

Another change edits this page now, so it is not touched here. Against `e9967cae`:

- It does not say that a paired phone can start a first look or a full pass, add a product and stop,
  nor that the switch **Phones may start and stop passes** on **Pair a phone** is off until turned on
  (`apps/studio/src/lib/PairedPhones.svelte:92-95`, ADR-0036).
- "**Results** shows a finished full pass" (`phone.md:64`): it also shows the outcome, and a pass that
  runs or failed (`apps/ios/README.md`, the screens table).
- Before the next pass and the plan in 3D are not on the page.
- It does not say that the app sends photographs over mobile data. No source file in `apps/ios`
  restricts it (no `allowsCellularAccess`).
- "The next gap to fill shows on screen": the preview's gaps guide capture; how that sits beside the
  plan of a finished pass is not said.

## Done on 2026-12-31

About what is merged; checked against the code, not run.

- [x] Passes: list, open, compare, cameras only and products afterwards (new page).
- [x] Before the next pass, in the report page and the phone page.
- [x] Phone: results, starting and stopping passes, mobile data.
- [x] Measuring pointer, workflows' choice and settings, laptop node, report marks, troubleshooting,
  backup, the index's order.
- [x] From download to first model, install, desktop app, render nodes' setup part: written once
  the easy start was built, from the code, not run. With them: troubleshooting's starting part, the
  index's table of parts and the README.
- [ ] Screenshots: marked in the pages with HTML comments.

## The page order proposed

1. **From download to first model** (new, one page)
2. Capture tips
3. Your first project
4. Read the quality report, with what to shoot next
5. Compare passes (new, short; or a part of first project)
6. The iPhone app
7. Share and export
8. Back up a catalog
9. Storage, protection and archives
10. Workflows
11. More computers: render nodes and the server
12. The desktop app (folded into install when the easy start lands)
13. Connect your own agent
14. Troubleshooting

**The first page**, for one computer and 60 photographs, one screen of numbered steps with what the
reader sees after each: get Recce; open it; make a project with **Camera photographs**; add the
folder; look at the preview; start a full pass (first **Cameras only**, to see that the photographs
join); add the dense mesh; read the report; export. It states at the top what is needed: the memory,
the disk space and the time. None of those three is measured for 60 photographs on a Mac; they are
measured before the page is written.

**Waits for the easy start's design:** the first page, install, render nodes, the desktop app,
troubleshooting's starting part, the index's table of parts, and the README's install part.
**Does not wait:** capture tips, first project after the pass is started, quality report, compare,
phone, share, backup, storage, workflows.

## Screenshots

From generated data or freely licensed sets only, with the credit under each picture. ETH3D is
CC BY-NC-SA 4.0: fine here with its credit, not for promotion. No window shows a personal folder, a
machine's name or an address.

| # | Screen | State | Page |
| --- | --- | --- | --- |
| 1 | Projects | Empty, the New project card, workflow list open | first page |
| 2 | Set up Recce | The Rendering step | install |
| 3 | Add photographs | A folder chosen, the count to be added | first project |
| 4 | Live | The preview with cameras placed | first project |
| 5 | Full pass panel | Products listed, one with "No online node runs" | first project, troubleshooting |
| 6 | Jobs | A pass running, stages and why one waits | first project |
| 7 | Live | A finished dense mesh with the passes list | first project (replaces `studio-model`) |
| 8 | Report | A partial result, size unknown, What the pass found | quality report |
| 9 | Live | The plan before the next pass in 3D, numbered places | quality report |
| 10 | Compare in 3D | A and B of two passes | compare |
| 11 | Workflows | A step's panel open | workflows |
| 12 | Render nodes | One node resting on battery | render nodes, troubleshooting |
| 13 | Settings, Catalogs and storage | The backup dialog | backup |
| 14 | Pair a phone | The code and the passes switch, a made-up address | phone |
| 15 | iPhone, project | Before the next pass | phone |
| 16 | iPhone, project | The start and stop buttons with a pass running | phone |
| 17 | Share link page | A shared model | share and export |

## The README

A proposed text is in [README for 0.2](readme-0.2.md). `README.md` itself got the plain
corrections: the platforms, the Node.js version, and the status line that described version 2 as the
ladder of test sets.

Still true there and to be changed with 0.2: it names "the gap list" where a finished pass now shows
Before the next pass, and it does not mention `make dist`, without which the Studio hands out no
server or node.

## The other files on GitHub

| File | Finding |
| --- | --- |
| `apps/desktop/README.md` | The list of work that holds up a quit leaves out a backup download (`activity.py:239-240`). "Nothing for Windows" and "no signed build" hold, and both are touched by 0.2 (**IN WORK**). The build and run commands match `apps/desktop/package.json`; they were not run |
| `LICENSE` | MIT, 2026 |
| `docs/LICENSING.md` | "Bundled with the Studio" and "with the share gateway" name no bundle for the desktop app, which carries Electron, a Python and every wheel. Whether each wheel's licence allows that bundle as shipped (`pi-heif` carries native libraries) was not checked, and is worth checking before anyone else gets a build. The easy start's download of OpenMVS and Brush needs a paragraph (**IN WORK**) |
| `CONTRIBUTING`, `SECURITY`, code of conduct, issue templates | None exists. A public repository that asks people to run a server needs at least a `SECURITY.md` saying how to report a fault |

## The published site

- **When and from where:** `.github/workflows/docs.yml` publishes on a push to `main` that touches
  `docs/`, `mkdocs.yml`, `src/`, the workflow, `pyproject.toml` or `uv.lock`, and by hand. It deploys
  to the `gh-pages` branch, which serves <https://chipi.github.io/recce/>. The last run, on
  2026-12-30, succeeded.
- **It follows `main`, not the release.** The guide already describes what 0.1.0 does not have
  (backup, agents, the laptop rules) while its pages name 0.1.0. Release notes and these drafts are
  public on the site once merged.
- **What a visitor lands on:** `docs/index.md`, which points to the user guide in its second
  paragraph and then tables mostly project documents and explains document names.
- **Two errors on it:** it says PRDs and UX specs are to come and "none written yet"
  (`docs/index.md:19` and `:36`); three PRDs and two UX specs exist. Not corrected here.
- **Finding the guide:** it is the second entry of the navigation, so it is found. After it come the
  concept, product, UX, decision, sister-product and working-note sections at the same level, and a
  reader cannot tell which are for them. `site_description` in `mkdocs.yml` does not mention a guide.

**A navigation proposed**, not applied (a sketch: bracketed names stand for their pages):

```yaml
nav:
  - Home: index.md            # rewritten for a person with photographs
  - Start here: guide/first-model.md
  - User guide:
      - guide/index.md
      - Take and add photographs: [capture tips, first project, the iPhone app]
      - Results: [quality report, compare passes, share and export]
      - Keep your work: [backup, storage]
      - Set up: [install, workflows, render nodes, desktop app, your own agent]
      - Troubleshooting: guide/troubleshooting.md
  - Background: [primer, tools, datasets]
  - Project documents:        # one section, closed by default
      - [concept, product, UX, decisions and RFCs, live lidar, reference, working notes]
  - Licensing: LICENSING.md
```

## The GitHub repository page

Read on 2026-12-30; nothing was changed.

| Field | Today | Proposed |
| --- | --- | --- |
| Description | "Open-source reconstruction engine: photos to poses, point clouds, meshes and gaussian splats — with stated scale, frame and quality. Web UI, HTTP API, MCP. Underwater and robots first." | "Turn your photographs into 3D models on your own computers, with a report of what is not known and what to photograph next." |
| Homepage | `https://chipi.github.io/recce/` | Keep; point at the guide if the home page stays as it is |
| Topics | 3d-reconstruction, colmap, distributed-computing, gaussian-splatting, mcp, open-source, photogrammetry, point-cloud, robotics, structure-from-motion, underwater, recce | Add 3d-scanning, mesh, lidar, self-hosted. Drop distributed-computing and recce. Keep robotics only if the owner still aims there |

"Underwater and robots first" does not match what is built and tested for a stranger: photographs
alone are the main case.
