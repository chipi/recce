# RC-01 — Vision

**Version:** 0.13 · Draft
**Date:** 2026-12-23
**Audit:** [2026-12-23](../../reference/RC-audit-2026-12-23.md); not marked v1.0: it waits on the owner's decision on how a robot's capture run meets Recce ([RFC-0019](../../rfc/RFC-0019-robot-link.md)).
**Inputs:** [brief](RC-brief.md) · [Step 0 close-out report](../../reference/step0-closeout-2026-11-27.md) ·
[architecture sketch](RC-architecture-sketch.md) · [use cases](RC-use-cases.md) ·
the owner's direction after Step 0 (2026-11-27) · the review of v0.10 and the owner's decisions
on it (2026-11-29): photogrammetry only, standard terms first

---

## Every capture is a one-time chance

Someone, or something, goes into a place for a limited time and has to come back with a
reconstruction that other people will act on. The limit differs: the air in a diver's tank, the
twenty minutes in a drone's battery, the hour a robot can survive in a burned building, the
afternoon a seller has the keys to a flat, the weekend a car is clean. What does not differ is
the shape of the problem. A capture set can only be judged after the capture is over, and by
then the place is out of reach. The gap under the hull, the field the drone missed, the room the
robot never entered, the staircase nobody photographed: all of them show up when it is too late
to go back.

**Recce makes the capture answer back while the place is still in reach.** After every capture
run (a dive, a battery, a pass through a building, a floor of a house; a *sortie*, in Recce's own
word) it shows, before the next run starts, what is already covered and what is missing, and
where to stand to close it. When the gaps are closed, it finishes the reconstruction with
whatever power is within reach that night, and hands it over with a datasheet that says exactly
how far it can be trusted. The point is not a model at the end. It is leaving the place knowing
the model will hold.

## Five use cases

Recce is built for very different people doing the same thing.

**A diver documents a wreck for cultural heritage.** The site is protected, deep and visited
rarely; archaeologists will measure from the model for years. The capture is two or three dives
a day with surface intervals between them. What cannot be redone: the season, the weather
window, the boat.

**A drone surveys terrain before something is built.** Roads, houses, slopes and drainage are
documented for a new project. The capture is a series of flights, one battery at a time. What
cannot be redone cheaply: the crew on site, the permit, the light.

**A small robot enters a place people should not.** After a fire, or where a structure may come
down, a robot or remote vehicle goes inside so that the people outside can see how it looks
before anyone enters. The capture is one or a few passes on a weak radio link. What cannot be
redone: the time, and possibly the robot.

**An enthusiast wants a model of what they love.** A car, a mountain bike, a camera, something
built by hand. The capture is an afternoon with a phone or a camera. What cannot be redone: the
car being clean, the light being right, the patience.

**An estate agent sells a home.** The flat inside and the building outside, measured, presented
to buyers who will never visit in person. The capture is one visit with the keys. What cannot be
redone: the empty flat, the agent's afternoon.

The first three cannot go back at all; the last two can, at the cost of another day. All five
lose the most when the gap is found at home.

## What every capture shares

Underneath, every capture has the same five steps.

1. **Plan.** What the reconstruction is for decides what it needs: an archaeologist needs scale
   and texture, a responder needs the layout and what was not seen, a buyer needs rooms that
   look right and measure right.
2. **Capture, in runs.** Photographs, with whatever comes with them: the position and depth a
   capture app records, the drone's GPS, the robot's own poses.
3. **Preview, as the photographs arrive.** Recce adds each photograph to the running
   reconstruction as it lands and shows a preview with its coverage: what is seen well, seen
   weakly, not seen at all, and the gap list, with where to stand to fix each gap (the *brief for
   the next sortie*). By the end of a run, at the latest, the next run can be planned on it.
4. **Full pass, when the gaps are closed.** The heavy reconstruction (dense geometry, the mesh,
   the texture, the gaussian splat) runs once, overnight or while the person does something else.
5. **Hand-over.** The reconstruction goes to whoever acts on it, with its datasheet: its true
   size or "size unknown", its frame, where it is solid, inferred or unseen, and how it was made.
   The quality report (the *debrief*) is the datasheet's readable side.

The preview is what turns a capture into a conversation, and it is the heart of the product. The
full pass is what makes the result worth keeping. The datasheet is what makes it usable by someone who was not there. Step 0
showed why the datasheet matters: on a scanned room, surfaces no frame saw were 52.4 mm off the
laser reference, surfaces seen by thirty-two or more frames were 14.7 mm off (RC-M2). A model that
hides that difference cannot be measured from, handed to a robot or used to send people into a
building.

## The preview first

**The standard is a handheld scanner.** Anyone who has used a handheld 3D scanner knows the
feeling Recce is after: sweep it over an object and the model draws itself on the screen as you
move, the holes stay visibly empty, and you know where to point next without thinking about it.
A scanner can do that because it tracks itself frame to frame, in small steps many times a
second. Photographs are harder: a few hundred frames, far apart, with no position attached.
Recce's job is to bring that scanner feeling to photographs anyway, and everything else in the
product comes after it.

**The preview is a deliberate compromise.** The preview pass that builds it does not aim at the best
reconstruction; it aims at the quickest one that is right about the gaps. Reduced photographs; each new photograph
matched against its likely neighbours instead of every other one; added to the model that is
already there instead of solved again from the start; a sparse shape, no dense geometry, unless
the capture app sent its own position and depth, which give a surface at once. Minutes
for a run at most, seconds for a photograph where it can, on the laptop in the field and offline,
or on the operator's station outside the burned building. Nobody waits for hours of processing to
know what to do next. The preview does not need to be finished; it needs to be right about the
gaps.

**Photograph by photograph where they stream, run by run where they do not.** When photographs
arrive one at a time (the phone's capture app, a robot sending its selected frames), the preview
grows while the person is still shooting, and the capture app's own position for each photograph
brings it closest to the scanner. When they arrive all at once (a DSLR's card, a GoPro, a drone's
card after a battery), the preview grows as soon as the card is in, and is ready before the next
dive or the next battery. Either way the person walks around it, sees what was missed, and plans
the next run on it.

**The preview builds in front of the person's eyes.** There is no progress bar followed by a
finished model. As the photographs come in (copied off the card, sent from the phone, sent by
the robot), each one is picked up and finds its place: the photo flies to where it was taken,
the points it shares with the others light up, and the shape of the place grows out of them. The
coverage fills in as it goes, and the gaps show up as the parts that stay dark. Everything stays
live and interactive while it builds: the person turns the model, opens a photo, follows the
threads to what it sees, and starts planning the next run before the last photograph has landed.
Watching a reconstruction happen is also how a person learns what makes one work.

**The full pass runs where the power is, and every case has some.** Dense geometry, the mesh,
the texture and the splat need a CUDA or HIP GPU and hours of it. Recce finds that power wherever
the person has it:

- **in the laptop**, when it has the GPU: the full pass runs there, nothing is sent;
- **next to the laptop**: an external GPU or a GPU machine carried along, on the desk or in the
  van;
- **at home**: the person's own machine with a GPU, reached over their private network;
- **rented by the hour**, when they have none of these: a GPU from the person's own provider
  account, priced before it starts, approved by the person, gone when it ends. Step 0's price
  check found an RTX 4090 at US$0.34 an hour on a community marketplace, more on the reliable
  tiers.

Recce shows the time and the cost on each option before the person chooses. Nobody needs to own
the big machine, and nobody who owns one is made to rent. Which machine decides where the work
goes, the laptop or the home machine, is for the technical architecture (RC-04).

**Scale and accuracy belong to the full pass, from a toolbox.** The preview does not wait for
true size; a reconstruction can be shaped correctly before it is sized. Scale and accuracy come
from tools the person chooses for the job: markers or a scale bar in the scene, control points
measured on site, the positions a phone or a drone records, a known dimension typed in. Recce
offers each of them, says which it used, and writes the result into the datasheet; with none of
them, the datasheet says "size unknown".

## The Studio: a darkroom and a catalog for reconstruction

**The laptop does the heavy lifting on the data.** Everything that touches the camera's
originals happens on the laptop: reading the RAW files, developing them into one consistent set,
dropping the blurred and the duplicates, placing every camera. By the time anything leaves the
laptop, it is only what the reconstruction needs: the working images at the resolution the full
pass uses, and the camera solution. The originals never leave the person's disk. How small that
working set can be, and how long it takes over a field connection, is not measured yet.

**A darkroom, tuned by evaluation.** Developing the photographs is its own craft, and Recce
treats it as one: the RAW decoded, the lens corrected, white balance, exposure, tone and colour
made to agree across the whole set, the way a photographer would in Lightroom, but for a
reconstruction rather than a print. The person tunes the develop panel and saves what they like
as a preset. Recce's own presets come out of evaluation: the same settings tried on many scenes
with known answers and kept where the reconstructions came out better (more photographs placed,
colour that holds across seams, texture that stays sharp). A preset learned on a reef differs
from one learned on a white-walled flat, and Recce says which it chose and why.

**The darkroom works on groups with the same light.** A day's photographs do not share one
light: the morning dive is blue and bright, the afternoon dive greener and darker; the drone's
first battery flew in sun, the last in cloud. Recce groups the photographs by run, camera and
measured light, and the person changes one photograph of a group and sees the change live on the
whole group as a contact sheet. Then Recce makes the groups agree with each other, because a
reconstruction blends every run into one surface and two lights that disagree show up as seams.
The preview shows that too: a group out of line is a patch of the wrong colour on the model, and
fixing it in the darkroom fixes it there.

**Recipes and workflows.** A recipe is a named, versioned set of choices for a kind of capture
(the develop preset, the camera model, how photographs are matched and placed, how the full pass
builds the surface and the splat) with the evidence that earned it, its scores on the scenes it
was tested on. A workflow is the chain of steps a project runs, in the person's order: a GoPro's
JPEGs go straight in, a D850's RAW files go through the darkroom first, a careful person pauses
at the develop panel, someone in a hurry sends everything to the full pass the moment the gaps
close. People build their own workflows and keep several; a workflow can change in the middle of
a capture, and only the steps after the change run again. The workflow says what happens; the
recipe says how well each step is tuned. Recce proposes both and says why; what is learned from a
person's own cameras is theirs.

**A project holds one place.** A wreck, a building site, a flat, a car: each is a project, the
boundary of one scene. Its photographs stay ordinary files in the project's own folder on the
person's disk, one subfolder per run, where any other tool can still open them. Beside them the
project keeps its work: the workflow, the develop settings, the recipes, every run, every
reconstruction and datasheet, the way Lightroom keeps a catalog beside the photographs. Recce
never changes an original. Photographs come in from a folder, a plugged-in camera, a drone card
or the phone, duplicates left out; a small library shows them by run, camera and time, and any
photograph opens with its metadata and its before and after. Switching projects is one click;
moving one to another computer is copying its folder or exporting it, and Recce finds the
photographs again by their content.

## Surfaces

The same product appears in a few places, built once.

| Surface | Who uses it | Where | What runs there |
|---|---|---|---|
| **Recce Studio** (desktop: macOS first, then Linux and Windows) | The person running the capture | Their laptop, in the field or at home | The interface, the local engine, the preview; the full pass when the laptop has the GPU for it; sends the rest out |
| **Recce on the web** | The same person away from the laptop; anyone a model is shared with | A browser, reaching the person's own home machine, or a shared link | The same interface as the Studio; the viewer and the presentation for shared models |
| **Capture app** (iPhone first) | The person capturing with a phone | On site | Photographs with position and depth; live coverage while shooting; sends to the Studio |
| **Station** for robots | A robot and its operator | Beside the operator, or on the robot | Receives capture sets, runs the preview, returns the gap list for the next run |
| **Render agents** | Nobody directly | Home machines, rented GPUs | The full pass |
| **Agents** | A person's own agent | Anywhere | Everything above, through MCP |

**The Studio is the website, packaged.** One web application (the interface, the 3D scenes,
three.js and splats) is the Studio's interface and the browser's. On the desktop it is wrapped
together with the local engine as a single installable application for macOS and Windows. The
wrapper is Electron *(owner, 2026-11-27)*: it ships its own Chromium, so the 3D scenes render the
same on every system, and its size is small next to the engine it carries.

**How a robot's capture runs with Recce.** The robot's own software plans and drives; Recce sees
and advises. With robotics-lab, whose mission planner (Mission Control, robotics-lab's product)
plans and executes the owner's robots, the shape proposed on both sides (2026-11-27, not yet
decided by the owner) is:

- **A capture run is a group of capture steps** in the robot's plan: a sequence of
  `capture_view` goals, each a place to stand and a burst to shoot.
- **During the run, a reduced set goes out.** The robot keeps every frame and sends selected
  photographs with poses over its link to a Recce station. The robot does the cheap selection (a
  rate, or a new frame when the pose has changed enough), within the link's budget; Recce does
  the selection that needs the reconstruction (what adds coverage). The full set follows when the
  robot is back or the link is good.
- **The station sits beside Mission Control** on the operator's machine; later, as an option, on
  the robot's own computer for when the link drops.
- **After the run, the gap list comes back as data** (`gaps.json`). The planner treats "a capture
  set with open gaps" as a reason to replan at the end of the run; it turns the gaps into the
  next run's capture steps, the operator reviews, and Mission Control executes. In manual mode
  the operator sees the gaps and adds the run by hand. Recce never steers the robot.
- **In a hazard, unseen is not the same as unsafe.** Recce says what is unseen; whether a part is
  unsafe is the robot's and the operator's judgement, and each run has a time budget the quick
  pass must meet. This is a safety design the owner decides with robotics-lab, not only an
  interface.

## Each use case, specialised

| | Heritage diver | Survey drone | Robot in a hazard | Enthusiast | Estate agent |
|---|---|---|---|---|---|
| **A capture run** | A dive | A battery | A pass inside | A walk round the subject | A room, a façade |
| **Time for the preview** | The surface interval | The battery swap | Between passes, within the run's time budget | Before packing up | Before handing back the keys |
| **How photos reach Recce** | Card to laptop on the boat | Card to laptop at the site | Selected frames over radio; the full set on return | Phone or card to laptop | Capture app, drone card |
| **What gives the scale** | Reference markers on the site, a refractive camera model | GPS with RTK, control points | The robot's own poses and depth | The phone's position and depth, or a scale bar | The phone's position and depth |
| **The hard part** | Refraction, colour lost in water | Height, distortion, large areas | A weak link, smoke, darkness | Shine, thin parts | Plain walls, many rooms |
| **Delivered** | A measured, colour-corrected model with its datasheet, for the archive | Georeferenced terrain and buildings, checked against control points | The layout inside and what was not seen, within the hour | A model for Blender, a game engine or a shared link | A walk-through for buyers, rooms with measured sizes |
| **Who acts on it** | Archaeologists, conservators | Planners, engineers | Responders, structural engineers | The owner, their friends | Buyers |

## What success looks like

**For every capture:**

- No one goes back to a site because of a gap Recce could have shown before they left.
- The preview shows a run's gaps before the next run starts, and grows while the person shoots
  wherever the photographs stream.
- The full pass runs on power the person did not have to buy, at a cost they saw before they
  approved it.
- Every reconstruction that leaves Recce carries its datasheet, and what the datasheet says holds
  against a reference.
- The photographs and the models never leave the person's control unless they send them.

**For each use case:**

- **The diver** closes the morning's gaps in the afternoon dive and leaves the site with a model
  the archaeologists measure from without asking how it was made.
- **The drone crew** packs up after the last battery knowing the area is covered, and the next
  morning's terrain meets the control points.
- **The responders** see the inside of the building within the hour, with the unseen parts marked
  as unseen, before anyone walks in.
- **The enthusiast** gets a model they are proud to show, from a phone and an evening of rented
  power, and reshoots less each time because Recce explained what went wrong.
- **The agent** leaves the flat with every room covered and sends buyers a walk-through the same
  day, with sizes that hold.

## What makes Recce

**Answers while the place is in reach, with serious cameras.** Phone apps and drone software
already show alignment while shooting. The desktop tools that RAW cameras, underwater work and
large sets depend on answer after the capture is over, on one large machine. Recce brings the
answer between runs to that work, from the first photograph of every run.

**Power without owning it.** The heavy work goes where the hardware is, at home or rented for a
night, decided and paid for by the person.

**Reconstructions that state their limits.** The datasheet travels with every model: true size
or not, solid or inferred or unseen.

**One gap list for people, robots and agents.** The same gaps go to a person as cards on a
screen, to a robot as data, to an agent through MCP.

**Places with a history.** A wreck visited each season, a site before and after construction, a
building before and after the fire, a home sold twice: each becomes a place Recce remembers. The
next capture starts from the last one's gaps.

**It explains and it teaches.** Every stage is something to look at and understand. Small labs
inside the product show the physics behind a weak capture. A person's own AI, when they connect
one, coaches on top: why the capture came out the way it did and what to do about it, its numbers
checked against Recce's. Without AI, Recce is complete.

**Measured, not assumed.** Recce began from complaints about existing tools and measured each one
before trying to fix it; a recipe changes only when its scores on known scenes say so.

**It is the person's.** Open source, running on their machines, with no Recce-run service to send
anything to; a Recce server is the person's own, at home or on a machine they rent.

## Why now

Global camera solving made the mapping step three to four times faster than incremental mapping
in Step 0 (RC-P1, on 14 to 38 photographs); finding and matching features now takes longer than
mapping, and that is the part the preview has to shrink. Gaussian splats made reconstructions
something people want to look at. A capture app on a phone records position and depth with every
photograph, and robots and drones carry the same. A CUDA GPU rents for about a third of a dollar
an hour. Agents can drive tools, and local models run beside them. The desktop tools were built
for one large machine and a finished capture set; none of them answers while the capture is
still going on.

## Where it starts

**At home, with the phone and the Studio.** The capture app and an object on a table, then a
whole room. It is the enthusiast's and the estate agent's capture at its smallest, and the room
is the robots' world. The smallest version that tests the idea: one room, two capture runs, the
preview naming gaps after the first, the second closing them, the full pass on one remote GPU,
and the datasheet checked against a measured reference.

**The preview and the full pass, split, from the start.** The preview on the laptop and
the full pass on a rented GPU and home machines, measured at every hand-off (what is sent, how
long it takes, what it costs, how long each pass runs). Borrowed power and the preview are
what every capture depends on, so they are built first.

The drone, the dive and the robot in a hazard follow on the same shape; Step 0 already measured
what each of them needs (RTK and control points, the refractive camera model and colour in water,
a robot's capture set and frame).

## The bets

1. **The preview keeps up.** Measured two ways: how long after a photograph lands it appears in
   the preview, and how long after the last photograph of a run the gaps are shown, on a laptop.
   The targets come from the first prototype; the scanner sets the expectation, and a surface
   interval or a battery swap is the outer limit. Step 0 timed whole sets of 14 to 38
   photographs; photographs added one at a time, and runs of several hundred, are not measured.
   The animation in RC-M1 of each photograph finding its place is replayed from a finished
   reconstruction, not built live.
2. **The preview is right about the gaps.** What it calls covered is covered in the full pass.
3. **The work splits across machines.** Running the full pass on the person's other machines and
   on a rented GPU works from the field. RC-P7, never run, is the test; it is the project's
   central bet.
4. **What travels is small enough.** The working set crosses a field connection in minutes to an
   hour without costing the reconstruction its quality.
5. **A night of borrowed power is enough,** at a price one person accepts.
6. **The datasheet is honest** against references, on real captures.

## What Recce refuses to be

Not a cloud service: there is no Recce-run service to send photographs to; a Recce server is the
person's own, at home or on a machine they rent. Not a survey instrument:
reconstructions state their limits instead of claiming a grade. Not the controller of robots or
drones: they capture with their own software, and Recce tells them what is missing. Not dependent
on AI.

## Not in this vision

**The live lidar scout** (a drone over the jungle or a rover in a tunnel, streaming lidar ahead
of people, the model drawn as the data arrives) has its own vision *(owner, 2026-11-29)*. It
needs a different engine (lidar odometry, sensor timing, a stream that does not stop) and nothing
in Step 0 measured it. It starts in the
[LL-01 live lidar vision](../../live-lidar/concept/LL-01-vision.md).

## Open

The questions that need a technical decision are consolidated in
[RC-04 §12](RC-04-technical-architecture.md), with an RFC each. What stays here is what only this
document can say.

- **The preview.** At which reduced resolution, how it adds a photograph or a run without starting over, how
  fast it runs on a laptop without a GPU, and how close it looks to the final model.
- **The robot link.** The transport for selected photographs over a weak link and its
  back-pressure; the hazard rules for unseen against unsafe (with robotics-lab and the owner).
- **What the full pass needs sent,** and when the originals have to travel (full-detail texture,
  colour corrected by range underwater).
- **Renting.** Which providers first, and how data reaches them.
- **The develop module.** Which libraries for lens correction and colour, how presets are
  evaluated across scenes, how light groups are found and matched across runs.
- **The project format.** What the project file holds, how an export carries the originals or
  only the working set, and how a project on two computers stays in step.
- **A Mac running the full pass itself,** or always sending it out.
