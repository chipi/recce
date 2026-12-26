# Recce Studio, desktop shell

An Electron shell around the Studio's service, in development mode: it runs from a checkout and is
not packaged. The design is
[RFC-0023](../../docs/rfc/RFC-0023-studio-desktop-app.md).

## Run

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

## What it does

- Starts the service on a free loopback port, the same one as last time when it is free.
- Shows an error window with the service's last lines when it does not come up, such as when
  another Studio holds the home.
- Signs the window in: the page holds a placeholder, and the main process puts the token on the
  wire.
- Locks navigation to the Studio; web links go to the system browser.
- Keeps running in the menu bar when the window closes; shows a running pass there and raises a
  notice when one ends.
- Restarts a crashed service up to three times in five minutes.
- Stops the service on quit. If the shell is killed, the service sees its pipe close and stops.

`window.recceDesktop` offers `chooseFolder()`, `notify(title, body)` and `revealPath(path)`. The
Studio's pages do not call them yet.

## What it does not do

- No packaging, signing or updates.
- No attaching to a `recon studio` that already holds the home.
- No phones: the service listens on loopback only.
- No question before quitting while an import, upload or move runs.
- Nothing for Windows: `recon` does not start there yet.
