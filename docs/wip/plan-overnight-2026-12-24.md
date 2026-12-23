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
