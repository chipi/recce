# Plan: products, render nodes, and advice for the next capture (2026-12-24)

**Status:** working plan, the owner's direction of 2026-12-24 morning, after the overnight results
([plan-overnight-2026-12-24](plan-overnight-2026-12-24.md)) and RFC-0020
([render agents anywhere](../rfc/RFC-0020-render-agents-anywhere.md)). The owner's words: support
more renderers, each product perhaps with its own; render from the MacBook on the DGX, the X3 and
locally; a Studio that explains products and suggests outputs; a pipeline view in settings to
manage nodes and see how things work; the phone guides the person; and every pass ends with advice
for the next one, for captures without a phone too (a drone, a diver with a camera in a housing).

## What the overnight work showed

| Product | Renderer | Best at | Weak at | Needs |
|---|---|---|---|---|
| Textured mesh | `recon.texture` on the LiDAR fusion | the whole room, metric, fast (living room 73 s) | rough shapes, patchy floors | a depth sensor (phone LiDAR); any CPU |
| Dense mesh | OpenMVS | sharp shapes, clean texture (desk, 5 min on the X3) | holes; blank walls and floors | photographs that overlap well; x86 today |
| Splat | Brush | reads as the photographs (desk 11 min) | only near where the camera stood; 406 MB for the room | a GPU (Metal, Vulkan, CUDA) |

The capture decides more than the renderer: blank surfaces, fast pans and one height cost the
living room's splat and 35 unmatched photographs.

## 1. Products, each with its renderers

A full pass names the products it wants; each product has one or more renderers, each a stage that
declares what it needs (RFC-0020), so the server places it on a node that can run it.

| Product | Stages | Placed on |
|---|---|---|
| `mesh_textured` | `mesh/tsdf` → `mesh/textured` | any node |
| `sfm` (shared input) | `sfm/colmap`: the COLMAP model at the poses, refined, undistorted | any node with pycolmap (not ARM Linux) |
| `mesh_dense` | `sfm/colmap` → `mesh/openmvs` | nodes with the OpenMVS tool (the X3 today) |
| `splat` | `sfm/colmap` → `splat/brush` | nodes with Brush and a GPU (the MacBook today; the DGX later) |
| datasheet | `datasheet/full` | any node; lists every product made and what each is good for |

The job's `products` parameter chooses; the default is `mesh_textured` only, so a pass stays
fast unless more is asked for. A product whose renderer no paired node can run is refused at job
creation with the reason, never left waiting.

## 2. The Studio explains products and suggests outputs

- A card per product: what it is, what it is good for, what it costs here (time on the nodes
  online, size), with a picture of the owner's own result once there is one.
- Suggestions from the capture: a depth sensor suggests the textured mesh; good overlap suggests
  the dense mesh; a GPU node online and a walk that circles the subject suggest a splat; the
  datasheet says why.

## 3. Settings: the pipeline and the nodes

One view, drawn as the pipeline: capture → preview → full pass stages → products, with each node
beside the stages it can run. Per node: online or not, what it reports (OS, architecture, cores,
memory cap, backends, tools), the owner's limits, and pairing a new one with a code. The flow is
adjusted here: which products by default, which node prefers which stage.

## 4. Advice for the next capture, after every pass

The datasheet's limits become actions, in the camera's own terms, for any camera: where coverage
is thin (seen once, seen only far or steep), where photographs did not match (blank surfaces,
blur), and what to do (a second height, overlap of a stated share, slower turns, more light).
Phrased per capture kind:

- **Phone:** the live guidance does this during the walk (below); the pass checks what is left.
- **Drone:** flight lines and overlap (front and side), a second pass at another height or an
  oblique ring around tall objects, gimbal angle.
- **Diver with a camera in a housing:** distance to the subject and its effect on colour and haze,
  overlap between passes, a lawnmower pattern then a ring, refraction through the port (RFC-0009).

## 5. The phone guides the person

During capture: warn on a blank or blurred frame, ask for a second height when the walk stays at
one, show sides not yet seen (the coverage veil already does part of this).

## 6. The robot: the same advice, to a planner instead of a person

The owner's question (2026-12-24): a robot carries the phone's kind of sensors (a depth camera or
lidar, an IMU, odometry) but has no screen and no person looking at one, so the advice has to reach
its planner while it moves. The preview already computes what the phone shows, from any posed
frames with depth: each frame's place, confirmation or hold, the coverage grid, and the gap list
with a position, a stand-and-look suggestion and a reason for each gap. The phone reads it from the
Studio's event stream and draws it; a robot needs the same, machine-readable:

- **Next views**: targets as (position, view direction, priority, reason, expiry), ranked, from the
  gap list and the coverage grid (RFC-0012's next-best view).
- **Done and hold**: regions covered well enough to skip, and frames held (the pose and the images
  disagree), so the planner can slow down or revisit.
- **A channel the planner subscribes to**: the event stream the phone already uses, or the robot
  link's own (RFC-0019), with the frame the targets are in (the robot's odometry frame, as the
  phone's targets are in ARKit's).

The planner treats targets as soft goals beside its own safety and battery rules. The same feed,
replayed after a run, is the next-pass advice of section 4.

## Order

1. The products in the pipeline: `sfm/colmap`, `mesh/openmvs`, `splat/brush`, the job's
   `products` parameter, refusal when no node can run a product; tests; one full pass per capture
   making all three products across the MacBook, the X3 and the DGX. Idle agents back off and stop
   logging each poll.
2. Advice for the next capture in the datasheet (all capture kinds), and its card in the Studio.
3. The Studio's product cards and suggestions.
4. Settings: the pipeline and node view.
5. The phone's live guidance, and the same targets as a machine feed for a robot's planner
   (with RFC-0012 and RFC-0019).
6. Packaging (RFC-0020 step 5): the OpenMVS image trimmed and pinned; Brush pinned.

Each step ends with the advisor's review and the owner's look at the result.

## Results

### Step 1: products in the pipeline (2026-12-24, morning)

One Studio full pass of the desk asking for `mesh_textured`, `mesh_dense` and `splat` (through the
Studio's API: its pages do not offer the dense products yet; that is step 3's card), with three
paired agents (the X3: mesh, texture, sfm, OpenMVS; the MacBook: sfm, Brush, datasheet; the DGX:
datasheet). The server placed `sfm/colmap` and `mesh/openmvs` on the X3 and `splat/brush` on the
MacBook; the Studio stored `mesh_textured.glb` (15.0 MB), `mesh_dense.glb` (29.9 MB, texture
embedded) and `splat.ply` (46.7 MB), and the datasheet lists each with its renderer and what it is
good for, and the model's statistics (10,428 points at 0.92 px, from 1.31 px at the device poses).

Found on the way, each fixed with a commit:

- The MacBook's agent ran as a launchd `Background` process, which macOS throttled: `sfm/colmap`
  took 22 minutes to extract features and then stalled; the X3 built the same model in under a
  minute after the lease passed to it. Agents run as `Standard` now.
- Brush failed within ten seconds under launchd and ran from a shell: the stage set no working
  directory and a service starts in `/`. Stages run tools in their task folder and report the
  tail of the tool's output on failure.
- OpenMVS in a container runs in Docker's own cgroup, outside the agent's systemd caps
  (DensifyPointCloud used about 16 cores on the X3); the agent's memory and CPU caps go to
  `docker run` now.
- The dev server and Studio run as launchd services on the MacBook, so they outlive the shell's
  two-hour limit.

The advisor's review of step 1 (2026-12-24): fan-out and fan-in correct; fixed since: a failed
product now cancels its queued sibling and the job's outputs hide the datasheet's stash; the
refusal counts only agents seen in the last three minutes (`last_seen`, set on every lease
request); a non-list `products` is a 400, not a 500; `mesh/openmvs` no longer asks for pycolmap.
Then fixed, the rest of that review: `scripts/colmap_run.py` calls `recon.sfm` (its own copy and
`--refine-only` are gone); `recon.sfm` has a test on the synthetic corner (eight views, refined,
back within 5 cm of the given centres, under 2 s); agents and the server stream blobs in 1 MB
pieces instead of holding them; a container's memory cap is the owner's cap less the agent's own
peak; and `recon agent pair|install --docker-context dev` keeps an agent on the Mac mini off the
production engine.

### Step 2: advice for the next capture (2026-12-24)

`recon.advice` ranks what to change about the whole capture from the preview snapshot and the gap
document, worded for a phone, a drone, a diver or a handheld camera: runs of consecutive
photographs that matched nothing, too little overlap, one height, open edges (with the gaps the
list left out), parts seen from far or once, photographs that disagree with the device. Served at
`GET /projects/{id}/advice`, shown in the Studio's Next capture panel above the gap list (with the
kind to word it for) and on the phone's end-of-run screen.

On the living room it leads with photographs 45 to 49, 55 to 58, 89 to 93 and 212 to 221 matching
nothing (the blank and blurred frames found by hand overnight), then overlap (135 of 529), 184
open edges, 12 tracking disagreements, 30 far and 10 single-view parts; on the desk, that the
capture stayed at one height. Not yet seen on the phone: the X3 Studio the phone pairs with runs
the code from before this step, and deploying it is the owner's go.


## Requests queued from the owner's review (2026-12-24, midday)

In the order they came; each becomes a step with its own gate.

1. **Notifications in the Studio:** a job done or failed, a node offline or back, a run's matching
   caught up, a product nobody can render; shown in the Studio, kept as a list.
2. **Projects as a catalog** (like Lightroom's): name, tag, close, delete and other actions on a
   page of their own.
3. **The phone's project list:** a few recent projects, a new one, and a button to find others;
   less text.
4. **Runs that do not belong:** a run is checked against the project (photographs matched, where
   the phone thinks it is); one that shares nothing asks whether it is a new place; a run of the
   same place from another session is aligned by its photographs, and the phone keeps ARKit's
   world map between sessions. Today runs in one app session share ARKit's world; across sessions
   they do not, and nothing detects a run of another room.
5. **Captures without depth** (GoPro, DSLR): `sfm/colmap` from the photographs alone (no device
   poses), then the dense mesh and the splat from it; the textured LiDAR mesh is offered only
   when the photographs carry depth; lens correction for wide and fisheye lenses; scale.
6. **Jobs that survive failures:** checkpoints inside a long stage (Brush saves and resumes from a
   step), a Retry in the Studio; the Studio following a job again after it restarts (done: the
   server's job id is recorded).
7. **Observability with OpenTelemetry:** nodes and the server send logs, metrics and traces
   (OTLP); the Studio has a small log and trace viewer by node, job and stage; one setting sends
   it all to Grafana with VictoriaLogs and VictoriaMetrics where there is one.
8. **The phone's photographs upright,** as the Studio's are now.
