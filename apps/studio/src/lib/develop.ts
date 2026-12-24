// The develop panel's logic without Svelte, so it can be tested under node.
import type { CurvePoint, DevelopPreset, KelvinTint, LightGroup, Recipe } from './api.ts';

export type Rendition = 'matching' | 'look';
export type ToneKey = 'exposure' | 'contrast' | 'highlights' | 'shadows' | 'whites' | 'blacks' | 'saturation' | 'red' | 'dehaze';
type ScalarKey = ToneKey | 'temperature' | 'tint';
type Slide<K> = { key: K; label: string; min: number; max: number };

export const TONE_SLIDERS: Slide<ToneKey>[] = [
  { key: 'exposure', label: 'Exposure', min: -3, max: 3 },
  { key: 'contrast', label: 'Contrast', min: -1, max: 1 },
  { key: 'highlights', label: 'Highlights', min: -1, max: 1 },
  { key: 'shadows', label: 'Shadows', min: -1, max: 1 },
  { key: 'whites', label: 'Whites', min: -1, max: 1 },
  { key: 'blacks', label: 'Blacks', min: -1, max: 1 },
  { key: 'saturation', label: 'Saturation', min: -1, max: 1 },
  { key: 'red', label: 'Red restore', min: 0, max: 2 },
  { key: 'dehaze', label: 'Dehaze', min: 0, max: 1 }
];
/** White balance as a shift from where it is, for a photograph with no sensor data. */
export const SHIFT_SLIDERS: Slide<'temperature' | 'tint'>[] = [
  { key: 'temperature', label: 'Temperature', min: -1, max: 1 },
  { key: 'tint', label: 'Tint', min: -1, max: 1 }
];
const SCALARS: ScalarKey[] = [...SHIFT_SLIDERS, ...TONE_SLIDERS].map((s) => s.key);

export const CURVE_CHANNELS = [
  { id: 'curve', label: 'RGB', color: 'var(--text)' },
  { id: 'curve_r', label: 'Red', color: 'var(--ch-red)' },
  { id: 'curve_g', label: 'Green', color: 'var(--ch-green)' },
  { id: 'curve_b', label: 'Blue', color: 'var(--ch-blue)' }
] as const;
export type CurveKey = (typeof CURVE_CHANNELS)[number]['id'];

export const HSL_MODES = [
  { id: 'hue', label: 'Hue' },
  { id: 'saturation', label: 'Saturation' },
  { id: 'luminance', label: 'Luminance' }
] as const;
export type HslMode = (typeof HSL_MODES)[number]['id'];
export const HSL_BANDS = ['Red', 'Orange', 'Yellow', 'Green', 'Aqua', 'Blue', 'Purple', 'Magenta'] as const;

export const identityCurve = (): CurvePoint[] => [[0, 0], [1, 1]];

/** A recipe from the server with every version-3 field; a missing one is neutral. Arrays are copies. */
export function withDefaults(r: Partial<Omit<Recipe, 'recipe'>> & { recipe?: number }): Recipe {
  const list = (v: number[] | undefined, n: number) => Array.from({ length: n }, (_, i) => v?.[i] ?? 0);
  const curve = (c: CurvePoint[] | undefined): CurvePoint[] => (c && c.length >= 2 ? c.map(([x, y]) => [x, y]) : identityCurve());
  const out = {
    recipe: 3,
    wb: r.wb ? [...r.wb] : null,
    grade: list(r.grade, 9),
    curve: curve(r.curve),
    curve_r: curve(r.curve_r),
    curve_g: curve(r.curve_g),
    curve_b: curve(r.curve_b),
    hsl: { hue: list(r.hsl?.hue, 8), saturation: list(r.hsl?.saturation, 8), luminance: list(r.hsl?.luminance, 8) }
  } as Recipe;
  for (const k of SCALARS) out[k] = r[k] ?? 0;
  return out;
}

export const RANGE_NAMES = ['Shadows', 'Midtones', 'Highlights'] as const;
export const CHANNELS = [
  { label: 'Red', color: 'var(--ch-red)' },
  { label: 'Green', color: 'var(--ch-green)' },
  { label: 'Blue', color: 'var(--ch-blue)' }
] as const;

export function clamp(v: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, v));
}

export function formatValue(v: number): string {
  const s = v.toFixed(2);
  if (Number(s) === 0) return '0.00';
  return v > 0 ? `+${s}` : s;
}

export function formatSize(mb: number): string {
  if (mb >= 1000) return `${(mb / 1000).toFixed(1)} GB`;
  if (mb > 0 && mb < 1) return 'under 1 MB';
  return `${Math.round(mb)} MB`;
}

export const gradeIndex = (range: number, channel: number) => range * 3 + channel;

export const rangeChanged = (grade: number[], range: number) => grade.slice(range * 3, range * 3 + 3).some((v) => Math.abs(v) > 1e-6);

export function withGrade(r: Recipe, range: number, channel: number, value: number): Recipe {
  const grade = [...r.grade];
  grade[gradeIndex(range, channel)] = value;
  return { ...r, grade };
}

const near = (a: number, b: number) => Math.abs(a - b) < 1e-3;
const sameList = (a: number[] | null, b: number[] | null) =>
  a === null || b === null ? a === b : a.length === b.length && a.every((v, i) => near(v, b[i]));

export function sameRecipe(a: Recipe | null, b: Recipe | null): boolean {
  if (a === null || b === null) return a === b;
  const x = withDefaults(a), y = withDefaults(b);
  return (
    SCALARS.every((k) => near(x[k], y[k])) &&
    sameList(x.wb, y.wb) &&
    sameList(x.grade, y.grade) &&
    CURVE_CHANNELS.every((c) => sameList(x[c.id].flat(), y[c.id].flat())) &&
    HSL_MODES.every((m) => sameList(x.hsl[m.id], y.hsl[m.id]))
  );
}

// A look is a preset on a group: the group's white balance, and the preset's exposure on top of
// the group's (`level`). A preset carries neither.
export function applyPreset(preset: Recipe, current: Recipe, level: number): Recipe {
  const p = withDefaults(preset);
  return { ...p, wb: p.wb ?? current.wb, exposure: clamp(p.exposure + level, -3, 3) };
}

export function asPreset(r: Recipe, level: number): Recipe {
  return { ...withDefaults(r), wb: null, exposure: Math.round(clamp(r.exposure - level, -3, 3) * 1000) / 1000 };
}

export const findPreset = (presets: DevelopPreset[], ref: string) => presets.find((p) => p.id === ref || p.name === ref);

/** The preset a recipe is, or null for a custom one; `prefer` wins between two alike. */
export function matchingPreset(recipe: Recipe, presets: DevelopPreset[], level: number, prefer = ''): DevelopPreset | null {
  const is = (p: DevelopPreset) => sameRecipe(recipe, applyPreset(p.recipe, recipe, level));
  const first = findPreset(presets, prefer);
  return first && is(first) ? first : (presets.find(is) ?? null);
}

export interface Draft {
  matching: Recipe;
  look: Recipe | null;
}

/** The draft with one rendition's recipe replaced. A look comes to exist when it first differs
 * from matching, and follows the group's white balance and exposure unless it has its own balance. */
export function withRecipe(draft: Draft, which: Rendition, next: Recipe): Draft {
  if (which === 'look') return { ...draft, look: !draft.look && sameRecipe(next, draft.matching) ? null : next };
  const { matching: old, look } = draft;
  if (!look) return { matching: next, look };
  const moved = (k: 'exposure' | 'temperature' | 'tint', reach: number) => clamp(look[k] + next[k] - old[k], -reach, reach);
  return {
    matching: next,
    look: { ...look, wb: sameList(look.wb, old.wb) ? next.wb : look.wb, exposure: moved('exposure', 3), temperature: moved('temperature', 1), tint: moved('tint', 1) }
  };
}

/** The body of a save: only what differs from the group as saved. */
export function changes(saved: Draft, draft: Draft, presets: DevelopPreset[], prefer: string) {
  const out: { preset?: string; matching?: Recipe; look?: Recipe | null } = {};
  if (!sameRecipe(saved.matching, draft.matching)) out.matching = draft.matching;
  if (!sameRecipe(saved.look, draft.look)) {
    out.look = draft.look;
    const p = matchingPreset(draft.look ?? draft.matching, presets, draft.matching.exposure, prefer);
    if (p) out.preset = p.id;
  }
  return out;
}

/** The absolute white balance an imported preset carries, for the group's camera to resolve. */
export function presetLight(p: DevelopPreset): KelvinTint | null {
  const light = p.recipe.light;
  return light ? { kelvin: light[0], tint: light[1] } : null;
}

/** The exposure measured on a group, which its matching rendition starts at. */
export const measuredExposure = (g: LightGroup) => g.level?.exposure ?? 0;

// White balance in kelvin. The slider is logarithmic: a step matters more at 3000 K than at 10000 K.
export const KELVIN = { min: 2000, max: 15000, step: 50 };
export const TINT = { min: -150, max: 150, step: 1 };
export const POSITIONS = 1000;

export const kelvinToPosition = (k: number) =>
  Math.round((Math.log(clamp(k, KELVIN.min, KELVIN.max) / KELVIN.min) / Math.log(KELVIN.max / KELVIN.min)) * POSITIONS);

export function positionToKelvin(p: number): number {
  const k = KELVIN.min * (KELVIN.max / KELVIN.min) ** (p / POSITIONS);
  return clamp(Math.round(k / KELVIN.step) * KELVIN.step, KELVIN.min, KELVIN.max);
}

// Lightroom's values; its tints also tell Daylight from Flash, which share a temperature.
export const STARTING_POINTS: ({ id: string; label: string } & KelvinTint)[] = [
  { id: 'daylight', label: 'Daylight', kelvin: 5500, tint: 10 },
  { id: 'cloudy', label: 'Cloudy', kelvin: 6500, tint: 10 },
  { id: 'shade', label: 'Shade', kelvin: 7500, tint: 10 },
  { id: 'tungsten', label: 'Tungsten', kelvin: 2850, tint: 0 },
  { id: 'fluorescent', label: 'Fluorescent', kelvin: 3800, tint: 21 },
  { id: 'flash', label: 'Flash', kelvin: 5500, tint: 0 }
];

/** 'as-shot', a starting point's id, or 'custom'. */
export function startingPoint(value: KelvinTint | null, asShot: KelvinTint): string {
  if (!value) return 'custom';
  const is = (p: KelvinTint) => Math.abs(p.kelvin - value.kelvin) < 25 && Math.abs(p.tint - value.tint) < 0.5;
  return is(asShot) ? 'as-shot' : (STARTING_POINTS.find(is)?.id ?? 'custom');
}

export function formatTint(t: number): string {
  const n = Math.round(t);
  return n > 0 ? `+${n}` : String(n || 0);
}

// Tone curves.
export const MAX_POINTS = 16;
const GAP = 0.005;
const unit = (v: number) => Math.round(clamp(v, 0, 1) * 10000) / 10000;

export const isIdentity = (c: CurvePoint[]) => sameList(c.flat(), identityCurve().flat());

/** The curve with a point added, and its index; null when full or too close to another in x. */
export function addPoint(c: CurvePoint[], x: number, y: number): { points: CurvePoint[]; index: number } | null {
  const index = c.findIndex((p) => p[0] > x);
  if (c.length >= MAX_POINTS || index < 1 || x - c[index - 1][0] < GAP || c[index][0] - x < GAP) return null;
  return { points: [...c.slice(0, index), [unit(x), unit(y)], ...c.slice(index)], index };
}

/** A point cannot pass its neighbours; the two ends move only up and down. */
export function movePoint(c: CurvePoint[], i: number, x: number, y: number): CurvePoint[] {
  const end = i === 0 || i === c.length - 1;
  const nx = end ? c[i][0] : unit(clamp(x, c[i - 1][0] + GAP, c[i + 1][0] - GAP));
  return c.map((p, k) => (k === i ? [nx, unit(y)] : p));
}

export const removePoint = (c: CurvePoint[], i: number): CurvePoint[] => (i > 0 && i < c.length - 1 ? c.filter((_, k) => k !== i) : c);

/** An SVG path on a `size` square through the points, by monotone cubic (Fritsch-Carlson). */
export function curvePath(c: CurvePoint[], size: number): string {
  const d = c.slice(1).map((p, i) => (p[1] - c[i][1]) / (p[0] - c[i][0] || GAP));
  const m = c.map((_, i) => (i === 0 ? d[0] : i === c.length - 1 ? d[i - 1] : d[i - 1] * d[i] <= 0 ? 0 : (d[i - 1] + d[i]) / 2));
  d.forEach((slope, i) => {
    if (slope === 0) return void (m[i] = m[i + 1] = 0);
    const h = Math.hypot(m[i] / slope, m[i + 1] / slope);
    if (h > 3) {
      m[i] *= 3 / h;
      m[i + 1] *= 3 / h;
    }
  });
  const at = (x: number, y: number) => `${(x * size).toFixed(1)} ${((1 - y) * size).toFixed(1)}`;
  return c.slice(1).reduce((path, [x, y], i) => {
    const [x0, y0] = c[i], third = (x - x0) / 3;
    return `${path} C ${at(x0 + third, y0 + m[i] * third)}, ${at(x - third, y - m[i + 1] * third)}, ${at(x, y)}`;
  }, `M ${at(c[0][0], c[0][1])}`);
}

// What a collapsed section says about itself.
const counted = (n: number, one: string, many: string) => (n ? `${n} ${n === 1 ? one : many}` : 'neutral');

/** Exposure counts as changed against the group's level, not against zero. */
export const basicsSummary = (r: Recipe, level: number) => {
  const n = TONE_SLIDERS.filter((s) => !near(r[s.key], s.key === 'exposure' ? level : 0)).length;
  return n ? `${n} changed` : 'neutral';
};

export const curveSummary = (r: Recipe) => {
  const edited = CURVE_CHANNELS.filter((c) => !isIdentity(r[c.id])).map((c) => c.label);
  return edited.length ? `${edited.join(', ')} edited` : 'linear';
};

export const hslSummary = (r: Recipe) =>
  counted(HSL_BANDS.filter((_, i) => HSL_MODES.some((m) => !near(r.hsl[m.id][i], 0))).length, 'band changed', 'bands changed');

export const gradeSummary = (r: Recipe) => counted(RANGE_NAMES.filter((_, i) => rangeChanged(r.grade, i)).length, 'range changed', 'ranges changed');

export function withHsl(r: Recipe, mode: HslMode, band: number, value: number): Recipe {
  return { ...r, hsl: { ...r.hsl, [mode]: r.hsl[mode].map((v, i) => (i === band ? value : v)) } };
}

/** The sections that are open, from their stored form; the default when there is none to read. */
export function parseOpen(stored: string | null): string[] {
  try {
    const v: unknown = JSON.parse(stored ?? '');
    if (Array.isArray(v)) return v.filter((s): s is string => typeof s === 'string');
  } catch {
    /* nothing stored, or not ours */
  }
  return ['histogram', 'preset', 'white-balance', 'basics'];
}
