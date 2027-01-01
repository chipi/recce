# Troubleshooting

Messages are grouped by where you meet them.

**About** (the button at the top right of the Studio, or the **Help** menu of the Mac app) shows the
version. **Copy details** there, and paste it into a bug report.

## This computer and its programs

These come from the [desktop app](desktop-app.md), which runs a server and a node of its own.

### This computer cannot make models

The message starts **This computer cannot make models:** and has a **Try again** button. It shows
in a banner, on **Render nodes** and under **Settings** → **Programs**. The rest of the Studio
keeps working. The server's and node's logs are `server/server.log` and `node.log` in the folder
`local` of the Studio's home, `~/.local/share/recce/studio`.

| After the colon | What it means and what to do |
| --- | --- |
| **The server of this computer did not answer within 90 s of starting, … times, and is not started again** | It never came up. Press **Try again**; if it fails again, the log's last line says why |
| **The server of this computer stopped … times in 5 minutes and is not started again** (or **The render node of this computer**) | It started and kept stopping. The same: **Try again**, then the log |
| **The server of this computer is still running from an earlier start.** (or **The render node**) | Wait a moment and press **Try again** |
| **No free port for the server of this computer.** | Close programs that listen on many ports, then **Try again** |

Other messages in the same place:

| Message | What it means and what to do |
| --- | --- |
| **This computer is getting ready to make models.** | Wait |
| **Another server is linked and makes the models: this computer does not compute.** | Press **This computer also computes** to add it |
| **The link to this computer's own server was removed: it does not compute.** | The same button |
| **A Recce render node is installed on this computer already, so none was started: …** | That node does the work. The message names its settings file |
| **This computer's models run with the Recce app: open it, or choose another server.** | You run `recon studio` on the home the app uses. Open the app instead, or pick another server |

### Downloading OpenMVS or Brush

The dialog and **Settings** → **Programs** show one of these, with **Try again** where trying can
help. A download that stops goes on from where it was.

| Message | What to do |
| --- | --- |
| **Could not reach GitHub. Check the connection and try again.** | Check the network |
| **The download was interrupted. Try again to go on where it stopped.** | **Try again** |
| **GitHub did not hand out the file just now. Try again later.** | Wait, then **Try again** |
| **There is not enough free space: about … MB is needed.** | Free space on the disk that holds the Studio's home |
| **The maker no longer offers this file. Update Recce.** | Get a newer Recce |
| **The file is not the one Recce knows, so it was deleted and nothing was installed.** | **Try again**. If it repeats, something on the way changes the file: try another network |
| **The download was sent to an address Recce does not trust, so nothing was fetched.** | A proxy or a captive network sits in between: try another network |
| **The archive holds something Recce will not unpack, so nothing was installed.** | Update Recce |
| **Recce could not write to its folder of programs.** | Check the permissions of `tools` in the Studio's home |
| **macOS holds the downloaded program back and Recce could not release it.** | **Try again** |
| **… needs a newer Linux: glibc … or later, and this one has …** | OpenMVS needs glibc 2.38 (Ubuntu 24.04), Brush 2.35. Upgrade the system. No download is offered |
| **Recce has no download of … for …** | There is no build of that program for this system |
| **This build's list of programs is damaged. Install Recce again.** | Install the app again |

The app's `.deb` itself does not install on a system with glibc older than 2.38: `apt` reports that
the dependency on `libc6` cannot be met.

### Starting a pass or removing a program

| Message | What to do |
| --- | --- |
| **This computer is still getting ready to make models. Try again in a moment.** | Wait, then start again |
| **… is installed. Recce uses it once the model it is working on is done: start this one then.** | Wait for the running pass |
| **This model needs … first. Open Recce on the computer and start it there: it asks before it downloads anything.** | A phone asked. Start the pass in the app's window |
| **This computer does not have enough memory for this model: …** | The message names the step and the memory it needs. Where it says the cameras fit, use **Cameras only**, or use fewer photographs or a computer with more memory |
| **This computer cannot make splats: that takes an Apple silicon Mac or an NVIDIA graphics card.** | Switch the splat off in a copy of the workflow |
| **A model is being made on this computer: remove the program when that is done.** | Wait, or cancel the pass |
| **Recce cannot tell just now whether a model is being made on this computer: try again in a moment.** | Try again |
| **It is being downloaded: cancel that first.** | Press **Cancel**, then **Remove** |

### On battery

The app's node works on battery when no other computer can do the task, down to 40% charge. Under
40% it takes nothing and the pass waits, with **waiting: … is resting (on battery)**, naming this
computer, on the **Jobs** tab. The stage also says **Working on battery**, **Waiting for power** or
**Waiting: this computer is short of memory**. Plug the computer in. A task that was running is handed back under
40% and goes on later from its finished steps.

### The app does not open

| Message | What to do |
| --- | --- |
| **A Studio is already running on this computer (…).** | If you have just closed the app, open it again in a moment. Otherwise stop the `recon studio` that runs, as the message says |
| **The Studio's service ended (…) and was restarted too often to try again.** | The window shows its last lines, which say why |
| macOS says it cannot verify the app | [Install on a Mac](install.md#install-on-a-mac) |

## Starting and signing in

| Message | What to do |
| --- | --- |
| `another Studio (process …, port …) is using …; a second Studio needs its own --home` | Stop the other Studio (it can be the desktop app), or start with another `--home` |
| **another Studio is capturing into this catalog: end its run first** | Two Studios have the same catalog. End the capture in the other one |
| **another Studio has this catalog open for imports: close it there first** | Close the catalog in the other Studio |
| `recon studio: no Studio is running with …` | Start the Studio, then ask for the link with the same `--home` |
| `the running Studio gives no login links` | Start the Studio with `--ui` and `--login-links` |
| **Not signed in** | Open a link from `uv run recon studio --login-link`, or paste the token |
| `this link has been used or has expired: make a new one` | Make a new link |
| **The Studio did not answer. Check that it is running.** | Check the terminal the Studio runs in |
| `--tls-cert, --tls-key and --public-name go together.` | Give all three |
| `--network-port and a certificate of your own need HTTPS on the network` | Add `--host 0.0.0.0` and remove `--no-tls` |

## Importing

| Message | What to do |
| --- | --- |
| **The computer is waiting for an answer** | Answer the macOS question on the Studio's screen |
| **The Studio cannot read this folder** | Check the disk or share; on a Mac, System Settings → Privacy & Security → Files and Folders |
| **An import is already running for this project** | Wait for it to end |
| **Nothing new to add** | The project already holds these files, or you deleted them from it (**Bring them back**) |
| **… not imported: cannot be read** | Open the list for the reason per file. **Try again** is offered for files set aside |
| **The Studio's disk is full** | Free space, then try again |
| **… photographs, none placed** | Their files give no focal length, so the preview cannot place them. Run a full pass |

## Running a full pass

| Message | What to do |
| --- | --- |
| **No Recce server is linked** | [Get a server](render-nodes.md#get-a-server) |
| **That server is not answering** | Check that the server's computer is on and reachable |
| **No online node runs …** | Add or start a node that has the [program the stage needs](install.md#on-a-node-you-set-up-yourself) |
| **No node can run this now: it is skipped** | The product is left out; add a node that can make it |
| **None of the chosen nodes can take it now: this step would wait** | Tick another node, or **Any node that can** |
| **… this Studio ships …: run the install line again** | The node's build is old |
| **This Studio has no agent build to hand out** (or **server build**) | Run `make dist` in the Recce folder |
| **This Studio answers only on this computer** | Restart it with `--host` set to an address the other machine reaches |
| A job **failed** | The **Jobs** tab names the stage and the error. Fix it, then press **Try again**; photographs stay |
| **… has not ended** when a catalog is moved, or **the run is still open** when one is deleted | Finish the capture on the phone, or press **End run…** in the live view's **Runs** panel |

## A node that rests, or has too little memory

| Message | What it means and what to do |
| --- | --- |
| **waiting: … is resting (on battery)** | Plug that computer in: it is under 40% charge, set to rest, or another node is to do the work. See [a node on a laptop](render-nodes.md#a-node-on-a-laptop) |
| **waiting: … is resting (short of memory)** | Its own programs use most of its memory. Close some, or use another node |
| **… needs about … GB for … photographs; the largest node here has … GB** | No node can ever run it. Add a larger node, or give a node more with `--max-memory-gb`. Where the message says the cameras alone fit, use the workflow **Cameras only** |
| **The dense mesh was made at a reduced size (… px in place of … px) … to fit this node's memory** | The mesh is made, with less detail. For the full size, run it on a node with more memory |
| **No node has the memory for the thorough matching: a faster, less complete matching is used** | The pass goes on. The thorough one might have joined more photographs |
| **waiting: the thorough matching needs … GB; only … has it** | Make that node reachable |

## The photographs match, but the cameras are not placed

The message reads "the photographs match each other ... but the cameras could not be placed". Taking
more photographs does not help if the lens is the cause.

- **The message says both lens types were tried.** Neither worked, so the lens is not shown to be
  the cause. Under **Auto**, Recce tries both in two cases:
  - A GoPro, a DJI Osmo Action or an Insta360 is taken for a fisheye by the maker's name. Where that
    does not place the photographs, a normal lens is tried.
  - Files that state no focal length, and no lens name that says fisheye, start as a normal lens.
    Where that does not place the photographs, a fisheye is tried. A camera whose files state a
    focal length is not tried as a fisheye.
- **The report says the other lens type was tried.** In the same two cases Recce also tries the
  other type where fewer than 65% of the photographs were placed, keeps the better result and says
  which.
- **You know the lens.** Duplicate the **Action camera** or **Underwater action camera** workflow,
  in which the [lens setting](workflows.md#settings-worth-knowing) shows, and set **Lens** to
  **Normal** (straightened pictures, such as a "Linear" mode) or **Fisheye**. Your choice is used
  as it is, and no other type is tried.
- **The message names a setting**, such as **Try Lens: …** or **Try Camera model: not set**. Change
  that setting and run the pass again.
- **Under water.** Set **Housing port** in a copy of an underwater workflow to the port you used
  (flat or dome).
- **An under-water action camera.** Use the **Underwater action camera** workflow and set the port.
  Refraction at the port is not modelled, so some sets still do not solve.

The node that ran the pass keeps what is needed to find the cause in the `diagnosis` folder of its
data folder, for 72 hours, up to 2 GB in all; the newest is kept whole up to 8 GB. It does so for
the server owner's passes only.

## The model and the report

| Message | What to do |
| --- | --- |
| **A partial result: …** or **A poor result: …** | Add photographs that overlap both the placed and the unplaced parts ([what partial means](quality-report.md#a-partial-result-and-a-failed-pass)) |
| **only … of … photographs were placed**, **no model** | The pass failed. [What the message says](quality-report.md#a-partial-result-and-a-failed-pass) |
| **The photographs fell into … pieces that do not connect** | Shoot the stretch between them |
| **… the focal length and with it depths and heights are not determined** | Add photographs tilted 20 to 30 degrees, or from other angles |
| **The printed markers were not used for the size, because they do not agree** | Print at 100%, lay each sheet flat, do not move it |
| **Size unknown** | [Set the size](quality-report.md#the-size) |

## Deleting

| Message | What to do |
| --- | --- |
| **Protected: switch protection off first** | [Protection](storage.md#protect-a-project) |
| **Its folder is not there: connect the disk or remove it from the list** | Connect the disk |

## Phone

| Message | What to do |
| --- | --- |
| **The Studio's key does not match its pairing code** | Pair again from the Studio's page |
| **Recce connects to a Studio only over HTTPS** | Start the Studio without `--no-tls`, then pair again |
| The phone cannot connect | Start the Studio with `--host 0.0.0.0` and check [which address](phone.md#which-address-the-phone-uses) |
| **The code expired** | Press **New code** |
| **Waiting for Wi-Fi** | Join Wi-Fi, or press **Send now over mobile data** ([mobile data](phone.md#mobile-data)) |
| **Waiting: Low Data Mode is on** | Turn Low Data Mode off, or press **Send now despite Low Data Mode** |
| No button to start a pass | Switch on [**Phones may start and stop passes**](phone.md#start-and-stop-passes-from-the-phone) |
