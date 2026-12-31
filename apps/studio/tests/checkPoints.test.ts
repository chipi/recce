import { test } from 'node:test';
import assert from 'node:assert/strict';
import { countLine, errorLine, farOut, farOutLine, length, rowNote, sizeLine, sorted, two, type CheckResult, type CheckRow } from '../src/lib/checkPoints.ts';

const row = (label: string, error: number | null, more: Partial<CheckRow> = {}): CheckRow => ({ label, error, photographs: 5, why: null, usable: true, ...more });
const result = (more: Partial<CheckResult> = {}): CheckResult => ({
  state: 'figure',
  why: null,
  points_given: 5,
  points_usable: 4,
  error: { median: 0.01, max: 0.113, points: 4 },
  points: [row('9', 0.009), row('10', 0.113), row('2', 0.01), row('3', 0.011), row('x', null, { usable: false, why: 'seen in fewer than two placed photographs', photographs: null })],
  left_out: { total: 0, first: [] },
  ambiguous_names: [],
  unknown_labels: [],
  size: { state: 'compared', percent: 0.41 },
  ...more
});

test('the count is said first, with what could not be used', () => {
  assert.equal(countLine(result()), '5 points given, 4 used; 1 could not be used.');
  assert.equal(countLine(result({ points_usable: 5 })), '5 points given, 5 used.');
  assert.equal(countLine(result({ points_given: 1, points_usable: null })), '1 point given.');
});

test('the figure is the error at points left out, in the unit named', () => {
  assert.equal(errorLine(result(), 'm'), 'At each of 4 points, from a fit that left that point out: 0.01 m typical (median), 0.11 m largest.');
  assert.match(errorLine(result(), 'unknown'), /0\.01 units of the points typical/);
  assert.equal(length(12.34, 'mm'), '12 mm');
  assert.equal(two(1234), '1200');
  assert.equal(two(0.000012345), '0.000012');
  assert.equal(two(1e-9), '0');
});

test('three points fit and give no independent figure; fewer say nothing', () => {
  const few = (n: number, state: 'fit' | 'none') => errorLine(result({ state, points_usable: n, error: null }), 'm');
  assert.equal(few(3, 'fit'), '3 points fit the model to the survey. There is no figure independent of that fit: it needs 4 usable points.');
  assert.equal(few(2, 'none'), 'Fewer than 3 usable points: nothing can be said of the model.');
  assert.equal(errorLine(result({ state: 'none', error: null, points_usable: null, why: 'check points are judged on a full pass' }), 'm'), 'No figure: check points are judged on a full pass.');
  assert.equal(errorLine(result({ state: 'none', error: null, why: 'they lie on a line' }), 'm'), 'No figure: they lie on a line.');
});

test('a size is compared, or the check is said to have sized the model', () => {
  const size = (state: CheckResult['size']['state'], percent: number | null = null) => sizeLine(result({ size: { state, percent } }));
  assert.equal(size('compared', 0.41), 'The model is 0.41% larger than the points say.');
  assert.equal(size('compared', -2), 'The model is 2% smaller than the points say.');
  assert.equal(size('compared', 0.01), "The model's size and the points' agree within 0.05%.");
  assert.equal(size('no-size'), 'The model has no size. The comparison sized it for this check only; the model itself still has no size.');
  assert.match(size('unit-unknown'), /not compared/);
  assert.equal(size('no-fit'), '');
});

test('a point more than three times the median is named and kept', () => {
  const r = result();
  assert.deepEqual([...farOut(r)], ['10']);
  assert.equal(farOutLine(r), 'Stands far from the rest (more than three times the median): 10. The figures above include it.');
  assert.deepEqual(sorted(r.points).map((p) => p.label), ['10', '3', '2', '9', 'x']);
  assert.equal(rowNote(r.points[1], farOut(r)), 'far from the rest');
  assert.equal(rowNote(r.points[4], farOut(r)), 'seen in fewer than two placed photographs');
  assert.equal(farOutLine(result({ error: null })), '');
});
