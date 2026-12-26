# Recce Studio web UI

The Studio's web UI (module 4 of the first end-to-end slice, E2E-1; see
[the technical architecture reference](../../docs/adr/RC-TA.md)). It talks only to the Studio engine's HTTP
API (RC-TA, "Contract 2").

SvelteKit with TypeScript, `adapter-static` (a single-page app built to `build/`), three.js for the scene.
The engine serves `build/` and answers `/api/v1`; the app needs the fallback page `build/index.html` for any
path that is not a file, because project ids are runtime data.

## What it shows

The UI follows [RC-05](../../docs/photogrammetry/concept/RC-05-design-system.md) and the RC-M1 mock-up: its
tokens in a dark and a light theme (the sun or moon button; the choice stays in `localStorage` under
`recce.studio.theme`), IBM Plex bundled from `@fontsource`, Phosphor icons at the light weight with the fill
weight for a selected state. The licences ship in the build at `/licenses/`.

- **Top bar**: where you are, a project's pages as tabs (Live, Report, Jobs, Shares, Import), the state
  chips, the command palette (Ctrl K or Cmd K), the theme and sign-in. A 401 from the Studio
  opens sign-in.
- **Projects** (`/`): the library as cards with each project's latest photograph, newest first, and a card
  to create a project.
- **Pair a phone** (`/pairing`): calls `POST /pairing/start`, shows a QR code (`GET /pairing/qr`, the
  `recce://pair` URL the app scans) with the six-digit code beside it and the time left, the Studio's
  addresses, each with a copy button, and the certificate pin when the engine serves TLS. Below it,
  [which address the phone uses](#which-address-the-phone-uses).
- **Live** (`/projects/{id}`): subscribes to the event stream, then loads `GET /projects/{id}/preview`
  and the gaps, and applies the stream from there, in the RC-05 frame:
  - the outliner: layers to show or hide (surface or full-pass mesh, photographs, gap pins, matched points),
    runs, counts and the two latencies per photograph;
  - the scene: the surface, the walk as photo markers, the latest and the picked camera hung as their
    photographs with fading corner rays, numbered gap pins, a caption, a legend and a scale bar in metres
    when the scale is metric;
  - the inspector: the picked photograph, the gap list as shot cards (Stand: the nearest photograph taken;
    Shoot; Why; Seen: the coverage ring), closed gaps struck through, the full pass, share, the datasheet;
  - the timeline: every photograph in the order it arrived; play or drag the cursor to see the walk up to a
    photograph, Live to follow the capture again;
  - the status bar: the connection to the engine and the latest numbers.
  Below 1,280 px wide the outliner and inspector are drawers; below 760 px they are sheets from the bottom.
  Keys: F fits the view, G goes to the next gap, Esc clears.
- **Report** (`/projects/{id}/report`): the datasheet's readable side, the readiness stamps
  (`src/lib/readiness.ts`, each a rule with its requirement), the gaps as what to shoot next, the history.
- **Jobs** (`/projects/{id}/jobs`): every full pass with the Recce server's stages, and a new one.
- **Shares** (`/projects/{id}/shares`): a small form makes a link, open to anyone with it or behind a
  password (8 to 256 characters, never stored by the Studio), that works for a day, a week, a month or
  with no end. The live and removed links show who can open each, when it expires and how often the
  gateway served its page (views; "Unknown" when the Recce server does not say). Copy, or remove after
  a second click. The Live page's quick share stays open to anyone with the link.
- **Import** (`/projects/{id}/import`): a folder on the engine's computer, typed or picked from the
  camera cards and volumes the engine finds, becomes one run for each capture session (a gap over
  30 minutes in EXIF time starts a run; undated photographs form their own). The page shows each
  run, the duplicates left out and the unreadable files. Each photograph is calibrated from its
  EXIF focal length and placed by the images; one without a focal length is held, and stays in
  "Not placed" after a reload.
- **Settings** (`/settings`): theme, reduced motion (`data-motion`), sign-in and the Recce server
  address. Everything stays in this browser.

## Which address the phone uses

The iPhone only trusts the Studio's own certificate on a home network or over Tailscale. With that
certificate it takes an IP address of the home network, a `.local` name, or a Tailscale address or
`*.ts.net` name, and refuses any other DNS name and a public IP address; [a certificate of your
own](#a-certificate-of-your-own) lifts that for its name. No IPv6 address has been tried on an iPhone, Tailscale's included
(`fd7a:115c:a1e0::/48`): the page says so, lists such an address after those known to work and never
recommends it. The app always refuses plain HTTP
(`--no-tls`), and cannot reach a Studio that listens on this computer only. Phones talk to the Studio, never to the Recce server or its render nodes.

The **Pair a phone** page shows the address to use and marks the others (`GET /pairing/addresses`;
`src/lib/PhoneAddresses.svelte`). Render nodes and Settings link to it. The classes and the reason
are in [the technical architecture
reference](../../docs/adr/RC-TA.md#which-addresses-a-phone-can-reach-a-studio-at).

## A certificate of your own

With a certificate from a public authority for a domain you control, a phone can reach the Studio
by that name. These steps are not tried against Let's Encrypt or on a phone yet.

1. **Get the certificate with an ECDSA P-256 key, and keep the key on renewal** (`--reuse-key`).
   The phone remembers the key, so another key means pairing every phone again. certbot proves you
   control the domain in one of two ways:
   - **DNS challenge:** you add a TXT record at your DNS provider. It opens no port. It needs no
     root when certbot keeps its files in your own folder:

     ```sh
     certbot certonly --manual --preferred-challenges dns -d studio.example.org \
       --key-type ecdsa --elliptic-curve secp256r1 --reuse-key \
       --config-dir ~/certbot --work-dir ~/certbot/work --logs-dir ~/certbot/logs
     ```

     A manual challenge is repeated by hand at each renewal. certbot has plugins and hooks that
     answer it for some providers; see its documentation.
   - **HTTP challenge:** certbot answers on port 80 of the name (`certbot certonly --standalone`,
     with the same key options), so port 80 must reach this computer from the internet. This
     usually runs as root and leaves a key only root can read: copy `fullchain.pem` and
     `privkey.pem` after each renewal (a certbot `--deploy-hook`) to a folder of the user who runs
     the Studio, with the key at mode 600.
2. **Start the Studio** with all three options. `name:port` is for when the port phones connect to
   from outside is not the Studio's.

   ```sh
   recon studio --host 0.0.0.0 \
     --tls-cert ~/certbot/live/studio.example.org/fullchain.pem \
     --tls-key ~/certbot/live/studio.example.org/privkey.pem \
     --public-name studio.example.org
   ```

   The pair code tries the home addresses before the public name, so a phone at home does not wait
   for that name; **Pair a phone** says which address to use away from home.

3. **Pair each phone again, once.** The key changed from the Studio's own to yours. After that, a
   renewal with the same key needs nothing: the Studio reads the new file at the next connection.
   It does not take a file with another key; restart it for that, and pair again.

The Studio warns within 21 days of expiry, at start and on **Pair a phone**.

**Reaching it from the internet is your own network's setup**: a DNS record for the name, and a
router or tunnel that brings the port to this computer. The Studio does none of it. An exposed
Studio is reachable by anyone who finds it. In front of your projects stand the Studio's bearer
tokens and pairing: every API route needs a token except `GET /health`, `POST /pair` and, where
sign-in links are on, `POST /login`, and a download link the Studio made carries a ticket instead.
A pairing code has six digits, works once and expires after five minutes; an address that sends
five wrong codes waits a minute. The web UI, the API's description and the node installer under
`/install/` answer without a token. Treat opening the port as a decision, not a default.

## How the code is laid out

- `src/lib/api.ts`: the engine's API and types, the event stream over `fetch` with a silence watchdog;
  `sse.ts` parses its frames.
- `src/lib/reducer.ts`: the project state as pure functions of the snapshot and the events. An event at or
  below the snapshot's `seq` is skipped, so a reconnect never applies one twice.
- `src/lib/project.svelte.ts`: `ProjectStore`, one per open project: it owns the stream, buffers events
  while it loads, and catches up from the snapshot after every reconnect.
- `src/lib/scene.ts`: the three.js scene. Each setter takes the whole current value and works out what
  changed; what it removes it disposes. Its colours come from the theme's tokens (`frame.svelte.ts`,
  `sceneTheme()`).
- `src/lib/live/`: the live page's panels; `src/lib/ui/`: the parts every page shares (page, panel,
  banner, empty state, stamp).
- `src/routes/projects/[id]/+layout.svelte` keys the project's pages on its id, so opening another
  project starts afresh.

## Run against the mock

The mock replays a synthetic scan (36 photographs in two runs, two held, three gaps, one closed by the second
run) as server-sent events. It needs no Python and no packages beyond Node.

```bash
cd apps/studio
npm install
npm run mock                 # API on http://127.0.0.1:8787/api/v1
npm run dev                  # the UI on http://localhost:5173, /api proxied to the mock
```

Open `http://localhost:5173`, choose the key button, paste any non-empty token (the mock accepts one), and open
the "Demo room" project: the scan starts when the project view first loads it. `MOCK_INTERVAL_MS` sets the
time between photographs (default 700), `MOCK_PHOTOS` the count, `MOCK_RUNS=1` sends one run instead of two.
After `npm run build`, the mock also serves `build/` at `http://127.0.0.1:8787/`, as the engine will.
In mock mode the outliner says that VGA frames understate HEIC cost, and the latencies are invented.

## Run against a real Studio service

```bash
npm run dev                                          # same origin /api is proxied to STUDIO_PROXY
STUDIO_PROXY=http://127.0.0.1:8765 npm run dev       # the service's address
```

Or point the build at another origin: `VITE_API_BASE=http://127.0.0.1:8765/api/v1 npm run build`.
`VITE_API_BASE` defaults to `/api/v1` on the same origin. A cross-origin API must allow the
`Authorization` header (CORS).

**Signing in.** The key button takes the token `recon studio` prints (kept in the file `token` in the
Studio's home), and the app keeps it in `localStorage` under `recce.studio.token`. With sign-in
links on, the Studio prints a one-time link instead of the token, opens it when it opens the browser,
and `recon studio --login-link` makes another; the link's code is in the address's fragment and is
exchanged for the token. Links are on by default when the Studio serves its pages (`--ui`) and opens
them in this computer's browser, and off for a service and with `--no-open`; `--login-links` and
`--no-login-links` set them either way.

## Checks

```bash
npm run check   # svelte-kit sync and svelte-check
npm test        # node --test on tests/: the stream parser, the reducer, the numbers, the readiness rules
npm run build   # adapter-static into build/
```

`make check` at the repository root runs the first two as `make ui`, and CI runs it too. The tests are
plain `.ts` files that Node runs directly (Node strips the types), so they need no test package; write
no TypeScript-only syntax in `src/lib` modules they import (enums, parameter properties), and import with
the `.ts` extension. Playwright (approved in RC-04 section 8) is not added, so no test drives a browser.

## Notes

- Fonts: IBM Plex Sans, Mono and Serif are bundled through `@fontsource` (owner, 2026-12-23; RC-05
  section 3), with system fonts as the fallback.
- The event stream is read with `fetch`, not `EventSource`, because `EventSource` cannot send the bearer header.
  The view subscribes before it loads the snapshot and skips cameras the snapshot already holds.
- Assumed field names the contracts leave open: see "Assumptions" below.

## Assumptions about the contract

- `photo_registered.latency_ms` and `gaps_updated.latency_ms` are numbers, in milliseconds, per photograph;
  `gaps_updated.photo_id` is optional.
- A gap's finding run is `found_in_run` (or `run_id`); a closed gap has `status.state: "closed"` and
  `status.closed_by_run`.
- A camera's `intrinsics` hold `fx`, `fy`, `cx`, `cy`, `width`, `height`.
- The mesh path comes from `GET .../jobs/{id}` `result.mesh`, else the datasheet's `products` entry of kind
  `mesh`, else `products/mesh.glb`, fetched with the bearer header through `GET .../files/{path}`.
- The datasheet panel prints any `datasheet.json` as key and value rows, and the scale statement as a sentence.
