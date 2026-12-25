# ADR-0005: Where an import may read, and what it brings in again

**Status:** Accepted.
**Date:** 2026-12-25
**TA anchor:** [RC-TA §contracts](RC-TA.md#contractsengine-api)

## Context

A photographer adds photographs from a folder on the Studio's computer: the local disk, a card in
a reader, an external disk. The import took any path the Studio's user could read, typed as text.
A Studio's token then reads the whole machine through it, and a person has nothing to browse. The
same card is imported many times over a project's life, and each time every file was read in full
to learn that it is already there; a photograph the person had deleted came back
([RFC-0022](../rfc/RFC-0022-integrity-and-hostile-payloads.md), owner, 2026-12-25).

## Decision

- **An import reads only from named places.** The places are the home folder, every mounted card,
  external disk and network mount, `~/Recce/imports`, and folders named at start with
  `--import-from` or `RECCE_IMPORT_FROM`. A place is addressed as a root and a path under it, and
  the path is resolved inside the root; a link is not followed, as a file or as a folder. System
  folders, hidden folders, the Studio's home and the catalogs are passed over.
- **A person browses, and does not type a path.** The Studio lists the places, cards first with the
  camera's name where the photographs give one, and the folders under a place with how many
  photographs and RAW files each holds.
- **Only what is new is read in full.** A project remembers each imported file by name, size,
  modification time and a hash of its first and last 64 KiB. A file that matches all four is not
  read again. Any other file is hashed whole and compared with the project's photographs, as
  before. An import that adds nothing makes no run.
- **A deleted photograph stays deleted.** The project keeps the hash of a photograph a person
  deleted. An import from a folder or from the browser passes it over, says how many it passed
  over, and brings them back when asked.
- **A phone's upload is the exception.** The phone removes its copy when the Studio confirms a
  photograph, so the Studio takes what a phone sends even when it was deleted before: passing it
  over could lose the only copy.
- **On macOS the permissions are asked once, at first start,** for Pictures, Desktop, Downloads and
  removable volumes. Until then the Studio lists those by name and opens none of them.

## Alternatives considered

- **Any readable path, as before.** Rejected: one stolen token reads the machine, and there is
  nothing to browse.
- **Remember a file by name, size and time alone.** Rejected: two bodies of one model on a rig
  write the same name, a fixed RAW size and the same two-second card time, and the second file
  would be passed over without a word.
- **Hash every file on every import.** Rejected: a card of thousands of RAW files is read whole
  each time to add ten.
- **Bring a deleted photograph back, as before.** Rejected: culling is undone by the next import of
  the same card.
- **Ask for each macOS permission when a folder is first opened.** Rejected by the owner: prompts
  in the middle of work; one step at first start is clearer.

## Consequences

- A folder outside the places needs `--import-from`. A folder of links to photographs no longer
  imports.
- A project exported by this Studio carries the two new tables; an older Studio refuses it.
- The edge hash can pass over a file changed only in its middle with name, size and time kept. No
  camera or copy does that; a person who edits files in place imports them from a new folder.
