# ADR-0006: Where a catalog's parts live on other disks

**Status:** Accepted.
**Date:** 2026-12-25
**TA anchor:** [RC-TA §components](RC-TA.md#components)

## Context

[ADR-0004](ADR-0004-catalogs-and-storage-locations.md) gives a catalog four storage locations
(catalog, originals, results, caches), each a folder that may sit on another disk, and says a
changed location moves what is there. It leaves open how the files are laid out in a location,
how the Studio knows a location is the right one, and what happens when a disk is away, a catalog
is copied, or a catalog is moved by hand (owner, 2026-12-25).

## Decision

The owner's decisions:

- Originals and caches may be on a network share; the catalog (its databases) and the results are
  on a local disk. A full pass's preview keeps a live SQLite database among the results.
- The Studio never deletes caches by itself: it shows their size and the person clears them.
- Deleting a catalog with its files deletes its folders in every location, each listed first.
- A move deletes the old copy by itself once every file is copied and read back.

What follows from them:

- A location holds `<location>/<uid>/<project id>/<path in the project>`. `<catalog>/catalog.json`
  records the catalog's `uid` and the folders, so a catalog moved by hand keeps them. Stored
  strings, API addresses and databases stay relative to the project.
- `<location>/<uid>/.recce-location.json` marks a connected location. Without it nothing is read or
  written there: a folder made at an empty mount point would fill the system's disk.
- A marker naming another folder that still holds the same `uid` means the catalog was copied; the
  copy only reads the locations.
- A marker naming a folder where the catalog no longer is may mean a catalog moved by hand, or a
  copy opened while the original's disk is away. The locations are only read until a person
  confirms that this is that catalog. Opening a catalog never rewrites a marker: a confirmed move,
  or that confirmation, does.
- Deleting a catalog with its files removes a folder in a location only when the marker names the
  catalog's own path; any other is left and listed with the reason.
- A location that is not connected answers `503` and nothing falls back to a folder inside the
  project. A thumbnail alone is made in memory meanwhile.
- A project in the trash keeps its files in the locations until the catalog is deleted.
- A move copies, reads back, switches, then removes the old copy, and keeps a journal that
  resumes or discards after a crash at any step. A removal resumed in a later run reads the new
  copy again first.

## Alternatives considered

- **Links from the project folder to the other disks.** Rejected: an import and an export refuse
  links that leave the project, and a dangling link hides that a disk is away.
- **The locations recorded in the Studio's home.** Rejected: a catalog added again gets a new id
  there, and a catalog moved by hand would lose its other disks.
- **Rewrite the marker whenever a catalog is opened from a new path.** Rejected: a copy opened
  while the original's disk is away would take the original's photographs, and deleting the copy
  would delete them.
- **Keep the old copy after a move until the person removes it.** Rejected by the owner: the old
  disk stays full; the read-back and the journal are the guard.
- **Fall back to a folder inside the project when a location is away.** Rejected: files would be
  scattered over two disks without a word.

## Consequences

- A run folder whose originals are elsewhere is not a capture set for the command line; an export
  of the project is.
- A catalog moved by hand reads its other disks and writes to them only after the confirmation.
- A file's extended attributes are carried by a move where the system allows; ownership and
  creation time are not.
