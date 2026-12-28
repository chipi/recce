# RFC-0024: AI pathways

> Status · Draft v0.4 · 2026-12-27 · the owner decided the ten points the same day and accepted an
> independent review of them ([what changed](#review-of-2026-12-27-and-what-changed))
> TA anchor · [RC-TA §stack/mcp](../adr/RC-TA.md#stack) · §components/studio-engine · §contracts/engine-api · §constraints/C4 · §constraints/C8
> Related · [brief](../photogrammetry/concept/RC-brief.md) · [RC-05 §7.6](../photogrammetry/concept/RC-05-design-system.md) · [ADR-0011](../adr/ADR-0011-the-owner-manages-nodes-and-data-from-the-studio.md) · [ADR-0012](../adr/ADR-0012-a-projects-name-goes-only-to-a-server-the-studio-owns.md) · [gap-list interface](../reference/gap-list-interface.md) · [the ruler](../reference/ruler.md)
> Closes into · ADR (pending)
> Why this is an RFC · The owner asks for two ways a model meets Recce (2026-12-25): a person's own agent reads and drives the Studio, and the Studio calls an endpoint the person names. What an agent may read and do, how it signs in, what leaves the machine and how a model's words are kept apart from measured figures each have several workable shapes.

## The question

Which uses of a model serve the people and machines Recce is for, and what do an MCP server and a
model endpoint have to be so that those uses are optional, bounded and honest?

The owner's direction for this draft (2026-12-27): consider all possible use cases and drive the
design from them.

## What is settled

- **Two ways, both opt-in** ([brief](../photogrammetry/concept/RC-brief.md), "What Recce is"):
  Recce is an MCP server for a person's own agent, and a person names an OpenAI-compatible endpoint,
  hosted with their key or local. With it connected, features explain a run, write assessments and
  plans over the rule-based ones, and an agent places labels and shots in the scene. What AI adds is
  marked and checked against the engine's numbers; the engine supplies positions and verdicts.
- **The coach** ([RC-05 §7.6](../photogrammetry/concept/RC-05-design-system.md)): why the result is
  as it is, a plan made only of actions from the engine's own menu, how the person will know it
  worked, what the facts cannot say. An unsupported number is flagged. Without AI, a rule writes the
  plan from the same facts.
- **The MCP server** is the official MCP Python SDK on stdio, a client of the HTTP API with a token
  ([RC-04 §2.4](../photogrammetry/concept/RC-04-technical-architecture.md);
  [gap-list interface](../reference/gap-list-interface.md), answer d). RC-TA §stack/mcp: "Partial",
  the read tools and agent logins built.
- **Thin faces** (RC-TA §constraints/C8), **AI optional** (RC-PA §principles/ai-optional), **the
  originals stay** (§constraints/C4).
- **The person and the agent do the same things** (RC-05 §1, principle 6): one verb list for the
  palette, CLI, HTTP and MCP. This RFC proposes a first version that gives an agent less than the
  person, and says where.
- RC-04 (the cross-cutting rules) says a person's own model, as the coach, "reads only through the
  MCP tools". On the endpoint path the model reads nothing itself, and the Studio builds its facts
  from the same rows the MCP tools answer (section F), so the sentence is true in substance for
  both paths.

## What exists (2026-12-27)

**MCP.** `recon mcp` (`src/recon/mcp_server.py`) is a stdio server with ten read tools (the tenth, `coach_analysis`, gives the coach's plan and findings), `mcp` is a
dependency of the package (`pyproject.toml`), and an agent has a login of its own
(`service/agent_logins.py`): built in commit `f8713f4`. No acting tool exists. The RC-P3 prototype
(`prototypes/RC-P3-quality/mcp_server.py`) is a stdio server with three read tools over one
`quality.json` and no authentication.

**The coach.** In the mock-ups (`mockups/coach_lib.py`, RC-M1, M2, M7) facts and an action menu go
to a model, each number is checked against the fact it cites and each plan step against the menu.
In the RC-M1 run 12 of 14 statements had every number checked and 2 were judgement; one wrong
statement with no number passed (RC-M1 README, "What the checker missed"). In the engine the coach
is an analysis of a pass in plain code with its own action menu (`src/recon/coach/`, commit
`0fca586`; `coach/actions.py`), run from the command line. Its rework into one plan and its read
tool are in progress. `advice.py` words capture advice by rule. Agent-placed annotations are not
built.

**Shown without the coach.** The Studio shows the facts and findings of the latest full pass on its
own, with no model (`GET /projects/{id}/findings`, [RC-IA](../uxs/RC-IA.md#the-full-passs-findings)):
the measured findings of a named list as measured, the other measured ones as not yet checked on
real sets, and the rest as possible causes. The coach reads the same findings: both come from one
analysis and its kept copy.

**Callers.** `src/recon/service/auth.py` lists each route with its caller in `ROUTES`: `public`,
`phone` (either token) or `owner`; a route not listed is the owner's. `service/gate.py` enforces it
before a body is read.

| Token | Made | Kept | May |
|---|---|---|---|
| The Studio's own (launch token) | At first start (`service/login.py`) | `token` in the Studio's home, mode 0600 | Everything |
| A phone's | By a six-digit pairing code | Its SHA-256 in the home's `tokens.json` | Every `phone` route |

A sign-in link hands the browser the Studio's own token. Neither token has scopes; a known token
that is neither the Studio's own nor an agent login's (section D) is a phone's. The `phone` routes
include writes (create a project or a run, send photographs, delete a run). The gate removes this
machine's paths from what such a token is answered (`service/redact.py`).

**The log.** Each project keeps a `history` table with `who` and `client` (`Project.log`,
`project/store.py`); the project route returns the last 50 entries.

**Secrets.** The Studio's own token and the linked servers' tokens (`servers.json`) are files of
mode 0600 in its home. No use of the system keychain is found in `src/recon`.

**Reading.** Routes give projects and runs, the photograph list (paged, `status=unplaced`), one
photograph, the datasheet, the gap list, the capture advice, a full pass's cameras and points,
jobs, inventories, measurements, scale, workflows, and the servers with their nodes.

- The gap list route serves the preview's `gaps.json`. A gap list computed from a full pass is not
  found. `usable_as_goal`, the planar pose, and the verbs brief, plan, release and diff of the
  gap-list note are not found.
- The ruler runs from the command line and writes its scorecard into a folder the caller names. No
  route serves one.
- A project has tags (at most 30, each at most 40 characters). A description is not found.

## Use cases

**Path**: MCP (a person's agent reads or acts), Model (the Studio calls the endpoint), Code (plain
code does it better; no model). **Leaves**, when the model is not on the person's machine: F
(figures, reasons, ids), N (names of projects, files, nodes), P (pictures), 0 (nothing).
**When**: 1 (first features), 2 (next), L (later), X (recommended against). The order within the
first features is section G's.

### Before and during a capture

| # | Who: wants | Path | Reads, does | Leaves | What can go wrong | When |
|---|---|---|---|---|---|---|
| U1 | Anyone: how to shoot this subject with this camera | Code | Workflows, fixed guidance | 0 | A model's general advice read as Recce's measured knowledge | L |
| U2 | Anyone returning (next dive season, site after building): a plan from my notes and last findings | Code first; Model rewords | Notes, gaps, coverage, warnings; writes a checklist | F, N in notes | A gap dropped or invented in rewording | L, own design |
| U3 | Phone user: coaching while shooting | Code | The gap list and its short instructions | 0 | Late or offline model; advice that contradicts the live map | X |
| U4 | Diver on a boat, offline, card just read: which gaps first in the next dive | Code; a local model may order them | Gaps with severity | 0 | A model says an area is covered | L |

### After a capture, and when the result is weak

| # | Who: wants | Path | Reads, does | Leaves | What can go wrong | When |
|---|---|---|---|---|---|---|
| U5 | Anyone: what do I shoot next | MCP | Gaps, advice, not-placed reasons | F, N | Arbitrary units spoken as metres | 1 |
| U6 | Anyone: where does this project stand, how far can I trust it | MCP | Projects, runs, datasheet, jobs | F, N | Limits left out of the retelling | 1 |
| U7 | Anyone: a readable summary of the quality report | Model | Datasheet | F | A wrong figure stated as fact; praise the figures do not support, and readiness stamps restated in a model's words | L, as wording per stamp with that stamp's keys only |
| U8 | Anyone: why is it weak and what do I do (the coach) | Code; a model words it, or MCP | Datasheet, photograph reasons, advice, an action menu | F | A wrong cause with no number to check; an action Recce cannot do | 1 (analysis), later (hypotheses) |
| U8 (hypotheses) | The same: a model proposes a hypothesis and the engine tests it | Model | A rule from a fixed list, photographs | F | Enough guesses make one rule fire by chance; the chosen photographs steer the result | L |
| U9 | RAW diver or photographer with thousands: which photographs or runs to look at | MCP | Paged photograph list, reasons | F, N | An agent pages through 10,000 rows; names with places or people | 1 (read), L (triage) |
| U10 | Anyone: tags and a description for a project | Model | Datasheet, workflow, camera; pictures to be useful | F, P | Private pictures sent; a place or subject invented | L |
| U11 | Underwater photographer: develop settings for colour | Code (chart); Model advises | Develop recipe, pictures | P | Colour changed on a guess | L |
| U12 | Anyone: how big is this room or object | MCP | Measurements, the scale statement | F | A size given where the datasheet says unknown | 2 |

### Running, sharing and printing

| # | Who: wants | Path | Reads, does | Leaves | What can go wrong | When |
|---|---|---|---|---|---|---|
| U13 | Anyone: start a full pass and tell me when it is done | MCP | Starts, waits, reads | F, N | A pass nobody asked for; photographs sent to another person's server | 1 |
| U14 | Anyone: export for Blender or a printer | MCP | Makes an export into a named folder | F, N | A file written somewhere it should not be | 1 |
| U15 | Anyone: will this print, is this ready to measure from | Code | The readiness stamps of the report | 0 | A model overrules a stamp | X as a model's judgement |
| U16 | Estate agent: listing text or an About card | Model | Datasheet, pictures | F, P, N | Invented sizes published; screens and papers in room photographs sent out | L (version 3) |
| U17 | Share viewer: ask questions about the model | None | A share bundle | | A public, unauthenticated path to a model on the person's key | X |

### Nodes, machines and unattended work

| # | Who: wants | Path | Reads, does | Leaves | What can go wrong | When |
|---|---|---|---|---|---|---|
| U18 | Owner of nodes or a friends' server: why is my job waiting, which node is down | MCP | Jobs, servers, nodes | F, N | Members' node names and labels go to a model | 1 |
| U19 | Same: pause, clear, reset nodes, manage members and holdings | MCP | Node and server commands | F, N | A member's data deleted; a running job lost | X |
| U20 | Agent overnight: run passes on several projects | MCP | Starts, waits | F, N | Nodes held all night, a friend's share of them spent | 2 |
| U21 | Agent climbing a ladder of datasets: create, import, run, measure | MCP and command line | Creates projects, imports from disk | F, N | An agent chooses what on the disk is read | L |
| U22 | Agent comparing runs | Code (`recon ruler`, run by the agent's shell) | Scorecards | F | A difference inside the run-to-run range called a change | L as a tool |
| U23 | A robot's planner (robotics-lab): gaps as goals | MCP or HTTP, no model in Recce | Gap list, frame, scale state | 0 on the person's network | A viewpoint inside a wall or in another frame used as a goal | 1 (read), L |
| U24 | The same: mark gaps planned, get the difference after the re-run | MCP or HTTP | Writes plan claims | 0 | A gap claimed and never shot | L ([RFC-0019](RFC-0019-robot-link.md)) |
| U25 | Recce developer: debug a failed pass | MCP, or a shell | Job errors, warnings; logs have no route found | F, N | Error text from a node read as an instruction | 1 (job), L (logs) |

### Writing into the scene, and version 3

| # | Who: wants | Path | Reads, does | Leaves | What can go wrong | When |
|---|---|---|---|---|---|---|
| U26 | Anyone: an agent places labels and shot suggestions in the scene | MCP (writes) | Positions; writes annotations marked AI | F | Marks that look measured; a shot where nobody can stand | L |
| U27 | Publisher: captions for published photographs ([version 3](../wip/v3-plan-2026-12-26.md)) | Model | Pictures, the person's titles | P, N | A wrong exhibit, species or wreck named in public | L |
| U28 | Publisher: a model picks which photographs to publish | | | P | The choice is the person's work; every picture goes out | X |

### Recommended against

| Use | Why not |
|---|---|
| A model decides what to delete or reject | A confident mistake destroys photographs of a place that cannot be revisited. The engine reports blur and reasons; the person decides |
| A model shares or publishes | A link gives access to whoever holds it, and withdrawal does not recall copies |
| A model states scale, frame, size or coverage of its own | RC-PA §principles/say-what-is-unknown: "size unknown" is a real answer, and only the engine gives it |
| A model judges quality where the ruler measures | The ruler is one stick and its eye scores are a person's, kept apart |
| A model says a place is safe | Unseen is not the same as unsafe, and safety is the robot's and the operator's judgement (RC-01) |
| Agent administration of members, pairings, catalogs and node resets (U19) | Destructive, or changes who has access; no listed use needs it |
| Coaching by a model during capture (U3), a model behind share links (U17) | As in the rows above |

## What the use cases ask of the design

| Capability | Cases | Forces |
|---|---|---|
| Read-only state | U5, U6, U9, U12, U18, U23, U25 | A small tool set over existing routes; a "read" login; paging; frame and scale state on every position; no pictures needed (A, B, D) |
| Long actions with waiting | U13, U14, U20 | A request that outlives one call, a bounded wait, the person's approval (C) |
| Unattended operation | U20, U21 | Approval conflicts with U20, so it is a per-login switch; U21 needs disk access and stays out (C) |
| Writing text into a project | U7, U8, U10, U26, U27 | Stored apart from the datasheet, marked "Written by AI", no figure of the model's own, under a finding or plan item (U7 and U8); marks in the scene removable by the person (F) |
| Pictures | U10, U11, U16, U27, U28 | None of the first features needs one: none are sent; later a scope and a per-feature switch (B, F, H) |
| Machine consumers | U23, U24 | Stable ids, stated frame and units, the same answers over HTTP without a model; dismissal stays the operator's (B, C) |
| Offline and in the field | U4, U23 | Nothing depends on an endpoint; a loopback endpoint works (F) |

Seven of the cases are better served by plain code (U1 to U4, U11, U15, U22). No case kept needs a
destructive tool. Every first case reads figures and text.

## Proposed design *(proposed)*

### A. The shape of the MCP server

*Serves U5, U6, U13, U18, U23.* `recon mcp` is a process on stdio that the person's agent starts.
It calls the Studio's HTTP API and nothing else: it opens no catalog and reads no project file.

| | Stdio client only (proposed) | Also streamable HTTP served by the Studio |
|---|---|---|
| Reach | The Studio's machine; another machine that reaches the Studio's TLS listener (`--host`), over a home network or a tailnet, with the certificate's pin | Also agents that only speak to an MCP address (RC-01 names agents "anywhere") |
| Sign-in | The API's bearer token | The same token, or the MCP specification's OAuth flow, which the Studio does not have |
| Exposure | None new | A second protocol on the network listener, with its own parser, limits and gate entries |
| Cost | The agent's machine has Recce installed | A second transport to test and keep |

The command takes the Studio's address, a file that holds the agent's token and, for another
machine, the pin. The token is never an argument. With no address it reads the port from the home's
lock. It refuses plain HTTP to any address but loopback.

### B. What an agent may read

Tools only, no MCP resources in the first version. Each answer is JSON.

As built (2026-12-27), the tools read routes of their own under `/api/v1/agent-view`, not the
routes of the "From" column: what an agent is never given is then left out by the Studio, not by
the MCP process, and a route changed for the Studio's pages changes nothing for an agent
([RC-TA](../adr/RC-TA.md#agent-logins)). Reads are logged as section D says. The coach's analysis
gets a read tool of its own (in progress).

| Tool | Gives | From | Cases |
|---|---|---|---|
| `list_projects` | Id, name, tags, photograph count, placed share, whether a full pass exists | `GET /projects` | U6, U20 |
| `project_state` | Runs, workflow, latest jobs. Not the history | `GET /projects/{id}`, `/jobs` | U6 |
| `quality_report` | The datasheet as the Studio shows it, limits included | `GET .../datasheet` | U6, U8 |
| `list_gaps` | Id, kind, severity, region centre, frame with units and scale state, photographs in evidence, nearest photograph and distance where the gap has one, viewpoints, the instruction | `GET .../gaps` | U5, U23 |
| `capture_advice` | What to change in the next capture | `GET .../advice` | U5 |
| `list_photos` | Paged, filtered as the Library: id, name, status, placed, attention | `GET .../photos` | U5, U9 |
| `photo` | One photograph's details and why it is not placed | `GET .../photos/{run}/{photo}` | U5, U9 |
| `job` | State, warnings, photographs left out, the error | `GET .../jobs/{job}` | U13, U25 |
| `list_nodes` | Per server: label, reachable; per node: name, state, offered stages. No address | `GET /nodes` |
| `coach_analysis` | The coach's plan, findings, what it did not assess and the thresholds it used, for the latest full reconstruction or a named one; computed on request, cached beside the reconstruction | `GET /projects/{id}/coach` | U18 |

- **Paging** uses the route's `offset` and `limit`; `list_gaps` takes a limit and a kind. Each list
  answer says how many there are in all.
- **Positions** are in the frame the answer names. When the scale is not metric the answer says the
  figures are not metres. A gap viewpoint is a candidate, never an order: Recce knows no free space.
- **Not-placed photographs** have no position. The agent gets the reason and the capture time. "The
  nearest placed photograph in capture order" is a later field the engine computes, not the MCP face.
- **No pixels** (U10, U11 are later). When added, thumbnails as MCP image content are their own
  scope, off by default, as the gap-list note's `images` scope.
- **Never returned:** originals, project files (`/files/{path}`), share links, logins, pairing
  codes, server addresses, catalog and storage locations.
- **Measurements** (U12) and **the ruler's scorecard** (U22) are later. A scorecard is not part of a
  project; storing and serving one is an engine change.

### C. What an agent may do

*Serves U13, U14, U20.*

| Tool | Does | Guard |
|---|---|---|
| `request_full_pass` | Asks for a full pass, or products added to one (`add`) | Scope "act" and the person's approval in the Studio |
| `wait_for_job` | Waits at most 60 s for a job or a request to change, then answers | Scope "read" |
| `export_model` | Asks the Studio to export the latest full pass into the project's export folder, on the Studio's machine | Scope "act" |
| `cancel_job` | Cancels a job that this login's request started | Scope "act" |

A request is pending in the Studio: a notification names the agent, the project, the products and
the server the pass goes to. The person approves or refuses; it expires after 24 hours. For
unattended work (U20) a login may be set to "run passes without asking". One job runs per project,
as the route already holds.

| Guard | Protects | Costs |
|---|---|---|
| Approval in the Studio (proposed) | Node hours; photographs sent to a server another person owns | No unattended work without the switch |
| The "act" scope alone | Nothing beyond the choice made with the login | An agent misled by text it read starts work at once |
| A confirmation in the MCP client | Depends on the client; the Studio cannot tell whether one was shown | None |
| A dry-run answer, then a second call | Informs the agent | No guard: the agent makes both calls |

The Studio writes the exported file, so it goes into a folder of the project that the Studio
chooses, never a path the agent names. A lasting export folder is new: the model export built today
writes a temporary download into the catalog's `.exports` (`service/downloads.py`, `Exports`).

**Not exposed in the first version: any destructive or publishing route.** Deleting a project, run,
rejected photographs, trash, catalog, share, pairing, server, node or holdings; rejecting
photographs; resets of setup and develop; forgetting a location; discarding or abandoning a move and
removing old copies; clearing staging; node commands; creating a share. An agent acts on text it did
not write and can be wrong with confidence, and no use case kept in the catalogue needs one of
these. The alternative, every owner route behind "act" with an approval each time, keeps RC-05's
"same things" in full. It costs an approval screen that describes each destructive action exactly,
and a person who approves by habit.

**Not in the first version:** creating projects and importing (U21), annotations (U26), and plan
claims on gaps (U24).

### D. The caller

*Serves every MCP case.* A new kind of login, **an agent**, made and removed in the Studio's
settings, with a name and the scope "read" or "read and act". The token is shown once; its SHA-256
is kept. It is listed beside the phones with its last use.

- `ROUTES` keeps its three callers. A second table lists, route by route, what an agent may call and
  with which scope. A route not in it answers an agent 403, so a new route is closed to agents until
  someone lists it.
- The gate judges an agent's token by that table alone (`AGENT_ROUTES` in `service/auth.py`,
  `service/gate.py`), so it reaches no `phone` route that the table does not list.
- Agent tokens are kept in a file of their own. An older Studio takes each entry of `tokens.json`
  for a phone, with a phone's rights.
- Each acting call goes into the project's history with `who = agent` and the login's name as
  `client`. A read of a project is noted the same way, once a day per login and project: more often
  fills the 50 entries the project page shows. The project list is not noted. The note is a write to
  the catalog, and a project's "updated" time is the catalog file's last write
  (`Project.updated_at`, `project/store.py`), so a logged read moves it.
- Removing a login ends it at the next request, and its pending requests.

**Kept open for the web transport** (a later step; none of this is built, and each is cheap now):

- An agent login gets an optional expiry and an origin field, `made` or `oauth`, so that an OAuth
  access token the Studio issues later is an agent login with an expiry. The logins built today have
  neither (`service/agent_logins.py`).
- Approval stays a persistent request in the Studio with its own id (section C), never the MCP
  client's own confirmation.
- The tool definitions stay free of transport.

| Option | For | Against |
|---|---|---|
| A login per agent with scopes (proposed) | Limits, names, revocable alone | A token kind, a second table, a settings panel |
| The Studio's own token | No code in the gate | Every right, destructive ones included; nothing names the agent; revoking it signs out every browser |
| A phone's pairing | Exists | Can upload and delete runs, cannot start a pass; listed as a phone |

**What scopes do not do.** A program that runs as the person, with access to their files, reads the
Studio's own token and the server tokens from the home. Scopes bound what an agent does through the
tools with its own token; they do not contain an agent that also has a shell on that machine.

### E. Untrusted text

*Serves U5, U9, U18, U25.* Project names, tags, file names, EXIF camera and lens strings, workflow
names and descriptions, node names, server labels, job errors and datasheet sentences that name a
photograph come from files, people or other machines. An agent may read any of them as an
instruction.

The server keeps tool names, descriptions and its instructions as fixed text in the package; puts
these values only in named JSON string fields, never into a sentence of its own; removes control
characters and limits each length; and says in its instructions that the fields are data.

It cannot stop a model from following them. The protection is what the tools can do: nothing
destructive or publishing, no pixels, approval for a pass, exports only into the project's export
folder. An
agent with tools of its own (a shell, web requests) can be led to use those; Recce has no say there.

### F. The reverse path: the Studio calls a model

*Serves U8 first, as wording per finding; later U7 (per stamp), U10, U16, U27.*

**Settings** (the Studio's own token only): base URL, API key, model name, in `llm.json` in the
Studio's home, mode 0600, as `servers.json` is. The key is written and never returned. It goes only
over HTTPS or to a loopback address; redirects are not followed. The request is
`POST {base}/chat/completions` with the HTTP client the Studio already has; nothing else of that
interface is assumed, neither JSON mode nor tool calls. **Test** sends one fixed sentence with no
project data.

**Nothing is sent without a press.** No pass, import or timer calls the endpoint. The Studio names
the host before the first press, and the person can open the exact text of a request.

**One redaction boundary.** The fact table is built from the same agent-view rows the MCP tools
read (`service/agent_view.py`), called in-process: the handlers `quality`, `advice`, `photos`,
`photo` and `gaps`, with `about`, and the values marked and cut by `marked` and `safe`; the coach's
analysis joins when its read tool exists. What an agent is never given, the endpoint is never given.
The handlers are closures inside `add_routes` today, so calling them in-process first takes moving
their row building out of it.

**What is sent:** figures and words from those rows. Photographs are numbered per request, `p1` to
`pN`, and the Studio maps a number back when it inserts it. A photograph's id is a file name:
`Project.store_photo` (`project/store.py`) keeps the stored file's name, such as `000042.jpg`, as
the id, and the listing (`_row`, `project/library.py`) gives it as `photo_id` beside `name`, the
file name the photograph came in with. So the builder of the fact table drops `name`, replaces each
id and file name, those inside sentences included, and leaves out the project's name (the spirit of
ADR-0012: a name goes only where the person says), paths, and node and server names. **No pictures
in the first version.** Later each feature that needs them has its own switch, off, and sends a
small JPEG without metadata.

**Where the answer shows.** Under the card of the finding or plan item it belongs to, with the
"Written by AI" chip and colour of RC-05, the model's name, the host and the time, apart from the
datasheet. Plain text: no links, images or
HTML, since a link in an answer can carry data out when followed. It is stored in the project with
the reconstruction it is about and marked out of date when a newer one exists. It enters no
datasheet and no share.

**The honesty rule: a model writes only under an anchor.**

1. The engine builds a fact table per finding and per plan item: a key, a value with its unit, a
   label, from that finding's own evidence. A number inside a limit sentence, and a photograph's
   number, become keys too.
2. The model writes paragraphs. Each names one finding id or plan item id and writes each figure as
   `{{key}}`, from the keys of that anchor's evidence.
3. The engine shows a paragraph under its card, with each key replaced by the engine's value. It
   **withholds** a paragraph, and does not show it underlined or marked, when it has no anchor, an
   unknown anchor, a key from another finding, a digit of its own, or a prediction or readiness
   word ("will", "should", "ready", "fit for": the list is kept in code and tested). The card area
   counts them in one line, "withheld: N".

Inserting figures and flagging what cannot be checked, the rule this replaces, does not hold for
free text: it misses number words ("most", "doubled"), a true figure in a wrong sentence, a wrong
unit after an inserted value, comparisons and causes with no figure, predictions, and readiness
claims (which a model never makes, U15). The anchor bounds what a paragraph is about and which
figures it can hold; the word list catches predictions and readiness claims in the words it names.
Neither proves a sentence: a wrong reading of the right figures, a number word, a wrong unit or a
wrong cause under the right card still passes. The card shows the finding's evidence beside the
words.

**Against RC-05 §7.6.** It says: "Every number it writes is checked against the fact it cites; an
unsupported one is flagged as in the report." Here an unsupported number is never shown: its
paragraph is withheld and counted, so the flag is the line "withheld: N", not a mark on the number.
That is stricter than "flagged" and not the same. The same section also asks the coach for "how you
will know it worked" and "what the facts cannot say"; a model's paragraph that predicts, or that has
no anchor, is withheld, so both are the engine's words. The ADR that closes the honesty rule
resolves this against RC-05 and RC-04.

| Way | Gives | Lacks |
|---|---|---|
| Paragraphs under an anchor, the engine inserts the values, the rest withheld (proposed) | A paragraph is about one finding and holds only its figures | No free summary; small models miss the form, and more is withheld |
| Free text with placeholders, what fails is flagged (the earlier proposal) | A figure shown as checked is the engine's | Passes the cases named above |
| The model cites key and value, the number is matched (`coach_lib.py`) | Proven in the mock-ups | Needs JSON output; matching by nearness accepts a wrong figure that fits another field |
| Free text marked as a model's words only | Simple | Breaks RC-05 §1, principle 7 |
| Refuse the whole answer on one failure | Nothing unsupported is ever read | A long answer is lost for one slip |

**Hypotheses the engine tests** (later, U8). A model may propose a hypothesis only as
`{"rule": <id from a fixed list>, "photographs": [...]}`. The engine runs that rule on those
photographs and shows the result as its own finding, or "not confirmed". The model's words never
carry the claim. The risk: a rule with a threshold, run on enough chosen subsets, fires on one of
them by chance, and the choice of photographs steers the result. The finding says that a model
chose the photographs; how many hypotheses a request may hold is not settled.

**Failure.** The endpoint is down or refuses: the panel says the status in words. It is slow: a
120 s limit and a cancel, off the request thread. It returns another shape or too much text:
refused with the reason. Nothing else in the Studio depends on it.

**The action menu** (U8) is the engine's (`coach/actions.py`). The free summary of the report (U7)
is cut from the first features: it restates readiness stamps in a model's words. It may return as
wording per stamp, with the keys of that stamp only.

### G. First features

The smallest set that serves the most valuable cases, in the order accepted on 2026-12-27. F3, the
free summary of the report, is cut (section F); its number is not used again.

| Order | # | Feature | Cases | Test without a real model |
|---|---|---|---|---|
| 1, built (`f8713f4`) | F1 | The read tools: "where does this stand, what do I shoot next, why is my job waiting" | U5, U6, U9, U18, U23, U25 | An MCP client drives each tool against a fixture project |
| 2, in progress | F4 | The coach: an analysis of a pass in code and how to make the next one better, and its read tool (moved into the first set by the owner, 2026-12-27) | U8 | The analysis is plain code and is tested as such, with the guards of the closing evidence |
| 3 | F2 | "Start a pass and wait for it", and export, with the approval step | U13, U14 | The MCP client; approval over the API; a fake server; the file lands in the export folder only |
| 4 | F6 | Per-finding wording by a model, under an anchor | U8 | A fake endpoint: a good answer, each reason to withhold, a timeout, nonsense |
| After | F5 | Unattended passes; measurements | U20, U12 | The MCP client |
| Later | F7 | Hypotheses the engine tests | U8 | A fake endpoint; an unknown rule; a rule that does not confirm |

**Left for later:** tags and descriptions, captions and listing text (U10, U16, U27) wait for
pictures and for version 3; develop advice (U11) for pictures; annotations (U26) for a write path
into the scene; dataset ladders (U21) for a rule on what an agent may import; scorecards (U22) for
the ruler to store them; gap claims and differences (U24) for the robot link.

**Notes and the next round's plan** ([v2 plan](../wip/v2-plan-2026-12-26.md), Stream 2, item 5; U2)
is not part of this RFC. It has to work with no model and travels to the phone, so it needs its own
design ([RFC-0025](RFC-0025-findings-record-and-field-notebook.md)). An agent can read its notes and
plan through a tool later, and a model can reword the plan under the honesty rule.

### H. Where data goes

| Path | Leaves the Studio's machine | To |
|---|---|---|
| Neither configured | Nothing new | |
| MCP, the agent's model on the person's machines | Nothing outside them | |
| MCP, a hosted model | Every tool answer the agent asks for: project names, tags, photograph file names, camera and lens strings, figures, gap positions, node and server labels | The agent's provider |
| Endpoint, local | The request's text | A machine the person runs |
| Endpoint, hosted | Figures, reasons and advice, with photographs numbered `p1` to `pN` | The provider |

- **On the MCP path file names leave the machine**, to the person's own agent and so to its model: a
  photograph's `name` is the file name it came in with, and its `photo_id` is the stored file's
  name.
- The Studio cannot tell which model an agent runs on. The panel where a login is made says that
  what the agent reads goes to its model.
- A full pass's datasheet names the server and nodes; `quality_report` leaves those names out.
  Limit sentences carry file names (the preview's name a photograph that did not join), and a
  failed step's sentence carries a node's error text; both are sent, marked as untrusted.
- RC-03 §8 counts photograph file names as content and lets the datasheet leave the laptop. Every
  project is written with `stays_home: true`, and no code that reads it is found. This RFC takes the
  person's making of a login or naming of an endpoint as the consent, per Studio, not per project.
- `AGENTS.md` bars committing datasets and captures. These paths add the matching rule for sending:
  no pixels in the first version, and nothing to an endpoint without a press.

### I. Testing

- An MCP client in a test (the SDK's stdio client, as `mcp_check.py` of RC-P3 uses it) drives every
  tool against a Studio with a fixture project.
- A test over the whole route table: an agent token is refused every route the agent table does not
  list, a "read" token every acting one. A new route fails the test until it is classified.
- A fake OpenAI-compatible endpoint inside the test process, with a paragraph for each reason to
  withhold; no file name and no photograph id appears in a request it receives.
- Instructions planted in a fixture's project name and file name appear only in the named fields.

### J. Out of scope

A model Recce hosts or ships; billing and usage limits of a provider's model; an agent that operates
the Studio's UI; training on a person's captures.

## Alternatives considered

The options of each point stand in its table above. Over the whole:

- **One path only.** MCP alone serves a person who runs an agent and nobody else; the endpoint alone
  gives no agent or planner a way in. The brief settles both.
- **The Studio runs its own agent loop** with the endpoint and the tools. One build for both paths,
  and RC-04's "reads only through the MCP tools" holds word for word. The Studio then owns the loop,
  its cost and its failures, and needs tool calls from every endpoint.
- **The MCP server reads the catalog's files** and skips the API. No token, and a second reader of
  the data with its own rules, against C8 and the settled shape.
- **Design from the tool list instead of the cases**, one tool per route. Complete at once, and it
  exposes destructive routes and pictures that no case asks for.

## Trade-offs

- `mcp` and what it brings become part of every install, the desktop app's included.
- A second route table is one more thing each new route needs.
- A read-only agent cannot reject a bad photograph or clean up, which a person may want it to do.
- The anchor rule withholds some good paragraphs and passes some misleading ones, and gives no free
  summary.

## Open questions

| Question | Recommendation |
|---|---|
| The command an agent's configuration names when only the desktop app is installed ([RFC-0023](RFC-0023-studio-desktop-app.md) carries Python in the bundle) | The app offers the line to copy; checked on a signed build |
| A login limited to some projects | Not in the first version |
| A plain-HTTP endpoint on another machine of the home network | Allowed with no key and a notice; refused with a key |

## Closing evidence

1. An MCP client in a test drives the whole tool set against a Studio with a fixture project.
2. A test proves that a "read" login is refused every acting tool and route, and that no agent token
   reaches a route outside the table.
3. A fake endpoint in tests: wording under its finding with the figures put in by the engine; a
   paragraph with no anchor, an unknown anchor, another finding's key, a stray digit or a listed
   word withheld and counted; a timeout and nonsense refused in words.
4. A recorded session of a real agent on a real project of the owner's: it says what to shoot next,
   asks for a pass, the person approves it, the agent reports the result. What it got wrong is
   written down.
5. A recorded run of the per-finding wording against one local and one hosted model, with how many
   paragraphs each has withheld and which wrong statements pass.
6. Guards for a coach made of rules, on the test ladder
   ([v2 plan](../wip/v2-plan-2026-12-26.md), Stream 1): each finding's presence tracks the ruler
   figure it claims to explain, and a finding that does not is removed; no title holds a derived
   count; each finding that rests on a first guess is marked "first guess".

**Independent review.** By the owner's standing instruction (2026-12-27), the first outcomes of each
stage go to an independent review before conclusions are presented as settled.

Provided so far (2026-12-27, the first increment: agent logins, `recon mcp` and the read tools):

- Item 1, for the read tools: `tests/service/test_mcp_server.py`,
  `test_every_tool_answers_with_units_scale_and_marked_words` and `test_the_command_serves_stdio`.
  No acting tool exists.
- Item 2: `tests/service/test_agent_gate.py`,
  `test_every_route_refuses_an_agent_unless_the_table_lists_it`,
  `test_a_route_added_later_is_closed_to_agents` and `test_a_read_login_is_refused_an_acting_route`
  (no acting route exists, so the last marks a read route as acting).
- Items 3 to 6: none.

## How this closes

An ADR for the agent login, the agent route table and what is never exposed; an ADR for the model
endpoint and the honesty rule.

## Review of 2026-12-27 and what changed

An independent advisor reviewed this draft and
[RFC-0025](RFC-0025-findings-record-and-field-notebook.md), and the owner accepted the review ("yes
to all"). The sections above read as changed.

| Point | Change | Where |
|---|---|---|
| Decision 9 was wrong as written: a photograph's id is a file name, so ids in place of names still send file names | The endpoint path numbers photographs per request; the MCP path says that file names leave | F, H |
| Two redaction boundaries | The endpoint's facts are built from the agent-view rows | F |
| Inserted figures and flags do not hold for free text | A model writes only under an anchor; the rest is withheld and counted | F |
| A free summary restates readiness stamps in a model's words (F3, U7) | Cut from the first features | G, use cases |
| A model had no way to add to the analysis | Hypotheses the engine tests, later | F, G |
| The order of the first features | Read tools, the coach, acting tools, wording | G |
| A coach made of rules can be wrong with confidence | Guards as closing evidence | Closing evidence |
| A later remote transport | Expiry and origin on a login, approval in the Studio, tools free of transport | D |
| Contradictions: the export folder, the scorecard, the routes and the read log | Made consistent | B, C, D, Decided |

**What the review did not cover**, as the reviewer stated it: it ran no code and did not look at the
photographs.

## Decisions for the owner

**Decided (owner, 2026-12-27): yes to all ten, with one change.** The coach (U8) moves from
"next" into the first features. The owner's words: an agent "helping with pass analysis and
additional analysis on how to make the next pass better", "really acting as some sort of coach".

What that asks beyond the list below: the analysis of a pass is the engine's, in plain code, so
that it is the same with or without a model: findings, each with its evidence from the datasheet,
the cameras, the gap list and the ruler's measures, the photographs it concerns, and the actions
that answer it, taken from a menu of what a person can shoot differently and what Recce can run
differently. An agent reads the analysis through a tool and a model words it; neither adds a
figure. The menu is new and is built first (`coach/actions.py`). A scorecard is not part of a project (section B), so the
coach calls the ruler's functions itself and reads a scorecard only when one is handed to it
(`coach/facts.py`, `_shape`, `_views`).

Two points the owner added the same day:

- **Decision 4, confirmed with its cost known: stdio to start, "with all constraints it brings".**
  The owner uses MCP in Claude, Gemini and ChatGPT. A program on stdio serves Claude Code, the
  Claude desktop app and the Gemini CLI. It does not serve ChatGPT, whose developer mode connects
  to remote servers over HTTP with OAuth or no sign-in, or the Gemini app, which adds a custom
  connected app by its URL (looked up 2026-12-27 in OpenAI's and Google's documentation; no
  source states outright that ChatGPT refuses a local program). Reaching those two takes a
  transport the Studio serves over HTTPS at a public address, with OAuth: a later step with its
  own design, off by default, on a Studio that has a public name and a certificate of its own.
- **The endpoint is one OpenAI-compatible address and key, nothing more.** The owner's own
  endpoint is a gateway (LiteLLM) in front of several models; choosing the model happens there.
  Recce does not expect that of other people and builds nothing for it.

The ten, as asked:

1. Are the first features the read tools (U5, U6, U9, U18, U23, U25), "start a pass, wait, export"
   (U13, U14) and the report's summary (U7), with the coach (U8), measurements (U12) and unattended
   passes (U20) next? (Recommended: yes.) *Changed: the coach is among the first features (above),
   and the review cut the report's summary; the order is section G's.*
2. Are U3, U15, U17, U19 and U28 out, with deleting, rejecting, sharing, stating scale and judging
   quality or safety never a model's? (Recommended: yes.)
3. Do the rest wait: capture guidance and offline ordering (U1, U4), tags, captions and listing text
   (U10, U16, U27), develop advice (U11), annotations (U26), dataset ladders and scorecards (U21,
   U22), gap claims (U24), and notes with the next round's plan (U2) under their own design?
   (Recommended: yes.)
4. Is the MCP server a stdio client only, with no network transport of its own, and does `mcp` move
   into the package's dependencies? (Recommended: yes to both.)
5. Does an agent sign in with its own revocable login, scoped "read" or "read and act", not with the
   Studio's token? (Recommended: yes.)
6. Does a full pass an agent asks for wait for your approval in the Studio, with a per-login switch
   to skip it? (Recommended: yes.)
7. May the first version give an agent less than the person has, against "the person and the agent
   do the same things"? (Recommended: yes.)
8. Do both paths stay without pictures in the first version? (Recommended: yes.)
9. Does the endpoint path send ids in place of project and file names? (Recommended: yes.) *Changed
   by the review: a photograph's id is a file name, so photographs are numbered per request.*
10. Does the Studio put the figures into a model's text itself, flagging what it cannot check?
    (Recommended: yes.) *Changed by the review: the Studio still puts the figures in; a model writes
    only under a finding or plan item, and what cannot be checked is withheld and counted, not
    flagged.*
