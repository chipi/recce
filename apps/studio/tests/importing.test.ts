import { test } from 'node:test';
import assert from 'node:assert/strict';
import { importError, runsNote, setAsideText, whyRun, listed, readingVideo, resultParts, sumImports, videoWords } from '../src/lib/importing.ts';

test('a result line appears once the outcome is written, and a zero raises no alarm', () => {
  assert.deepEqual(resultParts({ found: 4 }), []);
  const parts = resultParts({ found: 4, stored: 3, duplicates: 0, unreadable: 1, failed: 0 });
  assert.deepEqual(parts.map((p) => [p.n, p.label, p.tone]), [[3, 'stored', 'ok'], [0, 'duplicates skipped', 'dim'], [1, 'unreadable', 'warn'], [0, 'failed', 'dim']]);
  assert.equal(resultParts({ found: 1, stored: 0, failed: 1 })[3].tone, 'err');
});

test('a capped list says how many more there are', () => {
  assert.equal(listed(130, Array(100).fill('a')).more, 30);
  assert.equal(listed(1, ['a']).more, 0);
  assert.deepEqual(listed(undefined, undefined), { names: [], more: 0 });
});

test('the runs of one import add up', () => {
  const sum = sumImports([
    { found: 3, stored: 2, duplicates: 0, unreadable: 1, failed: 0, unreadable_names: ['a'], not_imported: 7 },
    { found: 2, stored: 1, duplicates: 0, unreadable: 0, failed: 1, failed_names: ['b'], kept_in: '/tmp/x' }
  ]);
  assert.deepEqual([sum.found, sum.stored, sum.unreadable, sum.failed, sum.not_imported], [5, 3, 1, 1, 7]);
  assert.deepEqual([sum.unreadable_names, sum.failed_names, sum.kept_in], [['a'], ['b'], '/tmp/x']);
  assert.equal(sumImports([{ found: 3 }]).stored, undefined);
});

test('a running import is busy, not a failure; a missing disk is a failure', () => {
  assert.ok(importError(503, '503 an import is already running for this project').busy);
  assert.ok(!importError(503, "503 the catalog's folder is not there").busy);
  assert.equal(importError(403, '403 only the Studio itself may do this').text, 'The import did not start: 403 only the Studio itself may do this');
});

test('a video says the frames kept, how they were chosen and whether it can still be stopped', () => {
  const video = { name: 'GX01.MP4', state: 'reading', looked: 60, kept: 9, settings: { frames_per_second: 2, max_frames: 1500 }, defaults: true } as const;
  const words = videoWords({ ...video });
  assert.equal(words.kept, '9 frames kept of 60 looked at');
  assert.equal(words.settings, '2 a second, at most 1500');
  assert.match(words.defaults, /default settings/);
  assert.equal(readingVideo([undefined, { found: 0, video: { ...video } }]), true);
  assert.equal(readingVideo([{ found: 9, video: { ...video, state: 'done' } }]), false);
});

test('what could not be read is counted with its size', () => {
  assert.match(setAsideText({ count: 1, bytes: 10 }), /^Could not be read: 1 file, /);
  assert.match(setAsideText({ count: 3, bytes: 10 }), /3 files/);
});

test('each run after the first says what split it from the one before', () => {
  const morning = { captured: { from: '2026-12-27T09:00:00', to: '2026-12-27T09:04:00' } };
  const later = { captured: { from: '2026-12-27T11:14:00', to: '2026-12-27T11:30:00' } };
  assert.equal(whyRun(morning), '');
  assert.equal(whyRun(later, morning), 'Began 2 h 10 min after the run before ended.');
  const soon = { captured: { from: '2026-12-27T09:49:00', to: '2026-12-27T09:50:00' } };
  assert.equal(whyRun(soon, morning), 'Began 45 min after the run before ended.');
  const days = { captured: { from: '2026-12-30T09:04:00', to: '2026-12-30T09:05:00' } };
  assert.equal(whyRun(days, morning), 'Began 3 days after the run before ended.');
  assert.equal(whyRun({ undated: true }, later), 'No capture time, so a run of their own.');
});

test('the rule is stated where imports left more than one run', () => {
  const run = { captured: { from: '2026-12-27T09:00:00', to: '2026-12-27T09:04:00' } };
  assert.equal(runsNote([run]), '');
  assert.equal(runsNote([run, {}]), '');
  assert.match(runsNote([run, { undated: true }]), /more than 30 minutes/);
});
