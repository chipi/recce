import { test } from 'node:test';
import assert from 'node:assert/strict';
import { sizeMeta } from '../src/lib/measure.ts';
import { sizeWords } from '../src/lib/phone/results.ts';
import { stamps } from '../src/lib/readiness.ts';
import { isMetric, scaleShort } from '../src/lib/stats.ts';

const measure = (checked: boolean) =>
  stamps({ kind: 'full', scale: { state: 'arbitrary' } }, { state: 'from-bars', checked, statement: 'Said so.' }).find((s) => s.id === 'measure')!;

test('a size from scale bars is a size, checked only when the Studio says so', () => {
  assert.ok(isMetric('from-bars'));
  assert.equal(scaleShort('from-bars'), 'From scale bars');
  assert.equal(sizeWords('from-bars'), 'size from scale bars');
  assert.equal(sizeWords('from-bars', true), 'size checked');
  assert.equal(measure(false).verdict, 'unknown');
  assert.equal(measure(false).because, 'Said so.');
  assert.equal(measure(true).verdict, 'pass');
  assert.equal(sizeMeta({ state: 'from-bars', factor: 2, uncertainty: 0.002 }), '± 0.4%');
});
