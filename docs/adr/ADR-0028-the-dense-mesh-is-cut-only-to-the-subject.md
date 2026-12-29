# ADR-0028: The dense mesh is cut only to the subject, on request

**Status:** Accepted. Supersedes in part
[ADR-0027](ADR-0027-the-dense-mesh-holds-what-the-cameras-saw.md): the cut of the surface no camera
sees.
**Date:** 2026-12-29
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

ADR-0027 takes two things out of the dense mesh: the surface no camera sees, on every pass, and on
request everything outside the volume the cameras look at. The first was approved on a measurement
that read 12% of a mesh and was wrong. Measured with the mesh and the cameras in one frame, it
takes 0.00 to 0.09% of the surface on four real sets, and costs 6 to 27 s and up to 5.7 GB on every
pass.

The crop's radius was measured before anything about it changes. Its sphere takes no account of the
subject's size. A radius from the dense points was put forward: the distance inside which 98% of
them lie, at most 1.5 times the median camera distance. A third rule was tried: the union of a ball
for each camera, at the depth of what is in the middle of its photograph, as wide as the shorter
side of its frame. The gate is the same for all three. The table-top is the one real set of the
three at hand with a subject (the table's top and what stands on it, marked by hand; the mesh's
vertices stand in for the dense points); the others are synthetic.

Subject lost and background kept, by area:

| Rig | Gate | Present: lost / kept | From the points: lost / kept | Union of balls: lost / kept |
|---|---|---|---|---|
| Table-top, 143 photographs | passes | 0% / 13% | 0% / 38% | 0% / 52% |
| Tall thing from close, 2 rings looking level | passes | 21% / 0% | 0% / 2% | 37% / 47% |
| Tall thing from close, 3 rings looking level | fails | 0% / 100% | 0% / 100% | 0% / 100% |
| Tall thing from close, 3 rings aimed at its middle | passes | 5% / 0% | 0% / 5% | 60% / 0% |
| Long thing, square on from its sides and ends | fails | 0% / 100% | 0% / 100% | 0% / 100% |
| Long thing, aimed at its middle | passes | 18% / 12% | 0% / 28% | 35% / 6% |
| Long thing, aimed partway to its middle | passes | 16% / 14% | 0% / 35% | 15% / 6% |
| Small thing in a large room | passes | 0% / 2% | 0% / 4% | 0% / 0% |

## Decision

Decided 2026-12-29 by the owner: the cut of unseen surface is removed; the crop stays.

- **`CutMesh` runs only with `crop_to_subject` `on`.** With it off the stage runs the four OpenMVS
  programs, and `TextureMesh` is given `ReconstructMesh`'s own mesh.
- **No ray is cast.** The crop needs the cameras and the triangles' centres. `mesh/openmvs` 7 needs
  OpenMVS alone.
- **`mesh_dense_stats.cut` holds `crop` alone**, and the datasheet says nothing of unseen surface. A
  stored pass of version 6 opens as before: what it says of unseen surface is passed over.
- **The crop's rule is as ADR-0027 has it.** Neither other rule is better on both the table-top and
  the synthetic rigs: the radius from the points keeps the whole subject and three times the
  table-top's background, where it meets its upper bound.

## Alternatives considered

- **Keep the unseen cut.** It takes under 0.1% of the surface for seconds and gigabytes on every
  pass.
- **Keep it, behind a setting.** A setting that changes nothing a person can see.
- **The radius from the dense points.** Worse on the one real set with a subject.
- **The union of balls.** Worse on the table-top and on the tall rigs.

## Consequences

- A mesh can hold surface that no photograph shows, where the Delaunay surface closes a gap.
- **The crop can take the ends of a tall or long subject shot from close**: 5 to 21% of the area on
  the synthetic rigs above.
- **The crop takes nothing where too few cameras look at one spot**: rings at several heights, each
  looking level from close, and sides shot square on. The datasheet says so.
- `CutMesh` takes 2 to 6 s and holds 2.0 to 4.7 GB, at most 342 bytes a triangle, on meshes of 5.9,
  8.8 and 14.2 million triangles (Apple M4 Pro); the memory plan has 350 bytes a triangle. Not
  measured on a node.
- `TextureMesh` on a cropped mesh is not yet run on a node.
