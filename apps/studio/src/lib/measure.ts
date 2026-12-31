// Measuring in the 3D view, the parts with no page: how a length reads, where a click lands on
// the surface, where its label stands, and what the tool does with a click and a key.
import * as THREE from 'three';
import { nearestHit } from './raycast.ts';
import type { Vec3 } from './api.ts';

/** A point on the surface, with what the scale's uncertainty is judged from (model units). */
export interface Pick {
  point: Vec3;
  /** What a screen pixel covered there. */
  pixel: number;
  /** The mean edge of the triangle picked. */
  detail: number;
}

export interface Scale {
  reconstruction: string;
  state: string;
  /** Metres per model unit; null when the size is unknown. */
  factor: number | null;
  /** Relative standard uncertainty of the factor, a fraction. */
  uncertainty: number | null;
  references: number;
  /** The project's scale bars over this pass; null where it has none. */
  bars?: { given: number; used: number; notes: string[] } | null;
  agreement: number | null;
  disagreement: number | null;
  trust: 'model' | 'reference' | null;
  model_state: string;
  /** The model's own metres come from the GPS in the photographs' files, not a phone's tracking. */
  gps?: boolean;
  checked: boolean;
  statement: string;
  current: { full: string | null; preview: string | null };
  earlier: { distance_m: number; typed: string | null; note: string | null } | null;
}

/** A "±" is this many standard deviations: the truth is within it 19 times in 20. As scale.py's. */
const SHOWN_SIGMAS = 2;

/** What is typed after "±", as the one standard deviation the API takes; undefined where nothing
    usable is typed. */
export function sigmaOfTyped(text: string): number | undefined {
  const said = Number(text.trim().replace(',', '.'));
  return said > 0 ? said / SHOWN_SIGMAS : undefined;
}

/** A relative standard uncertainty as a person reads it. */
export const plusMinus = (relative: number) => `± ${(relative * SHOWN_SIGMAS * 100).toFixed(1)}%`;

/** Whose the model's own scale is, before the word "scale". */
export function ownScale(scale: { model_state: string; gps?: boolean } | null | undefined): string {
  if (scale?.model_state === 'metric-from-priors') return scale.gps ? 'GPS' : "Phone's";
  return scale?.model_state === 'from-markers' ? "Markers'" : "Model's";
}

/** How sure the size in force is, beside "Size". */
export function sizeMeta(scale: { state: string; factor: number | null; uncertainty: number | null; gps?: boolean; checked?: boolean }): string {
  if (scale.factor === null) return 'unknown';
  if (scale.state === 'from-points' && scale.uncertainty === null) return 'not checked';
  if (scale.uncertainty === null) return '';
  // The GPS figure is how far positions and model disagree, not the error of the size.
  if (scale.gps && scale.state === 'metric-from-priors') return scale.checked ? 'checked' : 'not checked';
  return plusMinus(scale.uncertainty);
}

export interface Measurement {
  id: string;
  reconstruction: string;
  a: Vec3;
  b: Vec3;
  name: string;
  visible: boolean;
  current: boolean;
  pixel: number | null;
  detail: number | null;
  length_units: number;
  length_m: number | null;
  uncertainty_m: number | null;
}

export interface Reference {
  id: string;
  reconstruction: string;
  a: Vec3;
  b: Vec3;
  distance_m: number;
  typed: string | null;
  note: string | null;
  current: boolean;
  uncertainty: number;
}

export const UNITS = ['mm', 'cm', 'm', 'in', 'ft'] as const;
export type Unit = (typeof UNITS)[number];

export const distance = (a: Vec3, b: Vec3) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);

// Metres: millimetres under 1 m, centimetres' precision to 10 m, else decimetres'.
function metric(m: number): { value: string; unit: string; per: number; decimals: number } {
  if (Math.round(m * 1000) < 1000) return { value: String(Math.round(m * 1000)), unit: 'mm', per: 1000, decimals: 0 };
  const decimals = Number(m.toFixed(2)) < 10 ? 2 : 1;
  return { value: m.toFixed(decimals), unit: 'm', per: 1, decimals };
}

/** "412 mm ± 3", "3.42 m ± 0.03". `sigma` is one standard deviation in metres; what is shown is in
    the length's own unit. */
export function formatMetres(m: number, sigma?: number | null): string {
  const f = metric(m);
  const text = `${f.value} ${f.unit}`;
  if (sigma === null || sigma === undefined || !(sigma > 0)) return text;
  const step = 10 ** -f.decimals;
  const s = SHOWN_SIGMAS * sigma * f.per;
  return `${text} ± ${s < step / 2 ? `<${step.toFixed(f.decimals)}` : s.toFixed(f.decimals)}`;
}

/** A length of a model whose size is unknown: three figures, and never metres. */
export function formatUnits(units: number): string {
  if (!(units > 0)) return '0 units';
  const decimals = Math.min(6, Math.max(0, 2 - Math.floor(Math.log10(units))));
  return `${units.toFixed(decimals)} units`;
}

export interface LengthText {
  text: string;
  known: boolean;
}

export function lengthText(m: { length_units: number; length_m: number | null; uncertainty_m: number | null }): LengthText {
  return m.length_m === null
    ? { text: formatUnits(m.length_units), known: false }
    : { text: formatMetres(m.length_m, m.uncertainty_m), known: true };
}

/** The words of the choice between the model's own scale and what the person gave: distances,
    bars, or both. `it` is what checks the own scale, before what it checks. */
export function trustWords(scale: { references?: number; bars?: Scale['bars'] } | null | undefined): { label: string; title: string; check: string; it: string } {
  const bars = scale?.bars?.used ?? 0;
  const [label, title, them, it] = !bars
    ? ['Your distance', 'the distances you gave', 'the distances check', 'the distance you gave checks']
    : scale?.references
      ? ['Bars and distances', 'your bars and distances', 'they check', 'your bars and distances check']
      : bars === 1
        ? ['Your bar', 'the bar you marked', 'the bar checks', 'your bar checks']
        : ['Your bars', 'the bars you marked', 'the bars check', 'your bars check'];
  return { label, title: `Size the model from ${title}`, check: `Keep the model's own scale; ${them} it`, it };
}

/** What the "±" of the lengths listed covers, or why there is none; '' where no length is in metres. */
export function lengthNote(
  list: { length_m: number | null; uncertainty_m: number | null }[],
  scale?: { state: string; gps?: boolean; trust: Scale['trust']; references?: number; bars?: Scale['bars'] } | null
): string {
  const metric = list.filter((m) => m.length_m !== null);
  if (!metric.length) return '';
  if (metric.some((m) => m.uncertainty_m !== null))
    return '± covers your two clicks and the size, 19 times in 20. A bend in the model itself is not in it.';
  // `trust` is set only where a distance or a bar was given to a model that has a size of its own.
  const given = trustWords(scale);
  return scale?.gps && scale.state === 'metric-from-priors' && scale.trust === 'model'
    ? `No ±: ${given.it} the GPS size. Choose “${given.label}” under “Which scale to use” for lengths with a ±.`
    : 'No ±: how sure the size is, is not known. Give a distance you measured.';
}

/** Model units that one screen pixel covers at a distance from the camera. */
export function pixelSize(distanceAway: number, fovDegrees: number, heightPx: number): number {
  return (2 * distanceAway * Math.tan((fovDegrees * Math.PI) / 360)) / Math.max(1, heightPx);
}

/** Where the ray first meets the surface, seen from the sides that are drawn. No vertex snapping. */
export function pickSurface(ray: THREE.Raycaster, root: THREE.Object3D, fov: number, heightPx: number): Pick | null {
  root.updateMatrixWorld(true);
  const hit = nearestHit(ray, root);
  if (!hit) return null;
  const [a, b, c] = hit.corners;
  const p = hit.point;
  return {
    point: [p.x, p.y, p.z],
    pixel: pixelSize(hit.distance, fov, heightPx),
    detail: (a.distanceTo(b) + b.distanceTo(c) + c.distanceTo(a)) / 3
  };
}

/** A press and a release that are a click, not a drag that orbits. A finger is less steady than a
    mouse, and a second pointer made it a pinch. */
export function isClick(down: { x: number; y: number }, up: { x: number; y: number }, touch: boolean, pointers: number): boolean {
  return pointers <= 1 && Math.hypot(up.x - down.x, up.y - down.y) < (touch ? 10 : 5);
}

export interface Tool {
  on: boolean;
  first: Pick | null;
}

export type ToolEvent =
  | { type: 'toggle' }
  | { type: 'pick'; pick: Pick | null }
  | { type: 'escape' }
  /** The model in the view changed: a point picked on the old one means nothing on it. */
  | { type: 'model' };

export const IDLE: Tool = { on: false, first: null };

/** idle -> one point -> done (both ends, and ready for the next pair). */
export function tool(state: Tool, event: ToolEvent): { state: Tool; done?: [Pick, Pick] } {
  if (event.type === 'toggle') return { state: { on: !state.on, first: null } };
  if (event.type === 'model') return { state: { on: state.on, first: null } };
  // Esc drops the pending point; with none, it puts the tool away.
  if (event.type === 'escape') return { state: state.first ? { on: true, first: null } : IDLE };
  if (!state.on || !event.pick) return { state };
  if (!state.first) return { state: { on: true, first: event.pick } };
  if (distance(state.first.point, event.pick.point) <= 1e-9) return { state };
  return { state: { on: true, first: null }, done: [state.first, event.pick] };
}

export interface Point2 {
  x: number;
  y: number;
}

const inside = (p: Point2, centre: Point2, halfW: number, halfH: number) => Math.abs(p.x - centre.x) < halfW && Math.abs(p.y - centre.y) < halfH;

/** Where the label's centre goes: at the middle of the line, moved off it, to the side that points
    up, far enough that it covers neither end; kept inside the view. */
export function placeLabel(a: Point2, b: Point2, size: { w: number; h: number }, view: { w: number; h: number }, clear = 10): Point2 {
  const mid = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
  const halfW = size.w / 2 + clear;
  const halfH = size.h / 2 + clear;
  const keep = (p: Point2) => ({
    x: Math.min(Math.max(p.x, size.w / 2 + 4), Math.max(size.w / 2 + 4, view.w - size.w / 2 - 4)),
    y: Math.min(Math.max(p.y, size.h / 2 + 4), Math.max(size.h / 2 + 4, view.h - size.h / 2 - 4))
  });
  const free = (p: Point2) => !inside(a, p, halfW, halfH) && !inside(b, p, halfW, halfH);
  const length = Math.hypot(b.x - a.x, b.y - a.y);
  let n = length > 0 ? { x: -(b.y - a.y) / length, y: (b.x - a.x) / length } : { x: 0, y: -1 };
  if (n.y > 0 || (n.y === 0 && n.x < 0)) n = { x: -n.x, y: -n.y };
  const reach = length + size.w + size.h + 2 * clear;
  for (let off = 0; off <= reach; off += 2) {
    for (const side of off ? [1, -1] : [1]) {
      const p = keep({ x: mid.x + n.x * off * side, y: mid.y + n.y * off * side });
      if (free(p)) return p;
    }
  }
  return keep({ x: mid.x, y: mid.y - reach });
}

/** A segment in camera space (looking down -z) cut to what is in front of the near plane. */
export function clipNear(a: THREE.Vector3, b: THREE.Vector3, near: number): [THREE.Vector3, THREE.Vector3] | null {
  const limit = -near;
  if (a.z > limit && b.z > limit) return null;
  const cut = (from: THREE.Vector3, to: THREE.Vector3) => (from.z > limit ? from.clone().lerp(to, (from.z - limit) / (from.z - to.z)) : from.clone());
  return [cut(a, b), cut(b, a)];
}

/** The reconstruction a product's file belongs to. */
export function reconstructionOf(path: string | null): string | null {
  return /(?:^|\/)reconstructions\/([^/]+)\//.exec(path ?? '')?.[1] ?? null;
}
