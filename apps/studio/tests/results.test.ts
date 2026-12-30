import { test } from 'node:test';
import assert from 'node:assert/strict';
import { adviceNote, passState, previewAdvises, results, sourceLabel, type PassPhotographs, type PreviewCounts } from '../src/lib/results.ts';

const many = (n: number) => Array.from({ length: n }, (_, i) => ({ run_id: 'run-b', photo_id: `${i}.jpg`, name: `IMG_${i}.JPG`, reason: 'no_match' }));
const preview: PreviewCounts = {
  received: 155,
  placed: 115,
  byDevice: 0,
  confirmed: 115,
  reprojection: null,
  runs: [{ id: 'run-a', placed: 3, confirmed: 3 }, { id: 'run-b', placed: 112, confirmed: 112 }],
  unplaced: many(40)
};
const pass: PassPhotographs = {
  made_at: '2026-12-25T09:10:00Z',
  stored: 155,
  sent: 155,
  placed: 139,
  added: 0,
  removed: 0,
  runs: [{ run_id: 'run-a', sent: 6, placed: 6 }, { run_id: 'run-b', sent: 149, placed: 133 }],
  unplaced: many(16)
};

test("a current full pass gives the panel its numbers, and says so", () => {
  const got = results(preview, pass, null, 0);
  assert.equal(got.source, 'pass');
  assert.equal(got.pass, 'current');
  assert.equal(got.received, 155);
  assert.equal(got.placed, 139);
  assert.equal(got.unplaced.length, 16);
  assert.deepEqual(got.runs.map((r) => [r.id, r.placed, r.of]), [['run-a', 6, 6], ['run-b', 133, 149]]);
  assert.equal(got.note, '');
});

test('the preview can be chosen over a current pass', () => {
  const got = results(preview, pass, 'preview', 0);
  assert.equal(got.source, 'preview');
  assert.equal(got.placed, 115);
  assert.equal(got.unplaced.length, 40);
});

test("a stale pass leaves the preview's numbers, whatever was chosen", () => {
  const got = results(preview, { ...pass, added: 2, removed: 1 }, 'pass', 0);
  assert.equal(got.source, 'preview');
  assert.equal(got.pass, 'stale');
  assert.equal(got.placed, 115);
  assert.match(got.note, /2 photographs added, 1 deleted or rejected/);
});

test('a photograph that arrives while the page is open makes the pass stale', () => {
  assert.equal(passState(pass, 0), 'current');
  assert.equal(passState(pass, 1), 'stale');
  assert.match(results(preview, pass, null, 1).note, /1 photograph added/);
});

test("without a full pass the numbers are the preview's", () => {
  const got = results(preview, null, null, 0);
  assert.equal(got.source, 'preview');
  assert.equal(got.pass, 'none');
  assert.equal(got.placed, 115);
  assert.equal(got.runs[1].of, null);
});

test('the source in words', () => {
  assert.equal(sourceLabel('preview', pass.made_at), 'Preview');
  assert.match(sourceLabel('pass', pass.made_at), /^Full pass · 25 Dec \d\d:\d\d$/);
  assert.equal(sourceLabel('pass', null), 'Full pass');
});

test("the pass's sentence for a photograph it left out reaches the list", () => {
  const got = results(preview, { ...pass, unplaced: [{ run_id: 'r', photo_id: 'a', name: 'a', said: 'Too dark' }] }, null, 0);
  assert.equal(got.unplaced[0].said, 'Too dark');
});

test("a pass that matched nothing leaves the preview's numbers, and says when it is out of date", () => {
  const { placed: _placed, ...rest } = pass;
  const lidar: PassPhotographs = { ...rest, runs: [{ run_id: 'run-a', sent: 155 }], unplaced: [] };
  const current = results(preview, lidar, null, 0);
  assert.equal(current.source, 'preview');
  assert.equal(current.placed, 115);
  assert.equal(current.note, '');
  const stale = results(preview, { ...lidar, added: 12 }, null, 0);
  assert.equal(stale.pass, 'stale');
  assert.match(stale.note, /out of date: 12 photographs added since/);
});

test("the advice says it is the preview's beside a full pass", () => {
  assert.equal(adviceNote(pass), 'From the preview');
  assert.equal(adviceNote(null), '');
});

test('where the preview placed nothing, the counts are the full pass\'s, chosen or not and out of date or not', () => {
  const none = { ...preview, received: 0, placed: 0, confirmed: 0, runs: [], unplaced: [] };
  const got = results(none, pass, 'preview', 0);
  assert.equal(got.source, 'pass');
  assert.equal(got.placed, 139);
  const stale = results(none, { ...pass, added: 2 }, null, 0);
  assert.equal(stale.source, 'pass');
  assert.equal(stale.pass, 'stale');
  assert.match(stale.note, /2 photographs added/);
});

test("the preview advises while photographs are newer than the pass, or when its numbers are asked for", () => {
  const said = (over: Partial<Parameters<typeof previewAdvises>[0]> = {}) =>
    previewAdvises({ stands: true, noPreview: false, named: false, pass, arrived: 0, choice: null, ...over });
  assert.equal(said(), false);
  assert.equal(said({ stands: false, pass: null }), true);
  assert.equal(said({ arrived: 1 }), true);
  assert.equal(said({ pass: { ...pass, added: 2 } }), true);
  assert.equal(said({ choice: 'preview' }), true);
  // A photograph taken out makes nothing newer than the pass.
  assert.equal(said({ pass: { ...pass, removed: 1 } }), false);
  // No preview has no list, and an earlier pass is not being photographed for.
  assert.equal(said({ noPreview: true, choice: 'preview', arrived: 3 }), false);
  assert.equal(said({ named: true, choice: 'preview' }), false);
});
