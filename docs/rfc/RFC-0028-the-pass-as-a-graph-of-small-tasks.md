# RFC-0028: The pass as a graph of small tasks

> Status · Draft v0.2 · 2026-12-28 · revised after an independent review
> TA anchor · [RC-TA §contracts/agent-stage](../adr/RC-TA.md#contractsagent-stage) · §contracts/server-api · §components/server
> Related · [RFC-0003](RFC-0003-partitioning-large-registrations.md) · [RFC-0020](RFC-0020-render-agents-anywhere.md) · [RFC-0021](RFC-0021-shared-render-capacity.md) · [RFC-0022](RFC-0022-integrity-and-hostile-payloads.md) · [RFC-0026](RFC-0026-lens-port-and-the-trial.md) · [RFC-0027](RFC-0027-rented-render-nodes.md) · [ADR-0018](../adr/ADR-0018-a-guessed-fisheye-is-placed-again-as-a-normal-lens.md) · [ADR-0019](../adr/ADR-0019-the-dense-mesh-fits-itself-to-the-node.md) · [ADR-0020](../adr/ADR-0020-a-memory-failure-takes-evidence-and-a-roomier-node.md) · [reviews of 2026-12-28](../wip/review-pipeline-and-nodes-2026-12-28.md)
> Closes into · ADR (pending)
> Why this is an RFC · It changes what a task is, what a pass must deliver, what the cache key holds and which data moves between machines. Each has more than one workable answer, and a wrong grain either loses hours of finished work or spends them moving files.

In this document **decided** means an ADR or the owner has settled it, **recommended** means this RFC
proposes it and it awaits that, and **open** means no answer is proposed yet or one needs a
measurement.

## The question

A **full pass** turns a project's photographs into cameras, a point cloud, a mesh, a splat and a
**datasheet** (the report that says what the model is and what it is not). The server runs it as
**tasks** on **render nodes**. A task runs one **stage**: a versioned step whose result is stored and
reused.

How is a full pass cut into tasks, what passes between them, and what does the person get when one
of them fails?

"A stage is a versioned, cached task" holds. Three things do not:

- The grain is wrong in places. The camera solve (`sfm/colmap`) holds matching, placing and judging.
  The dense mesh (`mesh/openmvs`) holds four programs.
- The order of the stages (the **graph**) is written as code in several places.
- One failed product can throw away finished ones.

The project's own design asks for "small, idempotent, content-addressed tasks"
([architecture sketch](../photogrammetry/concept/RC-architecture-sketch.md), "Rented workers burst
the pool"), and says that "an edit re-runs only the stages downstream of it" (the same document).

## What exists (2026-12-28)

The code is described as of this date.

| What | Where | Today |
|---|---|---|
| Stages and versions | `STAGES` in `src/recon/stages/__init__.py` | `mesh/tsdf` 4, `mesh/textured` 2, `sfm/colmap` 20, `mesh/openmvs` 5, `splat/brush` 3, `datasheet/full` 23 |
| Cache key | `Stage.cache_key` | Stage name, stage version, input hashes, parameters |
| Camera solve | `build_from_images` in `sfm.py` | One task: extract, match, place, try a second lens type, test the focal length, set upright, GPS, undistort, markers |
| Its outputs | `run` in `stages/sfm_colmap.py` | `sfm_tar` (undistorted pictures and the model), `sfm_stats`, `sfm_cameras` |
| Matching database | `build_from_images` | Deleted at the start of each run; never an output. A copy is kept with a failed solve's diagnosis (`sfm_diagnosis.keep`) |
| Dense mesh | `run` in `stages/mesh_openmvs.py` | One task: InterfaceCOLMAP, DensifyPointCloud, ReconstructMesh, TextureMesh |
| OpenMVS build | `infra/openmvs/Dockerfile`, `scripts/build-openmvs-image.sh` | Tracked, pinned to a source commit, which the image carries as the label `org.recce.openmvs.commit`. Nothing reads the label |
| Work folder | `Agent._execute` in `agent/runner.py` | A temporary folder, removed when the task ends |
| Datasheet | `stages/datasheet.py`, then `service/fullpass.py` | A node task writes it; the Studio adds to it |
| Required products | `extras` in `service/products.py`, `_mark_extras` in `server/app.py` | From photographs alone, the dense mesh is required; a splat beside it is not |
| Pass outcome | `src/recon/pass_outcome.py` | `complete` or `partial`, with a `poor` mark, judged from the cameras; a failed solve fails the job |

**Being built in the same batch as this revision**, and not described further here: a pass delivers
what succeeded (ADR-0022); one shared lens and focal-length rule, with the preview's result as
evidence (ADR-0021); a retry resumes from finished steps; a memory failure is remembered across
passes; a reduced or unguided result is not reused when a better one can be made; a node checks its
tools again (ADR-0023).

## Evidence

**Nothing in this RFC was run by its author.** The figures come from the passes of 2026-12-28, from
[ADR-0018](../adr/ADR-0018-a-guessed-fisheye-is-placed-again-as-a-normal-lens.md) and
[ADR-0019](../adr/ADR-0019-the-dense-mesh-fits-itself-to-the-node.md), and from reading the code. A
figure marked *(estimate)* is not measured. A claim marked *(from the review, not re-checked)* comes
from the [reviews](../wip/review-pipeline-and-nodes-2026-12-28.md) and was not confirmed in the code.

### What 2026-12-28 showed

| Seen | Figure | What it says of the design |
|---|---|---|
| A camera solve failed at placing | 100 minutes, 80 of them matching. ADR-0018 now tries the second lens type on the kept matches, inside the same task | Matching and placing change for different reasons and cost differently |
| A dense mesh died three times in its fourth and last OpenMVS step | At about 39 minutes. Each retry redid the first three steps (27 and 4 minutes) | A step that fails takes the finished ones with it |
| Measured afterwards, per step | DensifyPointCloud 10.9 GB, ReconstructMesh 8.4 GB, TextureMesh 21.8 GB | The steps have different needs; one task has one need |
| The same pass had finished cameras and a splat | Nothing was delivered | A required product discards finished ones |
| The live preview placed 223 of 228 photographs of a set on which the full pass placed 2 | ADR-0018 | The preview's result is evidence that the full pass does not read |
| `sfm/colmap` went from version 12 to 20 | From the evening of 2026-12-27 to 2026-12-28. Each step marks every stored pass out of date (`why_stale` in `service/products.py`) | One version for a large stage is a coarse instrument |

[ADR-0020](../adr/ADR-0020-a-memory-failure-takes-evidence-and-a-roomier-node.md) (decided) replaced
the retry rule since. After a confirmed memory kill the task goes to another node only if that node
is roomier; where none is, the same node gets it **once** with a tighter plan.

### What the code shows

1. **The dense mesh is required with photographs alone**, and its failure cancels the job's other
   tasks (`_fail` in `server/coordinator.py`). The Studio also refuses a job with neither a mesh nor
   a splat (`_store_outputs` in `service/fullpass.py`). The pieces for partial delivery exist:
   `_go_on_without` and the datasheet's `failed` list.
2. **A change of the colour look redoes the camera solve.** The look pictures are its inputs
   (`_sfm_inputs`), since it undistorts them.
3. **The whole live preview document is an input of the camera solve**, so of its cache key
   (`job_inputs` in `service/fullpass.py` uploads the snapshot as `preview`). The stage reads its
   `working` block and, for a posed capture, poses.
4. **The fleet's state is in the camera solve's cache key.** The server sets `guided` (a second
   matching search) from which nodes are live (`_matching`), and it is a task parameter.
5. **The node does not read the cache key its lease carries.**
6. **The tool build is not in a result's identity.** `_producer` records the node, its build, the
   Recce version and the stage version. It records no image digest or label. A node looks for the
   image by the mutable tag `recce/openmvs:develop` (`agent/capabilities.py`). The camera stats
   record the pycolmap version; the key does not.
7. **A memory failure is remembered for one task only** (`_memory_failures`). A new pass tries the
   same node.
8. **A result reduced to fit is stored under the key of the asked one** (ADR-0019,
   "Consequences"). A tighter-plan result has no cache key (ADR-0020).
9. **Per-step figures of the dense mesh are recorded on every outcome** (ADR-0020): a finished pass
   holds them in `mesh_dense_stats`, a failed attempt keeps them with the attempt. The camera solve
   records none.
10. **A stored result is a cache hit only while its bytes are there** (`_whole`).

## Proposed design

### A. What a pass delivers at least

**Cameras and datasheet.** Every product after the camera solve can fail without failing the pass. A
first version is being built now (ADR-0022).

**The pass's outcome stays about the cameras.** `outcome` (`pass_outcome.py`) keeps its two states,
`complete` and `partial`, and its `poor` mark, and no product changes it. *Recommended.*

**Each product has its own state**, in a list of its own:

| State | Means |
|---|---|
| `made` | Made in this pass. A reduced product is `made` and carries a mark and its reason |
| `failed` | A task ran and did not finish it, with the error |
| `carried` | Taken from the previous pass, which solved the same cameras (`carry_over` does this today) |
| `skipped` | Asked for and not run: no node can make it, or what it reads was not made |
| `not asked` | Not part of this pass |

The person can ask again for one product. The earlier tasks come from the cache.

Partial delivery needs care in three places:

| Case | Today | Proposal |
|---|---|---|
| A new pass holds fewer products than the previous one | The Studio shows the newest finished pass (`latest_sheet`); what the old cameras cannot carry is said in words | *Recommended, open for the owner:* show the newest pass, with a pointer to the previous pass's product. The other choice is to show the most complete pass |
| A product added to an existing pass fails | An add is a new job (`_adding` in `service/app.py`) that asks for the held products again and stores a new reconstruction | *Recommended:* the pass is left as it is, and the failure is said on it |
| Readers that assume a mesh | `_store_outputs` refuses a result with neither mesh nor splat; a share is built from a mesh (`build_bundle` in `share/bundle.py`) | Each reader takes a pass of cameras and datasheet, or says in words that it needs a mesh |

A capture with depth has cameras from the phone before any solve, and its fused mesh is made first.
Whether that fused mesh may fail too is **open**.

### B. The graph

The graph is hard-coded in these places today:

| Place | What it holds |
|---|---|
| `server/coordinator.py`: `DENSE_PRODUCTS`, `recipe_stages` | Which stages a job runs, in order |
| `coordinator.py`: `_advance`, `_after_tsdf`, `_after_surface` | Which output feeds which next task, one branch a stage |
| `coordinator.py`: `_go_on_without`, `_settle_dense`, `_add_datasheet` | What is given up after a failure, when the datasheet starts and what it reads |
| `server/app.py`: `_mark_extras` | Which stages no pass waits for |
| `service/products.py`: `STAGE_OF`, `_STAGE_OF_PRODUCT`, `_PRODUCT_OF_STEP`, `_STEP_OF_KIND`, `_WHAT`, `extras`, `_required`, `_versions` | Product names, steps, what is required, what marks a pass out of date |
| `service/fullpass.py`: `_EXTRA_STAGES`, `_PRODUCT_KINDS`, `_store_outputs` | What a pass can do without; which outputs are fetched |
| `server/scores.py`: `_OVERHEAD_S`, `_BY_PIXELS`, `_STEP_WORDS` | Time per stage and the stage's words |

The first step is **a thin stage table**: each stage's names, its words, its product and what it
reads by name, from which the order is derived. The wiring stays code. Whether a task is
**optional** is not declared: it is derived from the products the job asks for, as `_mark_extras`
does.

A full graph as data is a later choice. A sketch, not a format:

| Stage declares | Example for the dense mesh |
|---|---|
| `reads` | `dense.scene`, `dense.cloud`, `look.pictures` or `undistort.pictures` |
| `outputs` | `mesh_dense_glb`, `mesh_dense_stats` |
| `product` | `mesh_dense` |
| `when` | The job asks for `mesh_dense` |
| `params_from` | The job's parameters this stage declares, and values copied from an earlier task |
| `job_inputs` | Which of the job's own inputs the task takes |
| `words` | "Dense mesh" (for the queue, the pass page, the failure sentence) |

The hard-coded graph does the following, and a graph as data must cover all of it:

| Behaviour | Where |
|---|---|
| Copies parameters from one task to the next (`poses`, `min_confidence`, `job_id`, `counts`, `fusion`, `workflow`) | `_after_tsdf`, `_advance`, `_add_datasheet` |
| Chooses the job's inputs stage by stage: the look pictures go to stages that read colour | `create_job`, `_sfm_inputs`, `_after_tsdf` |
| Passes the datasheet the dense parameters only of products not given up | `_add_datasheet` |
| Makes the camera solve optional when everything after it is | `_mark_extras` |
| Rewrites a queued task's parameters and cache key for unguided matching | `_make_unguided` |
| Takes no stored result for a job that asks `from_scratch` | `_add_task` |

A node that resumes finished steps also needs to know that a job asks `from_scratch`, so the lease
carries it for every task. In the tree it reaches a node only inside the datasheet task's `made_by`
(`_made_by`).

### C. The splits

| Task | What it does | Reads | Writes | Size of what moves | What a failure there leaves |
|---|---|---|---|---|---|
| `match` | Finds features and matches between pictures | Working pictures; feature and pairing settings; the lens start | The matching database | Not measured | Nothing yet |
| `place` | Places the cameras, tries the second lens type | The database; positions | A model, not yet judged; the placing facts | Not measured | The matches |
| `judge` | Tests the focal length, sets upright, applies GPS, judges the outcome | The model; the placing facts; the working pictures | The model, camera stats, camera list | Not measured | The matches and the placed model |
| `undistort` | Makes the pictures the dense stages read | The model; working pictures | Pictures, one blob each | Grows with the set; not measured | The cameras |
| `look` | The same for the colour look | The model; look pictures | Look pictures | As above | Everything but the colour |
| `dense` | InterfaceCOLMAP and DensifyPointCloud | `undistort` | The dense scene and the point cloud | Not measured (about 20 million points on the measured set) | The cameras and, for this set, a splat |
| `mesh` | ReconstructMesh and TextureMesh | `dense`; `look` or `undistort` pictures | The textured mesh and its stats | The product itself | The point cloud |
| `splat` | As today | `look` or `undistort` pictures; the model | As today | As today | Everything else |
| `datasheet` | As today, a node task | Each task's stats | The datasheet | Small | |

Each task has its own version. A change in the focal test changes `judge` and what reads its output,
never `match`.

**Not worth splitting:**

| Kept together | Why |
|---|---|
| Extraction and matching | They share the database, and extraction is the smaller part *(not measured apart)* |
| Placing and the second lens type | It is one decision; the verification it redoes took 355 s on the measured set (ADR-0018) |
| InterfaceCOLMAP and DensifyPointCloud | A format conversion; moving its output costs more than redoing it *(estimate)* |
| ReconstructMesh and TextureMesh | ReconstructMesh is about 4 minutes; a resume within the task covers it |
| One task a photograph or a pair | The sketch asks for tasks of seconds to minutes. Matching stays far above that. Cutting it is partitioning ([RFC-0003](RFC-0003-partitioning-large-registrations.md)) |

#### The first split: `dense` and `mesh`

It has one boundary, leaves the camera solve untouched (the most-changed code), and is chosen for
four reasons:

1. **The halves need different memory:** 10.9 GB and 21.8 GB measured (ADR-0019). Split, they can
   run on different nodes.
2. **The point cloud is delivered when the mesh fails.** Today the stage converts the cloud after
   TextureMesh, so a failed texturing delivers neither.
3. **The mesh half changes soon.** ADR-0019 calls the face lever a placeholder, and each change of
   it raises the stage's version, which redoes densify.
4. **The tighter plan belongs to the half that fails.** The measured deaths are in TextureMesh.
   Today the tighter share applies to every step of the stage, DensifyPointCloud included (`run` in
   `mesh_openmvs.py`), and the whole result has no cache key. Split, a kill in `mesh` leaves the
   dense result and its key as they are.

Minutes saved on a retry are not the argument. The kept work folder, which is being built, and the
same-node retry of ADR-0020 save most of the 31 minutes without a split.

Two checks come before it: that `scene_dense.mvs` opens in another folder, and how large it is.
Neither is done.

#### The lens start is a parameter of `match`

The lens type and the starting focal length are written into the database at extraction
(`_extract_groups`), and guided matching follows the geometry verified under them. So `lens`,
`camera_model` and `port` belong to `match`'s key, and a changed lens setting matches again.
The preview's evidence enters as the start it yields: a new preview matches again only where it
changes the first lens type.

*Recommended, awaiting the owner's decision.* The other choice is under "Alternatives considered".

What the splits of the camera solve save, on the set that failed on 2026-12-28:

| Next run after | `match` keyed with the lens start (recommended) | `match` without it, `place` always verifying again |
|---|---|---|
| A fix in placing or judging | About 80 minutes (the matching) | About 80 minutes, less 355 s of verification |
| A changed lens, port or camera model setting | Nothing: it matches again | About 80 minutes, less 355 s |
| Any pass | No change in matches | Fewer matches, since the second verification is not guided |

Within one pass ADR-0018's second try already reuses the matches.

#### Placing facts

Today the steps after placing read the matching database. `judge` does not get it: `place` writes a
small **placing facts** document, and `judge` reads that and never the database.

| Read from the database after placing | By | In the facts |
|---|---|---|
| Each photograph's keypoint count | `_inliers` in `build_from_images`; `_measures` in `sfm_colmap.py` | Yes |
| Verified inlier count of each pair | `_inliers`, for the reason each photograph is out | Yes |
| A photograph's camera id, for video groups | `_video`, through `_camera_id` | Yes |
| Keypoints, inlier counts, two-view configurations, cameras of a failed placing | `sfm_diagnosis.counts` | No: `place` writes the diagnosis |
| The database file of a failed placing | `sfm_diagnosis.keep` | No: it stays with `place` |

The facts also carry what `place` holds in memory and `judge` uses: the turning pairs, the refused
and the relaxed photographs, the other pieces (their photographs and point counts), the priors, the
camera groups, what matching did (strategy, pairs, guided) and the second lens type where it was
taken. `turning_pairs` and the refinements `_extend` and `_place_again` read the database too; they
are part of `place`.

#### Cameras, undistortion and markers

- A pass's cameras document (`sfm_cameras`) is written today from the **undistorted** model
  (`_cameras_document` in `run`). After the split, `judge` writes it, so a failed `undistort` still
  delivers cameras. A failed placing delivers its diagnosis cameras from `place`, as `_from_images`
  does today.
- Printed markers are read in undistorted pictures (`_scale_by_markers`), and their scale changes
  the model, the cameras and what `_settle_gps` says. So the scale's owner is decided **before** the
  undistort split (open, and it blocks step 5):

| Choice | What it means | What it costs |
|---|---|---|
| `judge` decides the scale | It finds the markers in the working pictures and undistorts their corners through the camera model. Every later document is in final units | `markers.locate` takes pinhole projections today, so it changes |
| `undistort` decides the scale | It writes the scaled model and cameras, which replace `judge`'s | A failed `undistort` delivers cameras of arbitrary size although the photographs show markers |

With either choice, `judge`'s cameras document states the intrinsics of the undistorted model, or
readers handle a distorted one. Which, is designed with the choice.

### D. Intermediates and resuming

**Being built now (ADR-0023):** a retry skips finished steps. It helps only the node that did the
work.

| Intermediate | Where (recommended) | Found by | Kept |
|---|---|---|---|
| Matching database | On the node, a copy taken after matching and before placing (placing can replace the database) | A step key of its own (step 1); `match`'s cache key from step 6 | Under the node's cache cap. On the server only once a second node needs it |
| Dense scene and cloud | A task's outputs, so on the server from step 3 | `dense`'s cache key | The cloud as a product stays with the pass; the scene's time limit is open |
| Undistorted pictures | One blob a picture, on the server | `undistort`'s cache key | They can be made again from the model |
| Steps within a task | The node's work folder | The task's cache key and the exact command line | As the fix being built decides |

The architecture sketch puts decoded and developed images, features, matches, depth maps and
intermediate clouds in a **cache** class: content-addressed, recomputable and evicted least recently
used under a per-machine cap
([§8, "Storage and retention"](../photogrammetry/concept/RC-architecture-sketch.md)). This RFC agrees
that each intermediate is recomputable and the matching database stays per machine. It differs for
what a second node reads: that is a task output on the server, with a time limit.

**Expiry never changes a result.**

- A cache hit needs the **recorded hash** of an intermediate, not its bytes. Today `_whole` asks for
  the bytes, so this changes.
- An intermediate is made again only when a task that reads it must run.
- A remade intermediate with another hash gives its readers another key, so they run; no stored
  result is relabelled.

Other rules:

- A node that made an output keeps it in its cache. Today an upload leaves no cached copy, so the
  same node downloads it again for the next stage.
- **Who may read:** the member whose job made it, and a node holding a lease that names it.
- **Never** in a share, an export or a project archive. A database and undistorted pictures are
  derived from the photographs and are as private as they are.
- Removing a job or a project removes them. They count against the member's storage.

### E. Versions, the cache key and reuse

**One version a task.** The same inputs and parameters give a result that is as good under the same
version. A change in how a result is made changes it. A change of words or of a report does not.

- **A test guards it** *(recommended)*: each stage lists its source modules, the test hashes them,
  and it fails when they change without a version change.
- **Stats documents carry numbers and codes; the assembler writes the sentences.** Today stats carry
  sentences: `warning` and `outcome.reasons` in `sfm_stats`, `warning` in `mesh_dense_stats`
  (`dense_reduced`), which the server reads out as the job's warnings.

**One rule for reuse:** a stored result serves a later job only if nothing better could be made now.

| Result | Cache key | Served again |
|---|---|---|
| As asked | The task's key | Always |
| Reduced to fit (ADR-0019) | The task's key, with a reduced mark | Only where no live node holds the asked size, with its statement. Being built |
| Tighter plan, after a memory kill (ADR-0020) | None | Never (decided) |

- An **unguided** result is treated as a reduced one: it is served only where no live node can match
  guided.
- A **reduced mark follows downstream**: a product made from a reduced input carries the mark.
- The **feature device** (CPU or GPU) is recorded in the result. Today only `sift_on_cpu` is, for a
  thorough search on a node with a GPU.

**The tool build.**

| Tool | Proposal |
|---|---|
| pycolmap, Open3D | Pinned by the lock file; a change of the pin changes the version of the stages that use it, checked by the test |
| OpenMVS as an image | The stage declares the build it expects. The image carries its source commit as a label today; a hash of the whole recipe covers the rest. A node with another build is behind, as with an older stage version |
| Brush | The same rule, on its pinned release |
| Programs on `PATH` | **Open.** They carry no label, so no build is known |
| Every result | The image digest and tool versions in `produced_by` |

The server computes the key before it knows the node, so a node's digest cannot be in the key at
queue time. The declared build can. An image built twice from one recipe can differ by digest, so
the key holds the recipe's hash and the record holds the digest.

**What leaves the key:**

| Leaves | Why | When |
|---|---|---|
| The whole preview document | A new preview redoes a solve that reads almost none of it | Among the owner's small fixes; not in the tree |
| The fleet's state in `guided` | Which node is switched on is not a property of the set | With the reuse rule above |
| The look pictures, from the solve | Colour does not move cameras | With the `look` task |

**A memory failure is remembered across passes**, by cache key and node: the step, the memory limit
and whether the kill was confirmed. Being built.

**What a change invalidates after the split:**

| Changed | Run again | Kept |
|---|---|---|
| Lens, camera model or port setting; `match` | All | |
| `place` | `place` and all after it | `match` |
| `judge` | `judge` and all after it, where the model's bytes change | `match`, `place` |
| `look`, or the colour recipe | `look`, `mesh`, `splat` | `match` to `undistort`, `dense` |
| `dense` | `dense`, `mesh` | The rest |
| `mesh` | `mesh` | The rest |
| The datasheet's words | The datasheet | Every product |

Two conditions for this table to hold:

- A task's output is **byte-stable**: the same result gives the same hash. A tar file records file
  times, so today's `sfm_tar` changes its hash on every run. One blob a picture, with no times,
  avoids it. Whether a rerun of placing gives identical bytes is not measured.
- "Out of date" compares every task's version. Today `_versions` compares `mesh/tsdf` and
  `sfm/colmap`.

### F. An output set, by a protocol version

The protocol's shape stays (pull, leases, one task a node). Its payloads change, so it gets a new
protocol version. Three rules of today do not fit one blob a picture:

| Today | Where |
|---|---|
| A completion holds at most 64 outputs | `complete` in `server/app.py`, `_MAX_LISTED` |
| Output names are fixed by the stage | `Stage.output_problems` |
| A node fetches only the blobs its lease names | `may_read` in `server/app.py` |

So an output of one blob a picture is a **described output set**: one output that names a document
listing its members. A lease that reads it **names the members**, and the node's right to fetch
stays what the lease says.

### G. One set of camera rules, two speeds

The **preview** (fast, on the Studio while photographs arrive) and the full pass follow different
rules in the tree:

| | Preview (`preview/session.py`) | Full pass (`sfm.py`, `stages/camera_meta.py`) |
|---|---|---|
| Camera model | `SIMPLE_RADIAL`, always | By lens name, maker and port |
| Features | 4,000 | 8,000 |
| Pairs | 20 partners a photograph | Every pair while it fits the time limit, else by order and retrieval |
| Working size | 1,600 px | The pass's working size: by default 3,200 px from photographs alone and 1,600 px with depth, from 640 to 8,192 px (`_working_size` in `service/fullpass.py`); features are sought at no more than 3,200 px |
| Focal length from EXIF | `service/calibration.py`: over the frame's diagonal | `focal_pixels`: by the long side, or the maker's native frame |

The two speeds are right. The two rule sets are not. One shared rule and the preview's result as
evidence are being built (ADR-0021). Beyond that:

- **Later, the preview's verified pairs** are the first matching candidates.
  [RC-04 §4.3](../photogrammetry/concept/RC-04-technical-architecture.md) says this already; the
  camera solve takes no pairs from the preview.
- **Never as truth.** No preview pose or focal length is held in the full solve on the strength of
  the preview alone.
- **When the two disagree badly**, the datasheet says so in words. The threshold is open. The
  preview knows no fisheye and no port ([RFC-0026](RFC-0026-lens-port-and-the-trial.md)), so its
  success does not prove a lens.

### H. The large-set path

Sets of thousands of photographs are the case the project is built for.

**The first large-set result is cameras only** (decided by the owner, 2026-12-28): a workflow asks
for cameras and datasheet first, and products are added afterwards with the existing add path. It
needs one change: today `_products` in `server/app.py` refuses a job without depth that asks for
neither a dense mesh nor a splat.

**Dense products for thousands of photographs need the scene cut into regions.**
[RFC-0003](RFC-0003-partitioning-large-registrations.md) covers cutting the registration; no RFC
designs the cut of the dense stages.

**The first measurement** is one camera solve on the largest set at hand, recording peak memory, the
database's size and the time of each step. The solve's memory estimate
(`stages/memory.py`: 1.4 GB plus 0.01 GB a photograph for mapping, adjustment and undistortion) is
marked **not measured** in the code.

| What breaks | Where it comes from | Helped by |
|---|---|---|
| Texturing memory: a 24 GB node refuses over about 430 photographs of 2421 x 1820 *(estimate, on a term with no measurement behind it; from the review, not re-checked)* | `memory.py`, ADR-0019 | Measuring the term; `mesh` on a roomier node while `dense` runs elsewhere. Not the need itself |
| The camera solve's memory estimate refuses large sets on an unmeasured term | `memory.py` | The measurement above |
| The 16 GiB limit on one output of a node (`max_output_bytes`): reached near 2,400 photographs *(estimate, from the review)* | `sfm_tar` holds the undistorted pictures, twice where there is a colour look | One blob a picture |
| One stream a file, no resume: a failed download or upload starts from the first byte | `_download` and `upload` in `agent/runner.py` | Small files: a lost transfer costs one picture. A resume for large products |
| Working copies re-encoded on every pass | `job_inputs` | Keeping them by recipe and size, as renditions are kept |
| Every pair is matched only up to the time limit and never beyond 200,000 pairs; past that, pairs are chosen by order and retrieval | `strategy` in `sfm_pairs.py` | Already there; its quality on large sets is not measured |
| The 24-hour limit of the camera solve; 12 hours for the dense mesh and the splat | `STAGES` | A limit for each split task. Matching itself needs RFC-0003 |
| The node that made a file downloads it again | The agent's upload | It keeps the copy (section D) |

### Not in this RFC: its own RFC later

**The server assembles the datasheet.** The reason first: a node must hold the server's version of a
stage, or it refuses the task (`_check_version` in `agent/runner.py`). The datasheet is a node stage
(`datasheet/full`, version 23), so **every change of its wording needs every node updated** that
might write it.

What that RFC has to carry:

- The Studio writes into the datasheet today: `_describe` and `_place_on_map` in
  `service/fullpass.py`, `add_points`, `add_mesh_view` and `carry_over` in `service/products.py`,
  and `record_provenance` in `service/renditions.py`.
- Readers take those fields from it: the Studio's phone copies pick products by the datasheet's
  `kind` (`service/phone_copies.py`), and a share prints its `limits` (`about_lines`).
- A server-assembled datasheet therefore needs **one merge function** of the server's document and
  the Studio's additions, which every reader uses.
- A node writes today the document its own products are checked against;
  [RFC-0022](RFC-0022-integrity-and-hostile-payloads.md) covers bytes, not results.

### Not built now

- One id for a pass: the Studio and the server each make a `job-…` id, and both stay.
- Renaming "job" and "reconstruction" to "pass" where the person does not see them.
- One name list for products in place of the five in use.
- "Optional stage" in place of the three meanings of "extra".
- "Working document" for the snapshot a job calls `preview`.
- "Node" to a person and "agent" for the program, wherever "worker" appears.
- A fix of RC-TA's §stack/dense row, which names PatchMatch, mvs-texturing and gsplat while the code
  runs OpenMVS and Brush. It needs its own change.
- Cost and data location in placement, and interruption not counted as an attempt. They come before
  rented nodes ([RFC-0027](RFC-0027-rented-render-nodes.md)).
- Partitioning of matching, placing or the dense stages.
- One task a photograph.
- A workflow editor or canvas over the graph.
- Enforcing `stays_home` in placement: it is written and nothing reads it. It belongs to RFC-0027.

## Order of building *(recommended)*

Every step leaves the product working and stored passes readable. A retired stage name stays in the
registry, since the server reads `STAGES[...]` for the stage of a stored task row. Each change of
the database schema or the protocol has its rollback written first.

| Step | Holds | Proves |
|---|---|---|
| 0 | The fixes in the current batch | A failure keeps finished work |
| 0b | Golden tests on today's code: job to tasks, inputs, parameters, keys, optional marks, the states after each failure, `from_scratch`, `add` | The later steps change only what they mean to |
| 1 | The matching database kept on the node under a step key of its own: pictures, feature settings, pairing, guided, lens start, pycolmap version and a match-code version. Not the task's cache key. No protocol change | A change to placing or judging does not redo matching |
| 2 | A thin stage table: names, words, product, optional. The order is derived; the wiring stays code | The golden tests pass unchanged |
| 3 | Dense points and mesh as two tasks beside the old stage, switched by a setting, reading today's camera-solve output unchanged | A mesh retry on any node; a point cloud without a mesh |
| 4 | The build identity in key and record; the version guard test; reduced marks downstream | A result says what made it |
| 5 | `undistort` and the colour look apart; the output set; markers decided | A colour change keeps the solve; no single large file |
| 6 | `match`, then `place` and `judge`, as server tasks, only when a second solving node or a rented node needs it | A solve resumes on another node |
| 7 | The datasheet assembled by the server (its own RFC) | A wording change needs no node update |

- Step 1 is built: [ADR-0025](../adr/ADR-0025-a-node-keeps-the-matching-database.md).
- Stored passes are read as they are: product names and the datasheet's format stay. Their cache
  keys do not match the new tasks, so a product added to an old pass can need its camera solve
  again. Whether `dense` reads an old `sfm_tar` to avoid that is open.
- A node of an older build is not handed the new stages, as with an older version today.

## Alternatives considered

| Alternative | What it gives | Why it is not the proposal |
|---|---|---|
| Keep the stages opaque and only add resume | The smallest change; no new intermediates | Resume holds on one node only. The colour look still redoes the solve, the hungriest step still sizes the whole stage, and `sfm_tar` still hits its limit. It is step 0 and stays inside each task |
| The lens start left out of `match`: `place` always verifies again under the lens it wants | A changed lens setting keeps the features and raw matches | Verification is not guided, so every pass gets fewer matches, and each pays it: 355 s on the set of 228 (ADR-0018) |
| A general workflow engine or task library (Temporal, Prefect, Celery, Ray) in place of the coordinator | Retries, graphs, a UI, maturity | None knows this project's placement rules (memory that reduces a result, members, may-leave-home), and the node must connect out only. It is a new dependency and usually a server process. [LICENSING](../LICENSING.md) keeps copyleft code out of the MIT code; each candidate's licence needs checking *(not checked)*. New dependencies need the owner's approval |
| Split everything into the smallest steps | The most reuse and the most parallel work | Each boundary moves files over a home uplink and adds a version, a key and a failure to say. Most small steps cost less to redo than to move |
| Let the Studio orchestrate, and the server only store and hand out | The graph in one place, near the person | A closed or sleeping Studio stops the pass. Members' jobs share one queue on the server ([RFC-0021](RFC-0021-shared-render-capacity.md)) |

## Trade-offs

- More tasks: more uploads and downloads, more states to show, more rows in a queue.
- Intermediates use disk and hold data derived from the photographs.
- A version for each task is more to get wrong. A version not raised serves an old result.
- A pass with failed products is delivered, and a person can take it for finished. The product
  states must say it plainly.
- A second node may make `mesh` from another node's `dense`, so two builds meet in one product.
- The stage table is work with no visible result.

## Open questions

| Question | How it is answered |
|---|---|
| Does `scene_dense.mvs` open in another folder, and how large is it? | Before step 3: copy it and run TextureMesh on it |
| Which choice scales the model by markers? | Before step 5, which it blocks |
| What is the build identity of programs on `PATH`? | Before step 4 |
| How large is each intermediate, and how long does it take to move? | Measured on one set of 228 |
| How long is the dense scene kept? | From its size and the server's room |
| Does verification belong to `match` or `place`? | Measure placing quality with verification in `place` on the coral set |
| Are a rerun's outputs byte-identical? | Run `place` and `judge` twice on the same database |
| How far apart must preview and full pass be to be said? | From sets where both ran |
| Can `dense` read an old pass's `sfm_tar`? | Design at step 3 |

## Closing evidence

The fixes of step 0 close with their own records (ADR-0021 to ADR-0023), not here.

1. **The stored results stay the same.** The ruler's runs on the sets that solve today, before and
   after each split. The tolerance is the spread of two runs of today's code on the same set and
   node, measured at step 0b, for the photographs placed, the reprojection error and the ruler's
   figures.
2. A dense mesh killed in TextureMesh and retried **on another node**: the dense task does not run,
   shown by the task times.
3. A change of the focal test on the set of 228: no matching runs, shown by the task times before
   and after.
4. A change of the colour look: no camera solve runs, shown by the task times.
5. A pass whose undistorted pictures total over 16 GiB, the limit of one output today, from an
   existing set at a large working size. That an existing set reaches it is not verified.
6. The size and the transfer time of each intermediate.
7. A table-driven test of the invalidation table in section E.
8. A stored pass from before each step opens, and takes an added product.
9. An expiry test: an intermediate is removed, a job that needs no reader of it takes cache hits,
   and a job that needs a reader makes it again with the same results within the tolerance of item 1.

Closing gate: items 1 to 4 on real sets through the Studio; items 5 and 6 with the first large set;
items 7 to 9 in the test suite.

## How this closes

ADRs: the graph and its stage table; the splits and their intermediates; what a version and a cache
key hold. What a pass delivers at least closes with ADR-0022. The datasheet's assembly takes its own
RFC. The large-set cut stays with RFC-0003.

## Changelog

- **v0.2, 2026-12-28.** Revised after an independent review: brought up to ADR-0020 and the tracked
  OpenMVS recipe; the case for the first split restated; the lens start in `match`; placing facts;
  markers as a blocking question; expiry, the output set, product states and one reuse rule added;
  the datasheet and the renames moved out; a new order of building and new closing evidence.
- **v0.1, 2026-12-28.** First version.

## Decided by the owner

| Question (2026-12-28) | Decision |
|---|---|
| A new RFC for the restructuring of the pass | Yes |
| Four small fixes before it: partial delivery, keeping the work folder for resume, one shared lens rule with the preview's evidence, and the two cache-key leaks | Yes |
| The first large-set result: cameras only, products added later through a workflow | Yes |

The first split (`dense` and `mesh`) is taken from the review's reasons (section C), not from a
decision of the owner.

## Open decisions for the owner

| Question | Recommended |
|---|---|
| Which pass is shown when a new one holds fewer products? | The newest, with a pointer to the previous pass's product |
| Does a changed lens setting match again, or does placing always verify again? | Match again |
| Is the first large-set result cameras only, through a workflow? | **Decided** on 2026-12-28: yes |
| Do intermediates stay on the node until a second node needs them? | Yes. This holds for the matching database; the dense scene is uploaded from step 3, since the split exists to run `mesh` elsewhere |
| May the fused mesh of a capture with depth fail and the pass still be delivered? | Yes |
