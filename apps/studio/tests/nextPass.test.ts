import { test } from 'node:test';
import assert from 'node:assert/strict';
import { shownThings, watchNextPass, type NextPass, type NextPassAnswer } from '../src/lib/nextPass.ts';

const thing = (n: number) => ({ id: `t${n}`, number: n, state: 'new' as const, do: `Do ${n}.`, why: 'Why.', where: '' });
const block: NextPass = {
  state: 'ready',
  title: 'Before the next pass',
  change: null,
  added: null,
  headline: null,
  things: [1, 2, 3, 4].map(thing),
  top: 3,
  note: null,
  cannot_tell: []
};

test('the first three things are shown, and all on asking', () => {
  assert.deepEqual(shownThings(block, false).map((t) => t.id), ['t1', 't2', 't3']);
  assert.equal(shownThings(block, true).length, 4);
});

test('the Studio is asked again while it reads the pass', async () => {
  const answers: NextPassAnswer[] = [{ state: 'computing', retry_after_s: 10 }, block];
  const told: string[] = [];
  const waited: number[] = [];
  await watchNextPass(async () => answers.shift()!, (a) => told.push(a.state), new AbortController().signal, async (ms) => void waited.push(ms));
  assert.deepEqual(told, ['computing', 'ready']);
  assert.deepEqual(waited, [10_000]);
});

test('a block is shown at once and asked again while the rest of the pass is read', async () => {
  const answers: NextPassAnswer[] = [{ ...block, more: { state: 'computing', retry_after_s: 10 } }, block];
  const told: boolean[] = [];
  const waited: number[] = [];
  await watchNextPass(async () => answers.shift()!, (a) => told.push(a.state === 'ready' && !!a.more), new AbortController().signal, async (ms) => void waited.push(ms));
  assert.deepEqual(told, [true, false]);
  assert.deepEqual(waited, [10_000]);
});
