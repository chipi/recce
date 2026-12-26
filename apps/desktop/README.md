# Recce Studio, desktop app

An Electron shell around the Studio's service. The design and its decisions are in
[RFC-0023](../../docs/rfc/RFC-0023-studio-desktop-app.md). The first build serves Apple silicon
Macs on macOS 15 or newer.

## Run from a checkout

```sh
make setup                      # at the repository root: the .venv the shell starts
cd apps/studio && npm run build # the pages it shows
cd ../desktop && npm install
node node_modules/electron/install.js  # Electron's binary, if the install did not fetch it
npm start
```

`npm start` uses the same home as a plain `recon studio`. For a throwaway one, give every folder
the service writes:

```sh
HOME=<scratch>/home RECCE_PROJECTS_DIR=<scratch>/projects RECCE_DESKTOP_HOME=<scratch>/studio npm start
```

| Variable | Does |
|---|---|
| `RECCE_DESKTOP_HOME` | The Studio's home for this shell, which then also keeps a window and single-instance lock of its own in `<home>-desktop` |
| `RECCE_STUDIO_HOME`, `RECCE_PROJECTS_DIR`, `RECCE_STUDIO_TOKEN` | As for `recon studio` |

`npm test` runs the tests of the pure parts with `node --test`; no Electron is needed for them.
`make ui` and CI's first job run them.

## Build the app

```sh
cd apps/studio && npm run build
cd ../desktop && npm ci && npm run package
```

`npm run package` writes `dist/desktop/Recce Studio.app` (about 1 GB) with its own Python, made the
way `make dist` makes a render node's. It needs `uv`, `make setup` and the network at the first
build. `--ui <folder>` takes the built pages from elsewhere and `--out <folder>` builds elsewhere.

The build is signed ad hoc. It runs on the Mac that built it; Gatekeeper refuses it on another.

Another program cannot make it run code as itself
([RFC-0023](../../docs/rfc/RFC-0023-studio-desktop-app.md#what-another-program-cannot-make-the-app-do)):
its fuses are set, it loads its code only from an unchanged `app.asar`, it starts with no
command-line argument at all, and its service gets the system's `PATH`. A run from the checkout
takes any switch, so that is where a debugger or a screenshot tool is attached.

To smoke-test a built app, give it throwaway folders as above and drive its service's HTTP API with
the token in that home. A throwaway `HOME` has no keychain, so the app's cookie key makes macOS raise
a dialog that holds up the quit: run such a test on a copy with the `EnableCookieEncryption` fuse
off.

## Sign and notarise

This needs a Developer ID Application certificate in the keychain and an App Store Connect API key.
It has not run: no certificate exists yet.

```sh
RECCE_SIGN_IDENTITY="Developer ID Application: ..." \
RECCE_NOTARY_KEY=<path to the .p8> RECCE_NOTARY_KEY_ID=<id> RECCE_NOTARY_ISSUER=<id> \
npm run sign
```

Without one of the four it names what is missing and signs nothing. It ends with
`dist/desktop/Recce Studio-arm64.zip`.

## What it does

- Starts the service on a free loopback port for the window, the same one as last time when it is
  free. With phones on, the service also serves the network on port 8710 (`--network-port`).
- Shows an error window with the service's last lines when it does not come up. When a Studio
  already holds the home, it tries for 25 s, then names the holder's process and port and how to
  stop it.
- Signs the window in: the page holds a placeholder, and the main process puts the token on the
  wire.
- Locks navigation to the Studio; a web link goes to the system browser on a person's click.
- Keeps running in the menu bar when the window closes; shows a running pass there and raises a
  notice when one ends.
- Offers "Let phones reach this Studio" in the menu bar's menu and the app menu, and on the
  Studio's Pair page.
- Asks before quitting while the service tells of work (`GET /api/v1/activity`): imports, uploads
  arriving or being taken in, exports, moves between disks, file checks and full passes still
  being sent.
- Restarts a crashed service up to three times in five minutes.
- Stops the service on quit. If the shell is killed, the service sees its pipe close and stops.

## Settings

`desktop.json` in the Studio's home:

| Key | Does |
|---|---|
| `phones` | `true` lets the iPhone app reach the Studio. Off unless switched on |
| `updateFeed` | An `https` address of an update feed; the packaged app looks for updates only when it is set |

## The page's bridge

`window.recceDesktop` offers, to the Studio's own page only:

| Call | Answers |
|---|---|
| `phones()` | `{on, listening, problem}` |
| `phones(true)`, `phones(false)` | The same, after the change |

`on` is the choice kept; `listening` is whether the service is on the network now; `problem` says
why they differ or why a change was not made, else `null`. `phones(true)` first asks the person in
the app's own dialog. Phones use port 8710; when another program has it, or the service refuses to
serve the network, the app says so and phones stay off. A change restarts the service, which takes a
few seconds and ends the page's open requests, the event stream among them. It is refused while work
runs. On, the service listens as `recon studio --host 0.0.0.0` does: TLS with the pin on the network
addresses, plain HTTP on loopback for the window. The system's firewall may ask to accept incoming
connections.

## What it does not do

- No disk image, and no signed or notarised build yet.
- No update feed exists.
- The quit question does not count an open capture run with nothing on its way, the preview's
  processing or the fetching of a finished pass's results.
- Nothing for Windows: `recon` does not start there yet.
