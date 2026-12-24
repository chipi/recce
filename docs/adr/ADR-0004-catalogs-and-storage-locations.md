# ADR-0004: Catalogs, and where a Studio keeps things

**Status:** Accepted.
**Date:** 2026-12-24
**TA anchor:** [RC-TA §components](RC-TA.md#components)

## Context

A Studio starts with one projects folder, and everything lives in it: the projects, and also the
Studio's own state (its certificate, the phone pairings, the link to the Recce server, workflows
and develop presets, notices). A person cannot see or change where anything is, cannot see how much
room is left, and cannot put large and small things on different disks. Photographers keep several
catalogs and move them between disks; a workstation has a fast scratch disk, a large slow one and a
backed-up one (owner, 2026-12-24).

## Decision

- **The Studio has a home, apart from any catalog.** It holds what belongs to the install: the
  certificate and key (which paired phones pin), phone pairings, the Recce server link, workflows,
  develop presets, notices, and the list of catalogs with the one that is open. Default:
  `~/.local/share/recce/studio` (`$RECCE_STUDIO_HOME`).
- **A catalog is a folder of projects** with its own storage locations, trash and exports. One
  catalog is open at a time; the Studio starts in the one last open, the default on first launch
  (`$RECCE_DATA_DIR/projects`, as today). A person creates a catalog, opens another, renames,
  moves and removes one. Removing takes it off the list and, only when asked and confirmed by its
  name, deletes its folder.
- **Switching** closes the open catalog's projects and opens the other. It is refused while a full
  pass or an import runs. A catalog whose folder is not there (a disk not mounted) is shown as
  missing and the others stay usable.
- **A catalog's storage locations**, each a folder that may sit on another disk:

  | Location | Holds | Default |
  |---|---|---|
  | Catalog | each project's database, settings, develop recipes, run records | the catalog's folder |
  | Originals | the photographs as they arrived, depth maps | inside each project |
  | Results | reconstructions and their products | inside each project |
  | Caches | renditions, thumbnails, upload staging: all can be made again | inside each project |

  Changing a location moves what is there: copy, verify by size and hash, switch, then remove the
  old copy; an interrupted move leaves the old location in use. The databases stay on a local disk
  (SQLite on a network share corrupts); the Studio says so and refuses a location it can tell is a
  network mount.
- **Settings shows each location** with its path, what it holds and the free space of its disk,
  and warns before an import or a full pass that will not fit.
- **Workflows and develop presets stay with the Studio**, shared by every catalog; a project
  records the workflow version it ran.
- **The phone follows the Studio** (owner, 2026-12-24). When the app connects it asks which
  catalog the Studio has open, shows that catalog's name and lists its projects. It never switches
  catalogs: that is done on the Studio. The Studio's event stream says when the open catalog
  changes, and the phone loads the new one's projects; a capture or an upload in progress is
  finished into the catalog it started in.
- **Moving the Studio's own state** out of the projects folder happens once, at first start of the
  new version: the files are copied to the home, checked, and the old ones are left in place for
  one version, so a paired phone stays paired.

## Alternatives considered

- **One folder for everything, movable as a whole.** Rejected: it cannot put caches on a scratch
  disk, and a second catalog would need a second Studio and a second pairing.
- **Per-project locations.** Rejected: too many choices for the person, and a project already
  moves between catalogs by export and import.
- **Workflows and presets per catalog.** Rejected: a person's way of working follows them, not the
  set of projects; photo tools keep presets with the application.
- **Several catalogs open at once.** Rejected for now: the live preview, the phone and the job
  threads assume one; one at a time is what photo tools do.

## Consequences

- A project's folder may no longer hold everything: export stays the way to hand a whole project
  on, and it gathers from every location.
- Backups have a clear shape: the Studio home, the catalog location and the originals are what
  must not be lost; results cost compute to make again; caches cost nothing.
- The routes gain `/catalogs` (list, create, open, rename, move, remove) and `/storage`; a
  project's routes stay as they are and answer for the open catalog.

## Amendment (2026-12-24)

- The default catalog is the folder the Studio has always used (`$RECCE_PROJECTS_DIR`, else
  `~/Recce`), not `$RECCE_DATA_DIR/projects`.
- One Studio process serves a home, enforced by a lock.
- Only the Studio's own token changes catalogs.
- `--projects-dir` seeds the list and does not change the open catalog.
- Moving a catalog comes with the storage locations (phase B).
