# The ruler: how a reconstruction is measured

**Ruler version 0** (2026-12-26). Status: first build, tried on two sets; not yet frozen.

The ruler is one fixed procedure that measures a finished reconstruction. Two sets, or one set
before and after a change, are compared by the same stick. It gives figures and pictures, never a
verdict: a person reads them and judges. This page is the method. The code is `src/recon/ruler/`,
and each scorecard carries the same definitions in its `definitions` block, written from the
code's own constants.

## Rules

- **One version.** A scorecard states the ruler's version. When a definition changes, the version
  changes and earlier sets are measured again.
- **No thresholds before there is data.** The first measurement of a set is its baseline.
- **Ranges, not single numbers.** A set is run three times. A change counts only when it lies
  outside the range of the three runs. Each run is started from scratch
  (`POST /api/v1/projects/{id}/full-pass` with `{"from_scratch": true}`), so that none takes
  another's camera positions or meshes.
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

## The parts

| Part | The question | State in version 0 |
|---|---|---|
| 1. Placement | How many photographs were used, and how consistently | Built |
| 2. Repeatability | Does a second run give the same cameras | Built |
| 3. Held-out views | Does the model predict photographs it never saw | Not built; "seen views" stands in |
| 4. Completeness | How much of what was photographed is there | Built |
| 5. Scale | Is the size right | Built; needs known lengths |
| 6. Honesty | Does the quality report say what is true | Not built |
| 7. Cost | What it took | Built; needs the server's usage rows |
| 8. The eye | Does it look right | The picture panel is built; the scoring by a person is not |

### 1. Placement

Read from the datasheet, as the pass stated it: photographs given and placed, the share placed,
the number of pieces, the photographs the agreement check took out, the mean reprojection error
in pixels, the sparse points and their mean track length. The ruler does not compute these again.
Points seen per photograph are not measured: the Studio keeps no observations.

### 2. Repeatability

Given other runs of the same photographs:

1. Every run is aligned to the measured one by a similarity (scale, rotation, shift) on the camera
   centres both placed. The fit is robust: least squares on triples of cameras (all of them, or
   500 random triples with a fixed seed), the fit with the least median distance wins, and it is
   refitted on its inliers.
2. For each pair of runs and each camera both placed, inlier or not: the distance between its two
   centres as a share of the scene's size, and the angle between its two orientations in degrees.
   The scene's size is the largest distance between two camera centres of the measured run.
3. Reported per pair: median, 95th percentile and maximum, and the photographs above 10 times
   the pair's median. That list is a description, not a verdict.

Also reported: the placed count of each run and its range, whether the runs used the same
photographs (by hash) and the same stage versions. Runs made by different stage versions are not
repeats of one another. Not measured where a run has no cameras of its own: at a phone's poses
every run has the same cameras by construction.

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
picture that was compared.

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
- **Pieces.** The number of connected components and the share of triangles in the largest.

The model box spans the 0.5th to 99.5th percentile of the mesh's vertices on each axis, so that
stray fragments do not set its size.

### 5. Scale

Given known lengths (two points in the model and the true distance in metres): the model length,
the ratio, and with two or more lengths the spread of the ratios. What the datasheet claims
about scale is reported beside it.

### 7. Cost

From the server's usage rows of the pass: per step the node, the seconds, the peak memory and
the attempts; the total seconds and the largest peak. Failed attempts are listed apart. The
Studio's own job record holds no times, so without the rows this part is not measured.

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
- a missing input gives "not measured" with its reason.

## Limits

- Every figure describes. None passes or fails a reconstruction.
- Without a reference, the figures show consistency, not truth. Size and shape need known
  lengths, survey points or a scan.
- PSNR and SSIM count covered pixels only. A mesh that covers less, or only easy surfaces, can
  score higher: on the desk set the blurred vertex-colour mesh scores above the sharper dense
  one. They must not rank meshes, and are read beside the covered share.
- At a phone's poses, an offset between render and photograph is camera error as much as model
  error. A reconstruction that keeps the cameras the pass refined does not have this error.
- Picture figures are sensitive to exposure and to colour under water.
- "Faces the camera" trusts the triangles' winding. It is checked on one OpenMVS mesh and one
  depth mesh.
- Splats are not rendered, so a splat gets no figure and no picture yet.
- Tried on real data: two sets, one camera each (a DSLR set of 31 photographs, an iPhone LiDAR
  set of 89). Not tried: several lenses in one set, fisheye, more than 89 cameras, RAW from a
  real camera, known lengths.
