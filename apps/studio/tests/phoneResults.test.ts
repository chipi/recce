import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  bareWords, carriedWords, firstShown, framing, fullLabel, glbBox, isBare, isDoubleTap, lightLabel, limitsOf, openFrom, limitsWords, refusedWords, madeWords, noPassLines, offers, plyBox, sizeWords, summaryLine,
  unplacedRows, warningLines, type PhoneProduct, type PhoneSummary, type ProductId
} from '../src/lib/phone/results.ts';

const product = (id: ProductId, state: PhoneProduct['state'] = 'ready', more: Partial<PhoneProduct> = {}): PhoneProduct => ({
  id, state, bytes: null, full_bytes: null, path: null, ...more
});
const summary = (products: PhoneProduct[], more: Partial<PhoneSummary> = {}): PhoneSummary => ({
  name: 'Pipes', pass: { reconstruction: 'rec-1', made_at: null }, running: false, products, warnings: [], ...more
});

test('a pass with a mesh only offers the model', () => {
  const list = offers(summary([product('mesh')]));
  assert.deepEqual(list.map((o) => o.label), ['Mesh']);
  assert.equal(firstShown(list), 'mesh');
});

test('the switch keeps its order: model, points, splat', () => {
  assert.deepEqual(offers(summary([product('points'), product('mesh')])).map((o) => o.label), ['Mesh', 'Points']);
});

test('a failed splat stays in the switch and says why', () => {
  const list = offers(summary([product('mesh'), product('splat', 'failed', { error: 'out of memory' })]));
  assert.equal(list[1].note, 'Splat failed: out of memory');
  assert.equal(firstShown(list), 'mesh');
  assert.equal(offers(summary([product('points', 'running')]))[0].note, 'Points are being made');
});

test('a pass with no product offers none', () => {
  assert.deepEqual(offers(summary([])), []);
  assert.equal(firstShown([]), null);
});

test('the full original is offered with its size', () => {
  const [splat] = offers(summary([product('splat', 'ready', { full_bytes: 387_000_000 })]));
  assert.equal(fullLabel(splat), 'Load the full splat · 387 MB');
});

const photographs = { made_at: null, sent: 155, placed: 139, added: 0, removed: 0, unplaced: [] };

test("the summary line says how many were placed and where the size comes from", () => {
  assert.equal(summaryLine({ scale: { state: 'arbitrary' } }, null, photographs), '139 of 155 photographs placed · size unknown');
  assert.equal(
    summaryLine({ scale: { state: 'metric-from-priors' }, registration: { photos: 12, registered: 11 } }, null, null),
    "11 of 12 photographs placed · size from the phone's positions"
  );
  assert.equal(summaryLine({ scale: { state: 'arbitrary' } }, { state: 'from-reference', checked: false }, null), 'size from a given distance');
  assert.equal(sizeWords('scaled-by-markers'), 'sized from markers');
  assert.equal(sizeWords('scaled-by-markers', true), 'sized from markers');
  assert.equal(sizeWords('metric-checked'), 'size checked');
  assert.equal(summaryLine(null, null, photographs), '');
});

test("a pass at the phone's positions is shown in the Studio's own line", () => {
  const line = '102 of 102 photographs used · positions from the phone · about 7.4 × 7.0 × 3.1 m';
  const sheet = { scale: { state: 'metric-from-priors' }, registration: { photos: 102, registered: 102 } };
  assert.equal(summaryLine(sheet, null, null, line), line);
});

test("the pass's date is a day and a time", () => {
  assert.equal(madeWords('2026-12-23T14:05:00Z', 'UTC'), '23 Dec 14:05');
  assert.equal(madeWords('not a date'), '');
});

test('warnings: out of date first, then what failed', () => {
  const got = warningLines(summary([], { photographs: { ...photographs, added: 1, removed: 2 }, warnings: ['Splat failed: no node'] }));
  assert.deepEqual(got, ['Out of date: 1 photograph added, 2 deleted or rejected since', 'Splat failed: no node']);
  assert.deepEqual(warningLines(summary([], { photographs })), []);
});

test('a not-placed row has its photograph, its name and one sentence', () => {
  const rows = unplacedRows({
    ...photographs,
    unplaced: [
      { run_id: 'run-1', photo_id: '000004.jpg', name: 'IMG_4.jpg', said: 'It is blurred.' },
      { run_id: 'run-1', photo_id: '000005.jpg' }
    ]
  });
  assert.deepEqual(rows[0], { key: 'run-1/000004.jpg', run: 'run-1', photo: '000004.jpg', name: 'IMG_4.jpg', said: 'It is blurred.' });
  assert.equal(rows[1].name, '000005.jpg');
  assert.equal(rows[1].said, 'The pass does not say why.');
});

test('a project with no full pass says so, with the preview if there is one', () => {
  assert.deepEqual(noPassLines(summary([], { pass: null })), ['No full pass yet']);
  assert.deepEqual(noPassLines(summary([], { pass: null, running: true, preview: { photos: 12, registered: 9 } })), [
    'No full pass yet', 'A full pass is running', 'Preview: 9 of 12 photographs placed'
  ]);
});

test('the box of a cloud leaves its stray points out', () => {
  const head = new TextEncoder().encode(
    'ply\nformat binary_little_endian 1.0\nelement vertex 101\nproperty float x\nproperty float y\nproperty float z\nproperty uchar red\nend_header\n'
  );
  const buf = new Uint8Array(head.length + 101 * 13);
  buf.set(head);
  const view = new DataView(buf.buffer, head.length);
  for (let i = 0; i < 101; i += 1) for (let a = 0; a < 3; a += 1) view.setFloat32(i * 13 + a * 4, i === 100 ? 1000 : i / 100, true);
  const box = plyBox(buf.buffer)!;
  assert.ok(box.min[0] > 0.04 && box.max[0] < 0.96);
  assert.equal(plyBox(new TextEncoder().encode('nothing').buffer), null);
  const [a, b] = framing(box);
  assert.ok(a[0] < b[0] && a[1] === b[1]);
});

test("the box of a mesh is in the scene's z-up frame, through a node's scale and shift", () => {
  const doc = JSON.stringify({
    nodes: [{ mesh: 0, translation: [1, 2, 3], scale: [0.5, 0.5, 0.5] }],
    meshes: [{ primitives: [{ attributes: { POSITION: 0 } }] }],
    accessors: [{ bufferView: 0, componentType: 5123, count: 2 }],
    bufferViews: [{ byteStride: 8 }]
  });
  const json = new TextEncoder().encode(doc.padEnd(Math.ceil(doc.length / 4) * 4));
  const buf = new ArrayBuffer(20 + json.length + 8 + 16);
  const view = new DataView(buf);
  view.setUint32(0, 0x46546c67, true);
  view.setUint32(12, json.length, true);
  new Uint8Array(buf, 20).set(json);
  [0, 0, 0, 0, 20, 40, 60, 0].forEach((v, i) => view.setUint16(20 + json.length + 8 + i * 2, v, true));
  const box = glbBox(buf)!;
  assert.deepEqual(box.min, [1, -33, 2]);
  assert.equal(glbBox(new ArrayBuffer(4)), null);
});

test('a double tap is two near taps in quick succession', () => {
  const first = { x: 100, y: 100, t: 1000 };
  assert.ok(isDoubleTap(first, { x: 110, y: 100, t: 1200 }));
  assert.ok(!isDoubleTap(first, { x: 110, y: 100, t: 1500 }));
  assert.ok(!isDoubleTap(first, { x: 200, y: 100, t: 1200 }));
  assert.ok(!isDoubleTap(null, first));
});

test('a light copy is marked as one, with the full one and its size', () => {
  const list = offers(summary([
    product('mesh', 'ready', { full_bytes: 164_000_000, path: 'p' }),
    product('points', 'ready', { full_bytes: 24_000_000, path: 'p' }),
    product('splat')
  ]));
  assert.deepEqual(list.map(lightLabel), [
    'Light copy · load the full mesh, 164 MB',
    'Light copy · load the full points, 24 MB',
    'Light copy'
  ]);
  assert.equal(refusedWords('out of memory'), 'The light copy could not be made: out of memory');
});

test("the phone's pages are bare: no bars, keys or command palette", () => {
  assert.ok(isBare('/phone/projects/prj-1'));
  assert.ok(!isBare('/'));
  assert.ok(!isBare('/projects/prj-1'));
  assert.ok(!isBare('/phones'));
});

test('the limits of a pass are listed as the datasheet says them', () => {
  assert.deepEqual(limitsOf({ limits: ['Size unknown.', 3, ''] }), ['Size unknown.']);
  assert.deepEqual(limitsOf({}), []);
  assert.deepEqual(limitsOf(null), []);
  assert.equal(limitsWords(1), '1 thing this model does not know');
  assert.equal(limitsWords(3), '3 things this model does not know');
});

test('a GPS-sized model is said to be sized from GPS on the phone', () => {
  assert.equal(sizeWords('metric-from-priors', false, true), "size from the photographs' GPS");
  assert.equal(sizeWords('scaled-by-markers', false, true), 'sized from markers');
  const sheet = { scale: { state: 'metric-from-priors', gps: { usable: true } } };
  assert.equal(summaryLine(sheet, null, null), "size from the photographs' GPS");
  assert.equal(summaryLine(sheet, { state: 'metric-from-priors', checked: false, gps: false }, null), "size from the phone's positions");
});

test("products have the Studio's names, and a viewing copy is not called the full one", () => {
  const list = offers(summary([
    product('mesh', 'ready', { kind: 'mesh_dense', viewing: true, full_bytes: 34_000_000, path: 'p' }),
    product('splat', 'ready', { kind: 'splat', carried: true })
  ]));
  assert.deepEqual(list.map((o) => o.label), ['Dense mesh', 'Splat']);
  assert.equal(lightLabel(list[0]), 'Light copy · load the viewing copy of the dense mesh, 34 MB');
  assert.equal(fullLabel(list[0]), 'Load the viewing copy of the dense mesh · 34 MB');
  assert.equal(offers(summary([product('mesh', 'ready', { kind: 'mesh_textured' })]))[0].label, 'Textured mesh');
  assert.equal(carriedWords(list[1]), 'Splat from an earlier pass');
  assert.equal(carriedWords(list[0]), '');
});

test('a failed product names the step that failed', () => {
  const [points] = offers(summary([product('points', 'failed', { step: 'dense', error: 'out of memory' })]));
  assert.equal(points.note, 'Dense mesh failed: out of memory');
});

test('a pass of cameras only says what it is', () => {
  assert.equal(
    bareWords(3),
    'Cameras only: where 3 photographs were taken, and the points they share. No mesh or splat was made. Add one in the Studio.'
  );
  assert.equal(bareWords(0), 'This pass has no product to show. Add one in the Studio.');
});

test('a model is first seen from the side the photographs were taken from', () => {
  const box = { min: [-1, -1, -1] as [number, number, number], max: [1, 1, 1] as [number, number, number] };
  // Three level photographs from +x, looking back along -x.
  const camera = (y: number) => ({
    run_id: 'r', photo_id: `${y}`, position: [5, y, 0] as [number, number, number],
    rotation: [[0, 0, -1], [1, 0, 0], [0, -1, 0]], width: 4, height: 3, fx: 3, fy: 3, cx: 2, cy: 1.5, model: 'PINHOLE', upright: true
  });
  const from = openFrom([camera(-1), camera(0), camera(1)], box, true);
  assert.ok(from[0] > 0.9 && Math.abs(from[1]) < 1e-6 && from[2] > 0.3);
  assert.deepEqual(openFrom([], box, true), [0.9, -1.3, 1.2]);
});
