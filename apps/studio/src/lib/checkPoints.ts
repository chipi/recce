// Surveyed check points and the error at them (GET /projects/{id}/check-points, ADR-0048): the
// words the report says of the service's figures. The figure shown is the error at each point from
// a fit that left that point out; the error left over at the points a fit used is not shown.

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
  size: { state: 'compared' | 'no-size' | 'unit-unknown' | 'no-fit'; percent: number | null };
}

export interface CheckPoints {
  given: { unit: Unit; points: number; observations: number; given_at: string | null; error: string | null } | null;
  reconstruction: string | null;
  result: CheckResult | null;
  /** The line the datasheet carries in place of "No accuracy check". */
  limit: string | null;
}

export const NOT_USED = 'These points only check the model: they do not size, move or turn it.';

/** Two figures, never in powers of ten. */
export function two(value: number): string {
  if (!(Math.abs(value) >= 1e-6)) return '0';
  const near = Number(value.toPrecision(2));
  return near.toLocaleString('en-US', { useGrouping: false, maximumSignificantDigits: 2 });
}

export const length = (value: number, unit: Unit) => `${two(value)} ${unit === 'unknown' ? 'units of the points' : unit}`;

const counted = (n: number, what: string) => `${n} ${what}${n === 1 ? '' : 's'}`;

export function countLine(r: CheckResult): string {
  if (r.points_usable === null) return `${counted(r.points_given, 'point')} given.`;
  const unused = r.points_given - r.points_usable;
  return `${counted(r.points_given, 'point')} given, ${r.points_usable} used${unused ? `; ${unused} could not be used` : ''}.`;
}

export function errorLine(r: CheckResult, unit: Unit): string {
  if (r.state === 'figure' && r.error) {
    const at = r.error.points === 1 ? 'At 1 point' : `At each of ${r.error.points} points`;
    return `${at}, from a fit that left that point out: ${length(r.error.median, unit)} typical (median), ${length(r.error.max, unit)} largest.`;
  }
  if (r.points_usable === 3 && r.state === 'fit') return '3 points fit the model to the survey. There is no figure independent of that fit: it needs 4 usable points.';
  if (r.points_usable !== null && r.points_usable < 3) return 'Fewer than 3 usable points: nothing can be said of the model.';
  return `No figure: ${r.why}.`;
}

export function sizeLine(r: CheckResult): string {
  const { state, percent } = r.size;
  if (state === 'no-size') return 'The model has no size. The comparison sized it for this check only; the model itself still has no size.';
  if (state === 'unit-unknown') return "The unit of the points is not given, so the model's size is not compared with theirs.";
  if (state !== 'compared' || percent === null) return '';
  if (Math.abs(percent) < 0.05) return "The model's size and the points' agree within 0.05%.";
  return `The model is ${two(Math.abs(percent))}% ${percent > 0 ? 'larger' : 'smaller'} than the points say.`;
}

/** The labels of the points that stand far out. None is dropped from the figures. */
export function farOut(r: CheckResult): Set<string> {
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

/** What a row says beside its error. */
export function rowNote(row: CheckRow, far: Set<string>): string {
  if (far.has(row.label)) return 'far from the rest';
  if (row.why) return row.why;
  return row.error === null ? 'no independent figure' : '';
}
