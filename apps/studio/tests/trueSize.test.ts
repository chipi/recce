import { test } from 'node:test';
import assert from 'node:assert/strict';
import { parseRatio, trueSize } from '../src/lib/trueSize.ts';

const box = { bbox_min: [-1.72, -0.64, -1.39], bbox_max: [1.72, 0.64, 1.39] };

test('a ratio is a whole number from 1 to 10000', () => {
  assert.equal(parseRatio('20'), 20);
  assert.equal(parseRatio(' 1 '), 1);
  for (const bad of ['', '0', '10001', '1.5', '-3', 'ten', '1e3']) assert.equal(parseRatio(bad), null, bad);
});

test("1:20 of a model 3.44 m long is 172 mm, in the model's own order of sides", () => {
  const got = trueSize(box, 1, 20, '', 0);
  assert.equal(got?.text, '1:20 gives 172 × 64 × 139 mm');
  assert.equal(got?.pieces, 1);
});

test('the pieces for a bed are counted side by side, the wall included', () => {
  assert.equal(trueSize(box, 1, 20, '150x150x150', 0)?.text, '1:20 gives 172 × 64 × 139 mm; it is cut into 2 pieces for your bed');
  assert.equal(trueSize(box, 1, 20, '173x200x200', 0)?.pieces, 1);
  assert.equal(trueSize(box, 1, 20, '173x200x200', 2)?.text, '1:20 gives 172 × 64 × 139 mm, plus the 2 mm wall; it is cut into 2 pieces for your bed');
});

test('a print under 10 mm or in more than 200 pieces is said not to be made', () => {
  assert.equal(trueSize(box, 1, 1000, '', 0)?.problem, 'At 1:1000 it would be 3.4 mm long: choose a smaller number, the least print is 10 mm.');
  assert.match(trueSize(box, 1, 1, '100x100x100', 0)?.problem ?? '', /pieces/);
});

test('without the size or the extents there is nothing to say', () => {
  assert.equal(trueSize(box, null, 20, '', 0), null);
  assert.equal(trueSize(undefined, 1, 20, '', 0), null);
  assert.equal(trueSize(box, 1, null, '', 0), null);
});
