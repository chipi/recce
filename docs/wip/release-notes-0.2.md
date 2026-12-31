# Release notes, 0.2 (draft)

Status: draft of 2026-12-30, for the owner. 0.2 is not released, and the version the programs state
is still 0.1.0. It describes the changes since 0.1.0 that are built.
What 0.2 waits for is in [the plan](v2-plan-2026-12-26.md#what-02-is-and-what-waits-for-03-owner-2026-12-30).

Every figure below comes from one set or one run unless it says otherwise. The machines differ, so
the times are not comparable with each other or with yours.

---

Recce 0.2 is about what happens after the first pass: what to photograph next, whether your
photographs join at all, and what the report may honestly claim.

## The changes you notice first

**Recce says what to do before the next pass.** After a full pass, or a first look, you get at most
three things to do, the most useful first, with the reason and a photograph with the place circled.
They are drawn in 3D on a rough surface of your subject, in the Studio and on a paired iPhone. A
side of the subject you never walked round is named as such where Recce can tell it from the camera
positions. After the next pass it says what is fixed, and what it cannot compare. The Studio, the
phone, the report and a connected agent give this one list.

**You can see whether your photographs join before you pay for a mesh.** The **Cameras only**
workflow places the cameras and stops. You add a dense mesh or a splat from that pass, and they stand
on the cameras you saw. On ETH3D's courtyard the cameras took 9.5 minutes and the dense mesh added
afterwards 21.5. A paired iPhone can start a first look or a full pass, add a product and stop, once
you switch **Phones may start and stop passes** on. It is off until you do.

**Passes can be kept side by side.** A project lists its passes, each with a small picture and what
changed. Open an earlier one, or compare two by their figures and in 3D, switching between A and B
in one view.

**The report claims less, and says more.** A pass is marked as placed, partial, poor or failed, and
says why. A failed camera solve says which way it failed and what to try. Agreement between the
photographs is no longer presented as accuracy: where nothing checked the size or the shape, the
report says so. **What the pass found** lists measured problems, such as photographs that were not
placed or a model in pieces.

**One app, and this computer makes your models.** On a Mac with Apple silicon or on Ubuntu 24.04,
the Recce app carries the Studio, a server and a render node, and links them itself: there is nothing
to pair and nothing to install beside it. The first model from photographs alone needs OpenMVS, and a
splat needs Brush; Recce asks once and downloads each from its makers' own release page, in the
version it was tested with. A laptop that is the only computer works on battery too, down to 40%, and
says so. Tried from start to end on one Mac: the pair was ready 2 seconds after the Studio, OpenMVS
arrived in under 10 seconds, and 30 photographs became cameras and a textured mesh in 10.5 minutes.
**The packages are built and not yet published** (see "To settle").

**You can back up a whole catalog.** **Back up this catalog** downloads every project as one `.zip`,
with everything or without the results that a new pass makes again, and **Import a backup** brings it
back. See [Back up a catalog](../guide/backup.md).

## More photograph sets come through

- **Cameras nearer the truth.** Recce finds the exact centre of the lens where the photographs tell
  it, and leaves it alone where they do not. On all 13 ETH3D sets tried and on one surveyed drone set
  the cameras came nearer their true places: 27 to 12 mm on the courtyard, 35 to 16 mm on the facade,
  7.7 to 6.8 mm on the office ([the table](v2-plan-2026-12-26.md#the-lens-centre-measured)). A set can also come out a little worse. Fisheye lenses and housings
  under water are solved as before.
- **The lens.** A workflow has a lens setting: **Auto**, **Normal** or **Fisheye**. Under **Auto**, a
  lens type that Recce only guessed, and that places almost nothing, is tried as the other. A set of
  228 GoPro photographs under water placed 2 when taken for a fisheye and 226 as a normal lens.
- **A photograph in the wrong place.** A photograph that joins on few points is placed again, many
  times over, and left out when the placements disagree. In 40 tries on one set, all 15 wrong
  placements were refused and all 25 right ones kept.
- **Stray pictures.** A map or an overview picture among the photographs is left out, listed, and
  can be included again.
- **Drone GPS.** Positions in the photographs' files give a model its size in metres, which way is
  up, and its place on the map. The size's error is not known until you measure something. The map
  position is not put in share links and is not sent to a phone or an agent.
- **A product that fails fails alone.** A pass that has its cameras and a splat keeps them when the
  dense mesh fails.
- **A retry goes on.** A dense mesh that stops half way resumes its finished steps on the same node.
- **Large sets.** A node with 24 GB is planned to place up to 2,570 photographs, where it was
  planned for 1,900. The figures behind the plan were measured on ten sets of 38 to 1,294
  photographs; 2,570 itself is not run.
- **Time.** The largest set run, 1,294 photographs of 960 x 536 pixels, placed all its cameras in
  6.5 hours.

## Looking at results

- The 3D views open from the side the photographs were taken from.
- A large dense mesh and a large splat are shown from a lighter copy, so that they open sooner. The
  full file is what you export.
- A workflow can crop the dense mesh to its subject. It is off by default.
- A workflow has a working size for the camera step.

## Render nodes

- **A laptop as a node needs no settings.** It takes half the memory and half the cores, runs behind
  your own programs, rests when memory is short and says so, and keeps the computer awake while it
  works. On battery it works only when no other computer can, at 40% charge or more, and the pass
  says so.
- On a Mac the camera step uses less memory. In one measurement its peak fell from 24.3 GB to
  14.4 GB.
- The Render nodes page reads with many nodes: the pipeline at the top, a table, and one node's
  detail when you open it.
- A node that stalls for a moment keeps its task.

## Also new

- The Studio has an **About** page with the version and **Copy details** for a bug report, and a
  **Licences** page that lists every part it carries.
- A new project chooses its workflow from the first photographs that arrive: only videos, only RAW
  files, a capture of the iPhone app, or anything else. Your own choice always stands.
- The "±" of a length counts how exactly its two points were picked and holds 19 times in 20, if the
  model itself is not bent. A size from GPS shows none, because its error is not known.
- The iPhone app sends photographs and videos over Wi-Fi only, until you allow mobile data.
- A pass keeps every setting it was made with, also the ones nobody changed.
- The iPhone app shows a pass's outcome, a pass that runs or failed, and a results page for a pass of
  cameras only.
- An agent of your own, one that speaks MCP, can read your projects and what to photograph next. It
  cannot change anything. See [Connect your own agent](../guide/agents.md).
- Photographs are prepared and sent several at a time.

## Known limits

- **No accuracy is promised.** Without a known length or check points, the size and shape of a model
  are not checked against anything.
- **The advice is untested in the field.** No person has followed it at a place and compared the two
  passes. Its limits are first guesses. A top, an underside or what was hidden behind something is
  not named.
- **The downloaded OpenMVS is the makers' release 2.4.0**, which is less accurate than the newer
  build a node can run from Recce's own image: on one set of 30 photographs, 48% of the mesh within
  2 cm of a laser scan against 65%. The report names the program and version that made a mesh. A
  node you install yourself still brings its own OpenMVS and Brush.
- **On Linux the app needs Ubuntu 24.04 or newer**; the `.deb` does not install on an older
  system, and the app unpacked from the archive there says so and offers no download.
- **Splats need an Apple silicon Mac or an NVIDIA graphics card.**
- **A small laptop.** With the default limits, a laptop with 8 GB cannot make a dense mesh, and one
  with 16 GB cannot do the thorough matching.
- **The iPhone app is built from source with Xcode**, and is not in the App Store.
- **The app is not signed yet.** On another Mac, macOS says it cannot verify it; it opens after
  **Open Anyway** in System Settings, Privacy & Security.
- **Windows and Intel Macs are not served.**
- Under water, refraction at the housing's port is not modelled.
- Cropping to the subject cuts off part of a tall or long subject shot from close: up to 21% in
  tests with made-up camera rigs.
- Moving a catalog to another disk is tested in the test suite only.

## Updating from 0.1.0

**Back up your photographs first.** Then, in your Recce folder:

1. Get the new code, run `make setup`, and build the Studio's pages
   (`cd apps/studio && npm run build`). Restart the Studio.
2. Run `make dist`, so that the Studio hands out the new build.
3. Update the server. For a server on the Studio's computer run
   `uv run recon server install --start` again; for another machine see
   [Run a server on its own machine](../reference/run-a-server.md). A newer server copies its
   database before it changes it, and an older build does not open the changed one.
4. On each node, run the install line from **Render nodes** again.
5. For the phone, build and install the app again from Xcode.

What to expect afterwards:

- **Your old passes stay** as they are, with the report they were made with. Run a new pass to get
  the new wording.
- **The next pass solves the cameras and builds the dense mesh again**, even from the same
  photographs, because both steps changed. It can differ from the old one.
- **Adding a product to an old pass** solves the cameras again, so the product does not stand on the
  cameras you saw.
- **An old pass has no rough surface**, so the advice after it names no places. It does after a new
  pass.
- **An older server or node** does less: no cameras-only pass, no rough surface and no size from
  GPS. Update both.
- **A laptop node behaves differently**: unless you set its limits yourself, it now takes half the
  machine, and on battery it rests while another computer can do the work. Add `--on-battery` to
  the install line to have it work on battery beside others too.

## To settle before this becomes the release

- The licence of the packages is settled: GPL-3.0-or-later for the packaged app, MIT for the
  source ([ADR-0047](../adr/ADR-0047-the-app-is-passed-on-under-the-gpl.md),
  [inventory](../reference/licence-inventory.md)). The release page says both.
- Signing and notarising the Mac app.
- A splat from the downloaded Brush, a model on Ubuntu from the installed package, and the app on a
  second Mac: none of them tried by a person yet.
- The version number in the Python package, the Studio, the desktop app and the iPhone app.
- The field test: two passes and a tape measure at a real place.
- Whether the upgrade steps above are tried from a real 0.1.0 installation. They are read from the
  code and have not been run.
