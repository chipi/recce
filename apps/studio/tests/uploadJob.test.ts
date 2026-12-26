import { test } from 'node:test';
import assert from 'node:assert/strict';
import { uploadJob, type UploadDeps } from '../src/lib/uploadJob.ts';
import type { Chosen } from '../src/lib/uploading.ts';

const file = (name: string, size = 3) => ({ file: { name, size } as File, path: name });
const answer = (more = {}) => ({ photos: 2, items: [], runs: [], ...more }) as never;
const tick = () => new Promise((r) => setTimeout(r, 0));

/** A Studio whose uploads wait until they are let go. */
function studio(over: Partial<UploadDeps> = {}) {
  const calls: string[] = [];
  const held: { resolve: () => void; reject: (e: unknown) => void }[] = [];
  const deps: UploadDeps = {
    start: async (project) => {
      calls.push(`start ${project}`);
      return 'up-1';
    },
    send: (_project, _upload, chosen: Chosen, _index, progress, signal) =>
      new Promise((resolve, reject) => {
        calls.push(`send ${chosen.path}`);
        progress(1);
        held.push({ resolve: () => resolve(), reject });
        signal.addEventListener('abort', () => reject({ status: 0 }));
      }),
    finish: async (_project, upload, partial) => {
      calls.push(`finish ${upload} ${partial}`);
      return answer();
    },
    cancel: async (project, upload) => void calls.push(`cancel ${project} ${upload}`),
    sleep: async () => {},
    ...over
  };
  const all = () => held.splice(0).forEach((h) => h.resolve());
  return { deps, calls, held, all };
}

const begin = (job: ReturnType<typeof uploadJob>, project = 'p') => job.begin(project, [file('a.jpg'), file('b.jpg')], { name: 'Boat', workflow: '', onlyNew: true });

test('a send goes on with nobody watching, and keeps its answer for the page', async () => {
  const s = studio();
  const job = uploadJob(s.deps);
  const seen: string[] = [];
  const stop = job.subscribe(() => seen.push(job.state().phase));
  void begin(job);
  await tick();
  assert.equal(job.state().phase, 'sending');
  assert.equal(job.running(), true);
  stop(); // the page is left
  s.all();
  await tick();
  await tick();
  assert.equal(job.state().phase, 'done');
  assert.equal(job.running(), false);
  assert.ok(!s.calls.some((c) => c.startsWith('cancel')));
  assert.equal(job.take('other'), null);
  assert.equal(job.take('p')?.answer.photos, 2);
  assert.equal(job.state().phase, 'idle');
  assert.equal(job.take('p'), null);
  assert.ok(seen.includes('sending'));
});

test('a second send waits for the first', async () => {
  const s = studio();
  const job = uploadJob(s.deps);
  void begin(job);
  await tick();
  assert.equal(await begin(job, 'q'), false);
  assert.equal(job.state().projectId, 'p');
  assert.equal(s.calls.filter((c) => c.startsWith('start')).length, 1);
});

test('cancel stops it and frees what was staged', async () => {
  const s = studio();
  const job = uploadJob(s.deps);
  void begin(job);
  await tick();
  job.cancel();
  await tick();
  assert.equal(job.state().phase, 'idle');
  assert.ok(s.calls.includes('cancel p up-1'));
  assert.ok(!s.calls.some((c) => c.startsWith('finish')));
});

test('a cancel before the upload is opened frees it as soon as it is', async () => {
  let open!: (id: string) => void;
  const s = studio({ start: () => new Promise((r) => (open = r)) });
  const job = uploadJob(s.deps);
  void begin(job);
  job.cancel();
  open('up-9');
  await tick();
  assert.ok(s.calls.includes('cancel p up-9'));
  assert.equal(job.state().phase, 'idle');
  assert.equal(s.held.length, 0);
});

test('a refused file stops it; what arrived can be added, or the rest tried again', async () => {
  const s = studio();
  const job = uploadJob(s.deps);
  void begin(job);
  await tick();
  s.held[0].resolve();
  s.held[1].reject({ status: 422, message: 'not a photograph' });
  await tick();
  await tick();
  assert.equal(job.state().phase, 'stopped');
  assert.equal(job.running(), true);
  await job.finish(true);
  assert.ok(s.calls.includes('finish up-1 true'));
  assert.equal(job.state().phase, 'done');
});

test('a full disk is said, and a failed finish can be tried again', async () => {
  let fail = true;
  const s = studio({
    finish: async () => {
      if (fail) throw { status: 409, message: 'not now' };
      return answer();
    }
  });
  const job = uploadJob(s.deps);
  void begin(job);
  await tick();
  s.held.splice(0).forEach((h) => h.reject({ status: 507 }));
  await tick();
  await tick();
  assert.match(job.state().error, /disk is full/);
  await job.finish(true);
  assert.equal(job.state().phase, 'stopped');
  assert.equal(job.state().error, 'not now');
  fail = false;
  await job.finish(true);
  assert.equal(job.state().phase, 'done');
});

test('a Studio that refuses to open an upload leaves the choice as it was', async () => {
  const s = studio({ start: async () => Promise.reject({ message: 'two uploads are open' }) });
  const job = uploadJob(s.deps);
  assert.equal(await begin(job), false);
  assert.equal(job.state().phase, 'idle');
  assert.equal(job.state().error, 'two uploads are open');
});
