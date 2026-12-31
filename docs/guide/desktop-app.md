# The desktop app

**Recce Studio** runs the Studio in a window of its own with its own Python, and makes the models
on the same computer. To get it and install it, see [install](install.md#the-app).

## What it does

- Starts a Studio that only this computer reaches, and signs its window in.
- Runs a server and a render node of its own on this computer, so a full pass needs nothing else.
  They stop when the app does, and a pass goes on from its finished steps the next time.
- Keeps running in the menu bar (the tray on Linux) when you close the window, shows a running full
  pass there and notifies you when one ends.
- Asks before you quit while work runs, such as imports, uploads, exports, moves between disks and
  a full pass on this computer. **Keep running** leaves it going; **Stop and quit** stops it.
- Restarts the Studio if it stops unexpectedly, up to three times in five minutes.

On a Linux desktop without a tray, a closed window leaves no mark: opening the app again shows it.

## This computer

The app's server and node are called **This computer**. The server takes no other computer, and a
share link made on it opens on this computer only. For more computers, see
[render nodes](render-nodes.md).

The app adds no node of its own in these cases:

| Found | What happens |
| --- | --- |
| Another server is already linked to the Studio | Nothing is added. **This computer also computes**, under **Settings** → **Programs** or on **Render nodes**, adds it |
| A render node is already installed on this computer | No second node is started, and the app says where that node's settings are |
| You removed the link to this computer's server | It is not made again until you ask with **This computer also computes** |

On a laptop the node takes half the memory and half the cores, and works on battery, down to 40%
charge, when no other computer can ([a node on a laptop](render-nodes.md#a-node-on-a-laptop)).

## Programs

The app downloads OpenMVS and Brush when a model needs them
([external programs](install.md#external-programs-for-a-full-pass)). **Settings** → **Programs**
lists each with its state, version, size and release page:

- **Download** fetches one ahead of time, and **Cancel** stops it. A download that was interrupted
  goes on from where it stopped.
- **Remove**, then **Yes, remove**, frees the space. It is refused while a model is being made on
  this computer.

Only the app's own window downloads or removes a program. A paired phone that starts a pass which
needs one is told to start it on the computer.

<!-- screenshot: Settings, Programs, with OpenMVS installed and Brush not installed -->

## Where it keeps files

| What | Where |
| --- | --- |
| Projects | The catalog you chose in the setup, by default `~/Recce` |
| Settings, programs, and this computer's server and node | `~/.local/share/recce/studio` |

The server and node keep working copies of the photographs and the results, so a project takes
room there as well as in its catalog. What the server holds stays until you delete it: on the
project's **Jobs** tab, **Delete from the server…**.

The app uses the same home folder as `recon studio`, so only one of the two runs at a time.

## Phones

Phones are off until you switch them on: **Let phones reach this Studio**, in the menu bar's menu,
the app menu or the **Pair a phone** page. The app asks you to confirm, restarts the Studio, and
serves phones on port 8710 over HTTPS. The system's firewall can ask you to accept incoming
connections. You cannot switch phones while work runs.

A [certificate of your own](phone.md#a-certificate-of-your-own) is not available in the desktop
app.
