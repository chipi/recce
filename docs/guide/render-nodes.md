# Render nodes and the server

**One computer needs none of this.** The [desktop app](desktop-app.md) runs a server and a node of
its own and links them itself. Read this page to add a second computer, to work from the source
code, or to share a server with somebody.

A full pass needs two things besides the Studio:

- A **Recce server** takes the job, hands its tasks to nodes and keeps the results. It renders
  nothing, so a small always-on Linux computer or a Mac serves well.
- A **render node** is a machine that runs the processing. It only connects out to the server.

One computer can be both, and can also run the Studio. Nodes and servers run on Linux (x86-64 and
ARM64) and on Macs with Apple silicon. Windows and Intel Macs are not served.

Whoever runs the server or a node can read what is processed on their machines.

## Before you add a machine

The server of the desktop app takes no other computer, and the app hands out no server or node
build. A second computer therefore takes a server of its own, installed from a Studio that runs
[from the source code](install.md#from-the-source-code). Build the programs once, in the Recce
folder on that computer:

```sh
make dist
```

To add a **different** machine, that machine must reach the Studio: start the Studio with
`--host 0.0.0.0` or an address that machine can reach. The app and `recon studio` share a home, so
quit the app while you do this. Once the server and the node are installed, open the app, link the
server under **Settings** → **Recce servers**, and press **Make default** on it to send passes
there. A workflow can also name its server.

## Get a server

**On the Studio's computer.** In the setup, or under **Settings** → **Recce servers**:

```sh
uv run recon server install --start
uv run recon server pair-code --studio
```

The second line prints a pairing code and the certificate pin. In the Studio, press **Link a
server** and enter the address `https://127.0.0.1:8711`, the code and the pin.

**On another machine.** Follow [Run a server on its own machine](../reference/run-a-server.md).

**Someone else's.** Paste the invitation line they send you (it starts `recce-invite:`) under
**Join someone's server**. A server you join is sent each project's id, not its name.

## Add a node

1. Open **Render nodes** and, under **Add a node**, press **Get a pairing code**.
2. Run the line it shows on the machine to add. It installs this Studio's build, pairs the node
   and starts it as a service.

The code works once, for a few minutes; the page says how long. Options go at the end of the line:
`--name`, `--max-memory-gb`, `--threads`, `--stages`, `--on-battery`, `--no-battery-when-alone`. To move a node to the Studio's current
build, run the line again.

The install line does not include OpenMVS or Brush, and such a node downloads neither: see
[external programs](install.md#on-a-node-you-set-up-yourself).

<!-- screenshot: Render nodes page as it is now, one node resting on battery (replaces studio-nodes.png) -->

![The Render nodes page: the pipeline with the node that runs each stage, and three node cards](../assets/screenshots/studio-nodes.png)

## A node on a laptop

You need to set nothing. A node on a machine with a battery:

- uses at most half the memory and half the cores, so that the other half stays yours. On a laptop
  with 16 GB the node plans its work within about 8 GB;
- runs behind your own programs;
- rests, taking no new work, while your programs leave little memory free;
- takes work on battery only when no other node of the server can do it, and at 40% charge or more;
- finishes a running task on battery down to 40% charge, then hands it back;
- keeps the computer from falling asleep from idleness while it works on mains power, or on battery
  as the only node that can do the task. The screen may still go dark, and closing the lid may
  still put it to sleep. A task interrupted that way goes on when you open it, unless another node
  has taken it meanwhile.

A machine without a battery leaves 2 GB or a tenth of its memory, whichever is more, to the system.

The **Render nodes** page shows a resting node as **Resting: on battery** or **Resting: short of
memory**. A task that waits for such a node says so on the **Jobs** tab. Plug the computer in, or
close programs you do not need, and it takes work again.

To choose for yourself, add to the install line:

| Option | Effect |
| --- | --- |
| `--max-memory-gb N`, `--threads N` | The node's own limits, in place of the defaults |
| `--on-battery` | It takes any work on battery, at any charge (`--no-on-battery` to undo) |
| `--no-battery-when-alone` | It rests on battery even when it is the only node that can do the work |

A laptop with 8 GB cannot make a dense mesh with these defaults, and one with 16 GB cannot do the
thorough (guided) matching. An 8 GB laptop can still place the cameras, which is what **Cameras
only** does. See
[ADR-0039](../adr/ADR-0039-a-render-node-fits-the-laptop-it-is-on.md) for what each size runs.

## Which node runs a task

Each node asks for work. With **Give tasks to the fastest node** on (the default, under
**Settings** → **Recce servers**), a task goes to the node expected to finish it first, judged
from earlier runs, and may wait up to 30 seconds for a faster node about to be free. Off, the
first free node that can run it takes it. The rule is
[ADR-0008](../adr/ADR-0008-tasks-go-to-the-node-that-finishes-first.md).

### Pick the computer yourself

With two or more nodes, the step where you confirm a pass has **Runs on**: **Automatic**, or one
node, each marked free, busy, paused, offline or on battery. The project remembers your choice.
Every later pass of it uses it: **Try again**, an added product and a pass started from the phone
too.

- What the chosen node cannot make is said before you start, and another node makes that step.
  A dense mesh that will come out smaller there is said too.
- While the node is busy, paused, resting, offline or unpaired, the pass waits and says so. Press
  **Continue on Automatic** to let any node finish it.
- If the step runs out of memory or fails on the node in a way another node may not, another node
  tries it, and the step says so.
- A node you have unpaired or reset is no longer there at the next pass: you are told, and it
  runs on Automatic.

On a shared server you can pick only a node that takes your work
([ADR-0059](../adr/ADR-0059-a-pass-may-name-its-render-node.md)).

## Invite another Studio

As the server's owner, on **Render nodes**:

1. Press **Invite a Studio**, type who it is for, choose the address they use, and press **Make
   the invitation**.
2. Send them the line. It works once, until the time shown.

Invitations need a server with a certificate (the default). **Members** shows who joined, their
use and their limits, and removes a member together with their data. **Queue** sets the fair-share
window and, if you want, hours in which members' tasks wait.

## Manage a node

On a node's card:

| Action | Effect |
| --- | --- |
| **Pause**, **Resume** | Stops and restarts giving it work |
| **Clean up…** → **Clear cache** | Removes its cached inputs |
| **Clean up…** → **Limits…** | How long it keeps a result it could not hand in (1 to 336 hours), its cache size, and after how many days unused inputs go |
| **Clean up…** → **Reset node…** | Cleans the node, including what failed passes left to find out why; it stays paired and keeps its limits |
| **Unpair** | Removes it from the server |

When a pass from your own photographs fails to place them, the node keeps the matching data in the
`diagnosis` folder of its data folder for 72 hours, up to 2 GB in all (the newest is kept whole up
to 8 GB), on top of the cache size.
**Clear cache** leaves it. A node short of disk removes it before it refuses work. A member's pass
leaves nothing.

Memory and threads are set when the node is installed. A node with an old build does not take
these commands until you update it.

The server has its own limit, **Take a late result for, hours**, under **Settings** → **Recce
servers**.

## Delete what a server holds

Your projects and their results in the Studio stay when you delete the server's copy.

- One project: on its **Jobs** tab, **Delete from the server…**.
- Everything: **Settings** → **Recce servers** → **On this server**. Delete chosen jobs and share
  links, jobs older than a number of days, unused uploads, or everything of yours. The owner can
  do this for any member.
- **Forget** unlinks the server and deletes nothing there. **Leave…**, on a server you joined,
  deletes your data there.
