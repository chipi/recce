import { test } from 'node:test';
import assert from 'node:assert/strict';
import { byLabel, farOut, holdNone, placing, rowNote, type CheckResult, type CheckRow } from '../src/lib/checkPoints.ts';
import { roleKey, stepOf, steps } from '../src/lib/checkViews.ts';
import { sizeMeta } from '../src/lib/measure.ts';
import { isMetric, scaleShort } from '../src/lib/stats.ts';
import { sizeWords } from '../src/lib/phone/results.ts';

const row = (label: string, error: number | null, more: Partial<CheckRow> = {}): CheckRow => ({
  label, error, photographs: 5, why: null, usable: true, pixels: 0.4, at: [0, 0, 0], survey_at: null, role: 'control', far: false, ...more
});
const result = (points: CheckRow[]): CheckResult =>
  ({ state: 'figure', why: null, points_given: points.length, points_usable: points.length, error: { median: 0.01, max: 0.1, points: 2 }, points }) as CheckResult;

const r = result([
  row('10', null),
  row('2', 0.009, { role: 'check' }),
  row('3', 0.1, { far: true }),
  row('4', 0.011, { role: 'check' }),
  row('5', 0.02, { role: 'aside' })
]);

test('a placed model is told from one only checked', () => {
  const placement = (state: string) => ({ placement: { state } }) as never;
  assert.ok(placing(placement('placed')) && placing(placement('not-placed')) && placing(placement('size-only')));
  assert.ok(!placing(placement('off')) && !placing({ placement: null }) && !placing(null));
});

test('holding none back turns the check points into control points and nothing else', () => {
  assert.deepEqual(holdNone({ 1: 'check', 2: 'aside', 3: 'control', 4: 'check' }), { 1: 'control', 4: 'control' });
});

test('the service says which points stand out, whatever the median of the rest', () => {
  assert.deepEqual([...farOut(r)], ['3']);
});

test('rows keep their place when a role changes', () => {
  assert.deepEqual(byLabel(r.points).map((p) => p.label), ['2', '3', '4', '5', '10']);
});

test('a row says what its point does', () => {
  const far = farOut(r);
  assert.equal(rowNote(r.points[0], far), 'places the model');
  assert.equal(rowNote(r.points[2], far), 'stands out');
  assert.equal(rowNote(r.points[4], far), 'set aside, not used');
  assert.equal(rowNote(row('1', 0.01), far), 'places the model');
  assert.equal(rowNote(r.points[1], far), '');
});

test('the view tells control from check, and lists no missing figure for a control point', () => {
  assert.deepEqual(roleKey(r).map((k) => k.role), ['control', 'check', 'aside']);
  assert.deepEqual(steps(r, 'm').map((s) => s.step), ['within', 'above', 'far']);
  assert.equal(stepOf(r.points[0], r), 'none');
  assert.deepEqual(roleKey(result([row('1', 0.1, { role: undefined })])), []);
});

test('a size from control points is said as that, and says where nothing checked it', () => {
  assert.ok(isMetric('from-points'));
  assert.equal(scaleShort('from-points'), 'From control points');
  assert.equal(sizeWords('from-points'), 'size from control points');
  assert.equal(sizeWords('from-points', true), 'size checked');
  assert.equal(sizeMeta({ state: 'from-points', factor: 2, uncertainty: null }), 'not checked');
  assert.equal(sizeMeta({ state: 'from-points', factor: 2, uncertainty: 0.001 }), '± 0.2%');
});
