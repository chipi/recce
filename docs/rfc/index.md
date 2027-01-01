# RFCs

Open technical questions, one per file. An RFC frames a question with real alternatives and names
the evidence that closes it; it ends with a proposal, not a task list. When the evidence arrives,
the RFC closes into one or more [ADRs](../adr/RC-TA.md#adrs) and its status flips to Decided. The
state board is [RC-TA, "Map"](../adr/RC-TA.md#map); this index mirrors it.

Each RFC carries "Why this is an RFC", "Alternatives considered" and "Closing evidence", and the
gate whose evidence closes it. A gate is a point in the build: the **first build** (RC-04 §11),
**RC-P7** (distribution across machines), **owner captures** (the first real captures after
Step 0), a module's own build, or the desktop app's first signed build.

| RFC | Title | Status | Closing gate |
|---|---|---|---|
| [RFC-0001](RFC-0001-preview-budget.md) | The preview's budget | Draft v0.1 | The first build (RC-04 §11, items 2 and 3) |
| [RFC-0002](RFC-0002-coverage-rule-thresholds.md) | The coverage rule's thresholds | Draft v0.1 | The first build (RC-04 §11, item 5), against reference scans |
| [RFC-0003](RFC-0003-partitioning-large-registrations.md) | Partitioning large registrations | Draft v0.1 | RC-P7 (run in the build after the first build, RC-04 §11) |
| [RFC-0004](RFC-0004-rented-agents.md) | Rented agents: provider and access rule | Draft v0.1 | RC-P7 |
| [RFC-0005](RFC-0005-when-renting-pays.md) | When renting pays | Draft v0.1 | RC-P7 |
| [RFC-0006](RFC-0006-when-an-original-travels.md) | When an original must travel | Draft v0.1 | Owner captures |
| [RFC-0007](RFC-0007-one-project-on-two-computers.md) | One project on two computers | Draft v0.1 | Owner captures |
| [RFC-0008](RFC-0008-texturing.md) | Texturing quality | Draft v0.1 | The first build with a textured product |
| [RFC-0009](RFC-0009-refraction-and-housing-ports.md) | Refraction through housing ports | Draft v0.1 | The underwater benchmark capture (owner, after the rest of Step 0) |
| [RFC-0010](RFC-0010-the-develop-module.md) | The develop module | Draft v0.1 | The develop module's build |
| [RFC-0011](RFC-0011-point-level-of-detail.md) | The point level-of-detail format | Draft v0.1 | The first scene past the scene's point budget |
| [RFC-0012](RFC-0012-next-best-view.md) | Capture advice: next-best view | Draft v0.1 | The second capture run of the first build (RC-04 §11, item 3) |
| [RFC-0013](RFC-0013-recipe-selection.md) | Recipe selection | Draft v0.1 | Owner captures |
| [RFC-0014](RFC-0014-benchmark-set.md) | The benchmark set | Draft v0.1 | The first build's room (RC-04 §11, item 5) |
| [RFC-0015](RFC-0015-dense-path-on-macs.md) | A dense path on Macs | Draft v0.1 | The first build on a Mac |
| [RFC-0016](RFC-0016-sharing-with-live-lidar.md) | Sharing with live lidar scouting | Draft v0.1 | The live lidar vision's first prototype |
| [RFC-0017](RFC-0017-photo-identity-in-outgoing-documents.md) | Photo identity in outgoing documents | Draft v0.1 | Owner captures |
| [RFC-0018](RFC-0018-structured-model-format.md) | The structured model's format | Draft v0.1 | The first build that needs a structured model |
| [RFC-0019](RFC-0019-robot-link.md) | The robot link | Draft v0.1 | Owner captures (robotics-lab's first real capture sets) |
| [RFC-0020](RFC-0020-render-agents-anywhere.md) | Render agents anywhere | Draft v0.1 | Owner captures (the desk and the living room) |
| [RFC-0021](RFC-0021-shared-render-capacity.md) | Shared render capacity: members, invitations, a rendering service | Draft v0.4 | Two Studios joined by invitation to one server |
| [RFC-0022](RFC-0022-integrity-and-hostile-payloads.md) | An inventory at every hop and limits at every boundary | Draft v0.1 | A capture with corrupted transfers; a crafted archive refused |
| [RFC-0023](RFC-0023-studio-desktop-app.md) | The Studio as a desktop app | Draft v0.4 | A signed, notarised build installed on a Mac without the repository |
| [RFC-0024](RFC-0024-ai-pathways.md) | AI pathways | Draft v0.4 | A recorded session of a real agent on a real project |
| [RFC-0025](RFC-0025-findings-record-and-field-notebook.md) | The project's findings record, and the field notebook | Draft v0.2 | Owner captures |
| [RFC-0026](RFC-0026-lens-port-and-the-trial.md) | The lens, the port and a trial on a part of the set | Draft v0.2 | Both underwater sets and two sets in air through a full pass |
| [RFC-0027](RFC-0027-rented-render-nodes.md) | Rented render nodes: pools, budgets and how a machine is started | Draft v0.2 | One node rented, used for a real pass and verifiably deleted on each adapter shape; an orphan found by the sweep; a budget enforced |
| [RFC-0028](RFC-0028-the-pass-as-a-graph-of-small-tasks.md) | The pass as a graph of small tasks | Draft v0.2 | A mesh retried on another node without densifying, a focal-test change without matching and a colour change without a solve, on real sets through the Studio |
| [RFC-0029](RFC-0029-points-and-gps-inside-the-solve.md) | Surveyed points, scale bars and GPS inside the camera solve | Draft v0.2 | A bend measured on surveyed sets, then each design against the similarity at points held back |

The first nineteen questions come from RC-04 §12, "Open questions for Phase 2". Two checks there
are verifications, not questions, and have no RFC. RFC-0020 opened from the first full passes on
the owner's captures (2026-12-24). RFC-0021 opened the same day from the owner's question on sharing
render hardware. RFC-0022 opened the same day from the integrity audit. RFC-0023 opened from the owner's decision to ship
the Studio as a desktop app (2026-12-25). RFC-0024 opened from the owner's request for AI pathways
(2026-12-25). RFC-0025 opened from the owner's asks for one project-level record of findings and a
field notebook on the phone (2026-12-27). RFC-0026 opened from the owner's asks on lenses, ports and a
fast trial on a part of a set (2026-12-27). RFC-0027 opened from the owner's asks on render nodes
rented from cloud accounts and GPU rental services (2026-12-28); it takes over the provisioning
question from RFC-0004. RFC-0028 opened from two independent reviews of the
pipeline and the render node ([the note](../wip/review-pipeline-and-nodes-2026-12-28.md), 2026-12-28).
RFC-0029 opened from PRD-0004, piece 7 (2027-01-01).
