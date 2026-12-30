// The plan before the next pass, drawn in 3D: which marks there are, where they stand, what the
// view flies to and what the legend says. No drawing here; planLayer.ts draws it, for the Studio
// and the phone's page alike.
import { shownThings, type Arc, type NextPass, type NextThing, type Ref, type Stand, type V3 } from './nextPass.ts';
import { camKey } from './model.ts';

export interface Mark {
  key: string;
  id: string;
  number: number;
  state: 'new' | 'open' | 'fixed';
  at: V3;
  /** The region's radius; null for a mark that is no region, as a side's. */
  radius: number | null;
}

export interface PlanDrawing {
  marks: Mark[];
  stands: Stand[];
  arcs: { id: string; points: V3[] }[];
  photos: V3[];
  /** The photographs that see the chosen task. */
  seen: V3[];
  lifted: string | null;
  /** The one task drawn in full: the others are their number and a faint outline. */
  focus: string | null;
}

const add = (a: V3, b: V3): V3 => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
const sub = (a: V3, b: V3): V3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const times = (a: V3, k: number): V3 => [a[0] * k, a[1] * k, a[2] * k];
const length = (a: V3) => Math.hypot(a[0], a[1], a[2]);
const radians = (deg: number) => (deg * Math.PI) / 180;

export function arcPoint(arc: Arc, deg: number, z: number): V3 {
  return [arc.centre[0] + arc.radius * Math.cos(radians(deg)), arc.centre[1] + arc.radius * Math.sin(radians(deg)), z];
}

/** The open arc from `from_deg` counter-clockwise to `to_deg`, a point every few degrees. */
export function arcPoints(arc: Arc, z: number, step = 5): V3[] {
  const span = (((arc.to_deg - arc.from_deg) % 360) + 360) % 360;
  const n = Math.max(1, Math.ceil(span / step));
  return Array.from({ length: n + 1 }, (_, i) => arcPoint(arc, arc.from_deg + (span * i) / n, z));
}

/** The height a side's arc is drawn at: where the camera was held for the other photographs. The
    foot of the surface is no better: round a table it is the room's floor. */
export function heldZ(cameras: Iterable<V3>): number | null {
  const zs = [...cameras].map((p) => p[2]).sort((a, b) => a - b);
  return zs.length ? zs[zs.length >> 1] : null;
}

/** The numbered marks: the places of the tasks that are shown, a side at its arc's middle, and
    what was fixed. A task about the whole set, or one the pass gives no place, has none. */
export function planMarks(block: NextPass, all: boolean, height: number | null = null): Mark[] {
  const out: Mark[] = [];
  for (const thing of shownThings(block, all)) {
    const base = { id: thing.id, number: thing.number, state: thing.state };
    if (thing.arc) {
      out.push({ ...base, key: `${thing.id}#arc`, at: arcPoint(thing.arc, thing.arc.mid, height ?? thing.arc.centre[2]), radius: null });
      continue;
    }
    (thing.places ?? []).forEach((p, i) => {
      if (p.place) out.push({ ...base, key: `${thing.id}#${i}`, at: p.place.centre, radius: p.place.radius });
    });
  }
  for (const thing of block.fixed ?? [])
    (thing.places ?? []).forEach((p, i) => {
      if (p.place) out.push({ key: `fixed:${thing.id}#${i}`, id: thing.id, number: thing.number, state: 'fixed', at: p.place.centre, radius: p.place.radius });
    });
  return out;
}

/** The task drawn in full: the one pointed at, else the chosen one, else the first. */
export function focused(block: NextPass, all: boolean, lifted: string | null, chosen: string | null): string | null {
  const shown = shownThings(block, all).map((t) => t.id);
  return [lifted, chosen].find((id) => id !== null && shown.includes(id)) ?? shown[0] ?? null;
}

/** A task's "stand here" spots, only those the answer gives; a side's lie on its arc's height. */
export function planStands(block: NextPass, focus: string | null, height: number | null = null): Stand[] {
  return block.things.filter((t) => t.id === focus).flatMap((thing) => {
    if (thing.arc) {
      const z = height ?? thing.arc.centre[2];
      return (thing.stand ?? []).map((s) => ({ ...s, position: [s.position[0], s.position[1], z] as V3, toward: [s.toward[0], s.toward[1], z] as V3 }));
    }
    return (thing.places ?? []).flatMap((p) => p.stand ?? []);
  });
}

export const planArcs = (block: NextPass, all: boolean, height: number | null = null) =>
  shownThings(block, all).flatMap((t) => (t.arc ? [{ id: t.id, points: arcPoints(t.arc, height ?? t.arc.centre[2]) }] : []));

/** The photographs a task shows: a side's are the two at its edges. */
export function seenBy(thing: NextThing): Ref[] {
  if (thing.between?.length) return thing.between;
  if (thing.seen_by?.length) return thing.seen_by;
  return thing.picture ? [thing.picture] : [];
}

const positions = (refs: Ref[], cameras: Map<string, V3>): V3[] =>
  refs.map((r) => cameras.get(camKey(r))).filter((p): p is V3 => !!p);

/** Whether the view has somewhere to fly to for this task. */
export const canShow = (thing: NextThing) => !!thing.arc || !!thing.places?.some((p) => p.place) || seenBy(thing).length > 0;

export function drawing(
  block: NextPass,
  view: { all: boolean; lifted: string | null; chosen: string | null },
  cameras: Map<string, V3>
): PlanDrawing {
  const chosen = block.things.find((t) => t.id === view.chosen);
  const height = heldZ(cameras.values());
  const focus = focused(block, view.all, view.lifted, view.chosen);
  return {
    marks: planMarks(block, view.all, height),
    stands: planStands(block, focus, height),
    arcs: planArcs(block, view.all, height),
    photos: [...cameras.values()],
    seen: chosen ? positions(seenBy(chosen), cameras) : [],
    lifted: view.lifted,
    focus
  };
}

/** On by the person's choice; unasked only after a pass of cameras only that has tasks. */
export const planOn = (choice: boolean | null, camerasOnly: boolean, block: NextPass | null) =>
  !!block && planAvailable(block) && (choice ?? (camerasOnly && block.things.length > 0));

/** The rough surface's address as the files route takes it, from the API's. */
export const roughFile = (url: string) => url.slice(url.indexOf('/files/') + '/files/'.length);

/** Whether there is anything to draw. */
export const planAvailable = (block: NextPass) => planMarks(block, true).length > 0 || !!block.rough;

/** Whether a part of the rough surface counts as seen by few photographs, or from one direction. */
export const isWeak = (views: number, angle: number, rule: { few_views: number; narrow_deg: number }) =>
  views <= rule.few_views || angle <= rule.narrow_deg;

/** Degrees above the horizon a flight ends at, kept between these. */
const LOW = 25;
const HIGH = 65;
const SIDE_HIGH = 55;

function tilted(dir: V3, low: number, high: number): V3 {
  const flat = Math.hypot(dir[0], dir[1]);
  const elevation = Math.atan2(dir[2], flat);
  const kept = Math.min(radians(high), Math.max(radians(low), elevation));
  const [x, y] = flat > 1e-9 ? [dir[0] / flat, dir[1] / flat] : [0, -1];
  return [x * Math.cos(kept), y * Math.cos(kept), Math.sin(kept)];
}

const unit = (a: V3): V3 => times(a, 1 / (length(a) || 1));

/** Where the view flies to for a task: at its place, from the side of the photographs that see it,
    so that the mark is not behind the surface; for a side, from beyond its arc. Null where the
    task has no place in the model. `current` is the direction the view looks from now. */
export function flight(thing: NextThing, cameras: Map<string, V3>, upKnown: boolean, current: V3): { target: V3; position: V3 } | null {
  if (thing.arc) {
    const c = thing.arc.centre;
    const middle: V3 = [c[0], c[1], heldZ(cameras.values()) ?? c[2]];
    const out = sub(arcPoint(thing.arc, thing.arc.mid, middle[2]), middle);
    const dir = tilted(unit(out), SIDE_HIGH, SIDE_HIGH);
    // Between the subject and the arc, and far enough for the whole ring.
    return { target: add(middle, times(out, 0.3)), position: add(middle, times(dir, thing.arc.radius * 4)) };
  }
  const place = thing.places?.find((p) => p.place)?.place;
  const seen = positions(seenBy(thing), cameras);
  if (!place) {
    // Only where the photographs stood is known: stand back from them, looking at their middle.
    if (!seen.length) return null;
    const target = times(seen.reduce(add, [0, 0, 0]), 1 / seen.length);
    const spread = Math.max(...[...cameras.values()].map((p) => length(sub(p, target))), 1);
    return { target, position: add(target, times(upKnown ? tilted(current, LOW, HIGH) : unit(current), spread * 0.6)) };
  }
  const away = seen.map((p) => sub(p, place.centre));
  let dir = away.reduce((sum, v) => add(sum, unit(v)), [0, 0, 0] as V3);
  // Photographs from all round name no side.
  if (length(dir) < 0.3 * away.length || !away.length) dir = away[0] ?? current;
  const far = away.map(length).sort((a, b) => a - b)[away.length >> 1];
  const near = place.radius * 4;
  const distance = far === undefined ? near * 1.5 : Math.min(far * 1.2, Math.max(near, far * 0.6));
  const toward = upKnown ? tilted(unit(dir), LOW, HIGH) : unit(dir);
  return { target: place.centre, position: add(place.centre, times(toward, distance)) };
}

/** The direction the plan opens from on a page with nothing else framed: the photographs' side,
    well above them, so that it reads nearly as a map. */
export function openingDirection(cameras: V3[], centre: V3, upKnown: boolean): V3 {
  const sum = cameras.reduce((a, p) => add(a, sub(p, centre)), [0, 0, 0] as V3);
  if (!upKnown) return length(sum) > 1e-9 ? unit(sum) : [0.5, -0.7, 0.5];
  return tilted(sum, 55, 55);
}

/** The arrow of a stand spot: from it towards what to photograph, as pairs of segment ends. */
export function arrow(stand: Stand, share = 0.18): [V3, V3][] {
  const way = times(sub(stand.toward, stand.position), share);
  const tip = add(stand.position, way);
  const n = length(way) || 1;
  const side = times(unit([-way[1], way[0], 0]), n * 0.18);
  const back = sub(tip, times(way, 0.3));
  return [[stand.position, tip], [tip, add(back, side)], [tip, sub(back, side)]];
}

export interface Placed {
  x: number;
  y: number;
}

/** Marks keep their size on screen: those that would cover one another are moved apart, the
    earlier ones staying, and each no farther than it must. */
export function declutter(at: Placed[], apart = 30): Placed[] {
  const done: Placed[] = [];
  for (const p of at) {
    let spot = p;
    const free = (q: Placed) => done.every((d) => Math.hypot(d.x - q.x, d.y - q.y) >= apart - 0.01);
    for (let ring = 1; !free(spot) && ring <= 6; ring++) {
      const turns = 8 * ring;
      for (let i = 0; i < turns; i++) {
        const a = -Math.PI / 2 + (2 * Math.PI * i) / turns;
        const q = { x: p.x + (Math.cos(a) * apart * ring) / 1.5, y: p.y + (Math.sin(a) * apart * ring) / 1.5 };
        if (free(q)) {
          spot = q;
          break;
        }
      }
    }
    done.push(spot);
  }
  return done;
}

export interface LegendItem {
  id: 'photos' | 'seen' | 'weak' | 'stand' | 'fixed';
  text: string;
}

export function legend(drawn: PlanDrawing, tinted: boolean): LegendItem[] {
  const out: (LegendItem | false)[] = [
    drawn.photos.length > 0 && { id: 'photos', text: 'Your photographs' },
    drawn.seen.length > 0 && { id: 'seen', text: 'Those that see this task' },
    (tinted || drawn.arcs.length > 0 || drawn.marks.some((m) => m.state !== 'fixed')) && {
      id: 'weak',
      text: tinted ? 'Measured: few photographs see it, or from one direction' : 'Measured: needs more'
    },
    drawn.stands.length > 0 && { id: 'stand', text: 'Suggested: stand here' },
    drawn.marks.some((m) => m.state === 'fixed') && { id: 'fixed', text: 'Fixed since the pass before' }
  ];
  return out.filter((i): i is LegendItem => !!i);
}
