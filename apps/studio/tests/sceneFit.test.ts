import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fitDistance, trimmedBox, viewDirection, FILL, LOW, POLE, type Shot } from '../src/lib/sceneFit.ts';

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

const RAD = Math.PI / 180;
const room = { min: [-5, -5, 0] as V3, max: [5, 5, 3] as V3 };
/** A photograph from `at` looking at `target`. */
const shot = (at: V3, target: V3): Shot => {
  const d: V3 = [target[0] - at[0], target[1] - at[1], target[2] - at[2]];
  const n = Math.hypot(...d);
  return { position: at, forward: [d[0] / n, d[1] / n, d[2] / n] };
};
/** Around the z axis, `degrees` from -y, at a radius and a height. */
const ring = (count: number, degrees: number, radius: number, z: number): V3[] =>
  Array.from({ length: count }, (_, i) => {
    const t = (-degrees / 2 + (degrees * i) / (count - 1)) * RAD;
    return [radius * Math.sin(t), -radius * Math.cos(t), z];
  });
const lift = (d: V3) => Math.asin(d[2] / Math.hypot(...d)) / RAD;
const near = (got: number, want: number) => assert.ok(Math.abs(got - want) < 0.5, `${got} is not ${want}`);

test('a wall photographed from one side opens from that side, a little above', () => {
  // The side today's direction does not see.
  const wall = { min: [-10, -0.5, 0] as V3, max: [10, 0.5, 6] as V3 };
  const shots = [-8, -4, 0, 4, 8].map((x) => shot([x, 12, 1.6], [x, 0, 1.6]));
  const d = viewDirection(shots, wall, up)!;
  near(d[0], 0);
  assert.ok(d[1] > 0.9);
  near(lift(d), LOW);
  // By position alone, where no viewing direction is known.
  const placed = viewDirection(shots.map((s) => ({ position: s.position })), wall, up)!;
  assert.ok(placed[1] > 0.9 && placed[2] > 0);
});

test('a half circle is a side and three quarters of one goes round', () => {
  const at = (degrees: number) => viewDirection(ring(19, degrees, 8, 1).map((p) => shot(p, [0, 0, 1])), room, up);
  assert.ok(at(180)![1] < -0.9);
  assert.equal(at(270), null);
});

test('an object on a table photographed all round keeps the usual direction', () => {
  const object = { min: [-0.2, -0.2, 0] as V3, max: [0.2, 0.2, 0.3] as V3 };
  assert.equal(viewDirection(ring(36, 350, 1, 0.8).map((p) => shot(p, [0, 0, 0.1])), object, up), null);
});

test('a room: looking out all round keeps the usual direction, one wall is looked at from inside', () => {
  const outward = ring(24, 345, 1, 1.5).map((p) => shot(p, [p[0] * 9, p[1] * 9, 1.5]));
  assert.equal(viewDirection(outward, room, up), null);
  // Cameras near the far wall looking at it: they stand on its side of nothing, their gaze says it.
  const oneWall = [-2, 0, 2].map((x) => shot([x, 3, 1.5], [x, 5, 1.5]));
  const d = viewDirection(oneWall, room, up)!;
  assert.ok(d[1] < -0.9 && d[2] > 0);
});

test('a drone looking down keeps the usual direction; an oblique flight from one side is taken', () => {
  const field = { min: [-50, -50, 0] as V3, max: [50, 50, 5] as V3 };
  const grid: V3[] = [-30, 0, 30].flatMap((x) => [-30, 0, 30].map((y): V3 => [x, y, 80]));
  assert.equal(viewDirection(grid.map((p) => shot(p, [p[0], p[1], 0])), field, up), null);
  // 45 degrees down, looking south: the viewer stands to the north, at the flight's own angle.
  const oblique = grid.map((p) => shot(p, [p[0], p[1] - 80, 0]));
  const d = viewDirection(oblique, field, up)!;
  assert.ok(d[1] > 0);
  near(lift(d), 45);
});

test('a view from below only when every photograph was under the model', () => {
  const ceiling = { min: [-5, -5, 2.9] as V3, max: [5, 5, 3] as V3 };
  const straight = [-2, 0, 2].map((x) => shot([x, 0, 1.5], [x, 0, 3]));
  assert.ok(lift(viewDirection(straight, ceiling, up)!) < 0);
  // Looking up at a wall from the ground, level with its base: not from below the horizon.
  const wall = { min: [-5, -0.5, 0] as V3, max: [5, 0.5, 10] as V3 };
  const upward = [-2, 0, 2].map((x) => shot([x, -6, 1.6], [x, 0, 6]));
  near(lift(viewDirection(upward, wall, up)!), LOW);
});

test('no photograph, one or two keep the usual direction', () => {
  const one = shot([0, 9, 1], [0, 0, 1]);
  assert.equal(viewDirection([], room, up), null);
  assert.equal(viewDirection([one], room, up), null);
  assert.equal(viewDirection([one, one], room, up), null);
});

test('with no known up the side is still taken, clear of the axis the view turns around', () => {
  // The frame of a camera solve with no up: the first camera looks along +z, the wall lies ahead.
  const wall = { min: [-10, -5, 9] as V3, max: [10, 5, 11] as V3 };
  const d = viewDirection([-4, 0, 4].map((x) => shot([x, 0, 0], [x, 0, 10])), wall, null)!;
  near(lift(d), -POLE);
  const level = viewDirection([-4, 0, 4].map((x) => shot([x, 9, 10], [x, 0, 10])), wall, null)!;
  near(lift(level), 0);
  assert.ok(level[1] > 0.99);
});
