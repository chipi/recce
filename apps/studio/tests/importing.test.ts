import { test } from 'node:test';
import assert from 'node:assert/strict';
import { importError, listed, resultParts, sumImports } from '../src/lib/importing.ts';

test('a result line appears once the outcome is written, and a zero raises no alarm', () => {
  assert.deepEqual(resultParts({ found: 4 }), []);
  const parts = resultParts({ found: 4, stored: 3, duplicates: 0, unreadable: 1, failed: 0 });
  assert.deepEqual(parts.map((p) => [p.n, p.label, p.tone]), [[3, 'stored', 'ok'], [0, 'duplicates skipped', 'dim'], [1, 'unreadable', 'warn'], [0, 'failed', 'dim']]);
  assert.equal(resultParts({ found: 1, stored: 0, failed: 1 })[3].tone, 'err');
});

test('a capped list says how many more there are', () => {
  assert.equal(listed(130, Array(100).fill('a')).more, 30);
  assert.equal(listed(1, ['a']).more, 0);
  assert.deepEqual(listed(undefined, undefined), { names: [], more: 0 });
});

test('the runs of one import add up', () => {
  const sum = sumImports([
    { found: 3, stored: 2, duplicates: 0, unreadable: 1, failed: 0, unreadable_names: ['a'], not_imported: 7 },
    { found: 2, stored: 1, duplicates: 0, unreadable: 0, failed: 1, failed_names: ['b'], kept_in: '/tmp/x' }
  ]);
  assert.deepEqual([sum.found, sum.stored, sum.unreadable, sum.failed, sum.not_imported], [5, 3, 1, 1, 7]);
  assert.deepEqual([sum.unreadable_names, sum.failed_names, sum.kept_in], [['a'], ['b'], '/tmp/x']);
  assert.equal(sumImports([{ found: 3 }]).stored, undefined);
});

test('a running import is busy, not a failure; a missing disk is a failure', () => {
  assert.ok(importError(503, '503 an import is already running for this project').busy);
  assert.ok(!importError(503, "503 the catalog's folder is not there").busy);
  assert.equal(importError(403, '403 only the Studio itself may do this').text, 'The import did not start: 403 only the Studio itself may do this');
});
