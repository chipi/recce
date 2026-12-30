# ADR-0040: A catalog is backed up as one streamed zip

**Status:** Accepted
**Date:** 2026-12-30
**TA anchor:** [RC-TA §contracts/engine-api](RC-TA.md#backups-of-a-catalog)

## Context

A Studio's catalog has no backup: only one project at a time can be exported. A catalog can be
hundreds of gigabytes, its parts can lie on several disks, and it changes while the Studio runs.
The owner asks for the simplest thing: one archive to download, and the person does with it what
they want. No destinations, no schedule, no cloud.

## Decision

**One zip, written as the browser takes it.** Zip64, with sizes and checksums after each file, so
nothing is copied to a disk first. Photographs, video and other packed files are stored; text and
uncompressed geometry are deflated at the fastest level. The answer names no length: what is
missing or damaged is known only at the end. A download that is cut off has no directory and does
not open.

**A folder a project, as a project's export is**, then the workflows the person made that a
project is set to, and `READ ME.txt`. Two choices: everything, or without what can be made again
(the results of passes and thumbnails). Originals are in both.

**Consistent, never silently broken.**

- Each project's database is copied through SQLite's backup, and its files are listed after it.
- What a running pass is writing is left out and named.
- A missing file is named. A file that differs from its record goes in as it is, and the
  project's `recce/missing.json` records the hash it had, so that the project still imports and
  marks that file as not matching.
- A project whose records cannot be read goes in as plain files, and is named.
- A disk that goes away ends the download.
- A move of the catalog, and deleting its files, wait until the download ends.

**Nothing secret.** The Studio's home is not in it. Share rows, a run's pairing and a phone's name
in the history are taken out of the database copy.

**Brought back by the project import**, project by project, into the catalog the person picks. A
project the catalog has already is left as it is.

## Consequences

- The browser shows no percentage; the page shows the bytes written against an estimate.
- Bringing a backup back needs room for the zip and for what it unpacks to.
- A project's import now passes over what macOS's Compress adds (`__MACOSX`, `.DS_Store`).
- Files that two passes share on disk are in the zip once for each.
- A catalog brought back has no share links, linked servers or paired phones.

## Alternatives considered

- **Tar.** Simpler to stream, but Windows 10's file manager does not open it by a double click.
  A zip opens by a double click on macOS, Windows and Linux.
- **A length announced up front.** It needs every file to be read and hashed before the first
  byte goes out, or a file that fails midway to end the download.
- **A backup written to a folder, a schedule, a cloud destination.** Ruled out by the owner.
- **Pausing the Studio while it writes.** A download of hours would stop capture.
