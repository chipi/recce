import { test } from 'node:test';
import assert from 'node:assert/strict';
import { sizeMeta } from '../src/lib/measure.ts';
import { sizeWords } from '../src/lib/phone/results.ts';
import { stamps } from '../src/lib/readiness.ts';
import { isMetric, scaleShort } from '../src/lib/stats.ts';
import { barBody, barLength, barSays, endMarks, formOf, notesBeside, othersLine, type BarRow } from '../src/lib/bars.ts';
import { barEnds, firstEnd } from '../src/lib/marking.ts';
import { lengthNote, trustWords } from '../src/lib/measure.ts';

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

const row = (more: Partial<BarRow> = {}): BarRow => ({
  id: 'bar-1', name: 'Red', length: '1.2', unit: 'm', sigma: null, aside: false,
  ends: { a: { marks: 3, usable: 3 }, b: { marks: 4, usable: 3 } },
  sized: null, why: null, others: null, disagrees: false, ...more
});

test('a bar’s length carries the tolerance as a ± means it, twice the standard deviation', () => {
  assert.equal(barLength(row()), '1.2 m');
  assert.equal(barLength(row({ sigma: 0.002 })), '1.2 m ± 0.004 m');
});

test('each end says its usable marks, and of how many where some are not used', () => {
  assert.deepEqual(endMarks(row()), ['A: 3', 'B: 3 of 4']);
});

test('the length as the other bars size it, with the percent apart', () => {
  assert.equal(othersLine(row()), '');
  assert.equal(othersLine(row({ others: { length: 1.21, unit: 'm', apart_percent: 0.833 } })), '1.21 m, 0.8% longer');
  assert.equal(othersLine(row({ others: { length: 0.6, unit: 'm', apart_percent: -50 } })), '0.6 m, 50.0% shorter');
  assert.equal(othersLine(row({ others: { length: 1.2, unit: 'm', apart_percent: 0.01 } })), '1.2 m, the same within 0.1%');
});

test('a bar that disagrees or gives nothing says so in words', () => {
  assert.deepEqual(barSays(row()), []);
  assert.deepEqual(barSays(row({ disagrees: true })), ['Disagrees with the other bars.']);
  assert.deepEqual(barSays(row({ why: 'set aside by you' })), ['Set aside by you.']);
  assert.deepEqual(barSays(row({ why: 'One end of “Red” is not marked; it takes 2 photographs.' })), ['One end of “Red” is not marked; it takes 2 photographs.']);
});

test('the form sends a name only where one is typed, and half of the typed tolerance', () => {
  const form = { name: ' ', length: ' 1,2 ', unit: 'm' as const, tolerance: '' };
  assert.deepEqual(barBody(form), { body: { length: '1,2', unit: 'm', sigma: null } });
  assert.deepEqual(barBody({ ...form, name: ' Pole ', tolerance: '0,004' }), { body: { name: 'Pole', length: '1,2', unit: 'm', sigma: 0.002 } });
  for (const tolerance of ['x', '0', '-1']) assert.deepEqual(barBody({ ...form, tolerance }), { refused: '“Good to” is a number above zero, or nothing.' });
  assert.deepEqual(barBody({ ...form, length: ' ' }), { refused: 'Type the bar’s length.' });
});

test('the form of a kept bar holds what was typed', () => {
  assert.deepEqual(formOf(row({ sigma: 0.002 })), { name: 'Red', length: '1.2', unit: 'm', tolerance: '0.004' });
  assert.deepEqual(formOf(null), { name: '', length: '', unit: 'm', tolerance: '' });
});

test('a note the statement says already is not said again', () => {
  assert.deepEqual(notesBeside('Size from 2 bars. The bars differ by 0.2%.', ['The bars differ by 0.2%.', 'Each end is seen in 3 photographs.']), ['Each end is seen in 3 photographs.']);
});

test('the choice of scale names what was given: distances, bars or both', () => {
  const words = (references: number, used: number) => trustWords({ references, bars: used ? { given: used, used, notes: [] } : null });
  assert.deepEqual(words(1, 0), { label: 'Your distance', title: 'Size the model from the distances you gave', check: "Keep the model's own scale; the distances check it", it: 'the distance you gave checks' });
  assert.deepEqual(words(0, 1), { label: 'Your bar', title: 'Size the model from the bar you marked', check: "Keep the model's own scale; the bar checks it", it: 'your bar checks' });
  assert.equal(words(0, 2).label, 'Your bars');
  assert.equal(words(0, 2).check, "Keep the model's own scale; the bars check it");
  assert.equal(words(2, 1).label, 'Bars and distances');
  assert.equal(words(2, 1).title, 'Size the model from your bars and distances');
});

test('the note on a length without ± names the choice as it reads', () => {
  const list = [{ length_m: 1, uncertainty_m: null }];
  const gps = { state: 'metric-from-priors', gps: true, trust: 'model' as const, references: 0, bars: { given: 2, used: 2, notes: [] } };
  assert.equal(lengthNote(list, gps), 'No ±: your bars check the GPS size. Choose “Your bars” under “Which scale to use” for lengths with a ±.');
});

const bar = (id: string, name: string, a: number, b: number, aside = false) => ({ id, name, aside, ends: { a: { usable: a, marks: a }, b: { usable: b, marks: b } } });

test('the ends go A, B, then the next bar', () => {
  const ends = barEnds([bar('bar-1', 'Red', 2, 0), bar('bar-2', 'Blue', 0, 0, true)]);
  assert.deepEqual(ends.map((e) => [e.id, e.title]), [['bar-1/a', 'Red, end A'], ['bar-1/b', 'Red, end B'], ['bar-2/a', 'Blue, end A'], ['bar-2/b', 'Blue, end B']]);
  assert.equal(ends[0].note, 'End 1 of 4, bar by bar.');
  assert.equal(ends[2].note, 'Set aside by you. End 3 of 4, bar by bar.');
});

test('marking opens at the bar’s first end seen in fewer than two photographs', () => {
  const bars = [bar('bar-1', 'Red', 2, 2), bar('bar-2', 'Blue', 3, 1)];
  assert.equal(firstEnd(bars, 'bar-2'), 'bar-2/b');
  assert.equal(firstEnd(bars, 'bar-1'), 'bar-1/a');
  assert.equal(firstEnd(bars, null), 'bar-2/b');
  assert.equal(firstEnd([], null), null);
});

