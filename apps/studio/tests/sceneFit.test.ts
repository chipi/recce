import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fitDistance, trimmedBox, FILL } from '../src/lib/sceneFit.ts';

type V3 = [number, number, number];
const dir: V3 = [0.9, -1.3, 1.2];
const up: V3 = [0, 0, 1];
const vfov = (50 * Math.PI) / 180;

/** Each corner's place in the view, as a share of its half width and half height. */
function shares(box: { min: V3; max: V3 }, d: number, aspect: number): [number, number][] {
  const n = Math.hypot(...dir);
  const back: V3 = [dir[0] / n, dir[1] / n, dir[2] / n];
  const cross = (a: V3, b: V3): V3 => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const dot = (a: V3, b: V3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  let right = cross(up, back);
  const rn = Math.hypot(...right);
  right = [right[0] / rn, right[1] / rn, right[2] / rn];
  const above = cross(back, right);
  const centre: V3 = [0, 1, 2].map((i) => (box.min[i] + box.max[i]) / 2) as V3;
  const out: [number, number][] = [];
  for (const x of [box.min[0], box.max[0]])
    for (const y of [box.min[1], box.max[1]])
      for (const z of [box.min[2], box.max[2]]) {
        const c: V3 = [x - centre[0], y - centre[1], z - centre[2]];
        const depth = d - dot(c, back);
        out.push([dot(c, right) / depth / (Math.tan(vfov / 2) * aspect), dot(c, above) / depth / Math.tan(vfov / 2)]);
      }
  return out;
}

test('a flat field seen at a slant is whole in the view and fills it', () => {
  // A park of 380 by 300 m, 60 m high: the fit by a sphere at 0.62 of its distance cut the near edge off.
  const park = { min: [-190, -150, -30] as V3, max: [190, 150, 30] as V3 };
  for (const aspect of [1.25, 0.6]) {
    const d = fitDistance(park, dir, up, vfov, aspect);
    const seen = shares(park, d, aspect);
    const widest = Math.max(...seen.flat().map(Math.abs));
    assert.ok(widest <= FILL + 1e-9, `a corner at ${widest} of the view`);
    assert.ok(widest >= FILL - 1e-6, `the model fills only ${widest} of the view`);
  }
});

test('the box leaves out the far points that made a loading model look tiny', () => {
  const xs = Array.from({ length: 1000 }, (_, i) => i / 10);
  const far = [...xs.slice(0, 990), ...Array(10).fill(90000)];
  const box = trimmedBox(far, xs, xs)!;
  assert.ok(box.max[0] < 100 && box.min[0] >= 0);
  assert.equal(trimmedBox([1, 2], [1, 2], [1, 2]), null);
});
