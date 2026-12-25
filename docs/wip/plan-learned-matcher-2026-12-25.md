# ALIKED + LightGlue on ONNX: plan (2026-12-25)

Working note for version 2 (owner, 2026-12-25): a plan, not built. It is listed in the
[open items](open-items-2026-12-24.md) under "For version 2".

## Summary

- **Recommendation: route A.** Add `onnxruntime` to the node package, run COLMAP's published ALIKED and ALIKED-LightGlue ONNX files from Python, write keypoints and matches into the COLMAP database, and keep verification and mapping as they are. SIFT stays the default until the measurement below says otherwise.
- **No official pycolmap wheel runs ALIKED.** COLMAP's wheel scripts build macOS, Linux (CPU and CUDA 12) and Windows with `-DONNX_ENABLED=OFF`.
- **No node gets a GPU from this yet.** CoreML is slower than the CPU on this Mac, the x86_64 box has no CUDA GPU in use, and the DGX has no pycolmap wheel, so `sfm/colmap` does not run there today with any matcher.
- **First evidence is strong but narrow.** On 60 kitchen photographs ALIKED placed 57 in one model; SIFT made two, of 36 and 15. No ground truth.
- **The two costs are time and memory.** On the CPU, matching is far slower than SIFT, and extraction at 1600 px takes over 4 GB.

## What COLMAP and the models are

- COLMAP 3.13.0 publishes `aliked-n16rot`, `aliked-n32`, `aliked-lightglue`, `sift-lightglue` and `bruteforce-matcher` ONNX files, and ALIKED vocabulary trees ([release 3.13.0](https://github.com/colmap/colmap/releases/tag/3.13.0)).
- Support in code, from the [release notes](https://github.com/colmap/colmap/releases): **4.0.0** (2026-03-15) added ALIKED extraction, ONNX, brute-force and LightGlue matching (SIFT and ALIKED) and ALIKED vocabulary-tree retrieval; 4.0.2 fixed ALIKED in pycolmap; **4.2.0** (2026-09-01) added LoMa and the CoreML provider; 4.2.1 moved to ONNX Runtime 1.30.0. LoMa model mirrors date from 2026-11-21 ([models-loma-v1.0.0](https://github.com/colmap/colmap/releases/tag/models-loma-v1.0.0)).
- Build options: `ONNX_ENABLED` (default ON), `FETCH_ONNX` (ON), `DOWNLOAD_ENABLED` (ON) ([CMakeLists 4.2.1](https://github.com/colmap/colmap/blob/4.2.1/CMakeLists.txt)). The wheel scripts turn ONNX off: [macOS](https://github.com/colmap/colmap/blob/4.2.1/python/ci/install-colmap-macos.sh), [Linux, also used for CUDA](https://github.com/colmap/colmap/blob/4.2.1/python/ci/install-colmap-almalinux.sh), [Windows](https://github.com/colmap/colmap/blob/4.2.1/python/ci/install-colmap-windows.ps1). The two Linux wheels on PyPI (`pycolmap`, `pycolmap-cuda12`) were downloaded and inspected: no onnxruntime library in either. Neither has an aarch64 build ([pycolmap](https://pypi.org/project/pycolmap/#files), [pycolmap-cuda12](https://pypi.org/project/pycolmap-cuda12/#files)).
- Weights in an ONNX-enabled build are fetched at first use from URLs of the form `url;name;sha256` and cached; a plain local path is used as is ([resources.h](https://github.com/colmap/colmap/blob/4.2.1/src/colmap/feature/resources.h), [file.cc](https://github.com/colmap/colmap/blob/4.2.1/src/colmap/util/file.cc)).
- Fields (bound only in ONNX builds, so absent from the installed stubs): `FeatureExtractionOptions.aliked.{max_num_features=2048, min_score=0.2, n16rot_model_path, n32_model_path}`; `FeatureMatchingOptions.aliked.lightglue.{min_score=0.1, model_path}` and `.brute_force.{min_cossim=0.85, max_ratio=1.0, cross_check, model_path}` ([aliked.h](https://github.com/colmap/colmap/blob/4.2.1/src/colmap/feature/aliked.h), [bindings](https://github.com/colmap/colmap/tree/4.2.1/src/pycolmap/feature)). Default ALIKED image size is 1600 px, SIFT 3200 ([extractor.cc](https://github.com/colmap/colmap/blob/4.2.1/src/colmap/feature/extractor.cc)).
- **LoMa** is a DaD detector, DeDoDe descriptors and a LightGlue-style matcher ([paper](https://arxiv.org/html/2604.04931v1)). Code is MIT, matcher Apache-2.0 ([repo](https://github.com/davnords/LoMa)). No licence text for the weights was found ([weights release](https://github.com/davnords/storage/releases/tag/loma)). The default descriptor is 1.3 GB. Not a first candidate.

## Licences

| Item | Licence | Note |
|---|---|---|
| ALIKED code | BSD-3, (c) 2022 Zhao Xiaoming ([LICENSE](https://github.com/Shiaoming/ALIKED/blob/main/LICENSE)) | |
| ALIKED weights | Published in the same BSD-3 repository | No separate weight licence found. Trained on MegaDepth and homography pairs from Oxford/Paris and Aachen images ([paper](https://arxiv.org/html/2304.03608v2)); those datasets' terms were not reviewed |
| LightGlue code and weights, ALIKED included | Apache-2.0; SuperPoint weights alone are restrictive ([README](https://github.com/cvg/LightGlue)) | Confirmed |
| COLMAP's ONNX exports | COLMAP is BSD-3 ([COPYING](https://github.com/colmap/colmap/blob/4.2.1/COPYING.txt)) | Who exported these files, and any licence stated for the files themselves: **not verified** |
| onnxruntime, onnxruntime-gpu | MIT ([PyPI](https://pypi.org/project/onnxruntime/)) | The GPU extra pulls NVIDIA proprietary libraries |
| COLMAP C++ pre/post-processing, if ported | BSD-3 | Keep the notice in the ported module |

By these, ALIKED + LightGlue is not "restricted" in the sense of `docs/LICENSING.md`, so it can ship in the package with its notices. The open provenance point is the owner's call.

### Sizes (compressed wheels, cp312, [onnxruntime 1.32.0](https://pypi.org/project/onnxruntime/#files))

| Platform | onnxruntime | onnxruntime-gpu ([files](https://pypi.org/project/onnxruntime-gpu/#files)) | Wheels tar today |
|---|---|---|---|
| macos-arm64 | 22.5 MB | none | 187 MB |
| linux-x86_64 | 27.8 MB | 251 MB | 319 MB |
| linux-aarch64 | 23.2 MB | 312 MB | 201 MB |

Models: n16rot 3.0 MB, LightGlue 45.8 MB. onnxruntime also brings `flatbuffers`, `protobuf` and `packaging` (all new locks to approve; numpy is present). A GPU install needs CUDA 13 runtime libraries on top: cuBLAS 401/516 MB, cuFFT 166 MB, plus cuDNN (PyPI [nvidia packages](https://pypi.org/project/nvidia-cublas/)), roughly 1 GB per platform. PyPI carries an official aarch64 GPU wheel (`manylinux_2_34_aarch64`); it was not run on the DGX. [CUDA version table](https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html).

## Experiment (this Mac, load average 35 to over 100, so times are pessimistic)

onnxruntime 1.32.0, COLMAP's files (n16rot `39c423d0…a547`, LightGlue `b9a5de72…eb8d`, matching COLMAP's pins), kitchen2 at 1600 px long side.

**Model interface**

| Model | Inputs | Outputs |
|---|---|---|
| aliked-n16rot | `image` [1,3,H,W] float RGB in [0,1]; `max_keypoints` int64 scalar; `min_score` float scalar | `keypoints` [1,N,2] in [-1,1]; `descriptors` [1,N,128]; `scores` [1,N] |
| aliked-lightglue | `kpts0/1` [1,N,2] pixels; `desc0/1` [1,N,128]; `image_size0/1` [1,2] as w,h | `matches0` [N] int64 (-1 none); `mscores0` [N] |
| bruteforce-matcher | `descs1/2` [N,128]; `min_cossim`, `max_ratio` float; `cross_check` int64 | `idx0`, `idx1`, `scores` |

Processing ([aliked.cc](https://github.com/colmap/colmap/blob/4.2.1/src/colmap/feature/aliked.cc)): pad right and bottom to a multiple of 32 by edge replication; pixel = (k+1)·(padded−1)/2 + 0.5; drop points outside the unpadded image and below `min_score`.

**Pairs** (CPU, 2048 keypoints at most; inliers from two-view estimation)

| Pair | ALIKED keypoints | LightGlue matches / inliers | SIFT keypoints | SIFT matches / inliers (guided) |
|---|---|---|---|---|
| 60-61 (consecutive) | 1003 / 1245 | 311 / 300 | 2355 / 1333 | 115 / 195 |
| 22-23 (plain fronts) | 1537 / 583 | 76 / 65 | 2264 / 467 | 21 / 48 |
| 25-26 (plain fronts) | 344 / 912 | 41 / 38 | 192 / 1237 | 0 / 0 |
| 22-28 (little overlap) | 1537 / 910 | 3 / none | 2264 / 431 | 0 / 0 |

**Time and memory per part**

| Part | Time | Peak RSS |
|---|---|---|
| ALIKED, 1024 px | 0.2 to 0.4 s | 1.8 to 3.0 GB |
| ALIKED, 1600x928 | 0.4 to 1.7 s warm | 4.3 to 5.4 GB |
| ALIKED, 3200 px | 8 to 10 s | 8.6 GB |
| LightGlue, 512 / 2048 / 4096 keypoints (8 threads) | 0.05 / 0.4 / 1.8 s | 0.2 / 0.7 / 2.0 GB |
| LightGlue, 2048, 1 thread | 0.9 s | 0.75 GB |
| SIFT (8 threads) | 0.2 s per image, about 0.01 s per pair | |
| CoreML, ALIKED as MLProgram | fails to compile (`Required param 'pad' is missing`) | |
| CoreML, NeuralNetwork or LightGlue | 4 to 17 s | 8.6 to 11 GB |

Brute force gave 89, 53, 23 and 1 matches on the same pairs: LightGlue is what carries the gain.

**60 photographs (kitchen2 1-60), both exhaustive, pycolmap mapping with default options** (not the full Recce pipeline: no relaxed round, one camera group per size):

| | Models (photographs in each) | Points | Mean reprojection | Extract | Match and verify |
|---|---|---|---|---|---|
| SIFT, 8,000 features, guided | two: 36 and 15 | 5,332 | 0.88 px | 10 s | 6 s |
| ALIKED n16rot, 2,048, LightGlue | **one: 57** | 7,012 | 1.18 px | 32 s | 398 s (0.22 s a pair) |

ALIKED places 57 of the 60 in one piece where SIFT's largest piece holds 36. This is one set, one run and no ground truth: the positions are not checked, and repeated cabinet fronts could make a wrong model look complete. It does show that route A works end to end through `write_keypoints`, `write_matches` and `verify_matches`.

**What the pair cost means** (extrapolated at 0.2 to 0.4 s a pair): 149 photographs exhaustive, 11,026 pairs, 40 to 75 minutes; 2,000 photographs with retrieval, roughly 60 pairs a photograph, 7 to 13 hours. A very large set on the CPU is impractical with LightGlue; SIFT stays the choice there.

## Published performance

- ALIKED+LightGlue against SIFT+LightGlue in SfM: registration 64.1% against 22.5% (IMC24) and 88.5% against 77.7% (Niantic) ([Matcher benchmark](https://arxiv.org/html/2408.16445v2)). The SIFT side there also uses LightGlue, so it does not measure our baseline.
- Underwater: a coral review finds ALIKED generally surpasses SIFT, but nearly every method registered every image, ALIKED+LightGlue had higher reprojection error, and check-point error was better on some sites and not others ([review](https://arxiv.org/html/2502.20154v2), first 100k characters read). An ocean SfM [benchmark repo](https://github.com/neufieldrobotics/ocean-sfm-benchmark) shows ALIKED slower; its result files were not read. **No measurement on low-visibility underwater sets was found.**
- No primary low-texture comparison was found.
- LightGlue on GPU: 150 FPS at 1024 and 50 FPS at 4096 keypoints (RTX 3080); CPU 20 FPS at 512 (i7 10700K) ([README](https://github.com/cvg/LightGlue)).
- Weaknesses: n16rot "can still have difficulty on large image rotations" ([repo](https://github.com/Shiaoming/ALIKED)); large scale plus viewpoint change and uneven texture ([paper](https://arxiv.org/html/2304.03608v2)). Behaviour on repeated cabinet fronts: not measured; watch for false loop closures.
- Descriptors are 128 floats, 512 bytes a keypoint: 2,000 photographs x 2,048 keypoints = 2.1 GB, about what SIFT at 8,000 x 128 bytes takes.

## Alternatives

- **DISK + LightGlue.** Apache-2.0 code and, per LightGlue's README, matcher weights ([DISK](https://github.com/cvlab-epfl/disk)). Mature, but no COLMAP ONNX file or feature type, so we would export and own it. No reason over ALIKED now.
- **XFeat + LighterGlue.** Apache-2.0 ([repo](https://github.com/verlab/accelerated_features)), built for CPU speed, slightly below SuperPoint+LightGlue on MegaDepth. COLMAP published XFeat ONNX files under [3.12.5](https://github.com/colmap/colmap/releases/tag/3.12.5) but 4.2.1 lists no XFeat type. The candidate if CPU matching time is the blocker.
- **DeDoDe.** MIT, descriptor-G on Apache-2.0 DINOv2 ([repo](https://github.com/Parskatt/DeDoDe)). Heavy; reaches COLMAP through LoMa.
- **RoMa, MASt3R.** Dense matchers give per-pair correspondences without stable per-image keypoints, so a COLMAP database needs a merging step that we would own. RoMa is MIT with DINOv2 ([repo](https://github.com/Parskatt/RoMa)) and needs a GPU in practice; MASt3R is CC BY-NC-SA ([repo](https://github.com/naver/mast3r)), so plug-in only.
- **SuperPoint.** Restricted weights: excluded.

## Three routes

| | A: onnxruntime in Python | B: pycolmap built with ONNX | C: external COLMAP binary |
|---|---|---|---|
| Build and maintain | One module (about 250 lines): pre/post-processing, pair loop, database writes, pinned models | Our own wheels for 3 platforms (vcpkg, CUDA, CI, redo each pycolmap bump); no official ones exist | A COLMAP build per platform; official [4.2.1 assets](https://github.com/colmap/colmap/releases/tag/4.2.1) are macOS arm64 and Windows only, ONNX in the macOS one not verified; plus a second code path for database and versions |
| Added per platform | 23 to 28 MB runtime + 49 MB models | pycolmap grows by the runtime (about 11 to 14 MB compressed, [COLMAP's mirror](https://github.com/colmap/colmap/releases/tag/deps-onnxruntime-v1.32.0)), GPU build 245 to 445 MB | 80 MB and up, per platform |
| GPU: MacBook | No (CoreML slower, measured) | CoreML built in, same models, same expectation | Same |
| GPU: x86_64, no CUDA | No | No | No |
| GPU: DGX | No sfm at all without pycolmap (see step 9) | Possible: we would build aarch64 + CUDA | Possible, we build it |
| Weights | In the package | In the package, paths set | In the package, paths passed |
| Guided matching | Not with LightGlue in any route ([onnx_matchers.cc](https://github.com/colmap/colmap/blob/4.2.1/src/colmap/feature/onnx_matchers.cc)) | Same | Same |
| Risk | Drift from COLMAP's conventions; Python pair loop | Build breakage, long CI, we own a distribution | Two COLMAP versions, tool not on nodes |
| Effort | about 7.5 days (steps below) | 10 to 15 days, then upkeep | 8 to 12 days |

B is the right move later only if a GPU node or LoMa becomes worth owning a build.

**Weights delivery (A):** `dist_platforms.py` gains a pinned model list (URL, sha256), fetches into its cache like the Python tarball, and writes `models-<p>.tar` plus `MODELS`/`MODELS_SHA256` lines; `install-agent.sh` checks and unpacks it into the install directory, and copies the licence texts. The node downloads nothing from outside its Studio. The alternative, if the owner prefers not to redistribute: the Studio fetches on a person's click, verifies the sha256 and serves the same tar.

## Build plan (route A); each step ends with `CHECK: PASS`

1. **Records (0.5 d).** ADR: learned matcher via onnxruntime, models pinned by sha256. `LICENSING.md`, RC-TA.
2. **Dependency (0.5 d).** `onnxruntime` in `pyproject.toml` and `uv.lock`; `dist_platforms.py` picks it up from the lock. Check `server` package is unchanged (`SERVER_ROOTS`).
3. **`recon/learned.py` (1.5 d).** Sessions, `extract`, `match`, `verify`; write with `Database.write_keypoints` (pixel coordinates with COLMAP's +0.5 convention), `write_descriptors(FeatureDescriptors(ALIKED_N16ROT, floats viewed as uint8))`, `write_matches`; then `pycolmap.verify_matches(database, pairs.txt)`. Images and cameras are created by `pycolmap.import_images` with the same reader options as today (in the stubs; the experiment used SIFT extraction and replaced the features instead). Session options: CPU provider, arena off, memory pattern off (cut peak from about 5.4 to 4.3 GB in the probe). Unit tests with a tiny ONNX-free fake session, so CI needs no weights; a real-pair test skipped when `RECCE_MODELS` lacks the files.
4. **Stage and pipeline (1 d).** `matcher` = `sift` | `aliked-lightglue`, default `sift`, on `sfm.build` and `sfm.build_from_images`; `guided` is false for LightGlue; the relaxed round and `placement` thresholds stay, and are reported in the measurement. Stage `sfm/colmap` version 7 to 8. `Param(str, choices=…)`.
5. **Workflow setting (0.5 d).** `matcher` in the `sfm` step's settings (`_PAIRS`); `service/app.py` forwards `sfm` settings (today only `dense` and `splat`); `SFM_JOB_PARAMS` carries it at both call sites in the coordinator. UI shows the choice; no default change.
6. **Capability (0.5 d).** A node that imports onnxruntime and holds both files with matching hashes also registers `sfm/colmap+aliked-lightglue`; the coordinator leases a task with that matcher only to such nodes and says why it waits otherwise.
7. **Memory and pairs (1 d).**
   - Extraction: one session, images one at a time. `GB = fixed sfm part + 3e-6 x padded pixels` (1.8 at 1024x576, 4.3 at 1600x928, 5.6 at 1600x1200, by the probe); matching at 2,048 keypoints adds under 1 GB. No guided term. Re-measure on Linux before relying on it.
   - Size ladder: below the need at 1600, run at 1024.
   - `strategy` takes a per-matcher pair cost. At 0.4 s a pair, the 30-minute budget is exhaustive to about 95 photographs (SIFT: about 425 photographs on 14 threads by today's formula).
   - **Retrieval depends on SIFT today:** `build_vocabulary` hardcodes `FeatureExtractorType.SIFT` and reads raw bytes, which for ALIKED are floats seen as 512 bytes. Fix: `read_descriptors(i).to_float()` and build the tree with the set's own type, so nothing new ships. Fallback if recall is poor: COLMAP's 18.8 MB ALIKED tree (licence and training images not verified) or SIFT retrieval with ALIKED matching (costs a second extraction).

   Checked on the 60 photographs: with float descriptors, `VisualIndex` builds and `VocabTreePairGenerator` returns 600 pairs for 10 neighbours each, 214 of them within 3 places in capture order. Recall against the exhaustive matches was not measured; step 7 tests it.
8. **Datasheet (0.5 d).** `matching.features`, `matching.matcher`, keypoint cap, image size, model file sha256s, onnxruntime version and provider. Datasheet stage version bump. CUDA/GPU runs are not bit-identical; record the provider.
9. **Measure, then decide (1.5 d), and only then the DGX.** To use the DGX, split extraction and matching into `sfm/features` (onnxruntime only, output keypoints and matches) with mapping on a pycolmap node, or build pycolmap for aarch64. Neither is in this plan's estimate. Its 3 GB cap allows ALIKED at most at 1024 px on the CPU, with little room; GPU memory need is not measured.

## The measurement that decides the default

- **Sets:** ETH3D `courtyard`, `kicker`, `pipes` (in the local cache; `pipes` is the low-texture one), plus `facade` if unpacked; the owner's kitchen (149); at least two underwater sets with known difficulty (one clear, one turbid). Run full Recce pipeline, not the bare mapper.
- **Numbers:** photographs placed in the main model; separate pieces; median and worst camera position error (percent of scene) and rotation error after Sim(3) on ETH3D; mean reprojection error; wall time; peak memory. Three runs each, fixed seed, idle machine.
- **Win rule:** ALIKED becomes default only if (a) over the kitchen and underwater sets it places at least 5% more photographs in total, and no set loses more than 2%; (b) on every ETH3D set median position error is at most 1.1 x SIFT's and no camera is wrong beyond 2% of the scene that SIFT had right; (c) wall time at most 3 x SIFT's on the MacBook for 150 photographs. If (a) and (b) pass and (c) fails, offer it as "try learned matching" when SIFT leaves photographs unplaced.
- Tune nothing on the acceptance sets after seeing results.

## Decisions for the owner

| Decision | Recommendation |
|---|---|
| New dependency `onnxruntime` (with flatbuffers, protobuf, packaging) | Approve, CPU wheel only |
| Ship weights in the node package | Yes: BSD-3 and Apache-2.0, 49 MB, with notices. Choose opt-in download if the unverified export provenance is unacceptable |
| n16rot or n32 | n16rot first (COLMAP: faster, rotation-tolerant); n32 as a measured variant |
| GPU builds | None now. Revisit with the DGX split, after the default is decided |
| Underwater sets as the acceptance test | Yes, together with ETH3D for pose truth; the owner or friends supply them |
| Win rule thresholds | Agree before the first run |

## Not verified

- Who exported COLMAP's ONNX files and under what stated licence; the terms of ALIKED's training datasets; the licence of COLMAP's vocabulary trees and of LoMa's weights.
- Whether COLMAP's macOS zip or Docker image has ONNX.
- Anything on Linux or the DGX: no run, no memory or time figure, no GPU wheel test; which CUDA version the DGX has.
- Numeric parity of the Python processing with COLMAP's C++ (ported from its source, not compared output by output; image resize here is Lanczos in Pillow).
- Full-set behaviour on all 149 kitchen photographs, the full Recce pipeline with ALIKED, underwater imagery, pose accuracy, false matches on repeated fronts, retrieval recall.
- The speed figures were taken on a heavily loaded machine (load average 35 to over 100).
