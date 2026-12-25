import { test } from 'node:test';
import assert from 'node:assert/strict';
import { addText, countText, crumbs, durationText, LAST_KEY, loadLast, placeOf, saveLast, skippedText, startAt } from '../src/lib/browse.ts';
import type { ImportPlace } from '../src/lib/api.ts';

const card: ImportPlace = { root: 'v-1', rel: 'DCIM', label: 'EOS', kind: 'card' };
const home: ImportPlace = { root: 'home', rel: '', label: 'Home', kind: 'home' };
const pictures: ImportPlace = { root: 'home', rel: 'Pictures', label: 'Pictures', kind: 'folder' };

test('a card that is there wins over the folder remembered', () => {
  assert.deepEqual(startAt([card, home], { root: 'home', rel: 'shots' }), { root: 'v-1', rel: 'DCIM' });
  assert.deepEqual(startAt([card, home], { root: 'v-1', rel: 'DCIM/100CANON' }), { root: 'v-1', rel: 'DCIM/100CANON' });
});

test('without a card the folder left is opened, else home', () => {
  assert.deepEqual(startAt([home], { root: 'home', rel: 'shots' }), { root: 'home', rel: 'shots' });
  assert.deepEqual(startAt([home], { root: 'v-gone', rel: '' }), { root: 'home', rel: '' });
  assert.equal(startAt([], null), null);
});

test('what is remembered survives a broken store', () => {
  const kept = new Map<string, string>();
  const store = { getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => void kept.set(k, v) };
  saveLast(store, { root: 'home', rel: 'a/b' });
  assert.deepEqual(loadLast(store), { root: 'home', rel: 'a/b' });
  kept.set(LAST_KEY, '{nonsense');
  assert.equal(loadLast(store), null);
  assert.equal(loadLast(undefined), null);
});

test('the rail marks the deepest place that holds the folder', () => {
  const places = [home, pictures];
  assert.equal(placeOf(places, { root: 'home', rel: 'Pictures/x' }), pictures);
  assert.equal(placeOf(places, { root: 'home', rel: 'PicturesOld' }), home);
});

test('the trail steps back to each folder', () => {
  assert.deepEqual(crumbs('EOS', 'DCIM/100CANON'), [
    { label: 'EOS', rel: '' },
    { label: 'DCIM', rel: 'DCIM' },
    { label: '100CANON', rel: 'DCIM/100CANON' }
  ]);
});

test('counts are said as JPEG and RAW, and a short count says so', () => {
  assert.equal(countText({ photographs: 15, raw: 3, complete: true }), '12 JPEG, 3 RAW');
  assert.equal(countText({ photographs: 4, raw: 0, complete: false }), '4+ JPEG');
  assert.equal(countText({ photographs: 0, raw: 0, complete: false }), 'not counted');
  assert.equal(countText({ photographs: 0, raw: 0 }), 'no photographs');
  assert.equal(addText(1), 'Add 1 photograph');
  assert.equal(addText(40, false), 'Add 40+ photographs');
  assert.equal(addText(0, false), 'Add photographs');
});

test('what was left out is said, and nothing when nothing was', () => {
  assert.deepEqual(skippedText({ already: 3, deleted: 2 }), { already: '3 already here', deleted: '2 skipped: deleted earlier' });
  assert.deepEqual(skippedText({}), { already: '', deleted: '' });
});

test('a disk that does not answer is never opened by itself', () => {
  const dead: ImportPlace = { ...card, state: 'unreadable' };
  assert.deepEqual(startAt([dead, home], { root: 'v-1', rel: 'DCIM' }), { root: 'home', rel: '' });
});

test('videos are counted beside photographs, and named in the button', () => {
  assert.equal(countText({ photographs: 3, raw: 1, videos: 3 }), '2 JPEG, 1 RAW, 3 videos');
  assert.equal(countText({ photographs: 0, raw: 0, videos: 1 }), '1 video');
  assert.equal(addText(12, true, 2), 'Add 12 photographs and 2 videos');
  assert.equal(addText(0, true, 1), 'Add 1 video');
  assert.equal(addText(1, false, 1), 'Add 1+ photographs and 1+ videos');
  assert.deepEqual([durationText(6.2), durationText(65), durationText(3725)], ['0:06', '1:05', '1:02:05']);
});

test('what is not supported is counted beside the photographs', () => {
  assert.equal(countText({ photographs: 2, raw: 0, not_supported: 3 }), '2 JPEG, 3 not supported');
  assert.equal(countText({ photographs: 0, raw: 0, not_supported: 1 }), 'no photographs, 1 not supported');
});
