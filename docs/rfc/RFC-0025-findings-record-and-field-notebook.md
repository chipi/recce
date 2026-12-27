# RFC-0025: The project's findings record, and the field notebook on the phone

> Status · Draft v0.2 · 2026-12-27 · the owner approved the design as amended by an independent
> review (accepted in principle); it closes into an ADR when its closing evidence exists
> TA anchor · [RC-TA §components/studio-engine](../adr/RC-TA.md#components) · §components/studio-ui · §components/capture-app · §contracts/engine-api · §constraints/C4 · §constraints/C8
> Related · [RFC-0024](RFC-0024-ai-pathways.md) · [gap-list interface](../reference/gap-list-interface.md) · [the ruler](../reference/ruler.md) · [RFC-0019](RFC-0019-robot-link.md) · [RFC-0007](RFC-0007-one-project-on-two-computers.md) · [RC-03 §3](../photogrammetry/concept/RC-03-data-catalog.md) · [v2 plan](../wip/v2-plan-2026-12-26.md)
> Closes into · ADR (pending)
> Why this is an RFC · What counts as the same finding after a new pass, what may be called closed, where a person's notes live and how a phone that was offline brings them back each have several workable shapes, and a wrong one loses notes or reports progress that did not happen.

## The question

How does Recce keep what it found about a project, and what a person noted, from one capture round
to the next, and put the next round's plan on the phone?

It answers two asks of the owner (2026-12-27). One shape for all findings, raised to the project
and tracked across passes and capture rounds. And the field notebook of the
[v2 plan](../wip/v2-plan-2026-12-26.md) (Stream 2, item 5): after a round the person writes notes;
Recce combines them with what it found into one checklist and a plan; both travel to the phone,
where the plan is read and notes are written. [RFC-0024](RFC-0024-ai-pathways.md) leaves this out
(its use case U2) because it has to work with no model and reaches the phone.

The record is also the coach's own validation data: it says whether, after the action a person
ticked, the finding it answers is closed. That is evidence, one pass against one pass, for the guard
[RFC-0024](RFC-0024-ai-pathways.md) sets on a coach made of rules in its closing evidence: a finding
that does not track the figure it claims to explain is removed.

## What exists (2026-12-27)

### The rules and the level each works at

| Source | Where | Level | Kept |
|---|---|---|---|
| Gap list | `src/recon/gaps/` (`build_gaps`) | A live preview | `gaps.json` in the preview's reconstruction folder (`service/runtime.py`) |
| Advice for the next capture | `src/recon/advice.py` | A preview snapshot, its gap list and the latest full pass's datasheet | Not kept; computed per request (`Runtime.advice`) |
| Why a photograph was not placed | `src/recon/photo_reason.py` | One photograph of a full pass | Measures and reasons in the datasheet's `sfm` block |
| Limits | `stages/datasheet.py` | A full pass | `limits` in `datasheet.json`: sentences without codes |
| Readiness stamps ("fit for") | `apps/studio/src/lib/readiness.ts` | A datasheet, in the browser | Not kept; no stamp is computed in `src/recon` |
| Coach | `src/recon/coach/` (commit `0fca586`) | A full pass, a preview beside it, a scorecard if given | A JSON file the caller names (`recon coach analyse --out`) |
| Scorecard | `src/recon/ruler/` | A reconstruction | A folder the caller names |

- The gap list's lifecycle in the [interface note](../reference/gap-list-interface.md) (claims,
  `dismissed`, `still_open`, the verbs brief, plan, release and diff) is design. The code writes
  `open` and `closed`, and `matched_from` is always empty (`gaps/__init__.py`).
- Gap ids are stable within one preview session only. `GapTracker` lives in memory and starts at
  `gap-0001`; a restarted Studio replays the stored photographs into a new preview reconstruction
  (`service/runtime.py`, `_rebuild`, `_ensure_session`).
- The list shows at most five places of each region kind (`MAX_PER_KIND`) and counts the rest in
  `left_out`.
- The coach's finding is `id`, `title`, `severity` (`blocks`, `weakens`, `note`), `evidence` (each
  with `what`, `value`, `unit`, `source`), at most 50 `photographs` with a count of `more`,
  `because`, `actions` and an optional `where` (`coach/findings.py`). Actions come from a menu with
  a `kind` of `capture`, `processing` or `reference` and `recce_can` (`coach/actions.py`).
- The coach borrows: it takes the newest `gaps.json` beside the pass that shares a run
  (`coach/facts.py`), reads a gap's nearest photograph out of its sentence, and imports private
  names of `advice.py` (`coach/findings.py`). No Studio route or page for it is found.

### How a project keeps things

- A catalog (`recce/catalog.sqlite3`, `project/store.py`) with runs, photographs, reconstructions,
  jobs, shares and a `history` table with `who` and `client`. The `runs` table's `notes`
  column records which phone made a run (`service/app.py`); no table of a person's notes or of
  findings is found.
- Each pass is a folder under `recce/reconstructions/`, with `datasheet.json`, `cameras.json`
  and the products (`service/fullpass.py`).
  [RC-03 §3](../photogrammetry/concept/RC-03-data-catalog.md) already counts notes
  among what only the catalog holds.
- An export is a zip of the photographs, the catalog, the project's other files and, unless left
  out, the reconstructions (`ProjectStore.export`). An import refuses a catalog with a table it
  does not know (`project/archive.py`, `_TABLES`).
- Catalogs and storage locations: [ADR-0004](../adr/ADR-0004-catalogs-and-storage-locations.md),
  [ADR-0006](../adr/ADR-0006-where-a-catalogs-parts-live.md).

### What the phone shows of the analysis today

| Screen | Shows | Source |
|---|---|---|
| Capture | A coverage veil from the phone's own mesh; NEXT with the first gap, else the advice's few words; gap markers in the room, arrows, a floor map; "Slower" and "Also from higher or lower" | `apps/ios/README.md`, `CaptureScreen.swift` |
| End of run | Counts of the run and why photographs were held; "Next time" with the advice (title, what to do, why); the open gaps on a floor map with cards and their photograph; "Capture the gaps" | `StartEnd.swift`, `GapViews.swift` |
| Results | The latest full pass: the model, the placed count and scale, the first warning, what it is fit for, its limits, and each photograph that was not placed with its sentence | [RC-IA](../uxs/RC-IA.md#a-projects-results-on-the-phone), `apps/studio/src/routes/phone/` |

- The advice and the gaps are held in memory (`AppState.swift`, `LiveRun.swift`); no file write of
  either is found. While the Studio does not answer, the project list read last is shown greyed
  and no capture starts (`Projects.swift`, `canStart`). A run is made at the Studio at the first
  photograph (`AppState.openRun`); photographs of a run already made wait on the phone.
- A gap has a marker only when its runs began since the app started: ARKit starts a new world at
  each launch and the app saves none (`apps/ios/README.md`).
- A phone's token may read projects, gaps, advice, datasheets, photographs and thumbnails, make
  projects and runs, send photographs and delete a run (`service/auth.py`, `ROUTES`). The gate
  removes this machine's paths from what a phone is answered (`service/redact.py`).
- The demo answers from files in the app (`Sources/Demo/`, `StudioBrowsing`) and keeps nothing.

## Use cases

**Where**: Phone, Studio, Machine. **When**: 1 (first slice), 2 (next), L (later), X (recommended
against).

| # | Who: wants | Where | Reads, does | What can go wrong | When |
|---|---|---|---|---|---|
| N1 | Shot a room yesterday, goes back today: reads the plan on the way, ticks items while shooting, notes a locked door | Phone | Plan, ticks (2), a note on an item (2) | No marker in the room for yesterday's places; the person expects one | 1 (read), 2 (write) |
| N2 | Diver planning the next dive on the boat, offline, with last dive's findings | Phone | The kept notebook; reorders, skips | The phone does not hold it because nobody opened the project ashore | 1 (read), 2 (write) |
| N3 | Camera or GoPro set with no live preview, such as halls of a museum visit shot for pictures, with limited time next visit | Studio, Phone | Coach findings, hand-added items, own order | No gap list exists, so the plan names photographs, not places; a picture set is judged as a coverage set | 1 |
| N4 | Hands the plan to another person who will shoot | Studio | A printable page of items with pictures | Pictures of a private place leave; pairing a friend's phone gives it every phone right | 3 (page) |
| N5 | Three passes: what did each change buy | Studio | History of passes and findings | A difference within run-to-run variation read as progress | 1 (counts) |
| N6 | An agent asked where the project stands (RFC-0024 U6) | Machine | Findings, states, plan, notes | A note read as an instruction | 2 |
| N7 | A robot's planner takes gaps as goals (U23) and claims them (U24) | Machine | Places; a claim | A claim read as done; a viewpoint inside a wall | L |
| N8 | The coach's "what to shoot" becomes checklist items; "what to run" stays in the Studio | Studio, Phone | Actions by kind | A processing action on a phone that cannot run it | 1 |
| N9 | A note is wrong or outdated | Studio, Phone | Edit, delete; the date and the pass it was written after | An old note steers the next round | 1 |
| N10 | "That wall is meant to be blank": dismisses a finding, and the next pass raises it | Studio | Dismiss with a reason | It nags again; or a real loss stays hidden behind an old dismissal | 1 |
| N11 | A round ends: which items did it answer | Phone | The preview's evaluation | "Done" said of what only a full pass can judge | 2 |
| N12 | Notes edited on the phone and in the Studio while apart | Both | Sync | One text overwrites the other | 2 |
| N13 | Looks at the model at a desk and pins a note to a spot | Studio | A note on a place | The place moves in the next pass's frame | 2 |
| N14 | Takes a picture as a note: the door's sign, the tide table | Phone | A note picture | It enters the reconstruction or a share | 3 |

| Recommended against or left out | Why |
|---|---|
| A model adds, ticks, closes or dismisses items | A dropped or invented gap costs a second visit; a model may reword only |
| An item ticks itself from where the phone stands | The phone does not know where it is across app sessions, and standing somewhere is not shooting it |
| A walking route through the items | Recce knows no free space; the order is severity and capture order |
| Reminders and push notifications | The Studio has no way to reach a phone that is away, and no case needs one |
| Notes or findings in a share | A share is public to whoever holds the link; notes hold private remarks |
| Voice notes | Audio files, playback and size, for a case the keyboard's dictation covers; later |

## What the use cases ask of the design

| Capability | Cases | Sections |
|---|---|---|
| One shape, whatever the source | N5, N6, N8 | A |
| Identity across passes that admits when it does not know | N5, N10, N11 | A |
| Works for photographs alone, with no gap list | N3 | A, E |
| A person's acts kept apart from computed results, never overwritten | N9, N10, N12 | B, D, F |
| Readable and writable with no Studio in reach | N1, N2 | F |
| Stated limits of "done" | N5, N11 | A, E |

## Proposed design *(proposed)*

### A. The finding

**The coach is the single producer** of the record. It already consumes the gap list and the advice
(`coach/facts.py`, `coach/findings.py`), so no second component maps their outputs into findings.

The coach's shape, plus four fields:

| Field | Holds |
|---|---|
| `rule` | The rule's id (`photographs-not-placed`, `gaps-not-seen`) and the rule set's version |
| `source` | What the coach took it from: its own measures, `gaps`, or later `limit` and `stamp` |
| `subject` | What it is about: the project, a set of photographs, or a place |
| `place` | A record-made id, the frame and reconstruction it is given in, position, radius, the photographs that saw it, the nearest photograph |

Rules stay where they are. The coach fills the record from their outputs:

- One subject has one finding. A photograph's reason (`photo_reason`) is evidence inside
  "not placed", not a finding each; the gap list's one gap per unjoined photograph folds into the
  same finding. An advice item is the live view's wording, not a second finding, where a coach
  rule or a gap covers its subject; its id maps to the same action menu.
- Gap levels map as the coach maps them: `major` to `weakens`, `minor` to `note`.
- Each region gap is a finding with a place. The coach's one finding per gap kind is their group
  heading.
- Limits and stamps join later (section C). The Report shows them from the datasheet as today.

| | One shape, one finding per subject (proposed) | Each source keeps its own list, shown side by side |
|---|---|---|
| Gives | One state and one dismissal per problem | No mapping code; each rule set unchanged |
| Costs | A mapping per source, maintained | The same wall listed by gap list, coach and advice, dismissed three times |

**The first slice matches without place identity.** Photographs alone are the main case, and
nothing closes a place for them until a full pass produces places. In slice 1 a finding is matched
by `(rule id, subject)`, where the subject is a set of photographs or the project; its states are
`new`, `open`, `gone`, `returned` and `not_checked`, beside the person's `dismissed`, and a
dismissal is by `(rule, subject)`. `gone` stands where the table below says `closed`, with the same
proof. A finding that comes back is `returned`, not `new` (owner, 2026-12-27): its notes, ticks and
history stay with it, and the record counts how many times it has returned. A finding that keeps
returning says that what was tried does not answer it, which is the coach's own evidence against
the action it proposed. Matching places by the
similarity alignment comes when a full pass produces places. The coach gives some already, without a
new gap stage (`coach/facts.py`): `thin_places`, up to five centres where most of the surface seen
by fewer than three cameras lies, and `far_places`, up to five centres where most of the sparse
points far from the mesh lie (no `far_places` without sparse points). They are positions in the
model's frame, with no id, radius or nearest photograph, shown with their finding and not matched.

**Identity.** What is stable: the rule's id, a photograph's `(run_id, photo_id)`, the capture
order. What is not: gap ids across preview sessions, the frame across passes (a photographs-only
pass has its own origin, scale and orientation, `service/pass_cameras.py`; phone runs of different
app sessions start in different ARKit worlds).

| Subject | The same finding when | The photograph set |
|---|---|---|
| Project (size unknown, model in pieces) | Same rule | None |
| Photographs | Same rule | State, not identity: the change is "11 no longer listed, 3 new" |
| Place (after slice 1) | Same kind, and the two centres lie within their radii after the frames are aligned | Kept with the place |

Two rules hold for every subject. An ambiguous match, one to many after a split or a merge, is
`not_checked`, with the reason. A change of a rule's version does not restart identity:
`(rule id, subject)` stays and the finding is marked "rule changed", so that notes and ticks are not
orphaned.

Frames are aligned by the similarity over shared camera centres that the Studio and the ruler
already use (`pass_cameras.similarity`). It needs enough shared cameras and a fit that holds; when
there is none, places are not matched, and the record says so.

The alternative for places, keeping the gap tracker's ids by saving it with the project, costs
less and breaks at the first restart before the change, at a re-solve that moves the frame and at
a full pass, which has no tracker.

**States.**

| State | Set when | By |
|---|---|---|
| `new` | First evaluation that has it | Record |
| `open` | Still there | Record |
| `closed` | The rule ran again with its inputs and no longer fires (proof below) | Record |
| `returned` | Was closed, fires again; the record keeps the number of returns | Record |
| `not_checked` | The newer evaluation could not judge it: no gap list, frames not aligned, inputs missing, the place ranked out of a list whose `left_out` counts that kind | Record |
| `dismissed` | The person waived it, with a reason | Person |

**What closed needs.** Absence is not proof. The same rule version ran with the same inputs:

- A photograph finding: its photographs are now placed, or confirmed. Photographs rejected or
  trashed are reported as "removed", not as solved.
- A place: the newer surface exists inside its region, the gap's own `close_when` is met for the
  photographs that see it (the nearest one among them), and the newer list has no gap of that
  kind there.
- A rule whose version changed closes nothing in the first evaluation under the new version; its
  findings keep their identity and are marked "rule changed".

In the first version a full pass has no gap list, so only a preview closes places.

**Across passes and rounds.** Each evaluation names the reconstruction, the runs it covers and the
settings it was made with. The record reports what differs from the evaluation before: runs added,
settings changed, items ticked, findings closed, new and returned, photographs that moved between
"listed" and "not listed". It says "after", never "because": one pass against one pass cannot
tell a change from run-to-run variation ([the ruler](../reference/ruler.md) compares three with
three). Figures shown for progress are counts from the record; a scorecard comparison joins when
scorecards are stored with a project (later, as files beside each reconstruction).

**Dismissal.** It holds across passes. A dismissed finding that gains photographs it did not list
at the time, or rises in severity, comes back once, marked "dismissed before", with the old reason.
The alternative, dismissed for ever, hides a corridor lost later behind "that wall is blank". The
gap-list note's rule stays: an agent's token cannot dismiss.

### B. Where the record lives

In two places, by what made it:

- **Computed evaluations**, the findings of a pass, are JSON files beside the reconstruction they
  judge, as `gaps.json` already is beside a preview (`service/runtime.py`).
- **A person's acts**, notes, dismissals, ticks and the plan's order, are tables in the project's
  catalog, matched to findings by `(rule id, subject)`.

| | Hybrid (accepted) | Everything in the catalog | Everything as JSON files |
|---|---|---|---|
| Writes | One transaction for a person's acts; an evaluation is a file of its own | One transaction; phone, Studio and a pass can write at once | A lock and a merge to write |
| Export and copy | A person's acts travel with the catalog; evaluations travel with the results | Travels with the catalog, with or without results | Travels if kept outside the reconstructions |
| Cost | Computed findings leave with their reconstruction; the schema cost below, for the person's part only | Large recomputable rows in the catalog; the schema cost for all of it | An older Studio ignores the files, and a person can read them |

**The cost of the person's part.** The catalog's schema number is `PROJECT_SCHEMA` in
`project/store.py`. A newer Studio raises it in `recce/project.json` when it first opens and
migrates a project (`_migrate`, `_repair`, `_raise_schema`), and an older Studio then refuses the
project: "it was made by a newer Recce: update the Studio" (`Project.__init__`). So, unless the
raise is made to wait for a person's first act, it applies to every project a newer Studio opens,
with or without a note. An older Studio also refuses to import an archive whose catalog holds a
table it does not know, so the new tables join `_TABLES` in `project/archive.py`. The evaluation
files raise nothing: an older Studio ignores them.

- **Written** when the coach is run. Wiring it to the end of every preview run and full pass waits
  for a measurement of what it costs, a condition of slice 1: the coach renders up to 300 cameras
  and measures up to 600 photographs (`MAX_RENDERED`, `MAX_MEASURED` in `coach/facts.py`). It runs
  off the request thread; a failed evaluation leaves the last record and says so.
- **Recomputed**: the current findings, from the newest evaluation's inputs. **History**: what
  each evaluation listed, kept as long as its reconstruction, and everything a person did, kept in
  the catalog. An evaluation cannot be recomputed once its reconstruction is deleted.
- **Size for 10,000 photographs** (arithmetic, not measured): tens of findings per evaluation; a
  finding that lists all 10,000 photographs takes under 1 MB; five such findings over ten
  evaluations take about 50 MB at most. The record keeps every photograph, so the coach's cap of 50
  is a cap of what is shown, not of what is stored.
- **Export** carries a person's acts, notes included, and the evaluations with the reconstructions
  unless those are left out. The export dialog offers "without notes" (2).

### C. What the rules and the pass have to start producing

R4 and R5 come first: the nearest photograph as a field, and public wording from the advice. The gap
list already has the field (`place.from`, `gaps/__init__.py`), and the coach is being changed to
read it.

| # | Requirement | Produced by | Cost | Needed |
|---|---|---|---|---|
| R1 | A pass names the preview it goes with | The snapshot the Studio sends; `stages/datasheet.py` writes it | One field | First |
| R2 | A phone-pose pass keeps which photographs the pictures confirmed | The same; the snapshot's `held` list | A list in the datasheet | First |
| R3 | The coach gives every photograph of a finding, and its places with their photographs | `coach/findings.py` | Small; larger output | First |
| R4 | The nearest photograph of a gap is read as a field. The gap list writes it as `place.from` (`gaps/__init__.py`) for surface and edge gaps | `coach/findings.py`; no stage change | Small | First |
| R5 | The advice's wording of a gap kind is a public function | `advice.py` | Small | First |
| R6 | A gap list and coverage for a full pass, for phone and photographs-only projects | A new stage from the mesh and cameras | Compute per pass, not measured; thresholds are [RFC-0002](RFC-0002-coverage-rule-thresholds.md)'s | Later |
| R7 | Limits carry stable codes | `stages/datasheet.py` | Each limit sentence gets an id | Later |
| R8 | Readiness stamps computed in the engine, so the record and the Report agree | A move from `readiness.ts` | A port with its tests | Later |
| R9 | Which photographs saw each sparse point, and each photograph's lens | The camera stage (`stages/sfm_colmap.py`) | A file that grows with points times views | Later |
| R10 | Stage times, peak memory and the node's allowance in the project's files | `service/fullpass.py`, from the server | A small file per pass | Later |
| R11 | Per-photograph measures of lens haze and an obstructed lens | `photo_reason.measure`, in the camera stage | Thresholds need data | Later |
| R12 | A phone-pose pass keeps the sparse points the pictures confirmed | The preview snapshot's `points`, carried into the pass | A file per pass | Later |

Until R6, a photographs-only project has findings about photographs, pieces, matching, lens, size
and coverage figures, and no places from a gap list.

### D. Notes

| Field | Holds |
|---|---|
| `id` | Made where the note is written |
| `text` | Plain text, at most 2,000 characters |
| `written_at`, `edited_at`, `by` | Time on the device; the Studio, a named phone, later a named agent |
| `about` | Nothing, a finding, a place, or a photograph |
| `after` | The latest pass or run when it was written |
| `for_next` | Whether it is a plan item |

- A place is kept as position, frame and reconstruction, with the nearest photograph, so it stays
  findable when the frames cannot be aligned.
- Delete leaves a marker, so that sync does not bring the note back; a deleted note can be
  restored. Edits keep the earlier text.
- Nothing deletes an old note. It shows its date and "written before the pass of 3 January"
  (the dates come from the record).
- **A note picture** (3) is the current capture frame flagged as a note, or is taken only outside a
  run. The capture owns the camera: after an interruption ARKit looks for the room for 15 s and then
  a new run starts (`apps/ios/README.md`, "What the phone guards"), so a note picture taken on
  another screen during a run can end it. It is kept under `recce/notes/`, apart from the runs. It
  is never a capture photograph, enters no pass and no share, and does not count as a photograph of the project. The
  alternative, a flag on an ordinary photograph, costs less and puts a tide table into the
  reconstruction the first time a filter is missed.
- **Untrusted text.** A note an agent or a model reads is data: in named fields, length limited,
  never part of an instruction ([RFC-0024](RFC-0024-ai-pathways.md) section E).

### E. The plan for the next round

Plain code builds it from open findings that have `capture` or `reference` actions, notes marked
`for_next`, and items added by hand. `processing` actions are listed in the Studio only, with a
Run button where Recce can; the phone shows their number.

- **An item**: the action's words, the finding it answers, a picture and a place where known, and
  a state: `to do`, `done`, or `skipped` with a reason. Without a marker in the room it shows its
  nearest photograph at 512 px by default.
- **Order**: the person's own order, once set. Before that: severity, then capture order of the
  nearest photograph, so neighbours in the walk sit together.
- **A tick is not proof.** "Done" is the person's; "confirmed" appears only when an evaluation
  closes the finding. An item ticked whose finding stays open says "you marked this done; still
  seen".
- A regenerated plan keeps each item's state and order by the finding's identity.
- **A model** may reword items under RFC-0024's honesty rule (section F): the plan item id is the
  anchor, one text per item. It adds, removes and reorders nothing. With no model the plan is
  complete.

The alternative, a free checklist that findings are copied into once, is simpler and goes stale
at the next pass: nothing connects an item to whether it was answered.

### F. The field notebook on the phone

**What travels**, per project: the plan, the open and dismissed findings, the notes, a small
picture and a place for each. No mesh, no points, no photographs at full size. With the existing
thumbnails (192 px, and 512 px for an opened item) a notebook of 100 items is a few megabytes
(estimate, not measured).

**When**: on opening a project while the Studio answers, and on **Take this project with me**,
which fetches everything and says when it is complete and from what date. Not at pairing: no
project is chosen then. The alternative, every project synced in the background, needs no
foresight and costs space, time and a background job for projects nobody returns to.

**Offline**: read (1); tick, skip with a reason, write and edit notes, reorder (2); take a note
picture (3). The tick is designed for one thumb, because the camera is in the other hand. The
notebook does not make capture work offline: a run is still made at the Studio (out of
scope).

**During capture** (2): the NEXT line keeps the live gap first; with none, the first open plan
item. An item whose place lies in the current ARKit world gets the marker a gap has. An item from
an earlier app session gets its photograph ("start where this was taken", at 512 px), not a marker:
the phone cannot know where it is. Saving ARKit's world map would change that and is later work.

**End of a run** (2): "This round: 3 items no longer listed by the live preview", from the
preview's evaluation, with "a full pass confirms". Items the preview cannot judge stay as ticked.

**Coming back.** The phone keeps a list of its changes, each with an id, and sends them when the
Studio answers; sending one twice changes nothing. A change for a project the open catalog does not
list is held, as a run is (`UploadQueue.swift`). The rule that loses nothing:

| Met | Result |
|---|---|
| The same note edited in both places | Both texts kept, as two notes, the phone's marked "also edited" |
| Deleted in one place, edited in the other | The edit wins; the note is back |
| Item states from both | Both kept and shown with the device named, as notes are; no device's time chooses one |
| The finding was closed by a pass meanwhile | The tick or note attaches to the closed finding and is shown in its history |

This is the log-and-merge that [RFC-0007](RFC-0007-one-project-on-two-computers.md) proposes,
small enough to build for these two tables first. The alternative, the Studio's copy wins, is a
page of code less and discards a note written on a boat.

**What a phone may do.**

| Today | Adds |
|---|---|
| Read projects and analysis, capture, send, delete a run | Read the notebook (1); add, edit and delete notes, tick and skip items (2); send a note picture (3) |

A friend's paired phone has every phone right, the writes included: the Studio does not tell one
paired phone from another in what it may do (`service/auth.py`, `ROUTES`).

Dismissing a finding stays in the Studio: skip is the field's answer, and dismissal changes what
every later evaluation reports. The notebook routes send note text as written, outside the path
redaction: the words are the person's. **On this phone** in Settings
lists each notebook kept, its size and its unsent changes;
pairing with another Studio asks first, as it does for runs.

**The demo** answers a sample notebook from the app (`DemoStudio`); ticks and notes last until the
demo closes. An older Studio answers 404 and the app shows no notebook.

### G. The Studio's screens

- **Plan** (new page, `/projects/{id}/plan`, a tab between Report and Jobs). Top: "Since the last
  pass": closed, new, returned, not checked, with what was added or changed. Then the plan: rows
  with a drag handle, a thumbnail, the item, its state, a note button; "Add item". Then "In the
  Studio": processing actions with Run. Then notes, newest first. A counts line gives the findings
  open, closed and new after each evaluation. Buttons: Print (3).
- **Findings** (on the same page, a second view): filters by state and severity; a card with
  title, why, evidence, photographs (opening the Library filtered to them), "Show in the model",
  actions, Dismiss with a reason, Add note. Dismissed findings are listed under their own filter.
  This is the Studio's page for the coach, which has none today.
- A **Passes** view, one row per evaluation, is cut: the counts line suffices.
- **Live view**: each gap card gains its state (new, seen before, dismissed) and "Add note".
  Dismissed gaps are hidden behind "Show dismissed".
- **Next capture** (the live view's panel): the advice as today, then "From your plan: 3 items".
- **Report**: unchanged in content; one line, "7 findings, 2 new", links to Findings.

The alternative, no new page and the record folded into the live view and the Report, adds no
navigation and leaves notes and history without a home.

### H. Machines

- **An agent** (RFC-0024 U6): read tools `list_findings`, `get_plan` and `list_notes` over
  `agent-view` routes, listed in the agent route table, with note text in marked fields (2).
  Writing notes comes with an acting scope; dismissing never does.
- **A robot's planner**: a claim on a place (`client`, `plan_ref`, `until`, as the gap-list note
  defines `mark_gap_planned`) is a row beside a person's tick. A claim says planned, not done, and
  expires. Gaps stay what a planner reads for goals; the record adds which are dismissed. Frame
  and `usable_as_goal` rules are the gap list's, unchanged. Later, with RFC-0019.

### I. Testing

- Matching, on fixtures: the same passes twice (nothing new, nothing closed); photographs added
  that place the lost ones; a frame turned and scaled; no shared cameras (not checked); a place
  ranked out of the list (not checked); a rule version raised.
- A test that no evaluation changes a note, a tick or a dismissal.
- Matching in slice 1: an ambiguous match is not checked; a rule version raised keeps notes and
  ticks on their finding.
- Sync, on a fixture: each row of the conflict table; a change sent twice; a change for a project
  in another catalog.
- An export and import round trip with notes, and with a note picture from slice 3; a share holds
  neither.
- The route table test covers the new routes for phone and agent tokens.
- On a phone: the notebook read in flight mode.

### J. Out of scope

Capture with no Studio in reach; saving ARKit's world map; several people with their own notes and
rights; notes in shares; voice; a walking route; a model that writes items; the sync of a whole
project between two computers (RFC-0007).

## The first version and what follows

| Slice | Holds |
|---|---|
| 1 | The record from the coach, which reads the preview's gap list; matching by `(rule id, subject)`; dismissal; R4 and R5 first, then R1 to R3; text notes and the plan in the Studio; the phone reads the plan and notes, kept for offline. Condition: the coach's run time is measured before it runs by itself |
| 2 | The phone writes: ticks, skips, notes, the sync rules; "answered this round"; agent read tools |
| 3 | Limits and stamps as findings (R7, R8); the full-pass gap list (R6); scorecards with a project; robot claims; model rewording; note pictures; printing the plan |

Place matching comes when a full pass produces places (section A).

Slice 1 serves a photographs-only project (N3) through the coach, which needs no gap list. Slice 1
without the phone is smaller by the notebook route and an iOS screen and answers only half of the
owner's ask.

## Alternatives considered

Each section states its own. Over the whole:

- **Notes only, no record.** A notes field per project and a list on the phone. Small, and it
  delivers no progress, no plan from findings and no dismissal that holds.
- **Extend the gap list to hold everything.** One document that software already reads. Gaps are a
  preview's places with a geometry; photograph, lens and size findings have none, and the list is
  replaced at each preview.
- **Recompute, keep nothing.** Always consistent with the newest rules; no history, no states, and
  no place for a person's answer.
- **The phone holds the notebook and the Studio reads it.** Works with no sync rules until the
  second phone, or a note written at the desk.

## Trade-offs

- Computed findings are deleted with their reconstruction; only a person's acts outlive it.
- A record is one more thing that can disagree with the newest pass; each entry names its
  evaluation.
- Matching places is inexact; the design prefers "not checked" to a false "closed", so progress is
  under-reported.
- A schema raise, for the person's acts, keeps an older Studio from opening the project.
- The phone holds pictures and remarks about a place; a lost phone holds them too.

## Open questions

| Question | Recommendation |
|---|---|
| The time the coach takes on 10,000 photographs, at each pass | Measure before it runs by itself, a condition of slice 1; its samples are capped (`coach/facts.py`) |
| How far two centres may lie apart and be one place (after slice 1) | The gap tracker's rule (radii), checked on a phone set shot twice |
| Whether a scale that changes between passes (a typed distance) breaks matching | No: the similarity absorbs scale; verify on a fixture |

## Closing evidence

1. A test on fixtures gives each state, and no `closed` without its proof.
2. On one of the owner's sets, three passes with photographs added between them: the record's
   closed, new and not checked findings, each checked by eye, the wrong ones written down.
3. A phone takes a project along, is switched to flight mode and shows the plan and notes (slice
   1); ticks and notes made offline arrive with a concurrent Studio edit kept (slice 2).
4. The owner shoots a second round from the plan and says whether it was the list wanted in the
   field.

Closing gate: owner captures.

**Independent review.** By the owner's standing instruction (2026-12-27), the first outcomes of each
stage go to an independent review before conclusions are presented as settled.

## How this closes

An ADR for the finding, its identity and states and where the record lives; an ADR for the
notebook, the phone's rights and the sync rule.

## Decisions for the owner

**Decided (owner, 2026-12-27): all twelve as recommended, with the amendments of an independent
review** of this draft and RFC-0024: "RFC is good, consider it approved". The amendments are marked
below; the sections above read as amended. The review ran no code and did not look at the
photographs.

Further amendments: the coach is the single producer (section A); an ambiguous match is not checked
and a rule's new version keeps identity (A); the run cost is measured before the coach runs by
itself (B); the field notebook's note picture, two-device states, a friend's phone, the 512 px
photograph and the one-thumb tick (D, E, F); the Passes view is cut, and printing and note pictures
move to slice 3.

1. Is there one record with one finding per subject, fed by the existing rules, which stay where
   they are? (Recommended: yes.)
2. Does the record live in the project's catalog, accepting that an older Studio cannot open the
   project afterwards? (Recommended: yes.) *Amended: a hybrid. Computed evaluations are JSON files
   beside their reconstruction; a person's acts are in the catalog, and the cost applies to them
   (section B).*
3. May Recce say "not checked" rather than "closed" whenever it cannot prove a finding answered,
   and "after", never "because of", for progress between passes? (Recommended: yes.)
4. Does a dismissed finding return once when it grows or worsens? (Recommended: yes.)
5. Is the first slice the record, states, dismissal, notes and plan in the Studio, and a
   read-only, offline notebook on the phone? (Recommended: yes; writing on the phone is slice 2.)
6. Do ticks stay separate from "confirmed", so that only an evaluation closes a finding?
   (Recommended: yes.)
7. Does a phone get only a skip, with dismissal in the Studio? (Recommended: yes.)
8. Does the phone keep a project's notebook when the project is opened or on "Take this project
   with me", not every project in the background? (Recommended: yes.)
9. When the same note is edited in two places, are both kept? (Recommended: yes.)
10. Are note pictures kept apart from the capture, never in a pass or a share? (Recommended:
    yes.)
11. Does a full pass's own gap list (R6) wait for slice 3, so that photographs-only projects have
    no places until then? (Recommended: yes; the alternative moves a new stage with unmeasured
    thresholds ahead of the notebook.) *Amended: slice 1 has no place identity at all; findings are
    matched by `(rule id, subject)`. The coach's `thin_places` and `far_places` are shown, not
    matched.*
12. Do the plan and notes work with no model, a model only rewording items? (Recommended: yes.)
