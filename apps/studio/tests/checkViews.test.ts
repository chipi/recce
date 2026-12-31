import { test } from 'node:test';
import assert from 'node:assert/strict';
import type { CheckResult, CheckRow } from '../src/lib/checkPoints.ts';
import { besideCrop, copyLine, cornerCrop, cropOf, drawnRows, lengthLine, lineEnd, lineLine, lookedLine, marksShown, notDrawn, stepOf, steps, stretch, viewOf, worstFirst, type Sighting } from '../src/lib/checkViews.ts';

const seen = (more: Partial<Sighting> = {}): Sighting => ({ run_id: 'r', photo_id: 'p', name: 'DSC1.JPG', width: 4000, height: 3000, given: [1000, 800], model: [1003, 804], survey: null, offset_px: 5, in_front: true, inside: true, ...more });
const row = (label: string, error: number | null, more: Partial<CheckRow> = {}): CheckRow => ({ label, photographs: 4, error, why: null, usable: true, at: [0, 0, 0], survey_at: null, pixels: 0.4, ...more });
const result = (points: CheckRow[], median = 0.01): CheckResult => ({ state: 'figure', why: null, points_given: points.length, points_usable: points.length, error: { median, max: 0.05, points: points.length }, points, left_out: { total: 0, first: [] }, ambiguous_names: [], unknown_labels: [], size: { state: 'no-size', percent: null, words: '' }, misfit: null, near_line: null });

test('a crop is square about the given pixel, holds the model mark and stays in the photograph', () => {
  assert.deepEqual(cropOf(seen()), { x: 880, y: 680, w: 240, h: 240 });
  assert.deepEqual(cropOf(seen({ model: [1200, 800] })), { x: 740, y: 540, w: 520, h: 520 });
  assert.equal(cropOf(seen({ model: [3000, 800] })).w, 960);
  assert.deepEqual(cropOf(seen({ given: [5, 2999], model: null })), { x: 0, y: 2760, w: 240, h: 240 });
  assert.equal(cropOf(seen({ width: 100, height: 80, given: [50, 40], model: null })).w, 100);
});

test('the sentence beside a crop says how far the model is, and why there is no mark', () => {
  const at = cropOf(seen());
  assert.deepEqual(besideCrop(seen(), at, null), ['Model is 5.0 pixels of the full-size photograph from given.']);
  assert.match(besideCrop(seen({ offset_px: 2000, model: [3000, 800] }), at, null)[1], /outside this crop/);
  assert.match(besideCrop(seen({ inside: false }), at, null)[1], /outside this photograph/);
  assert.match(besideCrop(seen({ model: null, offset_px: null, in_front: false }), at, null)[0], /behind this camera/);
  assert.match(besideCrop(seen({ model: null, offset_px: null, in_front: null }), at, 'seen in one photograph')[0], /seen in one photograph/);
  assert.equal(besideCrop(seen({ survey: [1000, 830] }), at, null)[1], 'Survey is 30 pixels from given.');
  assert.match(besideCrop(seen({ survey: [1900, 800] }), at, null)[1], /900 pixels from given, outside this crop/);
});

test('only marks a photograph has are explained, and the worst photograph comes first', () => {
  assert.deepEqual(marksShown([seen()]).map((m) => m.kind), ['given', 'model']);
  assert.deepEqual(marksShown([seen({ survey: [1, 1], model: null })]).map((m) => m.kind), ['given', 'survey']);
  const sorted = worstFirst([seen({ name: 'b', offset_px: 1 }), seen({ name: 'c', offset_px: null }), seen({ name: 'a', offset_px: 9 })]);
  assert.deepEqual(sorted.map((s) => s.name), ['a', 'b', 'c']);
});

test('the copy a crop is cut from is named, with what one of its pixels is', () => {
  assert.equal(copyLine('photograph', 1), 'Cut from the stored photograph, at full size.');
  assert.match(copyLine('developed', 1.5), /developed working copy: one of its pixels is 1.5 pixels/);
});

test('a point is coloured by its left-out error against the median, and the legend says the lengths', () => {
  const r = result([row('a', 0.008), row('b', 0.02), row('c', 0.05), row('d', null), row('e', null, { at: null, why: 'seen once' })]);
  assert.deepEqual(r.points.map((p) => stepOf(p, r)), ['within', 'above', 'far', 'none', 'none']);
  const said = steps(r, 'm');
  assert.deepEqual(said.map((s) => s.step), ['within', 'above', 'far', 'none']);
  assert.equal(said[0].text, 'up to 0.01 m (the median)');
  assert.equal(said[2].text, 'more than 0.03 m: far from the rest');
  assert.equal(drawnRows(r).length, 4);
  assert.deepEqual(notDrawn(r), ['e: seen once']);
});

test('lines too short to see are lengthened by a round factor that the legend states', () => {
  const apartBy = (d: number) => [row('a', 1, { at: [0, 0, 0], survey_at: [d, 0, 0] }), row('b', 1, { at: [10, 0, 0], survey_at: [10, 0, 0] })];
  assert.equal(stretch(apartBy(1)), 1);
  assert.equal(stretch(apartBy(0.02)), 20);
  assert.equal(stretch(apartBy(0.001)), 500);
  // One far line does not hide the others, and is not drawn across the model.
  const three = (far: number) => [...apartBy(0.02), row('c', 1, { at: [5, 0, 0], survey_at: [5.02, 0, 0] }), row('d', 1, { at: [3, 0, 0], survey_at: [3 + far, 0, 0] })];
  assert.equal(stretch(three(0.2)), 10);
  assert.equal(stretch(three(2)), 1);
  assert.equal(stretch(apartBy(1e-9)), 1);
  assert.equal(stretch([row('a', 1)]), 1);
  assert.deepEqual(lineEnd([1, 1, 1], [1.1, 1, 0.9], 10).map((v) => Math.round(v * 1000) / 1000), [2, 1, 0]);
  assert.match(lineLine(500, true), /drawn 500 times its true length/);
  assert.match(lineLine(1, true), /at its true length/);
  assert.match(lineLine(1, false), /No lines/);
});

test('a point is looked at from the side of the cameras, nearer than they are', () => {
  const to = viewOf([0, 0, 0], [[0, 0, 2], [0.2, 0, 2], [-0.2, 0, 2]], 1, [1, 0, 0]);
  assert.deepEqual(to.target, [0, 0, 0]);
  assert.ok(to.position[2] > 0.8 && to.position[2] < 1);
  assert.deepEqual(viewOf([0, 0, 0], [], 3, [1, 0, 0]).position, [3, 0, 0]);
});

test('the sheet: a crop about the four corners, and each length in plain words', () => {
  const crop = cornerCrop({ run_id: 'r', photo_id: 'p', name: 'n', width: 4000, height: 3000, corners: [[900, 900], [1100, 900], [1100, 1100], [900, 1100]], off_px: 0.4 });
  assert.deepEqual(crop, { x: 870, y: 870, w: 260, h: 260 });
  const bar = { what: 'the bar between markers 0 and 1', sheet_mm: 150, model_units: 0.1503 };
  assert.equal(lengthLine(bar, true), 'The bar between markers 0 and 1: 150 mm on the sheet, 150.3 mm in the model (+0.2%).');
  assert.match(lengthLine({ ...bar, model_units: 0.3 }, false), /one unit would be 0.5 m/);
  assert.equal(lookedLine({ state: 'looked', why: null, looked_in: 40, could_look_in: 90, unreadable: 0 }), 'Looked in 40 photographs, of 90 that may show it.');
});
