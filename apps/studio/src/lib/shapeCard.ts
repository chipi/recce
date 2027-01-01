// What the card and the list say of a measured shape (ADR-0054). Every figure, range and note is
// the service's; nothing is worked out or rounded finer here.
import type { Shape, ShapeKind } from './bench.ts';
import { formatMetres, formatUnits } from './measure.ts';

export interface Figure {
  figure: string;
  title: string;
  value: number | null;
  unit: string;
  plus_minus: number | null;
  range: [number, number] | null;
}
export interface Said {
  code: string;
  text: string;
}
export interface ShapeRow {
  id: string;
  /** Not told to a phone, nor are `on` and `shape`. */
  reconstruction?: string;
  /** Which frame of a pass with two its spots are in; null where it has one. */
  frame?: 'dense' | 'fused' | null;
  kind: ShapeKind;
  name: string;
  visible: boolean;
  current: boolean;
  state: 'done' | 'working' | 'refused' | 'failed';
  reason: Said | null;
  figures: Figure[];
  notes: Said[];
  covers: string | null;
  size_from: string;
  /** Given to the Studio's owner only: a phone reads figures and sentences. */
  shape?: Shape;
  created_at?: string;
}

export type NextId = 'floor' | 'size' | 'set' | 'again' | 'retry' | 'mesh';
export interface Card {
  state: ShapeRow['state'];
  main: string;
  plus: string;
  line: string;
  notes: string[];
  covers: string | null;
  next: { id: NextId; label: string }[];
  /** A volume's surface is coloured two ways, and the card says which is which. */
  two: boolean;
}

const NEXT: Record<NextId, string> = {
  floor: 'Pick three spots of floor',
  size: 'Give one real length',
  again: 'Click again',
  retry: 'Try again',
  mesh: 'Show the mesh',
  set: 'Set the size from this'
};
const next = (...ids: NextId[]) => ids.map((id) => ({ id, label: NEXT[id] }));

const UNITS: Record<string, string> = { m: 'm', m2: 'm²', m3: 'm³', u: 'units', u2: 'square units', u3: 'cubic units' };

/** A number as the service gave it, with the places its plus-or-minus has. */
function digits(value: number, plus: number | null): string {
  const places = (x: number) => {
    const [head, power] = x.toExponential().split('e');
    return Math.max(0, (head.split('.')[1]?.length ?? 0) - Number(power));
  };
  return value.toFixed(Math.min(20, plus ? places(plus) : places(value)));
}
const unit = (code: string, value: number) => (code === 'deg' ? (value === 1 ? 'degree' : 'degrees') : (UNITS[code] ?? code));

export const amount = (value: number, code: string, plus: number | null) => `${digits(value, plus)} ${unit(code, value)}`;
export const plusText = (f: Figure | undefined) => (f?.plus_minus && f.value !== null ? `± ${amount(f.plus_minus, f.unit, f.plus_minus)}` : '');

const find = (row: ShapeRow, name: string) => row.figures.find((f) => f.figure === name);
const between = (f: Figure) => `${digits(f.range![0], null)} and ${amount(f.range![1], f.unit, null)}`;
const top = (f: Figure) => f.range?.[1] ?? f.value ?? 0;

/** The larger of what stands above and what goes below, and the other. */
function volumes(row: ShapeRow) {
  const above = find(row, 'above');
  const below = find(row, 'below');
  if (!above || !below) return null;
  return top(above) >= top(below) ? { big: above, small: below, heap: true } : { big: below, small: above, heap: false };
}

const GROUND = 'the ground drawn round the edge';

function told(row: ShapeRow): { main: string; plus: string; line: string } {
  const first = row.figures[0];
  const said = (f: Figure) => amount(f.value!, f.unit, f.plus_minus);
  if (row.kind === 'volume') {
    const v = volumes(row)!;
    const [does, other] = v.heap ? [`stands above ${GROUND}`, 'goes below it'] : [`goes below ${GROUND}`, 'stands above it'];
    const main = v.big.range ? `Between ${between(v.big)}` : `About ${said(v.big)}`;
    const head = `${v.big.range ? 'That much' : said(v.big)} ${does}.`;
    const little = top(v.small) < top(v.big) / 20;
    const trace = top(v.small) > 0 && top(v.small) < top(v.big) / 1000;
    const rest = trace
      ? `Almost nothing ${other}.`
      : v.small.range
      ? little
        ? `At most ${amount(v.small.range[1], v.small.unit, null)} ${other}.`
        : `Between ${between(v.small)} ${other}.`
      : v.small.value
        ? `${said(v.small)} ${other}.`
        : `Nothing ${other}.`;
    return { main, plus: plusText(v.big), line: `${head} ${rest}` };
  }
  if (row.kind === 'area') {
    const seen = find(row, 'seen_from_above');
    const over = seen ? ` Seen from above it covers ${said(seen)}.` : '';
    return { main: `About ${said(first)}`, plus: plusText(first), line: `The surface inside your outline.${over}` };
  }
  if (row.kind === 'height') {
    const down = first.value! < 0;
    const main = amount(Math.abs(first.value!), first.unit, first.plus_minus);
    return { main, plus: plusText(first), line: down ? 'The second spot is this far below the first.' : 'The top is this far above the floor spot.' };
  }
  if (row.kind === 'angle') {
    const between = first.title.includes('between');
    return { main: said(first), plus: plusText(first), line: between ? 'How far the two surfaces turn from each other.' : 'How steep this is, measured from level.' };
  }
  if (row.kind === 'section') {
    const width = find(row, 'width')!;
    const height = find(row, 'height')!;
    return { main: `${said(width)} wide`, plus: plusText(width), line: `The cut is ${said(width)} wide and ${said(height)} high.` };
  }
  const spots = row.shape?.spots;
  const line = Array.isArray(spots) ? `Along your ${spots.length} spots, straight from one to the next.` : 'Along the path, straight from one spot to the next.';
  return { main: said(first), plus: plusText(first), line };
}

const FAILED = ['interrupted', 'cancelled', 'out_of_memory', 'stopped', 'timed_out', 'failed'];
const OF_THE_SPOTS = ['bad_shape', 'bad_points', 'not_finite', 'bad_sigma', 'too_few_spots', 'too_many_spots', 'too_close', 'in_a_line', 'outline_crosses', 'bad_band', 'bad_plane', 'no_surface', 'too_thin', 'end_off_outline', 'mostly_holes', 'not_joined', 'lies_twice', 'big_hole'];

function wayOn(code: string) {
  if (code === 'level_unknown' || code === 'floor_needed') return next('floor');
  if (FAILED.includes(code)) return next('retry');
  if (code === 'points_or_splat' || code === 'other_frame') return next('mesh');
  return OF_THE_SPOTS.includes(code) ? next('again') : [];
}

const blank = { plus: '', notes: [] as string[], covers: null, two: false };

/** A shape the service would not take: nothing was kept. */
export function refusedCard(code: string, text: string, floored = false): Card {
  const notes = floored && code === 'level_unknown' ? ['The three spots you gave were not enough to tell: pick them farther apart, or zoom in first.'] : [];
  return { ...blank, state: 'refused', main: 'No figure', line: text, notes, next: wayOn(code) };
}

export function cardOf(row: ShapeRow): Card {
  if (row.state === 'working') return { ...blank, state: 'working', main: 'Working it out', line: row.reason?.text ?? '', next: [] };
  if (row.state !== 'done' || !row.figures.length) {
    return { ...refusedCard(row.reason?.code ?? 'failed', row.reason?.text ?? ''), state: row.state, notes: row.notes.map((n) => n.text) };
  }
  const codes = row.notes.map((n) => n.code);
  const ids: NextId[] = [...(codes.includes('no_size') ? (['size'] as const) : []), ...(codes.includes('level_unknown') || codes.includes('up_not_checked') ? (['floor'] as const) : [])];
  return {
    ...told(row),
    state: 'done',
    notes: row.notes.map((n) => n.text),
    covers: row.covers,
    next: next(...ids),
    two: row.kind === 'volume'
  };
}

/** A length's "± 3 mm", in the length's own unit; '' where there is none. */
export function plusOfLength(metres: number, sigma: number | null): string {
  const main = formatMetres(metres);
  const plus = formatMetres(metres, sigma).slice(main.length + 1);
  return plus && `${plus} ${main.split(' ')[1]}`;
}

/** A distance between two spots reads as it always did, on the same card as a shape. */
export function distanceCard(m: { length_units: number; length_m: number | null; uncertainty_m: number | null }, covers: string): Card {
  const line = 'Straight from your first spot to your second.';
  if (m.length_m === null) {
    const notes = ['The model’s size is not known, so this is in its own units.'];
    return { ...blank, state: 'done', main: formatUnits(m.length_units), line, notes, next: next('size') };
  }
  const main = formatMetres(m.length_m);
  const plus = plusOfLength(m.length_m, m.uncertainty_m);
  return { ...blank, state: 'done', main, plus, line, covers: covers || null, next: next('set') };
}

const WHAT: Record<ShapeKind, string> = { path: 'Path', height: 'Height', angle: 'Steepness', area: 'Surface', volume: 'Volume', section: 'Cut' };

/** Why a row's thing is not drawn on the model in view; '' where it is, or may be. */
export function elsewhere(item: { current: boolean; reconstruction?: string }, shown: string | null): string {
  if (!item.current) return 'from an earlier pass';
  return item.reconstruction && shown && item.reconstruction !== shown ? 'on the newest model' : '';
}

/** One line of "The numbers". */
export function tableRow(row: ShapeRow): { what: string; figure: string; plus: string } {
  const v = row.kind === 'volume' && row.state === 'done' ? volumes(row) : null;
  const what = v ? (v.heap ? 'Heap' : 'Hole') : WHAT[row.kind];
  if (row.state === 'working') return { what, figure: 'Working it out', plus: '' };
  const f = v?.big ?? row.figures[0];
  if (row.state !== 'done' || !f) return { what, figure: 'No figure', plus: '' };
  if (f.range) return { what, figure: `${digits(f.range[0], null)} to ${amount(f.range[1], f.unit, null)}`, plus: '' };
  const value = row.kind === 'height' ? Math.abs(f.value!) : f.value!;
  const wide = row.kind === 'section' ? ' wide' : '';
  return { what, figure: `${amount(value, f.unit, f.plus_minus)}${wide}`, plus: plusText(f) };
}
