# The ruler: how a reconstruction is measured

**Ruler version 0.3** (2026-12-27). Status: third build; 0.2 followed an independent review of
the first, 0.3 adds how many cameras see the surface; tried on five sets; not yet frozen.

The ruler is one fixed procedure that measures a finished reconstruction. Two sets, or one set
before and after a change, are compared by the same stick. It gives figures and pictures, never a
verdict: a person reads them and judges. This page is the method. The code is `src/recon/ruler/`,
and each scorecard carries the same definitions in its `definitions` block, written from the
code's own constants.

## Rules

- **One version.** A scorecard states the ruler's version. When a definition changes, the version
  changes and earlier sets are measured again.
- **No thresholds before there is data.** The first measurement of a set is its baseline.
- **Ranges, not single numbers.** A set is run three times, each run started from scratch
  (`POST /api/v1/projects/{id}/full-pass` with `{"from_scratch": true}`), so that none takes
  another's camera positions or meshes.
- **Three runs against three.** A change is looked for by comparing three runs before with three
  runs after: it shows when the two ranges of a figure do not overlap. For a system that did not
  change, that happens by chance in 10% of comparisons (2 x 3! 3! / 6!), so it is a screen and
  not a proof; the size of the gap against the wider range is reported beside it. One new run
  against a range of three falls outside it half the time and decides nothing.
- **A figure that cannot be measured says so**, with the reason. No default takes its place.
- **The eye is kept apart.** Scores a person gives the pictures are recorded beside the measured
  figures, never mixed into them.
- **The ruler is tested itself** (see "How the ruler is tested").

## Running it

```sh
uv run recon ruler measure --reconstruction PROJECT/recce/reconstructions/rec-xxxxxx \
  --runs-dir PROJECT/runs --repeat OTHER-RUN [--repeat ...] \
  [--usage usage.json] [--lengths lengths.json] [--frame-of REFERENCE-RUN] --out OUT
```

It reads the reconstruction as the Studio keeps it (`datasheet.json`, `cameras.json`, the
products, `made_with.json`) and the project's photographs. It writes `scorecard.json`,
`panel.png`, one `panel_<mesh>.png` per further mesh, and the compared picture pairs. The same
input gives the same scorecard, byte for byte.

```sh
uv run recon ruler compare --before A1 A2 A3 --after B1 B2 B3 [--out FILE]
uv run recon ruler compare --runs A1 A2 A3
```

`compare` takes scorecards and gives, for every figure of the summary, the two ranges, whether
they overlap, and the gap divided by the wider range. With `--runs` it gives the range table of
one set. It refuses scorecards of another ruler version.

## The parts

| Part | The question | State in version 0 |
|---|---|---|
| 1. Placement | How many photographs were used, and how consistently | Built |
| 2. Repeatability | Does a second run give the same cameras | Built |
| 3. Held-out views | Does the model predict photographs it never saw | Not built; "seen views" stands in |
| 4. Completeness | How much of what was photographed is there | Built |
| 4b. Surface agreement | Is the surface where the photographs put it | Built: against the sparse points; no figure yet from the pictures themselves |
| 4c. Views per surface | How many photographs see each part of the surface, and from how far apart | Built |
| 5. Scale | Is the size right | Built; needs known lengths |
| 6. Honesty | Does the quality report say what is true | Not built |
| 7. Cost | What it took | Built; needs the server's usage rows |
| 8. The eye | Does it look right | The picture panel is built; the scoring by a person is not |

### 1. Placement

Read from the datasheet, as the pass stated it: photographs given and placed, the share placed,
the number of pieces, the photographs the agreement check took out, the mean reprojection error
in pixels, the sparse points and their mean track length. The ruler does not compute these again.
Points seen per photograph are not measured: the Studio keeps no observations.

The reprojection error is read together with the number of sparse points and the track length: a
stricter filter of outliers lowers the error while it loses points.

### 2. Repeatability

Given other runs of the same photographs:

1. Each pair of runs is aligned once, directly, by a similarity (scale, rotation, shift) on the
   camera centres both placed. The fit is robust: least squares on triples of cameras (all of
   them, or 500 random triples with a fixed seed), the fit with the least median distance wins,
   and it is refitted on its inliers. The fit's scale, inliers and error are reported. A pair's
   figures are the same in every scorecard they appear in.
2. For each camera both runs placed, inlier or not: the distance between its two centres and the
   angle between its two orientations in degrees. The distance is given in two gauges. The
   **scene's size** is twice the median distance of the camera centres from their geometric
   median, so that one misplaced camera does not set it. The **working distance** is the median
   distance from a camera to the sparse points in its picture, which is what an error means at
   the object.
3. Reported per pair: median, 95th percentile and maximum, and the photographs above 10 times
   the pair's median. With three or more runs each listed camera is described: "unstable in
   every run" when every pair lists it, "placed differently in" one run when only that run's
   pairs list it. The list is a description, not a verdict.

Also reported: the placed count of each run and its range, whether the runs used the same
photographs (by hash) and the same stage versions. A pair is marked comparable only when both
are known and equal; runs made by different stage versions are not repeats of one another, and
the summary says so beside their figures. Not measured where a run has no cameras of its own: at
a phone's poses every run has the same cameras by construction.

### 3. Seen views (the stand-in for held-out views)

For each placed photograph, or every k-th when there are more than 60:

1. The mesh is rendered from that camera by ray casting (Open3D, on the CPU, without a display)
   at a long side of 480 pixels, 3 x 3 samples per pixel, coloured from the mesh's texture or
   vertex colours.
2. The photograph is undistorted with the lens the pass solved, and sampled the same way.
3. Only pixels where every sample meets a surface facing the camera are compared.
4. Two measures, each twice. PSNR over red, green and blue. SSIM (Wang et al., 2004) on
   luminance, with an 11 x 11 Gaussian window of sigma 1.5 and the standard constants. Once raw,
   and once after a per-view, per-channel gain and offset fitted by least squares, so that a
   difference in exposure does not dominate.

Reported: per view, and over views the median and the 10th percentile, with the share of the
picture that was compared (`compared_share`).

These photographs made the model, so this part shows whether the model agrees with its own
inputs, not whether it predicts new ones. True held-out views leave out every 8th photograph
from the mesh and the splat; that needs a change in those steps and is not built.

### 4. Completeness

- **Covered share.** From each camera, one ray per pixel: the share of the picture whose ray
  first meets a surface that faces the camera. A hole that shows the back of a far wall does not
  count as covered. Sky and far background rightly miss. Reported: median, 10th percentile and
  minimum over cameras.
- **Open boundaries.** A boundary edge belongs to exactly one triangle. Reported: the number of
  boundary loops, the longest loop and the total boundary length, both in units of the model
  box's diagonal.
- **Pieces, by area.** The number of connected components, the share of the mesh's area in
  pieces that each hold at least 1% of it, and the number of pieces that together hold 90% of
  the area. A count by triangles swung between runs of one set (42%, 57% and 70% in the largest
  piece) because one bridging triangle joins two halves.

Every figure of this part improves when a mesh is closed and in one piece, right or wrong: a
hole filled with a surface in the wrong place would raise the covered share and remove a
boundary. This part says how much surface there is, not whether it is right. The next part is
its counterweight.

### 4b. Surface agreement

The camera step triangulates sparse points from the photographs, without the dense mesh. A
sample of them is kept with the cameras. For each mesh:

- **Distance.** The distance from each sparse point to the mesh, as a share of the scene's size
  and of the working distance: median, 90th percentile, and the share of points within 0.5%, 1%
  and 2% of the scene's size. Three stated levels, no threshold.
- **Hidden.** Among points that lie in at least two pictures, the share that fewer than two
  cameras can see past the mesh: a triangle stands more than 2% of the scene's size in front of
  the point. Adding surface can only bring a point nearer to the mesh, so distance alone cannot
  catch a wrong surface; a surface that stands between the cameras and the points they
  triangulated shows here. It is a lower bound.

Limits of this part: sparse points lie on texture, where a dense mesh is at its best; a point far
from the mesh is either a hole in the mesh or a wrong point of the camera step, and the figure
does not tell the two apart. Not measured where no sparse points are kept (a pass at a phone's
poses).

The model box spans the 0.5th to 99.5th percentile of the mesh's vertices on each axis, so that
stray fragments do not set its size.

### 4c. Views per surface

20,000 points are taken on each mesh in proportion to triangle area, with a fixed seed. A camera
sees a point when the point projects inside its picture, the point's triangle faces the camera
within a stated angle of head on, and nothing stands in front of it. Reported:

- the median number of cameras per point, and the share of the surface seen by fewer than 2, 3
  and 5 cameras;
- for points seen by two cameras or more, the largest angle between two of their viewing rays:
  the median, and the share under 5 and under 10 degrees. A surface seen only from nearly one
  direction has no depth.

On the 31-photograph room this gave a median of 6 cameras per point, with 19% of the surface
seen by fewer than 3; with every second camera left out the median fell to 3.

Limit: only surface that exists is sampled. Where the mesh has a hole nothing is counted, so a
capture with too few photographs shows first in the open boundaries and the covered share, and
this part is read beside them.

### 5. Scale

Given known lengths (two points in the model and the true distance in metres): the model length,
the ratio, and with two or more lengths the spread of the ratios. What the datasheet claims
about scale is reported beside it.

### 7. Cost

From the server's usage rows of the pass: per step the node, the seconds, the peak memory and
the attempts; the total seconds and the largest peak. Failed attempts are listed apart. The
Studio's own job record holds no times, so without the rows this part is not measured. The same
step can take very different times on different nodes, so totals compare only between passes run
on the same nodes; the summary gives the seconds per step with its node.

### 8. The picture panel

Seven views of each mesh and of the dense points, on a dark neutral ground:

- five fixed views: four from around at 30 degrees above the ground, 90 degrees apart, and one
  from straight above. They are a function of the model box, the up axis and the cameras alone,
  and the model fills 85% of each picture;
- two camera views, each beside its photograph: **best covered** (the camera whose picture the
  mesh covers most) and **typical** (the camera whose covered share is the median).

A hole is painted a quiet magenta. No figure is made from the colour: holes are counted as
boundary loops. With `--frame-of`, the views are taken from one reference run, so that the
panels of two runs show the same views.

## Which mesh

A reconstruction can hold several meshes: the depth mesh with vertex colours (`mesh.glb`), the
same with a texture (`mesh_textured.glb`), and the dense mesh from the photographs
(`mesh_dense.glb`). Each one present is measured under its own name. The fixed views take the
box of the first that exists, in the order the scorecard states.

## How the ruler is tested

The tests in `tests/ruler/` build a small scene with known cameras and prove:

- a reconstruction against itself differs by nothing: positions and angles are zero within
  float error, and a picture against itself has SSIM 1;
- a planted defect moves the right part and leaves the others: a group of cameras moved together
  is listed by name; a piece of the mesh removed lowers the covered share and adds a boundary
  loop; a mesh scaled by 1.1 gives a length ratio of 1.1; a colour shift lowers the raw PSNR and
  the fitted one much less;
- a patch of the mesh moved by a known distance moves the surface agreement by about that and
  leaves the completeness figures; a hole filled with a flat patch in the wrong place raises the
  covered share and raises the hidden share;
- a pair of runs has the same figures in whichever scorecard it appears;
- one bridging triangle changes the pieces by area little;
- a missing input gives "not measured" with its reason.

The SSIM code gives the same value as scikit-image's (Gaussian weights, sigma 1.5, window 11)
to 13 decimal places on a test pair, checked once outside the test suite.

## Limits

- Every figure describes. None passes or fails a reconstruction.
- Without a reference, the figures show consistency, not truth. Size and shape need known
  lengths, survey points or a scan.
- A blurred render of a flat surface scores well on SSIM: a photograph blurred by 3 pixels scored
  0.69 to 0.82 against its sharp self.
- No figure yet comes from the pictures themselves through the mesh: agreement between two
  photographs of the same surface point, which falls when the surface is at the wrong depth. No
  figure yet compares a mesh with a scan or survey points.
- Where one capture uses several lenses, the lens of a photograph is told by its focal length
  alone; two cameras of one model with different distortion cannot be told apart.
- PSNR and SSIM count covered pixels only. A mesh that covers less, or only easy surfaces, can
  score higher: on the desk set the blurred vertex-colour mesh scores above the sharper dense
  one. They must not rank meshes, and are read beside the covered share.
- At a phone's poses, an offset between render and photograph is camera error as much as model
  error. A reconstruction that keeps the cameras the pass refined does not have this error.
- Picture figures are sensitive to exposure and to colour under water.
- "Faces the camera" trusts the triangles' winding. It is checked on one OpenMVS mesh and one
  depth mesh.
- Splats are not rendered, so a splat gets no figure and no picture yet.
- Tried on real data: a DSLR set of 31 photographs and four iPhone sets of 89 to 448, two of
  them at a phone's poses. Surface agreement has run on one set only. Not tried: several lenses
  in one set, fisheye, RAW from a real camera, known lengths, two groups of three runs compared.
