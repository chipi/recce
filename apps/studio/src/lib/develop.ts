// The develop panel's logic without Svelte, so it can be tested under node.
import type { DevelopPreset, Recipe } from './api.ts';

export type Rendition = 'matching' | 'look';
export type ToneKey = 'temperature' | 'tint' | 'exposure' | 'contrast' | 'saturation' | 'red' | 'dehaze';

export const TONE_SLIDERS: { key: ToneKey; label: string; min: number; max: number }[] = [
  { key: 'temperature', label: 'Temperature', min: -1, max: 1 },
  { key: 'tint', label: 'Tint', min: -1, max: 1 },
  { key: 'exposure', label: 'Exposure', min: -3, max: 3 },
  { key: 'contrast', label: 'Contrast', min: -1, max: 1 },
  { key: 'saturation', label: 'Saturation', min: -1, max: 1 },
  { key: 'red', label: 'Red restore', min: 0, max: 2 },
  { key: 'dehaze', label: 'Dehaze', min: 0, max: 1 }
];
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
  return TONE_SLIDERS.every((s) => near(a[s.key], b[s.key])) && sameList(a.wb, b.wb) && sameList(a.grade, b.grade);
}

// A group's recipe is a preset plus what was measured on the group: its white balance, and the
// exposure (`level`) that brings it to middle grey. A preset carries neither.
export function applyPreset(preset: Recipe, current: Recipe, level: number): Recipe {
  return { ...preset, grade: [...preset.grade], wb: preset.wb ?? current.wb, exposure: clamp(preset.exposure + level, -3, 3) };
}

export function asPreset(r: Recipe, level: number): Recipe {
  return { ...r, grade: [...r.grade], wb: null, exposure: Math.round(clamp(r.exposure - level, -3, 3) * 1000) / 1000 };
}

export const findPreset = (presets: DevelopPreset[], ref: string) => presets.find((p) => p.id === ref || p.name === ref);

export function groupLevel(presets: DevelopPreset[], ref: string, matching: Recipe): number {
  return matching.exposure - (findPreset(presets, ref)?.recipe.exposure ?? 0);
}

/** The preset a recipe is, or null for a custom one; `prefer` wins between two alike. */
export function matchingPreset(recipe: Recipe, presets: DevelopPreset[], level: number, prefer = ''): DevelopPreset | null {
  const is = (p: DevelopPreset) => sameRecipe(recipe, applyPreset(p.recipe, recipe, level));
  const first = findPreset(presets, prefer);
  return first && is(first) ? first : (presets.find(is) ?? null);
}

export const presetsFor = (presets: DevelopPreset[], rendition: Rendition) =>
  rendition === 'look' ? presets : presets.filter((p) => p.kind === 'matching');

export interface Draft {
  matching: Recipe;
  look: Recipe | null;
}

/** The body of a save: only what differs from the group as saved. */
export function changes(saved: Draft, draft: Draft, presets: DevelopPreset[], level: number, prefer: string) {
  const out: { preset?: string; matching?: Recipe; look?: Recipe | null } = {};
  if (!sameRecipe(saved.matching, draft.matching)) {
    out.matching = draft.matching;
    const p = matchingPreset(draft.matching, presetsFor(presets, 'matching'), level, prefer);
    if (p) out.preset = p.id;
  }
  if (!sameRecipe(saved.look, draft.look)) out.look = draft.look;
  return out;
}
