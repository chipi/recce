import { test } from 'node:test';
import assert from 'node:assert/strict';
import { applyEvent, applyGaps, applySnapshot, emptyPoints, emptyState } from '../src/lib/reducer.ts';
import { rebuildWords } from '../src/lib/stats.ts';
import type { Camera, Sequenced, Snapshot } from '../src/lib/api.ts';

const cam = (id: string, over: Partial<Camera> = {}): Camera => ({
  photo_id: id,
  run_id: 'run-a',
  registered: false,
  placed_by: 'device',
  position: { x: 0, y: 0, z: 0 },
  orientation: { x: 0, y: 0, z: 0, w: 1 },
  direction: 'camera_to_world',
  intrinsics: { fx: 1, fy: 1, cx: 0, cy: 0, width: 1, height: 1 },
  ...over
});

const snapshot = (cams: Camera[], seq: number, points = 0): Snapshot => ({
  seq,
  scale_state: 'metric-from-priors',
  frame: { name: 'arkit', up: '+z' },
  cameras: cams,
  points: { count: points, xyz: Array(points * 3).fill(1), rgb: Array(points * 3).fill(9) }
});

test('photographs keep the order they arrived in, keyed by run and photo', () => {
  const s = emptyState();
  const p = emptyPoints();
  applyEvent(s, p, { type: 'photo_placed', data: { camera: cam('2.png') } });
  applyEvent(s, p, { type: 'photo_placed', data: { camera: cam('1.png') } });
  applyEvent(s, p, { type: 'photo_placed', data: { camera: cam('1.png', { run_id: 'run-b' }) } });
  assert.deepEqual(s.order, ['run-a/2.png', 'run-a/1.png', 'run-b/1.png']);
  assert.deepEqual(s.runs, ['run-a', 'run-b']);
  assert.equal(s.latest, 'run-b/1.png');
});

test('an event the snapshot already holds is skipped by its sequence number', () => {
  const s = emptyState();
  const p = emptyPoints();
  // Events buffered while the snapshot loaded: 3 and 4 are in it, 5 is not.
  const buffered: Sequenced[] = [
    { seq: 3, type: 'photo_confirmed', data: { camera: cam('1.png', { confirmed: true }) } },
    { seq: 4, type: 'points_added', data: { count: 2, xyz: [1, 1, 1, 2, 2, 2], rgb: [0, 0, 0, 0, 0, 0] } },
    { seq: 5, type: 'photo_placed', data: { camera: cam('2.png') } }
  ];
  applySnapshot(s, p, snapshot([cam('1.png', { confirmed: true })], 4, 2));
  for (const e of buffered) applyEvent(s, p, e);
  assert.equal(s.cams['run-a/1.png'].confirmed, true);
  assert.equal(p.xyz.length, 6, 'points the snapshot holds are not appended again');
  assert.deepEqual(s.order, ['run-a/1.png', 'run-a/2.png']);
  assert.equal(s.seq, 5);
});

test('replaying the same events twice changes nothing the second time', () => {
  const s = emptyState();
  const p = emptyPoints();
  const events: Sequenced[] = [
    { seq: 1, type: 'photo_received', data: { photo_id: '1.png' } },
    { seq: 2, type: 'photo_placed', data: { camera: cam('1.png'), latency_ms: 10 } },
    { seq: 3, type: 'points_added', data: { count: 1, xyz: [1, 2, 3], rgb: [4, 5, 6] } }
  ];
  for (const e of events) applyEvent(s, p, e);
  const before = JSON.stringify({ s, p });
  for (const e of events) applyEvent(s, p, e);
  assert.equal(JSON.stringify({ s, p }), before);
  assert.equal(s.received, 1);
});

test('a reset of the whole model asks for the snapshot again', () => {
  const s = emptyState();
  assert.deepEqual(applyEvent(s, emptyPoints(), { type: 'photo_registered', data: { reset: true, new_points: { xyz: [], rgb: [] } } }), {
    resync: true
  });
});

test('a held photograph leaves the list when the images register it', () => {
  const s = emptyState();
  const p = emptyPoints();
  applyEvent(s, p, { type: 'photo_held', data: { photo_id: '1.png', run_id: 'run-a', reason: 'too_few_matches' } });
  applyEvent(s, p, { type: 'photo_held', data: { photo_id: '1.png', run_id: 'run-a', reason: 'too_few_matches' } });
  assert.equal(s.held.length, 1);
  applyEvent(s, p, { type: 'photo_registered', data: { camera: cam('1.png'), new_points: { xyz: [1, 1, 1], rgb: [1, 1, 1] } } });
  assert.equal(s.held.length, 0);
  assert.equal(p.xyz.length, 3);
});

test('a snapshot brings back the photographs the engine holds, once', () => {
  const s = emptyState();
  const p = emptyPoints();
  const held = { photo_id: '000001.png', run_id: 'run-a', reason: 'no_camera_calibration' };
  applySnapshot(s, p, { ...snapshot([], 1), held: [held] });
  applySnapshot(s, p, { ...snapshot([], 2), held: [held] });
  assert.deepEqual(s.held, [held]);
});

test('points_reset replaces the points and bumps their generation', () => {
  const s = emptyState();
  const p = emptyPoints();
  applyEvent(s, p, { type: 'points_added', data: { count: 1, xyz: [1, 1, 1], rgb: [1, 1, 1] } });
  const g = p.generation;
  applyEvent(s, p, { type: 'points_reset', data: { points: { count: 1, xyz: [2, 2, 2], rgb: [2, 2, 2] }, cameras: [cam('1.png')] } });
  assert.deepEqual(p.xyz, [2, 2, 2]);
  assert.equal(p.generation, g + 1);
  assert.ok('run-a/1.png' in s.cams);
});

test('a job seen first on the stream is followed, with its stages', () => {
  const s = emptyState();
  const p = emptyPoints();
  const stages = [{ stage: 'mesh/tsdf', state: 'running' as const, attempts: 1 }];
  applyEvent(s, p, { type: 'job_status', data: { job_id: 'job-1', state: 'running', progress: 0.4, stages } });
  assert.deepEqual(s.job, { id: 'job-1', state: 'running', progress: 0.4, stages });
  // Another job's status does not replace the one followed.
  applyEvent(s, p, { type: 'job_status', data: { job_id: 'job-2', state: 'running', progress: 0.1 } });
  assert.equal(s.job?.id, 'job-1');
  assert.deepEqual(applyEvent(s, p, { type: 'job_status', data: { job_id: 'job-1', state: 'done', progress: 1 } }), { datasheet: true });
  assert.deepEqual(s.job?.stages, stages, 'stages stay when an update carries none');
});

test('an older gap list does not replace a newer one from the stream', () => {
  const s = emptyState();
  const p = emptyPoints();
  applyEvent(s, p, { seq: 9, type: 'gaps_updated', data: { count: 1, gaps: [{ id: 'new', kind: 'far' }] } });
  applyGaps(s, { seq: 8, gaps: [{ id: 'old', kind: 'far' }] });
  assert.equal(s.gaps[0].id, 'new');
  applyGaps(s, { seq: 10, gaps: [{ id: 'newer', kind: 'far' }] });
  assert.equal(s.gaps[0].id, 'newer');
});

test('the snapshot counts every photograph it holds as received', () => {
  const s = emptyState();
  applySnapshot(s, emptyPoints(), snapshot([cam('1.png'), cam('2.png', { position: null })], 0));
  assert.equal(s.received, 2);
  assert.equal(s.frameName, 'arkit, +z up');
  assert.equal(s.latest, 'run-a/1.png', 'a photograph with no place is never the latest');
});

test('after the engine restarts its numbers start again, and the new snapshot lets them in', () => {
  const s = emptyState();
  const p = emptyPoints();
  applySnapshot(s, p, snapshot([cam('1.png')], 500));
  applyEvent(s, p, { seq: 501, type: 'photo_placed', data: { camera: cam('2.png') } });
  // The engine restarted: the store catches up from a snapshot numbered from 0 again.
  applySnapshot(s, p, snapshot([cam('1.png'), cam('2.png')], 3));
  applyGaps(s, { seq: 3, gaps: [{ id: 'g1', kind: 'not_seen' }] });
  applyEvent(s, p, { seq: 4, type: 'photo_placed', data: { camera: cam('3.png') } });
  assert.deepEqual(s.order, ['run-a/1.png', 'run-a/2.png', 'run-a/3.png']);
  assert.equal(s.gaps.length, 1, 'the gap list numbered from the restart is not taken as older');
  assert.equal(s.seq, 4);
});

test('photographs whose model is in a frame of its own are counted, not drawn', () => {
  const s = emptyState();
  const p = emptyPoints();
  const unaligned = [{ component: 1, reason: 'component_not_aligned', photos: [{ run_id: 'run-a', photo_id: '10.png' }, { run_id: 'run-a', photo_id: '11.png' }] }];
  applySnapshot(s, p, { ...snapshot([cam('1.png', { confirmed: true })], 1, 0), unaligned });
  assert.equal(s.unaligned, 2);
  applySnapshot(s, p, snapshot([cam('1.png', { confirmed: true })], 2, 0));
  assert.equal(s.unaligned, 0);
});

test('a held photograph takes the newest reason, and leaves the list once the images confirm it', () => {
  const s = emptyState();
  const p = emptyPoints();
  const at = { photo_id: '1.png', run_id: 'run-a' };
  applyEvent(s, p, { seq: 1, type: 'photo_held', data: { ...at, reason: 'too_few_tracks' } });
  applyEvent(s, p, { seq: 2, type: 'photo_held', data: { ...at, reason: 'disagrees_with_device' } });
  assert.deepEqual(s.held, [{ ...at, reason: 'disagrees_with_device' }]);
  applyEvent(s, p, { seq: 3, type: 'photo_confirmed', data: { camera: cam('1.png') } });
  assert.deepEqual(s.held, []);
});

test('a flagged photograph drawn at its phone pose keeps its reason through a snapshot', () => {
  // The engine draws a flagged photograph at the device pose and holds it with a reason; the
  // snapshot and the events must agree, and "Not placed" filters placed ones when it shows them.
  const s = emptyState();
  const p = emptyPoints();
  const held = { photo_id: '1.png', run_id: 'run-a', reason: 'disagrees_with_device' };
  applySnapshot(s, p, { ...snapshot([cam('1.png')], 5), held: [held] });
  assert.deepEqual(s.held, [held]);
});

test('a preview rebuild is followed and ends with its last photograph', () => {
  const s = emptyState(), p = emptyPoints();
  applyEvent(s, p, { type: 'preview_rebuild', data: { done: 120, total: 800 } });
  assert.equal(rebuildWords(s.rebuilding!), 'Rebuilding the preview: 120 of 800 photographs');
  applyEvent(s, p, { type: 'preview_rebuild', data: { done: 800, total: 800 } });
  assert.equal(s.rebuilding, null);
});

test("a failed job's own reason is kept, and a later status without one does not lose it", () => {
  const s = emptyState();
  const spot = 'These photographs were taken from one spot: move between photographs so the model has depth.';
  applyEvent(s, emptyPoints(), { type: 'job_status', data: { job_id: 'j', state: 'failed', progress: 0.2, error: spot } });
  assert.equal(s.job?.error, spot);
  applyEvent(s, emptyPoints(), { type: 'job_status', data: { job_id: 'j', state: 'failed', progress: 0.2 } });
  assert.equal(s.job?.error, spot);
});
