# Recce Studio, desktop app

An Electron shell around the Studio's service, which also runs a server and a render node of its
own on the same computer (`--local-compute`,
[ADR-0043](../../docs/adr/ADR-0043-the-studio-runs-its-own-server-and-node.md)). The design and its
decisions are in [RFC-0023](../../docs/rfc/RFC-0023-studio-desktop-app.md). It serves Apple silicon
Macs on macOS 15 or newer, and x86-64 Linux with Ubuntu 24.04 or newer. Nothing for Windows yet.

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

## Build the packages

One command, run on the system the packages are for. It needs `uv`, `make setup` (or
`uv sync --frozen`) and the network at the first build.

```sh
cd apps/studio && npm run build
cd ../desktop && npm ci && npm run package
```

| Built on | Written to `dist/desktop/` |
|---|---|
| An Apple silicon Mac | `Recce Studio.app` and `Recce-Studio-<version>-arm64.dmg` |
| x86-64 Linux with `dpkg-deb` | `recce-studio_<version>_amd64.deb` and `recce-studio-<version>-linux-x86_64.tar.gz` |

The app carries its own Python, made the way `make dist` makes a render node's. `--ui <folder>`
takes the built pages from elsewhere and `--out <folder>` builds elsewhere. The version is
`pyproject.toml`'s for Python and `package.json`'s here for Electron, and the build fails when they
differ.

The package is passed on under GPL-3.0-or-later, and this folder's source stays MIT
([ADR-0047](../../docs/adr/ADR-0047-the-app-is-passed-on-under-the-gpl.md)). The build puts the GPL
text at `COPYING` (it travels inside the engine, `src/recon/GPL-3.0.txt`), on Linux also at the top
of the package, and `licenses/` in the app's resources states the
package's terms and lists what the build carries, each part with its licence and what that kind of
licence asks (`src/recon/licences.py`).

CI builds both and starts them on a release tag `v*` or by hand (`.github/workflows/packages.yml`).
It publishes nothing and keeps the packages with the run for 30 days. `make apps` fetches the newest
green run's packages into `dist/apps/`, which git ignores: the files to hand to someone. They are
not signed ([Install](../../docs/guide/install.md)).

## Install

**Mac.** The app is not signed with an Apple certificate. On another Mac, open the `.dmg`, drag
"Recce Studio" onto "Applications" and open it. macOS 15 says it cannot verify it: choose "Done",
open System Settings, "Privacy & Security", and choose "Open Anyway" beside Recce Studio, then
confirm. It asks once. In a terminal, `xattr -dr com.apple.quarantine "/Applications/Recce Studio.app"`
does the same.

**Ubuntu 24.04 or newer.** `sudo apt install ./recce-studio_<version>_amd64.deb`, or open the file
with the system's installer. It installs into `/opt/recce-studio`, adds a menu entry and an icon,
and brings the libraries it needs. Chromium's sandbox is set up by the package, never switched off:
`chrome-sandbox` is root's and set-user-id, and where AppArmor limits user namespaces the package
loads a profile that allows them to this one program. A removal or an update touches nothing of the
person's: projects, the Studio's home and the app's user data stay.

**Other distributions** (not supported): unpack the `.tar.gz`, run `sudo ./install-sandbox.sh`
once, and start `./recce-studio`.

## Try a built app

`scripts/smoke_app.py`, run by the app's own Python, starts a built app with a home, `HOME` and user
data folder of its own, waits for this computer, makes a full pass of ten synthetic photographs,
ends the app and looks that no process is left. `--end kill` kills the shell during a stage.

```sh
node scripts/test-copy.mjs "../../dist/desktop/Recce Studio.app" ../../dist/test/copy   # Mac
"../../dist/test/copy/Recce Studio.app/Contents/Resources/engine/bin/python3" -I -B ../../scripts/smoke_app.py \
  --app "../../dist/test/copy/Recce Studio.app/Contents/MacOS/Recce Studio" --root ../../dist/test/run

/opt/recce-studio/resources/engine/bin/python3 -I -B ../../scripts/smoke_app.py \
  --app /opt/recce-studio/recce-studio --root ../../dist/test/run --wrapper "xvfb-run -a"   # Linux
```

On a Mac the test takes a copy with the `EnableCookieEncryption` fuse off: a throwaway `HOME` has no
keychain, so the cookie key makes macOS raise a dialog that holds up the quit.

## Sign and notarise

The Mac app is signed ad hoc until there is a certificate. What is needed, then nothing else:

1. Membership of the Apple Developer Program.
2. A "Developer ID Application" certificate with its private key in the build Mac's keychain.
3. An App Store Connect API key: the `.p8` file, its key ID and the issuer ID.
4. After `npm run package`:

```sh
RECCE_SIGN_IDENTITY="Developer ID Application: ..." \
RECCE_NOTARY_KEY=<path to the .p8> RECCE_NOTARY_KEY_ID=<id> RECCE_NOTARY_ISSUER=<id> \
npm run sign
```

It signs every program inside out under the hardened runtime, notarises and staples the app, writes
the zip for an update feed, and builds the `.dmg` again from the stapled app, then signs, notarises
and staples that too. Without one of the four it names what is missing and signs nothing.

`RECCE_SIGN_IDENTITY=- npm run sign` rehearses the signing with no certificate: ad hoc, under the
hardened runtime, with library validation off, since ad hoc code has no team; nothing is sent to
Apple and no disk image is made. A rehearsed app makes a full pass. Not tried without a
certificate: library validation, the secure timestamp, notarisation, stapling and Gatekeeper's
answer.

## What it does

- Starts the service on a free loopback port for the window, the same one as last time when it is
  free. With phones on, the service also serves the network on port 8710 (`--network-port`), with
  still one server and one node.
- Makes models on this computer: the service runs a server and a node of its own, which end with it.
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
  arriving or being taken in, exports, moves between disks, file checks, full passes still being
  sent and a pass that runs on this computer.
- Restarts a crashed service up to three times in five minutes.
- Stops the service on quit, and waits 100 s before it kills it (`lib/limits.mjs`), longer than the
  service's own worst case (`src/recon/service/stopping.py`). If the shell is killed, the service
  sees its pipe close and stops, and takes its server and node with it.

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

- No signed or notarised build yet.
- No update feed exists.
- The quit question does not count an open capture run with nothing on its way, the preview's
  processing or the fetching of a finished pass's results.
- Nothing for Windows: `recon` does not start there yet.
- On a Linux desktop without a tray, a closed window leaves no mark: opening the app again shows it.
