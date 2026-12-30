# PRD-0003 From photographs to a finished result

> **Status:** Draft, nothing built. Mock-ups for desktop and phone come before any code.
> Sources: the owner's ideas and decisions of 2026-12-30; three reviews of the whole system on the
> same day ([v2 plan](../wip/v2-plan-2026-12-26.md)); tutorials of commercial tools the owner
> brought, and [what others do](../wip/v3-plan-2026-12-26.md); the code named below.
> Anchors: [PA §audiences/enthusiast](RC-PA.md), [§audiences/diver](RC-PA.md),
> [§audiences/drone-crew](RC-PA.md), [§promises/no-return-trip](RC-PA.md),
> [§principles/say-what-is-unknown](RC-PA.md)

**Why this is a PRD.** It argues for the order in which a person works, and what they see and decide
at each step. How a step is computed and stored belongs to RFCs; what is on screen to a UX spec.

## The problem

Recce can do most of the work and offers no way through it. A person starts a pass, many things run,
and a result appears. They cannot stop at a rough shape and look, cannot say what the subject is,
and find advice about photographs in three places that do not agree. The products are lined up; the
person is not led.

## The idea

**One path of six steps. The person stays in a step as long as they like, and goes on when they are
content.** Each step shows one thing, asks one question, and leaves a result the next one builds on.

| Step | The person sees | The question | What it leaves |
| --- | --- | --- | --- |
| 1 Photographs | Their pictures | Which belong? | The set |
| 2 Align | Points and cameras, and where photographs are missing | Take more, or go on? | The cameras |
| 3 Scope | A box round the subject | What is the subject? | The box, and what was taken out |
| 4 Shape | A grey model in light and shadow, first quick, then fine | Is the shape good? | The mesh |
| 5 Colour | The model in its colours, or a splat | Does it look right? | The finished model |
| 6 Finish | The model, a picture, a film, a link, a print | What is it for? | Files and links |

## Help with taking photographs lives in step 2 only

Owner, 2026-12-30: the advice is worth as much as the 3D model, and it is **one** thing in **one**
place. Step 2 is that place, on the desktop and on the phone.

- It is the plan that exists ([PRD-0002](PRD-0002-the-phone-in-the-field.md),
  [UXS-0002](../uxs/UXS-0002-the-plan-before-the-next-pass.md)): at most three things to do, drawn
  on the first rough surface.
- The preview's gap list, the coach's findings about photographs and the report's "What to shoot
  next" stop being lists of their own. What is right in them feeds step 2.
- Other tools colour where photographs are missing. Recce says what to do: how many, from where, and
  afterwards whether it helped. When nothing is missing it says so, plainly, and the way on is open.
- Steps 3 to 6 give no advice about photographs. Where a hole shows, one line leads back to step 2.

## Going back

A person goes back at any time, and nothing they made is lost.

| They change | Done again | Kept |
| --- | --- | --- |
| Photographs added or taken out | Align, and what follows | The box, where the new cameras can be laid over the old ([ADR-0034](../adr/ADR-0034-two-passes-share-a-frame-by-their-cameras.md)); the earlier results |
| The box | Shape and colour | The cameras |
| How fine the shape is | Shape and colour | The cameras, the box |
| The look | Colour | The shape |

A step that no longer fits what comes before it says so, and is not thrown away.

## Layers: one view, several ways to see

The model stays where it is and the angle does not move; only what is drawn changes.

| Layer | Shows | From step |
| --- | --- | --- |
| Photographs | The cameras round the subject. It can lie over any other | 2 |
| Points | The points, by colour or by height | 2 |
| Shape | The grey model | 4 |
| Colour | The textured model | 5 |
| Splat | The view made of splats | 5 |

Shape and colour are one mesh, so the change is instant.

## By hand, and by itself: jobs and workflows stay

Owner, 2026-12-30: jobs and workflows are the engine. They stay, in the background of the path, and
are what automation is made of.

- **The path is the work by hand. A workflow is the same path walked by itself.** Every step a person
  takes runs as a job, and what they chose is what a workflow holds.
- **Save as a workflow.** After a project walked by hand, its choices can be kept and used on the
  next one: how fine, which look, which files at the end.
- **Do everything** runs a workflow from the first step to the last with no stop. Each step can be
  opened afterwards and changed by hand. It is the same path, not a second one.
- **What only a person knows is not saved as a number.** A box belongs to one place, and so does a
  part taken out. A workflow proposes it anew or stops there and asks: the person says which.
- **Where help by AI comes in later**: proposing the box, telling the subject from the rest, seeing
  what does not belong, choosing how fine. Each is a proposal in a step, made visible, and undone with
  one press. The more of them prove right, the fewer stops a workflow needs.

## Desktop and phone

The same six steps with the same names. The phone is at the place, the desktop has the room.

| Step | Phone | Desktop |
| --- | --- | --- |
| 1 | Take or choose photographs | Folders, cards, many at once |
| 2 | **Its main step:** what is missing, where to stand, take it | The same plan, with room to examine |
| 3 | Recce proposes the box; accept it or adjust it with two fingers | The same proposal, exact handles; select and delete |
| 4 | Look, turn, go on | Look closely, close holes, choose how fine |
| 5 | Look, turn, go on | Choose the look |
| 6 | Share a link, a picture, a film | Every format |

A person may begin on the phone and end on the desktop: a project stands at the same step on both.

## What exists

| | State |
| --- | --- |
| Cameras alone, the rough surface, the plan, products added to a pass | Built |
| The box | Only an automatic crop to what the cameras look at (`src/recon/stages/mesh_cut.py`) |
| A quick shape before the fine one; closing holes; select and delete | Missing |
| Shape and colour as two steps | One stage today: the dense mesh comes textured |
| The grey view | Missing: the Studio draws a model in its colours only |
| A film | Missing |

## What is left out

| Left out | Why |
| --- | --- |
| Point clouds from other scanners (LAS, LAZ) | Later. Lidar starts with the phone's own depth, which Recce uses today (owner) |
| Ground told from plants, terrain models | They need the points above, or a drone set of their own |
| Editing a mesh by hand beyond taking parts out | Other tools do it well; export serves them |

## Decided by the owner

| Question | Decision (2026-12-30) |
| --- | --- |
| Does the path replace today's Live page? | Yes |
| Do jobs and workflows go? | No. They stay in the background, as the engine and for automation |
| Help with taking photographs | In step 2 only |
| When | 0.3, after 0.2 is published. Documents and mock-ups first |

## Open

1. **Passes inside a step.** A person tries a step more than once and wants to keep, open and compare
   the tries (owner: wanted; the form is open). Proposed for discussion: every step keeps its tries.
   In step 2 a try is a *pass*, a round with its photographs, and the comparison says what the new
   ones fixed. In steps 4 and 5 it is a *version*, of the shape or the look. One is the current one,
   and the next step builds on it.
2. Where the report goes. Proposed: into step 6, with what is known and not known beside the files.
3. How fine is "quick" and how long may it take? To be measured before it is promised.

## What the mock-ups have to answer

Drawn for desktop and phone, with real projects: a courtyard, a drone set, a small object.

- Does a person who has never seen Recce know at each step what to do and how to go on?
- Is the box as easy round a shoe as round a row of houses, with a mouse and with two fingers?
- What does a step look like while it runs, when it failed, and when it no longer fits?
- Where does a person see that they can go back, and what that costs?

## Sharpest threat

The sharpest threat: six steps become six waits. In a tool on one fast computer a step takes a
moment; here a mesh may take many minutes on another machine. If the quick shape is not quick, the
path is a wizard that makes a person come back five times, and "Do everything" is all anybody uses.
