import { test } from 'node:test';
import assert from 'node:assert/strict';
import { chosenKind, fitMatrix, fitWords, keyAction, missingWords, offered, pairOf, productOf, tooLarge, type Alignment } from '../src/lib/compare.ts';
import type { Datasheet } from '../src/lib/api.ts';

const sheet = (...products: NonNullable<Datasheet['products']>): Datasheet => ({ products });
const dense = { kind: 'mesh_dense', path: 'r/a/products/mesh_dense.glb', view_path: 'r/a/products/mesh_dense.view.glb' };
const points = { kind: 'points', path: 'r/a/products/points.ply' };

test('A is the older pass and B the newer, whichever was ticked first', () => {
  const rows = [{ id: 'new' }, { id: 'mid' }, { id: 'old' }];
  assert.deepEqual(pairOf(rows, ['new', 'old']).map((r) => r.id), ['old', 'new']);
  assert.deepEqual(pairOf(rows, ['old', 'new']).map((r) => r.id), ['old', 'new']);
});

test('the viewing copy is what is loaded, and one being made is waited for', () => {
  assert.deepEqual(productOf(sheet(dense), 'mesh_dense'), { state: 'ready', path: dense.view_path, copy: true });
  assert.deepEqual(productOf(sheet({ kind: 'mesh_dense', path: 'm.glb', view_making: true }), 'mesh_dense'), { state: 'making' });
  assert.deepEqual(productOf(sheet(points), 'points'), { state: 'ready', path: points.path, copy: false });
  // A product the Studio does not hold has no path.
  assert.deepEqual(productOf(sheet({ kind: 'mesh_dense' }), 'mesh_dense'), { state: 'none' });
  assert.deepEqual(productOf(sheet(), 'points'), { state: 'none' });
  assert.deepEqual(productOf(null, 'points'), { state: 'unknown' });
});

test('a kind neither pass has is not offered, once both are known', () => {
  assert.equal(offered([sheet(dense), sheet()], 'mesh_dense'), true);
  assert.equal(offered([sheet(), sheet()], 'mesh_dense'), false);
  assert.equal(offered([sheet(), null], 'mesh_dense'), true);
});

test('the kind shown is the one asked for, else one a pass has', () => {
  assert.equal(chosenKind(null, [sheet(dense, points), sheet()]), 'mesh_dense');
  assert.equal(chosenKind('points', [sheet(dense, points), sheet()]), 'points');
  assert.equal(chosenKind(null, [sheet(points), sheet()]), 'points');
  assert.equal(chosenKind('points', [sheet(dense), sheet(dense)]), 'mesh_dense');
  assert.equal(chosenKind(null, [sheet(), sheet()]), null);
});

test('a pass without the kind says so', () => {
  assert.equal(missingWords('mesh_dense'), 'This pass has no dense mesh.');
  assert.equal(missingWords('points'), 'This pass has no points.');
});

test('a full mesh that is too large is never loaded', () => {
  const full = { state: 'ready' as const, path: 'm.glb', copy: false };
  assert.equal(tooLarge('mesh_dense', full, 40_000_001), true);
  assert.equal(tooLarge('mesh_dense', full, 40_000_000), false);
  assert.equal(tooLarge('mesh_dense', { ...full, copy: true }, 90_000_000), false);
  assert.equal(tooLarge('points', full, 90_000_000), false);
});

const fit = { scale: 2, rotation: [[0, -1, 0], [1, 0, 0], [0, 0, 1]], translation: [1, 2, 3], rms: 0.01, matched: 178 };
const al = (over: Partial<Alignment> = {}): Alignment => ({ a: 'a', b: 'b', fit, why: null, shared: 178, placed: { a: 180, b: 196 }, error_share: null, error_limit: 0.2, same_frame: false, up: null, ...over });
const differs = [{ label: 'Placed', a: '1', b: '2' }, { label: 'Dense mesh', a: 'made', b: 'failed' }];

test('a fit says how many photographs it is from', () => {
  assert.deepEqual(fitWords(al(), differs), { text: 'Lined up from the camera positions of 178 shared photographs.', warn: null });
});

test('a fit that leaves some out, or rests on few, says so', () => {
  assert.equal(fitWords(al({ fit: { ...fit, matched: 150 } }), []).warn, '28 of the 178 shared photographs do not agree and are left out of the fit.');
  assert.equal(fitWords(al({ shared: 60, fit: { ...fit, matched: 60 } }), []).warn, 'Few photographs are shared: 60, of 196 placed by one pass.');
});

test('no fit is one sentence with its figures, and names the figures that differ', () => {
  const none = (over: Partial<Alignment>) => fitWords(al({ fit: null, ...over }), differs).text;
  assert.equal(
    none({ why: 'disagree', shared: 12, error_share: 0.414 }),
    'These two passes cannot be lined up: their 12 shared camera positions do not agree (error 0.42 of the camera spread, the limit is 0.2); they differ in placed and dense mesh.'
  );
  assert.match(none({ why: 'disagree', shared: 12, error_share: 0.2004 }), /error 0\.21 of/);
  assert.equal(none({ why: 'disagree', shared: 12 }), 'These two passes cannot be lined up: their 12 shared camera positions do not agree; they differ in placed and dense mesh.');
  assert.equal(none({ why: 'few_shared', shared: 1 }), 'These two passes cannot be lined up: they share 1 placed photograph and three are needed; they differ in placed and dense mesh.');
  assert.equal(none({ why: 'on_a_line', shared: 5 }), 'These two passes cannot be lined up: their 5 shared camera positions lie on a line; they differ in placed and dense mesh.');
  assert.equal(none({ why: 'no_cameras', placed: { a: 0, b: 9 } }), 'These two passes cannot be lined up: A kept no camera positions; they differ in placed and dense mesh.');
  assert.equal(none({ why: 'no_cameras', placed: { a: 0, b: 0 } }), 'These two passes cannot be lined up: neither kept camera positions; they differ in placed and dense mesh.');
  assert.equal(fitWords(al({ fit: null, why: 'few_shared', shared: 0 }), []).text, 'These two passes cannot be lined up: they share 0 placed photographs and three are needed.');
});

test('the fit is applied as a matrix, row by row', () => {
  assert.deepEqual(fitMatrix(fit), [0, -2, 0, 1, 2, 0, 0, 2, 0, 0, 2, 3, 0, 0, 0, 1]);
});

test('A, B and F act, but not while typing or with a modifier', () => {
  const free = { typing: false, chord: false };
  assert.equal(keyAction('a', free), 'a');
  assert.equal(keyAction('B', free), 'b');
  assert.equal(keyAction('f', free), 'fit');
  assert.equal(keyAction('x', free), null);
  assert.equal(keyAction('a', { ...free, typing: true }), null);
  assert.equal(keyAction('a', { ...free, chord: true }), null);
});

test('two passes at the phone\'s poses are not said to be fitted', () => {
  const said = fitWords(al({ same_frame: true, shared: 0, placed: { a: 0, b: 0 }, fit: { ...fit, matched: 0 } }), []);
  assert.deepEqual(said, { text: "Both passes are in the phone's own frame.", warn: null });
});
