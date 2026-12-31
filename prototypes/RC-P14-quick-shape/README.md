# RC-P14 — A quick shape

**Proves:** How soon after the camera solve a first grey shape can stand, by which method, and how
close it is to the finished mesh. It informs step 4 of
[PRD-0003](../../docs/prd/PRD-0003-from-photographs-to-a-finished-result.md) ("first quick, then
fine"), piece 3 of the [v3 plan](../../docs/wip/v3-plan-2026-12-26.md). It is made after Step 0.

**Proven when:** On three solved sets (a building courtyard, a drone set of a park, an indoor
table) each method is timed, with its threads and peak memory, and scored against the set's
finished dense mesh.

**Status (2026-12-31): proven.** A shape that looks like the subject takes 28 to 80 s on these
sets (OpenMVS on depth maps of 400 px or less). Shapes made from the solve's points alone take 1 to
3 s and do not look like the subject on the table set.

## Data

| Set | Photographs | Reference mesh (D) | Its job, request to done |
|---|---|---|---|
| ETH3D courtyard | 38 | 8.9 million triangles | 15 min (dense mesh only; the solve was reused) |
| ODM Aukerman park | 78, one of them a stray | 14.2 million | 64 min (solve and dense mesh) |
| Kitchen table, daylight | 143 | 4.5 million, cropped to the subject | 75 min (solve, dense mesh, crop) |

The reference meshes are the newest dense products of the project's own runs of these sets: depth
maps at half of 3,200 px, not rerun here. The job times are from the job records; they include
waiting and transfer, on a machine that was doing other work. No photograph, mesh or picture is in
the repository.

## Method

`run.sh` does one set: `solve.py` solves the photographs as a pass does (the `sfm/colmap` stage on
working copies of 3,200 px), `quick.py` makes the shapes, `score.py` scores and draws them.

```
PYTHONPATH=<src> PYTHON=<environment's python> \
  bash prototypes/RC-P14-quick-shape/run.sh <catalog set> <reference reconstruction id> <out> <docker context>
```

The crop column for the table comes from `score.py <reference> <out>/work <out>/sfm/cameras.json
<out>/results-crop --crop`, which cuts each shape as the dense stage's crop does.

| Name | What it is |
|---|---|
| A rough | `recon.rough`, today's surface: Open3D Poisson on the sparse points, trimmed where no point stands, at most 120,000 triangles |
| B Poisson 9 | The same points and normals, COLMAP's Poisson (`pycolmap.poisson_meshing`), depth 9, trim 7, no distance trim |
| B default | The same with COLMAP's defaults, depth 13, trim 10 |
| E Delaunay | OpenMVS `ReconstructMesh` straight on the sparse points, no densify |
| C 400 | `DensifyPointCloud --resolution-level 4 --min-resolution 320` (depth maps of about 400 px), `ReconstructMesh --min-point-distance 6` |
| C 800 single | `--resolution-level 3 --geometric-iters 0` (about 800 px, no geometric pass), points 6 px apart |
| C 800 / 6 | `--resolution-level 3` (about 800 px), points 6 px apart |
| C 800 / 4 | `--resolution-level 2`, points 4 px apart |

Levels 3 and 2 make depth maps of the same size: OpenMVS does not go under 640 px on the long side
unless `--min-resolution` says so. The two C 800 rows differ only in the point distance. No method
refines or textures.

Open3D's Poisson on the sparse points is what A already is, so B uses COLMAP's. COLMAP's Delaunay
meshers are not in the pycolmap wheel in use; E takes their place.

**Score.** 300,000 points are sampled on each surface and measured to the other surface. *Right*:
the share of the quick shape within a distance of D. *Covered*: the share of D within that distance
of the quick shape. The distances are 0.25, 0.5, 1 and 2% of the diagonal of D's bounding box:
about 1.2, 2.4, 4.9 and 9.7 m on the park. The courtyard and the table have no scale. D is the
finished mesh, not surveyed truth: it has holes and noise of its own.

Each shape is solved in this prototype's own solve and laid onto D by the camera positions
(median camera error: 0.03% of the diagonal or less). The fit leaves out cameras that the two solves
place apart: 6 of the courtyard's 38, and the park's stray, which the reference solve put
kilometres from the others.

## Results

A Linux machine with 32 threads and 124 GB of memory, without CUDA. The solve, the Poisson runs and
OpenMVS are limited to 12 threads; OpenMVS runs in its image with `--cpus 12`, as the dense stage
runs it. Other work used the machine (load average 3 to 11). One run of each. C and E times include
the hand-over to OpenMVS and the start of each container. "Cores" is CPU time over wall time, for C
that of the densify step.

The solve that comes before any of this, at 12 threads: 223 s (courtyard), 960 s (park), 677 s
(table).

### ETH3D courtyard (38 photographs)

| Method | Seconds | Cores | Peak GB | Triangles | Right % at 0.25 / 0.5 / 1 / 2 | Covered % |
|---|---|---|---|---|---|---|
| A rough | 1.5 | 2.4 | 0.40 | 62,000 | 68 / 86 / 96 / 100 | 52 / 67 / 77 / 86 |
| B Poisson 9 | 1.7 | 7.4 | 0.32 | 114,000 | 78 / 91 / 98 / 100 | 27 / 33 / 38 / 43 |
| B default | 4.7 | 5.2 | 0.57 | 190 | nothing left after the trim | 0 / 0 / 0 / 1 |
| E Delaunay | 1.3 | 1.8 | 0.06 | 55,000 | 71 / 89 / 96 / 97 | 58 / 74 / 84 / 91 |
| C 400 | 28 | 10.4 | 0.70 | 632,000 | 86 / 96 / 99 / 100 | 83 / 92 / 96 / 98 |
| C 800 single | 61 | 10.6 | 0.94 | 923,000 | 92 / 98 / 100 / 100 | 89 / 94 / 96 / 98 |
| C 800 / 6 | 92 | 10.8 | 1.20 | 1,223,000 | 93 / 98 / 99 / 100 | 95 / 98 / 99 / 100 |
| C 800 / 4 | 107 | 11.1 | 1.42 | 2,145,000 | 94 / 98 / 100 / 100 | 95 / 98 / 99 / 100 |

### ODM Aukerman park (78 photographs)

| Method | Seconds | Cores | Peak GB | Triangles | Right % at 0.25 / 0.5 / 1 / 2 | Covered % |
|---|---|---|---|---|---|---|
| A rough | 2.0 | 2.1 | 0.45 | 85,000 | 65 / 77 / 89 / 98 | 73 / 80 / 86 / 91 |
| B Poisson 9 | 2.0 | 7.1 | 0.36 | 188,000 | 92 / 95 / 98 / 100 | 62 / 67 / 72 / 81 |
| B default | 5.0 | 4.5 | 0.85 | 0 | empty mesh | empty mesh |
| E Delaunay | 2.1 | 2.1 | 0.11 | 83,000 | 62 / 70 / 79 / 88 | 74 / 80 / 86 / 92 |
| C 400 | 67 | 9.2 | 0.87 | 1,002,000 | 87 / 94 / 99 / 100 | 95 / 97 / 99 / 100 |
| C 800 single | 139 | 10.6 | 2.44 | 1,320,000 | 92 / 97 / 99 / 100 | 96 / 98 / 99 / 100 |
| C 800 / 6 | 206 | 10.7 | 2.55 | 1,339,000 | 91 / 96 / 99 / 100 | 98 / 99 / 100 / 100 |
| C 800 / 4 | 227 | 10.8 | 2.54 | 2,799,000 | 93 / 97 / 99 / 100 | 98 / 99 / 100 / 100 |

### Kitchen table (143 photographs)

D is cropped to the subject, so each shape is cut the same way before it is scored (the cut takes
1.2 s at most and is not in the seconds). Triangles are after the cut.

| Method | Seconds | Cores | Peak GB | Triangles | Right % at 0.25 / 0.5 / 1 / 2 | Covered % |
|---|---|---|---|---|---|---|
| A rough | 2.2 | 2.1 | 0.45 | 51,000 | 8 / 13 / 20 / 32 | 46 / 63 / 79 / 91 |
| B Poisson 9 | 2.2 | 6.5 | 0.38 | 111,000 | 11 / 16 / 25 / 43 | 48 / 62 / 76 / 88 |
| B default | 7.2 | 4.6 | 0.83 | 174,000 | 67 / 71 / 72 / 76 | 12 / 21 / 32 / 41 |
| E Delaunay | 2.7 | 2.8 | 0.12 | 56,000 | 29 / 36 / 45 / 58 | 39 / 47 / 58 / 67 |
| C 400 | 80 | 8.7 | 0.72 | 486,000 | 64 / 75 / 85 / 92 | 79 / 90 / 96 / 99 |
| C 800 single | 164 | 10.6 | 2.14 | 619,000 | 65 / 74 / 81 / 88 | 83 / 92 / 97 / 99 |
| C 800 / 6 | 236 | 10.7 | 2.28 | 661,000 | 76 / 84 / 91 / 96 | 87 / 94 / 98 / 99 |
| C 800 / 4 | 247 | 10.9 | 2.28 | 1,267,000 | 76 / 85 / 91 / 97 | 87 / 95 / 98 / 99 |

### What the pictures show

One grey picture of each shape, from one camera of the set.

- **Courtyard:** the C shapes show the wall, the arches and the ground as D does. A and B show the
  arches as faceted lumps; E smooths them nearly away.
- **Park:** A, B and E give the ground with little relief and the trees as smooth lumps. C shows
  the paths and the tree crowns; C 400 is softer than C 800.
- **Table:** A and B are balloons over the table and unreadable. E shows the table top and lumps for
  the things on it. C 400 shows the table, the things on it and the legs.

### Size on the wire

Cut to 100,000 triangles, a GLB of the geometry alone is 1.0 to 1.9 MB for every method. The
full PLY is 1 to 8 MB for A, B and E, 9 to 37 MB for C 400 and up to 104 MB for C 800 / 4.

### A Mac laptop

The courtyard's solve, A and B only, while other work held the load average near 28: A 1.4 s
(0.3 GB), B Poisson 9 1.8 s (0.34 GB). B default does not finish: COLMAP's Poisson aborts the
process ("Failed to close loop").

## What it means for step 4

| Promise | Verdict on these sets |
|---|---|
| A shape in seconds | 1 to 3 s after the solve, as an outline only. Readable on the park and the courtyard, not on the table. It cannot answer "is the shape good?" |
| A shape in about a minute | C 400: 28, 67 and 80 s. Looks like the subject; covers 90 to 97% of D within 0.5% of its size |
| A better shape in a few minutes | C 800: 1 to 4 min |
| The fine shape | By the job records 15 min (dense mesh alone, courtyard) and 64 and 75 min (with the solve) |

- **Build "quick" on C 400**: OpenMVS as the dense stage runs it, with `--resolution-level 4
  --min-resolution 320` and points 6 px apart. It is the cheapest method here whose shape is
  recognisably the subject on all three sets and covers most of D.
- **Its weak spot** is that the time grows with the number of photographs: 0.6 to 0.9 s each here,
  end to end. At that rate several hundred photographs take several minutes (not measured). It also
  needs OpenMVS where it runs.
- **The longer wait is before step 4.** The solve took 4 to 16 minutes on these sets. A step 4 that
  is quick does not by itself make the path quick.
- **For the seconds in between**, E is as cheap as A, covers more on the courtyard and reads far
  better on the table, and is worse than A on the park's "right". A carries the evidence that the
  plan of step 2 reads (`views`, `angle`, `photo`); E does not. Whether E replaces or joins A as the
  picture is open.

## Not covered

- Sets larger than 143 photographs; the growth of the time is read off three sets.
- A second run of anything: the spread of the times is unknown.
- OpenMVS built for macOS or Windows, and any phone.
- Densify limited to a box (step 3 comes before step 4 and may cut the work), fewer views per depth
  map, and a coarse shape that the fine run could reuse.
- Learned depth (Depth Anything 3, MapAnything): it needs new dependencies and weights.
- Surveyed truth: ETH3D has a laser scan, which is not used here.
- Colour, closing holes, and how a person reads these shapes; the mock-ups ask that.
