import { test } from 'node:test';
import assert from 'node:assert/strict';
import { flat, fromEngine, fromGps, median, scaleBar, scaleShort, standFor, stat, when, shortCount } from '../src/lib/stats.ts';
import type { Camera, Gap } from '../src/lib/api.ts';

test('stat gives the nearest-rank median, p95 and maximum', () => {
  const s = stat([5, 1, 4, 2, 3]);
  assert.deepEqual(s, { n: 5, median: 3, p95: 5, max: 5 });
  assert.equal(stat([]), null);
});

test("the engine's seconds become milliseconds", () => {
  assert.deepEqual(fromEngine({ n: 2, median_s: 0.01, p95_s: 0.05, max_s: 0.1 }), { n: 2, median: 10, p95: 50, max: 100 });
  assert.equal(fromEngine(null), null);
});

test('median of an even sample takes the upper middle', () => {
  assert.equal(median([4, 1, 3, 2]), 3);
  assert.equal(median([]), null);
});

test('the scale bar takes the longest round length under the limit', () => {
  // 1 cm a pixel: 120 px is 1.2 m, so 1 m at 100 px.
  assert.deepEqual(scaleBar(0.01), { px: 100, label: '1 m' });
  // 1 mm a pixel: 12 cm fits, so 10 cm at 100 px.
  const b = scaleBar(0.001)!;
  assert.equal(b.label, '10 cm');
  assert.ok(Math.abs(b.px - 100) < 1e-9);
  assert.equal(scaleBar(0), null);
});

test('every scale state has a short form, never a fake metre', () => {
  assert.equal(scaleShort('metric-from-priors'), "Size from the phone's positions");
  assert.equal(scaleShort('metric-from-priors', true), "Size from the photographs' GPS");
  assert.equal(scaleShort('scaled-by-markers', true), 'Sized from markers');
  assert.equal(scaleShort('scaled-by-markers'), 'Sized from markers');
  assert.equal(scaleShort('from-markers'), 'Sized from markers');
  assert.equal(scaleShort('metric'), 'In metres');
  assert.equal(scaleShort('arbitrary'), 'Size unknown');
});

const cam = (id: string, x: number): Camera => ({
  photo_id: id,
  run_id: 'r',
  registered: false,
  position: { x, y: 0, z: 0 },
  orientation: { x: 0, y: 0, z: 0, w: 1 },
  direction: 'camera_to_world',
  intrinsics: { fx: 1, fy: 1, cx: 0, cy: 0, width: 1, height: 1 }
});

test('the place to stand is the nearest photograph taken', () => {
  const g: Gap = { id: 'g', kind: 'far', region: { shape: 'sphere', centre: [2.2, 0, 0], radius: 0.5 } };
  const s = standFor(g, [cam('a', 0), cam('b', 2), { ...cam('c', 3), position: null }]);
  assert.equal(s?.cam.photo_id, 'b');
  assert.ok(Math.abs(s!.distance - 0.2) < 1e-9);
  assert.equal(standFor({ id: 'x', kind: 'far' }, [cam('a', 0)]), null);
});

test('a nested document flattens to dotted rows', () => {
  assert.deepEqual(flat({ scale: { state: 'arbitrary' }, list: [1, 2], n: 3 }), [
    ['scale.state', 'arbitrary'],
    ['list', '1; 2'],
    ['n', '3']
  ]);
});

test('times are told by calendar day, not by 24 hours', () => {
  const now = new Date(2026, 11, 23, 11, 30).getTime();
  assert.match(when(new Date(2026, 11, 23, 0, 5).toISOString(), now), /^today/);
  assert.equal(when(new Date(2026, 11, 22, 23, 23).toISOString(), now), 'yesterday');
  assert.equal(when(new Date(2026, 11, 20, 12, 0).toISOString(), now), '3 days ago');
});

test('a size is GPS only where the scale answer says so, or without one the datasheet', () => {
  const sheet = { scale: { gps: { usable: true } } };
  assert.equal(fromGps({ gps: true }), true);
  assert.equal(fromGps({ gps: false }, sheet), false);
  assert.equal(fromGps(null, sheet), true);
  assert.equal(fromGps(null, { scale: { gps: { usable: false } } }), false);
  assert.equal(fromGps(null, null), false);
});

test('a count of a million or more is shortened, a smaller one is exact', () => {
  assert.equal(shortCount(14_184_821), '14.2 M');
  assert.equal(shortCount(1_000_000), '1.0 M');
  assert.equal(shortCount(999_999), (999_999).toLocaleString());
});
