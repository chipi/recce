# Plan: catalogs and storage, the build contract (2026-12-24)

Working note: the contract the Studio, its Settings page and the phone app are built against, from
[ADR-0004](../adr/ADR-0004-catalogs-and-storage-locations.md). Two phases: A, the Studio home and
several catalogs with one open; B, a catalog's storage locations on other disks, with safe moves.

## Phase A

**Built, engine (2026-12-24):** the home, the first-start move, the catalog list, every route in the
table, the switch and `--home`. The Studio UI and the phone are separate work. Beyond the table:

- Every `/catalogs` route that changes something answers as `GET /catalogs`; a new catalog is
  last in it. Its default folder name is the name in lower case with `-` between the words.
- `GET /storage` answers `"parts": null` with `"bytes": null` while the count runs.
- A run open, or an upload started, before a switch still takes its photographs and its end in the
  catalog it began in (ADR-0004, "The phone follows the Studio"), until the Studio restarts.
- `delete_files` removes only what is a catalog's; other files in the folder stay.
- A catalog folder may also hold `.studio`, `.DS_Store` and `imports` (`~/Recce/imports`).

### Rules

- **One Studio per home.** `recon studio` holds an exclusive lock on the home's `lock` file, which
  names its process and port; a second one stops at start and needs its own `--home`.
- **Only the Studio's own token changes catalogs** (`--token`, `$RECCE_STUDIO_TOKEN` or the one
  printed at start). A paired phone's token gets `403` on create, open, rename and remove.
- **`--projects-dir` seeds, never overrides.** A later start adds the folder to the list when it is
  new and there; the catalog last open stays open. The start prints the open catalog and its path.
  A named folder with pairings or a certificate that the home did not take is warned about.
- **A missing folder is not made again.** Only a new catalog and the first start create one.
  Projects list as empty; writes and single-project routes answer `503` with "its folder is not
  there: connect the disk" (`503`, because the phone drops what a `4xx` refuses).
- **A catalog never holds the home**: such a folder is not created, taken in or deleted.
- **Remove is refused** while a run is open in that catalog. With `delete_files`, also while an
  upload or an archive import into it is unfinished. A catalog reached through a link is emptied;
  the link and its target folder stay.
- **A switch is refused** while a full pass, an import or an archive import runs.
- **A workflow is deleted** only when no project of any catalog records it. A catalog whose folder
  is missing refuses it too, unless `?force=true`. The list adds `used_elsewhere`, the number of
  projects in other catalogs.

### The Studio home

`$RECCE_STUDIO_HOME`, default `~/.local/share/recce/studio`. It holds `tls/`, `tokens.json`
(phone pairings), `server.json`, `workflows/`, `develop-presets/`, `notices.jsonl`,
`marker-sheets` and `catalogs.json`:

```json
{"open": "cat-7f3a", "catalogs": [{"id": "cat-7f3a", "name": "Default", "path": "/abs/projects"}]}
```

At first start with a home that holds no `catalogs.json`: the catalog is the projects folder the
Studio was started with (`--projects-dir`, else `$RECCE_PROJECTS_DIR`, default `~/Recce`), named "Default"; the
Studio's own files found in that folder's `.studio/` are copied to the home and verified by size
and hash, and the old ones are left in place. `recon studio --projects-dir X` afterwards adds the
catalog at X to the list when it is new, and opens the one last open. `--home` names another home.

### Routes (`/api/v1`)

| Route | Does |
|---|---|
| `GET /catalogs` | `{"open": id, "catalogs": [{"id", "name", "path", "exists": bool, "open": bool, "projects": int\|null, "bytes": int\|null, "disk": {"free_bytes", "total_bytes"}\|null}]}`; `projects`, `bytes` and `disk` are null for a catalog whose folder is missing |
| `POST /catalogs` | `{"name", "path"?}`: a new, empty catalog (default path: beside the default catalog, named from the name); 409 when the path is another catalog's or holds something that is not a catalog |
| `POST /catalogs/{id}/open` | Opens it: 409 with the reason while a full pass or an import runs, or when its folder is missing; answers as `GET /catalogs` |
| `PATCH /catalogs/{id}` | `{"name"}` |
| `DELETE /catalogs/{id}` | Takes it off the list; with `?delete_files=true&confirm=<its name>` also deletes its folder; never the open one (409) |
| `GET /storage` | `{"home": {"path", "bytes", "disk"}, "catalog": {"id", "name", "path", "bytes", "disk", "parts": {"originals": bytes, "results": bytes, "caches": bytes, "catalog": bytes}}}` for the open catalog |
| `GET /events` | A Studio-level event stream (SSE, as the project streams): `catalog_opened` with `{"id", "name"}` when the open catalog changes |
| The pairing answers, `POST /projects/{id}/runs` | gain `"catalog": {"id", "name"}`; `GET /health`, which needs no token, does not |

Every project route answers for the open catalog, as today.

### The Studio UI

Settings gains "Catalogs and storage": the catalogs as a list (name, path, projects, size, the
disk's free space as a bar; missing ones marked), with New, Open, Rename and Remove (and, behind a
second confirmation by name, delete its files); and the storage figures of the open catalog and of
the Studio home. The top bar shows the open catalog's name beside "Projects" with a menu to open
another: one control for an exclusive choice.

### The phone

On connecting and whenever the app comes to the front, the app reads `GET /catalogs` and shows the
open catalog's name above the project list; it follows `GET /events` while connected and reloads
the projects on `catalog_opened`. It never switches catalogs. A Studio without `/catalogs` (an
older one) shows no catalog line.

## Phase B

Per catalog, in its own `catalog.json`: `locations: {"originals", "results", "caches"}`, each a
folder or null (inside each project, as today). `PUT /storage/locations/{name}` `{"path"}` starts a
move (copy, verify by size and hash, switch, remove), reported as a job with progress; an
interrupted move leaves the old location in use. A location on a network mount is refused for the
catalog's databases. Export gathers a project from every location.
