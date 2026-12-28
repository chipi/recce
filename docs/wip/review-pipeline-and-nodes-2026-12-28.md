# Two independent reviews, 2026-12-28: the render node, and the pipeline

Working note. It holds two reviews of 2026-12-28: of the render-node approach, and of the pipeline,
its concepts and how work reaches nodes. An independent advisor made both, read-only, given the
code and the documents and not the author's conclusions. The reviewer ran nothing. "Verified" means
read at the place cited; "inferred" is marked. File names and line numbers are as of that day.

## Review 1: the render-node approach

### Verdicts

| | Verdict |
|---|---|
| A | The skeleton is sound: outbound-only pull, leases, capability registration, one task a node, copyleft tools as external programs. The memory layer on top is fragile: one model with no spare measurements decides refusals, reductions and leases |
| B | "Never again on that node, unchanged" is right. "Any other node" is wrong for three or more |
| C | Hand-set constants are not the long-term answer, and online learning is not the next step: the recorded peaks are shaped by the node's limit |
| D | The protocol holds for rented nodes. Packaging, cost-blind scheduling and attempts spent by preemption do not |
| E | Missing: the cause of a kill is guessed; a memory failure is forgotten by the next pass; the tool build is not part of a result's identity; ADR-0019's lever had not run on a node |

### Findings

1. **Exit 137 is always reported as out of memory** (verified: `stages/external.py:38`, `:139-143`;
   `stages/child.py:356-360`). A `docker rm -f` or a clean-up gives 137 too. The container runs with
   `--rm`, so `State.OOMKilled` is gone. Recommendation: read Docker's verdict before removing the
   container; only a confirmed kill is a memory failure; report `step`, `limit_bytes`,
   `oom_confirmed` and `refused_before_start` as fields.
2. **The texturing model is two points through a line** (`stages/memory.py:59-66`). Its remainder is
   all assigned to picture pixels (9.4 bytes), yet half-size pictures saved 2.5 GB where the model
   predicts about 7. The refusal built on that term would refuse sets over about 430 photographs of
   2421 x 1820 on a 24 GB node with no measurement behind it. Run-to-run spread is at least 8%.
   Recommendation: texture the same meshes with half the photographs.
3. **The retry rule let three equal nodes each spend 40 minutes.** The rule recommended: the failed
   node never again; another node only if its allowance is at least 1.25 times the limit the step
   died under; the roomiest preferred; a second kill ends the task; a refusal before start spends no
   attempt. The owner added: one retry on the same node with a tighter plan.
4. **A memory failure is forgotten by the next pass** (`coordinator.py:1611-1617`, keyed by task).
   Recommendation: remember by cache key the limit that killed it; clear it when the node registers
   with a larger allowance.
5. **A reduced result is cached as if it were the asked one** (`coordinator.py:1156-1158`).
   Recommendation: do not reuse a reduced result when a live node holds the asked size.
6. **Recorded peaks cannot be learned from as they are:** one peak an attempt, per-step peaks only
   on success, drivers only when something was reduced. Recommendation: always record per step the
   drivers, the limit, the peak and the outcome.
7. **The camera-solving estimate refuses large sets on an unmeasured term** (`memory.py:30-38`); the
   same file records 149 photographs peaking at 0.8 GB where the fixed part predicts 2.9.
   Recommendation: the 529-photograph set once with one extraction thread.
8. **Tools are not part of a result's identity, and capability is probed once:** no OpenMVS
   Dockerfile is tracked; the image tag is mutable; `produced_by` has no image digest; `probe` runs
   at agent start only. Recommendation: the Dockerfile and build in the repository, the digest in
   the record, probe again before a lease or after "not installed".
9. **A small node can wait without bound for a busy roomier one** (`_left_for_roomier`).
10. **Rented nodes:** `systemctl --user` fails under a root boot script; the image must be on the
    machine before the agent starts; each lapsed lease spends an attempt, so three spot
    interruptions fail a pass; nothing ends the bill of a live machine with a dead agent; scheduling
    is cost-blind; "marked down" is keyed by machine name. Add a "level 0" run (the pasted line on a
    hand-made machine) before any adapter code.

## Review 2: the pipeline, its concepts, and how work reaches nodes

### Verdicts

| | Verdict |
|---|---|
| A | "A stage is a versioned, cached task" is right. The grain is wrong in three places: the camera solve mixes matching, placing and judging; the dense mesh mixes densify, surface and texture; the datasheet should not be a node task. The graph is written as code |
| B | Partial results: the current rule is wrong for the main case |
| C | Content-addressed blobs are right; the `sfm_tar` is the wrong unit |
| D | The cache key's formula is sound; what goes into it is wrong in both directions |
| E | Two speeds are right, two rule sets are not |
| F | Orchestration is adequate for a handful of owned machines, not for rented ones |
| G | Several concepts are named two or three ways |

### Findings

1. **With photographs only the dense mesh is required, and its failure throws away finished work**
   (`service/products.py:138-146`; `server/app.py:637-640`; `coordinator.py:2261-2287`;
   `service/fullpass.py:798-799`, `:1032-1033`). The pieces for partial delivery exist
   (`_go_on_without`, `datasheet["failed"]`). Recommendation (small to medium): after the camera
   solve every product is an extra; the pass's minimum is cameras plus datasheet.
2. **A stage's work folder is deleted when the task ends** (`agent/runner.py:716`); the four OpenMVS
   steps are one function (`stages/mesh_openmvs.py:249-290`); the lease carries `cache_key` and the
   node ignores it. Smallest change: keep the folder under the task's cache key after a failure and
   skip a step whose output and exact command line are there. Better: split into `dense`
   (InterfaceCOLMAP, DensifyPointCloud) and `mesh` (ReconstructMesh, TextureMesh).
3. **The camera solve is one task holding three things that change at different rates**
   (`sfm.py:1649-1775`); the matching database is deleted at the start of each run and is never an
   output. Recommendation (medium to large): `match`, `place`, `judge`, each with its own version.
4. **A change of the colour look redoes the camera solve:** the look pictures are its inputs
   (`coordinator.py:1129-1138`). Recommendation: `sfm/colmap` outputs the small model only;
   undistorting is a step of its own.
5. **The `sfm_tar` will not scale:** it holds every picture twice
   (`stages/sfm_colmap.py:312-314`); the server takes at most 16 GiB from a node
   (`server/config.py`, `max_output_bytes`), reached near 2,400 photographs by an estimate; one
   stream, no resume; the node that made it downloads it again for the next stage.
6. **The whole live preview document is in the camera solve's cache key** (`service/app.py:3977`,
   `fullpass.py:493-496`, `coordinator.py:1136`). Recommendation (small): send the stage only what
   it reads.
7. **The server chooses `guided` from which nodes are live,** and that choice is in the cache key
   (`coordinator.py:1151-1153`, `:1180-1189`).
8. **The two solvers use different rules:** the preview `SIMPLE_RADIAL`, 4,000 features, 20 pairs,
   1,600 px (`preview/session.py:45`, `:51`, `:572`, `:585`); the full pass by maker or file, 8,000
   features, every pair, 3,200 px (`sfm.py:1357-1373`, `:1438-1441`). EXIF becomes a focal length
   in two places. RC-04 §4.3 says the full pass uses the preview's pairs as first candidates; the
   code takes nothing from the preview. Recommendation: one shared function for lens type and
   starting focal length; the preview's outcome as evidence for the order of lens types; later the
   preview's verified pairs as matching candidates.
9. **The datasheet is a node task with two authors** (`stages/datasheet.py:555-597`;
   `fullpass.py:931-987`, `:1081-1083`). Recommendation: each stage emits its own stats; the server
   assembles the datasheet; the Studio's additions go in a file beside it.
10. **The job graph is hard-coded in many places** (`coordinator.py:162-176`, `:2343-2402`;
    `products.py:25-55`; `fullpass.py:87-99`). Recommendation: each stage declares its inputs by the
    output names of other stages; the server derives the rest.
11. **What the scheduler does not know:** predicted time is linear in photographs where matching
    grows with the square; placement ignores where blobs are and what a node costs; one task a node;
    a death counts toward the three attempts; `stays_home` is written and read by nothing.
12. **What escapes or wrongly enters the key:** working copies are re-encoded each pass; the feature
    device depends on the node; staleness compares only two stages' versions.
13. **Integrity (RFC-0022) covers bytes, not results:** a node writes the datasheet the products are
    checked against.

### Concepts named in more than one way

| Concept | Names |
|---|---|
| job | two ids, both `job-…` |
| reconstruction | reconstruction and pass |
| product | five vocabularies |
| extra | three meanings |
| `preview` | also an input name |
| recipe, step | more than one meaning each |
| render node | node, agent, worker |
| outcome | the job's state and the pass's outcome |
| RC-TA's stack table | names tools the code no longer runs |

## Decide before building more

1. What a pass must deliver at least.
2. The graph as data, then the splits.
3. What a stage version means, and the tool build in the key.
4. One set of camera rules, and what the preview hands to the full pass.
5. One id for a pass, and who writes the datasheet.
6. The large-set path before the reef set.
7. Before rented nodes: cost and data location in placement, interruption not counted as an attempt,
   `stays_home` enforced.
