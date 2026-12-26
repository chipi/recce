# The desktop app

The desktop app, **Recce Studio**, runs the Studio in a window of its own with its own Python. It
is for Macs with Apple silicon on macOS 15 or newer. Intel Macs, macOS 14 and Windows are not
served.

## It is not signed

There is no download and no signed or notarised build. You build the app yourself, and it runs on
the Mac that built it. Gatekeeper refuses it on another Mac.

## Build it

With the [source and `make setup`](install.md) in place:

```sh
cd apps/studio && npm run build
cd ../desktop && npm ci && npm run package
```

This writes `dist/desktop/Recce Studio.app`, about 1 GB. The first build needs the network.

## What it does

- Starts a Studio that only this computer reaches, and signs its window in.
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
