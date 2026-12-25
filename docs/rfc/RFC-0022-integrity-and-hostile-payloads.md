# RFC-0022: What arrived whole, and what a hostile file can do: an inventory at every hop and limits at every boundary

> Status · Draft v0.1 · 2026-12-24
> TA anchor · [RC-TA §contracts](../adr/RC-TA.md) · §components/server · §components/render-agent
> Related · [RFC-0020](RFC-0020-render-agents-anywhere.md) · [RFC-0021](RFC-0021-shared-render-capacity.md) · [the audit of 2026-12-24](../wip/review-2026-12-24.md)
> Closes into · ADR (pending)
> Why this is an RFC · A photograph crosses three hops (phone to Studio, Studio to server, server to node) and each was given its own checks as it was built. Whether one item shape, one set of statuses and one set of limits can serve all three, where the inventory is kept, and how far untrusted files are kept from long-lived processes are choices that set the wire format of every route and the shape of every stage, so they are made once, before the fixes.

## The question

After a capture, an import or a full pass, how does a person know which photographs and products
arrived whole and which did not, and why; and what stops a file, a request or a peer that means
harm from reading, filling or running what it should not?

## What the audit found (2026-12-24)

The record is in [the review](../wip/review-2026-12-24.md), findings I1 to I12 and H1 to H9.

What holds: every photograph, blob, input and output is identified by its SHA-256. The server
verifies bytes on arrival, a node on download and from its cache, the Studio on download of
products. Archives are unpacked without path traversal. A job selects no program, path or image on
a node.

What does not:

| Hop | Gap |
|---|---|
| Phone to Studio, capture | The phone records whatever hash the Studio answers and sends that list back at the end, so the check is circular. Depth and confidence maps carry no hash |
| Phone to Studio, upload | No hash from the sender: a truncated file is accepted. The result is known only to the request that finished it |
| Studio, at rest | Originals are never verified again; a full pass sends the catalog's hash for whatever is on disk. Writes are not flushed before the phone is told to delete its copy |
| Studio to server | A job's inputs are not a declared list; a photograph whose working copy fails is left out without a word; a damaged blob on the server stays damaged |
| Server and node | A stage's outputs are not declared, so a node may name any output |
| Everywhere | No inventory a person can read, and no link from a product to the originals it was made from |
| Hostile files | A project archive can point a photograph at any file on the machine; upload bodies are stored before the token is checked, without a size limit; archives and images have no size or pixel limits; untrusted media is parsed inside long-lived processes |

## Use cases

1. A diver sends 2,000 photographs from a card over a weak link. The Studio says: 1,994 verified,
   4 already here, 2 damaged in transit and sent again.
2. A disk fails slowly. Before a full pass reads a damaged original, the Studio says which files
   no longer match and offers to take them from the phone or the card again.
3. A datasheet names the exact originals a model was made from, by hash, and the ones left out.
4. A friend sends a project archive. Importing it cannot read, write or upload anything outside
   that project.
5. A member of a shared server ([RFC-0021](RFC-0021-shared-render-capacity.md)) submits a job with
   a crafted image. The node's owner loses at most that task.

## Goals

- One item shape and one set of statuses on every hop, in every language (Swift, TypeScript,
  Python).
- The sender hashes; the receiver verifies; each transfer ends with an answer per item.
- One inventory per run and per job, kept with the project, shown on the phone, in the Studio and
  in the datasheet.
- Nothing is deleted at the sender until the receiver has verified it.
- Every limit is declared in one place and enforced before the bytes are parsed.
- A name from outside never becomes a path without passing one function.

## Constraints

- SHA-256 stays the identity of every file. A CRC is not added: TCP and TLS already guard the
  wire against accident, a CRC does nothing against intent, and a second identity is a second
  thing to keep in step.
- Hashing must not slow a capture: the phone already hashes each image as it is taken.
- An older phone, Studio, server or node keeps working against a newer peer for one version, and
  is told plainly when it does not ([RFC-0020](RFC-0020-render-agents-anywhere.md) step 7).
- Stages that need the GPU through Metal cannot run in a container; isolation there is a child
  process with limits.

## Proposed approach *(proposed)*

### 1. One item, one status

```json
{"id": "000123", "role": "image", "bytes": 4183920, "sha256": "9f2c…"}
```

`role` is one of `image`, `depth`, `confidence`, `working`, `look`, `document`, `product`.
A status is one of:

| Status | Means |
|---|---|
| `verified` | Received, and its bytes hash to what the sender declared |
| `duplicate` | The receiver already holds these bytes |
| `missing` | Declared, never received |
| `mismatch` | Received, but the bytes do not hash to the declaration |
| `rejected` | Received and refused, with a `reason` (not a photograph, over the limit, unreadable) |
| `dropped` | The sender chose not to send it, with a `reason` (the person cancelled) |
| `omitted` | Held by the receiver but left out of this job, with a `reason` |

*Built (2026-12-24): one more status, `unverified`, for a file held whose sender declared no hash.*

### 2. Phone to Studio

- **The capture ledger.** The phone appends every item it makes to the run's record, with the
  hash of the image, the depth map and the confidence map. Dropped and rejected items stay in the
  ledger.
- **Each photograph** is sent with all three hashes and sizes. The Studio verifies each, and its
  answer carries a status per file. The phone compares the answer with its own hashes and deletes
  its copy only on `verified` or `duplicate`. A `mismatch` is sent again, three times, before it
  is kept and shown.
- **The end of a run** sends the ledger, not the Studio's acknowledgements. The Studio answers
  with declared, received and verified counts and the status of every item; while anything is
  `missing` the run does not end and the phone sends those items. The phone keeps the run's folder
  until every item is verified, duplicate or dismissed by the person.
  *Built (2026-12-24): a photograph that stays damaged is declared `dropped` with the reason
  `damaged in transit`, and the run ends with it kept on the phone.*
- **A staged upload** (library, Files, browser) declares its items at the start (index, name,
  bytes); each file is sent with its SHA-256, computed while the body streams; the finish answers
  per item, and stays answerable after it succeeded, so a lost answer is asked for again and not
  taken for a lost upload.
  *Built (2026-12-24): the phone declares items only for Files sources, since a library photograph's
  size is unknown until it is opened.*
- **Durability.** The Studio flushes an original and its catalog row to disk before it answers
  `verified`.

### 3. The Studio: the inventory and the originals

- **One table** in the project's catalog:
  `inventory(scope, scope_id, item_id, role, bytes, sha256, source_sha256, status, reason, at)`,
  where the scope is a run, an import or a job. `source_sha256` links a working or look image to
  its original.
- **Routes:** `GET /projects/{id}/runs/{run}/inventory`, `GET /projects/{id}/jobs/{job}/inventory`
  and `POST /projects/{id}/verify`, which hashes every original, depth map and confidence map
  again and reports what no longer matches. `recon verify` does the same from a shell.
- **A folder import** hashes the source, writes the copy and reads it back.
- **A full pass** verifies each original as it reads it and stops, naming the files, on a
  mismatch. A photograph it cannot prepare is recorded as `omitted` with its reason, and the pass
  says so before it starts work on the nodes.
  *Built (2026-12-24): the pass checks every stored file before it sends anything, and more than one
  and more than 2 % of the photographs omitted stops it.*

### 4. Studio to server, server to node

- **A job declares its inputs** as items (`key, role, bytes, sha256, source_sha256`) with the
  omitted list beside them. The server refuses two items with one key and any size that disagrees
  with the blob it holds.
- **A blob that is asked about is checked.** A second upload of bytes the server already has
  hashes the stored copy; a damaged one is replaced. A scrub command walks the store.
- **A stage declares its outputs** (required and optional names). A node completes with
  `{name: {bytes, sha256}}`; the server refuses a missing required output and any name the stage
  does not make.
- **A job's inventory** (inputs and outputs per task) is part of the job's answer. The Studio
  stores it and checks every product it downloads against the datasheet's own list.
  *Built (2026-12-24): for one version a server also takes a job without `items` and an output without
  its size, and says so in `warnings`.*

### 5. What a person sees

- **Phone, end of a run:** captured, confirmed, rejected with the reasons, still on the phone.
- **Studio, a run's card and a job's page:** declared, received, verified, rejected, omitted, each
  a number beside its label, and the list behind it.
- **Datasheet:** an `inputs` block with each original's hash, its working copy's hash, the develop
  recipe and the omitted list, so a product names what it was made from.
  *Built (2026-12-24): the `inputs` list is what the Studio sends, printed as given; an original's entry
  also names its look copy where there is one.*

### 6. Names and paths

- `safe_name(text)` accepts an id or a file name of a stated shape (letters, digits, dot, dash,
  underscore; no separator, no leading dot or dash; a length limit) and is the only way a name
  from a request, a manifest, an archive or a peer becomes part of a path.
  *Built (2026-12-24): the shape also takes letters of any script, spaces and parentheses, as phones
  and cameras name files.*
- `resolve_within(root, relative)` is the only way a stored path is opened: the result must lie
  inside the root after resolving links.
- A project archive is validated before it is installed: every member name, and every path, id
  and file name inside its catalog. A hash from a peer is checked for its shape before it names a
  cache file.
- Client JSON is copied into a record by an allow-list of keys, never whole.

### 7. Limits

One module declares them; a layer in front of the Studio's and the server's routes checks the
token and the body's size before anything is parsed or stored.

| Limit | Value to start with |
|---|---|
| One photograph or RAW file | 200 MB |
| A request body that is not a file | 8 MB |
| Pixels in one image, read from its header before decoding | 250 megapixels |
| Photographs in one run or one upload | 50,000 |
| A project archive: members, total size, ratio | 500,000; the free space less a reserve; 200 to 1 |
| A preset or sidecar file | 2 MB |
| Job parameters | Each with a range (a voxel size, a working size, a count) |
| Per token: open uploads, staged bytes | 4; the free space less a reserve |

*Built (2026-12-24): staged bytes are held to the free space per upload, not added up per token.*

### 8. Untrusted media in a child process

A RAW file, an image, a mesh or a sidecar from outside is decoded in a short-lived child process
with a time limit and a memory limit. The Studio does so for import, renditions, previews and
export; a node for every stage. A stage that runs a container starts it without network and
without capabilities it does not need. A stage that needs Metal runs as a limited child.

### 9. Who may call what

Every route declares its caller (anyone, a paired phone, the Studio's own token; on the server:
a Studio, a node, the owner). The default is the most restricted. A test walks the route table
and fails for a route with no declaration. The node installer is offered only over a pinned or
TLS connection.

### 10. Order of work

1. Names, paths and limits (§6, §7, §9): they close the findings that let a file or a token reach
   what it should not, and nothing else depends on new wire formats.
2. The phone's ledger and verified deletes, sender hashes on uploads, durability (§2).
3. The inventory table, its routes and `verify` (§3).
4. Declared inputs and outputs and the blob check (§4).
5. What a person sees (§5).
6. Child processes (§8), the Studio first, then the stages.

### What is built (2026-12-24)

The routes, shapes and values as built are in [RC-TA §contracts](../adr/RC-TA.md#contractsengine-api).
Built means in the tree with tests; the closing evidence below is a separate bar.

| Step | In the tree | Not in the tree |
|---|---|---|
| 1. Names, paths, limits, callers | `safe_name`, `resolve_within`, archive validation, key allow-lists, one limits module, the gate, a declared caller for every route on the Studio and the server; the installer over the server's pinned connection (§9); limits per member on the server (stored bytes and unfinished jobs, set by the owner) and a disk reserve for everything that arrives ([RC-TA](../adr/RC-TA.md#what-a-member-may-take)) | A server without TLS (`--no-tls`, or one with pairings from before TLS) still serves the installer over plain HTTP |
| 2. The phone's ledger, sender hashes, durability | The ledger, verified deletes, damaged photographs kept, the end of a run reconciled, per-file hashes on staged uploads, a repeatable finish, flushed originals | |
| 3. The inventory and `verify` | The table, the run and job routes, `POST .../verify`, `recon verify`, read-back on import, the check before a full pass; a photograph the person rejected is `omitted` from a full pass with `rejected by the person`, and a deleted one is `dropped` with `deleted by the person` | `verify` on a schedule |
| 4. Declared inputs, outputs, the blob check | Job items and omissions, stage outputs and parameter ranges, replacement of a damaged blob, `recon server scrub`, the job's inventory, checked products | |
| 5. What a person sees | The phone's end-of-run line, the datasheet's `inputs` block, the Studio's inventory line on runs and jobs, a job's left-out list, Verify the originals | |
| 6. Child processes | No network or capabilities for the OpenMVS container; on a node, every stage in a child process with a time limit and a memory limit ([RC-TA](../adr/RC-TA.md), "A stage runs in a child process"), tried on macOS only; in the Studio, one worker process with time and memory limits for every RAW and HEIC decode, every read of a file not yet stored and the pictures of a browsed folder, and one for reading a video ([RC-TA](../adr/RC-TA.md#decoding)) | In the Studio, a sandbox (the worker has the Studio's own file and network access), JPEG and PNG full decodes, the preview and export; a run on Linux nodes under a real cap; a memory limit on Windows |

## Alternatives considered

- **A CRC32 per file beside the hash.** Rejected: see Constraints.
- **Trust the transport.** TLS and TCP checksums cover the wire, not a truncated write, a bad
  disk, a client that stops halfway, or a peer that lies. Rejected.
- **A manifest file per transfer, signed.** Signing answers "who sent this", which pairing and
  tokens already answer. Kept for the day products are published outside a Studio.
- **A separate inventory service or log file.** Rejected: the project's catalog already holds the
  photographs, travels with the project and is backed up with it.
- **Sandbox everything in containers.** Rejected for the Studio on a Mac and for Metal stages;
  kept where a stage already runs in one.
- **Verify originals on every read.** Hashing 20,000 RAW files costs minutes of disk time per
  pass. Proposed instead: verify as a full pass reads them (it reads them anyway) and on request.

## Trade-offs

- The phone keeps photographs longer: until verified, not until acknowledged. On a weak link that
  is more storage in use.
- Flushing to disk before answering slows each upload on a slow disk.
- A child process per decode costs start-up time on every RAW preview; a warm worker pool with
  limits recovers most of it.
- Declared outputs make adding a stage one step longer, on purpose.
- Older peers lose features (not safety) until updated: an old phone still works, without the
  per-item answer.

## Open questions

1. Does the phone hash library originals itself (reading each file once more) or does the Studio's
   hash, checked against the size the phone declared, suffice there?
2. Is the inventory kept for ever, or thinned to counts after a run is closed and verified?
3. Is `verify` run on a schedule, and does a mismatch block a full pass or only warn?
4. Limits per token need a notion of whose token it is; does that wait for the member model of
   [RFC-0021](RFC-0021-shared-render-capacity.md)?
5. Where a stage cannot be limited (a GPU driver in the process), is it refused for other members'
   jobs, or allowed with a warning to the node's owner?

## Closing evidence

- A capture of 200 photographs with three corrupted in transit by a test proxy: the phone sends
  them again, the run ends with 200 verified, and nothing is deleted from the phone before its
  status is `verified`.
- An upload cut off halfway and resumed: the finish answers per item; a repeated finish after a
  lost answer returns the same inventory.
- An original changed on disk: `verify` names it, and a full pass stops before sending it.
- The datasheet of a full pass lists every original's hash and the omitted photographs, and the
  Studio's check of the downloaded products against it passes.
- A crafted project archive (absolute paths, parent segments, links, a bomb) is refused whole, and
  the test shows no file outside the staging folder was read or written.
- A request with no token and a 1 GB body is refused before a byte is stored.
- A node that completes with an undeclared output name is refused; a job with two inputs under one
  key is refused.
- A RAW file built to exhaust memory ends its child process within the limit and the Studio keeps
  answering.
- The route-table test fails when a route is added without its caller.

## How this closes

An ADR records the item shape, the statuses, the inventory table, the limits and the two name
functions. [RC-TA](../adr/RC-TA.md) gains the inventory and verify routes and the changed answers
of the capture, upload, job and task routes. The audit's findings in
[the review](../wip/review-2026-12-24.md) are marked as each step lands.

## Links

- [The audit of 2026-12-24](../wip/review-2026-12-24.md): findings I1 to I12 and H1 to H9.
- [RFC-0020](RFC-0020-render-agents-anywhere.md): versions and roles between server and node.
- [RFC-0021](RFC-0021-shared-render-capacity.md): members, whose isolation this RFC's limits and
  declarations support.
