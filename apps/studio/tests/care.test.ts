import { test } from 'node:test';
import assert from 'node:assert/strict';
import { changedLimits, commandWords, confirmWords, deletionWords, filtered, formOf, holdsRows, limitsProblem, NO_FILTER, projectChoices, projectWords, removedWords, resetList, type HeldJob, type Holds, type NodeCommand } from '../src/lib/care.ts';
import { formatBytes } from '../src/lib/catalogs.ts';

const holds: Holds = {
  cache_bytes: 3.2e9, cache_cap_bytes: 20e9, cache_entries: 40, results: 1, results_bytes: 5e8, results_oldest_s: 7200,
  leftover_tasks: 2, disk_free_bytes: 50e9, running: false, limits: { keep_results_h: 24, cache_max_gb: 20, cache_max_days: 0 }, age_s: 10
};
const command: NodeCommand = { id: 'c', kind: 'clear_cache', asked_s: 30, state: 'done', ended_s: 130, freed_bytes: 3.2e9, reason: null };
const job = (id: string, state: string, ended: string | null, project: HeldJob['project']): HeldJob => ({
  job_id: id, state, created_at: '2026-12-01T00:00:00+00:00', ended_at: ended, input_bytes: 1, output_bytes: 1, only_bytes: 1, project
});

test('a node says what it holds, and left-over folders only when there are some', () => {
  const rows = Object.fromEntries(holdsRows(holds));
  assert.equal(rows.Cache, '3.2 GB of 20 GB');
  assert.equal(rows['Results waiting'], '1, 500 MB, the oldest from 2 hours ago');
  assert.equal(rows['Left over'], '2 task folders');
  assert.equal(holdsRows({ ...holds, leftover_tasks: 0, results: 0 }).length, 3);
});

test('a command says where it stands, and what a refusal was', () => {
  assert.equal(commandWords(command), 'Cache cleared: 3.2 GB freed, 2 minutes ago');
  assert.match(commandWords({ ...command, state: 'waiting' }), /waiting for the node/);
  assert.equal(commandWords({ ...command, state: 'refused', reason: 'no' }), 'Clear cache was not done: no');
});

test('a reset names what it removes, and the job only when the task is stopped', () => {
  assert.match(resetList(holds, false).join(), /sent first, and kept/);
  assert.doesNotMatch(resetList(holds, false).join(), /cancelled, and/);
  assert.match(resetList(holds, true).join(), /job it belongs to is cancelled/);
});

test('limits are held to their bounds, and only the changed ones are sent', () => {
  const form = formOf(holds.limits);
  assert.equal(limitsProblem(form, holds), '');
  assert.deepEqual(changedLimits(form, holds.limits), {});
  assert.match(limitsProblem({ ...form, keep: 337 }, holds), /1 to 336/);
  assert.match(limitsProblem({ ...form, cacheGb: 54 }, holds), /0 to 53 GB/);
  assert.match(limitsProblem({ ...form, days: 91 }, holds), /1 to 90/);
  assert.deepEqual(changedLimits({ ...form, keep: 48 }, holds.limits), { keep_results_h: 48 });
});

test('held jobs are filtered by project, gone project, state and age', () => {
  const now = Date.parse('2026-12-26T00:00:00Z');
  const jobs = [
    job('a', 'done', '2026-11-01T00:00:00+00:00', { state: 'here', id: 'p1', name: 'Desk' }),
    job('b', 'running', null, { state: 'here', id: 'p1', name: 'Desk' }),
    job('c', 'failed', '2026-12-25T00:00:00+00:00', { state: 'gone', id: null, name: 'Old' })
  ];
  assert.deepEqual(projectChoices(jobs).map((c) => c.id), ['p1', 'gone']);
  assert.deepEqual(filtered(jobs, { ...NO_FILTER, project: 'gone' }, now).map((j) => j.job_id), ['c']);
  assert.deepEqual(filtered(jobs, { ...NO_FILTER, state: 'finished' }, now).map((j) => j.job_id), ['a', 'c']);
  assert.deepEqual(filtered(jobs, { ...NO_FILTER, olderThanDays: 30 }, now).map((j) => j.job_id), ['a']);
  assert.equal(projectWords(jobs[2]), 'Project gone (was Old)');
  assert.match(projectWords(job('d', 'done', null, { state: 'unknown', id: null, name: null })), /cannot be read/);
});

test('a gone project with no stored name is told by its id and its photographs', () => {
  const j = job('e', 'done', null, { state: 'gone', id: 'prj-abc123', name: null });
  assert.equal(projectWords({ ...j, photos: 42 }), 'Project gone: prj-abc123, 42 photographs');
  assert.equal(projectWords({ ...j, photos: 1 }), 'Project gone: prj-abc123, 1 photograph');
  assert.equal(projectWords(j), 'Project gone: prj-abc123');
  assert.equal(projectWords({ ...job('f', 'done', null, { state: 'gone', id: null, name: null }), photos: 3 }), 'Project gone, 3 photographs');
});

test('the confirmation and the result say what goes and how much is freed', () => {
  const r = { jobs: 2, shares: 1, uploads: 0, cancelled: 1, freed_bytes: 10e9 };
  assert.equal(confirmWords(r), 'This deletes 2 jobs, 1 share link from the server and frees 10 GB. 1 job still running or waiting will be cancelled. Your projects and their results in the catalog stay.');
  assert.equal(removedWords(r), 'Deleted 2 jobs, 1 share link: 10 GB freed.');
  assert.match(confirmWords({ jobs: 0, shares: 0, uploads: 0, cancelled: 0, freed_bytes: 0 }), /Nothing matches/);
  const said = deletionWords({ at: '2026-12-26T00:00:00+00:00', by: 'owner', of: 'Ana', what: 'jobs', count: 1, bytes: 1e6 }, Date.parse('2026-12-26T01:00:00Z'));
  assert.equal(said, '1 hour ago: owner deleted 1 job of Ana, 1 MB');
});

test('a reset names the folders kept of failed tasks, and nothing for a node that does not say', () => {
  const named = (h: Partial<Holds>) => resetList(h as Holds, false).filter((l) => l.includes('diagnose'));
  assert.deepEqual(named({ diagnosis: 2, diagnosis_bytes: 1.5e9 }), [`2 folders kept to diagnose failed tasks (${formatBytes(1.5e9)})`]);
  assert.equal(named({ diagnosis: 1, diagnosis_bytes: 10 }).length, 1);
  assert.deepEqual(named({ diagnosis: 0, diagnosis_bytes: 0 }), []);
  assert.deepEqual(named({ diagnosis: null }), []);
  assert.deepEqual(named({}), []);
});
