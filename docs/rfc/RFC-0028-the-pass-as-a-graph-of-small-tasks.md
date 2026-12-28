# RFC-0028: The pass as a graph of small tasks

> Status · Draft v0.1 · 2026-12-28
> TA anchor · [RC-TA §contracts/agent-stage](../adr/RC-TA.md#contractsagent-stage) · §contracts/server-api · §components/server
> Related · [RFC-0003](RFC-0003-partitioning-large-registrations.md) · [RFC-0020](RFC-0020-render-agents-anywhere.md) · [RFC-0021](RFC-0021-shared-render-capacity.md) · [RFC-0022](RFC-0022-integrity-and-hostile-payloads.md) · [RFC-0026](RFC-0026-lens-port-and-the-trial.md) · [RFC-0027](RFC-0027-rented-render-nodes.md) · [ADR-0018](../adr/ADR-0018-a-guessed-fisheye-is-placed-again-as-a-normal-lens.md) · [ADR-0019](../adr/ADR-0019-the-dense-mesh-fits-itself-to-the-node.md) · [review of 2026-12-28](../wip/review-pipeline-and-nodes-2026-12-28.md)
> Closes into · ADR (pending)
> Why this is an RFC · It changes what a task is, what a pass must deliver, what the cache key holds and which data moves between machines. Each has more than one workable answer, and a wrong grain either loses hours of finished work or spends them moving files.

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
| Stages | `src/recon/stages/__init__.py` | `mesh/tsdf`, `mesh/textured`, `sfm/colmap` (20), `mesh/openmvs` (4), `splat/brush`, `datasheet/full` (22) |
| Cache key | `Stage.cache_key` | Stage name, stage version, input hashes, parameters |
| Camera solve | `build_from_images` in `sfm.py` | One task: extract, match, place, try a second lens type, test the focal length, set upright, GPS, undistort, markers |
| Its outputs | `stages/sfm_colmap.py` | `sfm_tar` (undistorted pictures and the model), `sfm_stats`, `sfm_cameras` |
| Matching database | `sfm.py` | Deleted at the start of each run; never an output. A copy is kept with a failed solve's diagnosis |
| Dense mesh | `stages/mesh_openmvs.py` | One task: InterfaceCOLMAP, DensifyPointCloud, ReconstructMesh, TextureMesh |
| Work folder | `agent/runner.py` | A temporary folder, removed when the task ends |
| Datasheet | `stages/datasheet.py`, then `service/fullpass.py` | A node task writes it; the Studio adds to it |
| Required products | `products.extras`, `_mark_extras` in `server/app.py` | From photographs alone, the dense mesh is required; a splat beside it is not |
| Pass outcome | `src/recon/pass_outcome.py` | `complete` or `partial`, with a `poor` mark, judged from the cameras; a failed solve fails the job |

## Evidence

**Nothing in this RFC was run by its author.** The figures come from the passes of 2026-12-28, from
[ADR-0018](../adr/ADR-0018-a-guessed-fisheye-is-placed-again-as-a-normal-lens.md) and
[ADR-0019](../adr/ADR-0019-the-dense-mesh-fits-itself-to-the-node.md), and from reading the code. A
figure marked *(estimate)* is not measured. A claim marked *(from the review, not re-checked)* comes
from the [review](../wip/review-pipeline-and-nodes-2026-12-28.md) and was not confirmed in the code.

### What 2026-12-28 showed

| Seen | Figure | What it says of the design |
|---|---|---|
| A camera solve failed at placing | 100 minutes, 80 of them matching. ADR-0018 now tries the second lens type on the kept matches, inside the same task | Matching and placing change for different reasons and cost differently |
| A dense mesh died three times in its fourth and last OpenMVS step | At about 39 minutes. Each retry redid the first three steps (27 and 4 minutes) | A step that fails takes the finished ones with it |
| Measured afterwards, per step | DensifyPointCloud 10.9 GB, ReconstructMesh 8.4 GB, TextureMesh 21.8 GB | The steps have different needs; one task has one need |
| The same pass had finished cameras and a splat | Nothing was delivered | A required product discards finished ones |
| The live preview placed 223 of 228 photographs of a set on which the full pass placed 2 | ADR-0018 | The preview's result is evidence that the full pass does not read |
| `sfm/colmap` went from version 12 to 20 | From the evening of 2026-12-27 to 2026-12-28. Each step marks every stored pass out of date (`why_stale` in `service/products.py`) | One version for a large stage is a coarse instrument |

Since ADR-0019 a task that ran out of memory does not return to the same node, so the three attempts
on one node do not repeat. The redone 31 minutes do, on whichever node takes the retry.

### What the code shows

1. **The dense mesh is required with photographs alone**, and its failure cancels the job's other
   tasks (`_fail` in `server/coordinator.py`; `_store_outputs` in `service/fullpass.py` refuses a job
   with neither a mesh nor a splat). The pieces for partial delivery exist: `_go_on_without` and the
   datasheet's `failed` list.
2. **A change of the colour look redoes the camera solve.** The look pictures are its inputs
   (`_sfm_inputs`), since it undistorts them.
3. **The whole live preview document is an input of the camera solve**, so of its cache key
   (`fullpass.py` uploads the snapshot as `preview`). The stage reads its `working` block and, for a
   posed capture, poses.
4. **The fleet's state is in the camera solve's cache key.** The server sets `guided` (a second
   matching search) from which nodes are live (`_matching`), and it is a task parameter.
5. **The node does not read the cache key its lease carries.**
6. **The tool build is not in a result's identity.** `produced_by` holds the node, its build, the
   Recce version and the stage version. It holds no OpenMVS image digest. The image tag
   (`recce/openmvs:develop`) is mutable, and its Dockerfile is not tracked. The camera stats record
   the pycolmap version; the key does not.
7. **A memory failure is remembered for one task only** (`_starved`). A new pass tries the same node.
8. **A reduced result is stored under the key of the asked one** (ADR-0019, "Consequences").
9. **Per-step memory peaks are recorded on success** (`mesh_dense_stats`). A failed task leaves no
   per-step record there.

## Proposed design *(proposed)*

### A. What a pass delivers at least

**Cameras and datasheet.** Every product after the camera solve can fail without failing the pass.

A small version of this is being built now, outside this RFC. This RFC adds the rest:

- **A state for each product**, in the datasheet:

  | State | Means |
  |---|---|
  | `made` | As asked |
  | `reduced` | Made smaller than asked, with the reason |
  | `failed` | A task ran and did not finish it, with the error |
  | `not possible` | No node can make it, with what it needs |
  | `not asked` | Not part of this pass |

- **Retry one product.** The pass's page offers it. The earlier tasks come from the cache.
- **The pass's outcome.** `pass_outcome.py` has two states, `complete` and `partial`, and `poor` is a
  mark beside them, not a third state. `failed` is never recorded: the job fails. Proposal:

  | Case | State | `poor` |
  |---|---|---|
  | Every asked product made, cameras as today's `complete` | `complete` | as judged from the cameras |
  | An asked product `failed` or `not possible` | `partial`, with one reason for each | unchanged: `poor` speaks of the cameras only |
  | Cameras and datasheet only | `partial`, named "cameras only" | unchanged |
  | No model, or a handful of the photographs | the job fails, as today | |

- **A capture with depth** has cameras from the phone before any solve, and its fused mesh is made
  first. Proposal: the minimum is the same, cameras and datasheet, and the fused mesh may fail too.
  This is an open question.

### B. The graph as data

Each stage declares its inputs by the output names of other stages. The server derives from that:
the order, what depends on what, what is skipped after a failure, and the datasheet's inputs.

A sketch, not a format:

| Stage declares | Example for the dense mesh |
|---|---|
| `reads` | `dense.scene`, `dense.cloud`, `look.pictures` or `undistort.pictures` |
| `outputs`, `optional` | `mesh_dense_glb`; `mesh_dense_stats` |
| `product` | `mesh_dense` |
| `when` | The job asks for `mesh_dense` |
| `words` | "Dense mesh" (for the queue, the pass page, the failure sentence) |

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

This step changes no behaviour. Its proof is that the same job gives the same tasks and the same
cache keys.

### C. The splits

| Task | What it does | Reads | Writes | Cost to move its output | What a failure there leaves |
|---|---|---|---|---|---|
| `match` | Finds features and matches between pictures | Working pictures; `features`, `sift`, pairing settings | The matching database, descriptors removed | Not measured | Nothing yet; no other task's work lost |
| `place` | Places the cameras, tries the second lens type | The database; lens, port, positions, the preview's evidence | A model, not yet judged | Small *(estimate)* | The matches |
| `judge` | Tests the focal length, sets upright, applies GPS, judges the outcome | The model; the lens priors | The model, camera stats, camera list | Small *(estimate)* | The matches and the placed model |
| `undistort` | Makes the pictures the dense stages read; reads printed markers | The model; working pictures | Pictures, one file each; the scaled model | Large: grows with the set; not measured | The cameras |
| `look` | The same for the colour look | The model; look pictures | Look pictures | Large, as above | Everything but the colour |
| `dense` | InterfaceCOLMAP and DensifyPointCloud | `undistort` | The dense scene and the point cloud | About 20 million points on the measured set; some hundreds of MB *(estimate)* | The cameras and, for this set, a splat |
| `mesh` | ReconstructMesh and TextureMesh | `dense`; `look` or `undistort` pictures | The textured mesh and its stats | The product itself | The point cloud |
| `splat` | As today | `look` or `undistort` pictures; the model | As today | As today | Everything else |
| `datasheet` | Not a node task (section G) | Each task's stats | The datasheet | Small | |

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

**The smallest first split is `dense` and `mesh`.** It moves files that already exist on disk, has
one boundary and touches nothing of the camera solve.

What it would have saved on each of the two failures of 2026-12-28:

| Split | Dense mesh failure | Camera solve failure |
|---|---|---|
| `dense` and `mesh` | 27 minutes a retry, 54 over two retries. The point cloud is delivered although the mesh is not | 0 |
| `match`, `place`, `judge` | 0 | About 80 minutes on the next run after a placing fix or a changed lens setting. Within the same pass ADR-0018's retry saves it already |

Keeping the failed task's work folder (section D), which is being built, saves 31 minutes a retry on
the dense failure, on the same node only. The split saves less per retry and works on any node.

Posed captures take another path (`sfm.build`, the camera solve at the phone's poses). The same
task names apply; that path is not designed here.

### D. Intermediates and resuming

**Being built now, outside this RFC:** a failed task's work folder is kept on the node, and a
finished step is skipped on a retry. It helps only the node that did the work, and ADR-0019 sends a
task that ran out of memory to another node.

Proposed for the split tasks:

| Intermediate | Where | Kept | Found by |
|---|---|---|---|
| Matching database | A blob on the server; a copy in the node's cache | 7 days after the pass ends, then removed | `match`'s cache key |
| Dense scene and cloud | The same | The same; the cloud as a product stays with the pass | `dense`'s cache key |
| Undistorted pictures | One blob a picture | The same; they can be made again from the model | `undistort`'s cache key |
| Steps within a task | The node's work folder | As the fix being built decides | The task's cache key and the exact command line |

- A retry or a new pass finds an intermediate by the cache key, as any stored result.
- A node that made an output keeps it in its cache. Today an upload leaves no cached copy, so the
  same node downloads it again for the next stage.
- **Who may read:** the member whose job made it, and a node holding a lease that names it. The
  per-member rule of the cache and the rule on members' files on nodes apply unchanged.
- **Never** in a share, an export or a project archive. A database and undistorted pictures are
  derived from the photographs and are as private as they are.
- Removing a job or a project removes them. They count against the member's storage.
- A cleared or expired intermediate costs time, never a result.

The 7 days is a proposal with no measurement behind it.

### E. Versions and the cache key

**One version a task.** The version says: the same inputs and parameters give a result that is as
good as this one. A change in how a result is made changes it. A change of words or of a report
does not.

**The tool build.**

| Tool | Proposal |
|---|---|
| pycolmap, Open3D | Pinned by the lock file; a change of the pin changes the version of the stages that use it, checked by a test |
| OpenMVS | Its Dockerfile and build in the repository. The stage declares the build it expects (a hash of the build recipe, labelled on the image). A node with another build is behind, as with an older stage version |
| Brush | The same rule, on its pinned release |
| Every result | The image digest and tool versions in `produced_by` |

The server computes the key before it knows the node, so a node's digest cannot be in the key at
queue time. The declared build can. An image built twice from one recipe can differ by digest, so
the key holds the recipe's hash and the record holds the digest.

**What leaves the key:**

| Leaves | Why | When |
|---|---|---|
| The whole preview document | A new preview redoes a solve that reads almost none of it | Being fixed now |
| The fleet's state in `guided` | Which node is switched on is not a property of the set. The result records whether it was guided | Being fixed now |
| The look pictures, from the solve | Colour does not move cameras | With the `look` task (section C) |

**A reduced result is marked.** It keeps its key, and the stored task says it was reduced and to
what size. It is not served while a live node holds the asked size. It is served, with its statement,
where none does.

**A failure is remembered across passes.** By cache key and node: the step, the memory limit and
whether the kill was confirmed. It is cleared when the node registers with a larger allowance.

**Per-step figures are recorded on every outcome:** what drives the need, the limit, the peak, how
it ended.

**What a version change invalidates after the split:**

| Changed | Run again | Kept |
|---|---|---|
| `match` | All | |
| `place` | `place` and all after it | `match` |
| `judge` | `judge` and all after it, where the model's bytes change | `match`, `place` |
| `look`, or the colour recipe | `look`, `mesh`, `splat` | `match` to `undistort`, `dense` |
| `dense` | `dense`, `mesh` | The rest |
| `mesh` | `mesh` | The rest |
| The datasheet's assembly | The datasheet | Every product |

Two conditions for this table to hold:

- A task's output is **byte-stable**: the same result gives the same hash. A tar file records file
  times, so today's `sfm_tar` changes its hash on every run. One blob a picture, with no times,
  avoids it. Whether a rerun of placing gives identical bytes is not measured.
- "Out of date" compares every task's version. Today `_versions` compares `mesh/tsdf` and
  `sfm/colmap`.

### F. One set of camera rules, two speeds

The **preview** (fast, on the Studio while photographs arrive) and the full pass follow different
rules:

| | Preview (`preview/session.py`) | Full pass (`sfm.py`, `stages/camera_meta.py`) |
|---|---|---|
| Camera model | `SIMPLE_RADIAL`, always | By lens name, maker and port |
| Features | 4,000 | 8,000 |
| Pairs | 20 partners a photograph | Every pair while it fits the time limit, else by order and retrieval |
| Working size | 1,600 px | The pass's working size, up to 3,200 px |
| Focal length from EXIF | `service/calibration.py`: over the frame's diagonal | `focal_pixels`: by the long side, or the maker's native frame |

The two speeds are right. The two rule sets are not.

- **One shared function** gives the lens type and the starting focal length from a photograph's file
  and the person's settings. Both use it. This small version is being built now, outside this RFC.
- **The preview hands over evidence.** Its outcome (how many it placed, under which lens) sets the
  order in which the full pass tries lens types. This is being built with the shared rule.
- **Later, its verified pairs** are the first matching candidates.
  [RC-04 §4.3](../photogrammetry/concept/RC-04-technical-architecture.md) says this already; the
  camera solve takes no pairs from the preview.
- **Never as truth.** No preview pose or focal length is held in the full solve on the strength of
  the preview alone.
- **When the two disagree badly**, the datasheet says so in words: "The live preview placed 223
  photographs; this pass placed 2." The threshold is an open question. The preview knows no fisheye
  and no port ([RFC-0026](RFC-0026-lens-port-and-the-trial.md)), so its success does not prove a
  lens.

The preview's evidence enters `place`, not `match`, so a new preview does not redo matching.

### G. The datasheet

Today a node writes the datasheet and the Studio edits it. A node therefore writes the document
that its own products are checked against
([RFC-0022](RFC-0022-integrity-and-hostile-payloads.md) covers bytes, not results).

- **Each task emits a small stats document** with what only it knows: counts, sizes, what was
  reduced, mesh figures.
- **The server assembles the datasheet** from those. It hashes the products itself.
- **The Studio's additions go in a file beside it** (where the model sits on the map, what the
  Studio left out, what was carried from the last pass). The datasheet's hash then stays true.
- **The datasheet's format does not change** for its readers: the Studio, shares, the coach, the
  ruler.
- **One id for a pass.** Today the Studio and the server each make a `job-…` id, and the datasheet
  names a reconstruction `rec-…` built from the server's id, which is not the Studio's folder.
  Proposal: the Studio makes the pass's id when the pass starts and sends it with the job; the
  datasheet uses it.

### H. The large-set path

Sets of thousands of photographs are the case the project is built for. What breaks, in the order
the evidence gives. Every photograph count here is an estimate.

| What breaks | Where it comes from | Helped by | Not helped by the splits |
|---|---|---|---|
| Texturing memory: a 24 GB node refuses over about 430 photographs of 2421 x 1820 *(estimate, on a term with no measurement behind it; from the review, not re-checked)* | `memory.py`, ADR-0019 | Measure the term; `mesh` leased to a roomier node while `dense` runs anywhere | The need itself. Cutting the scene into parts is in no RFC |
| The camera solve's memory estimate refuses large sets on an unmeasured term | `memory.py` | Measure it | |
| The 16 GiB limit on one output of a node (`max_output_bytes`): reached near 2,400 photographs *(estimate, from the review)* | `sfm_tar` holds the undistorted pictures, twice where there is a colour look | One blob a picture | |
| One stream a file, no resume *(from the review, not re-checked)* | Blob transfer | Small files: a lost transfer costs one picture | A resume for large products |
| Working copies re-encoded on every pass | `fullpass.py` | Keep them by recipe and size, as renditions are kept | Not a split |
| The 24-hour limit of the camera solve; 12 hours for the dense mesh and the splat | `STAGES` | `match`, `place`, `judge` each have their own limit | Matching itself. [RFC-0003](RFC-0003-partitioning-large-registrations.md) cuts the view graph across machines |
| The node that made a file downloads it again | The agent's upload | It keeps the copy (section D) | |

The splits make partitioning possible: `match` over blocks of pairs and `place` over clusters are
tasks of the same graph. How to cut and merge stays in RFC-0003, which covers registration, not the
dense stages.

### I. Names

Nothing is renamed by this RFC. The table is the proposal for one name each.

| Concept | Names today, and where | Proposed |
|---|---|---|
| One full processing of a project | pass (UI, docs), reconstruction (project store, datasheet), job (server) | **pass**; `reconstruction` is its stored result |
| The server's and the Studio's ids for it | two different ids, both `job-…` | **pass id** (the Studio's), **job id** (the server's) |
| A node's unit of work | task (server), stage run | **task** |
| A kind of task | stage (registry), step (product steps, datasheet `failed`) | **stage** |
| One program inside a stage | step (`mesh_openmvs.py`) | **step**, only this |
| What a person gets | product: job products (`mesh_textured`), steps (`fused`, `dense`, `splat`), output names (`mesh_dense_glb`), datasheet kinds (`mesh_ply`), result keys (`points`) | **product**, one list of names, the datasheet's |
| "Extra" | a stage no pass waits for (server), the products module's alias (`extras_mod`), a list of outputs to fetch (`fullpass.py`) | **optional stage** |
| The Studio's snapshot sent with a job | `preview` input; also `poses: preview` | **working document** for the input; `preview` for the live model |
| "Recipe" | a job's fixed chain (`e2e-1`), a colour development, a stage's implementation and settings (RC-03) | **develop recipe** for colour; **graph** for the chain |
| The machine that works | node (UI), agent (code, API), worker (architecture sketch) | **node** to a person, **agent** for the program |
| How it ended | job state (`done`, `failed`), pass outcome (`complete`, `partial`) | **job state** and **pass outcome**, always with both words |

RC-TA's stack table (§stack/dense) names PatchMatch, mvs-texturing and gsplat. The code runs
OpenMVS and Brush. That row is wrong and needs its own fix.

### Not built now

- A change of the protocol: pull, leases and one task a node stay.
- Cost and data location in placement, and interruption not counted as an attempt. They come before
  rented nodes ([RFC-0027](RFC-0027-rented-render-nodes.md)).
- Partitioning of matching, placing or the dense stages.
- One task a photograph.
- A workflow editor or canvas over the graph.
- The renames of section I.
- Enforcing `stays_home` in placement: it is written and nothing reads it. It belongs to RFC-0027.

## Order of building *(proposed)*

Every step leaves the product working and every stored pass readable.

| Step | Holds | Proves | Does not touch |
|---|---|---|---|
| 0 | The four small fixes (being built, outside this RFC): partial delivery, the kept work folder, one lens rule with the preview's evidence, the two cache-key leaks | A failure keeps finished work | The graph |
| 1 | The graph as data | Same jobs, same tasks, same cache keys | Any stage's behaviour or version |
| 2 | The tool build in the key and record; per-step figures on every outcome; reduced results marked; failures remembered | A result says what made it | The grain |
| 3 | `dense` and `mesh` | A dense retry resumes on any node; a point cloud without a mesh | The camera solve |
| 4 | The datasheet assembled by the server; one pass id | One author; the hash stays true | Products |
| 5 | `undistort` and `look` out of the camera solve; one blob a picture | A colour change keeps the solve; no single large file | Matching and placing |
| 6 | `match`, `place`, `judge` | A focal-test change keeps matching | The dense stages |
| 7 | The preview's verified pairs as matching candidates | Matching time against the same result | The graph |

- Stored passes are read as they are: product names and the datasheet's format stay. Their cache
  keys do not match the new tasks, so a product added to an old pass needs its camera solve again.
  Whether the old `sfm_tar` is read by `dense` to avoid that is an open question.
- A node of an older build is not handed the new stages, as with an older version today.
- Steps 3 to 6 each change the stage table in RC-TA.

## Alternatives considered

| Alternative | What it gives | Why it is not the proposal |
|---|---|---|
| Keep the stages opaque and only add resume | The smallest change; no new intermediates on the server | Resume holds on one node, and a memory failure moves to another (ADR-0019). The colour look still redoes the solve, a focal-test change still redoes matching, and `sfm_tar` still hits its limit. It is step 0 and stays inside each task |
| A general workflow engine or task library (Temporal, Prefect, Celery, Ray) in place of the coordinator | Retries, graphs, a UI, maturity | None knows this project's placement rules (memory that reduces a result, members, may-leave-home), and the node must connect out only. It is a new dependency and usually a server process. [LICENSING](../LICENSING.md) lets MIT code import permissive libraries only, and copyleft runs as an external program; each candidate's licence needs checking *(not checked)*. New dependencies need the owner's approval. The architecture sketch §9 leans to the project's own pull protocol, and to Ray only on evidence that it has outgrown a small module |
| Split everything into the smallest steps | The most reuse and the most parallel work | Each boundary moves files over a home uplink and adds a version, a key and a failure to say. Most small steps cost less to redo than to move |
| Let the Studio orchestrate, and the server only store and hand out | The graph in one place, near the person | A closed or sleeping Studio stops the pass. Members' jobs share one queue on the server ([RFC-0021](RFC-0021-shared-render-capacity.md)) |

## Trade-offs

- More tasks: more uploads and downloads, more states to show, more rows in a queue.
- Intermediates use the server's disk and hold data derived from the photographs.
- A version for each task is more to get wrong. A version not raised serves an old result.
- A pass with failed products is delivered, and a person can take it for finished. The product
  states and the outcome must say it plainly.
- A second node may make `mesh` from another node's `dense`, so two builds meet in one product.
- Declaring the graph as data is work with no visible result.

## Open questions

| Question | How it is answered |
|---|---|
| On a capture with depth, may the fused mesh fail and the pass still be delivered? | The owner decides; leaning: yes |
| Does a reduced product make a pass `partial`? | The owner decides; leaning: no, it is said on the product |
| `dense` and `mesh` first, or `match` and `place` first? The first is smaller; the second saves more minutes | The owner decides; leaning: `dense` and `mesh` |
| Where do intermediates live: the server, or the node that made them? | Measure their sizes and the upload time on one set of 228 |
| How long are they kept? | From the sizes and the server's room |
| Does verification belong to `match` or `place`? It depends on the lens; a guided search does too, and a second verification is not guided (ADR-0018) | Measure placing quality with verification in `place` on the coral set |
| Printed markers are read in undistorted pictures and scale the model after it is judged. Is that part of `undistort`, or a task of its own? | Design at step 5 |
| Are a rerun's outputs byte-identical? | Run `place` and `judge` twice on the same database |
| How far apart must preview and full pass be to be said? | From sets where both ran |
| Can `dense` read an old pass's `sfm_tar`? | Design at step 3 |

## Closing evidence

1. A pass in which the dense mesh is made to fail: it ends delivered, `partial`, with cameras,
   datasheet and every other product, each with its state.
2. A dense mesh killed in TextureMesh and retried on another node: the retry takes minutes, shown by
   each task's time.
3. A change of the focal test on the set of 228: no matching runs, shown by the task times before
   and after.
4. A change of the colour look: no camera solve runs, shown by the task times.
5. On the coral set, the preview's evidence changes the order in which lens types are tried, and the
   first one tried places the cameras.
6. A set of thousands of photographs passes the point where today's output limit stops it.
7. The ruler's runs on the sets that solve today, before and after each split, showing no loss.

Closing gate: items 1 to 5 on real sets through the Studio; item 6 with the first large set.

## How this closes

ADRs: what a pass delivers at least and how failed products are named; the graph as data; the splits
and their intermediates; what a version and a cache key hold; who writes the datasheet. One set of
camera rules takes its own ADR or closes with RFC-0026. The large-set cut stays with RFC-0003.

## Decided by the owner

| Question (2026-12-28) | Decision |
|---|---|
| A new RFC for the restructuring of the pass | Yes |
| Four small fixes before it: partial delivery, keeping the work folder for resume, one shared lens rule with the preview's evidence, and the two cache-key leaks | Yes |
| What a capture with depth delivers at least | |
| Which split comes first | |
| Where intermediates live, and for how long | |
| Whether a reduced product makes a pass `partial` | |
| Whether the names of section I are taken | |
