import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { Job } from '../src/lib/api.ts';
import { mayRetry, retryNote } from '../src/lib/retry.ts';

const job = (state: Job['state'], more: Partial<Job> = {}): Job => ({ job_id: 'job-a', state, progress: 0, retry: { from_scratch: false }, ...more });

test('a failed or cancelled job the service kept is tried again', () => {
  assert.equal(mayRetry(job('failed')), true);
  assert.equal(mayRetry(job('cancelled')), true);
});

test('no button for a job that is queued, running or done, or that the service cannot repeat', () => {
  for (const state of ['queued', 'running', 'done'] as const) assert.equal(mayRetry(job(state)), false, state);
  assert.equal(mayRetry(job('failed', { retry: undefined })), false);
  assert.equal(mayRetry(job('failed', { job_id: undefined })), false);
});

test('the note says what is reused', () => {
  assert.match(retryNote(job('failed')), /steps already made are reused/);
  assert.match(retryNote(job('failed', { retry: { from_scratch: true } })), /every step is computed again/);
});
