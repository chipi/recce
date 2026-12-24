# RC-IA: Information architecture

> Status · v0.2 · 2026-12-24
> Mode · Reference: read by linking into a section, never end to end
> Sources · [RC-05 Design System](../photogrammetry/concept/RC-05-design-system.md) ·
> [RC-02 Project Concept](../photogrammetry/concept/RC-02-project-concept.md) · `apps/studio/src/routes/`
> Anchors · §surfaces/X · §topbar-patterns/X · §shared-tokens · §controls · §navigation · §url-structure

RC-IA holds what a UX spec points at: which surfaces exist, how a person moves between them, the
persistent frame and the tokens every surface shares. A UXS names the surface it specifies and the
tokens it inherits and links here. The Studio's routes are the source for what is built; RC-05
holds the visual language this page indexes.

## Overview

Recce has three kinds of surface: the Studio's pages (one web application, packaged on the desktop
and served by the Recce server to the web), the capture app on the phone, and a share's viewer.
The Studio's pages share one frame (RC-05 §5). The capture app follows Apple's controls and uses
Recce's meanings (RC-05 §9). The viewer is one fixed page with the model and the "About this
model" card.

## Surfaces

| Anchor | Surface | Route or place | Status |
|---|---|---|---|
| §surfaces/library | Library | `/` | Built |
| §surfaces/pairing | Pair a phone | `/pairing` | Built (code and address; QR planned) |
| §surfaces/live | Live view | `/projects/{id}` | Built |
| §surfaces/report | Report | `/projects/{id}/report` | Built, partial |
| §surfaces/jobs | Jobs | `/projects/{id}/jobs` | Built |
| §surfaces/shares | Shares | `/projects/{id}/shares` | Built: anonymous or protected, expiry, views |
| §surfaces/import | Import | `/projects/{id}/import` | Built: folder, card or volume |
| §surfaces/settings | Settings | `/settings` | Built |
| §surfaces/phone-capture | The phone app: pair, projects, capture, settings | `apps/ios/` | Built |
| §surfaces/share-viewer | A share's viewer | `/s/{share_id}/` on the gateway | Built |
| §surfaces/compare, learn, presentation, underwater | Compare (RC-M4), Learn (RC-M5), Presentation (RC-M6), Underwater (RC-M7) | Mock-ups only | Not built |
| §surfaces/station | A robot operator's station | none | Planned |

## Topbar patterns

The top bar is contextual, not a global menu of surfaces (RC-05 §5).

| Anchor | Pattern | Holds |
|---|---|---|
| §topbar-patterns/project | Inside a project | Where you are (the project), its pages as tabs (Live, Report, Jobs, Shares, Import), the state chips (run, preview or full pass, scale), the command palette, the theme, the Studio token |
| §topbar-patterns/library | In the library and settings | The location, the command palette, the theme, the Studio token |

A 401 from the engine opens the token prompt on any page.

## Navigation

- From the library a person opens a project, creates one, or opens pairing or settings.
- Inside a project the tabs move between pages; the scene's selection and the timeline's cursor
  belong to the Live page and reset elsewhere.
- Every action on a page is a verb in the command palette (Cmd+K or Ctrl+K). The palette lists the
  view, gap, full-pass and share verbs today; the CLI and MCP verbs are planned (RC-05 §5).
- Breadcrumbs drill in without losing place.

## URL structure

| Path | Surface |
|---|---|
| `/` | Library |
| `/pairing` | Pair a phone |
| `/settings` | Settings |
| `/projects/{id}` | Live view |
| `/projects/{id}/report`, `/jobs`, `/shares`, `/import` | A project's other pages |

The app is a single-page build with a fallback page, because project ids are runtime data. The API
sits beside it at `/api/v1` ([RC-TA](../adr/RC-TA.md#contracts)).

## Shell regions

The persistent frame, from top to bottom (RC-05 §5): the top bar (48 px); the outliner (264 px),
the scene and the inspector (300 px; 392 px wide when open); the timeline (176 px); the status bar
(28 px). Below 1,280 px the outliner and inspector open as drawers over the scene; below 760 px
they are sheets from the bottom.

## Shared tokens

The tokens every surface inherits, by name. Values live in RC-05 and in
`apps/studio/src/app.css`; a UXS never restates them.

| Group | Tokens | Defined in |
|---|---|---|
| Surfaces and text | `--bg-app`, `--bg-panel`, `--bg-raised`, `--bg-field`, `--bg-hover`, `--border`, `--border-strong`, `--text`, `--text-dim`, `--text-faint` | RC-05 §2.1 |
| Supporting | `--accent-soft`, `--on-fill`, `--on-photo`, `--bg-label`, `--scrim`, `--grid-line`, `--shadow-pop` | RC-05 §2.1 |
| Meaning | fill and ink pairs: accent, new, truth, warn, error, measured, inferred, not seen, pass, fail, undecided, AI | RC-05 §2.2 |
| Ramps | coverage and confidence ramps | RC-05 §2.3 and §2.4 |
| Type | `--fs-xs` to `--fs-2xl`, `--fs-read-md` to `--fs-read-xl`; IBM Plex Sans, Mono and Serif | RC-05 §3 |
| Space and shape | `--sp-1` to `--sp-8`, `--r-1` to `--r-3`, `--r-pill`, `--dur-fast`, `--dur`, `--ease` | RC-05 §4 |

A token that a second surface would want a different value for is per-UXS; one that no surface
would is here (the test for where a token belongs).

## Controls

Rules every surface follows for its controls (owner, 2026-12-24). The components live in
`apps/studio/src/lib/ui/`.

| Need | Control | Rule |
|---|---|---|
| One choice out of a few | A segmented bar (`Segmented.svelte`): one line, exactly one segment on | Never a row of separate buttons or chips for an exclusive choice. Up to about five short labels in the bar; further options go in the menu at the bar's end, so it stays one line |
| One choice out of many, or with long names | A menu (`select`) | The same rule: one control that shows the one chosen |
| Any number out of a set | Checkboxes, or chips that each toggle | Chips are for filters and tags, where several can be on |
| On or off | A switch with its state in words (ON, OFF), or a checkbox | Colour never carries the state alone |
| A value on a scale | A slider that fills from its zero toward the handle, stronger the further it is (`Slider.svelte`), with the number beside it | A tick marks zero; a double click returns to it |
| Controls in one row or group | One height (36 px) | A field never stands taller than the menu beside it |

Words are kept few: an icon stands before a label where it helps recognition (the colour and tone
controls of Develop, the steps of a workflow), a phase or kind of thing has its own colour, and a
hint goes in the control's title, not in a sentence beside it.

## State persistence

| What | Where | Key |
|---|---|---|
| The Studio token | Browser `localStorage` | `recce.studio.token` |
| Theme | Browser `localStorage` | `recce.studio.theme` |
| Reduced motion | Browser `localStorage` | `recce.studio.motion` |
| The Recce server address | Browser `localStorage` | `recce.studio.server` |
| The phone's Studio token | The phone's Keychain | |
| A project's content | The project folder and its catalog | RC-03 §3 |

## Entry points

- **The Studio:** the built UI served by `recon studio --ui <build folder>`, opened in a browser
  (the Electron shell is planned).
- **The phone:** the capture app, paired with a Studio by address and code.
- **A share link:** `/s/{share_id}/` on the share gateway, with nothing installed.
- **An agent or a robot:** the HTTP API, `gaps.json`, and later the MCP tools; never a page.

## Surface map

```mermaid
flowchart LR
  LIB[Library] --> PRJ[Project: Live]
  LIB --> PAIR[Pair a phone]
  LIB --> SET[Settings]
  PRJ --> REP[Report]
  PRJ --> JOB[Jobs]
  PRJ --> SHR[Shares]
  PRJ --> IMP[Import]
  SHR -. publishes .-> VIEW[Share viewer]
  PH[Phone app] -. photographs .-> PRJ
```

## Surfaces that need a UX spec

A UXS specifies one surface's static appearance: tokens, layout, component states and
accessibility. Behaviour belongs to an RFC. No UXS exists yet; the mock-ups are the visual ground
truth, so a first UXS carries "Verified against prototype" only once checked against the running
Studio. The list is in [the UXS index](index.md).

## Changelog

- **v0.2, 2026-12-24.** Controls: one control for an exclusive choice, sliders that fill from
  zero, one height in a row, icons and colour before words (owner).
- **v0.1, 2026-12-23.** First version, from RC-05 and the Studio's routes.
