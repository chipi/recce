// The tray of measuring tools as states (PRD-0004, "Measuring on the model"): what the next click
// means, when a shape is complete, and the one sentence said meanwhile.
import type { Pick } from './measure.ts';

export type ToolId = 'long' | 'high' | 'steep' | 'surface' | 'heap' | 'cut';
export type ShapeKind = 'path' | 'height' | 'angle' | 'area' | 'volume' | 'section';

export const TOOLS: { id: ToolId; label: string }[] = [
  { id: 'long', label: 'How long' },
  { id: 'high', label: 'How high' },
  { id: 'steep', label: 'How steep' },
  { id: 'surface', label: 'How much surface' },
  { id: 'heap', label: 'How much heap or hole' },
  { id: 'cut', label: 'Cut through' }
];

export interface Spot {
  at: [number, number, number];
  pixel?: number;
  detail?: number;
}
export type Shape = Record<string, Spot | Spot[]>;

/** A shape waiting for three spots of floor, to be asked again with them. */
export interface Held {
  kind: 'height' | 'angle' | 'area';
  shape: Shape;
}

export interface Bench {
  open: boolean;
  tool: ToolId | null;
  spots: Pick[];
  /** "How long" goes on over several spots. */
  path: boolean;
  held: Held | null;
  /** The last click was beside the model. */
  missed: boolean;
}

export const CLOSED: Bench = { open: false, tool: null, spots: [], path: false, held: null, missed: false };

export type BenchEvent =
  | { type: 'toggle' }
  | { type: 'open' }
  | { type: 'close' }
  | { type: 'choose'; tool: ToolId }
  /** `closes`: the click landed on the first spot. */
  | { type: 'pick'; pick: Pick | null; closes?: boolean }
  | { type: 'back' }
  | { type: 'finish' }
  | { type: 'escape' }
  /** The model in the view changed: a spot picked on the old one means nothing on it. */
  | { type: 'model' }
  | { type: 'path'; on: boolean }
  | { type: 'floor'; held: Held }
  /** Something measured is looked at: the tray shows its tool, which the next click uses. */
  | { type: 'look'; kind: ShapeKind | 'distance' };

export type Asked = { kind: 'distance'; a: Pick; b: Pick } | { kind: ShapeKind; shape: Shape };

const MOST = 200;
const OPENED: Bench = { ...CLOSED, open: true, tool: 'long' };

const NAMES: Record<ShapeKind, string> = { path: 'Path', height: 'Height', angle: 'Slope', area: 'Surface', volume: 'Heap or hole', section: 'Cut' };

export function nameFor(kind: ShapeKind, taken: string[]): string {
  let n = 1;
  while (taken.includes(`${NAMES[kind]} ${n}`)) n += 1;
  return `${NAMES[kind]} ${n}`;
}

const TOOL_OF: Record<ShapeKind | 'distance', ToolId> = { distance: 'long', path: 'long', height: 'high', angle: 'steep', area: 'surface', volume: 'heap', section: 'cut' };
export const toolOf = (kind: ShapeKind | 'distance') => TOOL_OF[kind];

export const spotOf = (p: Pick): Spot => ({ at: p.point, pixel: p.pixel, detail: p.detail });
const same = (a: Pick, b: Pick) => Math.hypot(a.point[0] - b.point[0], a.point[1] - b.point[1], a.point[2] - b.point[2]) <= 1e-9;
const outline = (tool: ToolId | null) => tool === 'surface' || tool === 'heap';

export function canFinish(s: Bench): boolean {
  if (s.held) return false;
  if (s.tool === 'long') return s.path && s.spots.length >= 2;
  return outline(s.tool) && s.spots.length >= 3;
}
export const canBack = (s: Bench) => s.spots.length > 0;

function complete(s: Bench, spots: Pick[]): Asked {
  const all = spots.map(spotOf);
  if (s.held) return { kind: s.held.kind, shape: { ...s.held.shape, floor: all } };
  if (s.tool === 'long') return spots.length === 2 ? { kind: 'distance', a: spots[0], b: spots[1] } : { kind: 'path', shape: { spots: all } };
  if (s.tool === 'high') return { kind: 'height', shape: { point: all[1], below: all[0] } };
  if (s.tool === 'steep') return { kind: 'angle', shape: { plane: all } };
  if (s.tool === 'cut') return { kind: 'section', shape: { ends: all } };
  return { kind: s.tool === 'heap' ? 'volume' : 'area', shape: { corners: all } };
}

/** How many spots end the tool by themselves. */
function full(s: Bench): number {
  if (s.held) return 3;
  if (s.tool === 'long') return s.path ? MOST : 2;
  if (s.tool === 'high' || s.tool === 'cut') return 2;
  return s.tool === 'steep' ? 3 : MOST;
}

const done = (s: Bench, spots: Pick[]) => ({ state: { ...s, spots: [], held: null, missed: false }, asked: complete(s, spots) });

export function bench(s: Bench, e: BenchEvent): { state: Bench; asked?: Asked } {
  if (e.type === 'toggle') return { state: s.open ? CLOSED : OPENED };
  if (e.type === 'open') return { state: s.open ? s : OPENED };
  if (e.type === 'close') return { state: CLOSED };
  if (!s.open) return { state: s };
  if (e.type === 'look') return { state: s.spots.length || s.held ? s : { ...s, tool: toolOf(e.kind), missed: false } };
  if (e.type === 'choose') return { state: { ...s, tool: e.tool, spots: [], held: null, missed: false } };
  if (e.type === 'model') return { state: { ...s, spots: [], held: null, missed: false } };
  if (e.type === 'escape') return { state: s.tool ? { ...s, tool: null, spots: [], held: null, missed: false } : CLOSED };
  if (e.type === 'path') return { state: { ...s, path: e.on, spots: s.spots.slice(0, e.on ? MOST : 1), missed: false } };
  if (e.type === 'floor') return { state: { ...s, spots: [], held: e.held, missed: false } };
  if (e.type === 'back') return { state: { ...s, spots: s.spots.slice(0, -1), missed: false } };
  if (e.type === 'finish') return canFinish(s) ? done(s, s.spots) : { state: s };
  if (!s.tool) return { state: s };
  if (!e.pick) return { state: { ...s, missed: true } };
  if (e.closes && outline(s.tool) && !s.held) return canFinish(s) ? done(s, s.spots) : { state: { ...s, missed: false } };
  if (s.spots.some((p) => same(p, e.pick!))) return { state: { ...s, missed: false } };
  const spots = [...s.spots, e.pick];
  return spots.length >= full(s) ? done(s, spots) : { state: { ...s, spots, missed: false } };
}

/** The one sentence said while clicking. */
export function instruction(s: Bench): string {
  if (!s.tool) return 'Pick what you want to know.';
  const said = sentence(s);
  return s.missed ? `That click missed the model. ${said}` : said;
}

function sentence(s: Bench): string {
  const n = s.spots.length;
  if (s.held) return n === 0 ? 'Click three spots of open floor, well apart.' : n === 1 ? 'Click two more spots of floor.' : 'Click one more spot of floor.';
  switch (s.tool) {
    case 'high':
      return n ? 'Now click the top.' : 'Click the floor.';
    case 'steep':
      return ['Click a first spot on the slope.', 'Click a second spot on the slope.', 'Click a third spot, off to one side.'][n] ?? '';
    case 'surface':
      if (n === 0) return 'Click round the edge of what you want. Start anywhere.';
      return n < 3 ? 'Click the next corner of the edge.' : 'Click on round the edge. Click the first spot again to finish.';
    case 'heap':
      return n === 0 ? 'Click the ground at the edge of the heap or hole.' : 'Click round the edge of the heap or hole. Click the first spot again to finish.';
    case 'cut':
      return n ? 'Click a second spot. The cut runs through both, right across the model.' : 'Click one spot on the line to cut along.';
    default:
      if (n === 0) return 'Click the first spot.';
      return s.path && n > 1 ? 'Click the next spot, or press Done.' : s.path ? 'Click the next spot.' : 'Now click the second spot.';
  }
}

/** Whether a click on the screen is on the first spot again: a finger is less exact than a mouse. */
export function closesOn(first: { x: number; y: number } | null, click: { x: number; y: number }, touch: boolean): boolean {
  return !!first && Math.hypot(click.x - first.x, click.y - first.y) <= (touch ? 26 : 16);
}
