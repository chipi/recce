import assert from 'node:assert/strict';
import { test } from 'node:test';
import { pollJobs, reduceJobs, trayText } from '../lib/jobs.mjs';

const at = (state, progress = 0, project = 'p1', job_id = 'j1') => ({
  projectId: project,
  projectName: `name of ${project}`,
  job: { job_id, state, progress }
});

test('nothing running says nothing', () => {
  assert.deepEqual(trayText(reduceJobs(undefined, []).state), { title: '', tooltip: 'Recce Studio' });
});

test('a running pass is shown with how far it is', () => {
  const { state } = reduceJobs(undefined, [at('running', 0.424)]);
  assert.deepEqual(trayText(state), { title: '42%', tooltip: 'Recce Studio: name of p1 42%' });
});

test('several passes are counted', () => {
  const { state } = reduceJobs(undefined, [at('running', 0.5), at('queued', 0, 'p2', 'j2')]);
  assert.deepEqual(trayText(state), { title: '2 passes', tooltip: 'Recce Studio: name of p1 50%, name of p2 waiting' });
});

test('a pass that was running and ends is told once', () => {
  let { state, ended } = reduceJobs(undefined, [at('running', 0.5)]);
  assert.deepEqual(ended, []);
  ({ state, ended } = reduceJobs(state, [at('done', 1)]));
  assert.deepEqual(ended, [{ projectId: 'p1', projectName: 'name of p1', state: 'done' }]);
  ({ state, ended } = reduceJobs(state, [at('done', 1)]));
  assert.deepEqual(ended, []);
});

test('what had ended before the shell looked is not news', () => {
  assert.deepEqual(reduceJobs(undefined, [at('failed'), at('done', 1, 'p2', 'j2')]).ended, []);
});

test('a project that did not answer keeps what was known, and is told when it does', () => {
  let { state } = reduceJobs(undefined, [at('running', 0.5)]);
  let ended;
  ({ state, ended } = reduceJobs(state, [], new Set(['p1'])));
  assert.deepEqual(ended, []);
  assert.equal(state.size, 1);
  ({ ended } = reduceJobs(state, [at('failed')]));
  assert.equal(ended[0].state, 'failed');
});

test('the poll asks each project for its jobs and names the ones that did not answer', async () => {
  const answers = {
    '/projects': [{ id: 'a', name: 'A' }, { id: 'b', name: 'B' }],
    '/projects/a/jobs': [{ job_id: 'j', state: 'running', progress: 0 }]
  };
  const got = await pollJobs(async (where) => {
    if (!(where in answers)) throw new Error('409');
    return answers[where];
  });
  assert.deepEqual(got.jobs, [{ projectId: 'a', projectName: 'A', job: answers['/projects/a/jobs'][0] }]);
  assert.deepEqual([...got.silent], ['b']);
});
