# ADR-0042: A pass records everything that was chosen

**Status:** Accepted
**Date:** 2026-12-30
**TA anchor:** [RC-TA §contracts/engine-api](RC-TA.md#the-record-of-a-pass)

## Context

A finished pass keeps its datasheet, the settings that decide whether it is out of date and a
reference to a workflow by id and version. A workflow can be deleted, changed or live in another
Studio, and a default can move. What 0.2 does not write down, a later version cannot bring back.
The owner: the photographs and the record are the project
([PRD-0003](../prd/PRD-0003-from-photographs-to-a-finished-result.md)).

## Decision

**The record is `made_with.json`, extended.** It already sits beside each pass and says what the
pass was made with. It gains a format number, `format: 1`, and these keys beside the ones that are
compared to tell whether a pass is out of date (`recipes`, `settings`, `versions`, `job`):

| Key | Holds |
|---|---|
| `recorded_at`, `recce` | When; the Studio's version and its installer's build |
| `workflow` | Id, name, version, description, `based_on` and its own steps |
| `job_recorded_as` | Only where the job is filed under another workflow than it read |
| `steps` | Every step of the catalogue: `on`, and each setting's `value` and whether it is the `default` |
| `asked` | Products, what was added, `from_scratch`, what was left out, the job's parameters |
| `working` | The working size and what the stages made of it |
| `stages` | Each stage: version, the node's Recce and build, and every parameter's `value` and where it is `from`: `job`, `node` or `stage` (its default) |
| `tools`, `matching` | The libraries the camera solve named, and how it matched |
| `runs`, `develop` | Each run, a video's frame settings, and the develop recipes in full |
| `photos` | `sent` and `left_out`: run, photograph, hash, and why it was left out |
| `scale` | The state, markers or GPS, the person's `trust` and distances |
| `carried` | From which pass, and which products |

It is written when the pass comes home. A distance given or removed afterwards rewrites `scale`.

**Stage defaults are written as values**, from a table in `recon.service.pass_record` that a test
holds to the stages' own. A server says the version of each stage a node ran
(`made_by.versions`).

**Nothing that names a place, a machine or a secret.** No node names, server address, label or
token: a step set to named nodes says only `nodes_named`.

**It travels with the photographs.** A project's export and a catalog's backup hold it, also when
they leave out results. A pass from before has no `format` and is left as it is.

**Read from an archive, it is data from someone else.** A reader takes it only as an object with a
whole-number `format`, and uses nothing in it as a path.

**One project made by each release is kept** under `tests/fixtures/releases/`, made once by
`scripts/make_release_fixture.py`, and every later version opens it.

## Consequences

- An OpenMVS or Brush version is not in it: no node reports one. The stage's version and the node's
  build stand for them.
- A stage version from a server before this one is null.
- The preview's own settings are not in it: the preview is not a pass.
- 2026-12-31: the first line above is out of date. Where a result says which program made it
  ([ADR-0046](ADR-0046-native-programs-are-run-as-they-are-and-named.md)), the record holds it under
  `programs`; the version is null where nothing says it.

## Alternatives considered

- **A second file beside it.** Two records of one pass could disagree.
- **Rows in the project's database.** A lean backup and an export without results would carry it,
  but a person cannot read it, and it would not lie beside what it describes.
- **The workflow's id and the version of Recce alone.** It needs every old build to be kept.
