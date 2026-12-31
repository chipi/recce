// Seeing check points (ADR-0048) and the printed scale sheet: which mark is which, the sentence
// beside a crop, and the colours and lines of the points on the model. No figure is made here that
// the service did not send, but the distance between two of its pixels.
import { farOut, FAR_OUT, length, near, two, type CheckResult, type CheckRow, type Unit } from './checkPoints.ts';

export type Px = [number, number];
export type V3 = [number, number, number];

export interface Sighting {
  run_id: string;
  photo_id: string;
  name: string;
  /** The photograph at its full size. */
  width: number;
  height: number;
  given: Px;
  model: Px | null;
  survey: Px | null;
  offset_px: number | null;
  in_front: boolean | null;
  inside: boolean;
}

export interface Sightings {
  label: string;
  reconstruction: string;
  photographs: Sighting[];
}

export type MarkKind = 'given' | 'model' | 'survey';
export const MARKS: { kind: MarkKind; name: string; shape: string; text: string }[] = [
  { kind: 'given', name: 'given', shape: 'yellow cross', text: 'where your observations file says the point is in this photograph' },
  { kind: 'model', name: 'model', shape: 'blue circle', text: 'where the model puts it: the point found from all its photographs, seen through this camera' },
  { kind: 'survey', name: 'survey', shape: 'pink square', text: 'where the surveyed position falls, by a fit that did not use this point' }
];

/** Only the marks some photograph has: fewer than four points give no survey mark. */
export function marksShown(photographs: Sighting[]) {
  return MARKS.filter((m) => photographs.some((s) => s[m.kind]));
}

/** Pixels: one decimal below ten, whole above. */
export const pixels = (value: number) => (value < 9.95 ? value.toFixed(1) : String(Math.round(value)));

export const apart = (a: Px, b: Px) => Math.hypot(a[0] - b[0], a[1] - b[1]);

/** The largest distance from given to model first: what to look at; then by name. */
export function worstFirst(photographs: Sighting[]): Sighting[] {
  return [...photographs].sort((a, b) => (b.offset_px ?? -1) - (a.offset_px ?? -1) || a.name.localeCompare(b.name, 'en', { numeric: true }));
}

export interface Region {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** The smallest and largest side of a crop, in pixels of the full-size photograph. */
export const CROP_LEAST = 240;
export const CROP_MOST = 960;

/** A square around `centre`, wide enough for `reach` pixels on every side, inside the photograph. */
export function cropAround(centre: Px, reach: number, width: number, height: number): Region {
  const side = Math.round(Math.min(CROP_MOST, Math.max(CROP_LEAST, 2.6 * reach)));
  const w = Math.min(side, width);
  const h = Math.min(side, height);
  const at = (c: number, size: number, whole: number) => Math.round(Math.min(Math.max(0, c - size / 2), whole - size));
  return { x: at(centre[0], w, width), y: at(centre[1], h, height), w, h };
}

/** Around the given pixel, wide enough to hold the model's mark where that is near. */
export function cropOf(s: Sighting): Region {
  const reach = s.model ? Math.max(Math.abs(s.model[0] - s.given[0]), Math.abs(s.model[1] - s.given[1])) : 0;
  return cropAround(s.given, reach, s.width, s.height);
}

export const holds = (r: Region, p: Px) => p[0] >= r.x && p[0] <= r.x + r.w && p[1] >= r.y && p[1] <= r.y + r.h;

const FULL = 'of the full-size photograph';

/** What is said beside a crop. `why` is the point's own reason for having no position. */
export function besideCrop(s: Sighting, region: Region | null, why: string | null): string[] {
  const out: string[] = [];
  if (s.model && s.offset_px !== null) {
    out.push(`Model is ${pixels(s.offset_px)} pixels ${FULL} from given.`);
    if (!s.inside) out.push('The model has it outside this photograph.');
    else if (region && !holds(region, s.model)) out.push('The model mark is outside this crop.');
  } else if (s.in_front === false) out.push('The model has it behind this camera: no model mark.');
  else if (s.in_front) out.push('The model has it far outside this photograph: no model mark.');
  else out.push(`No model mark: ${why ?? 'the point has no position in the model'}.`);
  if (s.survey) {
    const off = `Survey is ${pixels(apart(s.survey, s.given))} pixels from given`;
    out.push(region && !holds(region, s.survey) ? `${off}, outside this crop.` : `${off}.`);
  }
  return out;
}

export function copyLine(kind: string, copyPx: number): string {
  if (!(copyPx > 1.005)) return kind === 'developed' ? 'Cut from the developed working copy, at full size.' : 'Cut from the stored photograph, at full size.';
  return `Cut from the ${kind === 'developed' ? 'developed working copy' : 'stored photograph'}: one of its pixels is ${two(copyPx)} pixels ${FULL}.`;
}

// On the model.

export type Step = 'within' | 'above' | 'far' | 'none';

export function stepOf(row: CheckRow, r: CheckResult): Step {
  if (row.error === null || !r.error) return 'none';
  if (farOut(r).has(row.label)) return 'far';
  return row.error <= r.error.median ? 'within' : 'above';
}

/** The legend's steps, those that some drawn point has. */
export function steps(r: CheckResult, unit: Unit): { step: Step; text: string }[] {
  // A control point with no figure of its own is told by its shape alone.
  const used = new Set(r.points.filter((p) => p.at && !(p.role === 'control' && p.error === null)).map((p) => stepOf(p, r)));
  const median = r.error?.median ?? 0;
  const of = r.points.some((p) => p.role !== undefined) ? near : length;
  const said: Record<Step, string> = {
    within: `up to ${of(median, unit)} (the median)`,
    above: `${of(median, unit)} to ${of(FAR_OUT * median, unit)}`,
    far: `more than ${of(FAR_OUT * median, unit)}: far from the rest`,
    none: 'no figure independent of the fit'
  };
  return (['within', 'above', 'far', 'none'] as const).filter((s) => used.has(s)).map((step) => ({ step, text: said[step] }));
}

/** What the shapes of the drawn points mean, where some place the model. */
export function roleKey(r: CheckResult): { role: 'control' | 'check' | 'aside'; text: string }[] {
  const used = new Set(r.points.filter((p) => p.at).map((p) => p.role));
  const said = { control: 'Triangle: control point, places the model', check: 'Other shapes: check point, held back', aside: 'Dashed: set aside, not used' };
  return (['control', 'check', 'aside'] as const).filter((role) => used.has(role)).map((role) => ({ role, text: said[role] }));
}

export const drawnRows = (r: CheckResult) => r.points.filter((p): p is CheckRow & { at: V3 } => !!p.at);
export const notDrawn = (r: CheckResult) => r.points.filter((p) => !p.at).map((p) => `${p.label}: ${p.why ?? 'no position'}`);

const gap = (a: V3, b: V3) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);

/** Lines whose middle length is under this share of the points' extent are not seen; lengthened
    ones aim at twice it, and the longest stays within `LONGEST`. */
const SEEN = 0.04;
const LONGEST = 0.3;

/** How many times their length the lines from model to survey are drawn: 1, 2, 5, 10 and so on,
    one factor for all of them. */
export function stretch(rows: CheckRow[]): number {
  const at = rows.flatMap((p) => (p.at ? [p.at] : []));
  if (at.length < 2) return 1;
  const extent = Math.max(...at.flatMap((a) => at.map((b) => gap(a, b))));
  // Those that agree as far as the numbers go are nothing to lengthen.
  const lines = rows.flatMap((p) => (p.at && p.survey_at ? [gap(p.at, p.survey_at)] : [])).filter((l) => l > extent * 1e-6).sort((a, b) => a - b);
  if (!lines.length) return 1;
  const middle = lines[(lines.length - 1) >> 1];
  if (middle >= extent * SEEN) return 1;
  const wanted = Math.min((2 * SEEN * extent) / middle, (LONGEST * extent) / lines[lines.length - 1]);
  if (!(wanted >= 2)) return 1;
  const ten = 10 ** Math.floor(Math.log10(wanted));
  const lead = wanted / ten;
  return ten * (lead >= 5 ? 5 : lead >= 2 ? 2 : 1);
}

export function lineEnd(at: V3, survey: V3, factor: number): V3 {
  return [0, 1, 2].map((i) => at[i] + (survey[i] - at[i]) * factor) as V3;
}

export function lineLine(factor: number, any: boolean): string {
  if (!any) return 'No lines: there is no fit that leaves a point out.';
  const what = 'Line: from where the model has the point towards where the survey has it';
  return factor === 1 ? `${what}, at its true length.` : `${what}, drawn ${factor.toLocaleString('en-US')} times its true length.`;
}

/** Where to look from to see a point: from the cameras' side, nearer than they are. */
export function viewOf(at: V3, cameras: V3[], extent: number, from: V3): { target: V3; position: V3 } {
  let dir = from;
  let far = extent || 1;
  if (cameras.length) {
    const mean = [0, 1, 2].map((i) => cameras.reduce((sum, c) => sum + c[i], 0) / cameras.length) as V3;
    const distances = cameras.map((c) => gap(c, at)).sort((a, b) => a - b);
    far = distances[distances.length >> 1] * 0.45;
    const away = gap(mean, at);
    if (away > distances[distances.length >> 1] * 0.1) dir = mean.map((v, i) => (v - at[i]) / away) as V3;
  }
  return { target: at, position: at.map((v, i) => v + dir[i] * far) as V3 };
}

// The printed scale sheet.

export interface SheetPhoto {
  run_id: string;
  photo_id: string;
  name: string;
  width: number;
  height: number;
  corners: Px[];
  off_px: number | null;
}

export interface SheetLook {
  state: 'looked' | 'none';
  why: string | null;
  looked_in?: number;
  could_look_in?: number;
  unreadable?: number;
  sized_by_markers?: boolean;
  markers?: { id: number; why: string | null; photographs: SheetPhoto[] }[];
  lengths?: { what: string; sheet_mm: number; model_units: number }[];
}

export function cornerCrop(p: SheetPhoto): Region {
  const centre: Px = [p.corners.reduce((s, c) => s + c[0], 0) / 4, p.corners.reduce((s, c) => s + c[1], 0) / 4];
  const reach = Math.max(...p.corners.flatMap((c) => [Math.abs(c[0] - centre[0]), Math.abs(c[1] - centre[1])]));
  return cropAround(centre, reach, p.width, p.height);
}

export const cornerLine = (p: SheetPhoto) =>
  p.off_px === null ? 'No reprojection offset: the marker has no position.' : `Its farthest corner is ${pixels(p.off_px)} pixels ${FULL} from where the marker's position falls.`;

export function lengthLine(l: { what: string; sheet_mm: number; model_units: number }, sized: boolean): string {
  const name = l.what.charAt(0).toUpperCase() + l.what.slice(1);
  if (sized) {
    const mm = l.model_units * 1000;
    const percent = (mm / l.sheet_mm - 1) * 100;
    const off = Math.abs(percent) < 0.05 ? 'within 0.05%' : `${percent > 0 ? '+' : '-'}${two(Math.abs(percent))}%`;
    return `${name}: ${l.sheet_mm} mm on the sheet, ${mm.toFixed(1)} mm in the model (${off}).`;
  }
  return `${name}: ${l.sheet_mm} mm on the sheet, ${two(l.model_units)} units of the model, so one unit would be ${two(l.sheet_mm / 1000 / l.model_units)} m.`;
}

export function lookedLine(look: SheetLook): string {
  const n = look.looked_in ?? 0;
  const of = look.could_look_in ?? n;
  const part = n + (look.unreadable ?? 0) < of ? `, of ${of} that may show it` : '';
  const bad = look.unreadable ? ` ${look.unreadable} could not be read.` : '';
  return `Looked in ${n} ${n === 1 ? 'photograph' : 'photographs'}${part}.${bad}`;
}
