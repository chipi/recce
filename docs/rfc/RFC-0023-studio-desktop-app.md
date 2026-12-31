# RFC-0023: The Studio as a desktop app

> Status · Draft v0.5 · 2026-12-30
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
- The app is in `apps/desktop/`: a shell that runs from a checkout, and one command that builds its
  packages with their own Python, a `.dmg` on a Mac and a `.deb` and `.tar.gz` on Linux. The Mac
  build is signed ad hoc. No Developer ID certificate exists yet, so signing, notarisation and
  updates have not run.

## Decisions

| Date | Decision (the owner) |
|---|---|
| 2026-12-26 | The first build serves Apple silicon Macs on macOS 15 or newer. Windows is a later unsigned try. Intel Macs and macOS 14 are not served |
| 2026-12-26 | A Studio already running on the computer: the app refuses to start and says so, naming what runs and how to stop it. It does not attach |
| 2026-12-26 | Phones are off until switched on. The switch restarts the service on the network with TLS |
| 2026-12-26 | Quitting while local work runs asks, naming it: "Keep running in the menu bar" or "Stop and quit" |
| 2026-12-26 | The packager is `@electron/packager`, with signing and packaging scripts of our own |
| 2026-12-26 | Updates use Electron's `autoUpdater`, inert until a feed URL is configured |
| 2026-12-26 | The desktop app's tests are part of `make ui` and of CI's first job |
| 2026-12-26 | `GET /api/v1/activity`, for the Studio's own token, names all local work in every catalog. The quit question and the phone switch use it |
| 2026-12-26 | Switching phones on from the page asks in the app's own dialog first. Switching off does not ask |
| 2026-12-26 | Phones use the fixed port 8710. When it is taken the app says so and leaves phones off. The window keeps its own port |
| 2026-12-26 | Electron's debugging entry points are off in the packaged app: its fuses are set with `@electron/fuses`, a further dependency, and it refuses Chromium's remote-debugging switches |
| 2026-12-26 | The app has a new icon (`apps/desktop/assets/`) |

| 2026-12-30 | Mac and Linux packages use `hdiutil` and `dpkg-deb`; Windows waits for 0.3 |
| 2026-12-30 | CI builds and starts the packages on a release tag and by hand only, and publishes nothing |

v0.4 makes no new owner decision: it closes what a second review of the build found (the switch in
the menus, what the packaged app starts with, what leaves the window).

## Constraints

- Copyleft tools stay external programs, installed by the user
  ([LICENSING](../LICENSING.md)).
- The dependencies approved are Electron, `@electron/packager` and `@electron/fuses`.
- An import reads only from named places
  ([ADR-0005](../adr/ADR-0005-where-an-import-may-read.md)).
- A node downloads nothing from outside its Studio (the owner, 2026-12-24), but for the two
  programs of [ADR-0044](../adr/ADR-0044-two-programs-are-fetched-from-their-makers.md).

## Proposed approach *(proposed)*

### Process model

The Electron main process supervises one child, the Studio's service. The service supervises a
server and a node of its own when started with `--local-compute`
([ADR-0043](../adr/ADR-0043-the-studio-runs-its-own-server-and-node.md)). The app passes the flag.
With phones on the service has two listeners, each of which starts and ends the application, and
there is still one server and one node.

1. It takes a single-instance lock. A second start shows the first one's window.
2. It chooses the window's port: the one used last if free, else any free one. The port is part
   of the page's origin, so a new one at each start loses what the page stores. With phones on the
   service also listens on the network, on 8710 (see [the phones' port](#the-phones-port)).
3. It starts the service as a child, with no token on the command line.
4. It waits, at most 60 s, for the child's own line saying it listens on that port and then for
   `GET /api/v1/health`. Health alone proves nothing, since any program that holds the port
   answers it.
5. If the child does not come up, a window shows the reason and the service's last lines, with the
   token removed.
6. A child that ends by itself is started again, at most three times in five minutes.
7. On quit it sends SIGTERM and waits at most 100 s, then kills. The service's worst case is 76 s,
   the sum of the limits in `recon/service/stopping.py`: open requests 3 s, the supervisor's thread
   10 s, the node 15 s, the server 8 s, the coach 30 s and the imports 10 s. A test holds the
   shell's limit above it. A stop with nothing running takes about a second.

A child whose parent dies must not live on. The shell starts Python through a small launcher
(`apps/desktop/python/supervised.py`) that reads the pipe from its parent: the kernel closes the
pipe however the parent dies, and the launcher then stops the service as SIGTERM does, and ends it
outright after 86 s. The service's server, node and stage processes each watch a pipe of their own.
It does not reach a stage container.

**Running work at quit.** Before it quits, the app asks the service what runs
(`GET /api/v1/activity`) and, when something does, names it and offers "Keep running in the menu
bar" ("Keep running" on Linux; the default; the windows are hidden) and "Stop and quit". It says
that a pass running on this computer goes on from its finished steps next time, and an unfinished
download of a program where it stopped. An answer that does not come is asked about too. A download
of OpenMVS or Brush has no activity kind yet: it is named once the service tells of one.

| Kind | Read from, in every catalog |
|---|---|
| `import` | A project's import lock, and an import's thread until its runs are ended. A folder and a card come by the same route and are not told apart |
| `upload_intake` | The same, for a run that came by upload, and an upload whose finish is being answered |
| `upload_arriving` | A request with a photograph or video that is being received, and an upload that took a file in the last 120 s |
| `export` | An export request while it is answered |
| `archive_import` | The archive's request, and the catalog it goes into |
| `move`, `take_in` | The moves' own state: a running move, files being brought back, files being taken in |
| `check` | A check of a project's stored files |
| `full_pass_send` | A pass's thread whose server has no job yet |
| `local_pass` | A pass held by the server the Studio runs, while its node runs |

Each item carries `kind`, a `label` for a person, and `project` and `catalog` where they apply. A
service that answers 404 is older than the route, and the shell then reads what its other routes
tell.

A full pass its server holds is not cut: the Studio only follows it, and follows it again at the
next start. The service runs no full pass itself. A server or node installed on the same computer
is its own service and outlives the app; the ones the Studio runs stop with it, and a pass on them
goes on at the next start. Not counted, since the next start does it again or it is
brief: an open capture run with no photograph on its way, the preview's and the phone copies'
processing, and the fetching of a finished pass's results. Keeping the computer from sleeping while
work runs is not built.

The question is asked after Electron's `before-quit` has returned: a quit asked for from inside it,
as when the service was restarting and there was nothing to ask, closed the windows and left the
app running.

**Closing the window** leaves the app and the service running, with its mark in the menu bar, so
phones keep sending and a finished pass is still told. Quit is in that menu and in the app menu.

### One set of data

The app uses the same home as `recon studio` (`$RECCE_STUDIO_HOME`, else
`~/.local/share/recce/studio`) and therefore the same catalogs, pairings, certificate, workflows,
linked servers and token. It never copies or forks them. What the app's person chooses (phones, the
update feed) is in `desktop.json` in that home; the port and the window are in Electron's user-data
folder.

When a Studio already holds the home, the app does not start a second one and does not attach. It
tries for 25 s first, since a shell that was killed leaves its service up to 20 s to stop, and only
then shows its error window: a Studio is already running, its process and port as the home's lock
tells them, that it may be the app's own service still stopping, and how to stop a `recon studio`.
A phones' port held by that leftover is asked about again once the home is free.

An app and a checkout can be different versions. Whether every catalog change is refused cleanly
by an older Studio is not checked, and is part of the closing evidence.

### Trust and sign-in

The window loads `http://127.0.0.1:<port>`. Loopback traffic does not leave the machine, and the
service serves it this way already. Phones reach the same process over TLS on the LAN addresses,
with the same pin, when the person turns "Use the iPhone app with this Studio" on; the app then
starts the child with `--host 0.0.0.0`, and the window stays on loopback. It is off until switched
on.

**The switch** is "Let phones reach this Studio", ticked while the network is served, in the menu
bar's menu and in the app menu, with the reason beside it when the network cannot be served. The
Studio's Pair page shows it as a button where it says that no phone can reach this Studio, when the
page runs in the app. Both take the same path. The page calls it through the preload:
`window.recceDesktop.phones()` reads it and `phones(true)` or `phones(false)` sets it, each
answering `{on, listening, problem}`. Switching on first shows the app's own dialog, "Other devices
on your network will be able to reach this Studio", with Cancel as the default: a script in the
page can ask, and only the person can agree. Declined, nothing changes and `problem` says so. A
change restarts the service. It is refused, with the reason, while work runs. When the network
cannot be served, the setting stays as it was; at a start, and at a restart after a crash, the
Studio comes up on loopback, keeps the choice and says why.

<a id="the-phones-port"></a>**The phones' port** is 8710, so that a paired phone finds the Studio
again. With phones on the shell starts `recon studio` with `--host 0.0.0.0`, `--port` the window's
port and `--network-port 8710`: plain HTTP for the window on loopback, TLS for phones on the
network, and pair codes carry 8710. The window's origin is the same with phones on and off. With
phones off it passes neither option. Before it switches on, and at a start with phones on, the
shell connects to 8710 on each outward IPv4 address; when something answers, it says that another
program is using port 8710 and leaves phones off. When the service itself refuses to serve the
network, the shell shows the service's sentence. At a start the choice is kept.

The window is signed in without the token entering the page:

- The main process reads the token from the home (`token`, mode 0600) once the service is up.
- The preload stores a fixed placeholder where the page keeps its token.
- The main process replaces `Bearer <placeholder>` with the real token on requests to the
  Studio's own origin under `/api/`, in a session only the Studio's windows use. A request without
  the placeholder is left as it is.

The token is never in an address, on a command line or in the page's storage. A script injected
into the page can still call the API while the window is open, as it can in a browser; it cannot
carry the token away. This works with the service unchanged. The UI's "Sign out" means nothing in
the app and is hidden there.

### The window

| Measure | Setting |
|---|---|
| Renderer | `sandbox`, `contextIsolation`, no `nodeIntegration`, no `webview` |
| Preload | One call, read or set the phone switch, and the report of a person's click on a link that leads elsewhere; both checked in the main process for the sender's origin |
| Navigation | Locked to the Studio's origin: a navigation or a new window elsewhere is refused and opens nothing |
| Links elsewhere | The system browser, for `http` and `https`, on a person's own click on a link |
| New windows | The Studio's own pages and the blank window it fills afterwards |
| Permissions | Writing the clipboard and full screen, for the Studio's origin; all else refused |
| CSP | Added by the shell to the Studio's pages: own origin only, the page's two inline scripts by hash, WebAssembly and blob workers for the splat viewer, no `eval` |
| Unload | A page that asks to stay (an upload is running) raises a question instead of silently blocking |

The CSP belongs in the service, which also serves browsers. Until it is there the shell adds it.

Electron 45 does not say whether a person asked for a navigation or a new window:
`will-navigate` and the window-open handler give no user gesture. So neither opens the browser. The
preload, which runs apart from the page, listens for a click that the browser marks as trusted on an
`<a>` leading elsewhere; a script's click is not trusted. A script in the page can still change
where a link leads before the person clicks it. `window.open` of an outside address from a button
does nothing in the app; the Studio's pages use links for those.

The bridge has no folder picker, notification or "show in Finder": no page called them. A picker
returns with the [places question](#open-questions), limited to them.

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
incoming connections can be checked only on a signed build on real hardware.

### The menu bar and notices

The Studio has no route that lists running passes, so the shell asks for the projects and then for
each project's jobs, every 10 s. The menu bar shows the percentage of one pass or the number of
several. A pass seen running and then done or failed raises a system notification that opens the
project's jobs. A cancelled one raises none. The cost grows with the number of projects, and
`/activity` does not replace the loop: it gives no progress and no passes a server holds.

### The server and node on this machine

The Studio's service runs them as its own children and links them without a pairing step; nothing
is copied out of the app and no service file is written
([ADR-0043](../adr/ADR-0043-the-studio-runs-its-own-server-and-node.md)). A node or server
installed on the computer is left alone.

### Packaging

`npm run package` (`apps/desktop/scripts/package.mjs`) builds the packages of the system it runs on
into `dist/desktop/`. The engine is made the way `make dist` makes a node's:
`scripts/dist_platforms.py` fetches the Python and the wheels and checks them against the release's
sums and `uv.lock`, and they are installed into that Python. `@electron/packager` makes the app.

| | Mac | Linux |
|---|---|---|
| Built on | Apple silicon | x86-64, with `dpkg-deb` |
| Written | `Recce Studio.app` (`net.recce.studio`), `.dmg` (`hdiutil`) | `.deb` (`dpkg-deb`), `.tar.gz` |
| Oldest system | macOS 15 (`LSMinimumSystemVersion`; packaging fails on a wheel that needs newer) | Ubuntu 24.04: the downloaded OpenMVS needs glibc 2.38 |

- `resolveRuntime` in the shell is the one place that names the interpreter: `engine` in the
  packaged app's resources, the repository's `.venv` otherwise.
- `.pyc` files are compiled at packaging and nothing writes more: a file written into a signed
  bundle breaks its signature. The packaged interpreter runs isolated (`-I`), and so does every
  Python it starts, stages included, so a Python package of the person's own is never imported.
- **The version** is `pyproject.toml`'s for Python and `apps/desktop/package.json`'s for Electron;
  the build fails when they differ.
- **External tools are not bundled.** OpenMVS and Brush are fetched by the person's click
  ([ADR-0044](../adr/ADR-0044-two-programs-are-fetched-from-their-makers.md)). On a Mac the packaged
  app gives its service the system's `PATH`; on Linux it keeps the person's.
- **This is the first time the project distributes binaries.** The build writes what it carries and
  on what terms to `licenses/` in the app ([LICENSING](../LICENSING.md#bundled-with-the-desktop-app)),
  which names one open matter: GPL code that appears to be inside pycolmap's wheel.
- **The node kit is not in the bundle.** The install builds the Studio serves to other machines
  are several times the app's size across platforms. Fetching them on request is not built.

**The `.deb`** installs into `/opt/recce-studio`, with a menu entry, icons, `/usr/bin/recce-studio`
and the libraries it needs as dependencies. Chromium's sandbox stays on: `chrome-sandbox` is root's
and set-user-id, and where `/etc/apparmor.d/abi/4.0` exists (Ubuntu 24.04) the package installs a
profile that lets this one program make user namespaces, as Ubuntu restricts them otherwise. Files
of the package belong to root; an update or a removal touches nothing in a home folder. The
`.tar.gz` is for other distributions, unsupported, with a script that sets up the sandbox.

**Size** (2026-12-31, version 0.1.0):

| | Installed | Download |
|---|---|---|
| Mac | 1.1 GB | `.dmg` 0.44 GB |
| Linux | 1.6 GB | `.deb` 0.36 GB, `.tar.gz` 0.54 GB |

On a Mac the Python packages are 0.74 GB of it: Open3D, SciPy, OpenCV, Plotly, pycolmap and Dash are
the largest; Electron is 0.25 GB. What could go without harm, none of it removed yet: the packages'
own test folders (60 MB), `pip` and `setuptools` (20 MB), `idlelib`. Plotly, Dash and IPython serve
Open3D's viewers, which Recce never shows, but `import open3d` imports them.

**Tried** (2026-12-31): the Mac app as built and as rehearsed under the hardened runtime, and the
Linux packages installed in a clean Ubuntu 24.04 container, each made a full pass on its own server
and node and left no process; a removal of the `.deb` left the person's files. Not tried: a Mac
other than the builder, and an Ubuntu kernel with its limit on user namespaces in force (a container
has its host's).

### What another program cannot make the app do

The system's privacy grants belong to the app, so another program that can start it must not be able
to run code as it.

**Fuses.** `package.mjs` flips these before it signs:

| Fuse | Set |
|---|---|
| `RunAsNode`, `EnableNodeOptionsEnvironmentVariable`, `EnableNodeCliInspectArguments` | Off |
| `OnlyLoadAppFromAsar`, `EnableEmbeddedAsarIntegrityValidation` | On. The packager writes the archive's digest into `Info.plist`, and an archive that differs does not start |
| `EnableCookieEncryption` | On |
| `GrantFileProtocolExtraPrivileges` | Off. The app loads no `file:` page: the Studio comes over `http`, the error window is a `data:` address |

**The command line.** No fuse covers Chromium's switches. Some run a program of the caller's as the
app's own child (`--gpu-launcher`, seen to do so on the build before this check), others drop the
sandbox or open the window to a debugger. The packaged app takes no argument at all but the
`-psn_` number older macOS launches add: with any other, or with `ELECTRON_DISABLE_SANDBOX` set, it
writes a line to stderr and ends with code 1 before a window or the service exists. The check is the
first thing `main.mjs` does and ends the process outright, before Chromium starts its GPU process or
opens a debugging port. It is the main process's alone; Chromium starts its helpers with switches of
its own. A run from a checkout takes any switch.

**The environment.** The service finds tools by `PATH`, so a `PATH` of the caller's would run the
caller's `tailscale` as the app: the packaged app's service gets the system's `PATH` and no `DYLD_`
variable. `DYLD_INSERT_LIBRARIES` loads a library into the app's own processes on the ad hoc build,
which nothing inside the app can prevent; under the hardened runtime, which the signed build has,
it loads none (seen on an ad hoc copy with that runtime). No file of switches beside the app is read
on macOS: the framework names none.

**What is packed.** `app.asar` takes `main.mjs`, `preload.cjs`, `lib/*.mjs`, the icons the app loads
and `package.json`, by name, so that a key or an `.env` lying in `apps/desktop` stays out.

**The keychain.** With cookie encryption on, the app keeps a key in the person's login keychain,
although it stores no cookie. Under a `HOME` that has no keychain, as a test's throwaway one, macOS
raises a dialog and the app does not quit until it is answered.

### Signing and notarisation

The owner supplies:

- membership of the Apple Developer Program;
- a "Developer ID Application" certificate with its private key in the build Mac's keychain;
- an App Store Connect API key (the `.p8` file, key ID, issuer ID).

`apps/desktop/scripts/sign.mjs` reads `RECCE_SIGN_IDENTITY`, `RECCE_NOTARY_KEY`,
`RECCE_NOTARY_KEY_ID` and `RECCE_NOTARY_ISSUER`, and signs nothing when one is absent. It:

1. signs every Mach-O file inside out with `@electron/osx-sign`, with the hardened runtime and a
   secure timestamp;
2. gives Electron's processes `com.apple.security.cs.allow-jit`, and Python no entitlement unless
   a test shows one is needed;
3. notarises and staples with `@electron/notarize`, checks with `codesign --verify --deep --strict`
   and `spctl --assess`, and writes the zip an update feed points at.

It then builds the `.dmg` from the stapled app, signs it, notarises it and staples it.

No credential is in the repository. There is no certificate, so notarisation has not run.
`RECCE_SIGN_IDENTITY=-` rehearses the signing ad hoc under the hardened runtime with these
entitlements and library validation off; a rehearsed app makes a full pass on its own server and
node.

### Updates

| Way | Dependency cost | Gives | Lacks |
|---|---|---|---|
| Electron's `autoUpdater` with a static JSON feed beside the releases | None | Download and install in place on a signed macOS app | On Windows it needs an installer format of its own, made by a further tool |
| `electron-updater` | One package and, in practice, `electron-builder` | Both systems, differential downloads | Two dependencies |
| A check that only says a newer version exists and opens its page | None | Works everywhere, unsigned too | The person installs by hand |

The packaged app uses the built-in `autoUpdater` when `updateFeed` in `desktop.json` is an `https`
address, and does nothing otherwise. A downloaded update is applied when the app next quits and
starts, so the question about running work guards it too. The feed needs:

- a JSON file at a fixed `https` address, in Squirrel.Mac's static form:

  ```json
  {
    "currentRelease": "1.2.0",
    "releases": [
      {
        "version": "1.2.0",
        "updateTo": {
          "version": "1.2.0",
          "name": "1.2.0",
          "notes": "What changed, and whether an older version still reads the data",
          "pub_date": "2026-01-01T00:00:00Z",
          "url": "https://.../Recce-Studio-1.2.0-arm64.zip"
        }
      }
    ]
  }
  ```

- the zip `sign.mjs` writes, signed by the same Developer ID as the app it replaces: an unsigned
  app cannot update itself;
- a version in `apps/desktop/package.json` that rises with each release (it is `0.1.0` at version 1);
- a release build that sets the address, since no person types it. That is not built.

The previous release stays downloadable. Going back to it is safe only if the older version still
reads the home and the catalogs.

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
| `@electron/packager` with scripts of our own | One dependency, which brings `@electron/osx-sign` and `@electron/notarize` | The scripts place and sign the Python tree explicitly |
| `electron-builder` | A large dependency tree | Signing, notarising, installers for both systems and updates, configured rather than written |
| Electron Forge | The most packages | A project layout and plugins around the packager |

The owner approved `@electron/packager` (2026-12-26). The unusual part of this app is a signed
Python tree, which each option leaves to configuration or a script, so the smallest tool that
exposes the steps serves best.

### What the service needs

| Change | Why |
|---|---|
| The running passes and their progress, in one answer | The menu bar asks each project in turn |
| The CSP on the pages the service serves | It protects browsers too |
| `moves.py` without a top-level `fcntl` | The Studio starts on Windows |
| The UI: a "signed in by the app" state in place of the placeholder | The placeholder is a stopgap |

## Alternatives considered

- **Attaching to a `recon studio` that holds the home.** The window would show a version other
  than the app's, over a service the app does not stop. The owner chose refusal (2026-12-26).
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

- About 1.0 GB installed, most of it the reconstruction libraries.
- The shell adds headers and a placeholder that the service and UI do not know about.
- A person who runs `recon studio` stops it before the app starts.
- Any script in the Studio's page can turn the phone switch, as it can call the API.

## Open questions

| Question | Recommendation |
|---|---|
| Folders outside the places | A route that adds a place, with the Studio's own token, from the native picker only; a new ADR over ADR-0005 |
| Server and node on this machine | Decided: the Studio runs them as its children ([ADR-0043](../adr/ADR-0043-the-studio-runs-its-own-server-and-node.md)) |
| The node kit | Fetched on request, not bundled |
| Where the update feed and archives live | The repository's GitHub releases |
| Cookie encryption, which puts a key in the keychain for cookies the app does not store | Off |
| A certificate of the person's own for phones (`--tls-cert`, `--tls-key`, `--public-name` of `recon studio`) | The app does not offer it yet. It needs three values in `desktop.json` (the certificate chain's path, the key's path and the public name), passed to the service only when phones are on |

## Closing evidence

A signed, notarised build installed by double-click on a Mac that has never held the repository
shows, with what was seen recorded:

1. Gatekeeper opens it without a warning.
2. The window is signed in, and the token is absent from the page's storage, the process list and
   the logs.
3. An import from Desktop, Downloads and a card asks in the app's name, once each.
4. Phones switched on, a phone pairs and sends over the pinned certificate.
5. A full pass shows in the menu bar and raises a notice when it ends.
6. Quitting during an import, and killing the app outright, leave no Python process, and the next
   start takes the import up.
7. A server and a node the Studio runs start with the app after a restart of the Mac and an app
   update, and a pass goes on.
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
