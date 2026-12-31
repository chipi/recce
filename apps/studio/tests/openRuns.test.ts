import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { RunRow } from '../src/lib/api.ts';
import { mayEnd, openBesides, watchRuns } from '../src/lib/openRuns.ts';

const run = (run_id: string, more: Partial<RunRow> = {}): RunRow => ({ run_id, kind: 'capture_set', device: 'phone', started_at: '2026-12-31T10:00:00Z', ended_at: null, photos: 3, ...more });
const ended = run('run-ended', { ended_at: '2026-12-31T11:00:00Z' });
const imported = run('run-import', { import: { found: 3 } });

test('only an open capture that is quiet can be ended', () => {
  assert.equal(mayEnd(run('run-a')), true);
  assert.equal(mayEnd(run('run-a', { receiving: false })), true);
  assert.equal(mayEnd(run('run-a', { receiving: true })), false);
  assert.equal(mayEnd(ended), false);
  assert.equal(mayEnd(imported), false);
  assert.equal(mayEnd(undefined), false);
});

test('open captures a pass does not list are shown beside it', () => {
  const runs = [run('run-a'), run('run-b'), ended, imported];
  assert.deepEqual(openBesides(runs, ['run-a']).map((r) => r.run_id), ['run-b']);
});

test('the runs are read again while one is open or unknown', () => {
  assert.equal(watchRuns([ended, imported], []), false);
  assert.equal(watchRuns([ended], ['run-ended']), false);
  assert.equal(watchRuns([ended], ['run-new']), true);
  assert.equal(watchRuns([run('run-a')], []), true);
});
