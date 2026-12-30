import { test } from 'node:test';
import assert from 'node:assert/strict';
import { bestStand, cameraSize, fitDistance, keptStand, photoFov, refit, trimmedBox, viewDirection, FILL, LOW, POLE, type Shot, type Stand } from '../src/lib/sceneFit.ts';
import { passCamera, standOf } from '../src/lib/pass.ts';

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

test("a pass with a frame of its own is framed whole when it arrives, whatever was framed before", () => {
  // The preview placed four photographs and was framed; then the pass's cameras replace them.
  const early = refit({ frame: 'preview', placed: 0 }, 'preview', 4);
  assert.equal(early.how, 'grown');
  const pass = refit(early.framed, 'rec-1', 4);
  assert.equal(pass.how, 'whole');
  assert.equal(refit(pass.framed, 'rec-1', 4).how, 'once');
  // What the preview places meanwhile is not what is drawn.
  assert.equal(refit(pass.framed, 'rec-1', 40).how, 'once');
  // Another pass brings another frame.
  assert.equal(refit(pass.framed, 'rec-2', 4).how, 'whole');
});

test('the preview is framed again as it doubles, up to 64 photographs', () => {
  let framed = { frame: 'preview', placed: 0 };
  const hows = [1, 2, 3, 4, 8, 64, 200].map((n) => {
    const got = refit(framed, 'preview', n);
    framed = got.framed;
    return got.how;
  });
  assert.deepEqual(hows, ['once', 'grown', 'once', 'grown', 'grown', 'grown', 'once']);
});

test('cameras are drawn at a size seen in the whole, and smaller where they stand close', () => {
  const ring = (n: number, r: number): V3[] => Array.from({ length: n }, (_, i) => [r * Math.cos((2 * Math.PI * i) / n), r * Math.sin((2 * Math.PI * i) / n), 1]);
  // 38 cameras in a model 52 units across: not the room's half unit at most.
  const sparse = cameraSize(ring(38, 9), 52);
  assert.ok(sparse > 0.6 && sparse <= 52 * 0.04, `${sparse}`);
  const crowded = cameraSize(ring(400, 9), 52);
  assert.equal(crowded, 52 * 0.012);
  assert.equal(cameraSize([[0, 0, 0]], 10), 10 * 0.04);
});

/** A camera at `position` looking at `at`, level, with a lens 90 degrees wide and high. */
function stand(key: string, position: V3, at: V3): Stand {
  const unit = (v: V3): V3 => v.map((c) => c / Math.hypot(...v)) as V3;
  const cross = (a: V3, b: V3): V3 => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const forward = unit([at[0] - position[0], at[1] - position[1], at[2] - position[2]]);
  const right = unit(cross(forward, Math.abs(forward[2]) > 0.99 ? [0, 1, 0] : [0, 0, 1]));
  return { key, position, forward, right, down: cross(forward, right), half: [1, 1] };
}

// A tray two units wide with cameras above it, one unit up.
const tray: number[] = [];
for (let x = -1; x <= 1; x += 0.1) for (let y = -1; y <= 1; y += 0.1) tray.push(x, y, 0);
const above = [-0.4, 0, 0.4].flatMap((x) => [-0.4, 0, 0.4].map((y) => stand(`above ${x} ${y}`, [x, y, 1.5], [x * 0.5, y * 0.5, 0])));

test('a splat is first seen from a photograph that sees much of the subject, not from the last taken', () => {
  const away = stand('looks away', [0, 0, 1.5], [0, 0, 5]);
  const past = stand('looks past', [0.4, 0.4, 1.5], [4, 4, 1]);
  assert.match(bestStand([away, ...above, past], tray)!, /^above /);
  // Of two that see all of it, the one that has it in the middle of the picture.
  assert.equal(bestStand([stand('to the side', [0, 0, 2.5], [0.9, 0, 0]), stand('centred', [0, 0, 2.5], [0, 0, 0])], tray), 'centred');
});

test('a photograph far from all the others is not stood at, though it sees everything', () => {
  const far = stand('far', [0, -9, 9], [0, 0, 0]);
  assert.match(bestStand([far, ...above], tray)!, /^above /);
});

test('a few stray points do not make the subject, and without points there is no choice', () => {
  const strays = [...tray, 50, 50, 50, 60, 60, 60, -70, 0, 40];
  assert.equal(bestStand(above, strays), bestStand(above, tray));
  assert.equal(bestStand(above, []), null);
  assert.equal(bestStand([], tray), null);
});

test('a camera of a pass is read with its own axes', () => {
  // Turned 90 degrees about z after looking along +y: the columns of camera to world.
  const rotation = [[0, 0, -1], [1, 0, 0], [0, -1, 0]];
  const got = standOf(passCamera({ run_id: 'r', photo_id: 'p', position: [1, 2, 3], rotation, width: 400, height: 200, fx: 100, fy: 100, cx: 200, cy: 100, model: 'PINHOLE', upright: true }))!;
  const round = (v: number[]) => v.map((n) => Math.round(n * 1e6) / 1e6 + 0);
  assert.deepEqual(got.position, [1, 2, 3]);
  assert.deepEqual(round(got.right), [0, 1, 0]);
  assert.deepEqual(round(got.down), [0, 0, -1]);
  assert.deepEqual(round(got.forward), [-1, 0, 0]);
  assert.deepEqual(got.half, [2, 1]);
});

test('of many photographs over a tray, the one stood at has the middle of it in its picture', () => {
  // Cameras close above a tray wider than one picture, each tilted a little towards its side: a
  // slanted one holds more of the floor than a straight one, and the middle of the tray at its edge.
  const many: Stand[] = [];
  for (let i = 0; i < 15; i += 1)
    for (let j = 0; j < 15; j += 1) {
      const [x, y] = [(i / 14) * 1.6 - 0.8, (j / 14) * 1.6 - 0.8];
      many.push({ ...stand(`${i} ${j}`, [x, y, 1.2], [x * 0.4 + 0.01, y * 0.4 + 0.01, 0]), half: [0.67, 0.5] });
    }
  const best = many.find((s) => s.key === bestStand(many, tray))!;
  const v = best.position.map((c) => -c);
  const along = (axis: V3) => v[0] * axis[0] + v[1] * axis[1] + v[2] * axis[2];
  const off = Math.max(Math.abs(along(best.right) / along(best.forward) / best.half[0]), Math.abs(along(best.down) / along(best.forward) / best.half[1]));
  assert.ok(off < 0.35, `${best.key}: ${off.toFixed(2)}`);
});

test('the camera size of a large set is not every camera against every other', () => {
  let read = 0;
  const many = Array.from({ length: 4000 }, (_, i) => {
    const x = i % 100;
    return Object.defineProperty([0, Math.floor(i / 100), 0] as unknown as V3, 0, { get: () => ((read += 1), x) });
  });
  // Neighbours one apart: eight tenths of that, within the bounds of a diagonal of 40.
  assert.equal(cameraSize(many, 40), 0.8);
  assert.ok(read < 4000 * 1000, `${read} reads`);
});

test('the photograph to look from is chosen once for a product that is loaded', () => {
  const kept = keptStand();
  const asked: string[] = [];
  const choose = (key: string | null) => () => (asked.push(String(key)), key);
  // Nothing to choose from yet: asked again.
  assert.equal(kept('rec-a', choose(null)), null);
  assert.equal(kept('rec-a', choose('first')), 'first');
  assert.equal(kept('rec-a', choose('better, of the photographs since')), 'first');
  assert.equal(kept('rec-b', choose('other')), 'other');
  assert.deepEqual(asked, ['null', 'first', 'other']);
});

test('a view from a photograph holds all of it where the principal point is off the middle', () => {
  // The middle of an 800 x 600 photograph is (400, 300).
  const k = { fx: 1000, fy: 1000, cx: 480, cy: 260, width: 800, height: 600 };
  for (const aspect of [0.5, 16 / 9]) {
    for (const turned of [false, true]) {
      const half = Math.tan(photoFov(k, aspect, turned) / 2);
      for (const u of [0, k.width]) {
        for (const v of [0, k.height]) {
          const [x, y] = [Math.abs(u - k.cx) / k.fx, Math.abs(v - k.cy) / k.fy];
          const [across, up] = turned ? [y, x] : [x, y];
          assert.ok(up <= half + 1e-12 && across <= half * aspect + 1e-12, `${u},${v} ${aspect} ${turned}`);
        }
      }
    }
  }
  const middle = { ...k, cx: 400, cy: 300 };
  assert.ok(Math.abs(Math.tan(photoFov(middle, 4, false) / 2) - 0.3) < 1e-12);
});
