# The DGX as a render node: a plan

**Status:** Plan only, 2026-12-29. Nothing here is built or changed. Read-only facts from the node
and its machine on that day.

## What the node does today, and why

The node on the DGX offers one stage, `datasheet/full`. That is its configuration, not a fault:

| Setting of the node | Value | Effect |
|---|---|---|
| `stages` | `datasheet/full` only | The server gives it nothing else |
| `max_memory_gb` | 3.0 | No stage that needs more is given to it |
| `threads` | 2 | |

It was set so when the node was paired, to keep Recce's work away from the model servers that own
the machine.

## What the machine has

| Fact | Value | Meaning for Recce |
|---|---|---|
| Memory | 121 GB, of which 8 GB were available | The model servers hold the rest; a camera solve or a dense mesh does not fit beside them |
| GPU | One, with unified memory, used by the model servers | The gaussian splat (`splat/brush`) needs it whole or nearly |
| Processor | 20 cores, arm64 | Wheels and images must exist for arm64 |
| Tools the node found | Open3D only | No pycolmap (no camera solve), no OpenMVS, no Brush |
| Docker | Present | An OpenMVS image could run, built for arm64 |
| Disk | 1.7 TB free | No limit |

## What it would take, by kind of work

| Work | Needs | Blocked by |
|---|---|---|
| Camera solve (`sfm/colmap`) | pycolmap for arm64 in the node's environment; 5 to 25 GB of memory by set size | The wheel (to be checked: whether the node's build ships one for arm64), and memory beside the model servers |
| Dense mesh (`mesh/openmvs`) | An arm64 OpenMVS image: the repository's recipe builds for x64 (its library path names `x64-linux`); about 22 GB for a full-size mesh | The image, and memory |
| Gaussian splat (`splat/brush`) | Brush built for arm64 with CUDA; the GPU | The GPU is the model servers' |
| Fused and textured mesh (`mesh/tsdf`, `mesh/textured`) | Open3D, which is there; a few GB | Only the node's own `stages` and memory settings |

## The plan, in the order of cost

1. **Fused and textured mesh, now, by configuration alone.** Add the two stages to the node's
   `stages` and raise `max_memory_gb` to what is free beside the model servers (about 6 GB on the
   day measured). No install, no risk to the GPU. It takes phone-depth work off the X3.
2. **A time window, not a share.** The machine's GPU has one owner at a time, switched by the
   homelab's own GPU-mode procedure. Recce's node follows that: when the machine is in its free
   mode, the node offers the heavy stages with a large memory allowance; in every other mode it
   offers what step 1 gives. The node already checks its tools again every ten minutes and
   registers what it can run; the same mechanism can read the machine's mode. This needs a small
   change in the node (a command whose output decides the stages offered), and no change to the
   server.
3. **The arm64 tools**, each measured before it is trusted: pycolmap from its arm64 wheel; the
   OpenMVS recipe with the platform's library path made a parameter; Brush built with CUDA. Each is
   a build on the machine, and each belongs to RFC-0027's step 0 (a node's tools reproducible from
   the repository).
4. **The splat on the DGX's GPU** is the piece worth the most: today one node (a laptop) can train
   a splat. It comes last because it needs steps 2 and 3.

## What is not known

- Whether pycolmap's arm64 wheel exists for the pinned version, and whether its SIFT runs on this GPU.
- How much memory is really free in each of the machine's modes; one reading on one day is above.
- Whether the homelab's procedure allows a second consumer in the free mode. That is the owner's
  decision and the homelab's rule, not Recce's.

## Boundary

Changing the node's settings on the DGX, installing anything there, or reading the machine's GPU
mode from a new program are each the owner's decision at the time. This plan asks for none of them.
