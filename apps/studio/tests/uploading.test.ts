import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fileHasher, HASH_MAX_BYTES, itemsOf, MAX_BYTES, progressOf, unverified, retrying, sendAll, sieve, VIDEO_MAX_BYTES, walkEntries, type Entry, type Item } from '../src/lib/uploading.ts';

const chosen = (path: string, size = 10) => ({ path, file: { name: path.split('/').pop()!, size } });
const items = (n: number) => itemsOf(Array.from({ length: n }, (_, i) => chosen(`${i}.jpg`)));
const sleep = async () => {};
const refusal = (status: number) => Object.assign(new Error(`refused ${status}`), { status });

test('only photographs are taken, and each other file says why', () => {
  const { take, skipped } = sieve([
    chosen('card/b.NEF'),
    chosen('card/a.jpg'),
    chosen('card/._a.jpg'),
    chosen('.trash/c.jpg'),
    chosen('notes.txt'),
    chosen('empty.png', 0),
    chosen('huge.dng', MAX_BYTES + 1)
  ]);
  assert.deepEqual(take.map((c) => c.path), ['card/a.jpg', 'card/b.NEF']);
  assert.deepEqual(skipped.map((s) => [s.path, s.why]), [
    ['.trash/c.jpg', 'hidden'],
    ['card/._a.jpg', 'hidden'],
    ['empty.png', 'empty'],
    ['huge.dng', 'larger than 200 MB'],
    ['notes.txt', 'not a photograph or a video']
  ]);
});

test('a video is taken up to its own size', () => {
  const { take, skipped } = sieve([chosen('GX010001.MP4', MAX_BYTES + 1), chosen('long.mov', VIDEO_MAX_BYTES + 1), chosen('GX010001.LRV')]);
  assert.deepEqual(take.map((c) => c.path), ['GX010001.MP4']);
  assert.deepEqual(skipped.map((s) => s.why), ['not a photograph or a video', 'larger than 8 GB']);
});

test('a dropped folder is walked to its end, part by part', async () => {
  const file = (name: string): Entry => ({ name, isFile: true, isDirectory: false, file: (done) => done({ name, size: 1 } as File) });
  const parts = [[file('a.jpg')], [file('b.jpg')], []];
  const folder: Entry = { name: 'DCIM', isFile: false, isDirectory: true, createReader: () => ({ readEntries: (done) => done(parts.shift()!) }) };
  const got = await walkEntries([folder, file('c.jpg')]);
  assert.deepEqual(got.map((c) => c.path), ['DCIM/a.jpg', 'DCIM/b.jpg', 'c.jpg']);
});

test('files go a few at a time, all of them', async () => {
  let running = 0;
  let most = 0;
  const all = items(8);
  const outcome = await sendAll(all, {
    send: async (item, progress) => {
      running += 1;
      most = Math.max(most, running);
      await new Promise((r) => setTimeout(r, 1));
      progress(item.bytes / 2);
      running -= 1;
    }
  });
  assert.equal(outcome, 'sent');
  assert.equal(most, 3);
  assert.deepEqual(progressOf(all), { total: 80, done: 80, share: 1, sent: 8, failed: 0 });
});

test('a busy Studio is asked again after the wait it says', async () => {
  const waited: number[] = [];
  let tries = 0;
  const got = await retrying(
    async () => {
      tries += 1;
      if (tries < 3) throw Object.assign(refusal(503), { retryAfter: 10 });
      return 'ok';
    },
    { sleep: async (ms) => void waited.push(ms) }
  );
  assert.equal(got, 'ok');
  assert.deepEqual(waited, [10000, 10000]);
  await assert.rejects(retrying(async () => Promise.reject(refusal(422)), { sleep }), /422/);
});

test('one file refused does not stop the rest, and the next try sends only what is missing', async () => {
  const all = items(4);
  const sent: number[] = [];
  const send = (fail: number) => async (item: Item) => {
    if (item.index === fail) throw refusal(422);
    sent.push(item.index);
  };
  assert.equal(await sendAll(all, { send: send(2), sleep, parallel: 1 }), 'partial');
  assert.equal(all[1].state, 'failed');
  assert.equal(all[1].error, 'refused 422');
  sent.length = 0;
  assert.equal(await sendAll(all, { send: send(0), sleep }), 'sent');
  assert.deepEqual(sent, [2]);
});

test('a full disk ends the sending', async () => {
  const all = items(5);
  let asked = 0;
  const outcome = await sendAll(all, {
    parallel: 1,
    sleep,
    send: async (item) => {
      asked += 1;
      if (item.index === 2) throw refusal(507);
    }
  });
  assert.equal(outcome, 'full');
  assert.equal(asked, 2);
  assert.equal(all[4].state, 'waiting');
});

test('a cancel stops before the next file', async () => {
  let stop = false;
  const all = items(3);
  const outcome = await sendAll(all, { parallel: 1, cancelled: () => stop, send: async () => void (stop = true) });
  assert.equal(outcome, 'cancelled');
  assert.equal(all[1].state, 'waiting');
});

test('one file at a time is held to be hashed, and none too large', async () => {
  let held = 0;
  let most = 0;
  let read = 0;
  const file = (size: number) => ({
    size,
    arrayBuffer: async () => {
      read += 1;
      most = Math.max(most, ++held);
      await new Promise((r) => setTimeout(r, 1));
      return new ArrayBuffer(1);
    }
  });
  const hash = fileHasher({ digest: async () => ((held -= 1), new Uint8Array([171, 1]).buffer) });
  assert.deepEqual(await Promise.all([hash(file(1)), hash(file(2)), hash(file(3))]), ['ab01', 'ab01', 'ab01']);
  assert.equal(most, 1);
  assert.equal(await hash(file(HASH_MAX_BYTES + 1)), null);
  assert.equal(read, 3);
  assert.equal(await fileHasher(undefined)(file(1)), null);
});

test('only what was added counts as unverified', () => {
  const items = [1, 2, 3, 4].map((index) => ({ index, status: index === 4 ? 'verified' : 'unverified' }));
  assert.equal(unverified({ items, already_indices: [1], deleted_indices: [2] }), 1);
  assert.equal(unverified({ items }), 3);
});
