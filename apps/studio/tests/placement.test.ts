import { test } from 'node:test';
import assert from 'node:assert/strict';
import { outcomeBadge, placementLine, unsaid, type Outcome, earlierLines, failedMark, productsLine, readyLine, type ProductState } from '../src/lib/placement.ts';
import { NO_FILTER, filtered, selectOf } from '../src/lib/library.ts';

test('a pass that placed everything, or says no share, says nothing', () => {
  assert.equal(placementLine(undefined), null);
  assert.equal(placementLine({ photos: 40, registered: 40, share: 1 }), null);
  assert.equal(placementLine({ photos: 40, registered: 35 }), null);
});

const partial: Outcome = { state: 'partial', poor: false, reasons: ['135 of 149 photographs placed; 14 are not in the model'] };
const poor: Outcome = { state: 'partial', poor: true, reasons: ['66 of 149 photographs placed (44%); 83 are not in the model', 'the focal length is not determined by these photographs'] };

test('photographs left out are counted, toned by the outcome and by no share of the Studio', () => {
  assert.deepEqual(placementLine({ photos: 149, registered: 135, share: 0.906 }, partial), { text: '135 of 149 photographs placed; 14 were not', tone: 'warn' });
  assert.equal(placementLine({ photos: 149, registered: 135, share: 0.906 }, poor)?.tone, 'err');
  assert.equal(placementLine({ photos: 149, registered: 66, share: 0.443 })?.tone, 'warn');
  assert.equal(placementLine({ photos: 2, registered: 1, share: 0.5 })?.text, '1 of 2 photographs placed; 1 was not');
});

test('a partial or poor pass has a badge with its reasons; a complete one has none', () => {
  assert.equal(outcomeBadge(undefined), null);
  assert.equal(outcomeBadge(null), null);
  assert.equal(outcomeBadge({ state: 'complete', poor: false, reasons: [] }), null);
  assert.deepEqual(outcomeBadge(partial), { text: 'Partial result', tone: 'warn', title: partial.reasons[0] });
  assert.deepEqual(outcomeBadge(poor), { text: 'Poor result', tone: 'err', title: poor.reasons.join('; ') });
});

test('a reason a warning already says is not said again', () => {
  assert.deepEqual(unsaid(poor, [`A poor result: ${poor.reasons.join('; ')}.`]), []);
  assert.deepEqual(unsaid(poor, [null, poor.reasons[0]]), [poor.reasons[1]]);
  assert.deepEqual(unsaid(null, []), []);
});

test('the Library narrows to the photographs the pass did not place', () => {
  const only = { ...NO_FILTER, unplaced: true };
  assert.deepEqual(selectOf(only), { status: 'unplaced' });
  assert.equal(filtered(only), true);
});

test('a failed product is its own mark beside the cameras, and the pass in words', () => {
  const states: ProductState[] = [
    { step: 'fused', state: 'not asked' },
    { step: 'textured', state: 'not asked' },
    { step: 'dense', state: 'failed', error: 'out of memory in TextureMesh.', previous: 'rec-1' },
    { step: 'splat', state: 'made' }
  ];
  assert.equal(failedMark(states), '1 product failed');
  assert.equal(readyLine(states), 'Splat is ready.');
  assert.equal(
    productsLine(states, { photos: 228, registered: 226 }),
    'Cameras solved, 226 of 228. Dense mesh failed: out of memory in TextureMesh. Splat is ready.'
  );
  assert.deepEqual(earlierLines(states), ['The previous pass has a dense mesh.']);
  assert.equal(readyLine([states[2], { step: 'splat', state: 'failed', error: 'x' }]), 'No surface was made.');
  assert.equal(readyLine([{ step: 'dense', state: 'made' }, states[2]]), 'Dense mesh and point cloud are ready.');
});

test('nothing is said of products that all came, or were skipped', () => {
  const states: ProductState[] = [{ step: 'dense', state: 'made' }, { step: 'splat', state: 'skipped' }];
  assert.equal(failedMark(states), null);
  assert.equal(productsLine(states), null);
  assert.equal(failedMark(undefined), null);
});

test('a carried product that failed in this pass is said to be the earlier one', () => {
  const states: ProductState[] = [{ step: 'splat', state: 'carried', error: 'broke' }];
  assert.equal(failedMark(states), '1 product failed');
  assert.deepEqual(earlierLines(states), ["The splat shown is an earlier pass's: this pass did not make it."]);
});
