# From download to your first model

One computer and a folder of photographs of one object or place. At the end you have a 3D model, a
report that says what is not known about it, and a file you can open elsewhere.

## What you need

| | |
| --- | --- |
| Computer | A Mac with Apple silicon on macOS 15 or newer, or x86-64 Linux with Ubuntu 24.04 or newer. Windows and Intel Macs are not served |
| Memory | A dense mesh needs at least 5 GB of memory for the model. A laptop gives a model half of its memory, so a laptop with 8 GB cannot make one |
| Disk | The app takes about 1.1 GB on a Mac and 1.6 GB on Linux. The two programs below and your project come on top |
| Network | To build the app, and once to download each program |
| Photographs | JPEG, HEIC or RAW, overlapping by two thirds ([capture tips](capture-tips.md)) |

**How long it takes.** One measurement, on one Mac with Apple silicon and 48 GB of memory, with 30
photographs of 24 megapixels:

| Step | Measured |
| --- | --- |
| Placing the cameras | about 5 minutes (29 of 30 placed) |
| Dense textured mesh | about 6 minutes |
| Gaussian splat (optional) | about 21 minutes |
| The two downloaded programs on disk | about 320 MB |
| The project on disk | about 780 MB |

These are one set on one computer, not a promise. Nothing is measured for 60 photographs or for a
small laptop.

## 1. Get Recce

There is no download yet: the newest release on GitHub has no app. Once a release carries it, it is
on the [releases page](https://github.com/chipi/recce/releases). Until then you build the app from
the source code, which takes `git`, `make`, [`uv`](https://docs.astral.sh/uv/), and Node.js 22.17
or newer with `npm`:

```sh
git clone https://github.com/chipi/recce.git
cd recce
make setup
cd apps/studio && npm run build
cd ../desktop && npm ci && npm run package
cd ../..
```

The build runs on the kind of computer it is for, and you end with a `.dmg` (Mac) or a `.deb`
(Linux) in `dist/desktop/`.

## 2. Install and open it

- **Mac:** open the `.dmg` and drag **Recce Studio** onto **Applications**, then open it. The build
  is not signed with an Apple certificate
  ([what another Mac says](install.md#install-on-a-mac)).
- **Ubuntu:** `sudo apt install ./dist/desktop/recce-studio_*_amd64.deb`, then open **Recce
  Studio** from the menu.

A window opens with **Set up Recce**:

1. **Where your projects live:** press **Keep it here**, or choose an empty folder first.
2. On a Mac, **Let the Studio read your photographs:** press **Ask now** and answer the questions
   macOS shows.
3. **Pair a phone:** press **Skip this step** if you use a camera.
4. **Ready:** the page says **This computer makes your models.** Press **Open the Studio**.

While the app is still starting its own parts, the line reads **This computer is getting ready to
make models.** A line that starts **This computer cannot make models:** is explained in
[troubleshooting](troubleshooting.md#this-computer-and-its-programs).

<!-- screenshot: Set up Recce, the Ready page with "This computer makes your models." -->

## 3. Make a project

On **Projects**, under **New project**, type a name, leave **Workflow** on **Chosen from your
photographs** and press **Create project**. The empty project opens.

<!-- screenshot: Projects, the New project card -->

## 4. Add the folder

1. Press **Add photographs**.
2. Leave **On the Studio's computer** chosen and open the folder that holds your photographs.
3. Press the button that counts them, for example **Add 30 photographs**. It takes every folder
   under this one too.

The first photographs choose the workflow, and the page says which and why. JPEG and HEIC stills
get **Camera photographs**, whose full pass makes a dense mesh. A folder of RAW files only gets
**DSLR RAW**, which also makes a splat ([workflows](workflows.md#chosen-from-your-photographs)).

## 5. Look at the preview

Open the **Live** tab. Cameras appear on the model as the photographs are placed, with a sparse
cloud of points. The preview uses the focal length in each photograph's EXIF data: a photograph
without one is not placed here, and the full pass works out its camera from the pictures. The size
of the model is unknown at this point.

If few photographs join, shoot more overlap before you wait for a mesh
([capture tips](capture-tips.md)).

<!-- screenshot: Live tab, the preview with cameras placed -->

## 6. Start a full pass

1. In the right panel, press **Start a full pass**.
2. The panel says the pass is sent to **This computer** and lists the products. **Dense mesh** says
   it needs a download, which you are asked about first.
3. Press **Start**.

## 7. Download OpenMVS

The first time, a dialog titled **Recce needs OpenMVS** opens. OpenMVS is a separate free program
(licence AGPL-3.0) that builds the surface. Recce does not include it: it downloads version 2.4.0
from its makers' release page on GitHub, 68 MB on a Mac and 165 MB on Linux. The downloaded release
is less accurate than a build from Recce's own image
([external programs](install.md#external-programs-for-a-full-pass)).

Press **Download**. The dialog shows **Downloading**, **Checking**, **Installing** and **Getting
ready**, and then the pass starts by itself, while you stay on the page. **Not now** closes the
dialog: nothing is downloaded and no pass starts.

<!-- screenshot: the "Recce needs OpenMVS" dialog -->

## 8. The mesh

The **Jobs** tab shows each stage of the pass and why one waits. Keep the app running: closing the
window leaves it in the menu bar or the tray, quitting stops the pass, and it goes on from its
finished steps the next time.

A laptop on battery works too when it is the only computer, down to 40% charge
([a node on a laptop](render-nodes.md#a-node-on-a-laptop)).

When the pass is done, the **Live** tab shows the dense mesh under **Dense**.

<!-- screenshot: Live tab, the finished dense mesh -->

## 9. Read the report

Open the **Report** tab. Open **All the details** and read **What it does not know**: the size is unknown unless printed
markers, a known distance or GPS positions set it. The list
[**Before the next pass**](quality-report.md#before-the-next-pass) says what to photograph next.
[Read the quality report](quality-report.md) explains every part.

## 10. Add a splat (optional)

A gaussian splat looks like the photographs from near where you stood. It needs a Mac with Apple
silicon or a Linux computer with an NVIDIA graphics card.

1. On the **Live** tab, press **+ Splat**, read what will run and press **Start**.
2. The first time, **Recce needs Brush** opens. Brush is a separate free program (licence
   Apache-2.0): version 0.3.0 from its makers' release page, 41 MB on a Mac and 44 MB on Linux.
   Press **Download**.

When the job is done, **Splat** shows it. It stands on the cameras of the pass you added it to.

## 11. Export

In the **Export** panel on the right, press **Export the model**, tick the formats (OBJ, GLB or PLY
for other tools, STL or 3MF for a 3D printer) and press **Export**
([share and export](share-and-export.md)).

Next: add photographs for what the report asks, and run another full pass in the same project
([compare passes](compare-passes.md)).
