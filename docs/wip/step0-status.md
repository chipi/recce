# Step 0 status and findings

Where the prototypes and mock-ups of [Step 0](../photogrammetry/concept/RC-brief.md) stand, and what they found.
Each prototype's README in `prototypes/` holds its full numbers and its "Not covered" list; this
page is the summary. Updated 2026-11-25; see "Resume here" for the handover. This page is a dated working note: the settled summary is the
[Step 0 close-out](../reference/step0-closeout-2026-11-27.md).

## Prototypes

| Prototype | Status | Result in one line |
|---|---|---|
| [RC-P1 Registration on every machine](https://github.com/chipi/recce/tree/main/prototypes/RC-P1-registration) | **Proven** | COLMAP and GLOMAP register kicker, courtyard and pipes on the X3, the M4 Pro and the GB10 |
| [RC-P2 The expensive stages on the GPUs](https://github.com/chipi/recce/tree/main/prototypes/RC-P2-gpu) | **Proven** | Dense depth on courtyard through CUDA on the GB10 (1,169 s) and through HIP on the X3 in a ROCm container (3,205 s, about 2.7 times slower); a gsplat splat on the GB10 |
| [RC-P3 Quality state an agent can read](https://github.com/chipi/recce/tree/main/prototypes/RC-P3-quality) | **Proven** | An agent with only three MCP read tools names the held-out region on both scenes |
| [RC-P4 Dense, mesh, texture and splat, measured](https://github.com/chipi/recce/tree/main/prototypes/RC-P4-products) | **Proven** | Courtyard dense and mesh scored with the ETH3D tool (F1 at 5 cm: 0.35 with RC-P1 poses, 0.88 with ground-truth poses); splats on garden (PSNR 27.7) and counter (29.2); textured mesh via texrecon; all seven complaint measurements have a first number (underwater colour from RC-P12, on images). The courtyard splat at 30,000 steps reaches 18.2 dB, no better than at 7,000, so steps are not the cause. The texture-side parts of measurements 1 and 4 (2026-11-25): a texel covers a median 10.2 mm on seen faces; 89% of the textured area comes from exactly one photo, 11% is hole-filled; colour difference across seams (median ΔE 2.48) is close to that inside patches (2.14) |
| [RC-P5 RAW to a consistent set](https://github.com/chipi/recce/tree/main/prototypes/RC-P5-raw) | **Proven** on one scene (pipes) | The minimal rawpy route registers 14/14 with the lowest white-balance spread and is chosen |
| [RC-P6 Mesh and splat in the browser](https://github.com/chipi/recce/tree/main/prototypes/RC-P6-viewer) | **Proven** | The RC-P4 courtyard mesh and a 1,000,000-gaussian splat load together in three.js + Spark at 59.9 fps (display-limited) in Chromium on the X3's iGPU; the Rerun export is verified with Rerun's CLI. iPhone 15 Pro (owner, 2026-11-26): 50.0 fps against 30, at 1024 px atlases, after a fix to how the page decodes them. M4 Pro (owner, 2026-11-26): 60.0, 59.9 (Chrome) and 58.8 fps (Safari) on a 60 Hz display, judged by the owner to meet 60. The splat looks poor from outside the capture positions (needles, floaters); quality is not a clause |
| RC-P7 Distribution on a large set | Deferred to the build phase | [GPU rental spec](../reference/gpu-rental-p7.md) ready. Owner (2026-11-26): important, but not piloted in Step 0 |
| [RC-P8 Learned and classical, compared](https://github.com/chipi/recce/tree/main/prototypes/RC-P8-learned) | **Proven** | MapAnything + bundle adjustment comes close to COLMAP on ETH3D and covers frames COLMAP drops on two ARKit videos, but fails without warning on two others; its metric scale is off by up to 29% (ETH3D) and 41% (ARKit). Owner's decision: an optional second route beside COLMAP, kept only after an agreement check, never the source of scale. The check (built 2026-11-25) gets 15 of 16 runs right with no wrong pass; once checked, the route keeps 1–13 frames COLMAP lacks, since on the low-texture videos the learned model is wrong and is rejected |
| [RC-P9 A robot's capture set](https://github.com/chipi/recce/tree/main/prototypes/RC-P9-robot-capture) | **Proven** on the 1.2 m fixture | Scale error 0.021% (limit 0.5%), placement error 0.18% of extent (limit 1%) |
| [RC-P10 A room from inside](https://github.com/chipi/recce/tree/main/prototypes/RC-P10-room) | **Not proven** | Against the Faro scans of three visits the TSDF mesh meets the wall-length limit (2% or 2 cm) on 183 of 190 distances; all seven failures are 1.0–1.1 m pairs in 42444858, 2.2–3.8 cm short, where the ARKit-posed reference agrees with Faro (−0.08%), so they are the mesh's own. The earlier reading that the reference explains the failures held in two rooms only and is withdrawn. Against the ARKit-posed reference (five videos): 329 of 332. Splat: walls 323 of 331 against that reference, not checked against Faro. Photos only: `recon components` reports components and breaks (1 of 5 rooms is one model). Open: the cause of 42444858's short walls |
| RC-P11 The iPhone capture app | Not started in Step 0; built since as `apps/ios/` (2026-12-22, build plan E2E-1) | Started once RC-P8 and RC-P10 showed pose priors help; it pairs with the Studio and sends photographs, and its device checks are listed in `apps/ios/README.md` |
| [RC-P12 Underwater](https://github.com/chipi/recce/tree/main/prototypes/RC-P12-underwater) | **Proven**, one clause moved | AquaMVS: the refractive model measures the board to +0.017% scale and 1.15 mm rigid RMSE, the pinhole model to −1.50% and 5.83 mm (−4.8% on one frame). SQUID: one global white balance on the RAW makes the grey patches grey at 6–19 m (median 1.4°); haze is what remains, and range-based backscatter removal raises contrast (mean 0.21 to 0.47) but tints the near charts. Ranges from our own reconstruction fail on SQUID (8 barely overlapping hazy stereo pairs: 0–1.1% of pixels pass PatchMatch's consistency check), so that clause cannot be met on this data. The open underwater benchmark is [specified](underwater-benchmark-spec.md). The "ranges from the reconstruction" clause moved to the benchmark's site scene S1 (owner, 2026-11-26) |
| [RC-P13 A structured model from a reconstruction](https://github.com/chipi/recce/tree/main/prototypes/RC-P13-structured) | **Partly proven**, closed by the owner (2026-11-27) | Added by the owner (2026-11-26): one tool-neutral description, Blender as the first tool, three segments. Room (ARKitScenes 42444793): 13 of 13 measured dimensions within 2% or 2 cm of the Faro scan, height −1.5 cm, 1.92 m² of floor tagged unknown, four agent iterations. Cave (Etna lava tube, CC BY 4.0): stations and cross-sections against the LiDAR; on covered sections 11 of 17 widths and heights within 2% or 5 cm (proposed), median −0.9 cm, p95 12 cm; the fork marked unknown. Drone (EuroSDR P4 RTK, no buildings on the site): a 2 m terrain grid against 58 survey points; as mapped with RTK only the ground reads 1.05 m low, 18 of 57 heights within the stated 2σ; after one shift from 7 control points 50 of 50 check points within it, std 0.27 m; the offset splits into the RTK frame (0.12 m, by PPK), the mapper's hold on the priors (0.26 m) and DJI's focal length (0.6% long, 0.28–0.36 m), with 0.25–0.38 m unexplained. Buildings (UseGeo Dataset-1, CC BY-NC-SA; from the providers' poses): our mapper's bend was distortion left in the "undistorted" photos; with an OPENCV lens free our own cameras land 0.26 m from the given, but the surface reads 1.11 m low (focal 1.3% long), the drone's focal-height trade again. LOD1 from a dense cloud against a tolerance fixed beforehand (f414c06) and OpenStreetMap's outlines. Not met: 31 of 49 buildings pass IoU 0.5 (80% needed); with the eaves stated (bias 0.32 m per metre of outline, calibrated on half the buildings) 30 of 31 areas within 2σ (σ a median 29% of the area), 29 of 31 heights; every mapped building is found; merged neighbours and roof-versus-wall outlines fail it |

## Findings

**Strategies.** On three scenes and three machines GLOMAP maps 3–4 times faster than COLMAP's
incremental mapper with the same pose accuracy (rotation within a few tenths of a degree, position
under a centimetre apart). GLOMAP's reprojection error is about twice COLMAP's on every scene and
machine (1.9–2.9 px against 1.1–1.3 px); the cause is not known.

**Scoring.** A camera a mapper poses without any 3D point is not part of the model. GLOMAP posed
one such photo on kicker about 47 m from its true place, and including it in the alignment turned
a 0.6° result into 13°. Every score now counts only cameras that hold points.

**Machines and builds.**
- pycolmap 4.2.1 from PyPI has no CUDA and no Linux ARM wheel. On the GB10 the conda-forge build
  (CUDA) is used through micromamba. It runs SIFT extraction and matching on the GPU, about three
  times faster than the CPU on the X3 or the M4 Pro.
- Runs on different machines give the same quality but not identical models: GLOMAP joined
  kicker's problem photo on the M4 Pro and the GB10, not on the X3.
- Registration of a 38-image scene peaks at 28 GB resident memory (courtyard, M4 Pro).
- Poisson meshing in the conda-forge pycolmap build for the GB10 aborts ("Failed to close loop"),
  even on a synthetic sphere. Delaunay meshing works and is used.
- COLMAP upstream has a HIP backend since 2026-10 (PR #4795). Built from `main` in a ROCm 7.2.4 container for gfx1151, it runs dense depth on the X3 at about 2.7 times the GB10's time, at 98% GPU use; one run aborted with a memory-aperture violation and a repeat passed (not root-caused). Nothing is installed on the host.

**GB10 GPU time.** The DGX serves production LLMs in gpu-mode `prod`, which leaves about 15 GB of
memory. Recce GPU work runs in a `free` window: by day under the owner's standing go, switched by
the Recce session, switched back to `prod` and verified by the homelab session. Dense depth needed 1.5 GB of GPU memory and a splat 6.6 GB; the machine peaked at 50 GB in use, 37 GB of it before the runs.

**Quality state.** Coverage per region is enough for an agent to find a removed region, when the
removal is local: choosing the region whose removal touches the fewest neighbours matters, since a
naive choice left 12 of 22 regions at zero coverage and the test unanswerable.

**RAW.** A minimal pipeline (rawpy, one white balance and one exposure for the whole set)
registers as well as the camera JPEGs, with the most even colour. Chemigram, as driven here,
registered 7 of 14 photos with dark, yellow-green renders; stock darktable on the same RAW files is
neutral, so the cause lies in Chemigram's presets or the recipe used. Not investigated.

**Robot capture sets.** With exact poses the model lands within 0.021% scale and 0.18% placement;
the frame conversion (OpenGL camera axes, z-up world, `{x, y, z, w}` quaternions) is checked by
render, and both wrong-convention controls fail.

**Poses decide dense quality.** On courtyard the same dense stage scores F1 0.35 at 5 cm from
RC-P1's poses and 0.88 from ETH3D's ground-truth poses; RC-P1's cameras sit a median 6.1 cm from
the truth after alignment. Pose refinement before dense is the first lever, ahead of any dense
setting. Why RC-P1's poses are that far off is not investigated.

**Splat quality.** gsplat at 30,000 steps reaches PSNR 27.7 on Mip-NeRF 360 garden and 29.2 on
counter, in line with published gsplat figures. On courtyard (7,000 steps) it stays low: 18.4 dB
from RC-P1's poses, 20.9 from ground-truth poses, so poses explain part of it; 30,000 steps from
RC-P1's poses give 18.2 dB, so the step count does not. Garden used
14.3 GiB of GPU memory, close to what `prod` mode leaves free.

**Texture.** texrecon (BSD; dependencies BSD and MPL-2.0) textures the courtyard mesh in 52 s on
the GB10; 16% of the faces are seen by no photo.

**Learned poses.** MapAnything's Apache checkpoint alone is 0.9–1.7° and 12–37 cm off on ETH3D;
bundle-adjusted from the same SIFT matches it comes close to COLMAP (0.36–0.82° relative against
0.40–0.69°). The adjustment
lets the scale drift (−41% and −74% on two ETH3D runs), so the adjusted model is anchored to
MapAnything's camera centres. On ARKitScenes it fails on one low-texture video (82° relative) and
is wrong in parts on a textured one; COLMAP registers 10–18% of the frames of the low-texture
videos. MapAnything needs 42–59 GiB of GPU memory for 90–218 views, more than `prod` mode leaves.
The agreement check (learned against each COLMAP component, within 2° relative rotation and 2% of
extent, no ground truth) passes all six ETH3D runs and rejects every broken learned model; its one
miss is a COLMAP component that is itself 13.8° off. It can confirm the learned model only where
COLMAP also registered, and on these runs the frames only the learned model has are where it fails.

**Underwater.** Refraction is a scale error, not noise: on AquaMVS a pinhole calibration is off by
−0.03% to −4.8% depending on where the board is, and a refractive model by at most ±0.28%. Colour
underwater needs the RAW: SQUID's published TIFs clip red to zero on 78–99.9% of pixels. Over 6–19 m
on the Satil wreck the colour cast is nearly one global tint, which a single white balance removes;
what changes with range is contrast (0.39 to 0.07 on the grey ramp), and the simple per-image
backscatter fit restores it unevenly, whichever model is fitted (simple or Sea-thru's form): near
the camera the deck holds no dark objects, so the dark-pixel estimate overshoots. Our own pipeline gets no depth from SQUID's few hazy stereo
pairs without the rig calibration. SQUID's chart annotations sit a few pixels off its published
undistorted images and are snapped before use.

## Mock-ups

| Mock-up | Status |
|---|---|
| [RC-M1 the run](https://github.com/chipi/recce/tree/main/mockups/RC-M1-run) (with first passes at M2 and M3) | Phase 2 done: IBM Plex, tokens, AA contrast, field shot cards; photos hang in the air with faint rays (owner feedback, 2026-11-24); the coach in Debrief (2026-11-27), **kept by the owner (2026-11-27): good to go as a prototype** |
| [RC-M2 coverage and confidence](https://github.com/chipi/recce/tree/main/mockups/RC-M2-coverage) | Phase 1 built 2026-11-27 on RC-P10's room and RC-P13's structure: light and shadow, confidence as solid and hatched, the Faro truth beside it, OKLCH ramps, the coverage glyph, the next shot. Surfaces no frame saw are 52.4 mm off Faro, those seen by 32+ frames 14.7 mm. **Owner verdict (2026-11-27): all concepts kept, finished in the build phase** |
| [RC-M3 the debrief](https://github.com/chipi/recce/tree/main/mockups/RC-M3-debrief) | Phase 1 built 2026-11-27 on ETH3D courtyard (RC-P1, P3, P4, P6), in two layers. Without AI (the default): the engine writes the debrief from templates and rules, every number with its tool call, and places each new shot by a where-to-stand rule (hand height, walked area, facing side, clear sight, a new angle). With the person's own AI connected (opt-in, OpenAI-compatible endpoint): the AI adds what the model is good for, priorities per purpose and a walking plan above the engine's text, checked by replay. An agent left to invent positions put 0 of 3 shots where a photographer can stand; with the engine's spots, 3 of 3. **Owner verdict (2026-11-27): all concepts kept** |
| [RC-M4 recipes and comparison](https://github.com/chipi/recce/tree/main/mockups/RC-M4-recipes) | Phase 1 built 2026-11-27 on ETH3D kicker and courtyard: the recipe graph forked at the node that differs (mapping), a wipe across one 3D view, what changed with a verdict by rule (or by the person's own AI, checked), and cost per stage estimated before and measured after, time and energy (the X3's package power above idle). GLOMAP maps 3.4–3.7 times faster for a quarter to two fifths of the energy; COLMAP's worst camera stays 1.9–2.2% of the scene off the truth against 3.9–10.9%. Estimates missed by −9% and +17% in time. **Owner verdict (2026-11-27): all concepts kept** |
| [RC-M6 presentation](https://github.com/chipi/recce/tree/main/mockups/RC-M6-presentation) | Phase 1 built 2026-11-27 on ETH3D courtyard (RC-P4 mesh, RC-P6 splat): a path through 8 of the 38 photos where each stop dissolves into its undistorted photo with the lens matched, a band showing how close each moment is to a photo (94% at or near one), four lighting presets (the splat cannot be relit, and the page says so), the mesh drawn where the splat does not hold, framing guides, and a link that opens the audience view with an "About this model" card. Words by rule, or drafted by the person's AI from the stop photos (one recorded call, US$0.064; 1 supported, 9 judgement, 0 unsupported). **Owner verdict (2026-11-27): all concepts kept** |
| [RC-M7 underwater](https://github.com/chipi/recce/tree/main/mockups/RC-M7-underwater) | Phase 1 built 2026-11-27 on RC-P12's data: colour in water (SQUID Satil, local only) as a wipe between the camera's view and each correction, charts scored per side, the range of every pixel, and the backscatter fit against each chart's black patch; the water lens (AquaMVS) as a switch between the refractive and pinhole models, each corner's miss drawn exaggerated, per-frame scale errors. Verdicts by rule, and the coach (rule plan, or the person's AI). **Owner verdict (2026-11-27): every concept kept; what goes into the product is decided in the build phase** |
| [RC-M5 learn](https://github.com/chipi/recce/tree/main/mockups/RC-M5-learn) | Phase 1 built 2026-11-27, synthetic by design: five mini-labs beside the primer, each with a tutor (a rule without AI, or the person's AI: one call per lab, US$0.083 for five, 33 of 51 statements number-checked, 15 judgement, 3 unsupported). **Owner verdict (2026-11-27): good to go as a prototype** |
| M8 | After RC-P11 (the phone app); not in Step 0 |

## Resume here (handover, 2026-11-25)

A fresh session starts from this page. Updated after the RC-P8 GPU window (2026-11-25, 15:15 to
17:14): no Recce process runs on the X3 or the DGX, the homelab session has switched the DGX back to
gpu-mode `prod`, and `main` holds everything finished. RC-P8's results and the 30,000-step
courtyard splat are in their READMEs.

**Tracker.** The owner follows progress on a private page,
[Recce Step 0 Tracker](https://claude.ai/artifact/L5nUn48i3hDqYkxz9frQE5), which mirrors this page.
Republish it (read it first, then publish to the same link) whenever a row here changes.

**Next, in order**

1. **RC-P10: not proven (2026-11-26).** Three Faro visits: 183 of 190 mesh distances within the limit; the
   seven failures (42444858, 1.0–1.1 m pairs, 2.2–3.8 cm short) are traced to one wall of a 1.05 m
   passage, about 1 cm from ARKit's poses there and the rest from the LiDAR surface; no room-wide bias,
   and three fusion settings leave it in place. Pose refinement (ICP or a pose graph) is the untried fix.
2. **RC-P6: proven (2026-11-26).** M4 Pro 58.8 to 60.0 fps at a 60 Hz display's ceiling, met by
   the owner's judgement; the iPhone 15 Pro 50.0 against 30. Done (bb21a28): a cleaner splat (crop to the
   capture area, reduce by contribution in the training views).
3. **RC-P13: the drone and cave segments.** The drone reconstruction is done (RC-P8, "Drone with RTK priors", 2026-11-26): RTK priors on half the photos fix scale (+0.025%) and the held-out half lands 0.31 m median from RTK with the OPENCV lens; a 0.2 m dome remains. The terrain model is built and checked (2026-11-26): the offset is split (RC-P8, "The height offset against the survey"), 0.25–0.38 m unexplained; the tolerance defaults to 2σ (configurable); the buildings segment is built on UseGeo Dataset-1 (2026-11-26): against OpenStreetMap it misses the fixed tolerance on outlines (63% of buildings pass, 80% needed); the mapper's bend is traced to the lens (2026-11-26); open are splitting houses of one roof height and the focal-height trade in nadir blocks with position priors (drone and buildings both read about 1.1 m low). The cave segment is built (2026-11-26); on the owner's tolerance (2% or 5 cm, 2026-11-27) it is not met. RC-P13 is closed as partly proven (2026-11-27).
4. **RC-P11** after RC-P8 or RC-P10 shows pose priors help. RC-P10's result (with poses and depth the
   rooms meet the wall limit; photos only, four of five split) is a finding; the owner puts it in
   context later (2026-11-25).

**Decided by the owner (2026-11-27)**

- **The cave tolerance** is 2% or 5 cm; on it the cave segment is not met (11 of 17).
- **RC-P10** stays not proven with its cause recorded; pose refinement moves to the build phase.
- **RC-P13** closes as partly proven, each segment's verdict recorded.
- **Step 0 ends** when the mock-ups (M2, M3, M4, M6, M7) have the owner's verdicts and a close-out
  report is written for RC-01 Vision. The report is written: [Step 0 close-out report](../reference/step0-closeout-2026-11-27.md) (2026-11-27).
- **AI is optional; Recce is complete without it.** Every feature works from geometry and rules
  alone and is good enough on its own. AI is opt-in: Recce is an MCP server for a person's own
  agent, and a person can bring their own AI (an OpenAI-compatible endpoint, hosted or local) to
  take features further. Recorded in the brief; the mock-ups show both states.
- **The first case: the owner's home, captured with the iPhone app** *(owner, 2026-11-27)*. The build starts with the iPhone capture app (RC-P11) and the owner photographing at home, from simpler to more complex: objects first, then a whole room. The room is the setting the robots map, so it leads into the robot use cases. Recorded in the brief.
- **Learn mode is a feature inside the product** *(owner, 2026-11-27)*: the mini-labs and their tutor (RC-M5) live in Recce beside what they explain, not as a separate face.
- **Distribution is at the front, for work in the field** *(owner, 2026-11-27)*. The owner travels with a laptop and shoots with a camera, a drone or an underwater camera, and processes the day's work after. The answer is not a stronger laptop but offloading: the laptop sends work to the owner's other machines and to rented GPUs. Running workloads on other machines, rented GPUs included, is built from the beginning and is a key part of the vision, not a later scaling step. Open problems this raises: the upload (1,500 photos at 50 MB are 75 GB), whether the RAW files need to leave the laptop at all, and how work splits between the laptop and the remote workers before anything is sent. Recorded in the brief.
- **Both: Recce Studio on the desktop, and the web** *(owner, 2026-11-27)*: the web application packaged with the local engine in Electron, for macOS and Windows; RAW processing stays local.

**Deferred by the owner (2026-11-26)**

- **RC-P7** to the build phase: important, but not piloted in Step 0
  ([spec](../reference/gpu-rental-p7.md) ready).
- **RC-P12's ranges clause** to the underwater benchmark's site scene S1. RC-P12 is otherwise
  proven. Data on the X3: SQUID Satil (MD5 matches Zenodo's) and its evaluation code, AquaMVS core
  and `data.zip` (MD5 matches). SQUID is non-commercial: develop only, never redistribute.
- **The underwater benchmark capture** (S1–S4, licence, the friend's set): decided after
  everything else in Step 0 is finished. The drone and Android dataset search is done: [report](research-drone-phone-datasets-2026-11-26.md) (2026-11-26); fetching any of it is the owner's call.

**Standing rules that carry over**

- Approved downloads and installs (user-level only): ETH3D and Mip-NeRF 360 data, MapAnything
  (Apache weights only), PyTorch, gsplat, texrecon, micromamba, Open3D, ARKitScenes subset,
  AquaMVS, SQUID, Blender, rawpy, the MCP SDK (RC-P3); three.js and Spark from a CDN and
  `rerun-sdk` (RC-P6's environment); scipy, tifffile and `opencv-python-headless` (RC-P12's
  environment). In throwaway Docker containers only (nothing on the host): CloudCompare, RTKLIB
  and `laspy` (2026-11-26). Datasets added 2026-11-26: the Etna lava tube (CC BY 4.0), two more
  ARKitScenes Faro visits, EuroSDR RPAS Phase 2/3 (CC BY 4.0) and UseGeo Dataset-1 (CC BY-NC-SA
  4.0; fetched with certificate checks off by the owner's decision, the host's certificate having
  expired in 2024). Anything else is asked first.
- **Recipes and profiles stay private (owner, 2026-11-26).** What evaluation teaches (per-device
  corrections such as a focal-length fix, calibrated uncertainty models, tuned settings per capture
  scenario, the evaluation corpus and its scores) will live as data files in a separate private
  repository, next to the owner's data; the public engine loads them from a path and falls back to
  public defaults. Not built yet; new work keeps engine code generic and tuned values separable,
  so they can move there.
- **DGX GPU windows:** standing go by day. Message the homelab session before switching; switch the
  DGX to its `free` mode with its mode-swap script; when the work's processes have exited, send it
  "done"; it switches back to `prod` and verifies both vLLMs. The unprivileged account that runs
  the jobs cannot switch modes.
- **The X3** is shared with eval-harness, which announces its test runs; heavy Recce work stays
  sequential and off cores it pins. The HIP build is the Docker image `recce-p2-colmap-hip:latest`.
- **Gate:** `make check; echo EXIT=$?` before every commit, never a filtered line; commits land on
  `main` and CI is watched to a verdict.
- Two parallel streams at most, on sonnet subagents; each writes only its own prototype folder and
  never commits.

## Open, for the owner

- The underwater benchmark capture, after the rest of Step 0 is finished (owner, 2026-11-26).
