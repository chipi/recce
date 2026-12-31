# Licensing

*What is open, what is not, and how the project stays MIT while standing on tools that are not.*

The source is MIT. The packaged desktop app is passed on under GPL-3.0-or-later, because of one
part it carries ([ADR-0047](adr/ADR-0047-the-app-is-passed-on-under-the-gpl.md)). What it carries, each
licence and what follows for a user or a redistributor: [Licence inventory](reference/licence-inventory.md).

The project is open source from its first commit under the MIT licence (see `LICENSE`), like its
sibling projects. MIT covers everything in this repository unless a file says otherwise: the
engine, workers, faces (web UI, HTTP API, MCP server, CLI), the iPhone capture app, infrastructure
as code, documentation and tests.

## Why MIT

- **Consistent with the owner's other projects** (Chemigram, Orrery), and the most widely
  understood permissive licence.
- **Compatible with the default stack.** COLMAP and GLOMAP (BSD-3), gsplat and Brush (Apache-2.0),
  MapAnything's Apache checkpoint, SAM 2 (Apache-2.0), LightGlue (Apache-2.0 per its README),
  ALIKED (BSD-3), Open3D (MIT), Rerun (MIT or Apache-2.0), rawpy (MIT) over LibRaw (LGPL-2.1 or
  CDDL-1.0), mvs-texturing (BSD-3). MIT code may depend on all of these; their own licences keep
  applying to them. Sources: [tools overview](reference/tools-overview.md).
- **Export and print** (2026-12-24) add permissive libraries only: lib3mf (BSD), scikit-image
  (BSD-3), shapely (BSD-3), networkx (BSD-3), rtree (MIT) and mapbox-earcut (ISC), by their PyPI
  metadata. The agent build a Studio serves (`make dist`) bundles a standalone CPython
  (python-build-standalone, PSF licence and its components' own) and the wheels above under their
  own licences; it is built locally and never committed.
- **The alternative considered: Apache-2.0.** It adds an explicit patent grant and a NOTICE
  convention. It would matter if contributors' patents were a real concern; for a project started
  by one person and its agents, MIT's simplicity wins. Apache-licensed dependencies are used under
  their own terms either way, and their NOTICE files ship with any bundled copy.

## The boundary rules

MIT stays honest only if nothing more restrictive is pulled into the MIT code. Three rules:

1. **Copyleft tools run as separate processes, never as imports.** darktable (GPL, for the develop
   stage, possibly through Chemigram), OpenMVS and OpenSplat (AGPL), PyMeshLab (GPL-3.0): if used
   at all, they are optional plug-ins invoked as external programs, installed by the user,
   never vendored, never imported into the engine's Python process. Installed by the user includes
   one click in the app: a build lists OpenMVS (AGPL-3.0) and Brush (Apache-2.0) at fixed
   versions, and fetches them from their makers' own release pages only when the person asks
   ([ADR-0044](adr/ADR-0044-two-programs-are-fetched-from-their-makers.md)). Recce ships and
   mirrors neither. Whether fetching an AGPL program this way carries a duty is not reviewed.
   **One exception, named:** pycolmap is imported, and its ready-made build holds GPL parts of
   SuiteSparse. The packages that carry it are GPL for that reason (ADR-0047).
2. **Restricted model weights are never shipped.** Non-commercial or custom-licensed weights —
   VGGT-1B, Pi3/Pi3X, MASt3R/DUSt3R, MapAnything's CC-BY-NC checkpoint, SAM 3, SuperPoint — are
   optional plug-ins the user downloads under the weights' own terms. Each plug-in states its
   licence in the stage registry, and every reconstruction's provenance records the licence of
   every implementation that touched it.
3. **No dataset lives in the repository.** Public datasets are fetched by scripts, under their own
   licences, into a local cache outside git. Most of the useful ones are non-commercial
   ([public datasets](reference/public-datasets.md)): fine for development and research results,
   not for redistribution. The benchmark code is MIT; the benchmark data is whatever its source
   allows.

## What is not in this repository

| Not here | Where it lives |
|---|---|
| Photos and captures (the owner's, friends', robots') | Local storage; never committed |
| Public datasets | Local cache, fetched by script |
| Restricted model weights | Downloaded by the user per plug-in |
| Secrets (tailnet keys, cloud credentials) | Never committed; see the infrastructure docs when they exist |

## Bundled with the Studio

The Studio web UI ships two third-party asset sets inside its build, each under its own licence:

| Asset | Licence | Package |
|---|---|---|
| IBM Plex Sans, Mono and Serif | SIL Open Font License 1.1 | `@fontsource/ibm-plex-sans`, `-mono`, `-serif` |
| Phosphor icons | MIT | `phosphor-svelte` |

The OFL lets the fonts be bundled and redistributed with software, provided the licence goes with
them; they may not be sold on their own. The Studio uses them unmodified. The
build carries every licence at `/licenses/` (`apps/studio/static/licenses`).

## Bundled with the share gateway

three.js (MIT, npm package `three`) is copied unmodified into
`src/recon/share/viewer/vendor/three/`, with its licence, by `scripts/vendor_three.py`. It ships in
the wheel, and the gateway serves it, licence included, to the share page.

## Bundled with the desktop app

The packages of the desktop app are the first binaries the project distributes, **under
GPL-3.0-or-later** (owner, 2026-12-31; ADR-0047). Each carries
CPython (python-build-standalone), every wheel `uv.lock` names for its system, Electron with
Chromium and FFmpeg, and the Studio's assets above. The build writes the list, with what is not
permissive first, to `licenses/THIRD-PARTY.md` in the app's resources
(`src/recon/licences.py`), with the package's own terms and what each kind of licence asks; each
licence text stays where its package puts it. The GPL text is `COPYING` and Recce's MIT text
`LICENSE-MIT-recce-source.txt`.

| Not permissive | Where | Terms |
|---|---|---|
| FFmpeg libraries | OpenCV's wheel; Electron | LGPL-2.1-or-later, linked dynamically |
| libheif, libde265 | pi-heif's wheel | LGPL-3.0, linked dynamically |
| LibRaw | rawpy's wheel | LGPL-2.1 or CDDL-1.0 |
| GEOS | shapely's wheel | LGPL-2.1 |
| libgfortran, libgcc, libquadmath, libgomp | SciPy's and others' wheels | GPL-3.0 with the GCC runtime exception; LGPL |
| certifi | Python package | MPL-2.0 |
| IBM Plex | the web UI | OFL-1.1 |
| CHOLMOD's Check, Cholesky, Partition and Utility modules | inside pycolmap's compiled module | LGPL-2.1-or-later, linked statically |
| **SuiteSparse: CHOLMOD's Supernodal and MatrixOps modules, and SuiteSparseQR** | inside pycolmap's compiled module | **GPL-2.0-or-later** |

The last one decides the package's terms. pycolmap 4.2.1's wheel from PyPI, on macOS and on Linux,
holds the paths of the source files it was compiled from, among them
`CHOLMOD/Supernodal/cholmod_super_numeric.c`, `CHOLMOD/MatrixOps/cholmod_sdmult.c` and
`SuiteSparseQR.cpp`: these three parts of SuiteSparse 7.13.0 are GPL-2.0-or-later, and Ceres uses
them. CHOLMOD's other modules, LGPL-2.1-or-later, are linked into the same file. Its licence file gives COLMAP's BSD terms and says that
building with other dependencies may change the licence. Found by reading the compiled file on
2026-12-31, not from its build recipe. A package that carries this wheel is a combined work under
the GPL, and the owner decided to distribute it so: GPL-3.0-or-later, the version the Apache-2.0
parts go with. The source of Recce stays MIT, which the GPL allows. The other routes (a pycolmap
built without the GPL parts, a wheel the app fetches, a camera solve in its own program) are in
ADR-0047. No package has been published yet.

What is not settled is in the [inventory](reference/licence-inventory.md#what-is-not-settled):
keeping the other parts' source archives beside a release, how a signed Mac app lets a person
replace an LGPL library, and the Mac App Store, where the app does not go.

## Open points

- Refractive COLMAP (the main underwater candidate) is New BSD (verified 2026-11-24); it has no
  Python bindings, so it runs as a separately built program. It is permissive and may be vendored.
- Test fixtures with real photos need their own licence per file (Chemigram uses CC BY-SA 4.0 for
  its raw fixtures); decided when the first fixture is added.
