# The desktop app

The desktop app, **Recce Studio**, runs the Studio in a window of its own with its own Python, and
makes the models on the same computer. It is for Macs with Apple silicon on macOS 15 or newer, and
for x86-64 Linux with Ubuntu 24.04 or newer. Intel Macs, macOS 14 and Windows are not served.

## There is no download yet

No release is published, and no build is signed. You build the packages yourself
([build and install](https://github.com/chipi/recce/blob/main/apps/desktop/README.md)):

```sh
cd apps/studio && npm run build
cd ../desktop && npm ci && npm run package
```

A Mac writes a `.dmg`, a Linux machine a `.deb` and a `.tar.gz`. Installed, the app is about 1.1 GB on a Mac and 1.6 GB on Linux.

## Install on a Mac

Open the `.dmg` and drag "Recce Studio" onto "Applications". On a Mac other than the one that built
it, macOS says it cannot verify the app: choose "Done", open System Settings, "Privacy & Security",
choose "Open Anyway" beside Recce Studio and confirm. It asks once.

## Install on Ubuntu

```sh
sudo apt install ./recce-studio_<version>_amd64.deb
```

"Recce Studio" is then in the menu. Removing or updating the package leaves your projects and the
Studio's settings where they are.

## What it does

- Starts a Studio that only this computer reaches, and signs its window in.
- Runs a server and a render node of its own on this computer, so a full pass needs nothing else.
  They stop when the app does, and a pass goes on from its finished steps the next time.
- Keeps running in the menu bar when you close the window, shows a running full pass there and
  notifies you when one ends.
- Asks before you quit while work runs, such as imports, uploads, exports, moves between disks and
  full passes still being sent.
- Restarts the Studio if it stops unexpectedly, up to three times in five minutes.

It uses the same home folder as `recon studio`, so only one of the two runs at a time.

## Phones

Phones are off until you switch them on: **Let phones reach this Studio**, in the menu bar's menu,
the app menu or the **Pair a phone** page. The app asks you to confirm, restarts the Studio, and
serves phones on port 8710 over HTTPS. The system's firewall can ask you to accept incoming
connections. You cannot switch phones while work runs.

A [certificate of your own](phone.md#a-certificate-of-your-own) is not available in the desktop
app.
