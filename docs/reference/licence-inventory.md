# Licence inventory

*What the desktop app carries, the licence of each part, what that licence asks, and what follows
for anyone who uses Recce, passes it on or builds on it.*

This page is the plain account. The rules are in [Licensing](../LICENSING.md) and the decision in
[ADR-0047](../adr/ADR-0047-the-app-is-passed-on-under-the-gpl.md). It is written by the project and
is not a lawyer's advice; the points no lawyer has read are listed at the end.

## The short version

| Thing | Its terms |
|---|---|
| The source code in this repository | MIT |
| The desktop app as a package (`.dmg`, `.deb`, `.tar.gz`) | GPL-3.0-or-later |
| The render-node build a Studio hands to a node (`make dist`) | The same parts as the app: GPL-3.0-or-later when it is given to someone else |
| The server-only build (`dist/server`) | Recce's MIT code and what a server imports: permissive parts and pi-heif (LGPL). No GPL part |
| The iPhone app | MIT; it carries no third-party library |
| OpenMVS and Brush | Not in any package. The app fetches them from their makers when a person asks: OpenMVS is AGPL-3.0, Brush Apache-2.0 |
| What a person makes: models, splats, measurements, reports | The person's own. No licence here reaches it |

One part decides the package's terms. pycolmap's ready-made build holds three pieces of SuiteSparse
under GPL-2.0-or-later (CHOLMOD's Supernodal and MatrixOps modules, and SuiteSparseQR), and a
package that carries GPL code is passed on under the GPL as a whole. Of 163 parts, 139 are
permissive and ask only that their notice travels with them.

## What it means, by who you are

| You | You may | You must |
|---|---|---|
| Use the app, at home or for paid work | Everything. Sell the models and the work | Nothing |
| Give the app to someone else, mirror it, put it in a Linux distribution | Yes, free or for money | Pass it on under the same GPL, with `COPYING` and the list in `licenses/`, and pass the source on with it or point to where it stays available |
| Change the app and give the changed one away | Yes | The same, and the source of your changes |
| Build a product that carries the packaged app | Yes | The product that carries it is GPL as a whole. A separate program that only talks to a running Studio is another matter, and not judged here |
| Build a product on the source code | Yes, on MIT terms, closed if you like | Keep the MIT notice. Your build answers for what it carries: one with PyPI's pycolmap is GPL again. One whose pycolmap is built without the three GPL pieces is not GPL, but CHOLMOD's other modules are LGPL and are linked into it, which asks for a way to relink |
| Contribute to Recce | Under MIT, as before | Nothing new |

The GPL does not limit use. It limits passing the program on without its source.

## What each kind of licence asks

| Kind of terms | Licences | Parts | What it asks of whoever passes the package on |
|---|---|---|---|
| permissive | MIT, BSD, ISC, Apache-2.0, PSF, zlib and alike | 139 | Keep the copyright notice and the licence text with every copy. Apache-2.0 also asks for its NOTICE file and a note of changes. Use, change and sale are free. |
| font licence | SIL Open Font License | 1 | The fonts travel with their licence and are not sold on their own. |
| file copyleft | MPL-2.0 | 1 | A changed file of that component stays under MPL and its source is offered. The rest of the package is not touched. Recce changes none. |
| library copyleft | LGPL | 16 | The library's source is offered, changed or not, and a person can put their own build of it in place of the one carried: each is a separate file. The program that uses it keeps its own terms. |
| copyleft with a runtime exception | GPL-3.0 with the GCC runtime exception | 3 | The compiler's support libraries. The exception lets any program use them, on any terms. |
| program copyleft | GPL | 3 | The whole program that holds it is passed on under the GPL: with this licence text, the source of every part, and the right to change it and pass it on again. This is why the package is GPL-3.0-or-later. |

Where a part offers a choice, the lighter one is taken: LibRaw is used under LGPL-2.1 and not CDDL,
FreeType under its own FTL and not GPL-2.0.

## What the project does at a release

| Duty | From | How it is met |
|---|---|---|
| The GPL text travels with the package | GPL | `COPYING` in the app's resources, put there by the build |
| Every part and its terms are named | all | `licenses/THIRD-PARTY.md` and `third-party.json`, written from what is in the package (`src/recon/licences.py`) |
| Each part's own notice and licence text travel with it | permissive, LGPL, MPL, OFL | Left where the part's maker put them: its `.dist-info` folder, `electron-licenses/`, `studio-ui/licenses/` |
| The source of the package is offered | GPL, LGPL, MPL | Recce's source is the release's tag in this repository. Every other part is unchanged and its source is its maker's, at the version the list names |
| A person can replace an LGPL library with their own build | LGPL | Each is a separate file in the package. See the open point on signing |
| No terms are added on top | GPL | The package has no further licence agreement, and none is added |
| The release page says both terms | GPL, MIT | Written when the first package is published |

## What is not settled

- **Keeping the other parts' sources ourselves.** Pointing at each maker's source is what most
  projects do. A strict reading of the GPL asks the publisher to keep that source reachable for as
  long as it offers the package, also when a maker's page goes away. Storing the source archives of
  the GPL and LGPL parts beside each release closes it. Not done.
- **The signed Mac app and LGPL libraries.** A signed and notarised app refuses a library that a
  person replaced, unless the app is signed to allow it, or the person signs their changed copy
  themselves. Which of the two the Mac app does is decided with the signing.
- **The Mac App Store.** Its terms add limits the GPL does not allow. The app is published as a
  download only.
- **The GPL and LGPL parts inside pycolmap** are named with the version read from its compiled
  module on a Mac (SuiteSparse 7.13.0, Ceres at commit fa3e134b01). The Linux wheel's were read for
  two of the GPL pieces only. pycolmap's own wheel does not state them.
- **The render-node build** a Studio hands to a node carries the same parts and, today, neither
  the GPL text nor the list. It needs both before a Studio outside the owner's own machines hands
  it out.
- **The Linux package's top folder** still shows Electron's MIT `LICENSE`, with the GPL `COPYING`
  one folder down in `resources/`. To be put right when the first package is built for release.
- **OpenMVS.** The app downloads an AGPL program from its makers on a click. Whether that carries
  a duty for Recce is not reviewed.
- **The list for the Mac** is read from a development environment and not from a built Mac app.
  The list for Linux is read from the package built on 2026-12-30.
- **No lawyer has read this.**

## The inventory

163 parts: 152 in the Linux package and 11 that only the Mac build carries. Versions are those of
the build of 2026-12-30; the list inside each package is the one that counts for that package. A
native library has no version of its own here: it comes inside the wheel named beside it.

The list holds every Python package, every shared library, the interpreter, the app's shell and the
web UI's fonts and icons, and what is known to be linked inside pycolmap. It does not name the other
libraries compiled into pycolmap (OpenImageIO, METIS, glog and others, all permissive), nor the web
UI's own code libraries, whose licence texts are in the app under `studio-ui/licenses/` and on the
Licences page.


### program copyleft (3)

| Part | Version | What | Licence | Carried by | On |
|---|---|---|---|---|---|
| SuiteSparse CHOLMOD, MatrixOps module | 7.13.0 | inside pycolmap | GPL-2.0-or-later | pycolmap | Linux and Mac |
| SuiteSparse CHOLMOD, Supernodal module | 7.13.0 | inside pycolmap | GPL-2.0-or-later | pycolmap | Linux and Mac |
| SuiteSparseQR | 7.13.0 | inside pycolmap | GPL-2.0-or-later | pycolmap | Linux and Mac |

### copyleft with a runtime exception (3)

| Part | Version | What | Licence | Carried by | On |
|---|---|---|---|---|---|
| libgcc_s |  | native library | GPL-3.0 with the GCC runtime exception | scipy | Mac |
| libgfortran |  | native library | GPL-3.0 with the GCC runtime exception | opencv_python_headless, pycolmap, scipy | Linux and Mac |
| libgomp |  | native library | GPL-3.0 with the GCC runtime exception | pycolmap, rawpy | Linux |

### library copyleft (16)

| Part | Version | What | Licence | Carried by | On |
|---|---|---|---|---|---|
| libavcodec |  | native library | LGPL-2.1-or-later (FFmpeg) | opencv_python_headless | Linux and Mac |
| libavdevice |  | native library | LGPL-2.1-or-later (FFmpeg) | cv2 | Mac |
| libavfilter |  | native library | LGPL-2.1-or-later (FFmpeg) | cv2 | Mac |
| libavformat |  | native library | LGPL-2.1-or-later (FFmpeg) | opencv_python_headless | Linux and Mac |
| libavutil |  | native library | LGPL-2.1-or-later (FFmpeg) | opencv_python_headless | Linux and Mac |
| libde265 |  | native library | LGPL-3.0 | pi_heif | Linux and Mac |
| libgeos |  | native library | LGPL-2.1 | shapely | Linux and Mac |
| libgeos_c |  | native library | LGPL-2.1 | shapely | Linux and Mac |
| libheif |  | native library | LGPL-3.0 | pi_heif | Linux and Mac |
| libquadmath |  | native library | LGPL-2.1-or-later | opencv_python_headless, pycolmap, scipy | Linux and Mac |
| libraw_r |  | native library | LGPL-2.1 OR CDDL-1.0 | rawpy | Linux and Mac |
| libswresample |  | native library | LGPL-2.1-or-later (FFmpeg) | opencv_python_headless | Linux and Mac |
| libswscale |  | native library | LGPL-2.1-or-later (FFmpeg) | opencv_python_headless | Linux and Mac |
| SuiteSparse CHOLMOD: Check, Cholesky, Partition and Utility modules | 7.13.0 | inside pycolmap | LGPL-2.1-or-later | pycolmap | Linux and Mac |
| pi_heif | 1.4.0 | Python package | GNU Lesser General Public License v3 (LGPLv3) |  | Linux and Mac |
| FFmpeg in Electron |  | app shell | LGPL-2.1-or-later |  | Linux and Mac |

### file copyleft (1)

| Part | Version | What | Licence | Carried by | On |
|---|---|---|---|---|---|
| certifi | 2026.11.20 | Python package | Mozilla Public License 2.0 (MPL 2.0) |  | Linux and Mac |

### font licence (1)

| Part | Version | What | Licence | Carried by | On |
|---|---|---|---|---|---|
| IBM Plex fonts |  | web UI | OFL-1.1 | studio-ui/licenses | Linux and Mac |

### permissive (139)

| What | Parts |
|---|---|
| interpreter (1) | CPython 3.12.16 (PSF-2.0) |
| native library (36) | lib3mf (BSD-2-Clause), libaom (BSD-2-Clause) [Linux only], libavif (BSD-2-Clause), libbrotlicommon (MIT), libbrotlidec (MIT), libcrypto (Apache-2.0) [Mac only], libdav1d (BSD-2-Clause), libfreetype (FTL OR GPL-2.0), libharfbuzz (MIT), libjasper (JasPer-2.0), libjpeg (IJG AND BSD-3-Clause), liblcms2 (MIT), liblzma (0BSD), libomp (Apache-2.0 with the LLVM exception) [Mac only], libOpen3D (MIT), libopenblasp-r0 (BSD-3-Clause) [Linux only], libopenjp2 (BSD-2-Clause), libpng16 (libpng (zlib)), libscipy_openblas (BSD-3-Clause) [Linux only], libscipy_openblas64_ (BSD-3-Clause) [Linux only], libsharpyuv (BSD-3-Clause), libspatialindex (MIT), libspatialindex_c (MIT) [Mac only], libssl (Apache-2.0) [Mac only], libtbb (Apache-2.0), libtiff (libtiff), libvpx (BSD-3-Clause), libwebp (BSD-3-Clause), libwebpdemux (BSD-3-Clause), libwebpmux (BSD-3-Clause), libX11 (MIT) [Mac only], libXau (MIT), libxcb (MIT), libXdmcp (MIT) [Mac only], libz (Zlib) [Mac only], libzstd (BSD-3-Clause) [Linux only] |
| inside pycolmap (1) | Ceres Solver commit fa3e134b01 (BSD-3-Clause) |
| Python package (98) | annotated-doc 0.0.7 (MIT), annotated-types 0.8.0 (MIT), anyio 4.16.0 (MIT), asttokens 3.0.2 (Apache 2.0), attrs 26.1.0 (MIT), blinker 1.9.0 (MIT License), cffi 2.1.1 (MIT-0), charset-normalizer 3.5.3 (MIT), click 8.5.1 (BSD-3-Clause), comm 0.2.3 (BSD License), ConfigArgParse 1.10.2 (MIT License), cryptography 51.0.1 (Apache-2.0 OR BSD-3-Clause), dash 4.5.2 (MIT License), executing 2.3.0 (MIT License), fastapi 0.168.4 (MIT), fastjsonschema 2.22.3 (BSD License), Flask 3.1.3 (BSD-3-Clause), h11 0.16.0 (MIT License), httpcore 1.0.9 (BSD-3-Clause), httpcore2 2.18.1 (BSD-3-Clause), httpx 0.29.0 (BSD-3-Clause), httpx2 2.18.1 (BSD-3-Clause), idna 3.20 (BSD-3-Clause), ImageIO 2.39.0 (BSD-2-Clause), importlib_metadata 10.2.0 (Apache-2.0), ipython 9.19.1 (BSD-3-Clause), ipython_pygments_lexers 1.2.0 (BSD-3-Clause), ipywidgets 8.1.9 (BSD License), itsdangerous 2.2.0 (BSD License), janus 2.1.1 (Apache-2.0), jedi 0.20.2 (MIT License), Jinja2 3.1.6 (BSD License), jsonschema 4.26.0 (MIT), jsonschema-specifications 2025.9.1 (MIT), jupyter_core 5.9.1 (BSD-3-Clause), jupyterlab_widgets 3.0.17 (BSD License), lazy-importer 0.1.0 (Apache-2.0), lazy-loader 0.6 (BSD-3-Clause), lib3mf 2.5.0 (BSD License), mapbox_earcut 2.1.0 (ISC License (ISCL)), MarkupSafe 3.0.4 (BSD-3-Clause), matplotlib-inline 0.2.2 (BSD-3-Clause), mcp 2.4.1 (MIT License), mcp-types 2.4.1 (MIT License), narwhals 2.31.0 (MIT), nbformat 5.11.1 (BSD License), nest-asyncio 1.6.0 (BSD License), networkx 3.7 (BSD-3-Clause), numpy 2.5.5 (BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0), open3d 0.20.0 (MIT License) [Mac only], open3d-cpu 0.20.0 (MIT License) [Linux only], opencv-python-headless 5.1.0.95 (Apache Software License), opentelemetry-api 1.46.2 (Apache-2.0), packaging 26.4 (Apache-2.0 OR BSD-2-Clause), parso 0.8.8 (MIT License), pexpect 4.9.0 (ISC License (ISCL)), pillow 13.0.0 (MIT-CMU), pip 26.3.1 (MIT) [Linux only], platformdirs 4.14.8 (MIT), plotly 7.2.0 (MIT), prompt_toolkit 3.0.53 (BSD License), psutil 7.2.2 (BSD-3-Clause), ptyprocess 0.7.0 (ISC License (ISCL)), pure_eval 0.2.4 (MIT License), pycolmap 4.2.1 (BSD License), pycparser 3.12 (BSD-3-Clause), pydantic 2.14.4 (MIT), pydantic_core 2.50.5 (MIT), Pygments 2.21.0 (BSD-2-Clause), PyJWT 2.15.1 (MIT), python-multipart 0.0.37 (Apache-2.0), rawpy 0.28.0 (MIT), recon 0.2.0 (MIT), referencing 0.37.0 (MIT), requests 2.34.2 (Apache Software License), retrying 1.4.2 (Apache-2.0), rpds-py 2026.9.1 (MIT), rtree 1.4.1 (MIT), scikit-image 0.26.0 (BSD License), scipy 1.18.1 (BSD License), segno 1.6.6 (BSD License), setuptools 84.2.1 (MIT), shapely 2.2.0 (BSD-3-Clause), sse-starlette 4.0.1 (BSD-3-Clause), stack-data 0.6.3 (MIT License), starlette 1.11.2 (BSD-3-Clause), tifffile 2026.12.12 (BSD-3-Clause), traitlets 5.16.1 (BSD License), trimesh 5.2.6 (MIT License), truststore 0.10.5 (MIT), typing-inspection 0.4.5 (MIT), typing_extensions 4.16.0 (PSF-2.0), urllib3 2.8.0 (MIT), uvicorn 0.58.0 (BSD-3-Clause), wcwidth 0.9.6 (MIT License), Werkzeug 3.1.9 (BSD-3-Clause), widgetsnbextension 4.0.16 (BSD License), zipp 4.1.2 (MIT) |
| app shell (2) | Chromium (BSD-3-Clause), Electron 45.8.2 (MIT) |
| web UI (1) | Phosphor icons (MIT) |
