# Plan: workflows and the develop step (2026-12-24)

Working note: the contract agreed with the owner on 2026-12-24, for the build. Mock-ups: the
Develop panel and the Workflows editor (the owner's private artifact, not in the repository).

## Decisions (owner, 2026-12-24)

- A **workflow** is first class: a named, versioned bundle of every setting from input to delivery.
  A **develop preset** is smaller: colour only, the setting of one step (Develop RAW).
- A project has a workflow. Each import follows the project's by default and may choose another.
  An import's workflow governs its own Input and Prepare steps; the project's workflow governs
  Geometry, Products, Colour and Deliver, which run once over all photographs.
- **System workflows** ship with Recce and are never changed or deleted; a person duplicates one or
  creates their own, and may delete only their own.
- Editing a workflow makes a new version. Projects stay on the version they ran, and are offered
  "run again with the new version".
- The editor draws the workflow as a flow: six phases in colour, each step a card, optional steps
  switched on and off, mandatory steps marked.
- A step that runs on render nodes says which nodes it targets, from the nodes this Studio knows,
  and shows each node's state (idle, working, paused, offline).
- Recce's own end-to-end tests run through the system workflows.
- Develop: a neutral **matching** rendition for geometry; an optional **look** rendition for the
  texture and splat colour; settings per light group; recipes are small files, renditions are
  caches made from the originals; develop runs where the originals are. Lightroom XMP presets and
  `.cube` LUTs import as looks. JPEG and video frames use the same panel in reduced form.

## The step catalogue (fixed by the engine)

| Phase | Step id | Name | Kind | Runs on | Server stage | Built |
|---|---|---|---|---|---|---|
| Input | `photos` | Photographs | always | Studio | | yes |
| Input | `video` | Video | optional | Studio | | no |
| Input | `phone` | Phone capture | optional | phone | | yes |
| Prepare | `develop` | Develop RAW | optional | Studio | | yes |
| Prepare | `frames` | Extract frames | optional | Studio | | no |
| Prepare | `groups` | Group by light | always | Studio | | yes (one group per run) |
| Geometry | `preview` | Live preview | optional | Studio | | yes |
| Geometry | `sfm` | Cameras and matching | always | node | `sfm/colmap` | yes |
| Geometry | `scale` | Scale and references | optional | node | (in `sfm/colmap`) | yes |
| Products | `fused` | Fused mesh | optional | node | `mesh/tsdf` | yes |
| Products | `dense` | Dense mesh | optional | node | `mesh/openmvs` | yes |
| Products | `splat` | Splat | optional | node | `splat/brush` | yes |
| Colour | `texture` | Texture | optional | node | `mesh/textured` | yes |
| Colour | `range` | Colour by range | optional | node | | no |
| Deliver | `sheet` | Datasheet | always | node | `datasheet/full` | yes |
| Deliver | `share` | Share link | optional | Studio | | yes |
| Deliver | `print` | Print and export | optional | Studio | | yes |

A step that is not built is shown as such and cannot be switched on.

## The workflow file

```json
{
  "id": "uw-dslr", "name": "Underwater DSLR", "system": true, "version": 1,
  "description": "RAW from a housed camera, with strobes or lights.",
  "based_on": null,
  "steps": {
    "develop": {"on": true, "settings": {"look": "underwater-lights"}},
    "sfm": {"on": true, "settings": {"pairs": "auto"}, "nodes": null},
    "dense": {"on": true, "settings": {}, "nodes": ["x3"]}
  }
}
```

- `steps` holds only what differs from the catalogue's defaults; a missing step takes its default.
- `nodes`: null means any node that offers the stage; a list names the nodes that may run it.
- System workflows live in the package (`recon.workflows`); a person's live under the projects
  folder in `.studio/workflows/<id>.json`, every version kept.
- System set: `iphone` (iPhone with LiDAR), `camera` (Camera photographs), `action` (Action
  camera), `dslr` (DSLR RAW), `uw-dslr` (Underwater DSLR), `uw-action` (Underwater action camera),
  `drone` (Drone).

## Studio routes (`/api/v1`)

| Route | Does |
|---|---|
| `GET /workflows` | The catalogue (phases, steps, their settings) and every workflow's summary: id, name, system, version, description, projects using it per version |
| `GET /workflows/{id}?version=` | One workflow, resolved: every step with its on state, settings and nodes |
| `POST /workflows` | Create: `{name, from?: {id, version?}}` (a duplicate when `from` is given) |
| `PUT /workflows/{id}` | Save a person's workflow as a new version: `{name?, description?, steps}`; 403 for a system workflow |
| `DELETE /workflows/{id}` | Delete a person's workflow; 403 for a system one; 409 naming the projects while any uses it |
| `GET /workflows/{id}/export`, `POST /workflows/import` | A workflow as a JSON file, and back in under a new id when the id is taken |
| `POST /projects` | Accepts `workflow: {id}`; the default is `iphone` |
| `PATCH /projects/{id}` | Accepts `workflow: {id, version?}`: change it, or move to a newer version |
| `POST /projects/{id}/import` | Accepts `workflow: {id}` for this import; default: the project's |
| `POST /projects/{id}/full-pass` | Without `products`, takes them and the node targets from the project's workflow; records the workflow id and version with the job and in the datasheet |

A project's rows and detail carry `workflow: {id, version, name, latest_version}`.

## Step settings for the node stages (as built)

`recon.workflows` offers these settings; `_RANGES` holds the stages' own ranges, so that a workflow
that saves is not refused by the server.

| Step | Setting | Default | Range (whole numbers) |
|---|---|---|---|
| `fused` | `min_confidence` | 1 | 0 to 2 |
| `dense` (`_DENSE`) | `resolution_level` | 1 | 0 to 6 |
| `splat` (`_SPLAT_SETTINGS`) | `splat_resolution` | 1920 | 640 to 4096 |
| `splat` | `splat_steps` | 15000 | 1000 to 100000 |

They reach a job through `_from_workflow` in `src/recon/service/app.py`: the job's params are the
`fused` step's settings, the workflow's id and version, the settings of `dense` and of `splat` when
that step is on (defaults included), and the node targets. The server hands each stage the
parameters it declares.

## Develop routes

A light group is one run
and its `id` is the run id. A group's `level` is its measured white balance and the EV that
brings it to middle grey, taken once at import and kept in `recce/develop.json`; a preset
applies as preset plus level (the preset's exposure is relative and it carries no white
balance). A photograph that is not RAW and whose matching recipe is neutral is read as it is.

| Route (`/api/v1`) | Does |
|---|---|
| `GET /develop/presets` | `{"presets": [{id, name, system, kind, recipe}]}` |
| `POST /develop/presets` | `{name, kind, recipe}` to the preset |
| `DELETE /develop/presets/{id}` | `{"deleted": id}`; 403 for a system preset |
| `GET /projects/{id}/develop` | `{"groups": [{id, name, photos, raw, reduced, preset, matching, look, level, white_balance, samples, renditions}], "originals_mb"}` |
| `PUT /projects/{id}/develop/{group_id}` | `{preset?, matching?, look?}`, stored as sent; `matching` is the truth and `preset` the name shown; 409 during a full pass |
| `POST /projects/{id}/develop/{group_id}/reset` | Preset recipe plus level, and the workflow's look plus level; 409 during a full pass |
| `POST /projects/{id}/develop/{group_id}/white-balance` | `{kelvin, tint}` to `{wb, kelvin, tint}`; computes only; 422 for a reduced group or outside 2000 to 15000 K and tint -150 to 150 |
| `POST /projects/{id}/develop/{group_id}/pick-neutral` | `{photo_id, x, y}` (fractions of the upright photograph) to `{wb, kelvin, tint}`; 422 for a photograph that is not RAW and for a clipped or almost black patch |
| `POST /projects/{id}/develop/{group_id}/preview` | `{photo_id, recipe or null, long_side?}` to a JPEG; nothing is saved |

`white_balance` is `{kelvin, tint, as_shot: {kelvin, tint}, look: {kelvin, tint} or null}`, or null
for a group without RAW or without a camera matrix: the matching recipe's `wb`, the level's, and
the look's when it has one, read through the matrix of the group's median sample. A null `wb` reads
as the camera's own.

### Recipe

```json
{"recipe": 3, "wb": [r, g, b], "light": null, "exposure": 0, "temperature": 0, "tint": 0, "contrast": 0,
 "highlights": 0, "shadows": 0, "whites": 0, "blacks": 0, "saturation": 0, "red": 0, "dehaze": 0,
 "grade": [0, 0, 0, 0, 0, 0, 0, 0, 0],
 "curve": [[0, 0], [1, 1]], "curve_r": [[0, 0], [1, 1]], "curve_g": [[0, 0], [1, 1]],
 "curve_b": [[0, 0], [1, 1]],
 "hsl": {"hue": [8 numbers], "saturation": [8 numbers], "luminance": [8 numbers]}}
```

- `wb` is null or three multipliers. `exposure` is in EV (-3 to 3); `red` is 0 to 2, `dehaze` 0 to
  1, every other number -1 to 1.
- A curve is 2 to 16 points in 0 to 1, sorted by x, applied in display (sRGB) space, the master
  first, then the channel's. Interpolation is monotone cubic (Fritsch-Carlson, SciPy's
  `PchipInterpolator`), level before the first point and after the last.
- `hsl` bands are red, orange, yellow, green, aqua, blue, purple and magenta, centred on 0, 30, 60,
  120, 180, 240, 270 and 300 degrees. At 1 a band turns by 30 degrees, doubles its saturation or
  gains half its luminance.
- A version 1 recipe, without the tone, curve and HSL fields, loads with them neutral.

## The develop model as built

Where this section and the text above differ, this one is the code
(`src/recon/develop.py`, `service/develop_api.py`, `service/renditions.py`, `workflows.py`).

- **Recipe version 3.** The recipe above gains `light`: null, or an absolute white balance
  `[kelvin, tint]` that no camera has turned into `wb` yet, which an imported Lightroom edit
  carries. A group resolves it through its camera's matrix into `wb`; without a matrix (no RAW)
  it is dropped.
- **Matching holds white balance and exposure only**, for the whole group; a photograph without
  RAW data also keeps `temperature` and `tint` as its white balance. `PUT` answers 422 for anything
  else.
- **A preset is a look.** The look is the preset on the group's level: the group's white balance
  unless the preset states one, and the preset's exposure added to the group's. A preset that changes
  nothing makes no look. A person's preset is saved without a `wb`.
- **Migration.** A group stored before version 3 keeps white balance and exposure in `matching`;
  the rest moves to `look`, unless the group has a look of its own.
- **Auto exposure** brings the median towards middle grey, brightens only as far as the 99th
  percentile stays under 0.95 of white, and stays within 2 EV.
- **Red** of a RAW photograph is applied to the camera's red channel, ahead of the colour matrix.
  LibRaw does not rescale a frame by its own maximum.
- **A balance beyond Kelvin and tint** (strong underwater light) answers `out_of_range: true` with
  the multipliers in `white_balance`, and the Kelvin and tint are the nearest they reach.
- **The workflow's develop step has one setting, `look`**, a preset's id or null. A workflow that
  carries the older `preset` reads it as its look.
- **The look set** travels with a full pass as `look_images` and reaches the texture and the splat.
  Matching reads the neutral copies only.

## Server

A job's params may carry `targets: {"<stage>": ["<node name>", ...]}`; a task of that stage is leased
only to an agent whose name is listed. Absent, any agent that offers the stage, as today.

## Order of work

1. Workflows: the model, the system set, the store, the routes, node targets on the server, the
   Workflows page and editor, the project and import pickers.
2. Develop: RAW in, light groups, the matching rendition, presets, the panel; then the look, XMP
   and LUT import, and the reduced panel for JPEG and frames.
