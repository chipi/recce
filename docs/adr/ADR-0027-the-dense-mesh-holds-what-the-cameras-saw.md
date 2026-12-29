# ADR-0027: The dense mesh holds what the cameras saw, and on request only what they looked at

**Status:** Accepted. Superseded in part by
[ADR-0028](ADR-0028-the-dense-mesh-is-cut-only-to-the-subject.md), which removes the cut of the
surface no camera sees.
**Date:** 2026-12-29
**TA anchor:** [RC-TA §contracts/agent-stage](RC-TA.md#contractsagent-stage)

## Context

The dense mesh of a pass made from photographs is a Delaunay surface. It closes gaps, and it
reaches as far as anything in the photographs' backgrounds. On a table-top set of 143 photographs
17.5% of its area lies within the median camera distance of the point the cameras look at, 41%
within 1.5 times that distance and 71% within 2 times.

The decision rests on a first measurement that reads 12% of that mesh's area as seen by no camera.
That figure is wrong: it compares cameras in the model's frame, z up, with the GLB, which is that
frame turned y up. With the two in one frame, occlusion counted, on the full dense meshes of three
real sets:

| Set | Triangles | Seen by no camera (area, triangles) | Cut to the subject |
|---|---|---|---|
| Table-top, 143 phone photographs | 5.9 million | 0.09%, 547 | 82% of the area, 26% of the triangles, lie outside it |
| Drone flight, 78 photographs | 14.2 million | none | No subject: nothing leaves |
| Courtyard, 38 DSLR photographs | 8.8 million | 0.05%, 1,430 | No subject: nothing leaves |

The meshes are those of the delivered GLB, turned back into the model's frame, their vertices
joined by position. On a sample of 100,000 faces of each, a bar of two cameras leaves out 0.3%,
under 0.1% and 0.2%.

The unseen cut creates no floating pieces: the table's mesh is in 1,291 pieces before it and 1,290
after, the courtyard's in 264 and 255.

The share of cameras that have the meeting point of the optical axes within 45 degrees of their
own is 92% on the table, 29% in the courtyard and 1% on the drone flight.

## Decision

Decided 2026-12-29 by the owner: surface that no camera sees leaves the mesh, and cropping to the
subject is a setting of the workflow.

- **The cut is a step of the stage's own, `CutMesh`, between `ReconstructMesh` and
  `TextureMesh`** (`recon/stages/mesh_cut.py`). `TextureMesh` is given the cut mesh, so no atlas
  holds texels of what left, its face budget counts what stays, and the full GLB and the viewing
  copy made from it are the same surface. The step is marked as the programs' are
  ([ADR-0023](ADR-0023-a-failed-attempts-work-is-used-again.md)); the rule's numbers are in its
  arguments.
- **A face is seen when one camera sees a point of it**: in front, inside the photograph or within
  2% of its edge, and the face the first thing on the line to it, to within 0.5% of the distance.
  The points are the centre and, where that is hidden, three near the corners. Either side counts
  and no angle is too shallow. The bar is one camera (`MIN_VIEWS`): the owner's words are "no
  camera sees", and a higher bar drops surface a photograph shows.
- **No rule for small pieces.** The measurement shows no debris of the cut's making.
- **`crop_to_subject`, `off` or `on`**, a setting of the workflow's dense step. The subject is a
  sphere about the point nearest to all the cameras' optical axes, of 1.0 times the median camera
  distance to it. There is one only where at least three quarters of the cameras have that point
  within 45 degrees of their axis, and the axes are not all alike (the least eigenvalue of the mean
  of `I - a a^T` is at least 0.05). A drone grid looking down, a walk along a corridor and cameras
  looking outward from one spot have none, and the datasheet says so.
- **Every system workflow has it off.** None of them says what its subject is. A person turns it
  on in a copy.
- **The dense point cloud is not cut.** Its points are fused from depth maps: each is an
  observation.
- **Said.** `mesh_dense_stats.cut` holds the constants and the shares of area and triangles; the
  datasheet has a line for each cut that took something.

## Alternatives considered

- **Cut by triangle size.** The faces no camera sees are of ordinary size.
- **Leave the mesh and only warn.** A product that shows surface no photograph holds claims more
  than the photographs do.
- **Crop always.** A courtyard, a room or a flight is not an object, and nothing in the
  photographs says which was meant.
- **Cut the GLB after `TextureMesh`.** It needs no run of OpenMVS on an altered mesh, and it keeps
  textures for surface that left, on the table-top most of the atlas.
- **OpenMVS's own options.** `ReconstructMesh`'s cleaning and free-space options act on the shape
  of the surface; none found in its documentation asks which camera sees a face. Not verified
  against the image's help text.

## Consequences

- `mesh/openmvs` is version 6 and needs Open3D on the node beside OpenMVS.
- `CutMesh` takes 6 to 17 s and holds 2.8 to 5.7 GB on the three meshes above (Apple M4 Pro); it is
  in the memory plan at 480 bytes a triangle
  ([ADR-0019](ADR-0019-the-dense-mesh-fits-itself-to-the-node.md)). Not measured on a node.
- **On the sets measured, the unseen cut takes under 0.1% of the surface.** What a person notices
  is the crop.
- A crop can take part of a subject that is larger than the cameras' distance to it.
- A pass made before shows its mesh as it was, uncut, with no line about a cut. A new pass makes
  the dense mesh again.
- `TextureMesh` on a cut mesh is not yet run on a node.
