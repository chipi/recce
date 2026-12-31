# Install and first start

Recce comes as one app, **Recce Studio**, for one computer. It holds the Studio, a Recce server and
a render node of its own, and links them itself. The result of this page is the Studio open in its
window. To go on to a model, follow [your first model](first-model.md).

The second part of this page runs Recce from its source code, without the app.

## The app

| | |
| --- | --- |
| Mac | Apple silicon, macOS 15 or newer |
| Linux | x86-64, Ubuntu 24.04 or newer. Other distributions are not supported |
| Not served | Intel Macs, macOS 14 (run [from the source code](#from-the-source-code)), Windows |
| Disk | About 1.1 GB on a Mac and 1.6 GB on Linux, installed |

### Where to get it

There is no download yet: the newest release on GitHub has no app. Once a release carries it, it is
on the [releases page](https://github.com/chipi/recce/releases). The app is free to use for any
purpose. It is passed on under GPL-3.0-or-later, and what you make with it is yours
([Licence inventory](../reference/licence-inventory.md)).

### Build it

You need `git`, `make`, [`uv`](https://docs.astral.sh/uv/), Node.js 22.17 or newer with `npm`, and
a network connection. Build on the kind of computer the app is for: an Apple silicon Mac, or x86-64
Linux with `dpkg-deb`.

```sh
git clone https://github.com/chipi/recce.git
cd recce
make setup
cd apps/studio && npm run build
cd ../desktop && npm ci && npm run package
cd ../..
```

| Built on | Written to `dist/desktop/` |
| --- | --- |
| Mac | `Recce Studio.app` and a `.dmg` |
| Linux | a `.deb` and a `.tar.gz` |

### Install on a Mac

Open the `.dmg`, drag **Recce Studio** onto **Applications** and open it.

The app is not signed with an Apple certificate. On a Mac other than the one that built it, macOS
says it cannot verify the app. Choose **Done**, open System Settings, **Privacy & Security**,
choose **Open Anyway** beside Recce Studio and confirm. It asks once. In a terminal,
`xattr -dr com.apple.quarantine "/Applications/Recce Studio.app"` does the same.

### Install on Ubuntu

```sh
sudo apt install ./dist/desktop/recce-studio_*_amd64.deb
```

**Recce Studio** is then in the menu. The package brings the system libraries the app needs.
Removing or updating it leaves your projects and the Studio's settings where they are.

The `.tar.gz` is for other distributions, which are not supported: unpack it, run
`sudo ./install-sandbox.sh` once, and start `./recce-studio`.

### First start

The app shows **Set up Recce**. **Skip all** leaves it, and **Settings** → **Run the setup again**
brings it back.

| Step | What you decide |
| --- | --- |
| Catalog | Where your projects are stored. **Keep it here**, or choose an empty folder |
| Permissions | On a Mac only: **Ask now** asks macOS for Pictures, Desktop, Downloads and cards |
| Phone | Pair an iPhone, or skip it |

There is no server or node to set up: the app says **This computer makes your models.** The first
model from photographs alone asks to download [OpenMVS](#external-programs-for-a-full-pass).

<!-- screenshot: Set up Recce as the app shows it, without the Rendering and Render nodes steps -->

To update, build the new code and install it over the old one. No update feed exists. What the app
does once it runs, and where it keeps its files, is in [the desktop app](desktop-app.md).

## From the source code

Use this to run the Studio in a browser, on macOS 14, or to set up
[more computers](render-nodes.md). The Studio run this way has no server or node of its own.

### What you need

- A Mac with Apple silicon on macOS 14 or newer, or an x86-64 Linux computer. The camera library
  Recce installs (pycolmap) has no ready build for Intel Macs or ARM64 Linux, and the Studio does
  not start on Windows.
- `git`, `make`, [`uv`](https://docs.astral.sh/uv/) and Node.js 22.17 or newer with `npm`.
- A network connection for the first install.

### Get and build

```sh
git clone https://github.com/chipi/recce.git
cd recce
make setup
cd apps/studio && npm run build
cd ../..
```

`make setup` installs the Python environment and the web app's packages, and ends with
`setup: PASS`. `npm run build` writes the web app to `apps/studio/build`.

### Start the Studio

```sh
uv run recon studio --ui apps/studio/build
```

The Studio listens on `http://127.0.0.1:8710`, which only this computer reaches. When you start it
in a terminal on a desktop, it opens your browser, signed in. Without `--ui` the Studio serves its
API and no pages. Ctrl+C in that terminal stops it.

Useful options (`uv run recon studio --help` lists all):

| Option | Effect |
| --- | --- |
| `--host 0.0.0.0` | Lets phones and other machines reach the Studio, over HTTPS ([iPhone app](phone.md)) |
| `--port` | Another port than 8710 |
| `--projects-dir` | At first start, the folder of the default catalog (otherwise `~/Recce`) |
| `--home` | The Studio's own folder (otherwise `~/.local/share/recce/studio`) |
| `--threads`, `--gpu` | How much of the computer the preview uses |

One home serves one running Studio. The app uses the same home, so only one of the two runs at a
time.

### Sign in

The Studio has a token. A browser signs in with it, or with a one-time link. The app signs its own
window in.

- At start, the terminal shows a link that works once, for 5 minutes.
- For another link while the Studio runs: `uv run recon studio --login-link`.
- When the Studio does not offer links (for example when it runs as a background service), it
  prints the token at start. Paste it under **Sign in** (the key icon).
- `--new-token` replaces the token; browsers signed in with the old one sign in again.

### The setup of a source install

**Set up Recce** has two more steps here.

| Step | What you decide |
| --- | --- |
| Rendering | **Join someone's server**, **Run your own**, or **Not now** |
| Render nodes | Appears once a server is linked: add this computer or another as a node |

Without a server you can capture, preview, import and develop photographs. The full pass does not
work.

## External programs for a full pass

Two stages of a full pass use separate programs that Recce neither ships nor mirrors:

| Stage | Program | Without it |
| --- | --- | --- |
| Dense mesh and dense points | OpenMVS (AGPL-3.0) | No dense mesh. The workflows for camera, action camera, DSLR, underwater and drone photographs build their mesh this way |
| Splat | Brush (Apache-2.0) | No splat. It needs Apple silicon or an NVIDIA graphics card |

### In the app

The app downloads each program from its makers' release page, in the one version it was tested
with, and only after you press **Download** in the dialog that asks. The dialog opens when a pass
first needs the program.

| Program | Version | Download, Mac | Download, Linux |
| --- | --- | --- | --- |
| OpenMVS | 2.4.0 | 68 MB | 165 MB |
| Brush | 0.3.0 | 41 MB | 44 MB |

On a Mac the two take about 320 MB on the disk, on Linux about 650 MB. The downloaded OpenMVS is
less accurate than a build from Recce's own image, and Recce switches off its seam levelling,
because that release paints black patches with it: patches of the texture may differ a little in
brightness at their borders.

**Settings** → **Programs** shows what is installed and removes it.

### On a node you set up yourself

A [render node](render-nodes.md) that is not the app's own downloads nothing: you put the programs
there, on each node that is to run the stage. The node looks on `PATH` and in its tools folder,
`~/.cache/recce/tools`, or `tools` under `RECCE_DATA_DIR`.

- **OpenMVS**: build it from [its source](https://github.com/cdcseacave/openMVS), or take a release
  from the same page, and put its programs (`DensifyPointCloud` and the ones beside it) on `PATH`
  or in `openmvs/bin` under the tools folder. On a Linux node with Docker, an image tagged
  `recce/openmvs:develop` works as well: `scripts/build-openmvs-image.sh` builds it. The first
  build takes about 35 minutes on 24 cores, and `--jobs N` sets how many compile side by side (24
  unless you say otherwise).
- **Brush**: take `brush_app` from [its releases](https://github.com/ArthurBrussee/brush) and put
  it on `PATH`.

The Render nodes page shows under **Can run** what each node found. The other stages use libraries
that come with the node's build. The camera stage is not available on ARM Linux.
