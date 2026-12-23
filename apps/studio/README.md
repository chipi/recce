# Recce Studio web UI

The Studio's web UI (module 4 of the first end-to-end slice, E2E-1; see
[the build plan](../../docs/wip/build-plan-e2e-2026-12-22.md)). It talks only to Contract 2, the Studio engine's HTTP
API, and Amendment 1 of the plan where that differs.

SvelteKit with TypeScript, `adapter-static` (a single-page app built to `build/`), three.js for the scene.
The engine serves `build/` and answers `/api/v1`; the app needs the fallback page `build/index.html` for any
path that is not a file, because project ids are runtime data.

## What it shows

The UI follows [RC-05](../../docs/photogrammetry/concept/RC-05-design-system.md) and the RC-M1 mock-up: its
tokens in a dark and a light theme (the sun or moon button; the choice stays in `localStorage` under
`recce.studio.theme`), IBM Plex bundled from `@fontsource`, Phosphor icons at the light weight with the fill
weight for a selected state. The licences ship in the build at `/licenses/`.

- **Top bar**: where you are (project, run, preview or full pass), the scale, frame and confirmation chips,
  the command palette (Ctrl K or Cmd K), the theme and the Studio token.
- **Projects** (`/`): the library as cards, newest first, and a card to create a project.
- **Pair a phone** (`/pairing`): calls `POST /pairing/start`, shows the six-digit code large with the time
  left and the Studio's addresses, each with a copy button.
- **Project view** (`/projects/{id}`): loads `GET /projects/{id}/preview`, then applies the event stream
  live, in the RC-05 frame:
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

**Token.** In E2E-1 the Studio window on loopback does not yet get its own token from the engine (that
comes in E2E-2). Until then the key button in the top bar takes a token pasted by hand, which the
app keeps in `localStorage` under `recce.studio.token`. Pair a phone, or ask the service for a token, to get one.

## Checks

```bash
npm run check   # svelte-kit sync and svelte-check
npm run build   # adapter-static into build/
```

There are no unit tests yet: the SvelteKit template brings none, and Playwright (approved in RC-04 section 8)
is not added.

## Notes

- Fonts: the UI asks for IBM Plex Sans and Mono and falls back to system fonts. The font files are not
  shipped; adding them is the owner's decision (RC-05 section 3).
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
