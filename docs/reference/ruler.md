# The ruler: how a reconstruction is measured

**Ruler version 0.7** (2026-12-31). Status: seventh build; 0.7 leaves out only the point it judges
and can take each point's role, 0.6 changes how check points are read and fitted, and 0.5 added the
measurement against a reference. 0.2 followed an independent review of the first build, 0.3 added
how many cameras see the surface, and 0.4 follows an independent review of the first baseline (five
sets, three runs each). Not yet frozen.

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
  change, that happens by chance in 10% of comparisons of one figure (2 x 3! 3! / 6!), so it is a
  screen and not a proof; the size of the gap against the wider range is reported beside it. A
  table of about 30 figures therefore shows about 3 of them apart by chance, and each table says
  how many rows it held to the rule. One new run against a range of three falls outside it half
  the time and decides nothing.
- **A set with no spread is one sample.** A pass at a phone's poses solves nothing, so its three
  runs agree to within 0.1% and are one sample, not three. For such a figure the table gives the
  difference, absolute and relative, and no verdict.
- **One number per set is shown as one number.** The repeat figures come from the pairs of a set's
  runs. The table shows each as one value from three pairs, never as a range of three.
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
| 4. Own coverage | How much of each picture the mesh covers, and where it is open | Built |
| 4b. Surface agreement | Is the surface where the photographs put it | Built: against the sparse points; no figure yet from the pictures themselves |
| 4c. Views per surface | How many photographs see each part of the surface, and from how far apart | Built |
| 5. Scale | Is the size right | Built; needs known lengths |
| 5b. Against a reference | Are the cameras and the surface right | Built: reference cameras, a reference surface, surveyed check points; needs the reference |
| 6. Honesty | Does the quality report say what is true | Not built |
| 7. Cost | What it took | Built; needs the server's usage rows |
| 8. The eye | Does it look right | The picture panel is built; the scoring by a person is not |

### 1. Placement

Read from the datasheet, as the pass stated it: photographs given and placed, the share placed,
the number of pieces, the photographs the agreement check took out, the mean reprojection error
in pixels, the sparse points and their mean track length. The ruler does not compute these again.
Points seen per photograph are not measured: the Studio keeps no observations.

The reprojection error is in pixels of the picture size the pass solved at, and is not the model's
accuracy. It is read together with the number of sparse points and the track length: a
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
   the pair's median. That list is relative to the pair, so it does not compare between sets: a
   move of 1% is odd on a set whose median is 0.07% and ordinary on one whose median is 0.2%.
   Beside it stand counts that do compare: the cameras that moved by more than 1% and by more
   than 5% of the scene's size, and that turned by more than 2 and by more than 10 degrees.
4. With three or more runs each listed camera is described: "unstable in every run" when every
   pair lists it, "placed differently in" one run when only that run's pairs list it. Listed
   cameras that follow each other in the order they were taken are reported as one block, with
   its range of photographs, its count, and its median and largest difference: runs of one set
   were seen to differ by whole stretches of photographs moved together. The lists describe;
   they are not a verdict, and three runs do not prove which placement is right.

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

### 4. Own coverage

The model measured against its own photographs. It is not completeness in the field's sense,
which is recall against a scan (part 5b). A scorecard stores it under `completeness`.

- **Covered share.** From each camera, one ray per pixel: the share of the picture whose ray
  first meets a surface that faces the camera. A hole that shows the back of a far wall does not
  count as covered. Sky and far background rightly miss. Reported: median, 10th percentile and
  minimum over cameras.
- **Open boundaries.** A boundary edge belongs to exactly one triangle. Reported: the number of
  boundary loops, the longest loop and the total boundary length, both in units of the model
  box's diagonal.
- **Pieces, by area.** The number of connected components, the share of the mesh's area in
  pieces that each hold at least 1% of it, the share in the largest piece, and the number of
  pieces that together hold 90% of the area.
- **Detached area.** The share of the mesh's area in pieces that lie farther than 5% of the
  scene's size from the largest piece: fragments that float apart from the model. A count by triangles swung between runs of one set (42%, 57% and 70% in the largest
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
  the point. It is also reported at 0.5% and 1%: on the first baseline it stayed under 0.7% on
  every set, so it has not yet been seen to catch anything real. Adding surface can only bring a point nearer to the mesh, so distance alone cannot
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

### What the run was

A scorecard states whether the pass was computed from scratch, the versions the reconstruction
records for its steps, and which steps the datasheet says ran. A step that ran with no recorded
version is named: the product records the versions of two steps today, so a change in the dense
mesh or the texturing step cannot be seen from a reconstruction. Two runs count as comparable
only when the recorded versions and the set of steps that ran are the same.

At a phone's poses the share placed is not measured: the phone placed the photographs, not the
pictures. The scorecard gives the share posed and, where the reconstruction or its preview says
so, how many the pictures confirmed.

Where a reconstruction holds two meshes with different triangle counts, the summary says so: the
textured mesh is cut down to a fixed count, so "textured against plain" is not "the same
geometry with and without a texture".

### Named cameras

`--views` names photographs to look at whatever the sample is. Their picture pairs are written
at twice the size, and each is listed with its covered share and with how far the sparse points
in its own picture lie from the mesh: a camera placed in the wrong spot looks at surface its own
points do not lie on. Named cameras are not added to the sample, so that asking to look at a
camera does not change a scorecard's figures.

### 5. Scale

Given known lengths (two points in the model and the true distance in metres): the model length,
the ratio, and with two or more lengths the spread of the ratios. What the datasheet claims
about scale is reported beside it.

### 5b. Against a reference

The only part that says a result is right, not merely steady or with few holes. Three forms, each
usable alone. The scorecard states what the reference was (`--reference-kind`): a laser scan and
surveyed points are close to truth; a publisher's own photogrammetric model is a reference, not
truth.

- **Reference cameras** (`--reference-cameras`): known camera poses, as a COLMAP text model or a
  list. Photographs are matched by the name they had before the Studio numbered them. The model
  is aligned to the reference by a robust similarity, and each camera's position error is given
  in the reference's units and as a share of its scene size, and its orientation error in
  degrees, with the same bands as the repeat part (over 1% and 5%, over 2 and 10 degrees).
  Positions are read from the alignment on positions and orientations from the alignment on
  orientations: aligning on positions that lie almost in one plane inflates the orientation
  error. An alignment fitted on the cameras it judges absorbs an error common to all of them.
- **A reference surface** (`--reference-surface`): a scan or a reference mesh. Accuracy is the
  distance from points on the mesh to the reference; completeness is the distance from the
  reference's points to the mesh; each as a median, a 90th percentile and the share within 2, 5
  and 10 times the reference's point spacing, with the F-score at each, in the convention of
  Tanks and Temples. Mesh points beyond 30 spacings from any reference point are outside what
  the reference covers and are counted apart, not as errors.
- **Check points** (`--check-points`, `--check-observations`): surveyed points and their pixel
  positions in named photographs, which the pass did not use. Each point seen in two or more
  placed photographs is triangulated from the pass's cameras, and a similarity is fitted to the
  surveyed coordinates: by least squares to all of fewer than six points, else robustly. A model
  that stays more than 20% of the points' spread from them is said not to fit them. A point in one
  photograph under two names counts once. The headline figure leaves each point out of a
  least-squares fit of all the others, and gives its error in the survey's units. The residual per
  point after a fit to all of them, with its median, rms and largest, is given beside it and reads
  better than it is. A scorecard stores this part under `control_points`, and its figures as
  `reference_control_*`; the printed table calls them `reference_check_point_*`.
- **Roles** (`--point-roles`, a project's `references/check_points/roles.json`, or the word
  `default`): some points place the model and the rest check it, as in the Studio
  ([ADR-0049](../adr/ADR-0049-control-points-place-a-model-when-it-is-read.md)). The scorecard
  adds `control_points.placement`: the roles, the least-squares similarity onto every usable
  control point, the error at each check point, and each control point's error from a fit that
  left it out. With roles given, the scorecard holds no residual and no figure of a fit to every
  point, and `to_mesh` uses the placement's fit, where the placement places. The default split is made from the labels and surveyed coordinates alone: with ten
  points or fewer seen in two photographs all place the model; from eleven, a third are held back.

Seen on the first sets it ran on: on a 31-photograph room with reference cameras, the reference
named the run with a badly placed camera (4.6% of the scene, 6 degrees), which the repeat check
had only called "unstable in every run"; and for another camera the repeat check's "placed
differently in one run" pointed at the run the reference found best. A majority of runs is not
a reference. On a published survey, two of 22 surveyed points lay about 10 cm from where the
photographs put them while triangulating to a quarter of a pixel: a survey has errors too, and
the median residual is read beside the rms.

### 7. Cost

From the server's usage rows of the pass: per step the node, the seconds, the peak memory and
the attempts; the total seconds and the largest peak. Failed attempts are listed apart. The
Studio's own job record holds no times, so without the rows this part is not measured. The same
step can take very different times on different nodes, so totals compare only between passes run
on the same nodes; the summary gives the seconds per step with its node, and the seconds of the
steps that make geometry and texture apart from the total.

### 8. The picture panel

Seven views of each mesh and of the dense points, on a dark neutral ground:

- five fixed views: four from around at 35 degrees above the ground, 90 degrees apart, and one
  from straight above. They are a function of the model box, the up axis and the cameras alone,
  and the model fills 85% of each picture. "Up" is the one the pass states; where it states
  none, it comes from the cameras: the reverse of their common viewing direction where nine in
  ten look the same way (a flight looking down), else the normal of the plane their centres
  stand in, else the mean of the pictures' up. The scorecard records which rule applied and the
  angle between the up it used and the cameras' own. Where the cameras stand outside the model,
  both faces of the surface are drawn; inside a room, the faces turned away stay out, so that
  the ceiling does not hide the room. Without this, a flight shot straight down showed five
  empty views: the model was seen from underneath;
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
  leaves the own coverage figures; a hole filled with a flat patch in the wrong place raises the
  covered share and raises the hidden share;
- a pair of runs has the same figures in whichever scorecard it appears;
- one bridging triangle changes the pieces by area little;
- a missing input gives "not measured" with its reason.

The SSIM code gives the same value as scikit-image's (Gaussian weights, sigma 1.5, window 11)
to 13 decimal places on a test pair, checked once outside the test suite.

## Limits

- Every figure describes. None passes or fails a reconstruction.
- Without a reference, the figures show consistency, not truth. Size and shape need known
  lengths, check points or a scan.
- A blurred render of a flat surface scores well on SSIM: a photograph blurred by 3 pixels scored
  0.69 to 0.82 against its sharp self.
- No figure yet comes from the pictures themselves through the mesh: agreement between two
  photographs of the same surface point, which falls when the surface is at the wrong depth.
- The reference surface part has run on made-up references only; no real scan has been measured
  with it yet.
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
- On the first baseline the figures of own coverage and of surface agreement ranked best the
  run whose cameras the repeat check called into doubt. Without a reference the ruler cannot
  tell a model that is right from one with few holes.
- The medians are steady because they are medians over hundreds of cameras and thousands of
  points. What differs between runs shows in the tails: the largest camera difference, the
  blocks, the detached area.
- Tried on real data: a DSLR set of 31 photographs and five iPhone sets of 89 to 529, three of
  them at a phone's poses, in three runs each at version 0.3. Version 0.4 has run on two sets.
  Not tried: several lenses in one set, fisheye, RAW from a real camera, known lengths, two
  groups of three runs compared, daylight, a drone, under water.
