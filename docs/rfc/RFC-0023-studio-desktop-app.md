# RFC-0023: The Studio as a desktop app

> Status · Draft v0.1 · 2026-12-26
> TA anchor · [RC-TA §components/studio-engine](../adr/RC-TA.md#components) · §components/studio-ui · §contracts/engine-api
> Related · [ADR-0004](../adr/ADR-0004-catalogs-and-storage-locations.md) · [ADR-0005](../adr/ADR-0005-where-an-import-may-read.md) · [LICENSING](../LICENSING.md)
> Closes into · ADR (pending)
> Why this is an RFC · The owner has decided that the Studio ships as a desktop app, an Electron shell that carries the service with its own Python (2026-12-25). How the shell starts, trusts, packages, signs and updates that service has several workable shapes, and they set what a person installs, what the system asks them, and which data two programs on one machine share.

## The question

How does the Studio become an app installed by a double-click, without becoming a second Studio
beside `recon studio`, and without the window weakening what the service already guards?

## What exists (2026-12-26)

- The service (`recon studio`) serves the built web UI and the API over plain HTTP on loopback,
  and over TLS with a pinned key on other addresses when `--host` names one.
- One Studio holds a home at a time, by a lock in it. The Studio's token is kept in the home.
- The render agent build (`make dist`) already packages a standalone CPython
  (python-build-standalone) and every wheel per platform.
- A development shell is in `apps/desktop/`. It starts the service from the repository's `.venv`,
  signs the window in, locks navigation and shows running passes in the menu bar. It is not
  packaged. Its main process is exercised with a stand-in for Electron; a run in Electron itself
  is outstanding.

## Constraints

- Copyleft tools stay external programs, installed by the user
  ([LICENSING](../LICENSING.md)).
- No dependency beyond Electron is approved.
- An import reads only from named places
  ([ADR-0005](../adr/ADR-0005-where-an-import-may-read.md)).
- A node downloads nothing from outside its Studio (the owner, 2026-12-24).

## Proposed approach *(proposed)*

### Process model

The Electron main process is the only supervisor.

1. It takes a single-instance lock. A second start shows the first one's window.
2. It chooses a port: the one used last if free, else any free one. The port is part of the page's
   origin, so a new one at each start loses what the page stores, and it is part of the address a
   paired phone keeps.
3. It starts the service as a child, with no token on the command line.
4. It waits, at most 60 s, for the child's own line saying it listens on that port and then for
   `GET /api/v1/health`. Health alone proves nothing, since any program that holds the port
   answers it.
5. If the child does not come up, a window shows the reason and the service's last lines, with the
   token removed.
6. A child that ends by itself is started again, at most three times in five minutes.
7. On quit it sends SIGTERM and waits at most 30 s, then kills. The service gives open requests
   3 s and a running import 10 s for each listener it serves.

A child whose parent dies must not live on. The shell starts Python through a small launcher
(`apps/desktop/python/supervised.py`) that reads the pipe from its parent: the kernel closes the
pipe however the parent dies, and the launcher then stops the service as SIGTERM does, and ends it
outright after 20 s. It does not reach programs the service started in process groups of their
own, such as a stage container.

**Running work at quit.** A full pass runs on a server; the Studio only follows it, and follows it
again at the next start. An import or a move that outlasts the wait is cut, and taken up or ended
as broken off at the next start. The app asks before quitting while an import, an upload or a move
runs, and keeps the computer from sleeping meanwhile. No route says today whether one runs (see
[what the service needs](#what-the-service-needs)).

**Closing the window** leaves the app and the service running, with its mark in the menu bar, so
phones keep sending and a finished pass is still told. Quit is in that menu and in the app menu.

### One set of data

The app uses the same home as `recon studio` (`$RECCE_STUDIO_HOME`, else
`~/.local/share/recce/studio`) and therefore the same catalogs, pairings, certificate, workflows,
linked servers and token. It never copies or forks them. The app's own few facts (the port, the
window) are in Electron's user-data folder.

When a `recon studio` already holds the home, the app **attaches** to it: it reads the port from
the home's lock and the token from the home, shows that Studio in its window, and does not stop it
on quit. If that Studio serves no pages, the app says so and names the process. The development
shell does not attach yet; it shows the service's refusal.

An app and a checkout can be different versions. Whether every catalog change is refused cleanly
by an older Studio is not checked, and is part of the closing evidence.

### Trust and sign-in

The window loads `http://127.0.0.1:<port>`. Loopback traffic does not leave the machine, and the
service serves it this way already. Phones reach the same process over TLS on the LAN addresses,
with the same pin, when the person turns "Let phones reach this Studio" on; the app then starts
the child with `--host 0.0.0.0`. It is off until the phone step of the first-run setup turns it on.

The window is signed in without the token entering the page:

- The main process reads the token from the home (`token`, mode 0600) once the service is up.
- The preload stores a fixed placeholder where the page keeps its token.
- The main process replaces `Bearer <placeholder>` with the real token on requests to the
  Studio's own origin under `/api/`, in a session only the Studio's windows use. A request without
  the placeholder is left as it is.

The token is never in an address, on a command line or in the page's storage. A script injected
into the page can still call the API while the window is open, as it can in a browser; it cannot
carry the token away. This works with the UI and the service unchanged. The UI's "Sign out" means
nothing in the app and is hidden there.

### The window

| Measure | Setting |
|---|---|
| Renderer | `sandbox`, `contextIsolation`, no `nodeIntegration`, no `webview` |
| Preload | Three calls: choose a folder, show a notification, reveal a path in Finder; each checked in the main process for the sender's origin |
| Navigation | Locked to the Studio's origin; `http` and `https` links open in the system browser; every other scheme is refused |
| New windows | The Studio's own pages and the blank window it fills afterwards; others as for navigation |
| Permissions | Writing the clipboard and full screen, for the Studio's origin; all else refused |
| CSP | Added by the shell to the Studio's pages: own origin only, the page's two inline scripts by hash, WebAssembly and blob workers for the splat viewer, no `eval` |
| Unload | A page that asks to stay (an upload is running) raises a question instead of silently blocking |

The CSP belongs in the service, which also serves browsers. Until it is there the shell adds it.

**The folder picker** returns any folder. ADR-0005 limits an import to named places, so a picked
folder outside them is refused. The picker is a shortcut within the places; adding a place from the
app is an [open question](#open-questions).

### macOS permissions

A child the app starts counts as the app's own for the system's privacy questions, so the prompts
carry the app's name. The bundle's `Info.plist` states why:

| Key | Covers |
|---|---|
| `NSDesktopFolderUsageDescription` | Importing from Desktop |
| `NSDocumentsFolderUsageDescription` | Importing from or keeping a catalog in Documents |
| `NSDownloadsFolderUsageDescription` | Importing from Downloads |
| `NSRemovableVolumesUsageDescription` | Cards and external disks |
| `NSNetworkVolumesUsageDescription` | Network mounts |
| `NSLocalNetworkUsageDescription` | Reaching a server or node on the LAN |

The Studio's one-step permissions question (`POST /import/permissions`) stays the place where the
person is asked. A server or node installed as a `launchd` service is not the app's child: it asks,
if at all, in its own name. Attribution, the local-network prompt and the firewall's question for
incoming connections are verified only on a signed build on real hardware.

### The menu bar and notices

The Studio has no route that lists running passes, so the shell asks for the projects and then for
each project's jobs, every 10 s. The menu bar shows the percentage of one pass or the number of
several. A pass seen running and then done or failed raises a system notification that opens the
project's jobs. A cancelled one raises none. The cost grows with the number of projects;
`GET /api/v1/activity` replaces the loop.

### The server and node on this machine

`recon server install` and `recon agent install` write services that run the Python that
installed them. A path inside an app bundle breaks when the app moves or updates, and an app opened
from Downloads runs from a temporary read-only path. The app therefore copies its bundled Python
and packages to `~/.local/share/recce-server` and `recce-agent`, where the install scripts put
them, and runs the install commands from there, after asking. An app update offers to update these
copies.

### Packaging

The bundle holds:

| Part | Source | Installed size |
|---|---|---|
| Electron 45.8.2 (arm64) | The npm package's download | 259 MB |
| CPython 3.12 | python-build-standalone, checked against its release's sums | 62 MB |
| Packages | The wheels `uv.lock` names, installed into `site-packages` | 580 MB |
| The `recon` wheel and the built UI | This repository | 5 MB |
| **Total** | | **about 0.9 GB** |

The download is about 0.33 GB: Electron 121 MB, Python 22 MB and the wheels 187 MB, before the
disk image's own compression. The sizes are those of the macOS arm64 files in `dist/agent/` and of
the installed Electron; compiled `.pyc` files are not counted. Open3D (136 MB), SciPy, OpenCV and
pycolmap are the largest; Open3D's viewer requirements (plotly, dash, IPython) come with it.

- `resolveRuntime` in the shell is the one place that names the interpreter; the packaged app
  points it into `Resources/`.
- `.pyc` files are compiled before signing and the child runs with
  `PYTHONDONTWRITEBYTECODE=1`: a file written into a signed bundle breaks its signature.
- **macOS 15 or later, Apple silicon only.** The locked OpenCV wheel requires macOS 15; Open3D,
  pycolmap and rawpy have no wheel for Intel Macs.
- **External tools are not bundled.** OpenMVS, OpenSplat, darktable and PyMeshLab stay the user's
  own installs, run as separate processes.
- **This is the first time the project distributes binaries.** The wheels carry libraries of their
  own (FFmpeg in OpenCV, libheif and libde265 in pi-heif, LibRaw in rawpy, and what pycolmap links
  statically). Their licence texts ship with the app, and their terms are audited before the first
  release. That audit is not done.
- **The node kit is not in the bundle.** The install builds the Studio serves to other machines
  are several times the app's size across platforms. The app fetches them on request, checked by
  their manifest, and points `RECCE_AGENT_DIST` and `RECCE_SERVER_DIST` at them.

### Signing and notarisation

The owner supplies:

- membership of the Apple Developer Program;
- a "Developer ID Application" certificate with its private key in the build Mac's keychain;
- an App Store Connect API key (the `.p8` file, key ID, issuer ID), stored once with
  `xcrun notarytool store-credentials`;
- the bundle identifier (proposed: `net.recce.studio`).

The build then:

1. signs every Mach-O file inside out (each `.so` and `.dylib`, `python3`, Electron's helpers,
   the app) with the hardened runtime and a secure timestamp;
2. gives Electron's processes `com.apple.security.cs.allow-jit`, and Python no entitlement unless
   a test shows one is needed;
3. submits with `xcrun notarytool submit --wait`, staples with `xcrun stapler staple`, and builds
   and notarises the disk image the same way;
4. checks with `codesign --verify --deep --strict` and `spctl --assess` on a second Mac.

No credential is in the repository.

### Updates

| Way | Dependency cost | Gives | Lacks |
|---|---|---|---|
| Electron's `autoUpdater` with a static JSON feed beside the releases | None | Download and install in place on a signed macOS app | On Windows it needs an installer format of its own, made by a further tool |
| `electron-updater` | One package and, in practice, `electron-builder` | Both systems, differential downloads | Two dependencies |
| A check that only says a newer version exists and opens its page | None | Works everywhere, unsigned too | The person installs by hand |

Proposed: the built-in `autoUpdater` on macOS, with the feed and the archives in the repository's
GitHub releases; the check-and-link way on Windows until Windows is more than a first pass. An
update is applied only when no import, upload or move runs, and the previous release stays
downloadable. Going back to it is safe only if the older version still reads the home and the
catalogs, which the release notes state.

### Windows, first pass

Known from the code and `uv.lock`; nothing has run on Windows.

| Area | State |
|---|---|
| Wheels | Every compiled dependency has a Windows x64 wheel. Open3D, pycolmap, lib3mf and pi-heif have none for Windows on ARM: x64 only |
| Start of the Studio | Fails: `recon/project/moves.py` imports `fcntl`, which Windows lacks, and the service imports it |
| Python | python-build-standalone has Windows builds; `scripts/dist_platforms.py` names none, and the layout differs (`python.exe` at the root) |
| Stopping | No SIGTERM: the shell closes the launcher's pipe instead |
| Child processes | A stage's process tree is not killed as a group |
| Server and node | No service file: `recon agent install` and `recon server install` refuse |
| Paths | `~/.local/share/...` and `~/.config/recce` work but are not the system's custom; keeping them keeps one set of data |
| Stages | OpenMVS runs only in Docker; its Windows use is untried |
| Signing | An unsigned installer meets SmartScreen; a code-signing certificate is a separate purchase |

The first pass is: the Studio starts, imports, previews and links to a server on another machine.
Server and node on Windows come after.

### The packager

| Option | Cost | Note |
|---|---|---|
| `@electron/packager` with a signing and disk-image script of our own | One dependency, which brings `@electron/osx-sign` and `@electron/notarize` | The script signs the Python tree explicitly; `hdiutil` makes the disk image |
| `electron-builder` | A large dependency tree | Signing, notarising, installers for both systems and updates, configured rather than written |
| Electron Forge | The most packages | A project layout and plugins around the packager |

Proposed: `@electron/packager`. The unusual part of this app is a signed Python tree, which each
option leaves to configuration or a script, so the smallest tool that exposes the steps serves
best. This is a new dependency and waits for the owner.

### What the service needs

None of these blocks the development shell.

| Change | Why |
|---|---|
| `GET /api/v1/activity` (the Studio's own token): running passes, imports, uploads and moves | One request for the menu bar; a question before quit or update |
| The CSP on the pages the service serves | It protects browsers too |
| `moves.py` without a top-level `fcntl` | The Studio starts on Windows |
| The UI: a "signed in by the app" state with no "Sign out", and calls to the preload | The placeholder is a stopgap for the first; the picker and Finder buttons need the second |

## Alternatives considered

- **The Studio stays a browser tab, with a launcher that opens it.** Rejected by the owner's
  decision: no permissions in the app's name, no menu-bar mark, no updates.
- **A native shell (SwiftUI with a web view).** Smaller, and a second shell to write for Windows.
  The owner approved Electron.
- **The window over the service's own TLS with its pin.** The shell can verify the pin, but the
  service serves TLS only on non-loopback addresses, so this needs a service change and guards
  nothing on loopback.
- **A new token for each run, passed by environment variable.** It signs out every browser and
  `recon studio` user of the home at each start.
- **The token on the command line (`--token`).** Every user of the machine can read it in the
  process list.
- **The token in the page's storage.** What the page can read, a script injected into it can take
  away.
- **A login link (`--login-links`).** It adds a route that needs no token, and ends with the token
  in the page's storage.
- **The app keeps a home of its own.** Two Studios with two catalog lists on one machine.
- **A frozen Python (PyInstaller).** A second packaging of what `make dist` already packages, and
  a new dependency.

## Trade-offs

- About 0.9 GB installed, most of it the reconstruction libraries.
- The shell adds headers and a placeholder that the service and UI do not know about.
- Attaching to a running Studio means the window can show a version other than the app's.

## Open questions

| Question | Recommendation |
|---|---|
| Which packager | `@electron/packager` with our own scripts |
| How updates arrive | Built-in `autoUpdater` on macOS; a notice and link on Windows |
| A `recon studio` already running | Attach to it and leave it running |
| Phones: on or off by default | Off; the first-run phone step turns it on |
| A port for phones | 8710 when free, then remembered; say so when it is taken |
| Folders outside the places | A route that adds a place, with the Studio's own token, from the native picker only; a new ADR over ADR-0005 |
| Server and node on this machine | Copy the bundled Python out, then run the install commands, after asking |
| The node kit | Fetched on request, not bundled |
| Quit while work runs | Ask, naming what is cut and what resumes |
| Intel Macs and macOS 14 | Not served |

## Closing evidence

A signed, notarised build installed by double-click on a Mac that has never held the repository
shows, with what was seen recorded:

1. Gatekeeper opens it without a warning.
2. The window is signed in, and the token is absent from the page's storage, the process list and
   the logs.
3. An import from Desktop, Downloads and a card asks in the app's name, once each.
4. A phone pairs and sends over the pinned certificate.
5. A full pass shows in the menu bar and raises a notice when it ends.
6. Quitting during an import, and killing the app outright, leave no Python process, and the next
   start takes the import up.
7. A server and a node switched on from the setup survive a restart of the Mac and an app update.
8. An update installs from the feed.
9. The same home serves the app and a `recon studio` of the previous release without loss.

For Windows: the Studio starts, imports a folder, builds a preview and completes a full pass on a
linked server.

## How this closes

An ADR for the process model, the shared home and the sign-in, once the signed build shows them;
an ADR for packaging and updates once the owner has chosen the packager. ADR-0005 is superseded
only if a place can be added from the app.

## Links

- [Electron security checklist](https://www.electronjs.org/docs/latest/tutorial/security)
- [Electron `autoUpdater`](https://www.electronjs.org/docs/latest/api/auto-updater)
- [python-build-standalone](https://github.com/astral-sh/python-build-standalone)
