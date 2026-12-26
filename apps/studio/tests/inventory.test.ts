import assert from 'node:assert/strict';
import test from 'node:test';
import { inventoryParts, verifySummary, type InventoryCounts } from '../src/lib/inventory.ts';
import { detailsOf, errorText, plain } from '../src/lib/errors.ts';

const zero: InventoryCounts = { declared: 0, received: 0, verified: 0, rejected: 0, omitted: 0, missing: 0, mismatch: 0, dropped: 0, unverified: 0 };

test('the line hides zeros except verified, and says nothing without an inventory', () => {
  assert.deepEqual(inventoryParts(zero), []);
  const parts = inventoryParts({ ...zero, declared: 3, verified: 0, omitted: 2, mismatch: 1 });
  assert.deepEqual(parts.map((p) => [p.id, p.n, p.tone]), [['verified', 0, 'dim'], ['omitted', 2, 'warn'], ['mismatch', 1, 'err']]);
});

test('a clean check is one line; a wrong file is listed instead', () => {
  const clean = { checked: 2, ok: 2, mismatch: [], missing: [], unhashed: 0 };
  assert.equal(verifySummary(clean), 'All 2 files match.');
  assert.equal(verifySummary({ ...clean, unhashed: 4 }), 'All 2 files match; 4 have no hash on record.');
  assert.equal(verifySummary({ ...clean, missing: [{ run: 'r', id: 'a', role: 'image' }] }), null);
});

test('refusals for load, size and disk read as sentences', () => {
  assert.equal(errorText(429, '2 uploads are already open: finish one first'), 'Try again in a moment: 2 uploads are already open: finish one first');
  assert.match(errorText(507, 'x'), /disk is full/);
  assert.equal(errorText(413, 'a.jpg is larger than 200 MB'), 'Too large: a.jpg is larger than 200 MB');
  assert.equal(errorText(409, 'busy'), 'Busy');
  assert.equal(detailsOf('Delete failed: Busy'), '');
  assert.equal(errorText(404, 'Not Found'), 'That is no longer there. Reload the page.');
  assert.equal(detailsOf('The report did not load: That is no longer there. Reload the page.'), '404 Not Found');
  assert.match(errorText(500, 'KeyError: x'), /went wrong in the Studio/);
  assert.equal(detailsOf(errorText(500, 'KeyError: x')), '500 KeyError: x');
  assert.equal(plain(new Error('403 this token is a phone’s')), 'this token is a phone’s');
});
