import { test } from 'node:test';
import assert from 'node:assert/strict';
import { differences, namedPass, passDate, placedWords, productsWords, stripText, tick, withPass, type PassRow } from '../src/lib/passes.ts';
import { earlierNotes, earlierLines, type ProductState } from '../src/lib/placement.ts';
import { results, type PassPhotographs, type PreviewCounts } from '../src/lib/results.ts';

const row = (over: Partial<PassRow> = {}): PassRow => ({
  id: 'rec-a',
  made_at: '2026-12-28T14:30:00+00:00',
  shown: false,
  workflow: { id: 'camera', version: 1, name: 'Camera' },
  settings: {},
  outcome: { state: 'complete', poor: false, reasons: [] },
  placed: 3,
  total: 3,
  products: [{ step: 'dense', state: 'made' }, { step: 'fused', state: 'not asked' }],
  bytes: 1000,
  scale: 'arbitrary',
  focal: 'determined',
  points: 50,
  ...over
});

test('the pass a page names is read from its address, and links carry it on', () => {
  assert.equal(namedPass(new URL('http://s/projects/p?pass=rec-a')), 'rec-a');
  assert.equal(namedPass(new URL('http://s/projects/p')), null);
  assert.equal(namedPass(new URL('http://s/projects/p?pass=')), null);
  assert.equal(withPass('/projects/p/report', 'rec-a'), '/projects/p/report?pass=rec-a');
  assert.equal(withPass('/projects/p', 'a&b=c'), '/projects/p?pass=a%26b%3Dc');
  assert.equal(withPass('/projects/p', null), '/projects/p');
});

test('the strip says which pass is open and which is the newest', () => {
  const old = row({ made_at: '2026-12-27T09:00:00+00:00' });
  const newest = row({ id: 'rec-b', shown: true });
  assert.equal(stripText([newest, old], 'rec-a'), `Showing the pass of ${passDate(old.made_at)}. The newest is ${passDate(newest.made_at)}.`);
  assert.equal(stripText([newest, old], 'rec-b'), 'Showing the newest pass, read-only.');
  assert.equal(stripText([newest, old], 'rec-gone'), 'That pass is not among this project’s passes.');
  assert.equal(stripText(null, 'rec-a'), 'Showing an earlier pass.');
});

test('a pass in words: what was placed and what became of each product', () => {
  assert.equal(placedWords(row()), '3 of 3 placed');
  assert.equal(placedWords(row({ placed: null })), '');
  assert.equal(productsWords(row().products), 'Dense mesh made');
  assert.equal(productsWords([{ step: 'dense', state: 'failed' }, { step: 'splat', state: 'carried' }]), 'Dense mesh failed, Splat from an earlier pass');
  assert.equal(productsWords([]), 'No product');
});

test('two passes differ in what differs, and nothing else', () => {
  assert.deepEqual(differences(row(), row({ id: 'rec-b' })), []);
  const other = row({
    id: 'rec-b',
    workflow: { id: 'camera', version: 2, name: 'Camera' },
    settings: { working_size: 2000 },
    outcome: { state: 'partial', poor: true, reasons: ['x'] },
    placed: 2,
    products: [{ step: 'dense', state: 'failed' }, { step: 'splat', state: 'made' }],
    focal: 'undetermined',
    points: null
  });
  assert.deepEqual(differences(row(), other), [
    { label: 'Workflow', a: 'Camera, version 1', b: 'Camera, version 2' },
    { label: 'Working size', a: 'default', b: '2000' },
    { label: 'Cameras', a: 'Complete', b: 'Poor result' },
    { label: 'Placed', a: '3 of 3', b: '2 of 3' },
    { label: 'Dense mesh', a: 'made', b: 'failed' },
    { label: 'Splat', a: 'not stated', b: 'made' },
    { label: 'Focal length', a: 'determined', b: 'undetermined' },
    { label: 'Dense points', a: '50', b: 'none' }
  ]);
});

test('settings a pass does not keep are not passed off as the defaults', () => {
  assert.deepEqual(differences(row({ settings: null }), row({ settings: { lens: 'fisheye' } })), [{ label: 'Lens', a: 'not kept', b: 'fisheye' }]);
  assert.deepEqual(differences(row({ settings: null }), row({ settings: {} })), [{ label: 'Settings', a: 'not kept', b: 'defaults' }]);
});

test('at most two passes are ticked', () => {
  assert.deepEqual(tick([], 'a'), ['a']);
  assert.deepEqual(tick(['a'], 'b'), ['a', 'b']);
  assert.deepEqual(tick(['a', 'b'], 'c'), ['b', 'c']);
  assert.deepEqual(tick(['a', 'b'], 'a'), ['b']);
});

test('what the previous pass has is a way to open it', () => {
  const states: ProductState[] = [
    { step: 'dense', state: 'failed', error: 'x', previous: 'rec-1' },
    { step: 'splat', state: 'carried', error: 'y' }
  ];
  assert.deepEqual(earlierNotes(states), [
    { text: 'The previous pass has a dense mesh.', pass: 'rec-1' },
    { text: "The splat shown is an earlier pass's: this pass did not make it.", pass: null }
  ]);
  assert.deepEqual(earlierLines(states), earlierNotes(states).map((n) => n.text));
});

test('an earlier pass that is opened gives its own numbers, whatever changed since', () => {
  const preview: PreviewCounts = { received: 5, placed: 4, byDevice: 0, confirmed: 4, reprojection: 1, runs: [], unplaced: [] };
  const pass: PassPhotographs = { made_at: null, stored: 5, sent: 3, placed: 3, added: 2, removed: 0, runs: [], unplaced: [] };
  assert.equal(results(preview, pass, null, 0).source, 'preview');
  const opened = results(preview, pass, 'preview', 1, true);
  assert.deepEqual([opened.source, opened.pass, opened.placed, opened.note], ['pass', 'current', 3, '']);
});
