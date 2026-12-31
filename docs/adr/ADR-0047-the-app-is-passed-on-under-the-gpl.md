# ADR-0047: The desktop app is passed on under GPL-3.0-or-later, and the source stays MIT

**Status:** Accepted
**Date:** 2026-12-31
**TA anchor:** [RC-TA §map](RC-TA.md#map)

## Context

The packages of the desktop app are the first binaries the project gives out. Each carries
pycolmap 4.2.1's wheel from PyPI. Its compiled module holds three pieces of SuiteSparse 7.13.0 that
are GPL-2.0-or-later: CHOLMOD's Supernodal and MatrixOps modules, and SuiteSparseQR. Ceres uses
them. CHOLMOD's other modules, LGPL, are linked in beside them. Found by reading the
compiled file on 2026-12-31. A package that carries GPL code is a combined work and is passed on
under the GPL as a whole. The engine imports pycolmap in its own process, so the rule that copyleft
tools run only as separate programs ([LICENSING](../LICENSING.md), rule 1) was never kept for it.

The package also carries Apache-2.0 parts (OpenCV, OpenSSL, TBB and others). Apache-2.0 goes with
GPL version 3 and not with version 2.

## Decision

- **The packaged app is distributed under GPL-3.0-or-later** (owner, 2026-12-31). That covers the
  `.dmg`, the `.deb`, the `.tar.gz`, and the render-node build of `make dist` when it is given to
  someone else.
- **The repository stays MIT.** MIT code may be part of a GPL work, and nothing in the source
  changes its terms. Contributions stay MIT.
- **The package says so itself.** The build puts the GPL text at `COPYING`, Recce's MIT text at
  `LICENSE-MIT-recce-source.txt`, and writes `licenses/THIRD-PARTY.md`: the package's terms, what
  each kind of licence asks, and every part with its licence and its kind
  (`src/recon/licences.py`). `third-party.json` holds the same with `package:
  "GPL-3.0-or-later"`.
- **The source of a release is its tag.** Every other part is carried unchanged, and its source is
  its maker's at the version the list names. The parts inside pycolmap are named with the version
  read from its compiled module.
- **Rule 1 has one named exception**: pycolmap is imported. No other copyleft program or library is
  imported or vendored, and OpenMVS stays a separate program a person fetches
  ([ADR-0044](ADR-0044-two-programs-are-fetched-from-their-makers.md)).
- **The inventory is a document**: [Licence inventory](../reference/licence-inventory.md) lists
  every part, explains each kind of licence and says what follows for a user, for someone who
  passes the app on and for someone who builds on it.

## Alternatives considered

- **Build pycolmap without the GPL pieces.** The package is then not GPL; CHOLMOD's LGPL modules
  stay linked in, which brings its own duty. It needs our own wheels
  for two systems, kept in step with every pycolmap release, and the camera solve loses the sparse
  solvers it was measured with. Open for later: nothing here prevents it.
- **Have the app fetch the wheel, as it fetches OpenMVS.** The first model then needs a download
  before anything works, and the installed app is the same combined work on the person's disk.
- **Run the camera solve as a separate program.** The preview, the full pass and the tests all call
  pycolmap in process; a large change for a licence the project accepts.
- **GPL-2.0-or-later, or GPL-2.0 only.** The Apache-2.0 parts do not go with version 2.
- **Make the repository GPL too.** Not needed, and it would take away what MIT gives someone who
  builds on the source with other parts.

## Consequences

- Anyone may use the app for any purpose. What a person makes with it is theirs.
- Anyone who passes the app on does so under the GPL, with its source. A closed product cannot
  carry the packaged app. It can be built from the MIT source with a pycolmap that holds no GPL
  part; the LGPL modules linked into it remain.
- The app is not published in the Mac App Store, whose terms add limits the GPL does not allow.
- The server-only build (`dist/server`) carries no pycolmap and is not touched.
- A release page states both terms. None is published yet.
- Not settled, and listed in the inventory: the render-node build carries neither the GPL text
  nor the list yet; whether the project keeps the other parts' source
  archives beside each release; how a signed Mac app lets a person replace an LGPL library; whether
  fetching AGPL OpenMVS on a click carries a duty. No lawyer has read any of it.
