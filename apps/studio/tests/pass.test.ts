import { test } from 'node:test';
import assert from 'node:assert/strict';
import { drawnCameras, drawnGaps, drawnPoints, ownPass, passCamera, splatStands, standCamera, passStanding, fitPhoto, textureCorners, waitingFor, noPreview, passWalk, type PassView } from '../src/lib/pass.ts';
import type { Camera, Gap, JobStage } from '../src/lib/api.ts';

// Looking along +y from (1, 2, 3), the image's top to +z: camera-to-world, columns right, down, forward.
const camera = {
  run_id: 'r', photo_id: '000001.jpg', position: [1, 2, 3], rotation: [[1, 0, 0], [0, 0, 1], [0, -1, 0]],
  width: 400, height: 600, fx: 500, fy: 500, cx: 200, cy: 300, model: 'PINHOLE', upright: true
} as PassView['cameras'][number];
// A quarter turn about z, twice the size, moved along x.
const move = { scale: 2, rotation: [[0, -1, 0], [1, 0, 0], [0, 0, 1]], translation: [10, 0, 0], rms: 0, matched: 3 };
const pass = (over: Partial<PassView> = {}): PassView => ({
  reconstruction: 'rec-1', frame: { name: 'model', up: '+z' }, own_frame: true, cameras: [camera],
  points: [[1, 1, 1, 10, 20, 30]], from_preview: move, ...over
});
const preview = { run_id: 'r', photo_id: 'p', position: { x: 0, y: 0, z: 0 } } as Camera;
const buffer = { xyz: [1, 0, 0], rgb: [5, 6, 7], generation: 4 };
const gap = { id: 'g', kind: 'few_photos', region: { shape: 'sphere', centre: [1, 0, 1], radius: 0.5 } } as Gap;

test("the pass's camera in the preview's wire form: the same axes, as a quaternion", () => {
  const got = passCamera(camera);
  assert.deepEqual(got.position, { x: 1, y: 2, z: 3 });
  assert.deepEqual(got.intrinsics, { fx: 500, fy: 500, cx: 200, cy: 300, width: 400, height: 600 });
  const { x, y, z, w } = got.orientation!;
  // The quaternion turns the camera's forward (+z) to the world's +y and its down to -z.
  const turn = (v: number[]) => {
    const t = [2 * (y * v[2] - z * v[1]), 2 * (z * v[0] - x * v[2]), 2 * (x * v[1] - y * v[0])];
    return [v[0] + w * t[0] + (y * t[2] - z * t[1]), v[1] + w * t[1] + (z * t[0] - x * t[2]), v[2] + w * t[2] + (x * t[1] - y * t[0])].map((n) => Math.round(n * 1e6) / 1e6 + 0);
  };
  assert.deepEqual(turn([0, 0, 1]), [0, 1, 0]);
  assert.deepEqual(turn([0, 1, 0]), [0, 0, -1]);
  assert.equal(got.upright, true);
  assert.equal(got.registered, true);
});

test('a pass in a frame of its own draws its cameras, its points and the gaps moved onto them', () => {
  const p = pass();
  assert.equal(drawnCameras(p, [preview])[0].photo_id, '000001.jpg');
  const points = drawnPoints(p, buffer);
  assert.deepEqual([points.xyz, points.rgb], [[1, 1, 1], [10, 20, 30]]);
  assert.ok(points.generation < 0, 'never taken for a buffer of the preview');
  const [moved] = drawnGaps(p, [gap]).gaps;
  assert.deepEqual(moved.region, { shape: 'sphere', centre: [10, 2, 2], radius: 1 });
  assert.equal(drawnGaps(p, [gap]).hidden, false);
});

test("without the pass's points the preview's are moved onto the pass", () => {
  assert.deepEqual(drawnPoints(pass({ points: null }), buffer).xyz, [10, 2, 0]);
});

test('with no way from the preview, its layers are not drawn in the wrong place', () => {
  const p = pass({ from_preview: null, points: null });
  assert.deepEqual(drawnGaps(p, [gap]), { gaps: [], hidden: true });
  assert.deepEqual(drawnPoints(p, buffer).xyz, []);
});

test("a phone's pass, a pass with no cameras and the preview itself are drawn as before", () => {
  const posed = pass({ own_frame: false, from_preview: { ...move, scale: 1 } });
  for (const p of [null, posed, pass({ cameras: [] })]) {
    const cams = [preview];
    const gaps = [gap];
    assert.equal(ownPass(p), null);
    assert.equal(drawnCameras(p, cams), cams);
    assert.equal(drawnPoints(p, buffer), buffer);
    assert.deepEqual(drawnGaps(p, gaps), { gaps, hidden: false });
    assert.equal(drawnGaps(p, gaps).gaps, gaps);
  }
});

test('the splat is looked at from a photograph whenever the cameras drawn share its frame', () => {
  assert.equal(splatStands(pass(), null), true);
  assert.equal(splatStands(pass({ own_frame: false }), null), true);
  // A photo-only pass that brought no cameras: the preview's poses mean nothing in it.
  assert.equal(splatStands(pass({ cameras: [] }), null), false);
  // A Studio that does not answer for cameras: what the datasheet says, as before.
  assert.equal(splatStands(null, 'prior'), true);
  assert.equal(splatStands(null, null), false);
});

test("a picture turned upright is turned back onto a camera that is in the stored pixels", () => {
  // Image corners of the camera: top left, top right, bottom right, bottom left.
  assert.deepEqual(textureCorners(0), [[0, 1], [1, 1], [1, 0], [0, 0]]);
  // The thumbnail was turned 90 degrees clockwise: the stored top left is now its top right.
  assert.deepEqual(textureCorners(90), [[1, 1], [1, 0], [0, 0], [0, 1]]);
});

test('a chosen photograph is stood at by the pass camera, or not at all', () => {
  const sent = { made_at: null, stored: 2, sent: 2, placed: 1, added: 0, removed: 0, runs: [], unplaced: [{ run_id: 'r', photo_id: 'p', name: 'p' }] };
  const posed = { ...preview, orientation: { x: 0, y: 0, z: 0, w: 1 } } as Camera;
  const own = pass({ photographs: sent });
  assert.deepEqual(standCamera(own, posed, 'r/000001.jpg')?.position, { x: 1, y: 2, z: 3 });
  // The preview placed it, the pass did not: its pose is in another frame.
  assert.equal(standCamera(own, posed, 'r/p'), null);
  const shared = pass({ own_frame: false, photographs: sent });
  assert.equal(standCamera(shared, posed, 'r/p'), null);
  assert.equal(standCamera({ ...shared, photographs: null }, posed, 'r/p'), posed);
  assert.equal(standCamera(null, posed, 'r/p'), posed);
  assert.equal(standCamera(null, null, 'r/p'), null);
});

test('Fit in the splat goes to the chosen photograph when the pass placed it, else as before', () => {
  const posed = { ...preview, orientation: { x: 0, y: 0, z: 0, w: 1 } } as Camera;
  assert.equal(fitPhoto(pass(), posed, 'r/000001.jpg', 'r/last'), 'r/000001.jpg');
  assert.equal(fitPhoto(pass(), posed, 'r/p', 'r/last'), 'r/last');
  assert.equal(fitPhoto(pass(), null, null, 'r/last'), 'r/last');
});

test('the photograph panel says why the pass left one out, or how surely it placed it', () => {
  const photographs = {
    made_at: null, stored: 2, sent: 2, placed: 1, added: 0, removed: 0, runs: [],
    unplaced: [{ run_id: 'r', photo_id: 'u', name: 'u', said: 'Blurred' }],
    relaxed: [{ run_id: 'r', photo_id: 'v' }]
  };
  const got = pass({ photographs });
  assert.deepEqual(passStanding(got, 'r/u'), { missed: true, said: 'Blurred', relaxed: false });
  assert.deepEqual(passStanding(got, 'r/v'), { missed: false, said: '', relaxed: true });
  assert.deepEqual(passStanding(null, 'r/u'), { missed: false, said: '', relaxed: false });
});

test('a job that waits for a node that does not exist says what it waits for', () => {
  const stages = [
    { stage: 'sfm/colmap', state: 'done', attempts: 1 },
    { stage: 'mesh/openmvs', state: 'waiting for a node', attempts: 0, blocked: true, reason: 'waiting: mesh/openmvs needs 44 GB for 500 photographs; x3 allows 24 GB' },
    { stage: 'datasheet/full', state: 'waiting', attempts: 0 }
  ] as JobStage[];
  assert.deepEqual(waitingFor(stages), ['Waiting: the mesh needs 44 GB for 500 photographs; x3 allows 24 GB']);
  assert.deepEqual(waitingFor([stages[0]]), []);
});

test('without a preview the timeline walks the full pass, run by run, the unplaced among them', () => {
  const cam = (run_id: string, photo_id: string) => ({ run_id, photo_id, position: [0, 0, 0] as [number, number, number], rotation: [[1, 0, 0], [0, 1, 0], [0, 0, 1]], width: 40, height: 30, fx: 1, fy: 1, cx: 20, cy: 15, model: 'PINHOLE', upright: true });
  const view = { cameras: [cam('b', '2'), cam('a', '3'), cam('b', '1')], photographs: { unplaced: [{ run_id: 'a', photo_id: '1', name: 'x' }] } } as unknown as PassView;
  assert.equal(noPreview(view, 0, false), true);
  assert.equal(noPreview(view, 3, false), false);
  assert.equal(noPreview(view, 0, true), false);
  assert.equal(noPreview(null, 0, false), false);
  const walk = passWalk(view, ['b', 'a']);
  assert.deepEqual(walk.map((c) => `${c.run_id}/${c.photo_id}`), ['b/1', 'b/2', 'a/1', 'a/3']);
  assert.deepEqual(walk.map((c) => !!c.position), [true, true, false, true]);
});
