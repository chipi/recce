// "Can I trust a length on this model?" (ADR-0052): which answer a model has, in plain words, and
// what is drawn on it. Every figure is the service's; nothing is judged here but which to show.
// The first level says nothing in a surveyor's words: those stay with the tables.
import { two, type CheckPoints, type CheckRow, type Unit } from './checkPoints.ts';
import type { Reference, Scale } from './measure.ts';

export type V3 = [number, number, number];

export interface TestedRow {
  from: string;
  to: string;
  /** In the unit of the points; `difference` is model less survey. */
  model: number;
  survey: number;
  difference: number;
  a: V3 | null;
  b: V3 | null;
}

export type Lengths =
  | {
      count: number;
      worst: number;
      rows: TestedRow[];
      without: Record<string, { count: number; worst: number | null }>;
      withheld?: undefined;
    }
  | { withheld: string; rows?: undefined };

export type Tested = Extract<Lengths, { count: number }>;
export const tested = (found: Lengths | null | undefined): Tested | null => (found && found.rows ? (found as Tested) : null);

/** A length a person gave, from a bar or typed (GET /projects/{id}/known-lengths), in metres. */
export interface Known {
  kind: 'bar' | 'length';
  name: string | null;
  said: string;
  given_m: number;
  model_m: number | null;
  others_m: number | null;
  disagrees: boolean;
  a: V3;
  b: V3;
}

export interface SizeInput {
  checked: CheckPoints | null;
  sized: Scale | null;
  /** Null where this role is not given them (a phone). */
  known: Known[] | null;
  /** The typed lengths a phone may read. */
  references: Reference[];
  owner: boolean;
  /** An earlier pass is only read. */
  readOnly: boolean;
  /** Why the points or the lengths did not load: said on the card, for the tables are folded. */
  failed?: string;
}

export type Tone = 'good' | 'plain' | 'warn';
export type Drawing =
  | { kind: 'tape'; a: V3; b: V3; label: string; tone: Tone }
  | { kind: 'unknown' }
  | { kind: 'ring'; at: V3 }
  | null;

export interface Card {
  state: 'tested' | 'one-spot' | 'lined-up' | 'sized' | 'compared' | 'own' | 'none' | 'no-length' | 'unseen';
  headline: string;
  line: string;
  tone: Tone;
  main: { id: 'another' | 'choose' | 'second' | 'tell'; label: string } | null;
  draw: Drawing;
  /** How many lengths "Try another length" steps through. */
  steps: number;
  amber: { text: string; action: 'spots' | 'numbers' } | null;
}

const cap = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);
const metres = (value: number, unit: Unit) => (unit === 'mm' ? value / 1000 : value);
const metric = (unit: Unit) => unit === 'm' || unit === 'mm';

/** A length as a person reads it. */
export function lengthText(value: number, unit: Unit, places = 2): string {
  if (unit === 'unknown') return `${two(value)} units of the points`;
  const v = metres(value, unit);
  return `${v.toFixed(Math.abs(v) < 1 ? 3 : places)} ${unit === 'ft' ? 'ft' : 'm'}`;
}

/** How far apart, rounded to the nearest of what is shown, so never smaller by more than half of
    it. A tested length speaks in centimetres; a length compared with a bar in millimetres. */
export function distance(value: number, unit: Unit, kind: 'tested' | 'bar' = 'tested'): string {
  const v = Math.abs(metres(value, unit));
  if (unit === 'unknown') return `${two(v)} units of the points`;
  if (unit === 'ft') return v < 0.01 ? 'less than 0.01 ft' : `${two(v)} ft`;
  if (v >= 1) return `${v.toFixed(1)} m`;
  if (kind === 'bar' && v < 0.01) return v < 0.001 ? 'less than 1 mm' : `${Math.round(v * 1000)} mm`;
  return v < 0.01 ? 'less than 1 cm' : `${Math.round(v * 100)} cm`;
}
export const off = (value: number, unit: Unit, kind: 'tested' | 'bar' = 'tested') => `${distance(value, unit, kind)} off`;

const many = (n: number, what: string) => `${n} ${what}${n === 1 ? '' : 's'}`;
const unitOf = (input: SizeInput): Unit => input.checked?.given?.unit ?? 'unknown';
/** A name the Studio gave a bar by itself is no name. */
const named = (name: string | null) => (name && !/^Bar \d+$/.test(name) ? name : null);
const theBar = (k: Known) => (k.kind === 'length' ? 'The length you typed' : named(k.name) ? `Your bar ${k.name}` : `Your ${k.name ?? 'scale bar'}`);
const at = <T>(list: T[], index: number) => list[((index % list.length) + list.length) % list.length];

const OWN: Record<string, string> = {
  metric: 'exact camera positions',
  'metric-from-priors': "the phone's own tracking",
  'from-markers': 'the printed sheet'
};
const ownSource = (sized: Scale) => (sized.gps ? "the GPS in the photographs' files" : OWN[sized.state]);

/** The surveyed spots that do not fit the rest: first those whose leaving brings the worst tested
 * length down most, then the furthest. */
export function spots(checked: SizeInput['checked']): CheckRow[] {
  const found = tested(checked?.lengths);
  const eased = (p: CheckRow) => {
    const without = found?.without?.[p.label]?.worst;
    return found && without !== null && without !== undefined ? Math.max(0, found.worst - without) : 0;
  };
  return (checked?.result?.points ?? [])
    .filter((p) => p.far && p.at && p.error !== null)
    .sort((a, b) => eased(b) - eased(a) || b.error! - a.error!);
}

function amber(input: SizeInput, state: Card['state']): Card['amber'] {
  const placement = input.checked?.placement;
  if (placement?.state === 'size-only' && placement.why === 'mirror') {
    return { text: 'The surveyed points fit this model only as a mirror image. Check the order of the columns.', action: 'numbers' };
  }
  const far = spots(input.checked).length;
  if (far) return { text: `${far} surveyed ${far === 1 ? 'spot does' : 'spots do'} not fit the rest.`, action: 'spots' };
  if (input.checked?.result?.misfit) return { text: 'The surveyed points do not fit this model.', action: 'numbers' };
  const size = input.checked?.result?.size;
  if (size?.state === 'compared' && Math.abs(size.percent ?? 0) > 20) {
    return { text: "The surveyed points and the model's own size are far apart. Check their unit.", action: 'numbers' };
  }
  const out = (input.sized?.bars as { disagreeing?: string[] } | null | undefined)?.disagreeing ?? [];
  if (out.length && state !== 'compared') {
    return { text: `${out.length === 1 ? `Your bar ${out[0]} does` : `${out.length} of your bars do`} not fit the rest.`, action: 'numbers' };
  }
  const bars = input.sized?.bars as { given?: number; used?: number; aside?: number } | null | undefined;
  const waiting = (bars?.given ?? 0) - (bars?.used ?? 0) - (bars?.aside ?? 0);
  // Only where others are used: with none, the card itself says what the first bar lacks.
  if (waiting > 0 && bars?.used) return { text: `${waiting} of your bars cannot be used yet.`, action: 'numbers' };
  return null;
}

type Said = Pick<Card, 'state' | 'headline' | 'line'> & Partial<Pick<Card, 'tone' | 'main' | 'draw' | 'steps'>>;

const MAIN = {
  another: 'Try another length',
  choose: 'Choose test points',
  second: 'Test it with a second length',
  tell: 'Tell it one length'
} as const;
const main = (id: keyof typeof MAIN): Card['main'] => ({ id, label: MAIN[id] });

function tape(a: V3 | null, b: V3 | null, label: string, tone: Tone): Drawing {
  return a && b ? { kind: 'tape', a, b, label, tone } : null;
}

/** What a person left out is said wherever the points speak. */
function byPoints(input: SizeInput, index: number): Said | null {
  const found = fromPoints(input, index);
  const left = input.checked?.placement?.aside.length ?? 0;
  if (!found || !left) return found;
  return { ...found, line: `${found.line} ${many(left, 'surveyed spot')} ${left === 1 ? 'is' : 'are'} left out by you.`.trim() };
}

// A length within this share of itself is drawn in the colour of what fits.
const FITS = 0.01;

function fromPoints(input: SizeInput, index: number): Said | null {
  const { checked } = input;
  const placement = checked?.placement;
  if (!checked || !placement || (placement.state !== 'placed' && placement.state !== 'size-only')) return null;
  const unit = unitOf(input);
  const found = checked.lengths;
  if (found?.withheld) return { state: 'unseen', headline: 'How far off it is cannot be shown.', line: `${cap(found.withheld)}.` };
  const lengths = tested(found);
  if (lengths && lengths.rows.length) {
    const r = at(lengths.rows, index);
    const worst = off(lengths.worst, unit);
    const tested = lengths.count === 1 ? 'This is the only length tested like this.' : `Between ${many(placement.checks.used, 'surveyed spot')}, ${lengths.count} lengths were tested; the worst was ${worst}.`;
    // A length does not see an error across it, nor one that its two ends share.
    const spot = Math.max(0, ...(checked.result?.points ?? []).filter((p) => p.role === 'check' && p.error !== null).map((p) => p.error!));
    const farthest = spot > lengths.worst && off(spot, unit) !== worst ? ` The farthest spot is ${distance(spot, unit)} from where the surveyor put it.` : '';
    const tone: Tone = Math.abs(r.difference) <= FITS * Math.abs(r.survey) ? 'good' : 'plain';
    return {
      state: 'tested',
      headline: `${cap(off(r.difference, unit))}.`,
      line: `The model says ${lengthText(r.model, unit)}. Measured on site: ${lengthText(r.survey, unit)}. ${tested}${farthest}`,
      tone,
      main: lengths.rows.length > 1 ? main('another') : null,
      draw: placement.covers ? null : tape(r.a, r.b, lengthText(r.model, unit), tone),
      steps: lengths.rows.length
    };
  }
  const n = placement.controls.used;
  if (placement.state === 'size-only') {
    return { state: 'lined-up', headline: `Sized by ${many(n, 'surveyed point')}. No surveyed spot has tested it.`, line: 'They give the model its size, and no place or way up.', main: main('choose') };
  }
  if (placement.checks.used === 1) {
    const one = checked.result?.points.find((p) => p.role === 'check' && p.error !== null);
    if (one) {
      return {
        state: 'one-spot',
        headline: `One tested spot is ${distance(one.error!, unit)} from where the surveyor put it.`,
        line: 'Testing a length takes two such spots.',
        main: main('choose')
      };
    }
  }
  if (placement.checks.used >= 2) {
    return { state: 'no-length', headline: 'No tested length can be drawn on this surface.', line: placement.covers ?? 'The tables below say what was tested.' };
  }
  return {
    state: 'lined-up',
    headline: `Lined up on ${many(n, 'surveyed point')}. No surveyed spot has tested it.`,
    line: 'Every usable point was used to line the model up, so none is left to test it with.',
    main: main('choose')
  };
}

/** A length of a given size on a model with its own metres: the two can be compared. */
function compared(k: Known, source: string, warn: boolean, steps: number): Said {
  const model = `The model, sized by ${source}, says ${lengthText(k.model_m!, 'm', 3)}.`;
  return {
    state: 'compared',
    headline: `${cap(off(k.model_m! - k.given_m, 'm', 'bar'))}.`,
    line: `${theBar(k)} is ${k.said}. ${model}${warn ? ' Check the length you typed.' : ''}`,
    tone: warn ? 'warn' : 'plain',
    main: steps > 1 ? main('another') : { id: 'second', label: 'Test it with a length' },
    draw: tape(k.a, k.b, k.said, warn ? 'warn' : 'plain'),
    steps
  };
}

function sizedBy(k: Known): Said {
  const what = k.kind === 'length' ? 'the length you typed' : named(k.name) ? `your bar ${k.name}` : 'your scale bar';
  return {
    state: 'sized',
    headline: `Sized by ${what}. Not tested yet.`,
    line: `You said it is ${k.said} long. Every other length follows from it.`,
    main: main('second'),
    draw: tape(k.a, k.b, k.said, 'plain'),
    steps: 1
  };
}

function againstOthers(k: Known, known: Known[], relative: number | null): Said {
  const tone = k.disagrees ? 'warn' : 'plain';
  const steps = known.length;
  // A length that fits is sized by one that does not: said, so that the figure is not laid on it.
  const bad = known.filter((other) => other !== k && other.disagrees);
  const among =
    !k.disagrees && bad.length ? ` The others include ${bad.length === 1 ? theBar(bad[0]).replace(/^Your/, 'your').replace(/^The/, 'the') : `${bad.length} lengths`}, which ${bad.length === 1 ? 'does' : 'do'} not fit.` : '';
  // Two lengths may agree by luck better than their marks can tell: no more is said than those do.
  const sure = relative === null ? 0 : 2 * relative * k.given_m;
  const apart = Math.abs(k.others_m! - k.given_m);
  const lucky = !k.disagrees && apart < sure;
  return {
    state: 'compared',
    headline: lucky ? `Your lengths agree within ${distance(sure, 'm', 'bar')}.` : `${cap(off(k.others_m! - k.given_m, 'm', 'bar'))}.`,
    line: `${theBar(k)} is ${k.said}. Sized by the ${steps === 2 ? 'other' : 'others'} it reads ${lengthText(k.others_m!, 'm', 3)}.${among}${k.disagrees ? ' Check the length you typed.' : ''}${lucky ? ' Your marks tell it no better than that.' : ''}`,
    tone,
    main: main('another'),
    draw: tape(k.a, k.b, k.said, tone),
    steps
  };
}

/** What a phone, which is not given the bars, says of a size made of a person's lengths. */
function forPhone(input: SizeInput, index: number): Said {
  const sized = input.sized!;
  const mine = input.references.filter((r) => r.reconstruction === sized.reconstruction);
  const count = sized.state === 'from-bars' ? (sized.bars?.used ?? 0) : mine.length;
  const one = mine.length ? at(mine, index) : null;
  const draw = one ? tape(one.a, one.b, one.typed ?? lengthText(one.distance_m, 'm'), 'plain') : null;
  const what = sized.state === 'from-bars' ? 'your scale bar' : 'the length you typed';
  if (count <= 1) return { state: 'sized', headline: `Sized by ${what}. Not tested yet.`, line: 'Every other length follows from it.', draw, steps: 1 };
  const apart = sized.disagreement;
  return {
    state: 'compared',
    headline: `Sized by ${count} of your lengths.`,
    line: apart !== null ? 'They do not agree with each other. Check the lengths you typed.' : sized.agreement !== null ? `They agree within ${two(sized.agreement * 100)}%.` : '',
    tone: apart !== null ? 'warn' : 'plain',
    main: mine.length > 1 ? main('another') : null,
    draw,
    steps: Math.max(1, mine.length)
  };
}

function bySize(input: SizeInput, index: number): Said {
  const { sized, known } = input;
  if (!sized || sized.factor === null) {
    return {
      state: 'none',
      headline: 'This model does not know its size yet.',
      line: sized?.bars?.notes[0] ?? 'It looks right, but it could be a pebble or a mountain.',
      main: main('tell'),
      draw: { kind: 'unknown' }
    };
  }
  const given = sized.state === 'from-bars' || sized.state === 'from-reference';
  if (given) {
    if (!known?.length) return forPhone(input, index);
    const k = at(known, index);
    return known.length === 1 || k.others_m === null ? sizedBy(k) : againstOthers(k, known, sized.uncertainty ?? null);
  }
  if (sized.state === 'from-points') {
    // What tests them is in the points' own answer, which is not here: nothing is said of it.
    return { state: 'unseen', headline: 'Sized by surveyed points.', line: '' };
  }
  const source = ownSource(sized) ?? 'the model itself';
  const comparable = (known ?? []).filter((k) => k.model_m !== null);
  if (comparable.length) {
    const k = at(comparable, index);
    // Of several, only the length that is apart is the one to look at again.
    const apart = Math.abs(k.model_m! / k.given_m - 1) > FITS;
    return compared(k, source, sized.disagreement !== null && apart, comparable.length);
  }
  return {
    state: 'own',
    headline: `Its size comes from ${source}.`,
    line: 'No length measured by hand has been compared with it.',
    main: { id: 'second', label: 'Test it with a length' }
  };
}

export function card(input: SizeInput, index: number): Card {
  const found: Said = input.failed
    ? { state: 'unseen', headline: 'How far off it is cannot be said now.', line: `The measurements did not load: ${input.failed}` }
    : (byPoints(input, index) ?? bySize(input, index));
  const may = input.owner && !input.readOnly;
  // Another length is only looked at; the rest changes the project.
  const button = found.main && (may || found.main.id === 'another') ? found.main : null;
  return {
    tone: 'plain',
    draw: null,
    steps: 1,
    ...found,
    main: button && (button.id !== 'another' || (found.steps ?? 1) > 1) ? button : null,
    amber: amber(input, found.state)
  };
}

/** One spot that does not fit: how far it is, and what leaving it out would do. */
export function spotCard(input: SizeInput, index: number) {
  const list = spots(input.checked);
  if (!list.length) return null;
  const i = ((index % list.length) + list.length) % list.length;
  const spot = list[i];
  const unit = unitOf(input);
  const found = tested(input.checked?.lengths);
  const without = found?.without[spot.label];
  const leave = input.owner && !input.readOnly;
  const then = !found
    ? ''
    : !without
      ? 'Without it, the points no longer line the model up.'
      : without.worst === null
        ? 'Without it, no length is left to test.'
        : off(without.worst, unit) === off(found.worst, unit)
          ? `With or without it, the worst length is about ${off(found.worst, unit)}.`
          : `If you count it, the worst length is ${off(found.worst, unit)}. Without it, the worst is ${off(without.worst, unit)}.`;
  const line = `${then}${leave ? ' The report says what you leave out.' : ''}`.trim();
  return {
    label: spot.label,
    // On a surface in another frame than the points a ring would lie beside the spot.
    at: input.checked?.placement?.covers ? null : (spot.at as V3),
    index: i,
    of: list.length,
    headline: `Spot ${spot.label} (${i + 1} of ${list.length}): ${distance(spot.error!, unit)} away from where the surveyor put it.`,
    line,
    leave
  };
}
