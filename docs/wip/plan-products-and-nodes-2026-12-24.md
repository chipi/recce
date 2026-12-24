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

## Order

1. The products in the pipeline: `sfm/colmap`, `mesh/openmvs`, `splat/brush`, the job's
   `products` parameter, refusal when no node can run a product; tests; one full pass per capture
   making all three products across the MacBook, the X3 and the DGX. Idle agents back off and stop
   logging each poll.
2. Advice for the next capture in the datasheet (all capture kinds), and its card in the Studio.
3. The Studio's product cards and suggestions.
4. Settings: the pipeline and node view.
5. The phone's live guidance.
6. Packaging (RFC-0020 step 5): the OpenMVS image trimmed and pinned; Brush pinned.

Each step ends with the advisor's review and the owner's look at the result.
