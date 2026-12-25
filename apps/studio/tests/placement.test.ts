import { test } from 'node:test';
import assert from 'node:assert/strict';
import { placementLine, placedLow } from '../src/lib/placement.ts';
import { NO_FILTER, filtered, selectOf } from '../src/lib/library.ts';

test('a pass that placed everything, or says no share, says nothing', () => {
  assert.equal(placementLine(undefined), null);
  assert.equal(placementLine({ photos: 40, registered: 40, share: 1 }), null);
  assert.equal(placementLine({ photos: 40, registered: 35 }), null);
});

test('photographs left out are counted, warn-coloured down to 80% and error-coloured below', () => {
  assert.deepEqual(placementLine({ photos: 149, registered: 135, share: 0.906 }), { text: '135 of 149 photographs placed; 14 were not', tone: 'warn' });
  assert.deepEqual(placementLine({ photos: 10, registered: 8, share: 0.8 })?.tone, 'warn');
  assert.deepEqual(placementLine({ photos: 149, registered: 66, share: 0.443 })?.tone, 'err');
  assert.equal(placementLine({ photos: 2, registered: 1, share: 0.5 })?.text, '1 of 2 photographs placed; 1 was not');
});

test('a project is marked when its latest pass placed under 80%', () => {
  assert.equal(placedLow(0.79), true);
  assert.equal(placedLow(0.8), false);
  assert.equal(placedLow(null), false);
  assert.equal(placedLow(undefined), false);
});

test('the Library narrows to the photographs the pass did not place', () => {
  const only = { ...NO_FILTER, unplaced: true };
  assert.deepEqual(selectOf(only), { status: 'unplaced' });
  assert.equal(filtered(only), true);
});
