# Plan: an end-to-end result worth showing (overnight, 2026-12-24)

**Status:** working plan, owner asleep. The owner's word (2026-12-23 night): the full result is not
good enough; COLMAP and Gaussian splats are must-have options; work step by step until done; the
advisor reviews each phase. Companion to [plan-matching-2026-12-23](plan-matching-2026-12-23.md).

**Test captures:** the desk (89 iPhone frames, `run-xej684`) and the living room with kitchen and
dining room (529, `run-f37hzn`), in `~/.cache/recce/phone-runs/`, never in git. Every phase ends with
renders of both, compared with the owner's photograph of the desk.

**Constraints:** Linux, Windows and macOS; copyleft tools only as external processes
(`docs/LICENSING.md`); no push to `main` and no change to the X3 Studio without the owner; work lands
on the branch `ios-capture-ui`, pushed.

## Phase 1: the LiDAR mesh, filled and textured

Keep medium-confidence depth (`--confidence 1`); project the photographs into a texture atlas
(Open3D `compute_uvatlas` and `project_images_to_albedo`, no new dependency); a full-pass option.
**Gate:** fewer holes on the desk and a texture in which the blue mat's print and the box are
readable; time stated.

## Phase 2: COLMAP, from the device poses

Write the run as a COLMAP model at the device poses; triangulate with pycolmap
(`triangulate_points`), refine with bundle adjustment holding the poses as priors; export the sparse
model and the undistorted images. This is the input both dense paths and splats need. Dense
multi-view stereo in COLMAP needs CUDA, which neither the MacBook nor the X3 has; the dense step goes
to Phase 3. **Gate:** reprojection error and track statistics on both captures; the model loads in
COLMAP's own format.

## Phase 3: Gaussian splats

A trainer that runs on all three platforms, as an external process: Brush (Apache 2.0, Rust and
WebGPU: Metal, Vulkan, DirectX) first, OpenSplat (AGPL, CPU, Metal, CUDA) as the alternative. Input:
Phase 2's model and the photographs. Output: a `.ply` splat file the Studio can show. **Gate:** a
splat of the desk that reads as the photograph; training time and size stated.

## Phase 4: dense geometry from the photographs

OpenMVS (AGPL, external process, CPU) for densify, mesh and texture from Phase 2's model, compared
with Phase 1's LiDAR mesh. **Gate:** detail the LiDAR mesh lacks (chair legs, the housings on the
desk), time stated; or a recorded reason it is not worth it.

## Phase 5: into the pipeline

The chosen products as render-agent stages behind the Studio's full pass (`mesh/textured`,
`splat/...`), with their parameters, cache keys and tests; the Studio lists them. **Gate:** one full
pass from the Studio produces them on both captures; `pytest` and `make check` pass.

## Phase 6: matching (the plan of 2026-12-23)

Partners by view overlap, then the LightGlue experiment (approved dependencies), each gated on the
two captures.

## Not tonight

Deploying to the X3 Studio, landing on `main`, the phone build with new screens: each needs the
owner's go.

## Results

### Phase 1 (2026-12-24, night)

LiDAR fused at 2 cm with confidence 1 (flying pixels and medium confidence beyond 3 m dropped),
decimated, textured by `recon.texture` (best view per face, depth check, neighbour voting, gain and
offset per photograph against the fused colours, cropped JPEGs, plain glTF materials).

| Capture | Faces | Textured | Photographs | File | Time |
|---|---|---|---|---|---|
| Desk (89) | 150,000 of 469,836 | 94.3% | 88 | 8.2 MB | 12 s |
| Living room (529) | 400,000 of 1,772,890 | 96.7% | 443 | 29.7 MB | 73 s, 5.5 GB peak |

Met: textured share at least 85%, file at most 15 MB (desk) and 50 MB (room), the mat's print and
the box readable. Not met: texturing (38 s) is slower than fusion (22 s) on the room; floors show
patches where the chosen photograph changes. Chairs and curtains are rough: the mesh, not the texture.

### Phase 2 (2026-12-24, night)

| Capture | Points | Track | Reprojection | Sim3 scale | Centres moved (median, p95) | Verified pairs |
|---|---|---|---|---|---|---|
| Desk | 10,699 | 4.17 | 1.03 px | 0.985 | 3.8 cm, n/a | 596 of 1,015 |
| Living room | 38,136 | 4.55 | 1.03 px | 1.0001 | 5.9 cm, 20.1 cm | 2,366 of 6,386 |

At the device poses the room had 25,883 points at 1.46 px. Met: the model loads in COLMAP's format
(`sparse/0`, `undistorted/`); 20,000 points on the room. Not met: 0.8 px; 20,000 points on the desk.
Whether the refined poses texture better than the device's is not measured yet.

### Phase 5, first product (2026-12-24, night)

`mesh/textured` runs between `mesh/tsdf` and `datasheet/full` in the recipe `e2e-1`; the Studio's
full pass asks for medium-confidence depth and keeps `products/mesh_textured.glb` beside the plain
mesh, which alone goes into a share. One full pass each from the local Studio through a local
server and render agent:

| Capture | Full pass | Textured mesh | Plain mesh |
|---|---|---|---|
| Desk | 17 s | 15.0 MB | 9.7 MB |
| Living room | 91 s | 29.8 MB | 36.1 MB |

The first pass failed: the agent stores inputs without a file extension and Open3D read an empty
mesh; fixed with a test. Splats (phase 3) and dense geometry (phase 4) wait on the owner. The
Studio's pages do not show the textured mesh yet.

### Refined poses for the texture (2026-12-24, night)

`scripts/texture_run.py --colmap <sparse/0>` fuses and textures at phase 2's refined poses. The
measure is the median spread of the photographs' colours at surface points two or more see, after
each photograph's gain and offset are fitted to that run's own fused colours (0..1, lower agrees
better):

| Capture | Phone's poses | Refined poses | Change |
|---|---|---|---|
| Desk, 150,000 faces | 0.0500 | 0.0470 | 6% better |
| Living room, 400,000 faces | 0.0609 | 0.0593 | 2.6% better |

Close-ups of the desk are mixed: a box label reads better with refined poses, a print on a case
reads worse. 3 to 6% does not pay for the COLMAP model (18 minutes on the living room, mostly
feature extraction); the full pass keeps the phone's poses. The measure is ours, a single number,
and not a standard one.

### Phase 6, step 3: partners by look-at point (2026-12-24, night)

`session.PARTNERS_BY = "look_at"` (`preview_run.py --partners-by`) ranks partners by the distance
between the points the cameras look at (centre plus median LiDAR depth) within 60 degrees, instead
of the nearest cameras within 90. Offline, the same code both ways:

| Capture | Partners | Confirmed | Too few tracks | No pairs | Disagrees | Points |
|---|---|---|---|---|---|---|
| Desk | centre | 83 | 4 | 1 | 1 | 10,775 |
| Desk | look_at | 83 | 4 | 1 | 1 | 10,568 |
| Living room | centre | 366 | 116 | 35 | 12 | 38,194 |
| Living room | look_at | 367 | 114 | 35 | 13 | 39,435 |

Gate not met: no-pairs stays 35, disagrees goes up by one. The default stays `centre`. The 35
unpaired photographs come in runs of consecutive frames (44 to 48, 54 to 57, 88 to 92, 211 to
220), and a look at ten of them confirms what they show: dark, blurred close-ups of curtain and sofa
fabric (44 to 91) and blank white walls, a ceiling corner and a cupboard face (213 to 250).
Nothing for any matcher to hold, so no partner choice can fix them; the phone could warn about
such frames while capturing (low texture, blur). Step 4 (LightGlue) waits on the owner's go to
install its dependencies into the project environment.
