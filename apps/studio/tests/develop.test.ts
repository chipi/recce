import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  applyPreset, asPreset, changes, formatSize, formatValue, gradeIndex, groupLevel, matchingPreset, presetsFor, rangeChanged,
  sameRecipe, withGrade
} from '../src/lib/develop.ts';
import type { DevelopPreset, Recipe } from '../src/lib/api.ts';

const recipe = (over: Partial<Recipe> = {}): Recipe => ({
  recipe: 1, wb: null, exposure: 0, temperature: 0, tint: 0, contrast: 0, saturation: 0, red: 0, dehaze: 0,
  grade: Array(9).fill(0), ...over
});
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
