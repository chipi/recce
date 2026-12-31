# ADR-0044: OpenMVS and Brush are fetched from their makers, in the versions a build lists

**Status:** Accepted
**Date:** 2026-12-30
**TA anchor:** [RC-TA §contracts/programs](RC-TA.md#contractsprograms)

## Context

The app of 0.2 is one thing to install and computes on the person's own computer. A model from
photographs alone needs OpenMVS (AGPL-3.0) and a splat needs Brush (Apache-2.0); Recce ships
neither. On 2026-12-24 the owner ruled that a node downloads nothing from outside its Studio. On
2026-12-30 the owner made [a narrow exception](../wip/v2-plan-2026-12-26.md): the app on a person's own
computer fetches these two programs, only after a click on "Download", only from their makers'
release pages, only in fixed versions whose checksum Recce knows. Other nodes get everything from
their Studio, as before.

## Decision

**Each build carries its own list**, `src/recon/tools/downloads.json`: per program the version,
licence and release page, and per platform the address, size, sha256, format, unpacked size and
executables. It holds only versions tested with that build. Nothing looks up a latest version and
there is no mirror: a file the maker removes or replaces cannot be installed by an older build,
which says so. Copies already installed keep working. `scripts/check_downloads.py` asks every
address and checks every file before a release.

**`recon.tools` fetches, checks and unpacks.** Only https; redirects only from the listed host to
its asset host; no more bytes than the listed size; the hash of the whole file before anything is
unpacked; plain files and folders only, within the listed unpacked size. The request carries the
User-Agent `recce` and nothing about the person or the computer. An unfinished download is gone on
with.

**What is installed is what Recce recorded.** `<home>/tools/<program>/<version>/installed.json` is
written last. Only the version in the running build's list counts, and no program is asked for its
version. The newest earlier version stays on the disk, for a build that is rolled back.

**The programs run natively, as processes of their own**, never imported
([LICENSING](../LICENSING.md)).

## Consequences

Against the image a node can run its dense mesh in, a native OpenMVS loses:

- **The network block.** The program can reach the network.
- **Dropped privileges.** It runs as the person, with every file that person can read and write.
- **Read-only input.** The model it reads is writable to it.
- **The hard memory and processor caps.** The agent watches the process tree and stops a stage over
  its limit, which is later than the kernel does; on Windows nothing does yet.

The programs decode photographs from whoever added them to the project. The checksum says the file
is the one Recce was tested with, not that it is free of faults or that its maker is to be trusted.

- The makers' OpenMVS 2.4.0 is less accurate than the image built from newer source (the table in
  the version 2 plan).
- The makers' Linux OpenMVS needs glibc 2.38 or newer (Ubuntu 24.04) and the system's
  `libgomp1`. The list holds the first; an older system is told so and is offered no download.
- Whether having the app fetch an AGPL program from its maker carries any duty is not reviewed.
- The Studio that computes calls `recon.tools` when a person asks
  ([contract](RC-TA.md#contractsprograms)); its node finds what was installed.
- 2026-12-31: a redirect that stays on the listed host is followed too, over https and within the
  same five, so that a repository its maker renames is still found. The hash of the file is checked
  as before.

## Alternatives considered

- **Ship the programs in the app.** Recce then distributes AGPL code, and every release carries
  hundreds of megabytes most people may not need.
- **Ask for the latest release at run time.** A version nobody tested with this build would run.
- **A mirror of the files.** It is distribution by another name; the owner ruled it out.
- **Run them in the container.** It asks a person to install Docker.
- **A package manager of the system.** Neither program is in one on both systems at these versions.
