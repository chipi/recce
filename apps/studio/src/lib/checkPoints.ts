// Surveyed points, control and check, and the error at them (GET /projects/{id}/check-points,
// ADR-0048, ADR-0049): the words the report says of the service's figures. A figure is the error
// at points a fit did not use; the error left over at the points a fit used is not shown. Where the
// points place the model, the service words the first line itself, as the datasheet carries it.

import type { Lengths } from './size.ts';

export type Unit = 'm' | 'mm' | 'ft' | 'unknown';
export const UNITS: { value: Unit; label: string }[] = [
  { value: 'm', label: 'Metres' },
  { value: 'mm', label: 'Millimetres' },
  { value: 'ft', label: 'Feet' },
  { value: 'unknown', label: 'Unknown' }
];
/** Of each file; the service refuses more. */
export const MOST_BYTES = 1 << 20;
/** A point stands far out when its error is more than this many times the median. */
export const FAR_OUT = 3;

export interface CheckRow {
  label: string;
  photographs: number | null;
  error: number | null;
  why: string | null;
  usable: boolean;
  /** Where the point is in the model, triangulated from its photographs. */
  at: [number, number, number] | null;
  /** Where the fit that left it out has the survey's position, in the model. */
  survey_at: [number, number, number] | null;
  /** How far the point falls from where it was seen, in pixels of its photographs. */
  pixels: number | null;
  /** Set where the points place the model. */
  role?: Role | null;
  far?: boolean;
}

export type Role = 'control' | 'check' | 'aside';
export const ROLES: { value: Role; label: string }[] = [
  { value: 'control', label: 'Control' },
  { value: 'check', label: 'Check' },
  { value: 'aside', label: 'Set aside' }
];

export interface Placement {
  state: 'off' | 'placed' | 'size-only' | 'not-placed';
  why: string | null;
  checked: boolean;
  controls: { given: number; used: number };
  checks: { given: number; used: number };
  aside: string[];
  /** The survey's up in the model's frame; null where the points give none. */
  up: [number, number, number] | null;
  /** survey = origin + scale * rotation * model + translation; the Studio's owner alone has it. */
  fit: { scale: number; rotation: number[][] | null; translation: number[] | null } | null;
  origin: number[] | null;
  chosen: 'default' | 'person';
  moved: Record<string, Role>;
  changed: string[];
  /** Which products the placement covers, in a pass with two frames. */
  covers?: string;
  /** The report's first line, where the points place the model. */
  line: string | null;
  notes: string[];
}

export interface CheckResult {
  state: 'figure' | 'fit' | 'none';
  why: string | null;
  points_given: number;
  points_usable: number | null;
  error: { median: number; max: number; points: number } | null;
  points: CheckRow[];
  left_out: { total: number; first: { photo: string; label: string; why: string }[] };
  ambiguous_names: string[];
  unknown_labels: string[];
  size: { state: 'compared' | 'no-size' | 'unit-unknown' | 'no-fit'; percent: number | null; words: string };
  /** Set where the model does not fit the survey, which is not the lack of points. */
  misfit: { rms: number; share: number; words: string } | null;
  near_line: string | null;
}

export interface CheckPoints {
  given: { unit: Unit; points: number; observations: number; given_at: string | null; error: string | null } | null;
  reconstruction: string | null;
  result: CheckResult | null;
  /** The line the datasheet carries in place of "No accuracy check". */
  limit: string | null;
  /** Each point's role; where the model is not placed, what placing it would use. */
  roles: Record<string, Role>;
  placement: Placement | null;
  /** The lengths between the check points of a placed model (ADR-0052). */
  lengths?: Lengths | null;
}

export const NOT_USED = 'These points only check the model: they do not size, move or turn it.';
export const PLACE_SAID =
  'Places the model: most points give it its size, up and place. From 11 points, about a third are held back to check it.';
export const CONSEQUENCES = [
  'Downloaded files keep the model\'s own frame, not the survey\'s; an exported model carries placement.json beside them.',
  'The plan, the rough surface and the advice keep the pass\'s own vertical.',
  'A figure at check points says nothing of places far from them.'
];

/** Whether the points place the model, whatever came of it. */
export const placing = (found: Pick<CheckPoints, 'placement'> | null | undefined) => !!found?.placement && found.placement.state !== 'off';

/** The change that holds no point back: every check point becomes a control point. */
export function holdNone(roles: Record<string, Role>): Record<string, Role> {
  return Object.fromEntries(Object.entries(roles).filter(([, role]) => role === 'check').map(([label]) => [label, 'control' as const]));
}

/** Two figures, never in powers of ten. */
export function two(value: number): string {
  if (!(Math.abs(value) >= 1e-6)) return '0';
  const near = Number(value.toPrecision(2));
  return near.toLocaleString('en-US', { useGrouping: false, maximumSignificantDigits: 2 });
}

export const length = (value: number, unit: Unit) => `${two(value)} ${unit === 'unknown' ? 'units of the points' : unit}`;

/** A length as the report's lines of a placed model say it: metres become mm, cm or m. */
export function near(value: number, unit: Unit): string {
  if (unit === 'unknown' || unit === 'ft') return length(value, unit);
  const metres = unit === 'mm' ? value / 1000 : value;
  if (metres < 0.1) return `${two(metres * 1000)} mm`;
  return metres < 1 ? `${two(metres * 100)} cm` : `${two(metres)} m`;
}

const counted = (n: number, what: string) => `${n} ${what}${n === 1 ? '' : 's'}`;

export function countLine(r: CheckResult): string {
  if (r.points_usable === null) return `${counted(r.points_given, 'point')} given.`;
  const unused = r.points_given - r.points_usable;
  return `${counted(r.points_given, 'point')} given, ${r.points_usable} used${unused ? `; ${unused} could not be used` : ''}.`;
}

export function errorLine(r: CheckResult, unit: Unit): string {
  if (r.misfit) return r.misfit.words;
  if (r.state === 'figure' && r.error) {
    const at = r.error.points === 1 ? 'At 1 point' : `At each of ${r.error.points} points`;
    return `${at}, from a fit that left that point out: ${length(r.error.median, unit)} typical (median), ${length(r.error.max, unit)} largest.`;
  }
  if (r.points_usable === 3 && r.state === 'fit') return '3 points fit the model to the survey. There is no figure independent of that fit: it needs 4 usable points.';
  if (r.points_usable !== null && r.points_usable < 3) return 'Fewer than 3 usable points: nothing can be said of the model.';
  return `No figure: ${r.why}.`;
}

/** The labels of the points that stand far out. None is dropped from the figures. */
export function farOut(r: CheckResult): Set<string> {
  // A placed model's service judges each point against its own role.
  if (r.points.some((p) => p.far !== undefined)) return new Set(r.points.filter((p) => p.far).map((p) => p.label));
  const limit = r.error ? Math.max(FAR_OUT * r.error.median, 1e-6) : Infinity;
  return new Set(r.points.filter((p) => p.error !== null && p.error > limit).map((p) => p.label));
}

export function farOutLine(r: CheckResult): string {
  const far = sorted(r.points).filter((p) => farOut(r).has(p.label));
  if (!far.length) return '';
  const names = far.map((p) => p.label).join(', ');
  return `${far.length === 1 ? 'Stands' : 'Stand'} far from the rest (more than ${FAR_OUT === 3 ? 'three' : FAR_OUT} times the median): ${names}. The figures above include ${far.length === 1 ? 'it' : 'them'}.`;
}

/** The largest error first; points without one after them, by label. */
export function sorted(rows: CheckRow[]): CheckRow[] {
  const by = (a: CheckRow, b: CheckRow) => a.label.localeCompare(b.label, 'en', { numeric: true });
  return [...rows].sort((a, b) => (b.error ?? -1) - (a.error ?? -1) || by(a, b));
}

/** Rows by label: a role changed by hand does not move its row from under the hand. */
export function byLabel(rows: CheckRow[]): CheckRow[] {
  return [...rows].sort((a, b) => a.label.localeCompare(b.label, 'en', { numeric: true }));
}

/** What a row says beside its error. */
export function rowNote(row: CheckRow, far: Set<string>): string {
  if (far.has(row.label)) return row.role ? 'stands out' : 'far from the rest';
  if (row.why) return row.why;
  if (row.role === 'control') return 'places the model';
  if (row.role === 'aside') return 'set aside, not used';
  return row.error === null ? 'no independent figure' : '';
}
