# Install and first start

You run Recce from its source code. The result of this page is a Studio open in your browser.

## What you need

- A Mac with Apple silicon on macOS 14 or newer, or an x86-64 Linux computer. The camera library
  Recce installs (pycolmap) has no ready build for Intel Macs or ARM64 Linux, and the Studio does
  not start on Windows.
- `git`, `make`, [`uv`](https://docs.astral.sh/uv/) and Node.js 22.17 or newer with `npm`.
- A network connection for the first install.

## Get and build

```sh
git clone https://github.com/chipi/recce.git
cd recce
make setup
cd apps/studio && npm run build
cd ../..
```

`make setup` installs the Python environment and the web app's packages, and ends with
`setup: PASS`. `npm run build` writes the web app to `apps/studio/build`.

## Start the Studio

```sh
uv run recon studio --ui apps/studio/build
```

The Studio listens on `http://127.0.0.1:8710`, which only this computer reaches. When you start it
in a terminal on a desktop, it opens your browser, signed in. Without `--ui` the Studio serves its
API and no pages.

Useful options (`uv run recon studio --help` lists all):

| Option | Effect |
| --- | --- |
| `--host 0.0.0.0` | Lets phones and other machines reach the Studio, over HTTPS ([iPhone app](phone.md)) |
| `--port` | Another port than 8710 |
| `--projects-dir` | At first start, the folder of the default catalog (otherwise `~/Recce`) |
| `--home` | The Studio's own folder (otherwise `~/.local/share/recce/studio`) |
| `--threads`, `--gpu` | How much of the computer the preview uses |

One home serves one running Studio.

## Sign in

The Studio has a token. A browser signs in with it, or with a one-time link.

- At start, the terminal shows a link that works once, for 5 minutes.
- For another link while the Studio runs: `uv run recon studio --login-link`.
- When the Studio does not offer links (for example when it runs as a background service), it
  prints the token at start. Paste it under **Sign in** (the key icon).
- `--new-token` replaces the token; browsers signed in with the old one sign in again.

## The first-run setup

After the first start the Studio shows **Set up Recce**. You can skip any step, or all of them,
and run it again from **Settings** → **Run the setup again**.

| Step | What you decide |
| --- | --- |
| Catalog | Where your projects are stored. **Keep it here**, or choose an empty folder |
| Permissions | On a Mac only: **Ask now** asks macOS for Pictures, Desktop, Downloads and cards |
| Rendering | **Join someone's server**, **Run your own**, or **Not now** |
| Render nodes | Appears once a server is linked: add this computer or another as a node |
| Phone | Pair an iPhone |

Without a server you can capture, preview, import and develop photographs. The full pass does not
work.

## External programs for a full pass

The Studio needs nothing beyond what `make setup` installs. A full pass runs on
[render nodes](render-nodes.md), and two of its stages use programs that Recce does not ship:

| Stage | Program | Where the node looks | Without it |
| --- | --- | --- | --- |
| Dense mesh and dense points | OpenMVS | Its programs on `PATH` or in the node's tools folder, or a Docker image named `recce/openmvs:develop` | No dense mesh. The workflows for camera, action camera, DSLR, underwater and drone photographs build their mesh this way |
| Splat | Brush (`brush_app`) | `PATH` or the node's tools folder; needs Apple silicon or an NVIDIA GPU | No splat |

The tools folder is `~/.cache/recce/tools`, or `tools` under `RECCE_DATA_DIR`.

Recce does not install these two programs in version 0.1.0; you get them yourself, on each node
that is to run the stage:

- **OpenMVS**: build it from [its source](https://github.com/cdcseacave/openMVS), then put its
  programs (`DensifyPointCloud` and the ones beside it) on `PATH` or in `openmvs/bin` under the
  tools folder. On a Linux node with Docker, an image of that build tagged
  `recce/openmvs:develop` works as well. OpenMVS is AGPL-3.0; Recce runs it as a separate
  program. The Recce folder holds a recipe for that image: `scripts/build-openmvs-image.sh`
  builds it with Docker. The first build takes about 35 minutes on 24 cores, and `--jobs N` sets
  how many compile side by side (24 unless you say otherwise).
- **Brush**: take `brush_app` from [its releases](https://github.com/ArthurBrussee/brush) and put
  it on `PATH`.

The Render nodes page shows under **Can run** what each node found.

The other stages use libraries that come with the node's build. The camera stage is not available
on ARM Linux.
