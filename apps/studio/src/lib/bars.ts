// Scale bars given by their two marked ends (GET /projects/{id}/bars, ADR-0051): what the service
// answers, the words the report says of a bar, and what the form sends. Every judgement is the
// service's.
import { sentence } from './marking.ts';
import { sigmaOfTyped } from './measure.ts';

export type BarUnit = 'mm' | 'cm' | 'm' | 'in' | 'ft';
export const BAR_UNITS: BarUnit[] = ['mm', 'cm', 'm', 'in', 'ft'];

export interface BarRow {
  id: string;
  name: string;
  /** As it was typed. */
  length: string;
  unit: BarUnit;
  /** One standard deviation, in `unit`; null where the person said none. */
  sigma: number | null;
  aside: boolean;
  ends: Record<'a' | 'b', { marks: number; usable: number }>;
  sized: { length_units: number; factor: number; uncertainty: number } | null;
  why: string | null;
  others: { length: number; unit: BarUnit; apart_percent: number } | null;
  disagrees: boolean;
}

export interface BarList {
  reconstruction: string | null;
  bars: BarRow[];
  state: { given: number; used: number; notes: string[] };
  error: string | null;
}

/** What `PATCH` takes; `POST` takes it without `aside`. */
export interface BarChange {
  name?: string;
  length?: string;
  unit?: BarUnit;
  sigma?: number | null;
  aside?: boolean;
}

export interface BarForm {
  name: string;
  length: string;
  unit: BarUnit;
  /** A "±" as typed. */
  tolerance: string;
}

// A "±" shown or typed is two standard deviations, as everywhere in the Studio.
const spread = (sigma: number) => String(Number((sigma * 2).toPrecision(6)));

export function barLength(bar: Pick<BarRow, 'length' | 'unit' | 'sigma'>): string {
  const said = `${bar.length} ${bar.unit}`;
  return bar.sigma === null ? said : `${said} ± ${spread(bar.sigma)} ${bar.unit}`;
}

export const endMarks = (bar: Pick<BarRow, 'ends'>): string[] =>
  (['a', 'b'] as const).map((end) => {
    const { marks, usable } = bar.ends[end];
    return `${end.toUpperCase()}: ${usable}${marks > usable ? ` of ${marks}` : ''}`;
  });

export function othersLine(bar: Pick<BarRow, 'others'>): string {
  if (!bar.others) return '';
  const { length, unit, apart_percent: apart } = bar.others;
  const by = Math.abs(apart) < 0.05 ? 'the same within 0.1%' : `${Math.abs(apart).toFixed(1)}% ${apart > 0 ? 'longer' : 'shorter'}`;
  return `${length} ${unit}, ${by}`;
}

export const barSays = (bar: Pick<BarRow, 'disagrees' | 'why'>): string[] => [
  ...(bar.disagrees ? ['Disagrees with the other bars.'] : []),
  ...(bar.why ? [sentence(bar.why.replace(/\.$/, ''))] : [])
];

export const formOf = (bar: BarRow | null): BarForm =>
  bar
    ? { name: bar.name, length: bar.length, unit: bar.unit, tolerance: bar.sigma === null ? '' : spread(bar.sigma) }
    : { name: '', length: '', unit: 'm', tolerance: '' };

export function barBody(form: BarForm): { body: BarChange & { length: string; unit: BarUnit } } | { refused: string } {
  const length = form.length.trim();
  if (!length) return { refused: 'Type the bar’s length.' };
  const typed = form.tolerance.trim();
  const sigma = typed ? sigmaOfTyped(typed) : null;
  if (sigma === undefined) return { refused: '“Good to” is a number above zero, or nothing.' };
  const name = form.name.trim();
  return { body: { ...(name ? { name } : {}), length, unit: form.unit, sigma } };
}

/** The service's notes that its statement does not say already. */
export const notesBeside = (statement: string, notes: string[]) => notes.filter((n) => !statement.includes(n));
