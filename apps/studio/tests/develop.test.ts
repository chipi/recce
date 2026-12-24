import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  applyPreset, asPreset, changes, formatSize, formatValue, gradeIndex, groupLevel, matchingPreset, presetsFor, rangeChanged,
  sameRecipe, withGrade, withDefaults, withHsl, identityCurve, isIdentity, addPoint, movePoint, removePoint, curvePath,
  kelvinToPosition, positionToKelvin, startingPoint, formatTint, parseOpen, basicsSummary, curveSummary, hslSummary, gradeSummary,
  STARTING_POINTS, POSITIONS
} from '../src/lib/develop.ts';
import type { DevelopPreset, Recipe } from '../src/lib/api.ts';

const recipe = (over: Partial<Recipe> = {}): Recipe => ({ ...withDefaults({}), ...over });
const preset = (id: string, over: Partial<Recipe> = {}, kind: DevelopPreset['kind'] = 'matching'): DevelopPreset =>
  ({ id, name: id.toUpperCase(), system: true, kind, recipe: recipe(over) });
const presets = [preset('neutral'), preset('lights', { red: 0.45, exposure: 0.1 }), preset('warm', { temperature: 0.3 }, 'look')];
// As the engine makes a group: the preset, the group's white balance, the preset's EV plus the level.
const group = recipe({ wb: [2, 1, 1.5], red: 0.45, exposure: 1.3 });

test('recipes are equal by their numbers, white balance and grade', () => {
  assert.ok(sameRecipe(recipe(), recipe({ exposure: 0.0001 })));
  assert.ok(!sameRecipe(recipe(), recipe({ wb: [2, 1, 1] })));
  assert.ok(!sameRecipe(recipe(), withGrade(recipe(), 2, 1, 0.1)));
  assert.ok(sameRecipe(null, null));
  assert.ok(!sameRecipe(recipe(), null));
});

test('a preset keeps the group white balance and level', () => {
  const level = groupLevel(presets, 'lights', group);
  assert.ok(Math.abs(level - 1.2) < 1e-9);
  const neutral = applyPreset(presets[0].recipe, group, level);
  assert.deepEqual(neutral.wb, [2, 1, 1.5]);
  assert.equal(neutral.exposure, level);
  assert.equal(neutral.red, 0);
  assert.equal(matchingPreset(neutral, presets, level)?.id, 'neutral');
  assert.equal(matchingPreset(group, presets, level, 'LIGHTS')?.id, 'lights');
  assert.equal(matchingPreset({ ...group, contrast: 0.2 }, presets, level), null);
  assert.equal(applyPreset(presets[1].recipe, group, 2.95).exposure, 3);
});

test('saving a preset leaves out what was measured on the group', () => {
  const p = asPreset(group, 1.2);
  assert.equal(p.wb, null);
  assert.equal(p.exposure, 0.1);
});

test('look presets are offered for the look only', () => {
  assert.deepEqual(presetsFor(presets, 'matching').map((p) => p.id), ['neutral', 'lights']);
  assert.equal(presetsFor(presets, 'look').length, 3);
});

test('a save carries only what changed, and names the preset it matches', () => {
  const saved = { matching: group, look: recipe({ contrast: 0.2 }) };
  assert.deepEqual(changes(saved, saved, presets, 1.2, 'lights'), {});
  assert.deepEqual(changes(saved, { ...saved, look: null }, presets, 1.2, 'lights'), { look: null });
  const neutral = applyPreset(presets[0].recipe, group, 1.2);
  assert.deepEqual(changes(saved, { ...saved, matching: neutral }, presets, 1.2, 'lights'), { preset: 'neutral', matching: neutral });
  const custom = { ...group, dehaze: 0.5 };
  assert.deepEqual(changes(saved, { ...saved, matching: custom }, presets, 1.2, 'lights'), { matching: custom });
});

test('the grade holds three ranges of three channels', () => {
  assert.equal(gradeIndex(1, 2), 5);
  const r = withGrade(recipe(), 1, 2, -0.4);
  assert.equal(r.grade[5], -0.4);
  assert.deepEqual([0, 1, 2].map((i) => rangeChanged(r.grade, i)), [false, true, false]);
});

test('values and sizes read in words', () => {
  assert.equal(formatValue(0.25), '+0.25');
  assert.equal(formatValue(-1), '-1.00');
  assert.equal(formatValue(-0.001), '0.00');
  assert.equal(formatSize(58_200), '58.2 GB');
  assert.equal(formatSize(0.3), 'under 1 MB');
  assert.equal(formatSize(0), '0 MB');
});

test('a version-1 recipe reads as version 2 with neutral values', () => {
  const old = { recipe: 1, wb: [2, 1, 1.5] as [number, number, number], exposure: 1, temperature: 0, tint: 0, contrast: 0, saturation: 0, red: 0.45, dehaze: 0, grade: Array(9).fill(0) };
  const r = withDefaults(old);
  assert.equal(r.recipe, 2);
  assert.deepEqual([r.highlights, r.shadows, r.whites, r.blacks], [0, 0, 0, 0]);
  for (const c of [r.curve, r.curve_r, r.curve_g, r.curve_b]) assert.deepEqual(c, identityCurve());
  assert.deepEqual(r.hsl, { hue: Array(8).fill(0), saturation: Array(8).fill(0), luminance: Array(8).fill(0) });
  assert.ok(sameRecipe(old as unknown as Recipe, r));
  r.curve[0][1] = 0.5;
  assert.equal(withDefaults(old).curve[0][1], 0);
});

test('the version-2 fields count in equality and survive a preset', () => {
  assert.ok(!sameRecipe(recipe(), recipe({ blacks: 0.1 })));
  assert.ok(!sameRecipe(recipe(), recipe({ curve_g: [[0, 0.1], [1, 1]] })));
  assert.ok(!sameRecipe(recipe(), withHsl(recipe(), 'luminance', 7, -0.2)));
  const bent = withHsl(recipe({ curve: [[0, 0], [0.5, 0.6], [1, 1]], whites: 0.2 }), 'hue', 1, 0.3);
  const applied = applyPreset(bent, group, 0);
  assert.deepEqual([applied.whites, applied.curve.length, applied.hsl.hue[1], applied.wb], [0.2, 3, 0.3, group.wb]);
  applied.curve[1][1] = 0.9;
  assert.equal(bent.curve[1][1], 0.6);
});

test('curve points are added, moved between their neighbours, and removed', () => {
  const added = addPoint(identityCurve(), 0.5, 0.7)!;
  assert.deepEqual([added.index, added.points], [1, [[0, 0], [0.5, 0.7], [1, 1]]]);
  assert.equal(addPoint(added.points, 0.501, 0.2), null);
  const full = Array.from({ length: 16 }, (_, i): [number, number] => [i / 15, i / 15]);
  assert.equal(addPoint(full, 0.03, 0.5), null);
  assert.deepEqual(movePoint(added.points, 1, 2, -1)[1], [0.995, 0]);
  assert.deepEqual(movePoint(added.points, 0, 0.4, 0.2)[0], [0, 0.2]);
  assert.deepEqual(movePoint(added.points, 2, 0.4, 0.8)[2], [1, 0.8]);
  assert.deepEqual(removePoint(added.points, 1), identityCurve());
  assert.equal(removePoint(added.points, 0), added.points);
  assert.equal(removePoint(added.points, 2), added.points);
  assert.ok(isIdentity(identityCurve()) && !isIdentity(added.points));
});

test('the drawn curve passes through its points and never overshoots', () => {
  const path = curvePath([[0, 0], [0.2, 0.9], [0.8, 0.9], [1, 1]], 100);
  assert.ok(path.startsWith('M 0.0 100.0 C'));
  assert.ok(path.includes('20.0 10.0') && path.endsWith('100.0 0.0'));
  const ys = [...path.matchAll(/-?[\d.]+ (-?[\d.]+)/g)].map((m) => Number(m[1]));
  assert.ok(Math.min(...ys) >= 0 && Math.max(...ys) <= 100);
});

test('the temperature slider is logarithmic and steps by 50 K', () => {
  assert.equal(kelvinToPosition(2000), 0);
  assert.equal(kelvinToPosition(15000), POSITIONS);
  assert.equal(positionToKelvin(0), 2000);
  assert.equal(positionToKelvin(POSITIONS), 15000);
  assert.equal(positionToKelvin(POSITIONS / 2), 5500);
  for (const k of [2850, 5500, 9000]) assert.ok(Math.abs(positionToKelvin(kelvinToPosition(k)) - k) <= 50);
});

test('the starting point is named when the values are one', () => {
  const asShot = { kelvin: 5200, tint: 4 };
  assert.equal(startingPoint(asShot, asShot), 'as-shot');
  for (const p of STARTING_POINTS) assert.equal(startingPoint(p, asShot), p.id);
  assert.equal(startingPoint({ kelvin: 5600, tint: 8 }, asShot), 'custom');
  assert.equal(startingPoint(null, asShot), 'custom');
  assert.deepEqual([formatTint(8.2), formatTint(-3), formatTint(-0.2)], ['+8', '-3', '0']);
});

test('a collapsed section says what is changed', () => {
  const r = recipe({ exposure: 1.2, contrast: 0.1, blacks: -0.2 });
  assert.equal(basicsSummary(r, 1.2), '2 changed');
  assert.equal(basicsSummary(recipe({ exposure: 1.2 }), 1.2), 'neutral');
  assert.equal(curveSummary(recipe()), 'linear');
  assert.equal(curveSummary(recipe({ curve: [[0, 0.1], [1, 1]], curve_b: [[0, 0], [1, 0.9]] })), 'RGB, Blue edited');
  assert.equal(hslSummary(withHsl(withHsl(recipe(), 'hue', 0, 0.1), 'saturation', 0, 0.1)), '1 band changed');
  assert.equal(hslSummary(withHsl(withHsl(recipe(), 'hue', 0, 0.1), 'saturation', 3, 0.1)), '2 bands changed');
  assert.equal(gradeSummary(withGrade(recipe(), 0, 0, 0.2)), '1 range changed');
});

test('the open sections are restored, with a default', () => {
  assert.deepEqual(parseOpen(null), ['histogram', 'preset', 'white-balance', 'basics']);
  assert.deepEqual(parseOpen('nonsense'), ['histogram', 'preset', 'white-balance', 'basics']);
  assert.deepEqual(parseOpen('[]'), []);
  assert.deepEqual(parseOpen('["hsl",3]'), ['hsl']);
});
