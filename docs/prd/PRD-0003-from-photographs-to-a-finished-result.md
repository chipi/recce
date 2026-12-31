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

## The vision

Owner, 2026-12-30. **Recce is for explorers and people who work in the field**: a dig, a dive, a
survey. They are at a place, with a phone, and want to go from photographs to a result quickly,
while they can still go back for what is missing. They come to the second and the twentieth place
of the same kind, and do not want to start from nothing each time.

- **The phone is the companion.** It goes from sending photographs to seeing the result at the place.
- **Walk it once by hand, save it as a recipe, repeat it.** The next place runs by itself.
- **Nothing that ran by itself is closed.** Every step can be opened afterwards, changed, and what
  comes later is made again.

A diver photographs an aircraft under water and walks the six steps, choosing with care. They save
that as a recipe. At the next wreck, in the same water, they send the photographs and the recipe
runs. It stops once, after the first dive: *here is what the second dive has to cover.* After the
second dive it goes on to the end. The framing was too wide: they open step 3, draw the box tighter,
and shape, colour and files are made again.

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
| 3 Scope | A box round the first rough shape, which align leaves behind | What is the subject? | The box, and what was taken out |
| 4 Shape | A grey model in light and shadow, first quick, then fine | Is the shape good? | The mesh |
| 5 Colour | The model in its colours, or a splat | Does it look right? | The finished model |
| 6 Finish | The model, a picture, a film, a link, a print | What is it for? | Files and links |

**Little time first, much time later** (owner). Step 2 costs little and answers the question that
matters at the place: do I have what I need? Only then comes the work that takes long.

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

Owner, 2026-12-30: small switches in the view, as in aerial tools. *Camera view, lidar view, grey view,
texture view of the same thing*: everything lies at the same place in the same scale, and only the way
of seeing changes. The axes are always there; one turns, moves and zooms the same way in every layer.
Lidar and, later, what things are ("house", "road") are further layers of this kind.

## By hand and by itself are one thing

**A project is a set of six steps, each with its options, its result and its state.** Something moves
it forward: the person, step by step, or a recipe. There are no two modes, only the question who
presses "go on".

| A step is | Meaning | The person can |
| --- | --- | --- |
| Not yet | What it needs is not there | |
| Running | A job works on it, on any machine | See what runs and for how long, do something else, stop it |
| **Waiting for you** | The recipe stops here on purpose, or cannot decide | Answer, on the phone or at the desk, today or after the next dive |
| Done | Its result stands, with the options it was made with | Look, change, go on |
| To be made again | Something before it was changed | Make it again, or keep the old one and look |
| Failed | It says why, and what helps | Change it, or go on without it |

- **Steps are layers.** Each keeps its options and results beside the project. Changing one leaves
  the ones before it alone and marks the ones after it. In a project that runs by itself these are
  made again at once; by hand, when the person goes on.
- **A recipe is a workflow** (the name is open): the options of every step, and at each step *go on*
  or *stop and ask me*. It is what jobs and workflows are today, seen from the person's side; they
  stay as the engine.
- **What belongs to the kind of place is in the recipe; what belongs to this place is in the
  project.** How fine, which lens and water, which files: the recipe. The box, a part taken out, the
  photographs: the project. For the box the recipe holds how to propose one.
- **A change in a project does not change the recipe.** Afterwards Recce offers it: *use this for the
  next ones too?* A recipe keeps its versions, and a project knows which one made it, so that results
  of different places can be compared.
- **The usual recipe stops once, after align**: *take more, or go on?* That is the moment which
  cannot be made up for at home.

### A project remembers how it was made

Owner, 2026-12-30: this matters most. The photographs and the record are the project; every model is
something made from them, and can be made again, better, in later years.

- **Everything that was chosen is kept with the project**, in full and in plain values: every option
  of every step, the box, what was taken out, which photographs, which recipe, which version of Recce
  and its tools. A name or a number of a recipe kept elsewhere is not enough: it may be gone.
- **An old project opens in a new Recce at the step where it stood**, and its results are shown as
  they were made. Nothing is made again by itself.
- **New options show themselves**: *this version can do more with step 4.* The person tries them on
  the old photographs, sees the new beside the old, and keeps what they like. An option an old
  project never had is off until they choose it, so "make it again" means the same as before.
- **The same settings give the same result as nearly as the tools allow.** With another version of a
  tool they may differ a little; the record says which made it.
- **The record travels**: with the backup, with an exported project, from the laptop to the Studio at
  home.

### Passes: the loop of steps 1 and 2

A **pass** is one round of photographs. Photographs, align, see what is missing, take more, align
again: that loop turns until nothing more is needed or the person has had enough. Earlier passes are
kept and compared ("what did the second dive fix?"). Shape and colour keep versions in the same way.

### A new project

One question: **a recipe, or step by step?** With a recipe a person gives photographs and is told
when they are needed. Step by step, each step opens with options that fit the kind of photographs.

### Many places

Whoever repeats a recipe has many projects at once. The list says for each at which step it stands,
and puts first the ones that wait for the person.

### Where AI comes in later

Each is a proposal inside a step, visible, undone with one press: the box, the subject told from the
rest, what does not belong, how fine. The more prove right, the fewer stops a recipe needs.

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

## The way home is computing time

A person comes off a boat with a full card. By the time they reach the hotel the result waits, and
they know what tomorrow has to cover.

| Where they are | What happens |
| --- | --- |
| At the place, with a network | The card goes into the phone. Small copies go to the Studio at home and the recipe starts |
| No network | The phone prepares the copies and waits. It sends by itself when there is one |
| On the way | The phone shows how far it is, the result as it grows, and what is missing |
| With a laptop | The card goes into the laptop, which does all of it alone. Later the project moves to the Studio at home, with what was made |

- **Small copies first, originals later.** The work uses copies of 3,200 pixels today: about 1.1 MB
  each on one set, so 1.1 GB for a thousand photographs where the RAW files are 50 GB. The originals
  follow over Wi-Fi, for the archive and for developing.
- **The person decides what is sent** (owner): smaller copies first, the originals at once, or only
  copies and the originals from the card at home. Before sending, the phone says how much, now and
  later, and what may go over mobile data. The choice is kept, and a recipe can hold it.
- **An original joins its copy.** It takes the copy's place in the project, by itself, wherever it
  comes from; nobody gets the same photograph twice.
- **What is only on the card is always said.** Nobody clears a card on the word of a small copy.
- To be measured: how long a phone takes to make a thousand copies from RAW files, and what of its
  battery that costs.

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
| What things are: houses, roads, trees | After 0.3; the pipeline leaves room for it ([v3 plan](../wip/v3-plan-2026-12-26.md)) |
| Ground told from plants, terrain models | They need the points above, or a drone set of their own |
| Editing a mesh by hand beyond taking parts out | Other tools do it well; export serves them |

## Decided by the owner

| Question | Decision (2026-12-30) |
| --- | --- |
| Does the path replace today's Live page? | Yes |
| Do jobs and workflows go? | No. They stay in the background, as the engine and for automation |
| Help with taking photographs | In step 2 only |
| A pass | One round of steps 1 and 2; a recipe may stop there and wait for the next |
| By hand and by itself | One thing: a recipe moves the same steps, and each stays open to change |
| What computes for a person in the field | The Studio at home over the network, as soon as there is one; or a laptop alone |
| What a project keeps | Every choice of every step, so that it can be opened, changed and made again in a later version |
| When | 0.3, after 0.2 is published. Documents and mock-ups first |

## Settled on 2026-12-31 (owner)

| Point | Decision |
| --- | --- |
| With neither a network nor a laptop | The phone computes nothing in 0.3. It collects the photographs and sends them when there is a network, as "The way home is computing time" says. A check on the phone alone may come later |
| Where the report goes | Into step 6, as a screen of its own: what is known and what is not, beside the files |
| How fine "quick" is, and how long it may take | Measured on 2026-12-31 ([RC-P14](https://github.com/chipi/recce/tree/main/prototypes/RC-P14-quick-shape)): about a minute. A shape that looks like the subject took 28, 67 and 80 seconds for 38, 78 and 143 photographs, after the cameras were solved, on one Linux machine with 12 threads, each run once. It comes from OpenMVS with small depth maps. In one to three seconds only an outline is possible, and for a small subject today's rough surface is not readable. The fine shape took 15 to 75 minutes |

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
