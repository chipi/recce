// What is drawn on the model for a shape, or for one being clicked: plain lists of places, which
// the layer draws. Nothing here is a figure: every label is the service's own.
import type { Bench, Spot } from './bench.ts';
import { amount, tableRow, type ShapeRow } from './shapeCard.ts';

export type V3 = [number, number, number];
/** What the service counted of an area or a volume: cells on the flat base, in the model's frame.
 * `empty` is runs of [row, first column, how many] with no counted surface; `counted` runs of
 * [row, first column, heights along `normal`]. */
export interface Surface {
  origin: number[];
  u: number[];
  v: number[];
  normal: number[];
  /** A point of the flat base, and how far from it a surface is still looked for. */
  base: number[];
  band: number;
  cell: number;
  nx: number;
  ny: number;
  empty: number[][];
  counted: [number, number, number[]][];
}
export interface Outline {
  surface: Surface | null;
  polylines: { points: number[][]; closed: boolean }[] | null;
}

export type Item =
  | { type: 'spot'; at: V3; first?: boolean }
  | { type: 'line'; points: V3[]; closed?: boolean; dashed?: boolean; ends?: boolean }
  /** `over`: the figure stands above all of these on the screen; `beside`: to the right of `at`. */
  | { type: 'pill'; at: V3; text: string; over?: V3[]; beside?: boolean }
  /** The counted surface, coloured; `two`: above and below the base apart. */
  | { type: 'tint'; surface: Surface; two: boolean }
  | { type: 'sheet'; corners: V3[]; normal: V3 }
  | { type: 'triangle'; corners: V3[] }
  | { type: 'disc'; at: V3; up: V3; radius: number }
  /** Over cells with no counted surface, at the height counted beside them. */
  | { type: 'hatch'; segments: [V3, V3][] };

const add = (a: number[], b: number[]): V3 => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
const sub = (a: number[], b: number[]): V3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const times = (a: number[], k: number): V3 => [a[0] * k, a[1] * k, a[2] * k];
const dot = (a: number[], b: number[]) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a: number[], b: number[]): V3 => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const long = (a: number[]) => Math.hypot(a[0], a[1], a[2]);
const unit = (a: number[]): V3 => (long(a) > 0 ? times(a, 1 / long(a)) : [0, 0, 1]);
const mean = (points: V3[]): V3 => times(points.reduce<V3>((sum, p) => add(sum, p), [0, 0, 0]), 1 / points.length);

/** The middle of an outline and the way it faces, on the side up is on. */
export function baseOf(corners: V3[], up: V3): { origin: V3; normal: V3 } {
  const origin = mean(corners);
  let sum: V3 = [0, 0, 0];
  corners.forEach((p, i) => (sum = add(sum, cross(sub(p, origin), sub(corners[(i + 1) % corners.length], origin)))));
  let normal = long(sum) > 0 ? unit(sum) : up;
  if (dot(normal, up) < 0) normal = times(normal, -1);
  return { origin, normal };
}

const flat = (p: V3, base: { origin: V3; normal: V3 }) => sub(p, times(base.normal, dot(sub(p, base.origin), base.normal)));

/** Where the angle of a slope is drawn: from level to the way up it, at its lowest corner. Null
 * where it is level. */
export function arcOf(corners: V3[], up: V3): { at: V3; points: V3[]; middle: V3 } | null {
  const { normal } = baseOf(corners.slice(0, 3), up);
  const climb = sub(up, times(normal, dot(up, normal)));
  if (long(climb) < 1e-6) return null;
  const slope = unit(climb);
  const level = unit(sub(slope, times(up, dot(slope, up))));
  const at = corners.reduce((low, p) => (dot(p, up) < dot(low, up) ? p : low));
  const radius = 0.5 * Math.max(...corners.map((p) => long(sub(p, at))));
  const turn = Math.acos(Math.min(1, Math.max(-1, dot(level, slope))));
  const side = unit(sub(slope, times(level, dot(slope, level))));
  const point = (a: number) => add(at, add(times(level, radius * Math.cos(a)), times(side, radius * Math.sin(a))));
  const points = Array.from({ length: 17 }, (_, i) => point((turn * i) / 16));
  return { at, points, middle: point(turn / 2) };
}

// The most cells a side a mask may have (the service's MASK_SIDE): no loop here goes further,
// whatever a stored figure says.
const SIDE = 128;
const MOST_RUNS = SIDE * (SIDE / 2 + 1);
const held = (value: number, most: number) => (Number.isFinite(value) ? Math.max(0, Math.min(Math.floor(value), most)) : 0);
const size = (s: Surface) => [held(s.nx, SIDE), held(s.ny, SIDE)];

/** The height counted in each cell, by row * nx + column. */
function heightsOf(s: Surface): Map<number, number> {
  const [nx, ny] = size(s);
  const out = new Map<number, number>();
  for (const [row, first, heights] of s.counted.slice(0, MOST_RUNS)) {
    if (!(row >= 0 && row < ny && first >= 0 && first < nx)) continue;
    const count = held(heights.length, nx - first);
    for (let i = 0; i < count; i += 1) out.set(row * nx + first + i, heights[i]);
  }
  return out;
}

/** The place `x` cells along and `y` down the mask, `height` over the base. */
const placeOf = (s: Surface) => (x: number, y: number, height: number): V3 =>
  add(s.origin, add(add(times(s.u, x * s.cell), times(s.v, y * s.cell)), times(s.normal, height)));

/** Two triangles a counted cell, its corners at the highest of the counted cells that share them
 * and a little over, so that the model does not hide them; `above`: which side of the base each
 * cell stands. */
export function tintCells(s: Surface): { positions: number[]; above: boolean[] } {
  const [nx] = size(s);
  const heights = heightsOf(s);
  const at = placeOf(s);
  const node = (x: number, y: number) => {
    let high = -Infinity;
    for (const row of [y - 1, y])
      for (const column of [x - 1, x]) {
        const found = column >= 0 && column < nx && row >= 0 ? heights.get(row * nx + column) : undefined;
        if (found !== undefined && found > high) high = found;
      }
    return at(x, y, high + s.cell * 0.15);
  };
  const positions: number[] = [];
  const above: boolean[] = [];
  for (const [key, height] of heights) {
    const x = key % nx;
    const y = (key - x) / nx;
    const [a, b, c, d] = [node(x, y), node(x + 1, y), node(x + 1, y + 1), node(x, y + 1)];
    positions.push(...a, ...b, ...c, ...a, ...c, ...d);
    above.push(height >= 0);
  }
  return { positions, above };
}

/** Diagonal strokes over every run of cells with no counted surface, at the height counted at
 * the run's two ends. */
export function holeLines(s: Surface, strokes = 3): [V3, V3][] {
  const [nx, ny] = size(s);
  const heights = heightsOf(s);
  const at = placeOf(s);
  const out: [V3, V3][] = [];
  for (const [row, first, many] of s.empty.slice(0, MOST_RUNS)) {
    if (!(row >= 0 && row < ny && first >= 0 && first < nx)) continue;
    const count = held(many, nx - first);
    const beside = [first - 1, first + count].map((x) => (x >= 0 && x < nx ? heights.get(row * nx + x) : undefined)).filter((h) => h !== undefined);
    const lift = (beside.length ? Math.max(...beside) : 0) + s.cell * 0.2;
    // x + y = k across the run's box, which is `count` wide and one high.
    for (let k = 1 / strokes; k < count + 1; k += 2 / strokes) {
      const low = Math.max(0, k - 1);
      const high = Math.min(count, k);
      if (high > low) out.push([at(first + low, row + (k - low), lift), at(first + high, row + (k - high), lift)]);
    }
  }
  return out;
}

/** A cut's lines, no more of them than the service keeps. */
function linesOf(lines: Outline['polylines']) {
  let left = 13_000;
  return (lines ?? []).slice(0, 500).map((l) => {
    const points = l.points.slice(0, left);
    left -= points.length;
    return { points, closed: l.closed };
  }).filter((l) => l.points.length);
}

const points = (value: Spot | Spot[] | undefined): V3[] => (Array.isArray(value) ? value.map((s) => s.at) : value ? [value.at] : []);
const marks = (list: V3[], first = false): Item[] => list.map((at, i) => ({ type: 'spot', at, ...(first && i === 0 ? { first: true } : {}) }));
const label = (row: ShapeRow, name: string) => {
  const f = row.figures.find((x) => x.figure === name);
  if (row.state !== 'done' || !f) return '';
  if (f.range) return tableRow(row).figure;
  if (f.unit === 'deg') return `${f.value}°`;
  return amount(Math.abs(f.value!), f.unit, f.plus_minus);
};
const pill = (at: V3, text: string, more: { over?: V3[]; beside?: boolean } = {}): Item[] => (text ? [{ type: 'pill', at, text, ...more }] : []);

/** What a stored shape draws. A phone is given no spots, and nothing is drawn there. */
export function drawingOf(row: ShapeRow, outline: Outline | null, up: V3): Item[] {
  const shape = row.shape;
  if (!shape) return [];
  const floor = points(shape.floor);
  const out: Item[] = marks(floor);
  const level = floor.length >= 3 ? baseOf(floor, up).normal : up;
  switch (row.kind) {
    case 'path': {
      const spots = points(shape.spots);
      const middle = spots[Math.floor((spots.length - 1) / 2)];
      const beside = spots[Math.floor((spots.length - 1) / 2) + 1];
      return [...out, { type: 'line', points: spots }, ...marks(spots), ...(beside ? pill(mean([middle, beside]), label(row, 'length')) : [])];
    }
    case 'height': {
      const [at] = points(shape.point);
      if (shape.plane) return [...out, { type: 'triangle', corners: points(shape.plane) }, ...marks([...points(shape.plane), at]), ...pill(at, label(row, 'height'), { over: points(shape.plane) })];
      const [below] = points(shape.below);
      const foot = sub(at, times(level, dot(sub(at, below), level)));
      const span = long(sub(below, foot));
      return [
        ...out,
        { type: 'disc', at: foot, up: level, radius: Math.max(span * 1.25, long(sub(at, foot)) * 0.35) },
        { type: 'line', points: [at, foot], ends: true },
        { type: 'line', points: [foot, below], dashed: true },
        ...marks([at, below]),
        ...pill(mean([at, foot]), label(row, 'height'), { beside: true })
      ];
    }
    case 'angle': {
      const plane = points(shape.plane);
      const other = points(shape.other);
      out.push({ type: 'triangle', corners: plane.slice(0, 3) }, { type: 'line', points: plane, closed: true }, ...marks(plane));
      if (other.length) out.push({ type: 'triangle', corners: other.slice(0, 3) }, { type: 'line', points: other, closed: true }, ...marks(other));
      const arc = other.length ? null : arcOf(plane, level);
      if (arc) out.push({ type: 'line', points: [arc.points[0], arc.at, arc.points[arc.points.length - 1]], dashed: true }, { type: 'line', points: arc.points });
      return [...out, ...pill(mean(plane), label(row, 'angle'), { over: plane })];
    }
    case 'area':
    case 'volume': {
      const corners = points(shape.corners);
      const volume = row.kind === 'volume';
      // Only what the service used is coloured: its cells and its flat base.
      const surface = outline?.surface;
      const base = surface ? { origin: surface.base as V3, normal: surface.normal as V3 } : baseOf(corners, level);
      if (surface) {
        if (volume) out.push({ type: 'sheet', corners: corners.map((p) => flat(p, base)), normal: base.normal });
        out.push({ type: 'tint', surface, two: volume });
        if (surface.empty.length) out.push({ type: 'hatch', segments: holeLines(surface) });
      }
      const big = volume ? (tableRow(row).what === 'Hole' ? 'below' : 'above') : 'surface';
      return [...out, { type: 'line', points: corners, closed: true }, ...marks(corners), ...pill(base.origin, label(row, big), { over: corners })];
    }
    case 'section': {
      const ends = points(shape.ends);
      const lines = linesOf(outline?.polylines ?? null);
      if (!lines.length) return [...out, { type: 'line', points: ends, dashed: true }, ...marks(ends)];
      for (const l of lines) out.push({ type: 'line', points: l.points as V3[], closed: l.closed });
      const all = lines.flatMap((l) => l.points as V3[]);
      const text = label(row, 'width');
      return [...out, ...marks(ends), ...pill(mean(ends), text && `${text} wide`, { over: all.filter((_, i) => i % Math.ceil(all.length / 60) === 0) })];
    }
  }
}

/** Moves each label, by its centre, up until it lies over none placed before it. The last given
 * is placed first and stays: it is the one looked at. */
export function spread(boxes: { x: number; y: number; w: number; h: number }[], gap = 3): { x: number; y: number }[] {
  const out: { x: number; y: number }[] = [];
  const placed: { x: number; y: number; w: number; h: number }[] = [];
  for (let i = boxes.length - 1; i >= 0; i -= 1) {
    const box = { ...boxes[i] };
    for (;;) {
      const under = placed.find((p) => Math.abs(p.x - box.x) < (p.w + box.w) / 2 && Math.abs(p.y - box.y) < (p.h + box.h) / 2);
      if (!under) break;
      box.y = under.y - (under.h + box.h) / 2 - gap;
    }
    placed.push(box);
    out[i] = { x: box.x, y: box.y };
  }
  return out;
}

/** What grows while clicking. */
export function previewOf(s: Bench, up: V3 = [0, 0, 1]): Item[] {
  const spots = s.spots.map((p) => p.point);
  const closing = !s.held && (s.tool === 'surface' || s.tool === 'heap');
  const out: Item[] = [];
  const three = spots.length >= 3 && (closing || !!s.held);
  if (three) out.push({ type: 'sheet', corners: spots, normal: baseOf(spots, up).normal });
  if (spots.length >= 2) out.push({ type: 'line', points: spots });
  if (three) out.push({ type: 'line', points: [spots[spots.length - 1], spots[0]], dashed: true });
  return [...out, ...marks(spots, closing)];
}

/** Whether a view of the product `on` stands as the shape was clicked: a pass with two frames
 * says which of them (`frame`), any other says nothing. */
export function inFrame(shape: { frame?: 'dense' | 'fused' | null }, on: string): boolean {
  return !shape.frame || shape.frame === (on === 'mesh' || on === 'mesh_textured' ? 'fused' : 'dense');
}

export interface Flat {
  /** In model units from the outline's left and from its highest point: y runs down the page. */
  lines: [number, number][][];
  width: number;
  height: number;
}

/** A cut seen square on: across is the way from the first end to the second, up is up. */
export function flatCut(lines: Outline['polylines'], ends: V3[], up: V3): Flat | null {
  if (!lines?.length) return null;
  const kept = linesOf(lines);
  const along = sub(ends[1], ends[0]);
  const across = unit(sub(along, times(up, dot(along, up))));
  const seen = kept.map((l) => {
    const p = l.points.map((q) => [dot(q, across), dot(q, up)] as [number, number]);
    return l.closed ? [...p, p[0]] : p;
  });
  const all = seen.flat();
  const left = Math.min(...all.map((p) => p[0]));
  const right = Math.max(...all.map((p) => p[0]));
  const low = Math.min(...all.map((p) => p[1]));
  const high = Math.max(...all.map((p) => p[1]));
  return {
    lines: seen.map((l) => l.map(([x, y]) => [x - left, high - y])),
    width: right - left,
    height: high - low
  };
}

/** The largest of 1, 2 or 5 in a power of ten that is at most half of `extent`. */
export function niceStep(extent: number): number {
  const most = extent / 2;
  const power = 10 ** Math.floor(Math.log10(most));
  const step = [5, 2, 1].find((k) => k * power <= most * (1 + 1e-9)) ?? 1;
  return Number((step * power).toPrecision(1));
}
